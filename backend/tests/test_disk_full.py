"""A disk that fills up while a clip is converted or an mp4 is rendered is named, instead of blaming the video.
ffmpeg is faked throughout; a really full disk is not produced."""

import builtins
import errno
import os

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.schemas.events import CommentaryQuip, CommentaryResponse
from app.services import export as export_module
from app.services.jobs import job_store

FULL_OUTPUT = "[out#0/mp4] Error writing trailer: No space left on device\nConversion failed!\n"
OTHER_OUTPUT = "Invalid data found when processing input\n"
JOB = "a" * 32


def expected_message():
    drive = os.path.splitdrive(os.path.abspath(settings.UPLOAD_DIR))[0]
    what = f"Drive {drive.upper()} is full" if drive else "The disk is full"
    return f"{what}. Free up some space and try again."


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def fake_ffmpeg(monkeypatch, code, output):
    """Every run that writes a file leaves part of it behind and ends with `code` and `output`; probes report HEVC."""
    async def run(args, cwd, timeout):
        if "-filter_complex_script" not in args and "-progress" not in args:
            return 1, "  Stream #0:0: Video: hevc (Main), yuv420p, 64x64, 5 fps\n"
        with builtins.open(os.path.join(cwd, args[-1]), "wb") as f:
            f.write(b"partial")
        return code, output

    monkeypatch.setattr(export_module, "_run", run)
    monkeypatch.setattr(export_module, "resolve_ffmpeg", lambda: "ffmpeg")


# ---- export ------------------------------------------------------------------------------------


@pytest.fixture
def finished_job(monkeypatch):
    video = os.path.join(settings.UPLOAD_DIR, "videos", f"{JOB}_clip.avi")
    with open(video, "wb") as f:
        f.write(b"video")
    job_store.create(video, job_id=JOB)
    job_store.complete(JOB, CommentaryResponse(quips=[CommentaryQuip(timestamp=1.0, text="hi")]))
    monkeypatch.setattr(export_module, "_probe_video", lambda path: (64, 64, 10.0))
    return JOB


def export(client):
    return client.post(f"/api/jobs/{JOB}/export")


def assert_disk_full_then_recovers(client, monkeypatch, inject):
    """Export with the fault `inject` sets up, lift it, and export again."""
    with monkeypatch.context() as patch:
        inject(patch)
        response = export(client)
    assert response.status_code == 507
    assert response.json() == {"detail": expected_message()}
    assert not [n for n in os.listdir(export_module.export_dir(JOB)) if n.endswith(".mp4")]
    fake_ffmpeg(monkeypatch, 0, "")
    assert export(client).status_code == 200
    assert os.path.isfile(export_module.export_file(JOB, True))


def test_export_with_a_full_disk_in_ffmpeg_is_507_and_can_be_retried(client, finished_job, monkeypatch):
    assert_disk_full_then_recovers(client, monkeypatch, lambda patch: fake_ffmpeg(patch, 1, FULL_OUTPUT))


def no_space(*args, **kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


@pytest.mark.parametrize("step", ["folder", "captions", "filter_graph", "rename"])
def test_export_with_a_full_disk_outside_ffmpeg_is_507_and_can_be_retried(client, finished_job, monkeypatch, step):
    def inject(patch):
        fake_ffmpeg(patch, 0, "")
        if step in ("captions", "filter_graph"):
            def full_open(path, *args, **kwargs):
                if os.path.basename(path).startswith(step):
                    no_space()
                return builtins.open(path, *args, **kwargs)

            patch.setattr(export_module, "open", full_open, raising=False)
        elif step == "rename":
            patch.setattr(export_module.os, "replace", no_space)
        else:
            real_makedirs = os.makedirs

            def full_makedirs(path, *args, **kwargs):
                if path == export_module.export_dir(JOB):
                    real_makedirs(path, *args, **kwargs)  # so the listing below has a folder to look at
                    no_space()
                return real_makedirs(path, *args, **kwargs)

            patch.setattr(export_module.os, "makedirs", full_makedirs)

    assert_disk_full_then_recovers(client, monkeypatch, inject)


def test_another_ffmpeg_failure_keeps_the_general_export_message(client, finished_job, monkeypatch):
    fake_ffmpeg(monkeypatch, 1, OTHER_OUTPUT)
    response = export(client)
    assert response.status_code == 500 and response.json() == {"detail": "Rendering the video failed."}


def test_the_text_in_the_output_of_a_successful_export_is_ignored(client, finished_job, monkeypatch):
    fake_ffmpeg(monkeypatch, 0, FULL_OUTPUT)
    assert export(client).status_code == 200


# ---- conversion --------------------------------------------------------------------------------


def upload(client, tmp_path):
    path = str(tmp_path / "src.avi")
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 5.0, (64, 64))
    for i in range(15):
        writer.write(np.full((64, 64, 3), i * 10, dtype=np.uint8))
    writer.release()
    with open(path, "rb") as f:
        response = client.post("/api/upload", files={"file": ("clip.avi", f.read(), "video/x-msvideo")})
    return client.get(f"/api/jobs/{response.json()['job_id']}").json()


@pytest.mark.parametrize("output,message", [
    (FULL_OUTPUT, None),
    (OTHER_OUTPUT, "The uploaded video could not be converted to a readable format."),
])
def test_a_failed_conversion_says_why_and_removes_the_job_files(client, monkeypatch, tmp_path, output, message):
    fake_ffmpeg(monkeypatch, 1, output)
    job = upload(client, tmp_path)
    assert job["status"] == "error"
    assert job["message"] == (message or expected_message())
    assert os.listdir(os.path.join(settings.UPLOAD_DIR, "videos")) == []


# ---- the rule and the message ------------------------------------------------------------------


def test_is_disk_full():
    assert export_module.is_disk_full(OSError(errno.ENOSPC, "full"))
    for code in (39, 112):
        error = OSError("full")
        error.winerror = code
        assert export_module.is_disk_full(error)
    assert not export_module.is_disk_full(PermissionError(errno.EACCES, "denied"))


@pytest.mark.skipif(os.name != "nt", reason="drive letters are a Windows thing")
def test_the_message_names_the_drive_and_no_folder():
    message = export_module.disk_full_message(r"d:\Users\someone\uploads\exports")
    assert message == "Drive D: is full. Free up some space and try again."
    assert export_module.disk_full_message(r"\\server\share\exports") == "The disk is full. Free up some space and try again."
