import base64
import logging
import math
import os
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import cv2
import numpy as np

from app.config import settings

logger = logging.getLogger("maneframe.video")


class UnusableVideo(ValueError):
    """The video cannot be sampled; the message is safe to show to the user."""

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi"}
MAX_STORED_NAME = 80  # characters; a long name would push the stored path past what Windows accepts

Box = Tuple[float, float, float, float]  # (x0, y0, x1, y1) as fractions of the frame
# A probe seeks over a gap longer than this (x264's default longest keyframe distance) instead of grabbing through it.
PROBE_SEEK_GAP_FRAMES = 250


def sanitize_filename(filename: str) -> str:
    """
    Sanitize incoming filenames to prevent path traversal attacks.
    Strips directory paths and restricts characters to alphanumeric, underscores, hyphens, and periods.
    """
    basename = os.path.basename(filename)
    sanitized = re.sub(r"[^a-zA-Z0-9_\.-]", "_", basename)
    return sanitized.lstrip(".")


def shorten_filename(filename: str, limit: int = MAX_STORED_NAME) -> str:
    """The name cut to `limit` characters, keeping the extension."""
    if len(filename) <= limit:
        return filename
    stem, ext = os.path.splitext(filename)
    return stem[: max(limit - len(ext), 1)] + ext


def validate_upload_metadata(filename: str, file_size: int) -> None:
    """
    Validates file extension and file size.
    Raises ValueError on failure to be caught by route handlers.
    """
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Invalid file extension '{ext}'. Allowed extensions are: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    if file_size > settings.MAX_UPLOAD_MB * 1024 * 1024:
        raise ValueError(f"File size exceeds the maximum limit of {settings.MAX_UPLOAD_MB}MB.")


def get_video_duration(file_path: str) -> float:
    """Return the duration in seconds. Raises ValueError if unreadable or fps/frame count are invalid."""
    cap = cv2.VideoCapture(file_path)
    try:
        if not cap.isOpened():
            raise ValueError("The uploaded video could not be read.")
        fps = cap.get(cv2.CAP_PROP_FPS)
        frame_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        if not fps or fps <= 0 or not frame_count or frame_count <= 0:
            raise ValueError("The uploaded video could not be read.")
        return frame_count / fps
    finally:
        cap.release()


def is_video_corrupt(file_path: str) -> bool:
    """
    Verifies video file integrity using OpenCV by ensuring the container opens
    and at least the initial frame can be decoded successfully.
    """
    cap = cv2.VideoCapture(file_path)
    if not cap.isOpened():
        return True

    ret, frame = cap.read()
    frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    cap.release()

    if not ret or frame is None or frame.size == 0 or frame_count <= 0:
        return True

    return False


def _probe_frames(cap, duration: float, probe: int):
    """Yield `probe` frames at evenly spaced times, one at a time, in one forward pass.

    Frames in between are skipped with grab(), which does not convert them. When the next wanted frame is more than
    PROBE_SEEK_GAP_FRAMES ahead (long videos), it is seeked to instead. A seek turns a frame number into a time with
    the average frame rate, so on a long clip with an uneven rate those frames are spread by time rather than by frame
    number, which is enough for a probe. If a read after a seek fails, the pass goes back to frame 0, grabs forward to
    that frame and never seeks again."""
    fps = cap.get(cv2.CAP_PROP_FPS)
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if not fps or fps <= 0 or total <= 0:
        return
    targets = sorted({min(total - 1, int(duration * (i + 0.5) / probe * fps)) for i in range(probe)})
    index = 0
    may_seek = True
    for target in targets:
        seeked = may_seek and target - index > PROBE_SEEK_GAP_FRAMES
        if seeked:
            cap.set(cv2.CAP_PROP_POS_FRAMES, target)
            index = target
        while index < target:
            if not cap.grab():
                return
            index += 1
        ok, frame = cap.read()
        if seeked and (not ok or frame is None):
            may_seek = False
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            for _ in range(target):
                if not cap.grab():
                    return
            ok, frame = cap.read()
        index += 1
        if not ok or frame is None:
            return
        yield frame


def _grab_from(cap, t: float, fps: float) -> Iterator[Tuple[int, float]]:
    """Position at or before `t` seconds and grab forward, yielding (frame index, seconds) for each grabbed frame; the
    caller retrieves the ones it wants.

    A seek turns a time into a frame number with the average frame rate, so when the rate is uneven it can land seconds
    late: seek further back until it does not. Seconds are the frame's own, counted from the first frame (some AVI files
    start above 0). Once they stop advancing (some containers report 0), they are index / fps instead."""
    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
    origin = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 if cap.grab() else 0.0
    back = 0.0
    while True:
        at = max(0.0, t - back)
        cap.set(cv2.CAP_PROP_POS_MSEC, at * 1000)
        index = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
        if cap.grab():
            msec = cap.get(cv2.CAP_PROP_POS_MSEC)
            timed = msec > 0 or index == 0
            seconds = msec / 1000 - origin if timed else index / fps
            if at <= 0 or not timed or seconds <= t + 0.5 / fps + 1e-6:
                break
        elif at <= 0:
            return
        back = back * 2 or 1.0
    while True:
        yield index, seconds
        if not cap.grab():
            return
        index += 1
        if timed:
            now = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 - origin
            timed = now > seconds
        seconds = now if timed else index / fps


def _later_than(t: float, fps: float) -> float:
    """The frame to use for time `t` is the first one later than this: half an average frame before `t`, with `t` first
    rounded to the average frame grid as a seek does, so a constant-rate clip gives exactly the frame a seek would."""
    return (int(t * fps + 0.5) - 0.5) / fps + 1e-6


def _span(profile, keep=0.2, smooth=7, gap=10):
    """Largest high-energy run in a 1-D motion profile (ignores isolated flicker far from the action). A huge `gap`
    returns the whole extent of the energy above `keep` instead, so separate groups count together."""
    profile = np.convolve(profile.astype(np.float32), np.ones(smooth) / smooth, mode="same")
    idx = np.nonzero(profile >= keep * profile.max())[0]
    runs, start, prev = [], idx[0], idx[0]
    for i in idx[1:]:
        if i - prev > gap:
            runs.append((start, prev))
            start = i
        prev = i
    runs.append((start, prev))
    best = max(runs, key=lambda r: profile[r[0]:r[1] + 1].sum())
    return best[0], best[1] + 1


def motion_box(cap, duration, probe=30, probe_w=320, thresh=30, min_hits=3, min_brightness=50,
               on_frame: Optional[Callable[[np.ndarray], None]] = None) -> Optional[Box]:
    """Return (x0, y0, x1, y1) as fractions of the frame covering where the bright, moving subjects are.

    Motion is counted only where the scene is lit (dark audience areas full of tiny phone lights and
    sensor noise are ignored), and speckle is removed with a morphological opening. Returns None when
    there is too little motion or the box would cover more than 80% of the frame.
    `on_frame` is called with every probe frame, so a caller can use the same pass.
    """
    grays = []
    for frame in _probe_frames(cap, duration, probe):
        if on_frame:
            on_frame(frame)
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (probe_w, max(1, int(h * probe_w / w))), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        grays.append(cv2.GaussianBlur(gray, (5, 5), 0).astype(np.float32))
    if len(grays) < 4:
        return None
    stack = np.stack(grays)
    background = np.median(stack, axis=0)
    lit = stack.max(axis=0) > min_brightness
    hits = ((np.abs(stack - background) > thresh) & lit).sum(axis=0)
    mask = (hits >= min_hits).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    if mask.sum() < 20:
        return None
    gh, gw = mask.shape

    cx0, cx1 = _span(mask.sum(axis=0))
    cy0, cy1 = _span(mask.sum(axis=1))
    x0, x1, y0, y1 = cx0 / gw, cx1 / gw, cy0 / gh, cy1 / gh
    # pad around the box, enforce a minimum size, clamp to the frame
    bw, bh = x1 - x0, y1 - y0
    x0, x1 = x0 - 0.12 * bw - 0.02, x1 + 0.12 * bw + 0.02
    y0, y1 = y0 - 0.12 * bh - 0.02, y1 + 0.12 * bh + 0.02
    if x1 - x0 < 0.35:
        mid = (x0 + x1) / 2
        x0, x1 = mid - 0.175, mid + 0.175
    if y1 - y0 < 0.25:
        mid = (y0 + y1) / 2
        y0, y1 = mid - 0.125, mid + 0.125
    x0, y0, x1, y1 = max(0.0, x0), max(0.0, y0), min(1.0, x1), min(1.0, y1)
    if (x1 - x0) * (y1 - y0) > 0.8:  # motion everywhere: cropping would not help
        return None
    return float(x0), float(y0), float(x1), float(y1)


TRACK_FPS = 4  # frames per second looked at while tracking
TRACK_W = 240  # tracking works on frames this wide
TRACK_PROBE = 30  # frames spread over the whole video that the tracking background is made of
TRACK_MIN_BRIGHTNESS = 50  # a pixel that is never brighter than this is unlit and its motion is ignored
MAX_BACKGROUNDS = 4  # videos whose tracking background is remembered, least recently used dropped first

Background = Tuple[np.ndarray, np.ndarray]  # (median gray, lit mask) at tracking size
_backgrounds: "OrderedDict[tuple, Background]" = OrderedDict()
_backgrounds_lock = threading.Lock()  # jobs and exports run in worker threads


def small_gray(frame: np.ndarray) -> np.ndarray:
    """The frame as motion_track compares it: TRACK_W wide, gray, blurred."""
    h, w = frame.shape[:2]
    small = cv2.resize(frame, (TRACK_W, max(1, int(h * TRACK_W / w))), interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), (5, 5), 0).astype(np.float32)


def _background_key(video_path: str, duration: float) -> tuple:
    """Changes when the file at the path is replaced or rewritten."""
    stat = os.stat(video_path)
    return os.path.abspath(video_path), stat.st_size, stat.st_mtime_ns, duration


def _build_background(grays: List[np.ndarray], min_brightness=TRACK_MIN_BRIGHTNESS) -> Background:
    stack = np.stack(grays)
    return np.median(stack, axis=0), stack.max(axis=0) > min_brightness


def _store_background(key: tuple, background: Background) -> None:
    with _backgrounds_lock:
        _backgrounds[key] = background
        _backgrounds.move_to_end(key)
        while len(_backgrounds) > MAX_BACKGROUNDS:
            _backgrounds.popitem(last=False)


def _stored_background(key: tuple) -> Optional[Background]:
    with _backgrounds_lock:
        found = _backgrounds.get(key)
        if found is not None:
            _backgrounds.move_to_end(key)
        return found


def motion_track(
    video_path: str, duration: float, start: float = 0.0, end: Optional[float] = None, seg_sec: float = 1.5,
    thresh=30, min_hits=2, min_brightness=TRACK_MIN_BRIGHTNESS,
) -> List[Optional[Box]]:
    """One motion box per `seg_sec` segment (None where a segment shows too little motion), as fractions of the frame
    like motion_box, but covering the whole spread of the moving subjects (two lions at opposite sides give a wide box,
    not just the larger one) and with no padding. The background is the median of an even probe of the video, kept
    in memory for the next call on the same file (compute_crop_box fills it too); each
    segment is then compared with it, streaming the frames, so memory does not grow with the length of the clip.
    Only [start, end) is tracked (default: all of it); segment i covers [start + i * seg_sec, start + (i + 1) * seg_sec)."""
    end = duration if end is None else min(end, duration)
    cap = cv2.VideoCapture(video_path)
    try:
        if not cap.isOpened():
            raise ValueError("Error opening video file")

        # the stored lit mask was made with the default brightness, so another value reads the frames itself
        reusable = min_brightness == TRACK_MIN_BRIGHTNESS
        key = _background_key(video_path, duration)
        stored = _stored_background(key) if reusable else None
        if stored is None:
            probe = [small_gray(f) for f in _probe_frames(cap, duration, TRACK_PROBE)]
            if len(probe) >= 4:
                stored = _build_background(probe, min_brightness)
                if reusable:
                    _store_background(key, stored)
        fps = cap.get(cv2.CAP_PROP_FPS)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        count = max(1, math.ceil((end - start) / seg_sec - 1e-9))
        if stored is None or not fps or fps <= 0 or total <= 0:
            return [None] * count
        background, lit = stored
        step = max(1, int(round(fps / TRACK_FPS)))
        hits = np.zeros(background.shape, np.int32)
        boxes: List[Optional[Box]] = []
        seg = 0

        def close_segment():
            mask = (hits >= min_hits).astype(np.uint8)
            mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
            if mask.sum() < 15:
                return None
            gh, gw = mask.shape
            x0, x1 = _span(mask.sum(axis=0), keep=0.1, gap=10**6)
            y0, y1 = _span(mask.sum(axis=1), keep=0.1, gap=10**6)
            return float(x0 / gw), float(y0 / gh), float(x1 / gw), float(y1 / gh)

        first = None
        for index, seconds in _grab_from(cap, start, fps):
            if first is None:
                if seconds <= _later_than(start, fps):
                    continue
                first = index
            t = seconds - start
            if t >= end - start - 1e-6:  # frame times are floats: one on a boundary belongs to what starts there
                break
            if (index - first) % step == 0:
                while seg < count - 1 and t >= (seg + 1) * seg_sec - 1e-6:
                    boxes.append(close_segment())
                    hits[:] = 0
                    seg += 1
                ok, frame = cap.retrieve()
                if ok and frame is not None:
                    gray = small_gray(frame)
                    hits += ((np.abs(gray - background) > thresh) & lit).astype(np.int32)
        boxes.append(close_segment())
        boxes += [None] * (count - len(boxes))
        return boxes
    finally:
        cap.release()


def compute_crop_box(video_path: str, duration: float) -> Optional[Box]:
    """Compute the crop box once per video. None means use the full frame."""
    cap = cv2.VideoCapture(video_path)
    try:
        if not cap.isOpened():
            raise ValueError("Error opening video file")
        # always read: the box must not depend on what ran before. The same frames give motion_track its background.
        key = _background_key(video_path, duration)
        grays: List[np.ndarray] = []
        box = motion_box(cap, duration, probe=TRACK_PROBE, on_frame=lambda f: grays.append(small_gray(f)))
        if len(grays) >= 4:
            _store_background(key, _build_background(grays))
    finally:
        cap.release()
    if box:
        logger.info("Crop box (x0,y0,x1,y1 fractions): %s", tuple(round(v, 3) for v in box))
    else:
        logger.info("Crop box: none, using the full frame")
    return box


def plan_windows(duration: float, window_sec: float, min_tail_sec: float = 2.0) -> List[Tuple[float, float]]:
    """Split [0, duration] into windows of window_sec; a tail shorter than min_tail_sec joins the previous window."""
    if duration <= 0 or window_sec <= 0:
        return []
    windows = []
    start = 0.0
    while start < duration:
        windows.append((start, min(start + window_sec, duration)))
        start += window_sec
    if len(windows) > 1 and windows[-1][1] - windows[-1][0] < min_tail_sec:
        tail = windows.pop()
        windows[-1] = (windows[-1][0], tail[1])
    return windows


def frame_count_for_window(start: float, end: float, max_frames: int) -> int:
    """Up to max_frames, but never more than about one per second of window."""
    return max(1, min(max_frames, math.ceil(end - start)))


def _frame_size(fw: int, fh: int, width: int) -> Tuple[int, int]:
    """Output size for a frame: `width` wide, but never more pixels than a 16:9 frame of that width. Image tokens grow
    with area, so a portrait phone clip at full width would overflow the model's context."""
    out_w, out_h = width, max(1, int(fh * width / fw))
    budget = width * width * 9 / 16
    if out_w * out_h > budget:
        scale = math.sqrt(budget / (out_w * out_h))
        out_w, out_h = max(1, int(out_w * scale)), max(1, int(out_h * scale))
    return out_w, out_h


def sample_window_frames(
    video_path: str,
    start: float,
    end: float,
    max_frames: int,
    width: int,
    box: Optional[Box] = None,
) -> List[Dict[str, Any]]:
    """Return evenly spaced frames from [start, end) as [{"timestamp", "image_data"}] (base64 JPEG).

    The same crop box is applied to every frame, then each frame is resized to `width` keeping its aspect ratio.
    """
    cap = cv2.VideoCapture(video_path)
    if not cap.isOpened():
        raise ValueError("Error opening video file")
    n = frame_count_for_window(start, end, max_frames)
    frames: List[Dict[str, Any]] = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS)
        if not fps or fps <= 0:
            raise UnusableVideo("The video has no usable frame rate, so it cannot be analyzed.")
        times = [start + (end - start) * (i + 0.5) / n for i in range(n)]
        # Seek to the first sample, then a forward pass: grab() skips the frames in between without converting them,
        # which is much cheaper than a keyframe seek and decode per sample.
        grabbed = _grab_from(cap, times[0], fps)
        for t in times:
            later_than = _later_than(t, fps)
            # any() stops at the first frame that is late enough; the next sample carries on from the frame after it
            found = any(seconds > later_than for _, seconds in grabbed)
            ok, frame = cap.retrieve() if found else (False, None)
            if not ok or frame is None:
                logger.warning("Frame read failed at %.2fs in window %.1f-%.1fs; keeping the %d frames read so far", t, start, end, len(frames))
                break
            if box:
                h, w = frame.shape[:2]
                x0, y0, x1, y1 = box
                frame = frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
            fh, fw = frame.shape[:2]
            out_w, out_h = _frame_size(fw, fh, width)
            frame = cv2.resize(frame, (out_w, out_h), interpolation=cv2.INTER_AREA)
            ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
            if ok:
                frames.append({"timestamp": round(t, 2), "image_data": base64.b64encode(buf).decode()})
    finally:
        cap.release()
    return frames
