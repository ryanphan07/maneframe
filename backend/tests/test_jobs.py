import asyncio
import time

import pytest

from app.config import settings
from app.schemas.events import CommentaryResponse
from app.services import jobs as jobs_module
from app.services.jobs import Job, JobNotFoundError, JobStore


@pytest.fixture
def store():
    # Reset store for each test
    store_instance = JobStore()
    store_instance._jobs.clear()
    store_instance._subscribers.clear()
    return store_instance


@pytest.mark.anyio
async def test_create_and_get(store):
    job = store.create("video.mp4")
    assert job.job_id is not None
    assert job.video_path == "video.mp4"
    assert job.status == "uploading"
    assert job.progress == 0
    
    retrieved = store.get(job.job_id)
    assert retrieved is job


@pytest.mark.anyio
async def test_get_unknown_raises(store):
    with pytest.raises(JobNotFoundError):
        store.get("nonexistent")


@pytest.mark.anyio
async def test_duplicate_id_raises(store):
    job = store.create("video.mp4", job_id="fixed-id")
    with pytest.raises(ValueError):
        store.create("video2.mp4", job_id="fixed-id")


@pytest.mark.anyio
async def test_invalid_status_raises(store):
    job = store.create("video.mp4")
    with pytest.raises(ValueError):
        store.update(job.job_id, "invalid_status", 50)


@pytest.mark.anyio
async def test_progress_clamping_and_monotonicity(store):
    job = store.create("video.mp4")
    store.update(job.job_id, "extracting", 150)
    assert job.progress == 100
    
    store.update(job.job_id, "analyzing", 50)
    assert job.progress == 100  # monotonicity
    
    store.update(job.job_id, "error", 10)
    assert job.progress == 10  # error can lower progress


@pytest.mark.anyio
async def test_terminal_jobs_ignore_updates_and_publish_nothing(store):
    job = store.create("video.mp4")
    store.complete(job.job_id, CommentaryResponse.model_construct(quips=[], audio_available=True))
    assert job.status == "completed"
    
    # Try to update terminal job
    store.update(job.job_id, "analyzing", 50)
    assert job.status == "completed"
    assert job.progress == 100
    
    # Subscribe and check no new messages after terminal
    q = store.subscribe(job.job_id)
    assert q.qsize() == 1  # seeded snapshot
    store.update(job.job_id, "extracting", 10)
    assert q.qsize() == 1  # no new message


@pytest.mark.anyio
async def test_subscribe_delivers_seeded_and_live_updates(store):
    job = store.create("video.mp4")
    q = store.subscribe(job.job_id)
    
    # Seeded snapshot
    snap = await q.get()
    assert snap["status"] == "uploading"
    assert snap["progress"] == 0
    
    # Live update
    store.update(job.job_id, "extracting", 30)
    snap2 = await q.get()
    assert snap2["status"] == "extracting"
    assert snap2["progress"] == 30


@pytest.mark.anyio
async def test_unsubscribe_is_idempotent(store):
    job = store.create("video.mp4")
    q = store.subscribe(job.job_id)
    store.unsubscribe(job.job_id, q)
    store.unsubscribe(job.job_id, q)  # should not raise
    store.unsubscribe("nonexistent", q)  # should not raise


@pytest.mark.anyio
async def test_purge_expired_removes_only_expired_terminal_jobs(store):
    job1 = store.create("video1.mp4")
    store.complete(job1.job_id, CommentaryResponse.model_construct(quips=[], audio_available=True))
    job1.updated_at = time.time() - 7200  # 2 hours ago
    
    # Add job2 directly to _jobs to avoid triggering purge_expired inside create()
    job2 = Job(
        job_id="job2", 
        video_path="video2.mp4", 
        status="completed", 
        progress=100, 
        message="Commentary ready", 
        result=CommentaryResponse.model_construct(quips=[], audio_available=True), 
        created_at=time.time(), 
        updated_at=time.time()
    )
    store._jobs[job2.job_id] = job2
    
    purged = store.purge_expired()
    assert job1.job_id in purged
    assert job2.job_id not in purged
    assert job1.job_id not in store._jobs
    assert job2.job_id in store._jobs


@pytest.mark.anyio
async def test_fail_sets_error_status_and_message(store):
    job = store.create("video.mp4")
    store.fail(job.job_id, "Disk full")
    assert job.status == "error"
    assert job.message == "Disk full"
    
    store.fail(job.job_id, "")
    assert job.message == "Processing failed"


@pytest.mark.anyio
async def test_complete_stores_result(store):
    job = store.create("video.mp4")
    result = CommentaryResponse.model_construct(quips=[], audio_available=True)
    store.complete(job.job_id, result)
    assert job.status == "completed"
    assert job.result is result
    assert job.progress == 100
    assert job.message == "Commentary ready"


@pytest.mark.anyio
async def test_timestamps_are_per_instance(store):
    first = store.create("a.mp4", job_id="a")
    await asyncio.sleep(0.01)
    second = store.create("b.mp4", job_id="b")
    assert second.created_at > first.created_at
    assert second.updated_at > first.updated_at


def test_stale_running_job_is_failed_and_stops_blocking(store, monkeypatch):
    job = store.create("video.mp4")
    store.update(job.job_id, "analyzing", 30)
    assert store.has_active() is True
    monkeypatch.setattr(jobs_module.time, "time", lambda: job.updated_at + settings.JOB_STALE_SECONDS + 1)
    assert store.has_active() is False
    assert job.status == "error" and job.message == "Processing timed out"


@pytest.mark.anyio
async def test_stale_job_cancels_its_pipeline_task(store, monkeypatch):
    job = store.create("video.mp4")
    task = asyncio.create_task(asyncio.sleep(60))
    store.register_task(job.job_id, task)
    monkeypatch.setattr(jobs_module.time, "time", lambda: job.updated_at + settings.JOB_STALE_SECONDS + 1)
    assert store.has_active() is False
    await asyncio.gather(task, return_exceptions=True)
    assert task.cancelled()


def _completed(store, job_id, age):
    job = store.create(f"{job_id}.mp4", job_id=job_id)
    store.complete(job_id, CommentaryResponse.model_construct(quips=[], audio_available=True))
    job.updated_at = time.time() - age
    return job


def test_the_newest_completed_job_never_expires(store):
    _completed(store, "older", 3 * settings.JOB_TTL_SECONDS)
    _completed(store, "newest", 2 * settings.JOB_TTL_SECONDS)
    failed = store.create("failed.mp4", job_id="failed")  # newer than both, but not a result anyone can use
    store.fail("failed", "x")
    failed.updated_at = time.time() - settings.JOB_TTL_SECONDS - 1
    assert sorted(store.purge_expired()) == ["failed", "older"]
    assert store.purge_expired() == []
    assert store.get("newest").status == "completed"
    _completed(store, "next", 0)  # once a later job completes, the old one expires as usual
    assert store.purge_expired() == ["newest"]


def test_create_drops_no_job_so_none_loses_its_files_cleanup(store):
    _completed(store, "older", 3 * settings.JOB_TTL_SECONDS)
    _completed(store, "newer", 2 * settings.JOB_TTL_SECONDS)
    store.create("v.mp4", job_id="upload")
    assert store.get("older")  # still there for purge_expired_jobs, which deletes the files too


def test_purging_deletes_files_of_what_it_purges_and_keeps_the_newest_result(store, monkeypatch, tmp_path):
    from app.services import pipeline as pipeline_module

    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path))
    monkeypatch.setattr(pipeline_module, "job_store", store)
    files = {}
    for job_id, age in (("older", 3 * settings.JOB_TTL_SECONDS), ("newest", 2 * settings.JOB_TTL_SECONDS)):
        video = tmp_path / "videos" / f"{job_id}.mp4"
        video.parent.mkdir(exist_ok=True)
        video.write_bytes(b"x")
        files[job_id] = [video]
        for sub in ("audio", "exports"):
            folder = tmp_path / sub / job_id
            folder.mkdir(parents=True)
            files[job_id].append(folder)
        _completed(store, job_id, age).video_path = str(video)
    assert pipeline_module.purge_expired_jobs() == 1
    assert not any(path.exists() for path in files["older"])
    assert all(path.exists() for path in files["newest"])
