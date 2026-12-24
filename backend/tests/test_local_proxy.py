"""Calls to a program on this PC skip the system proxy; everything else still uses it."""
import asyncio
import hashlib
import importlib.util
import json
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.config import settings
from app.services import llm

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("launcher", ROOT / "packaging" / "launcher.py")
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)

FILE = b"model bytes"


class Server:
    """A local HTTP server that records each request line's address and answers as `name`."""

    def __init__(self, name):
        self.seen = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                server.seen.append(self.path)
                if self.path.endswith("/file.bin"):
                    body = FILE
                else:
                    body = json.dumps({"object": "list", "data": [
                        {"id": name, "object": "model", "created": 0, "owned_by": name}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST = _answer

            def log_message(self, *args):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def servers(monkeypatch):
    target, proxy = Server("target"), Server("proxy")
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "REQUEST_METHOD"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setenv("HTTP_PROXY", proxy.url)
    monkeypatch.setattr(urllib.request, "_opener", None)  # urlopen keeps the proxies it first saw
    yield target, proxy
    target.close()
    proxy.close()


def answered_by(base_url):
    async def ask():
        async with llm.make_client(base_url) as client:
            return (await client.models.list()).data[0].id

    return asyncio.run(ask())


def test_model_on_this_pc_is_called_directly(servers):
    target, proxy = servers
    assert answered_by(f"{target.url}/v1") == "target"
    assert proxy.seen == []


def test_remote_model_is_still_called_through_the_proxy(servers):
    target, proxy = servers
    assert answered_by("http://example.invalid/v1") == "proxy"
    assert proxy.seen == ["http://example.invalid/v1/models"]


def test_launcher_checks_skip_the_proxy(servers):
    target, proxy = servers
    status, body = launcher.http_get(f"{target.url}/health")
    assert status == 200 and '"target"' in body
    with launcher.open_local(urllib.request.Request(f"{target.url}/warm", data=b"{}", method="POST"), 10) as r:
        assert b'"target"' in r.read()
    assert target.seen == ["/health", "/warm"]
    assert proxy.seen == []


def test_downloads_still_use_the_proxy(servers, tmp_path):
    target, proxy = servers
    dest = tmp_path / "file.bin"
    launcher.download_file("http://example.invalid/file.bin", str(dest), len(FILE), hashlib.sha256(FILE).hexdigest(),
                           out=lambda *a, **k: None, retries=0)
    assert dest.read_bytes() == FILE
    assert proxy.seen == ["http://example.invalid/file.bin"]


@pytest.mark.parametrize("base_url", ["http://127.0.0.1:8080/v1", "http://[::1]:8080/v1", "http://example.invalid/v1"])
def test_client_keeps_its_retry_and_timeout_settings(base_url):
    client = llm.make_client(base_url)
    assert client.max_retries == 0
    assert client.timeout == settings.LLM_TIMEOUT
