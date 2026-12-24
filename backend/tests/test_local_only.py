"""Other websites must not be able to use the local server: app/local_only.py."""
import logging
import os

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import local_only
from app import main as main_module
from app.config import settings
from app.main import app
from app.services.jobs import job_store

DEV_ORIGIN = "http://localhost:5173"
OWN_HOST = "127.0.0.1:8000"
EVIL = "https://evil.example"


@pytest.fixture(autouse=True)
def default_addresses(monkeypatch):
    """backend/.env must not change what these tests allow."""
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "http://localhost:8000")
    monkeypatch.setattr(settings, "CORS_ORIGINS", [DEV_ORIGIN])


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def no_pipeline(monkeypatch):
    async def fake(*args, **kwargs):
        return None

    monkeypatch.setattr(main_module, "run_pipeline", fake)


def upload(client, **headers):
    return client.post("/api/upload", files={"file": ("clip.avi", b"not really a video", "video/x-msvideo")}, headers=headers)


@pytest.mark.parametrize("host", [
    "localhost", "localhost:8000", "LocalHost:5999", "127.0.0.1", "127.0.0.1:1", "[::1]", "[::1]:8000",
])
def test_local_hosts_are_allowed_on_any_port(client, host):
    assert client.get("/api/styles", headers={"host": host}).status_code == 200


def test_public_base_url_host_is_allowed(client, monkeypatch):
    assert client.get("/api/styles", headers={"host": "studio.lan:8000"}).status_code == 403
    monkeypatch.setattr(settings, "PUBLIC_BASE_URL", "http://Studio.lan:8000")
    assert client.get("/api/styles", headers={"host": "studio.lan:8000"}).status_code == 200


@pytest.mark.parametrize("host", [
    "evil.example", "evil.example:8000", "localhost.evil.example", "evil.example@localhost", "localhost:abc",
    "localhost:99999", "localhost/", "::1", "[::1", "[]", "", " ",
])
def test_foreign_and_malformed_hosts_are_refused(client, host):
    response = client.get("/api/labels.csv", headers={"host": host})
    assert response.status_code == 403
    assert "PUBLIC_BASE_URL" in response.json()["detail"]


def test_missing_or_repeated_host_is_refused():
    assert local_only._refusal([]) == local_only.HOST_DETAIL
    assert local_only._refusal([(b"host", b"localhost"), (b"host", b"localhost")]) == local_only.HOST_DETAIL


def test_testserver_is_refused_by_the_app_itself(client, monkeypatch):
    monkeypatch.setattr(local_only, "LOCAL_HOSTS", local_only.LOCAL_HOSTS - {"testserver"})
    assert local_only.LOCAL_HOSTS == {"localhost", "127.0.0.1", "::1"}
    assert client.get("/api/styles").status_code == 403


@pytest.mark.parametrize("host, origin", [
    (OWN_HOST, "http://127.0.0.1:8000"),
    ("localhost:8000", "http://LOCALHOST:8000"),
    ("[::1]:8000", "http://[::1]:8000"),
    ("localhost", "http://localhost"),
    ("localhost:80", "http://localhost"),
    (OWN_HOST, DEV_ORIGIN),
])
def test_same_origin_and_development_uploads_are_allowed(client, no_pipeline, host, origin):
    assert upload(client, host=host, origin=origin).status_code == 200


def test_upload_without_origin_is_allowed(client, no_pipeline):
    assert upload(client, host=OWN_HOST).status_code == 200


@pytest.mark.parametrize("origin", [
    EVIL, "null", "http://127.0.0.1:8001", "http://127.0.0.1", "http://localhost:8000", "127.0.0.1:8000",
    "file://127.0.0.1:8000", "http://127.0.0.1:8000/", "",
])
def test_foreign_upload_is_refused_without_a_job_or_a_file(client, no_pipeline, origin):
    response = upload(client, host=OWN_HOST, origin=origin)
    assert response.status_code == 403
    assert response.json() == {"detail": local_only.ORIGIN_DETAIL}
    assert not job_store.has_active() and not job_store._jobs
    assert os.listdir(main_module.VIDEO_DIR) == []


def test_star_allows_any_origin_but_null(monkeypatch):
    monkeypatch.setattr(settings, "CORS_ORIGINS", ["*"])
    assert local_only.origin_allowed(EVIL, OWN_HOST)
    assert not local_only.origin_allowed("null", OWN_HOST)


def test_refusal_is_logged_once_and_shortened(client, caplog):
    with caplog.at_level(logging.WARNING, logger="maneframe.local_only"):
        client.get("/api/styles", headers={"host": OWN_HOST, "origin": "https://" + "a" * 500})
    messages = [r.getMessage() for r in caplog.records if r.name == "maneframe.local_only"]
    assert messages == [f"Refused a request: Origin {('https://' + 'a' * 500)[:100]!r} is not allowed"]


def test_preflight_from_development_origin_keeps_cors_headers(client, monkeypatch):
    origin = DEV_ORIGIN
    monkeypatch.setattr(settings, "CORS_ORIGINS", [origin])
    response = client.options("/api/upload", headers={"host": "localhost:8000", "origin": origin, "access-control-request-method": "POST"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin


def _finished_job() -> str:
    job = job_store.create("unused.avi", job_id="local-only", style="default", filename="clip.avi")
    job.status, job.progress = "completed", 100
    return job.job_id


@pytest.mark.parametrize("headers", [
    {"host": OWN_HOST, "origin": "http://127.0.0.1:8000"},
    {"host": OWN_HOST, "origin": DEV_ORIGIN},
    {"host": OWN_HOST},
])
def test_websocket_from_the_app_is_accepted(client, headers):
    with client.websocket_connect(f"/ws/analyze/{_finished_job()}", headers=headers) as ws:
        assert ws.receive_json()["status"] == "completed"


@pytest.mark.parametrize("headers", [
    {"host": OWN_HOST, "origin": EVIL},
    {"host": OWN_HOST, "origin": "null"},
    {"host": "evil.example:8000"},
])
def test_foreign_websocket_is_closed_before_accept(client, headers):
    job_id = _finished_job()
    with pytest.raises(WebSocketDisconnect) as refused:
        with client.websocket_connect(f"/ws/analyze/{job_id}", headers=headers):
            pass
    assert refused.value.code == 1008
