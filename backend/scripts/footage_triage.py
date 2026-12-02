"""Footage triage (DECISIONS D27): sort a large folder of video into keep / drop / unsure in minutes.

    python scripts/footage_triage.py make <folder> --out <dir>
        reads <folder> (never writes there) and writes to <dir>: sheets/ (one contact sheet per video, a grid of 6 to 9
        small stills spread over its length), inventory.csv and index.html (the review page). Files are probed with
        ffprobe and stills are taken by seeking, so a file is never read whole. Sheets that already exist are kept
        (a rerun resumes), --force redraws them. Prints how long it took.
    python scripts/footage_triage.py summary <triage.csv>
        counts and minutes kept, dropped, unsure and not yet decided (minutes need inventory.csv beside triage.csv)

The page shows flags (audio only, short, name words, likely duplicate) and decides nothing: every file starts undecided.
Keys: k keep (lion dance), d drop (dragon, music only, other), u unsure; Shift+N writes a note; Save writes triage.csv
(path, decision, note). Nothing is ever dropped automatically.
"""
import argparse
import csv
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".m4v", ".webm", ".mts", ".m2ts", ".mpg", ".mpeg", ".wmv", ".flv", ".3gp", ".mxf"}
AUDIO_EXT = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg", ".wma"}
SHORT_SECONDS = 15.0
NAME_WORDS = ("dragon", "music", "drum", "hoco", "homecoming", "2026")
TILE_W, TILE_H, COLS = 356, 200, 3
FIELDS = ["sid", "path", "size_bytes", "duration_s", "video_codec", "width", "height", "fps", "audio_codec", "flags", "sheet"]
DECISIONS = {"keep": "k", "drop": "d", "unsure": "u"}
TIMEOUT = 120

Row = Dict[str, str]


# --- tools ---

def find_tool(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    if name == "ffmpeg":
        try:
            import imageio_ffmpeg
            return imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            pass
    raise SystemExit(f"{name} not found on PATH")


def probe(ffprobe: str, path: Path) -> Dict[str, object]:
    """Duration, size and stream facts of one file, from its header only. An unreadable file gives `error`."""
    try:
        done = subprocess.run([ffprobe, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                              capture_output=True, timeout=TIMEOUT)
        info = json.loads(done.stdout.decode("utf-8", "replace") or "{}")
    except (subprocess.TimeoutExpired, ValueError, OSError) as e:
        return {"error": f"ffprobe: {type(e).__name__}"}
    streams = info.get("streams") or []
    if done.returncode != 0 or not (streams or info.get("format")):
        return {"error": "ffprobe could not read the file"}
    video = next((s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float((info.get("format") or {}).get("duration") or (video or audio or {}).get("duration") or 0)
    except ValueError:
        duration = 0.0
    fps = ""
    if video:
        try:
            num, den = str(video.get("avg_frame_rate") or "0/1").split("/")
            fps = f"{float(num) / float(den):.2f}" if float(den) else ""
        except ValueError:
            fps = ""
    return {"duration": duration, "video": video, "audio": audio, "fps": fps}


def still(ffmpeg: str, path: Path, t: float) -> Optional[np.ndarray]:
    """One frame at t seconds (input seeking, scaled to fit a tile) or None."""
    cmd = [ffmpeg, "-v", "error", "-ss", f"{t:.3f}", "-i", str(path), "-frames:v", "1", "-an", "-sn",
           "-vf", f"scale={TILE_W}:{TILE_H}:force_original_aspect_ratio=decrease", "-f", "image2pipe", "-vcodec", "mjpeg", "-"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT).stdout
    except (subprocess.TimeoutExpired, OSError):
        return None
    if not out:
        return None
    return cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_COLOR)


def tile_count(duration: float) -> int:
    return 9 if duration >= 120 else 6


def contact_sheet(ffmpeg: str, path: Path, duration: float, dest: Path) -> int:
    """Write a grid of stills spread over the video to `dest` (JPEG); returns how many stills were real."""
    n = tile_count(duration)
    canvases, real = [], 0
    for i in range(n):
        frame = still(ffmpeg, path, duration * (i + 0.5) / n)
        canvas = np.full((TILE_H, TILE_W, 3), 40, np.uint8)
        if frame is not None:
            h, w = frame.shape[:2]
            y, x = (TILE_H - h) // 2, (TILE_W - w) // 2
            canvas[y:y + h, x:x + w] = frame
            real += 1
        cv2.putText(canvas, f"{int(duration * (i + 0.5) / n)}s", (6, TILE_H - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        canvases.append(canvas)
    rows = [np.hstack(canvases[r * COLS:(r + 1) * COLS]) for r in range((n + COLS - 1) // COLS)]
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(dest), np.vstack(rows), [cv2.IMWRITE_JPEG_QUALITY, 70]):
        raise SystemExit(f"Could not write {dest}")
    return real


# --- flags ---

def name_flags(rel: str) -> List[str]:
    low = rel.lower()
    return [f"name:{w}" for w in NAME_WORDS if w in low]


def duplicate_flags(rows: Sequence[Row]) -> Dict[str, str]:
    """sid -> 'dup:<other sids>' for files that share size and duration (to 0.01 s). Likely, not certain: no hashing."""
    groups: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    for r in rows:
        if r["size_bytes"] and r["duration_s"] and float(r["duration_s"]) > 0:
            groups[(r["size_bytes"], f"{float(r['duration_s']):.2f}")].append(r["sid"])
    return {sid: "dup:" + "+".join(o for o in sids if o != sid) for sids in groups.values() if len(sids) > 1 for sid in sids}


def file_flags(info: Dict[str, object], rel: str) -> List[str]:
    flags: List[str] = []
    if "error" in info:
        return ["unreadable"] + name_flags(rel)
    if not info["video"]:
        flags.append("audio_only")
    if 0 < float(info["duration"]) < SHORT_SECONDS:
        flags.append("short")
    return flags + name_flags(rel)


# --- make ---

def list_media(folder: Path) -> Tuple[List[Path], int]:
    """Media files under `folder`, sorted by relative path, and the count of other files (ignored)."""
    media, other = [], 0
    for p in sorted(folder.rglob("*"), key=lambda q: q.relative_to(folder).as_posix().lower()):
        if not p.is_file():
            continue
        if p.suffix.lower() in VIDEO_EXT | AUDIO_EXT:
            media.append(p)
        else:
            other += 1
    return media, other


def inside(child: Path, parent: Path) -> bool:
    child, parent = child.resolve(), parent.resolve()
    return child == parent or parent in child.parents


def process(ffprobe: str, ffmpeg: str, folder: Path, path: Path, sid: str, out: Path, force: bool) -> Row:
    rel = path.relative_to(folder).as_posix()
    st = path.stat()
    info = probe(ffprobe, path)
    flags = file_flags(info, rel)
    row: Row = {"sid": sid, "path": rel, "size_bytes": str(st.st_size), "duration_s": "", "video_codec": "", "width": "",
                "height": "", "fps": "", "audio_codec": "", "flags": "", "sheet": ""}
    if "error" not in info:
        v, a = info["video"] or {}, info["audio"] or {}
        row.update(duration_s=f"{float(info['duration']):.2f}", video_codec=str(v.get("codec_name", "")),
                   width=str(v.get("width", "")), height=str(v.get("height", "")), fps=str(info["fps"]),
                   audio_codec=str(a.get("codec_name", "")))
        if info["video"] and float(info["duration"]) > 0:
            key = hashlib.sha1(f"{rel}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()[:8]
            sheet = out / "sheets" / f"{sid}_{key}.jpg"
            if force or not sheet.is_file():
                if contact_sheet(ffmpeg, path, float(info["duration"]), sheet) == 0:
                    sheet.unlink(missing_ok=True)
                    flags.append("no_frames")
            if sheet.is_file():
                row["sheet"] = f"sheets/{sheet.name}"
    row["flags"] = " ".join(flags)
    return row


def make(folder: Path, out: Path, force: bool = False, workers: int = 4) -> List[Row]:
    folder = folder.resolve()
    if not folder.is_dir():
        raise SystemExit(f"{folder} is not a folder")
    if inside(out, folder):
        raise SystemExit("--out must be outside the footage folder (it is read-only)")
    if inside(out, REPO_DIR):
        raise SystemExit("--out must be outside the repo (no footage-derived files in the repo)")
    ffprobe, ffmpeg = find_tool("ffprobe"), find_tool("ffmpeg")
    started = time.monotonic()
    media, other = list_media(folder)
    out.mkdir(parents=True, exist_ok=True)
    width = max(4, len(str(len(media))))
    sids = [f"{n:0{width}d}" for n in range(1, len(media) + 1)]
    done = 0

    def work(args: Tuple[Path, str]) -> Row:
        nonlocal done
        row = process(ffprobe, ffmpeg, folder, args[0], args[1], out, force)
        done += 1
        if done % 25 == 0 or done == len(media):
            print(f"  {done} of {len(media)} files", flush=True)
        return row

    with ThreadPoolExecutor(max_workers=workers) as pool:
        rows = list(pool.map(work, zip(media, sids)))
    dups = duplicate_flags(rows)
    for r in rows:
        if r["sid"] in dups:
            r["flags"] = (r["flags"] + " " + dups[r["sid"]]).strip()
    write_csv(out / "inventory.csv", FIELDS, rows)
    (out / "index.html").write_text(render_page(rows, str(out)), encoding="utf-8")
    print(f"{len(rows)} media files ({other} other files ignored) in {folder}")
    print(f"Wrote {out / 'inventory.csv'}, {out / 'index.html'} and {sum(1 for r in rows if r['sheet'])} contact sheets")
    print(f"make took {time.monotonic() - started:.1f} s")
    return rows


def write_csv(path: Path, fields: List[str], rows: Sequence[Row]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_csv(path: Path) -> List[Row]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


# --- page ---

PAGE = r"""<!doctype html><meta charset="utf-8"><title>Footage triage</title>
<style>
body{font-family:sans-serif;max-width:1100px;margin:auto;padding:0 16px}
#sheet{width:100%;display:block;background:#111;min-height:120px}
#name{font-size:1.4em;margin:.4em 0;word-break:break-all}
#info{color:#444}
#flags{font-size:1.1em;min-height:1.4em;color:#a40}
#state{font-size:1.3em;min-height:1.4em}
#note{width:100%;font-size:1.1em}
kbd{border:1px solid #999;border-radius:3px;padding:0 5px}
</style>
<body>
<p><b id="count"></b> &nbsp; <span id="done"></span> &nbsp; <button id="save" style="font-size:1.2em">Save triage.csv</button> <span id="msg"></span></p>
<div id="name"></div>
<div id="info"></div>
<div id="flags"></div>
<img id="sheet" alt="contact sheet">
<div id="state"></div>
<p><kbd>k</kbd> keep (lion dance) <kbd>d</kbd> drop (dragon, music only, other) <kbd>u</kbd> unsure (each moves on).
<kbd>Backspace</kbd> or <kbd>&larr;</kbd> back, <kbd>&rarr;</kbd> forward, <kbd>Shift</kbd>+<kbd>N</kbd> note (<kbd>Enter</kbd> leaves it).
Flags are hints only; nothing is decided until you press a key.</p>
<p><input id="note" placeholder="optional note (Shift+N)" autocomplete="off"></p>
<script>
const ROWS = @@ROWS@@, FOLDER = @@FOLDER@@, STORE = "footage-triage-v2";
const WORDS = {k: "keep", d: "drop", u: "unsure"};
const el = id => document.getElementById(id);
let saved = {}; try { saved = JSON.parse(localStorage.getItem(STORE) || "{}"); } catch (e) {}
const get = id => saved[id] || {v: "", note: ""};
function put(id, change) { saved[id] = Object.assign({}, get(id), change); try { localStorage.setItem(STORE, JSON.stringify(saved)); } catch (e) {} }
let at = ROWS.findIndex(r => !get(r.path).v); if (at < 0) at = 0;
const mins = s => { s = Number(s); return s >= 3600 ? (s / 3600).toFixed(2) + " h" : s >= 60 ? (s / 60).toFixed(1) + " min" : s.toFixed(0) + " s"; };
function show() {
  const r = ROWS[at], s = get(r.path), n = {keep: 0, drop: 0, unsure: 0};
  ROWS.forEach(x => { const v = get(x.path).v; if (v) n[v]++; });
  el("count").textContent = (at + 1) + " of " + ROWS.length;
  el("done").textContent = (n.keep + n.drop + n.unsure) + " marked (keep " + n.keep + ", drop " + n.drop + ", unsure " + n.unsure + ")";
  el("name").textContent = r.path;
  el("info").textContent = [r.duration_s ? mins(r.duration_s) : "unknown length", (r.size_bytes / 1e6).toFixed(0) + " MB",
    r.width ? r.width + "x" + r.height : "no video", r.video_codec, r.audio_codec ? "audio " + r.audio_codec : "no audio"].filter(Boolean).join("  ");
  el("flags").textContent = r.flags ? "Flags: " + r.flags : "";
  el("sheet").style.display = r.sheet ? "block" : "none";
  if (r.sheet) el("sheet").src = r.sheet;
  el("state").textContent = "This file: " + (s.v || "not marked");
  el("note").value = s.note;
}
function go(i) { at = Math.min(Math.max(i, 0), ROWS.length - 1); show(); }
function mark(v) { put(ROWS[at].path, {v: v}); at = Math.min(at + 1, ROWS.length - 1); show(); }
el("note").addEventListener("input", e => put(ROWS[at].path, {note: e.target.value}));
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target === el("note")) { if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); e.target.blur(); } return; }
  const k = e.key.toLowerCase();
  if (k === "n" && e.shiftKey) { e.preventDefault(); show(); el("note").focus(); }
  else if (WORDS[k]) { e.preventDefault(); if (!e.repeat) mark(WORDS[k]); }
  else if (e.key === "Backspace" || e.key === "ArrowLeft") { e.preventDefault(); go(at - 1); }
  else if (e.key === "ArrowRight") { e.preventDefault(); go(at + 1); }
});
function csv() {
  const q = v => '"' + String(v).replace(/"/g, '""') + '"';
  const lines = ["path,decision,note"];
  ROWS.forEach(r => { const s = get(r.path); lines.push([q(r.path), s.v, q(s.note)].join(",")); });
  return "﻿" + lines.join("\r\n") + "\r\n";
}
el("save").onclick = async () => {
  el("save").blur();
  const msg = el("msg"), data = csv();
  try {
    const h = await window.showSaveFilePicker({suggestedName: "triage.csv", types: [{description: "CSV", accept: {"text/csv": [".csv"]}}]});
    const w = await h.createWritable(); await w.write(data); await w.close(); msg.textContent = "Saved. Make sure it replaced triage.csv in " + FOLDER; return;
  } catch (e) { if (e && e.name === "AbortError") return; }
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([data], {type: "text/csv"})); a.download = "triage.csv"; a.click();
  msg.textContent = "Downloaded triage.csv: move it to " + FOLDER + " (replace the old one).";
};
show();
</script></body>
"""


def _js(value: object) -> str:
    """JSON safe inside a <script> element (file names come from disk)."""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def render_page(rows: Sequence[Row], folder: str) -> str:
    """Rows carry facts and flags only: no decision field, so the page decides nothing until the owner presses a key."""
    keep = ("sid", "path", "size_bytes", "duration_s", "video_codec", "width", "height", "audio_codec", "flags", "sheet")
    slim = [{k: r[k] for k in keep} for r in rows]
    return PAGE.replace("@@ROWS@@", _js(slim)).replace("@@FOLDER@@", _js(folder))


# --- summary ---

def summarize(triage: Path) -> List[str]:
    rows = read_csv(triage)
    inv = triage.with_name("inventory.csv")
    seconds: Dict[str, float] = {}
    if inv.is_file():
        seconds = {r["path"]: float(r["duration_s"] or 0) for r in read_csv(inv)}
    classes = ["keep", "drop", "unsure", "undecided"]
    count = {c: 0 for c in classes}
    secs = {c: 0.0 for c in classes}
    unknown = 0
    for r in rows:
        d = (r.get("decision") or "").strip().lower()
        d = d if d in DECISIONS else "undecided"
        count[d] += 1
        if r["path"] in seconds:
            secs[d] += seconds[r["path"]]
        else:
            unknown += 1
    out = [f"{len(rows)} files in {triage}", "", "| decision | files | minutes |", "|---|---|---|"]
    for c in classes:
        out.append(f"| {c} | {count[c]} | {secs[c] / 60:.1f} |" if seconds else f"| {c} | {count[c]} | n/a |")
    out.append(f"| total | {len(rows)} | {sum(secs.values()) / 60:.1f} |" if seconds else f"| total | {len(rows)} | n/a |")
    if not seconds:
        out.append("(no inventory.csv beside triage.csv: minutes unknown)")
    elif unknown:
        out.append(f"({unknown} files are not in inventory.csv: their minutes are not counted)")
    if count["undecided"]:
        out.append(f"{count['undecided']} files are not decided yet")
    return out


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("make", help="probe the folder, draw contact sheets, write inventory.csv and index.html")
    mk.add_argument("folder", type=Path)
    mk.add_argument("--out", type=Path, required=True)
    mk.add_argument("--force", action="store_true", help="redraw sheets that already exist")
    mk.add_argument("--workers", type=int, default=4)
    sm = sub.add_parser("summary", help="counts and minutes per decision from a saved triage.csv")
    sm.add_argument("triage", type=Path)
    a = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a file name may hold a character the console lacks
    if a.cmd == "make":
        make(a.folder, a.out, a.force, a.workers)
    else:
        print("\n".join(summarize(a.triage)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
