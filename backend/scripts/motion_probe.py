"""Burst 5 motion eval (DECISIONS D35, docs/research/motion.md section c): owner move labels, a probe call and a scorer.
Eval only: never imported by backend/app. Everything it writes goes under logs/motion/ (git-ignored); the test clips
it cuts go next to the eval clips, outside the repo.

Run from the repo root with the venv's python:
    python backend/scripts/motion_probe.py windows --source <hoco2026.MOV>
        dev windows: the eval clips in eval/clips.txt, prepared as eval_commentary --prepared-dir does, split with
        plan_windows (20 windows). Test windows: the parts of the source outside the eval clips (TEST_RANGES), stopped
        if one overlaps an eval clip in docs/research/eval_set.md, cut with stream copy, prepared and split the same way.
        Writes logs/motion/windows.csv (wid, set, source, start, end) and one small H.264 mp4 per window in clips/.
    python backend/scripts/motion_probe.py page
        logs/motion/index.html: the owner's label page (never shows probe output); Save writes labels.csv.
    python backend/scripts/motion_probe.py probe --set dev [--limit N] [--name NAME]
        one schema-constrained call per window, frames exactly as eval_commentary.eval_clip takes them; writes
        logs/motion/runs/<name>/probe.csv and run.json. `--set test` also needs --confirm-test (D35: once per arm).
        With --facts opencv, movement facts measured by motion_facts.py (D36) are added as text before the frames.
        With --video 1fps (D37, not together with --facts) the window goes as one input_video part instead of the frames:
        cropped, 896 px wide, 1 fps, no audio. llama-server needs ffmpeg and ffprobe on PATH and is started with
        --video-fps 1; --server-video-args TEXT records its video arguments in run.json.
    python backend/scripts/motion_probe.py facts --set dev --name NAME
        no LLM: the same folder layout from motion_facts.py alone, facts.csv (every feature) and probe.csv (the move its
        fixed rule picks), so `score` works on it. `--set test` needs --confirm-test here too.
    python backend/scripts/motion_probe.py score --run NAME [--against BASELINE_RUN]
        hit rate and false-move rate with Wilson intervals; with --against, the difference (Newcombe), the dev gate and
        +20 check, or Rule M on test. Exits 1 until every window of the set is labeled.
"""
import argparse
import asyncio
import base64
import csv
import datetime
import hashlib
import html
import json
import re
import statistics
import subprocess
import sys
import tempfile
import time
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "scripts"))

import blind_review as br  # noqa: E402
import eval_backends  # noqa: E402
import eval_commentary as ev  # noqa: E402
import motion_facts as mf  # noqa: E402
import owner_pool as op  # noqa: E402

OUT_DIR = REPO_DIR / "logs" / "motion"
EVAL_SET_MD = REPO_DIR / "docs" / "research" / "eval_set.md"
PROMPT_FILE = BACKEND_DIR / "scripts" / "eval_arms" / "motion_probe.txt"
STORE = "motion-labels-s74"

# The parts of hoco2026.MOV outside the eval clips (motion.md section c), in seconds. Never used for tuning (D28).
TEST_RANGES: List[Tuple[float, float]] = [(35, 105), (140, 150), (185, 235), (270, 290)]
LIONS = ("blue", "yellow", "pink")
MOVES = ["step or travel", "rise", "drop", "small jump", "stunt lift or stack", "head shake or snaps", "bow",
         "prop pick-up or drop", "other"]
STILL = "still or asleep"
CLASSES = [STILL] + MOVES  # the 10 classes of D35
EMPTY, OFF = "empty", "off stage"
OPTIONS = CLASSES + [EMPTY, OFF]  # owner main move and probe answer
SECOND = CLASSES + ["none"]
NAMED = ["none", "super snaps", "non-stunt jumps", "6 looks (triangles)", "3 blinks", "heartbeats", "7-star", "head spin",
         "bows", "practice jump", "kick out", "clap kick", "yoshi", "half stack", "1 leg", "head set", "full stack",
         "sleeping lion", "waking lion", "other (see note)"]
WINDOW_FIELDS = ["wid", "set", "source", "start", "end"]
LABEL_FIELDS = ["wid", "set", "lion", "main", "second", "named", "note"]
PROBE_FIELDS = ["wid", "set", "lion", "probe_main", "schema_valid", "seconds", "prompt_tokens"]
VIDEO_FPS = 1  # D37
WINDOW_NOTE = "window"  # labels.csv rows with this in the lion column hold the window note only
GATE = Fraction(65, 100)  # D35: a dev baseline above this stops the burst
MARGIN = Fraction(20, 100)  # D35: dev +20 check and Rule M
MAX_EXTRA_FALSE = 2  # D35: Rule M allows false moves to rise by at most this many lion-windows
PROBE_SCHEMA = {
    "type": "json_schema",
    "json_schema": {
        "name": "motion",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {lion: {"type": "string", "enum": OPTIONS} for lion in LIONS},
            "required": list(LIONS),
            "additionalProperties": False,
        },
    },
}

Row = Dict[str, str]


def read_csv(path: Path) -> List[Row]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, fields: List[str], rows: Sequence[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# --- windows ---

def _seconds(text: str) -> float:
    m, s = text.split(":")
    return int(m) * 60 + float(s)


def eval_ranges(md: str) -> Dict[str, Tuple[float, float]]:
    """clip name -> (start, end) in the source, from the set table of eval_set.md (`| name | m:ss-m:ss | ... |`)."""
    out = {}
    for name, a, b in re.findall(r"^\|\s*(\S+)\s*\|\s*(\d+:\d\d)-(\d+:\d\d)\s*\|", md, flags=re.M):
        out[name] = (_seconds(a), _seconds(b))
    return out


def overlaps(test: Sequence[Tuple[float, float]], used: Dict[str, Tuple[float, float]]) -> List[str]:
    """Each test range that shares time with an eval clip (touching ends is not sharing)."""
    return [f"{a:g}-{b:g} s overlaps {name} ({c:g}-{d:g} s)"
            for a, b in test for name, (c, d) in sorted(used.items()) if a < d and c < b]


def plan(sources: Sequence[Tuple[str, str, float]], window_sec: float) -> List[Row]:
    """windows.csv rows for (set, prepared clip, duration) in order: plan_windows on each clip, wid d01.. / t01.."""
    from app.services import video_processor as vp

    rows: List[Row] = []
    count: Counter = Counter()
    for set_name, source, duration in sources:
        for start, end in vp.plan_windows(duration, window_sec):
            count[set_name] += 1
            rows.append({"wid": f"{set_name[0]}{count[set_name]:02d}", "set": set_name, "source": source,
                         "start": f"{start:.3f}", "end": f"{end:.3f}"})
    return rows


def find_ffmpeg() -> str:
    from app.services import export

    return export.resolve_ffmpeg()


def cut_command(ffmpeg: str, source: Path, start: float, end: float, dest: Path) -> List[str]:
    """Stream copy, as eval_set.md cut the eval clips (first video and first audio stream)."""
    return [ffmpeg, "-v", "error", "-y", "-ss", f"{start:g}", "-i", str(source), "-t", f"{end - start:g}",
            "-map", "0:v:0", "-map", "0:a:0", "-c", "copy", str(dest)]


def label_clip_command(ffmpeg: str, source: str, start: float, end: float, dest: Path) -> List[str]:
    """A small H.264 mp4 of one window with its audio, for the label page."""
    return [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-i", source, "-t", f"{end - start:.3f}",
            "-vf", "scale=-2:540", "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", str(dest)]


def video_clip_command(ffmpeg: str, source: str, start: float, end: float, box: Optional[Sequence[float]], width: int,
                       dest: Path) -> List[str]:
    """One window as the video arm sends it (D37): the probe's crop box, `width` px wide, H.264, no audio. The file itself
    is 1 fps because llama.cpp b13042 ignores --video-fps for Qwen3-VL projectors: it samples at 2 fps, but never more
    frames than the file has (mtmd_video_config_init in tools/mtmd/mtmd.cpp)."""
    filters = [f"fps={VIDEO_FPS}"]
    if box:
        x0, y0, x1, y1 = box
        filters.append(f"crop=iw*{x1 - x0:.6f}:ih*{y1 - y0:.6f}:iw*{x0:.6f}:ih*{y0:.6f}")
    filters.append(f"scale={width}:-2")
    return [ffmpeg, "-v", "error", "-y", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", source, "-an",
            "-vf", ",".join(filters), "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(dest)]


def run_ffmpeg(cmd: List[str]) -> None:
    done = subprocess.run(cmd, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"ffmpeg failed ({done.returncode}): {done.stderr.strip()[:500]}")


def test_clip_name(source: Path, start: float, end: float) -> str:
    return f"{source.stem}_test_{int(start):03d}-{int(end):03d}.mp4"


async def build_windows(source: Path, clips: List[str], eval_md: str, out: Path) -> List[Row]:
    from app.config import settings
    from app.services import video_processor as vp

    used = eval_ranges(eval_md)
    clash = overlaps(TEST_RANGES, used)
    if clash:
        raise SystemExit("A test range overlaps an eval clip; nothing was cut: " + "; ".join(clash))
    missing = [Path(c).stem for c in clips if Path(c).stem not in used]
    if missing:
        raise SystemExit(f"These eval clips have no source range in {EVAL_SET_MD.name}: {', '.join(missing)}")
    eval_dir = Path(clips[0]).parent
    ffmpeg = find_ffmpeg()
    sources: List[Tuple[str, str, float]] = []
    for clip in sorted(clips, key=lambda c: used[Path(c).stem][0]):
        prepared = await ev.prepare_clip(clip, eval_dir / "prepared")
        sources.append(("dev", prepared, vp.get_video_duration(prepared)))
    test_dir = eval_dir / "motion_test"
    test_dir.mkdir(parents=True, exist_ok=True)
    for start, end in TEST_RANGES:
        cut = test_dir / test_clip_name(source, start, end)
        if not cut.exists():
            print(f"  cutting {cut.name}", flush=True)
            part = cut.with_name(cut.stem + ".part.mp4")
            run_ffmpeg(cut_command(ffmpeg, source, start, end, part))
            part.replace(cut)
        print(f"  preparing {cut.name}", flush=True)
        prepared = await ev.prepare_clip(str(cut), test_dir / "prepared")
        sources.append(("test", prepared, vp.get_video_duration(prepared)))
    rows = plan(sources, settings.WINDOW_SECONDS)
    (out / "clips").mkdir(parents=True, exist_ok=True)
    for r in rows:
        dest = out / "clips" / f"{r['wid']}.mp4"
        if not dest.exists():
            part = dest.with_name(dest.stem + ".part.mp4")
            run_ffmpeg(label_clip_command(ffmpeg, r["source"], float(r["start"]), float(r["end"]), part))
            part.replace(dest)
    write_csv(out / "windows.csv", WINDOW_FIELDS, rows)
    sets = Counter(r["set"] for r in rows)
    print(f"{len(rows)} windows ({sets['dev']} dev, {sets['test']} test) in {out / 'windows.csv'}; label clips in {out / 'clips'}")
    return rows


# --- label page ---

def _select(cls: str, options: Sequence[str], blank: bool) -> str:
    opts = ([f'<option value="">choose</option>'] if blank else []) + [
        f'<option value="{html.escape(o)}">{html.escape(o)}</option>' for o in options]
    return f'<select class="{cls}">{"".join(opts)}</select>'


def _block(r: Row) -> str:
    start, end = float(r["start"]), float(r["end"])
    lions = "".join(
        f'<tr data-lion="{lion}"><th>{lion}</th><td>{_select("main", OPTIONS, True)}</td>'
        f'<td>{_select("second", SECOND, False)}</td><td>{_select("named", NAMED, False)}</td>'
        f'<td><input class="note" autocomplete="off"></td></tr>' for lion in LIONS)
    return (f'<section class="win" data-wid="{r["wid"]}" data-set="{r["set"]}">'
            f'<h2>{r["wid"]} <small>{r["set"]} &middot; {html.escape(Path(r["source"]).stem)} {start:.1f}-{end:.1f} s</small></h2>'
            f'<video src="clips/{r["wid"]}.mp4" controls loop preload="metadata"></video>'
            f'<p><button class="rate" data-rate="1">1x</button> <button class="rate" data-rate="0.5">0.5x</button></p>'
            f'<table><tr><th>lion</th><th>main move</th><th>second move</th><th>named move</th><th>note</th></tr>{lions}</table>'
            f'<p><input class="wnote" placeholder="window note (anything else)" autocomplete="off"></p></section>')


PAGE = r"""<!doctype html><meta charset="utf-8"><title>Motion labels s74</title>
<style>
body{font-family:sans-serif;max-width:1100px;margin:auto;padding:0 16px}
#bar{position:sticky;top:0;background:#fff;padding:6px 0;border-bottom:1px solid #ccc;z-index:1}
.win{border:2px solid #ddd;border-radius:6px;padding:8px 12px;margin:14px 0}
.win.done{border-color:#4a4}
video{width:100%;max-height:540px;background:#111}
table{border-collapse:collapse}td,th{padding:3px 6px;text-align:left}
.note,.wnote{width:100%}.wnote{width:60%}
small{color:#666;font-weight:normal}
</style>
<body>
<div id="bar"><b id="progress"></b> &nbsp; <button id="save">Save labels</button>
<label>Load labels.csv <input type="file" id="load" accept=".csv"></label> <span id="msg"></span></div>
<p>For each window and lion: the main move (the one that takes up most of the window), a second move if there is one,
a named move from the glossary if one happens, and a note. <b>empty</b>: the costume is on stage with nobody in it.
Progress is kept in this browser; Save writes labels.csv (save it over @@FOLDER_HTML@@\labels.csv).</p>
@@BLOCKS@@
<script>
const STORE = @@STORE@@, FIELDS = @@FIELDS@@, LIONS = @@LIONS@@, NOTE = @@NOTE@@, FOLDER = @@FOLDER@@;
const wins = Array.from(document.querySelectorAll(".win"));
let saved = {}; try { saved = JSON.parse(localStorage.getItem(STORE) || "{}"); } catch (e) {}
const get = (wid, who) => (saved[wid] || {})[who] || {};
function put(wid, who, field, value) {
  saved[wid] = saved[wid] || {}; saved[wid][who] = Object.assign({}, get(wid, who), {[field]: value});
  try { localStorage.setItem(STORE, JSON.stringify(saved)); } catch (e) {}
}
const done = wid => LIONS.every(l => get(wid, l).main);
function refresh() {
  wins.forEach(w => w.classList.toggle("done", done(w.dataset.wid)));
  document.getElementById("progress").textContent = wins.filter(w => done(w.dataset.wid)).length + " of " + wins.length + " windows labeled";
}
function fill() {
  wins.forEach(w => {
    const wid = w.dataset.wid;
    w.querySelectorAll("tr[data-lion]").forEach(tr => {
      const s = get(wid, tr.dataset.lion);
      tr.querySelector(".main").value = s.main || "";
      tr.querySelector(".second").value = s.second || "none";
      tr.querySelector(".named").value = s.named || "none";
      tr.querySelector(".note").value = s.note || "";
    });
    w.querySelector(".wnote").value = get(wid, NOTE).note || "";
  });
  refresh();
}
wins.forEach(w => {
  const wid = w.dataset.wid, video = w.querySelector("video");
  w.querySelectorAll(".rate").forEach(b => b.onclick = () => { video.playbackRate = Number(b.dataset.rate); video.play(); });
  w.querySelectorAll("tr[data-lion]").forEach(tr => ["main", "second", "named", "note"].forEach(f => {
    const input = tr.querySelector("." + f);
    input.addEventListener(f === "note" ? "input" : "change", () => { put(wid, tr.dataset.lion, f, input.value); refresh(); });
  }));
  w.querySelector(".wnote").addEventListener("input", e => put(wid, NOTE, "note", e.target.value));
});
function csv() {
  const q = v => '"' + String(v == null ? "" : v).replace(/"/g, '""') + '"';
  const lines = [FIELDS.join(",")];
  wins.forEach(w => {
    const wid = w.dataset.wid, set = w.dataset.set;
    LIONS.forEach(l => { const s = get(wid, l); lines.push([wid, set, l, q(s.main || ""), q(s.second || "none"), q(s.named || "none"), q(s.note || "")].join(",")); });
    const n = get(wid, NOTE).note; if (n) lines.push([wid, set, NOTE, "", "", "", q(n)].join(","));
  });
  return "﻿" + lines.join("\r\n") + "\r\n";
}
function parse(text) {
  const rows = []; let row = [], cell = "", quoted = false;
  text = text.replace(/^﻿/, "");
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) { if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else quoted = false; } else cell += c; }
    else if (c === '"') quoted = true;
    else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
    else cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  return rows;
}
document.getElementById("load").onchange = async e => {
  const file = e.target.files[0]; if (!file) return;
  const rows = parse(await file.text()), head = rows.shift() || [], at = f => head.indexOf(f);
  rows.forEach(r => {
    const wid = r[at("wid")], who = r[at("lion")]; if (!wid || !who) return;
    ["main", "second", "named", "note"].forEach(f => { if (r[at(f)]) put(wid, who, f, r[at(f)]); });
  });
  fill(); document.getElementById("msg").textContent = "Loaded " + file.name;
};
document.getElementById("save").onclick = async () => {
  const msg = document.getElementById("msg"), data = csv();
  try {
    const h = await window.showSaveFilePicker({suggestedName: "labels.csv", types: [{description: "CSV", accept: {"text/csv": [".csv"]}}]});
    const w = await h.createWritable(); await w.write(data); await w.close(); msg.textContent = "Saved. Make sure it replaced labels.csv in " + FOLDER; return;
  } catch (e) { if (e && e.name === "AbortError") return; }
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([data], {type: "text/csv"})); a.download = "labels.csv"; a.click();
  msg.textContent = "Downloaded labels.csv: move it to " + FOLDER + " (replace the old one).";
};
fill();
</script></body>
"""


def _js(value: object) -> str:
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def order_for_page(rows: List[Row]) -> List[Row]:
    """Dev windows first, then test; within a set, the order of windows.csv (clips in source time order)."""
    return [r for r in rows if r["set"] == "dev"] + [r for r in rows if r["set"] == "test"]


def render_page(rows: List[Row], folder: str) -> str:
    """The label page. It is built from windows.csv only, so no probe output can reach it."""
    blocks = "\n".join(_block(r) for r in order_for_page(rows))
    return (PAGE.replace("@@BLOCKS@@", blocks).replace("@@STORE@@", _js(STORE)).replace("@@FIELDS@@", _js(LABEL_FIELDS))
            .replace("@@LIONS@@", _js(list(LIONS))).replace("@@NOTE@@", _js(WINDOW_NOTE))
            .replace("@@FOLDER_HTML@@", html.escape(folder)).replace("@@FOLDER@@", _js(folder)))


def write_page(out: Path) -> Path:
    rows = read_csv(out / "windows.csv")
    page = out / "index.html"
    page.write_text(render_page(rows, str(out)), encoding="utf-8")
    print(f"{len(rows)} windows on {page}")
    return page


# --- probe ---

def prompt_text(path: Path = PROMPT_FILE) -> str:
    return path.read_text(encoding="utf-8").strip()


def prompt_hash(text: str) -> str:
    """Hash of the probe prompt and schema together, so a change to either starts a new group."""
    return hashlib.sha256((text + json.dumps(PROBE_SCHEMA, sort_keys=True)).encode("utf-8")).hexdigest()[:8]


def parse_answer(content: Optional[str]) -> Optional[Dict[str, str]]:
    """{lion: option} when the reply fits the schema exactly, else None."""
    try:
        data = json.loads(content or "")
    except ValueError:
        return None
    if not isinstance(data, dict) or set(data) != set(LIONS) or any(data[l] not in OPTIONS for l in LIONS):
        return None
    return {l: data[l] for l in LIONS}


async def probe_window(frames: List[Dict[str, Any]], start: float, end: float, system: str,
                       facts: str = "") -> Tuple[Optional[str], Optional[int]]:
    """One schema-constrained call in eval_commentary.get_facts' pattern: (reply text, prompt tokens). `facts` goes into
    the first text part, before the frames."""
    intro = f"These frames cover {start:.1f}s to {end:.1f}s." + (f"\n{facts}" if facts else "")
    content: List[Dict[str, object]] = [{"type": "text", "text": intro}]
    for frame in frames:
        content.append({"type": "text", "text": f"Frame at t={frame['timestamp']}s:"})
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{frame['image_data']}"}})
    return await ask(content, system)


async def probe_video_window(clip: bytes, start: float, end: float, system: str) -> Tuple[Optional[str], Optional[int]]:
    """The same call with the window as one video part (D37)."""
    return await ask([{"type": "text", "text": f"This video covers {start:.1f}s to {end:.1f}s."},
                      {"type": "input_video", "input_video": {"data": base64.b64encode(clip).decode()}}], system)


async def ask(content: List[Dict[str, object]], system: str) -> Tuple[Optional[str], Optional[int]]:
    from app.config import settings
    from app.services import llm

    response = await llm.llm_client.chat.completions.create(
        model=settings.LLM_MODEL,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": content}],
        temperature=0.2,
        max_tokens=200,
        response_format=PROBE_SCHEMA,
        extra_body={"chat_template_kwargs": {"enable_thinking": False}},
    )
    usage = getattr(response, "usage", None)
    return response.choices[0].message.content, getattr(usage, "prompt_tokens", None)


def served_model() -> str:
    import httpx

    from app.config import settings

    with httpx.Client(timeout=30.0) as http:
        return eval_backends.server_model_id(settings.LLM_BASE_URL, None, http)


async def run_probe(windows: List[Row], set_name: str, folder: Path, limit: Optional[int], facts: Optional[str] = None,
                    video: bool = False, server_video_args: Optional[str] = None) -> Dict[str, Any]:
    from app.config import settings
    from app.services import commentary
    from app.services import video_processor as vp

    chosen = [r for r in windows if r["set"] == set_name][:limit] if limit else [r for r in windows if r["set"] == set_name]
    system = prompt_text()
    info: Dict[str, Any] = {
        "name": folder.name, "set": set_name, "started": datetime.datetime.now().isoformat(timespec="seconds"),
        "commit": eval_backends.git_commit(), "prompt_file": PROMPT_FILE.name, "prompt_hash": prompt_hash(system),
        "model_id": served_model(), "base_url": settings.LLM_BASE_URL, "frames_per_window": settings.FRAMES_PER_WINDOW,
        "frame_width": settings.FRAME_WIDTH, "window_seconds": settings.WINDOW_SECONDS, "limit": limit,
        "windows": len(chosen), "temperature": 0.2,
    }
    if facts:
        info.update({"facts": facts, "facts_version": mf.facts_version()})
    if video:
        info.update({"input": f"video_{VIDEO_FPS}fps", "server_video_args": server_video_args,
                     "frames_per_window": round(settings.WINDOW_SECONDS * VIDEO_FPS)})
        ffmpeg = find_ffmpeg()
    folder.mkdir(parents=True, exist_ok=False)
    boxes: Dict[str, Any] = {}
    rows: List[Dict[str, Any]] = []
    secs: List[float] = []
    facts_secs: List[float] = []
    clip_secs: List[float] = []
    clip_bytes: List[int] = []
    errors: List[str] = []
    tokens: List[Optional[int]] = []
    valid = 0
    for r in chosen:
        source, start, end = r["source"], float(r["start"]), float(r["end"])
        if source not in boxes:  # once per source clip, as eval_clip does
            boxes[source] = vp.compute_crop_box(source, vp.get_video_duration(source))
        if video:
            began = time.monotonic()
            with tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / f"{r['wid']}.mp4"
                run_ffmpeg(video_clip_command(ffmpeg, source, start, end, boxes[source], settings.FRAME_WIDTH, dest))
                clip = dest.read_bytes()
            clip_secs.append(round(time.monotonic() - began, 2))
            clip_bytes.append(len(clip))
        else:
            frames = vp.sample_window_frames(source, start, end, settings.FRAMES_PER_WINDOW, settings.FRAME_WIDTH, boxes[source])
        text = ""
        if facts:
            began = time.monotonic()
            text = mf.facts_text(mf.window_features(source, start, end, boxes[source]))
            facts_secs.append(round(time.monotonic() - began, 2))
        began = time.monotonic()
        answer, prompt_tokens = None, None
        try:
            if video:
                content, prompt_tokens = await probe_video_window(clip, start, end, system)
            else:
                content, prompt_tokens = await probe_window(frames, start, end, system, text)
            answer = parse_answer(content)
        except Exception as exc:
            if commentary.is_unreachable(exc):
                raise
            errors.append(f"{r['wid']}: {type(exc).__name__}: {str(exc)[:500]}")  # the server's error text, never an answer
            print(f"  {r['wid']}: call failed ({type(exc).__name__})", file=sys.stderr)
        seconds = round(time.monotonic() - began, 1)
        secs.append(seconds)
        tokens.append(prompt_tokens)
        valid += answer is not None
        for lion in LIONS:
            rows.append({"wid": r["wid"], "set": set_name, "lion": lion, "probe_main": answer[lion] if answer else "",
                         "schema_valid": "yes" if answer else "no", "seconds": seconds, "prompt_tokens": prompt_tokens or ""})
        # Only validity and timing are printed: probe answers must not reach the owner before labeling (D35).
        print(f"  {r['wid']}: schema-valid {'yes' if answer else 'no'}, {seconds} s, prompt tokens {prompt_tokens}", flush=True)
        write_csv(folder / "probe.csv", PROBE_FIELDS, rows)
    known = [t for t in tokens if t is not None]
    info.update({"schema_valid": valid, "seconds_per_window": round(statistics.mean(secs), 1) if secs else None,
                 "seconds": secs, "prompt_tokens": tokens,
                 "prompt_tokens_mean": round(statistics.mean(known), 1) if known else None,
                 "finished": datetime.datetime.now().isoformat(timespec="seconds")})
    if facts:
        info.update({"facts_seconds": facts_secs, "facts_seconds_per_window": round(statistics.mean(facts_secs), 2) if facts_secs else None})
    if video:
        info.update({"clip_seconds": clip_secs, "clip_bytes": clip_bytes,
                     "clip_seconds_per_window": round(statistics.mean(clip_secs), 2) if clip_secs else None})
    if errors:
        info["errors"] = errors
    write_csv(folder / "probe.csv", PROBE_FIELDS, rows)
    (folder / "run.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(f"{valid} of {len(chosen)} windows schema-valid; {info['seconds_per_window']} s per window; in {folder}")
    return info


def run_facts(windows: List[Row], set_name: str, folder: Path) -> Dict[str, Any]:
    """The facts_rule arm: facts.csv, probe.csv and run.json in `folder`, from motion_facts.py alone. facts.csv stays in the
    run folder, next to the answers the owner must not open before labeling."""
    from app.services import video_processor as vp

    chosen = [r for r in windows if r["set"] == set_name]
    info: Dict[str, Any] = {
        "name": folder.name, "set": set_name, "arm": "facts_rule", "started": datetime.datetime.now().isoformat(timespec="seconds"),
        "commit": eval_backends.git_commit(), "model_id": "none (OpenCV rule)", "facts": "opencv",
        "facts_version": mf.facts_version(), "sample_fps": mf.SAMPLE_FPS, "windows": len(chosen),
    }
    folder.mkdir(parents=True, exist_ok=False)
    boxes: Dict[str, Any] = {}
    rows: List[Dict[str, Any]] = []
    features: List[Dict[str, Any]] = []
    secs: List[float] = []
    for r in chosen:
        source = r["source"]
        if source not in boxes:
            boxes[source] = vp.compute_crop_box(source, vp.get_video_duration(source))
        began = time.monotonic()
        found = mf.window_features(source, float(r["start"]), float(r["end"]), boxes[source])
        seconds = round(time.monotonic() - began, 2)
        secs.append(seconds)
        for lion in LIONS:
            features.append({"wid": r["wid"], "set": set_name, "lion": lion, **{k: round(v, 4) for k, v in found[lion].items()}})
            rows.append({"wid": r["wid"], "set": set_name, "lion": lion, "probe_main": mf.rule_move(found[lion]),
                         "schema_valid": "yes", "seconds": seconds, "prompt_tokens": ""})
        # Timing only, as in run_probe: features and rule moves must not reach the owner before labeling (D35).
        print(f"  {r['wid']}: {seconds} s", flush=True)
    info.update({"schema_valid": len(chosen), "seconds_per_window": round(statistics.mean(secs), 2) if secs else None,
                 "seconds": secs, "finished": datetime.datetime.now().isoformat(timespec="seconds")})
    write_csv(folder / "facts.csv", ["wid", "set", "lion", *mf.FEATURES], features)
    write_csv(folder / "probe.csv", PROBE_FIELDS, rows)
    (folder / "run.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    print(f"{len(chosen)} windows measured; {info['seconds_per_window']} s per window; in {folder}")
    return info


# --- scoring ---

def label_table(labels: List[Row]) -> Dict[Tuple[str, str], Row]:
    return {(r["wid"], r["lion"]): r for r in labels if r.get("lion") in LIONS}


def missing_labels(windows: List[Row], labels: List[Row], set_name: str) -> List[str]:
    """wid/lion pairs of the set without a valid main move."""
    table = label_table(labels)
    return [f"{w['wid']}/{lion}" for w in windows if w["set"] == set_name for lion in LIONS
            if (table.get((w["wid"], lion)) or {}).get("main", "").strip() not in OPTIONS]


def score(windows: List[Row], labels: List[Row], probe: List[Row], set_name: str) -> Dict[str, int]:
    """Per lion-window counts. Off stage is left out. A hit: the owner's main move is one of the 9 movement classes and
    the probe names it exactly. A false move: the owner labeled still or asleep, or empty, and the probe names a
    movement class."""
    table = label_table(labels)
    answers = {(r["wid"], r["lion"]): r.get("probe_main", "") for r in probe}
    c = Counter()
    for w in windows:
        if w["set"] != set_name:
            continue
        for lion in LIONS:
            owner = table[(w["wid"], lion)]["main"].strip()
            said = answers.get((w["wid"], lion), "")
            if owner == OFF:
                c["off_stage"] += 1
                continue
            if not said:
                c["no_answer"] += 1
            if owner in MOVES:
                c["moving"] += 1
                c["hits"] += said == owner
            else:  # still or asleep, or empty
                c["not_moving"] += 1
                c["false_moves"] += said in MOVES
    return {k: c[k] for k in ("moving", "hits", "not_moving", "false_moves", "off_stage", "no_answer")}


def constant_answer(windows: List[Row], labels: List[Row], set_name: str) -> Tuple[Optional[str], int, int]:
    """(class, its count, moving lion-windows): the movement class the owner gave as main move most often on the set,
    so the hits of always answering it. A tie goes to the first in MOVES. The class is None with no moving lion-window."""
    table = label_table(labels)
    mains = [table[(w["wid"], lion)]["main"].strip() for w in windows if w["set"] == set_name for lion in LIONS]
    c = Counter(m for m in mains if m in MOVES)
    moving = sum(c.values())
    if not moving:
        return None, 0, 0
    best = max(MOVES, key=lambda m: c[m])
    return best, c[best], moving


def _rate(k: int, n: int) -> str:
    if not n:
        return f"{k} of 0 (no lion-windows)"
    low, high = br.wilson(k, n)
    return f"{k} of {n} = {k / n:.1%} (Wilson 95% {low:.1%} to {high:.1%})"


def gate_stops(s: Dict[str, int]) -> bool:
    """D35: the baseline's dev hit rate above 65% stops the burst."""
    return bool(s["moving"]) and Fraction(s["hits"], s["moving"]) > GATE


def margin_reached(cand: Dict[str, int], base: Dict[str, int]) -> bool:
    """At least 20 points above the baseline, exact fractions (dev +20 check, and Rule M's first part)."""
    return Fraction(cand["hits"], cand["moving"]) - Fraction(base["hits"], base["moving"]) >= MARGIN


def rule_m(cand: Dict[str, int], base: Dict[str, int]) -> Tuple[bool, List[str]]:
    """D35 Rule M on the test set: +20 points, Newcombe interval of the difference above 0, false moves up by at most 2."""
    reasons = []
    if not margin_reached(cand, base):
        reasons.append("the hit rate is less than 20 points above the baseline")
    if not op.newcombe(cand["hits"], cand["moving"], base["hits"], base["moving"])[0] > 0:
        reasons.append("the Newcombe interval of the difference does not lie above 0")
    if cand["false_moves"] - base["false_moves"] > MAX_EXTRA_FALSE:
        reasons.append(f"false moves rose by more than {MAX_EXTRA_FALSE}")
    return not reasons, reasons


def named_counts(labels: List[Row], wids: set) -> Counter:
    return Counter(r["named"] for r in labels if r.get("lion") in LIONS and r["wid"] in wids and r.get("named") not in ("", "none", None))


def report(windows: List[Row], labels: List[Row], runs: Dict[str, Tuple[Dict[str, Any], List[Row]]], name: str,
           against: Optional[str]) -> Tuple[int, List[str]]:
    """(exit code, report lines). `runs` maps a run name to (run.json, probe.csv rows)."""
    info = runs[name][0]
    set_name = info["set"]
    missing = missing_labels(windows, labels, set_name)
    if missing:
        return 1, [f"{len(missing)} {set_name} lion-windows have no main move in labels.csv (first: {', '.join(missing[:5])}); label them all before scoring"]
    set_wids = {w["wid"] for w in windows if w["set"] == set_name}
    for run in [name] + ([against] if against else []):
        got = {r["wid"] for r in runs[run][1]}
        if runs[run][0]["set"] != set_name:
            return 2, [f"run {run} is on the {runs[run][0]['set']} set, not {set_name}"]
        if got != set_wids:
            return 1, [f"run {run} covers {len(got & set_wids)} of the {len(set_wids)} {set_name} windows; score only full runs"]
    s = {run: score(windows, labels, runs[run][1], set_name) for run in [name] + ([against] if against else [])}
    out = [f"# Motion probe {name} ({set_name} set)", "",
           f"- model {info.get('model_id')}, commit {info.get('commit')}, prompt {info.get('prompt_hash')}, "
           f"{info.get('frames_per_window')} frames at {info.get('frame_width')} px per window", "",
           "| run | hit rate (moving lion-windows) | false moves (still or asleep, or empty) | off stage, left out | no answer |",
           "|---|---|---|---|---|"]
    for run, c in s.items():
        out.append(f"| {run} | {_rate(c['hits'], c['moving'])} | {_rate(c['false_moves'], c['not_moving'])} | {c['off_stage']} | {c['no_answer']} |")
    answer, k, moving = constant_answer(windows, labels, set_name)
    out += ["", (f'- constant answer (always "{answer}", picked with the labels in view: a reference point, not a usable '
                 f"method): {_rate(k, moving)}") if moving else "- constant answer: no moving lion-windows, so there is none"]
    base = s[against] if against else s[name]
    out += ["", f"- dev gate (D35, baseline run 1 above 65% stops the burst), read on {against or name}: " + (
        ("STOP" if gate_stops(base) else "go on") if set_name == "dev" else "applies to the dev set only")]
    if against:
        cand = s[name]
        if cand["moving"] and base["moving"]:
            diff = Fraction(cand["hits"], cand["moving"]) - Fraction(base["hits"], base["moving"])
            low, high = op.newcombe(cand["hits"], cand["moving"], base["hits"], base["moving"])
            out.append(f"- difference, {name} minus {against}: {op._points(float(diff))} points; Newcombe 95% {op._points(low)} to {op._points(high)} points")
            out.append(f"- false moves, {name} minus {against}: {cand['false_moves'] - base['false_moves']:+d} lion-windows")
            if set_name == "dev":
                out.append(f"- dev +20 check (reaches the test run): {'yes' if margin_reached(cand, base) else 'no'}")
            else:
                won, reasons = rule_m(cand, base)
                out.append("- Rule M (run 1 decides; run 2 must point the same way): " + ("WIN" if won else "no win: " + "; ".join(reasons)))
        else:
            out.append("- no moving lion-windows: no difference")
    counts = named_counts(labels, set_wids)
    out += ["", "## Named moves (owner labels, counts only)", ""]
    out += [f"- {n}: {counts[n]}" for n in NAMED if counts[n]] or ["- none labeled"]
    return 0, out


def load_run(runs_dir: Path, name: str) -> Tuple[Dict[str, Any], List[Row]]:
    folder = runs_dir / name
    if not (folder / "run.json").is_file():
        raise SystemExit(f"No run {name} in {runs_dir}")
    return json.loads((folder / "run.json").read_text(encoding="utf-8")), read_csv(folder / "probe.csv")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=OUT_DIR, help="output folder (default logs/motion)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("windows", help="cut and prepare the test clips, plan dev and test windows, write label clips")
    w.add_argument("--source", type=Path, required=True, help="the full performance video the eval clips came from")
    w.add_argument("--clips", type=Path, default=ev.CLIPS_FILE, help="the eval clip list (default eval/clips.txt)")
    sub.add_parser("page", help="write the owner's label page")
    p = sub.add_parser("probe", help="one probe call per window")
    p.add_argument("--set", choices=("dev", "test"), required=True)
    p.add_argument("--name", help="run name (default: a timestamp)")
    p.add_argument("--limit", type=int, help="only the first N windows of the set (smoke runs; score refuses partial runs)")
    arm = p.add_mutually_exclusive_group()
    arm.add_argument("--facts", choices=("opencv",), help="add movement facts measured by motion_facts.py to the input (D36)")
    arm.add_argument("--video", choices=(f"{VIDEO_FPS}fps",), help="send each window as one video part instead of frames (D37)")
    p.add_argument("--server-video-args", help="with --video: llama-server's video arguments, recorded in run.json")
    p.add_argument("--confirm-test", action="store_true", help="required with --set test: each arm is probed on test once (D35)")
    f = sub.add_parser("facts", help="the OpenCV facts and the fixed rule's move per lion, no LLM (D36)")
    f.add_argument("--set", choices=("dev", "test"), required=True)
    f.add_argument("--name", required=True, help="run name")
    f.add_argument("--confirm-test", action="store_true", help="required with --set test: each arm is probed on test once (D35)")
    s = sub.add_parser("score", help="hit rate, false moves and the D35 checks")
    s.add_argument("--run", required=True)
    s.add_argument("--against", help="the baseline run to compare with")
    s.add_argument("--labels", type=Path, help="labels.csv (default <out>/labels.csv)")
    a = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    if a.cmd == "windows":
        if not a.source.is_file():
            print(f"Source not found: {a.source}", file=sys.stderr)
            return 2
        clips = ev.parse_clip_list(a.clips.read_text(encoding="utf-8")) if a.clips.exists() else []
        if not clips:
            print(f"No eval clips listed in {a.clips}", file=sys.stderr)
            return 2
        asyncio.run(build_windows(a.source, clips, EVAL_SET_MD.read_text(encoding="utf-8"), a.out))
        return 0
    if a.cmd == "page":
        write_page(a.out)
        return 0
    if a.cmd in ("probe", "facts"):
        if a.set == "test" and not a.confirm_test:
            print("Refusing --set test without --confirm-test: the test windows are probed once per arm, in the test session (D35).", file=sys.stderr)
            return 2
        name = a.name or datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        folder = a.out / "runs" / name
        if folder.exists():
            print(f"{folder} already exists; pick another --name", file=sys.stderr)
            return 2
        windows = read_csv(a.out / "windows.csv")
        if a.cmd == "facts":
            run_facts(windows, a.set, folder)
        else:
            asyncio.run(run_probe(windows, a.set, folder, a.limit, a.facts, bool(a.video), a.server_video_args))
        return 0
    labels_path = a.labels or a.out / "labels.csv"
    if not labels_path.is_file():
        print(f"No labels at {labels_path}: label the windows (index.html) and save labels.csv first")
        return 1
    runs = {n: load_run(a.out / "runs", n) for n in [a.run] + ([a.against] if a.against else [])}
    code, lines = report(read_csv(a.out / "windows.csv"), read_csv(labels_path), runs, a.run, a.against)
    text = "\n".join(lines) + "\n"
    print(text)
    if code == 0:
        target = a.out / "runs" / a.run / (f"score_vs_{a.against}.md" if a.against else "score.md")
        target.write_text(text, encoding="utf-8")
        print(f"Wrote {target}")
    return code


if __name__ == "__main__":
    sys.exit(main())
