import asyncio
import contextlib
import errno
import logging
import math
import ntpath
import os
import shutil
import tempfile
import uuid
from urllib.parse import quote
from typing import NamedTuple, Optional

from fastapi import FastAPI, File, Form, Request, UploadFile, WebSocket, WebSocketDisconnect, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel
from fastapi.staticfiles import StaticFiles

from app.config import settings
from app.local_only import LocalOnlyMiddleware
from app.services.export import ExportError, check_options, render_export
from app.services import labels as label_service
from app.services import llm as llm_service
from app.services import tts as tts_service
from app.services.jobs import TERMINAL, JobNotFoundError, job_store
from app.services.pipeline import cleanup_job_files, purge_expired_jobs, run_pipeline, sweep_uploads
from app.services.video_processor import validate_upload_metadata, sanitize_filename, shorten_filename

logging.basicConfig(
    level=getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger("maneframe.main")
BUSY_DETAIL = "Another clip is still being processed. Please wait for it to finish."


async def _cleanup_loop() -> None:
    while True:
        await asyncio.sleep(settings.CLEANUP_INTERVAL_SECONDS)
        try:
            purge_expired_jobs()
        except Exception:
            logger.exception("Periodic cleanup failed")


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    llm_service.load_system_prompt()  # fail at startup, not on the first window, if a prompt file is missing
    tts_service.validate_tts_config()  # a bad KOKORO_VOICE fails here, with the valid list
    await asyncio.to_thread(sweep_uploads)
    task = asyncio.create_task(_cleanup_loop())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
UPLOAD_OVERHEAD_BYTES = 1024 * 1024  # multipart framing and the style field on top of the file itself


def _volume_id(folder: str) -> int:
    return os.stat(folder).st_dev


def _drive_name(folder: str) -> str:
    """" on drive C:" for a lettered drive, else nothing: a message never carries a path or a network share."""
    drive = ntpath.splitdrive(os.path.abspath(folder))[0]
    return f" on drive {drive.upper()}" if len(drive) == 2 else ""


def _space_shortage(declared: int) -> Optional[str]:
    """The message for an upload of `declared` bytes that does not fit, or None when it fits or cannot be checked.
    A large upload is written twice: to the temp folder while the request is read, then to VIDEO_DIR."""
    gib = 1024 ** 3
    try:
        temp_dir = tempfile.gettempdir()
        if _volume_id(temp_dir) == _volume_id(VIDEO_DIR):
            needs = [(VIDEO_DIR, 2 * declared)]
        else:
            needs = [(temp_dir, declared), (VIDEO_DIR, declared)]
        for folder, needed in needs:
            free = shutil.disk_usage(folder).free
            if free < needed:
                # need rounds up and free rounds down, so the two never read as if the clip would fit
                return (f"This clip needs {math.ceil(needed * 10 / gib) / 10:.1f} GB free{_drive_name(folder)} "
                        f"and {math.floor(free * 10 / gib) / 10:.1f} GB is free. Free up some space and try again.")
    except OSError:
        logger.warning("Could not read the free disk space; accepting the upload", exc_info=True)
    return None


@app.middleware("http")
async def reject_oversized_upload(request: Request, call_next):
    """Refuse, from Content-Length and before the body is read (FastAPI would otherwise spool the whole file first), a
    too-large upload (413) or one the disk has no room for (507, after purging expired jobs once).
    validate_upload_metadata stays as the size backstop for clients that send no Content-Length."""
    if request.method == "POST" and request.url.path == "/api/upload":
        try:
            declared = int(request.headers.get("content-length", ""))
        except ValueError:
            declared = None
        if declared is not None:
            if declared > settings.MAX_UPLOAD_MB * 1024 * 1024 + UPLOAD_OVERHEAD_BYTES:
                return JSONResponse(status_code=413, content={"detail": f"File size exceeds the maximum limit of {settings.MAX_UPLOAD_MB}MB."})
            if _space_shortage(declared):
                purge_expired_jobs()  # expired clips may free enough
                shortage = _space_shortage(declared)
                if shortage:
                    logger.warning("Upload refused: %s", shortage)
                    return JSONResponse(status_code=507, content={"detail": shortage})
    return await call_next(request)


app.add_middleware(LocalOnlyMiddleware)  # added last so it runs first


VIDEO_DIR = os.path.join(settings.UPLOAD_DIR, "videos")
AUDIO_DIR = os.path.join(settings.UPLOAD_DIR, "audio")
os.makedirs(VIDEO_DIR, exist_ok=True)
os.makedirs(AUDIO_DIR, exist_ok=True)
# Only audio is served statically; a job's video is served only by GET /api/jobs/{id}/video.
app.mount("/uploads/audio", StaticFiles(directory=AUDIO_DIR), name="audio")


@app.exception_handler(Exception)
async def global_exception_handler(_, exc: Exception):
    logger.error("Unhandled error", exc_info=exc)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


@app.get("/api/styles")
async def list_styles():
    """The commentary styles the server has prompts for (the files in prompts/styles/)."""
    return {"styles": llm_service.list_styles(), "default": llm_service.DEFAULT_STYLE, "max_upload_mb": settings.MAX_UPLOAD_MB}


@app.post("/api/upload")
async def upload_video(background_tasks: BackgroundTasks, file: UploadFile = File(...), style: str = Form(llm_service.DEFAULT_STYLE)):
    styles = llm_service.list_styles()
    if style not in styles:
        raise HTTPException(status_code=400, detail=f"Unknown style. Choose one of: {', '.join(styles)}.")
    purge_expired_jobs()  # kept videos pile up otherwise
    if job_store.has_active():
        raise HTTPException(status_code=409, detail=BUSY_DETAIL)
    if not file.filename:
        raise HTTPException(status_code=400, detail="A filename is required.")
    safe_name = sanitize_filename(file.filename)
    if not safe_name:
        raise HTTPException(status_code=400, detail="Invalid filename.")

    file_size = file.size
    if file_size is None:
        file.file.seek(0, 2)
        file_size = file.file.tell()
        file.file.seek(0)
    try:
        validate_upload_metadata(safe_name, file_size)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    job_id = uuid.uuid4().hex
    video_path = os.path.join(VIDEO_DIR, f"{job_id}_{shorten_filename(safe_name)}")
    try:
        def _save() -> None:
            with open(video_path, "wb") as buffer:
                shutil.copyfileobj(file.file, buffer)

        try:
            await asyncio.to_thread(_save)
        except OSError as e:
            if e.errno != errno.ENOSPC:
                raise
            logger.exception("The disk filled up while saving an upload")
            raise HTTPException(status_code=507, detail="The disk filled up while the clip was being saved. Free up some space and try again.")
        if job_store.has_active():  # another upload finished saving first
            raise HTTPException(status_code=409, detail=BUSY_DETAIL)
        job_store.create(video_path, job_id=job_id, style=style, filename=safe_name)
    except BaseException:
        cleanup_job_files(job_id, video_path)
        raise

    background_tasks.add_task(run_pipeline, job_id, video_path, style)
    return {"job_id": job_id, "filename": safe_name}


def _upload_name(job) -> str:
    return job.filename or os.path.basename(job.video_path).removeprefix(f"{job.job_id}_")


def job_result(job) -> Optional[dict]:
    """The final result, or while the job runs {"partial": ...}; never both."""
    if job.result:
        return job.result.model_dump()
    if job.partial and job.status not in TERMINAL:
        return {"partial": job.partial.model_dump()}
    return None


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    try:
        job = job_store.get(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=404, detail="Job not found")
    return {
        "job_id": job.job_id,
        "status": job.status,
        "progress": job.progress,
        "message": job.message,
        "result": job_result(job),
    }


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str):
    """Stop a running job; its record stays with status `error` and message `Cancelled.` A finished one is a 409."""
    finished = HTTPException(status_code=409, detail="This clip is already finished.")
    try:
        if job_store.get(job_id).status == "completed":
            raise finished
        job = await job_store.cancel(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status == "completed":
        raise finished
    return {"job_id": job.job_id, "status": job.status, "message": job.message}


@app.get("/api/jobs/{job_id}/video")
async def job_video(job_id: str):
    """The server's prepared copy of the job's video (H.264 when the upload needed converting), with Range support,
    for browsers that cannot decode the local file. The path comes from the job, never from the client."""
    try:
        job = job_store.get(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.video_media_type is None:
        raise HTTPException(status_code=409, detail="The video is still being prepared.")
    if not os.path.isfile(job.video_path):
        raise HTTPException(status_code=404, detail="The video is no longer available.")
    return FileResponse(job.video_path, media_type=job.video_media_type)


async def _rendered_export(job_id: str, captions: bool, aspect: str, start: Optional[float], end: Optional[float]) -> str:
    try:
        job = job_store.get(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.status != "completed" or job.result is None:
        raise HTTPException(status_code=409, detail="The commentary is not ready yet.")
    quips = [q.model_dump() for q in job.result.quips]
    try:
        check_options(aspect, start, end)
        # the options are passed only when set, so a plain export calls render_export exactly as before
        options = {}
        if aspect != "original":
            options["aspect"] = aspect
        if start is not None:
            options["start"] = start
        if end is not None:
            options["end"] = end
        return await render_export(job_id, job.video_path, quips, captions, **options)
    except ExportError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e))


def _secs(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".")


def _export_query(captions: bool, aspect: str, start: Optional[float], end: Optional[float]) -> str:
    query = f"captions={int(captions)}"
    if aspect != "original":
        query += f"&aspect={quote(aspect)}"
    if start is not None:
        query += f"&start={_secs(start)}"
    if end is not None:
        query += f"&end={_secs(end)}"
    return query


@app.post("/api/jobs/{job_id}/export")
async def start_export(job_id: str, captions: bool = True, aspect: str = "original", start: Optional[float] = None, end: Optional[float] = None):
    """Render the finished job's mp4 now (cached for the download) and return its download URL. `aspect` is original
    or 9:16; `start` and `end` (seconds) trim the clip; a bad value is a 400."""
    await _rendered_export(job_id, captions, aspect, start, end)
    return {"url": f"/api/jobs/{job_id}/export.mp4?{_export_query(captions, aspect, start, end)}"}


@app.get("/api/jobs/{job_id}/export.mp4")
async def export_job(job_id: str, captions: bool = True, aspect: str = "original", start: Optional[float] = None, end: Optional[float] = None):
    """The rendered mp4 (original audio ducked under the commentary, optional burned-in captions, optional 9:16 crop
    and trim); renders it if needed."""
    path = await _rendered_export(job_id, captions, aspect, start, end)
    job = job_store.get(job_id)
    original = _upload_name(job)
    suffix = ""
    if aspect != "original":
        suffix += "_" + aspect.replace(":", "x")
    if start is not None or end is not None:
        suffix += f"_{_secs(start or 0)}-{'end' if end is None else _secs(end)}s"
    return FileResponse(path, media_type="video/mp4", filename=f"maneframe_{os.path.splitext(original)[0]}{suffix}.mp4")


def _csv_response(text: str) -> Response:
    return Response(text, media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="maneframe_labels.csv"'})


class LabelIn(BaseModel):
    t: float
    label: str
    quality: str
    note: str = ""


class LabelContext(NamedTuple):
    digest: str
    duration: float
    filename: str


async def _label_context(job_id: str) -> LabelContext:
    """Content hash, duration (measured once when the video was prepared) and name of the job's kept video."""
    try:
        job = job_store.get(job_id)
    except JobNotFoundError:
        raise HTTPException(status_code=404, detail="Job not found")
    if job.duration is None:
        raise HTTPException(status_code=409, detail="The video is still being prepared.")
    if not os.path.exists(job.video_path):
        raise HTTPException(status_code=404, detail="The video is no longer available.")
    try:
        digest = await asyncio.to_thread(label_service.video_hash, job.video_path)
    except OSError:
        raise HTTPException(status_code=404, detail="The video is no longer available.")
    return LabelContext(digest, job.duration, _upload_name(job))


@app.get("/api/jobs/{job_id}/labels")
async def list_job_labels(job_id: str):
    digest = (await _label_context(job_id)).digest
    return {
        "labels": label_service.list_labels(digest),
        "label_options": label_service.label_options(),
        "qualities": list(label_service.QUALITIES),
    }


@app.post("/api/jobs/{job_id}/labels", status_code=201)
async def add_job_label(job_id: str, body: LabelIn):
    ctx = await _label_context(job_id)
    try:
        return await asyncio.to_thread(
            label_service.add_label, ctx.digest, ctx.duration, body.t, body.label, body.quality, body.note, ctx.filename
        )
    except label_service.LabelError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/jobs/{job_id}/labels/{label_id}", status_code=204)
async def delete_job_label(job_id: str, label_id: str):
    digest = (await _label_context(job_id)).digest
    if not await asyncio.to_thread(label_service.delete_label, digest, label_id):
        raise HTTPException(status_code=404, detail="Label not found")
    return Response(status_code=204)


@app.get("/api/jobs/{job_id}/labels.csv")
async def labels_csv(job_id: str):
    digest = (await _label_context(job_id)).digest
    return _csv_response(label_service.to_csv(label_service.list_labels(digest)))


@app.get("/api/labels.csv")
async def all_labels_csv():
    """Every labeled video (hash, original filename, label fields); needs no live job."""
    entries = await asyncio.to_thread(label_service.list_all)
    return _csv_response(label_service.all_to_csv(entries))


@app.websocket("/ws/analyze/{job_id}")
async def websocket_endpoint(websocket: WebSocket, job_id: str):
    await websocket.accept()
    try:
        job_store.get(job_id)
    except JobNotFoundError:
        await websocket.send_json({"status": "error", "progress": 0, "message": "Job not found"})
        await websocket.close(code=4404)
        return

    queue = job_store.subscribe(job_id)
    recv = asyncio.ensure_future(websocket.receive_text())
    get = None
    try:
        while True:
            if get is None:
                get = asyncio.ensure_future(queue.get())
            done, _ = await asyncio.wait({get, recv}, return_when=asyncio.FIRST_COMPLETED)
            if get in done:
                snap = get.result()
                get = None
                await websocket.send_json(snap)
                if snap["status"] in TERMINAL:
                    await websocket.close(code=1000)
                    return
            if recv in done:
                recv.result()  # raises WebSocketDisconnect when the client leaves
                recv = asyncio.ensure_future(websocket.receive_text())  # ignore client messages
    except WebSocketDisconnect:
        pass
    finally:
        for task in (get, recv):
            if task is not None and not task.done():
                task.cancel()
        job_store.unsubscribe(job_id, queue)


FRONTEND_DIST = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "dist"))


def mount_frontend(target: FastAPI, dist_dir: str) -> bool:
    """Serve the built frontend at / when dist_dir exists. Must run after every route is registered: the mount
    matches all paths, so the API, WebSocket and audio routes registered before it still win."""
    if not os.path.isfile(os.path.join(dist_dir, "index.html")):
        return False
    target.mount("/", StaticFiles(directory=dist_dir, html=True), name="frontend")
    return True


mount_frontend(app, FRONTEND_DIST)
