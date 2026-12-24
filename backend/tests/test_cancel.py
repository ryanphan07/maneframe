"""POST /api/jobs/{job_id}/cancel, through the real app."""

import asyncio
import contextlib
import os

import cv2
import httpx
import numpy as np
import pytest

from app import main as main_module
from app.config import settings
from app.main import app
from app.services import llm as llm_module
from app.services import pipeline as pipeline_module
from app.services import tts as tts_module
from app.services.jobs import job_store

WAIT = 30  # seconds; only a broken build gets near it
pytestmark = pytest.mark.anyio


@pytest.fixture
def video_bytes(tmp_path):
    path = str(tmp_path / "src.avi")
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 5.0, (64, 64))
    for i in range(15):  # 3 s
        writer.write(np.full((64, 64, 3), i * 10, dtype=np.uint8))
    writer.release()
    with open(path, "rb") as f:
        return f.read()


class Model:
    """Answers the first window at once; a later one waits until `release` is set."""

    def __init__(self):
        self.calls = 0
        self.waiting = asyncio.Event()
        self.release = asyncio.Event()

    async def analyze(self, frames, start, end, previous=None, label="", **_):
        self.calls += 1
        if self.calls > 1:
            self.waiting.set()
            await self.release.wait()
        return llm_module.WindowResult([{"timestamp": start, "text": f"line {self.calls}"}])


@pytest.fixture
def model(monkeypatch):
    fake = Model()

    async def tts(quip, video_id=None):
        folder = os.path.join(settings.UPLOAD_DIR, "audio", video_id)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, f"{quip['timestamp']}.mp3"), "wb") as f:
            f.write(b"x")
        return {"timestamp": quip["timestamp"], "text": quip["text"], "duration_sec": 0.2,
                "audio_url": f"http://test/{video_id}/{quip['timestamp']}.mp3"}

    monkeypatch.setattr(settings, "WINDOW_SECONDS", 1.0)
    monkeypatch.setattr(settings, "MIN_QUIP_GAP_SEC", 0.5)
    monkeypatch.setattr(llm_module, "analyze_window", fake.analyze)
    monkeypatch.setattr(tts_module, "generate_audio_clip", tts)
    return fake


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


def start_upload(http, data):
    """ASGITransport returns only after background tasks end, so the upload runs as its own task."""
    return asyncio.create_task(http.post("/api/upload", files={"file": ("clip.avi", data, "video/x-msvideo")}))


async def finish(upload):
    """Wait for an upload request. A cancelled job's request may end in CancelledError inside the test transport."""
    done, _ = await asyncio.wait({upload}, timeout=WAIT)
    assert done, "the upload request never ended"
    if upload.cancelled():
        return None
    return upload.result()


def files_of(job_id, video_path):
    return video_path, os.path.join(settings.UPLOAD_DIR, "audio", job_id)


async def only_job():
    (job_id,) = job_store.video_paths()
    return job_store.get(job_id)


async def cancel_during_analysis(http, model, video_bytes):
    upload = start_upload(http, video_bytes)
    await asyncio.wait_for(model.waiting.wait(), WAIT)
    job = await only_job()
    video, audio = files_of(job.job_id, job.video_path)
    async with asyncio.timeout(WAIT):
        while job.partial is None or not os.path.isdir(audio):
            await asyncio.sleep(0.01)
    assert os.path.isfile(video)
    response = await http.post(f"/api/jobs/{job.job_id}/cancel")
    return upload, job, response


async def test_cancel_during_a_window_ends_the_job_and_removes_its_files(model, video_bytes):
    async with client() as http:
        upload, job, response = await cancel_during_analysis(http, model, video_bytes)
        assert response.status_code == 200
        assert response.json() == {"job_id": job.job_id, "status": "error", "message": "Cancelled."}
        video, audio = files_of(job.job_id, job.video_path)
        assert not os.path.exists(video)
        assert not os.path.exists(audio)
        shown = (await http.get(f"/api/jobs/{job.job_id}")).json()
        assert (shown["status"], shown["message"], shown["result"]) == ("error", "Cancelled.", None)
        await finish(upload)
    assert model.calls == 2


async def test_a_second_upload_right_after_a_cancel_completes(model, video_bytes):
    async with client() as http:
        upload, first, response = await cancel_during_analysis(http, model, video_bytes)
        assert response.status_code == 200
        model.release.set()  # the next job's windows answer at once
        second = await finish(start_upload(http, video_bytes))
        assert second.status_code == 200
        job = (await http.get(f"/api/jobs/{second.json()['job_id']}")).json()
        assert job["status"] == "completed"
        await finish(upload)


async def test_cancelling_twice_answers_200_twice(model, video_bytes):
    async with client() as http:
        upload, job, first = await cancel_during_analysis(http, model, video_bytes)
        second = await http.post(f"/api/jobs/{job.job_id}/cancel")
        assert (first.status_code, second.status_code) == (200, 200)
        assert second.json() == first.json()
        await finish(upload)


async def test_a_completed_job_is_not_cancelled(model, video_bytes):
    model.release.set()
    async with client() as http:
        uploaded = await finish(start_upload(http, video_bytes))
        job_id = uploaded.json()["job_id"]
        response = await http.post(f"/api/jobs/{job_id}/cancel")
        assert response.status_code == 409
        assert response.json() == {"detail": "This clip is already finished."}
        job = (await http.get(f"/api/jobs/{job_id}")).json()
    assert job["status"] == "completed" and job["result"]["quips"]
    assert os.path.isfile(job_store.get(job_id).video_path)


async def test_cancel_of_an_unknown_job_is_404():
    async with client() as http:
        response = await http.post("/api/jobs/nope/cancel")
    assert (response.status_code, response.json()) == (404, {"detail": "Job not found"})


async def test_cancel_before_the_pipeline_starts_deletes_the_files_and_never_calls_the_model(model, video_bytes):
    video = os.path.join(main_module.VIDEO_DIR, "early_clip.avi")
    with open(video, "wb") as f:
        f.write(video_bytes)
    job_store.create(video, job_id="early")
    async with client() as http:
        assert (await http.post("/api/jobs/early/cancel")).status_code == 200
    await asyncio.wait_for(pipeline_module.run_pipeline("early", video), WAIT)
    assert not os.path.exists(video)
    assert model.calls == 0
    assert job_store.get("early").message == "Cancelled."


async def test_cancel_during_conversion(monkeypatch, model, video_bytes):
    converting = asyncio.Event()

    async def slow_normalize(path, readable, on_progress=None):
        converting.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(pipeline_module, "normalize_video", slow_normalize)
    async with client() as http:
        upload = start_upload(http, video_bytes)
        await asyncio.wait_for(converting.wait(), WAIT)
        job = await only_job()
        response = await http.post(f"/api/jobs/{job.job_id}/cancel")
        assert response.status_code == 200
        assert not os.path.exists(job.video_path)
        await finish(upload)
    assert (job.status, job.message) == ("error", "Cancelled.")
    assert model.calls == 0


async def test_a_websocket_subscriber_receives_the_cancelled_snapshot(model, video_bytes):
    async with client() as http:
        upload = start_upload(http, video_bytes)
        await asyncio.wait_for(model.waiting.wait(), WAIT)
        job = await only_job()
        queue = job_store.subscribe(job.job_id)
        await http.post(f"/api/jobs/{job.job_id}/cancel")
        snapshots = []
        with contextlib.suppress(asyncio.QueueEmpty):
            while True:
                snapshots.append(queue.get_nowait())
        await finish(upload)
    assert snapshots[-1]["status"] == "error"
    assert snapshots[-1]["message"] == "Cancelled."
