"""Teacher data for distillation (DECISIONS D28): kept footage -> segments -> frames -> the 35B's hype commentary -> JSONL.

    python scripts/teacher_data.py plan                  # triage.csv -> plan.json; prints the group table and the split
    python scripts/teacher_data.py frames --part pilot   # local only: JPEGs per segment, timed
    python scripts/teacher_data.py run --part pilot --base-url <vLLM URL>/v1    # paid: stops the Modal app at the end
    python scripts/teacher_data.py check                 # the pilot's schema-valid rate and what looks systematic
    python scripts/teacher_data.py frames --part rest
    python scripts/teacher_data.py run --part rest --base-url <vLLM URL>/v1
    python scripts/teacher_data.py dataset               # dataset.jsonl and failed.jsonl
    python scripts/teacher_data.py report                # every measured number

Everything is written under --out (default Downloads/maneframe_distill), never in the repo or the footage folder, which is
only read. Only frames leave this PC. Segments already prepared or answered are kept, so a rerun resumes.

A segment is its own clip: up to 2 minutes cut from one file and converted as the app converts an upload (a file the app
would not convert is cut losslessly, so its pixels are unchanged), then the app's own crop box, windows and frames, with
times from the segment's start. Teacher requests go through the app's own analyze_window and eval_backends' modal_vllm path.
"""
import argparse
import asyncio
import base64
import contextvars
import datetime
import hashlib
import json
import math
import random
import re
import subprocess
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
for folder in (str(BACKEND_DIR), str(BACKEND_DIR / "scripts")):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import eval_backends  # noqa: E402
from footage_triage import inside, read_csv  # noqa: E402

DOWNLOADS = Path(r"C:\Users\ryanp\Downloads")
FOOTAGE = DOWNLOADS / "maneframe_videos"
TRIAGE = DOWNLOADS / "maneframe_triage" / "triage.csv"
OUT = DOWNLOADS / "maneframe_distill"

EVAL_SOURCE = "img_3655.mov"
EXCLUDED_NOTE = re.compile(r"eval|2026 hoco|hoco 2026|homecoming 2026", re.IGNORECASE)
EVENT_MERGES = {
    "childrens fairyland": "children fairyland",
    "wedding performance": "wedding",
    "high school performance": "high school",
    "duc vien": "duc vien mid autumn festival",
    "2026 vsa culture show": "2026 culture show",
}
MIN_SECONDS = 10.0  # shorter files, and shorter left-overs of a file, are skipped
SEGMENT_SECONDS = 120.0
WINDOW_SECONDS = 10.0
TOTAL_MINUTES = 300.0
PILOT_WINDOWS = 360
SPLIT_SEED = 66
VALIDATION_SHARE = (0.12, 0.18)
STYLE = "hype"
EXPECTED_PROMPT_HASH = "5d0d5557"
EXPECTED_SETTINGS = {"WINDOW_SECONDS": 10.0, "FRAMES_PER_WINDOW": 6, "FRAME_WIDTH": 896}
TEACHER_ARM = "teacher_s66"
MODAL_APP = "maneframe-vllm"
PRICES = (0.001261, 0.001386)  # USD per H200 second: s64's price, and Modal's on 2026-12-02 ($4.99 an hour)
SPEND_LIMIT = 10.0
MAX_PREP_HOURS = 6.0
MIN_VALID_RATE = 0.90
MAX_TRANSPORT_FAILURES = 3  # segments lost to transport errors before a run gives up
ASSUMED_COLD_START = 236.1  # s64, used only before this session has its own measurement
ASSUMED_WINDOW_SECONDS = 2.65

Row = Dict[str, str]


# --- paths and files ---

def check_out(out: Path, footage: Path) -> Path:
    out, footage = out.resolve(), footage.resolve()
    if inside(out, REPO_DIR):
        raise SystemExit("--out must be outside the repo (no footage-derived files in the repo)")
    if inside(out, footage):
        raise SystemExit("--out must be outside the footage folder (it is read-only)")
    return out


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    part.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def append_jsonl(path: Path, row: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def read_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# --- selection ---

def event_key(note: str) -> str:
    """Lowercase, punctuation removed, spaces collapsed, then the fixed merges."""
    text = re.sub(r"[^\w\s]|_", "", note.lower())
    text = " ".join(text.split())
    return EVENT_MERGES.get(text, text)


def group_key(event: str) -> str:
    """The event without 4-digit years, so its editions share one group."""
    return " ".join(re.sub(r"\b\d{4}\b", " ", event).split()) or event


def exclusion(row: Row) -> Optional[str]:
    """Why a row is not used, or None."""
    note = (row.get("note") or "").strip()
    if (row.get("decision") or "").strip().lower() != "keep":
        return "not keep"
    if Path(row["path"]).name.lower() == EVAL_SOURCE:
        return "eval source"
    if EXCLUDED_NOTE.search(" ".join(note.split())):
        return "excluded note"
    if not note or not event_key(note):
        return "no note"
    return None


def select_files(rows: Sequence[Row], seconds: Dict[str, float]) -> Tuple[List[Dict[str, Any]], Counter]:
    """The usable kept files ordered by path, and how many rows were left out and why."""
    files: List[Dict[str, Any]] = []
    left_out: Counter = Counter()
    for row in sorted(rows, key=lambda r: r["path"]):
        why = exclusion(row)
        if why is None and seconds.get(row["path"], 0.0) < MIN_SECONDS:
            why = "under 10 s"
        if why:
            left_out[why] += 1
            continue
        event = event_key(row["note"])
        files.append({
            "path": row["path"], "note": row["note"], "event": event, "group": group_key(event),
            "seconds": seconds[row["path"]],
        })
    return files, left_out


def cap_for(minutes: Iterable[float], total: float = TOTAL_MINUTES) -> float:
    """The largest c with sum(min(m, c)) <= total (the largest group's minutes when everything fits)."""
    ordered = sorted(minutes)
    if not ordered:
        return 0.0
    left = total
    for i, m in enumerate(ordered):
        share = left / (len(ordered) - i)
        if m >= share:
            return share
        left -= m
    return ordered[-1]


def file_segments(seconds: float) -> List[Tuple[float, float]]:
    """(start, length) of the 2-minute segments of one file; a left-over under MIN_SECONDS is skipped."""
    if seconds < MIN_SECONDS:
        return []
    if seconds < SEGMENT_SECONDS:
        return [(0.0, round(seconds, 2))]
    out, start = [], 0.0
    while seconds - start >= MIN_SECONDS:
        out.append((start, round(min(SEGMENT_SECONDS, seconds - start), 2)))
        start += SEGMENT_SECONDS
    return out


def window_count(seconds: float) -> int:
    from app.services import video_processor as vp

    return len(vp.plan_windows(seconds, WINDOW_SECONDS))


def segment_id(path: str, start: float) -> str:
    return f"{hashlib.sha256(path.encode('utf-8')).hexdigest()[:10]}_{int(start):05d}"


def group_segments(files: Sequence[Dict[str, Any]], quota_seconds: float) -> List[Dict[str, Any]]:
    """Segments of one group, round-robin over its files in path order, until the quota is met. The segment that would
    pass the quota is cut to what is left, in whole windows."""
    queues = [(f, file_segments(f["seconds"])) for f in sorted(files, key=lambda f: f["path"])]
    out: List[Dict[str, Any]] = []
    left = quota_seconds
    for turn in range(max((len(q) for _, q in queues), default=0)):
        for f, queue in queues:
            if turn >= len(queue):
                continue
            start, length = queue[turn]
            if length > left + 1e-6:
                length = math.floor((left + 1e-6) / WINDOW_SECONDS) * WINDOW_SECONDS
            if length < MIN_SECONDS:
                return out
            out.append({
                "id": segment_id(f["path"], start), "path": f["path"], "event": f["event"], "group": f["group"],
                "start": start, "seconds": length, "windows": window_count(length),
            })
            left -= length
    return out


def choose_validation(windows: Dict[str, int], seed: int = SPLIT_SEED, share: Tuple[float, float] = VALIDATION_SHARE) -> List[str]:
    """Whole groups in a seeded order, skipping one that would pass the upper bound, until the lower bound is reached."""
    total = sum(windows.values())
    order = sorted(windows)
    random.Random(seed).shuffle(order)
    chosen: List[str] = []
    held = 0
    for group in order:
        if held >= share[0] * total:
            break
        if held + windows[group] <= share[1] * total:
            chosen.append(group)
            held += windows[group]
    if not share[0] * total <= held <= share[1] * total:
        raise SystemExit(f"No whole-group split holds {share[0]:.0%} to {share[1]:.0%} of {total} windows (got {held})")
    return sorted(chosen)


def pilot_order(segments: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """The first segment of each group (groups by name), then the second of each, and so on."""
    out: List[Dict[str, Any]] = []
    for turn in range(max((len(s) for s in segments.values()), default=0)):
        out += [segments[g][turn] for g in sorted(segments) if turn < len(segments[g])]
    return out


def mark_pilot(ordered: Sequence[Dict[str, Any]], windows: int = PILOT_WINDOWS) -> None:
    """Whole segments from the front until `windows` is reached; the last one may pass it by a few windows."""
    held = 0
    for seg in ordered:
        seg["part"] = "pilot" if held < windows else "rest"
        if held < windows:
            held += seg["windows"]


def make_plan(rows: Sequence[Row], seconds: Dict[str, float]) -> Dict[str, Any]:
    files, left_out = select_files(rows, seconds)
    by_group: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for f in files:
        by_group[f["group"]].append(f)
    kept = {g: sum(f["seconds"] for f in fs) / 60 for g, fs in by_group.items()}
    cap = cap_for(kept.values())
    segments = {g: group_segments(fs, min(kept[g], cap) * 60) for g, fs in by_group.items()}
    windows = {g: sum(s["windows"] for s in segs) for g, segs in segments.items()}
    validation = set(choose_validation(windows))
    ordered = pilot_order(segments)
    mark_pilot(ordered)
    for seg in ordered:
        seg["split"] = "validation" if seg["group"] in validation else "train"
    return {
        "cap_minutes": cap, "left_out": dict(sorted(left_out.items())), "files": len(files),
        "groups": [{
            "group": g, "events": sorted({f["event"] for f in by_group[g]}), "files": len(by_group[g]),
            "kept_min": kept[g], "selected_min": sum(s["seconds"] for s in segments[g]) / 60, "windows": windows[g],
            "split": "validation" if g in validation else "train",
        } for g in sorted(by_group)],
        "segments": ordered,
    }


def audit_plan(plan: Dict[str, Any], rows: Sequence[Row]) -> List[str]:
    """Rule violations in a finished plan, checked against triage.csv itself rather than the selection code."""
    notes = {r["path"]: ((r.get("decision") or "").strip().lower(), (r.get("note") or "").strip()) for r in rows}
    bad = []
    for seg in plan["segments"]:
        decision, note = notes.get(seg["path"], ("missing", ""))
        low = note.lower()
        if decision != "keep" or not note or "img_3655" in seg["path"].lower() or "eval" in low \
                or ("2026" in low and ("hoco" in low or "homecoming" in low)):
            bad.append(f"{seg['path']}: decision {decision!r}, note {note!r}")
    return bad


def format_plan(plan: Dict[str, Any]) -> str:
    lines = ["| group | files | kept min | selected min | windows | split |", "|---|---|---|---|---|---|"]
    for g in plan["groups"]:
        lines.append(f"| {g['group']} | {g['files']} | {g['kept_min']:.1f} | {g['selected_min']:.1f} | {g['windows']} | {g['split']} |")
    segs = plan["segments"]
    total = sum(g["windows"] for g in plan["groups"])
    val = [g for g in plan["groups"] if g["split"] == "validation"]
    pilot = [s for s in segs if s["part"] == "pilot"]
    held = sum(g["windows"] for g in val)
    lines += [
        "",
        f"c = {plan['cap_minutes']:.3f} min; {len(plan['groups'])} groups; {plan['files']} files usable, "
        f"{len({s['path'] for s in segs})} used; left out: {plan['left_out']}",
        f"selected: {total} windows, {sum(s['seconds'] for s in segs) / 60:.1f} min, {len(segs)} segments",
        f"pilot: {sum(s['windows'] for s in pilot)} windows, {sum(s['seconds'] for s in pilot) / 60:.1f} min, {len(pilot)} segments",
        f"validation: {held} windows ({held / total:.1%}) in {len(val)} groups: {', '.join(g['group'] for g in val)}",
    ]
    return "\n".join(lines)


# --- frames ---

def probe_source(path: Path, ffmpeg: str) -> Dict[str, Any]:
    """What the app's conversion step looks at, from the source file."""
    from app.services import transcode
    from app.services import video_processor as vp

    done = subprocess.run([ffmpeg, "-hide_banner", "-nostdin", "-i", str(path)], capture_output=True, timeout=120)
    text = done.stderr.decode("utf-8", "replace")
    codec, rotation = transcode.parse_probe(text)
    size, hdr = transcode.parse_size(text), transcode.is_hdr(text)
    readable = not vp.is_video_corrupt(str(path))
    return {
        "codec": codec, "rotation": rotation, "size": size, "hdr": hdr, "fps": transcode.parse_fps(text),
        "convert": transcode.needs_transcode(codec, rotation, readable, size, hdr),
    }


def cut_command(ffmpeg: str, source: Path, start: float, seconds: float, probe: Dict[str, Any], dest: Path) -> List[str]:
    """Cut one segment: the app's own conversion (transcode.normalize_video) when it would convert the file, else lossless."""
    from app.services import transcode

    command = [ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}",
               "-i", str(source), "-map", "0:v:0", "-an", "-sn", "-dn"]
    if probe["convert"]:
        command += [
            "-vf", transcode.build_video_filter(probe["fps"], probe["hdr"]),
            "-c:v", "libx264", "-crf", str(transcode.TRANSCODE_CRF), "-preset", "veryfast", "-pix_fmt", "yuv420p",
            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
        ]
    else:
        command += ["-c:v", "libx264", "-qp", "0", "-preset", "ultrafast"]
    return command + ["-f", "mp4", str(dest)]


def cut_segment(source: Path, start: float, seconds: float, dest: Path) -> Dict[str, Any]:
    from app.services import export

    ffmpeg = export.resolve_ffmpeg()
    probe = probe_source(source, ffmpeg)
    done = subprocess.run(cut_command(ffmpeg, source, start, seconds, probe, dest), capture_output=True, timeout=3600)
    if done.returncode != 0 or not dest.is_file():
        raise RuntimeError("ffmpeg could not cut the segment: " + done.stderr.decode("utf-8", "replace")[-300:])
    return probe


def prepare_segment(seg: Dict[str, Any], footage: Path, out: Path, clock: Callable[[], float] = time.monotonic) -> Dict[str, Any]:
    """Frames of one segment as JPEG files plus index.json (kept if it is already there)."""
    from app.config import settings
    from app.services import video_processor as vp

    folder = out / "frames" / seg["id"]
    index = folder / "index.json"
    if index.exists():
        return read_json(index)
    began = clock()
    folder.mkdir(parents=True, exist_ok=True)
    clip = out / "tmp" / f"{seg['id']}.mp4"
    clip.parent.mkdir(parents=True, exist_ok=True)
    try:
        probe = cut_segment(footage / seg["path"], seg["start"], seg["seconds"], clip)
        cut_done = clock()
        duration = vp.get_video_duration(str(clip))
        box = vp.compute_crop_box(str(clip), duration)
        windows = []
        size = 0
        for i, (start, end) in enumerate(vp.plan_windows(duration, settings.WINDOW_SECONDS)):
            entries = []
            for j, frame in enumerate(vp.sample_window_frames(
                    str(clip), start, end, settings.FRAMES_PER_WINDOW, settings.FRAME_WIDTH, box)):
                name = f"w{i:02d}_f{j}.jpg"
                data = base64.b64decode(frame["image_data"])
                (folder / name).write_bytes(data)
                size += len(data)
                entries.append({"timestamp": frame["timestamp"], "file": f"frames/{seg['id']}/{name}"})
            windows.append({"index": i, "start": start, "end": end, "frames": entries})
    finally:
        clip.unlink(missing_ok=True)
    result = {
        "segment": seg["id"], "path": seg["path"], "source": probe, "duration": duration, "box": box, "windows": windows,
        "jpeg_bytes": size, "cut_seconds": round(cut_done - began, 2), "seconds": round(clock() - began, 2),
    }
    write_json(index, result)
    return result


def project_hours(wall_seconds: float, footage_seconds: float, total_footage_seconds: float) -> float:
    """Hours the whole selection would take at the measured pace."""
    return wall_seconds / footage_seconds * total_footage_seconds / 3600


def prepare_part(plan: Dict[str, Any], part: str, footage: Path, out: Path, workers: int = 4) -> Dict[str, Any]:
    """Prepare every missing segment of one part, timed; appends the timing to prep.jsonl."""
    todo = [s for s in plan["segments"] if s["part"] == part and not (out / "frames" / s["id"] / "index.json").exists()]
    began = time.monotonic()
    errors: List[Dict[str, str]] = []
    done: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(prepare_segment, s, footage, out): s for s in todo}
        for future in as_completed(futures):
            seg = futures[future]
            try:
                done.append(future.result())
                print(f"  {len(done)}/{len(todo)} {seg['path']} +{seg['start']:.0f}s: {done[-1]['seconds']} s", flush=True)
            except Exception as exc:
                errors.append({"segment": seg["id"], "path": seg["path"], "error": f"{type(exc).__name__}: {str(exc)[:300]}"})
                print(f"  FAILED {seg['path']} +{seg['start']:.0f}s: {exc}", file=sys.stderr, flush=True)
    wall = time.monotonic() - began
    seconds = sum(d["duration"] for d in done)
    total = sum(s["seconds"] for s in plan["segments"])
    entry = {
        "part": part, "workers": workers, "segments": len(done), "windows": sum(len(d["windows"]) for d in done),
        "footage_seconds": round(seconds, 1), "wall_seconds": round(wall, 1), "errors": errors,
        "wall_seconds_per_footage_hour": round(wall / seconds * 3600, 1) if seconds else None,
        "projected_hours_total": round(project_hours(wall, seconds, total), 3) if seconds else None,
        "date": datetime.date.today().isoformat(),
    }
    if todo:
        append_jsonl(out / "prep.jsonl", entry)
    return entry


# --- teacher ---

def validate_answer(raw: str, schema: Dict[str, Any]) -> Optional[str]:
    """Why the raw answer does not satisfy the app's commentary schema, or None."""
    quips_schema = schema["json_schema"]["schema"]["properties"]["quips"]
    try:
        data = json.loads(raw)
    except ValueError as exc:
        return f"not JSON: {exc}"
    if not isinstance(data, dict) or set(data) != {"seen", "quips"}:
        return "the keys are not exactly seen and quips"
    if not isinstance(data["seen"], str):
        return "seen is not a string"
    if not isinstance(data["quips"], list):
        return "quips is not a list"
    if len(data["quips"]) > quips_schema["maxItems"]:
        return f"more than {quips_schema['maxItems']} quips"
    for quip in data["quips"]:
        if not isinstance(quip, dict) or set(quip) != {"t", "text"}:
            return "a quip's keys are not exactly t and text"
        t = quip["t"]
        if isinstance(t, bool) or not isinstance(t, (int, float)) or not math.isfinite(t):
            return "a quip's t is not a number"
        if not isinstance(quip["text"], str):
            return "a quip's text is not a string"
    return None


def relative_messages(messages: List[Dict[str, Any]], files: List[str]) -> List[Dict[str, Any]]:
    """The messages as sent, with each image replaced by the relative path of its JPEG (same order)."""
    names = iter(files)
    out = []
    for message in messages:
        content = message["content"]
        if isinstance(content, list):
            content = [
                {"type": "image_url", "image_url": {"url": next(names)}} if part["type"] == "image_url" else dict(part)
                for part in content
            ]
        out.append({"role": message["role"], "content": content})
    if next(names, None) is not None:
        raise ValueError("fewer images in the request than frames")
    return out


_exchange: "contextvars.ContextVar[Optional[List[Dict[str, Any]]]]" = contextvars.ContextVar("exchange", default=None)


class Tap:
    """Stands outside eval_backends' RecordingClient and keeps each request and its raw answer for the current window."""

    def __init__(self, inner: Any):
        self.inner = inner
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs: Any) -> Any:
        response = await self.inner.chat.completions.create(**kwargs)
        kept = _exchange.get()
        if kept is not None:
            choice = response.choices[0]
            usage = getattr(response, "usage", None)
            kept.append({
                "messages": kwargs["messages"], "raw": choice.message.content or "",
                "finish_reason": getattr(choice, "finish_reason", None), "model": getattr(response, "model", None),
                "prompt_tokens": getattr(usage, "prompt_tokens", None),
                "completion_tokens": getattr(usage, "completion_tokens", None),
            })
        return response


class TransportFailure(Exception):
    """A window got no answer (not a bad answer); its segment is not stored."""


def load_frames(window: Dict[str, Any], out: Path) -> List[Dict[str, Any]]:
    return [
        {"timestamp": f["timestamp"], "image_data": base64.b64encode((out / f["file"]).read_bytes()).decode()}
        for f in window["frames"]
    ]


async def answer_window(window: Dict[str, Any], context: Any, label: str, out: Path) -> Dict[str, Any]:
    """One window through the app's analyze_window, with its raw answer. Updates the context as the app does."""
    from app.services import commentary, llm

    record: Dict[str, Any] = {"index": window["index"], "start": window["start"], "end": window["end"], "ok": False}
    frames = load_frames(window, out)
    if not frames:
        return {**record, "error": "no frames"}
    kept: List[Dict[str, Any]] = []
    _exchange.set(kept)
    began = time.monotonic()
    error: Optional[str] = None
    for attempt in range(2):  # as commentary.analyze_window_with_retry, without sampling again
        try:
            result = await llm.analyze_window(
                frames, window["start"], window["end"], context.quips, label=label, earlier_seen=context.seen, style=STYLE)
            context.update(result)
            break
        except llm.LLMOutputError as exc:
            error = f"unusable answer: {exc}"
            break
        except eval_backends.SchemaRequired:
            raise
        except Exception as exc:
            fatal = getattr(exc, "status_code", None) in eval_backends.FATAL_STATUSES
            if attempt or fatal or commentary.is_unreachable(exc):
                raise TransportFailure(f"{type(exc).__name__}: {str(exc)[:300]}") from exc
            record["transport_retry"] = f"{type(exc).__name__}: {str(exc)[:300]}"
    record["seconds"] = round(time.monotonic() - began, 2)
    record["attempts"] = len(kept)
    last = kept[-1]
    record.update({k: last[k] for k in ("raw", "finish_reason", "model", "prompt_tokens", "completion_tokens")})
    record["rejected"] = [k["raw"] for k in kept[:-1]]
    error = error or validate_answer(last["raw"], llm.response_format())
    if error:
        return {**record, "error": error}
    return {**record, "ok": True, "messages": relative_messages(last["messages"], [f["file"] for f in window["frames"]])}


async def answer_segment(seg: Dict[str, Any], out: Path, meta: Dict[str, Any]) -> Dict[str, Any]:
    """The windows of one segment in order; the context starts empty."""
    from app.services import commentary

    index = read_json(out / "frames" / seg["id"] / "index.json")
    context = commentary.Continuity()
    began = time.monotonic()
    windows = []
    for window in index["windows"]:
        windows.append(await answer_window(window, context, f"{seg['id']} window {window['index'] + 1}", out))
    result = {**meta, "segment": seg["id"], "seconds": round(time.monotonic() - began, 2), "windows": windows}
    write_json(out / "answers" / f"{seg['id']}.json", result)
    return result


# --- cost ---

def gpu_cost(gpu_seconds: float, prices: Sequence[float] = PRICES) -> Dict[str, float]:
    return {f"{p:.6f}": round(gpu_seconds * p, 6) for p in prices}


def session_gpu_seconds(session: Dict[str, Any]) -> float:
    """First request to scale-down. Without a recorded stop: the last reply plus the idle window."""
    end = session.get("stopped")
    if end is None:
        end = session["last_reply"] + 120.0
    return end - session["first_request"]


def spent_usd(sessions: Sequence[Dict[str, Any]], price: float = max(PRICES)) -> float:
    return sum(session_gpu_seconds(s) for s in sessions) * price


def projected_usd(spent: float, gpu_so_far: float, windows_left: int, seconds_per_window: float, price: float = max(PRICES)) -> float:
    """Session spend if the windows that are left take the given wall seconds each."""
    return spent + (gpu_so_far + windows_left * seconds_per_window) * price


def over_limit(usd: float, limit: float = SPEND_LIMIT) -> bool:
    return usd > limit


def stop_modal_app(run: Callable[..., Any] = subprocess.run) -> bool:
    """`modal app stop`; True when Modal accepted it. The CLI prints Unicode, so its output is forced to UTF-8."""
    import os

    done = run([sys.executable, "-m", "modal", "app", "stop", MODAL_APP, "--yes"], capture_output=True, timeout=180,
               env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    if done.returncode != 0:
        print("WARNING: modal app stop failed, stop it by hand: " + (done.stderr or b"").decode("utf-8", "replace")[-300:], file=sys.stderr)
    return done.returncode == 0


def gate_rest(plan: Dict[str, Any], out: Path) -> Optional[str]:
    """Why the rest must not be prepared or run, or None."""
    timing = [p for p in read_jsonl(out / "prep.jsonl") if p["part"] == "pilot" and p["projected_hours_total"] is not None]
    if not timing:
        return "the pilot's frame preparation has not been timed"
    # several pilot entries only when a rerun prepared what was missing: judge them together
    wall, seconds = sum(p["wall_seconds"] for p in timing), sum(p["footage_seconds"] for p in timing)
    hours = project_hours(wall, seconds, sum(s["seconds"] for s in plan["segments"]))
    if hours > MAX_PREP_HOURS:
        return f"frame preparation projects to {hours:.1f} h, over {MAX_PREP_HOURS:g} h"
    stats = answer_stats(plan, out, "pilot")
    if stats["segments"] < stats["segments_planned"]:
        return f"the pilot has {stats['segments']} of {stats['segments_planned']} segments answered"
    if stats["valid_rate"] < MIN_VALID_RATE:
        return f"the pilot's schema-valid rate is {stats['valid_rate']:.1%}, under {MIN_VALID_RATE:.0%}"
    return None


async def run_segments(
    todo: Sequence[Dict[str, Any]], out: Path, meta: Dict[str, Any], concurrency: int, spent: float, first_request: float,
    now: Callable[[], float] = time.time,
) -> Dict[str, Any]:
    """Segments in plan order, `concurrency` at a time. Stops starting new ones when the projected spend passes the limit,
    when several segments are lost to transport errors, or when a request was refused."""
    total = sum(s["windows"] for s in todo)
    began = now()
    state: Dict[str, Any] = {"windows": 0, "lost": [], "stopped_because": None, "last_reply": began}
    pending = list(todo)

    async def worker() -> None:
        while pending and state["stopped_because"] is None:
            seg = pending.pop(0)
            try:
                result = await answer_segment(seg, out, meta)
            except TransportFailure as exc:
                state["lost"].append({"segment": seg["id"], "error": str(exc)})
                print(f"  {seg['id']} lost: {exc}", file=sys.stderr, flush=True)
                if len(state["lost"]) >= MAX_TRANSPORT_FAILURES:
                    state["stopped_because"] = f"{len(state['lost'])} segments lost to transport errors"
                continue
            except Exception as exc:
                state["stopped_because"] = f"{type(exc).__name__}: {str(exc)[:300]}"
                print(f"  {seg['id']} stopped the run: {exc}", file=sys.stderr, flush=True)
                return
            state["windows"] += len(result["windows"])
            state["last_reply"] = now()
            pace = (state["last_reply"] - began) / state["windows"]
            usd = projected_usd(spent, state["last_reply"] - first_request, max(0, total - state["windows"]), pace)
            bad = sum(1 for w in result["windows"] if not w["ok"])
            print(f"  {state['windows']}/{total} windows, {pace:.2f} s/window, projected ${usd:.2f}"
                  + (f", {bad} failed in {seg['id']}" if bad else ""), flush=True)
            if over_limit(usd):
                state["stopped_because"] = f"projected spend ${usd:.2f} is over ${SPEND_LIMIT:g}"

    await asyncio.gather(*(worker() for _ in range(concurrency)))
    return state


def run_part(plan: Dict[str, Any], part: str, out: Path, base_url: str, concurrency: int, keep_up: bool = False) -> int:
    from app.services import llm

    check_settings()
    if part == "rest":
        problem = gate_rest(plan, out)
        if problem:
            raise SystemExit("Not running the rest: " + problem)
    todo = [s for s in plan["segments"] if s["part"] == part and not (out / "answers" / f"{s['id']}.json").exists()]
    missing = [s["id"] for s in todo if not (out / "frames" / s["id"] / "index.json").exists()]
    if missing:
        print(f"WARNING: {len(missing)} segments have no frames and are left out", file=sys.stderr)
        todo = [s for s in todo if s["id"] not in set(missing)]
    if not todo:
        print("Nothing to run")
        return 0
    spent = spent_usd(read_jsonl(out / "sessions.jsonl"))
    planned = sum(s["windows"] for s in todo)
    before = projected_usd(spent, ASSUMED_COLD_START, planned, ASSUMED_WINDOW_SECONDS)
    print(f"{len(todo)} segments, {planned} windows; spent ${spent:.2f}, projected ${before:.2f} at {ASSUMED_WINDOW_SECONDS} s/window")
    if over_limit(before):
        raise SystemExit(f"Not running: projected spend ${before:.2f} is over ${SPEND_LIMIT:g}")

    spec = eval_backends.resolve_backend("modal_vllm", base_url)
    arm = eval_backends.ArmRun(TEACHER_ARM, spec, eval_backends.git_commit(), max(PRICES))
    arm.install()
    llm.llm_client = Tap(llm.llm_client)
    first_request = time.time()
    session: Dict[str, Any] = {"part": part, "concurrency": concurrency, "commit": arm.commit, "first_request": first_request,
                               "date": datetime.date.today().isoformat()}
    state: Dict[str, Any] = {"last_reply": first_request, "windows": 0, "lost": [], "stopped_because": "the server never became ready"}
    try:
        arm.start()
        session["cold_start_seconds"] = round(arm.cold_start or 0.0, 1)
        session["ready"] = time.time()
        meta = {
            "part": part, "teacher_model": arm.model_id, "teacher_revision": eval_backends.VLLM_REVISION,
            "quantization": arm.quantization, "server_version": arm.server.get("server_version"), "commit": arm.commit,
            "prompt_hash": llm.prompt_hash(STYLE), "concurrency": concurrency,
        }
        state = asyncio.run(run_segments(todo, out, meta, concurrency, spent, first_request))
    finally:
        session.update({"last_reply": state["last_reply"], "windows": state["windows"], "lost": state["lost"],
                        "stopped_because": state["stopped_because"], "calls": len(arm.calls),
                        "failed_calls": [c for c in arm.calls if not c.get("ok")],
                        "calls_without_schema": sum(1 for c in arm.calls if c.get("ok") and not c.get("schema_sent"))})
        if not keep_up and stop_modal_app():
            session["stopped"] = time.time()
        append_jsonl(out / "sessions.jsonl", session)
    print(f"GPU {session_gpu_seconds(session):.1f} s: {gpu_cost(session_gpu_seconds(session))}; lost segments: {len(state['lost'])}")
    if state["stopped_because"]:
        print("STOPPED: " + state["stopped_because"], file=sys.stderr)
        return 3
    return 0


def check_settings() -> None:
    """backend/.env must not change what the dataset holds."""
    from app.config import settings

    wrong = {k: getattr(settings, k) for k, v in EXPECTED_SETTINGS.items() if getattr(settings, k) != v}
    if wrong or not settings.LLM_JSON_SCHEMA:
        raise SystemExit(f"Settings differ from D28's: {wrong or 'LLM_JSON_SCHEMA is off'}")


# --- results ---

def answers(plan: Dict[str, Any], out: Path, part: Optional[str] = None) -> List[Tuple[Dict[str, Any], Dict[str, Any]]]:
    """(segment, stored answer) for the answered segments in plan order."""
    found = []
    for seg in plan["segments"]:
        path = out / "answers" / f"{seg['id']}.json"
        if (part is None or seg["part"] == part) and path.exists():
            found.append((seg, read_json(path)))
    return found


def answer_stats(plan: Dict[str, Any], out: Path, part: Optional[str] = None) -> Dict[str, Any]:
    """Counts over stored answers; the hints at the end are what a systematic fault would show up in."""
    found = answers(plan, out, part)
    windows = [w for _, a in found for w in a["windows"]]
    good = [w for w in windows if w["ok"]]
    parsed = [(w, json.loads(w["raw"])) for w in good]
    texts = [" ".join(q["text"].lower().split()) for _, d in parsed for q in d["quips"]]
    timed = [w["seconds"] for w in windows if "seconds" in w]
    return {
        "segments": len(found), "segments_planned": sum(1 for s in plan["segments"] if part is None or s["part"] == part),
        "windows": len(windows), "valid": len(good), "failed": len(windows) - len(good),
        "valid_rate": len(good) / len(windows) if windows else 0.0,
        "errors": dict(Counter(re.sub(r"[0-9a-f]{10}_\d{5} window \d+", "<window>", w["error"]) for w in windows if not w["ok"])),
        "retried_answers": sum(1 for w in windows if w.get("attempts", 1) > 1),
        "transport_retries": sum(1 for w in windows if "transport_retry" in w),
        "window_seconds_mean": round(sum(timed) / len(timed), 2) if timed else None,
        "quips_per_window": dict(sorted(Counter(len(d["quips"]) for _, d in parsed).items())),
        "finish_reasons": dict(Counter(str(w.get("finish_reason")) for w in windows)),
        "prompt_tokens_max": max((w["prompt_tokens"] for w in windows if w.get("prompt_tokens")), default=None),
        "completion_tokens_max": max((w["completion_tokens"] for w in windows if w.get("completion_tokens")), default=None),
        "lines": len(texts), "distinct_lines": len(set(texts)),
        "empty_seen": sum(1 for _, d in parsed if not d["seen"].strip()),
        "quips_outside_window": sum(1 for w, d in parsed for q in d["quips"] if not w["start"] <= q["t"] <= w["end"]),
    }


def dataset_rows(seg: Dict[str, Any], answer: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(training examples, failed windows) of one answered segment."""
    rows, failed = [], []
    for w in answer["windows"]:
        meta = {
            "file": seg["path"], "event": seg["event"], "group": seg["group"], "segment": seg["id"],
            "segment_start": seg["start"], "window": w["index"], "window_start": w["start"], "window_end": w["end"],
            "split": seg["split"], "part": answer["part"], "teacher_model": answer["teacher_model"],
            "teacher_revision": answer["teacher_revision"], "prompt_hash": answer["prompt_hash"], "commit": answer["commit"],
            "attempts": w.get("attempts"),
        }
        if w["ok"]:
            rows.append({"messages": w["messages"] + [{"role": "assistant", "content": w["raw"]}], "metadata": meta})
        else:
            failed.append({"error": w["error"], "raw": w.get("raw"), "rejected": w.get("rejected"), "metadata": meta})
    return rows, failed


def write_dataset(plan: Dict[str, Any], out: Path) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    failed: List[Dict[str, Any]] = []
    for seg, answer in answers(plan, out):
        good, bad = dataset_rows(seg, answer)
        rows += good
        failed += bad
    for name, items in (("dataset.jsonl", rows), ("failed.jsonl", failed)):
        part = out / (name + ".part")
        part.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in items), encoding="utf-8")
        part.replace(out / name)
    count = Counter(r["metadata"]["split"] for r in rows)
    groups = {s: sorted({r["metadata"]["group"] for r in rows if r["metadata"]["split"] == s}) for s in ("train", "validation")}
    frames = [p for p in (out / "frames").rglob("*.jpg")]
    return {
        "examples": len(rows), "failed": len(failed), "train": count["train"], "validation": count["validation"],
        "train_groups": len(groups["train"]), "validation_groups": groups["validation"],
        "dataset_bytes": (out / "dataset.jsonl").stat().st_size, "frames": len(frames),
        "frame_bytes": sum(p.stat().st_size for p in frames),
        "prompt_hashes": sorted({r["metadata"]["prompt_hash"] for r in rows}),
        "commits": sorted({r["metadata"]["commit"] for r in rows}),
    }


def report(plan: Dict[str, Any], out: Path) -> str:
    sessions = read_jsonl(out / "sessions.jsonl")
    lines = [format_plan(plan), "", "Frame preparation:"]
    lines += ["  " + json.dumps(p) for p in read_jsonl(out / "prep.jsonl")]
    for part in ("pilot", "rest", None):
        lines += ["", f"Answers ({part or 'all'}): " + json.dumps(answer_stats(plan, out, part))]
    lines += ["", "GPU sessions:"]
    for s in sessions:
        seconds = session_gpu_seconds(s)
        inference = s["last_reply"] - s["ready"] if "ready" in s else 0.0
        pace = f"{inference / s['windows']:.3f}" if s["windows"] else "n/a"
        lines.append(
            f"  {s['part']}: {s['windows']} windows, concurrency {s['concurrency']}, cold start {s.get('cold_start_seconds')} s, "
            f"ready to last reply {inference:.1f} s ({pace} s/window), GPU {seconds:.1f} s, cost {gpu_cost(seconds)}, "
            f"stop {'recorded' if 'stopped' in s else 'NOT recorded (last reply + 120 s)'}, calls {s['calls']}, "
            f"failed calls {len(s['failed_calls'])}, without schema {s['calls_without_schema']}, lost {len(s['lost'])}")
    total = sum(session_gpu_seconds(s) for s in sessions)
    lines.append(f"  total GPU {total:.1f} s, cost {gpu_cost(total)} (CPU, memory and egress not included)")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("cmd", choices=["plan", "frames", "run", "check", "dataset", "report"])
    parser.add_argument("--part", choices=["pilot", "rest"], default="pilot")
    parser.add_argument("--base-url", help="run: the vLLM endpoint, ending in /v1")
    parser.add_argument("--concurrency", type=int, default=4, choices=range(1, 5), help="run: segments in flight at once")
    parser.add_argument("--workers", type=int, default=4, help="frames: segments prepared at once")
    parser.add_argument("--keep-up", action="store_true", help="run: do not stop the Modal app at the end")
    parser.add_argument("--triage", type=Path, default=TRIAGE)
    parser.add_argument("--footage", type=Path, default=FOOTAGE)
    parser.add_argument("--out", type=Path, default=OUT)
    a = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    out = check_out(a.out, a.footage)
    plan_file = out / "plan.json"
    if a.cmd == "plan":
        check_settings()
        rows = read_csv(a.triage)
        seconds = {r["path"]: float(r["duration_s"] or 0) for r in read_csv(a.triage.with_name("inventory.csv"))}
        plan = make_plan(rows, seconds)
        bad = audit_plan(plan, rows)
        if bad:
            raise SystemExit("The plan breaks the selection rules:\n" + "\n".join(bad))
        if plan_file.exists() and read_json(plan_file) != plan and (out / "answers").exists():
            raise SystemExit("The plan differs from the one already answered; use another --out")
        write_json(plan_file, plan)
        print(format_plan(plan))
        from app.services import llm

        current = llm.prompt_hash(STYLE)
        print(f"prompt hash {current}" + ("" if current == EXPECTED_PROMPT_HASH else f" (expected {EXPECTED_PROMPT_HASH}: the prompt changed)"))
        return 0
    plan = read_json(plan_file)
    if a.cmd == "frames":
        check_settings()
        if a.part == "rest":
            problem = gate_rest(plan, out)
            if problem:
                raise SystemExit("Not preparing the rest: " + problem)
        entry = prepare_part(plan, a.part, a.footage, out, a.workers)
        print(json.dumps(entry, indent=1))
        if a.part == "pilot" and (entry["projected_hours_total"] or 0) > MAX_PREP_HOURS:
            print(f"STOP: over {MAX_PREP_HOURS:g} h for the whole selection; run the pilot only", file=sys.stderr)
            return 3
        return 0
    if a.cmd == "run":
        if not a.base_url:
            raise SystemExit("run needs --base-url <vLLM endpoint>/v1")
        return run_part(plan, a.part, out, a.base_url, a.concurrency, a.keep_up)
    if a.cmd == "check":
        print(json.dumps(answer_stats(plan, out, "pilot"), indent=1))
        problem = gate_rest(plan, out)
        print("STOP: " + problem if problem else "The pilot passes the gates; read some answers before going on")
        return 3 if problem else 0
    if a.cmd == "dataset":
        print(json.dumps(write_dataset(plan, out), indent=1, ensure_ascii=False))
        return 0
    print(report(plan, out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
