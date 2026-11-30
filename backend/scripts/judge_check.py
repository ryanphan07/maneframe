"""Check the grounding judge against the owner (D22, D23). --tag picks the check: s61 (default; the session judge under
rubric v3) or s62 (fresh subagents under rubric v4, two passes).

    python scripts/judge_check.py sample    freeze the stratified sample as eval/judge_check_<tag>.csv (sid, pool, pool_id, clip, t)
    python scripts/judge_check.py packet --tag s62
                                            write logs/grounding/judge_check/s62/judge_packet/: the s61 and s62 samples
                                            shuffled together as j1..j120 (strips/, lines.csv, map.csv). The two judge
                                            passes add verdicts_A.txt and verdicts_B.txt there
    python scripts/judge_check.py insample --tag s62
                                            the s62 numbers that need no new owner ratings, also written to insample.md
    python scripts/judge_check.py make      write logs/grounding/judge_check/<tag>/: strips/, index.html (the owner rates here,
                                            from the strip only), sheet.csv (owner columns empty) and key.csv (sid -> the
                                            judge's call, pass A for s62; do not open it before rating)
    python scripts/judge_check.py report    agreement of the rated sheet.csv with the judge, also written to report.md;
                                            exits 1 until all 60 lines are rated
    python scripts/judge_check.py retest    the rubric v3 judge against itself on lines it judged in more than one pool
Only rubric v3 pools are sampled. A line is one clip + t + text; the earliest pool's verdict is the rubric v3 call for it, and
its later judgments feed retest. Lines the owner already saw in session 38 are left out of both samples; the s62 sample also
leaves out the s61 sample and the session 53 four-frame lines.
"""
import argparse
import csv
import html
import json
import random
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "scripts"))

import blind_review as br  # noqa: E402
import grounding_check as gc  # noqa: E402

POOLS = ("pool_s38", "pool_s39", "pool_s40", "pool_s45", "pool_s53")  # rubric v3 only, earliest first
SEEN_SHEET = gc.OUT_DIR / "20261104-031755.csv"  # lines the owner saw in session 38
SAMPLE_PATH = REPO_DIR / "eval" / "judge_check_s61.csv"
OUT_DIR = gc.OUT_DIR / "judge_check" / "s61"
SEED = 61  # s61 sample, and the bootstrap of both checks (D22)
TAGS = ("s61", "s62")
DEFAULT_TAG = "s61"
SAMPLE_SEEDS = {"s61": SEED, "s62": 62}
FOUR_FRAME_ARMS = {("pool_s53", "f1"), ("pool_s53", "f2")}  # strips from un-tone-mapped originals (D23)
PASSES = ("A", "B")  # independent judge passes of s62; A is the judge's call
RUBRIC_V4 = REPO_DIR / "docs" / "research" / "rubric_v4.md"
PACKET_DIR = "judge_packet"
LINES_FIELDS = ["jid", "text"]
MAP_FIELDS = ["jid", "set", "sid"]
VERDICT_LINE = re.compile(r"(j\d+)\s+(yes|no|unclear)\s+(\S.*)")
PER_CELL = 4  # lines per clip x judge verdict
REQUIRED_RATINGS = 60
RESAMPLES = 2000  # D22
TRUST_KAPPA = 0.6  # D22: trust the judge at or above this kappa ...
TRUST_LOWER = 0.4  # D22: ... only if the interval's lower end is at or above this
FIX_KAPPA = 0.4  # D22: below this kappa, rubric v4 before Burst 2
MIN_RETEST_PAIRS = 20
VERDICTS = gc.VERDICTS
SAMPLE_FIELDS = ["sid", "pool", "pool_id", "clip", "t"]
SHEET_FIELDS = ["sid", "clip", "t", "text", "owner_verdict", "owner_ftype", "owner_note"]
KEY_FIELDS = ["sid", "pool", "pool_id", "verdict", "ftype", "notable", "arm", "prompt_hash"]
S62_KEY_FIELDS = KEY_FIELDS + ["b_verdict", "b_ftype", "v3_verdict", "v3_ftype"]  # verdict and ftype are pass A's
SHORT_VERDICTS = {"y": "yes", "n": "no", "u": "unclear"}
BAND_TEXT = {
    "trust": "trust the judge",
    "caveat": "use the judge, and label every judge-based result with the kappa and its interval",
    "fix": "Burst 2 waits until a rubric v4 is written from the disagreements and checked on a fresh owner sample",
}
S62_BAND_TEXT = {**BAND_TEXT, "fix": "rubric work stops: the Burst 2 quality comparison is rated by the owner on a blind pool "
                                     "of 30 lines per arm, without the LLM judge (D23)"}

Row = Dict[str, str]
Pair = Tuple[str, str]
LineKey = Tuple[str, float, str]


def read_csv(path: Path) -> List[Row]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, fields: List[str], rows: List[Row]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


# --- pools and sampling ---

def load_judgments(blind_dir: Path, pools: Sequence[str] = POOLS) -> List[Row]:
    """Every judged line of the pools' unblinded.csv, in pool order then row order."""
    out: List[Row] = []
    for pool in pools:
        for r in read_csv(blind_dir / pool / "unblinded.csv"):
            if r["verdict"] not in VERDICTS:
                raise SystemExit(f"{pool} line {r['id']} has no usable verdict: {r['verdict']!r}")
            out.append({"pool": pool, "pool_id": r["id"], **{k: r[k] for k in ("clip", "t", "text", "verdict", "ftype", "notable", "arm", "prompt_hash", "image")}})
    return out


def line_key(row: Row) -> LineKey:
    return (row["clip"], round(float(row["t"]), 2), row["text"].strip())


def group_lines(judgments: List[Row]) -> List[List[Row]]:
    """One group per unique line, holding its first judgment in each pool, earliest pool first."""
    groups: Dict[LineKey, Dict[str, Row]] = {}
    for j in judgments:
        groups.setdefault(line_key(j), {}).setdefault(j["pool"], j)
    return [list(by_pool.values()) for by_pool in groups.values()]


def unique_lines(judgments: List[Row]) -> List[Row]:
    return [g[0] for g in group_lines(judgments)]


def seen_lines(sheet: Path) -> Set[Pair]:
    """(clip, text) of every row of an earlier owner sheet."""
    return {(r["clip"], r["text"].strip()) for r in read_csv(sheet)}


def verdict_mix(lines: List[Row]) -> Dict[str, float]:
    c = Counter(r["verdict"] for r in lines)
    return {v: c[v] / len(lines) for v in VERDICTS}


def pick_sample(lines: List[Row], seen: Set[Pair], seed: int = SEED, per_cell: int = PER_CELL) -> Tuple[List[Row], List[str]]:
    """per_cell random unseen lines for every clip x verdict, shuffled and numbered sid 1..n. A cell with fewer lines is
    filled from the same clip's other verdicts; the second value names each short cell."""
    eligible = sorted((r for r in lines if (r["clip"], r["text"].strip()) not in seen), key=line_key)
    rng = random.Random(seed)
    picked: List[Row] = []
    short: List[str] = []
    for clip in sorted({r["clip"] for r in eligible}):
        chosen: List[Row] = []
        spare: List[Row] = []
        for verdict in VERDICTS:
            cell = [r for r in eligible if r["clip"] == clip and r["verdict"] == verdict]
            take = rng.sample(cell, min(per_cell, len(cell)))
            chosen += take
            spare += [r for r in cell if r not in take]
            if len(cell) < per_cell:
                short.append(f"{clip} / {verdict}: {len(cell)} of {per_cell}")
        missing = per_cell * len(VERDICTS) - len(chosen)
        if missing > len(spare):
            raise SystemExit(f"{clip} has too few lines: {len(chosen) + len(spare)} of {per_cell * len(VERDICTS)}")
        picked += chosen + rng.sample(spare, missing)
    rng.shuffle(picked)
    return [{**r, "sid": str(n)} for n, r in enumerate(picked, 1)], short


def sample_file(tag: str) -> Path:
    return REPO_DIR / "eval" / f"judge_check_{tag}.csv"


def rating_dir(tag: str) -> Path:
    return gc.OUT_DIR / "judge_check" / tag


def sample_lines(sample_path: Path, judgments: List[Row]) -> List[Row]:
    """The judgments a frozen sample names, each with its sid; stops if the pools no longer match the sample."""
    judged = {(j["pool"], j["pool_id"]): j for j in judgments}
    lines: List[Row] = []
    for s in read_csv(sample_path):
        j = judged.get((s["pool"], s["pool_id"]))
        if j is None or j["clip"] != s["clip"] or j["t"] != s["t"]:
            raise SystemExit(f"Sample line {s['sid']} does not match {s['pool']} line {s['pool_id']}; the pools changed since sampling")
        lines.append({**j, "sid": s["sid"]})
    return lines


def sample(blind_dir: Path, seen_sheet: Path, out: Path, seed: int = SEED, earlier: Optional[Path] = None,
           drop_arms: Optional[Set[Pair]] = None) -> List[Row]:
    """Freeze a sample. `earlier` is a frozen sample whose lines (clip and text) are left out; `drop_arms` are (pool, arm)
    pairs whose lines are left out."""
    drop_arms = drop_arms or set()
    judgments = load_judgments(blind_dir)
    lines = unique_lines(judgments)
    seen = seen_lines(seen_sheet)
    sampled = {(r["clip"], r["text"].strip()) for r in sample_lines(earlier, judgments)} if earlier else set()
    open_lines = [r for r in lines if (r["clip"], r["text"].strip()) not in sampled and (r["pool"], r["arm"]) not in drop_arms]
    rows, short = pick_sample(open_lines, seen, seed)
    out.parent.mkdir(parents=True, exist_ok=True)
    write_csv(out, SAMPLE_FIELDS, rows)
    excluded = sum(1 for r in lines if (r["clip"], r["text"].strip()) in seen)
    mix = verdict_mix(lines)
    print(f"{len(judgments)} judgments, {len(lines)} unique lines, {excluded} left out as seen by the owner")
    if earlier or drop_arms:
        in_earlier = sum(1 for r in lines if (r["clip"], r["text"].strip()) in sampled)
        in_arms = sum(1 for r in lines if (r["pool"], r["arm"]) in drop_arms)
        print(f"Also left out: {in_earlier} in the earlier sample, {in_arms} from the dropped arms ({len(lines) - len(open_lines)} lines in all)")
    print("Natural verdict mix of the unique lines: " + ", ".join(f"{v} {sum(r['verdict'] == v for r in lines)} ({mix[v]:.1%})" for v in VERDICTS))
    print(f"{'clip':<28} " + " ".join(f"{v + ' picked/eligible':>24}" for v in VERDICTS))
    for clip in sorted({r["clip"] for r in rows}):
        cells = []
        for v in VERDICTS:
            have = sum(1 for r in open_lines if r["clip"] == clip and r["verdict"] == v and (clip, r["text"].strip()) not in seen)
            cells.append(f"{sum(1 for r in rows if r['clip'] == clip and r['verdict'] == v)}/{have}")
        print(f"{clip:<28} " + " ".join(f"{c:>24}" for c in cells))
    print("Short cells: " + ("; ".join(short) if short else "none"))
    print(f"Wrote {len(rows)} lines to {out}")
    return rows


# --- judge packet (s62) ---

def judged_strip(line: Row, strip_root: Path) -> Path:
    """The image the line was first judged from (the pool's `image`, under `strip_root`)."""
    if not line["image"] or not (strip_root / line["image"]).is_file():
        raise SystemExit(f"Sample line {line['sid']}: the judged strip is missing ({line['pool']} line {line['pool_id']}, {strip_root / line['image']})")
    return strip_root / line["image"]


def packet(samples: Dict[str, Path], blind_dir: Path, strip_root: Path, folder: Path, seed: int = SAMPLE_SEEDS["s62"]) -> None:
    """The judge's input: the lines of every sample shuffled together under neutral ids, so a pass cannot tell which set a
    line is from. A pass gets lines.csv and strips/; map.csv (jid -> set, sid) stays with the script."""
    if any((folder / f"verdicts_{p}.txt").exists() for p in PASSES):
        raise SystemExit(f"{folder} already holds verdicts; move it away before running packet again")
    judgments = load_judgments(blind_dir)
    items = [(name, line) for name, path in samples.items() for line in sample_lines(path, judgments)]
    if len({line_key(line) for _, line in items}) != len(items):
        raise SystemExit("The samples share a line; they must not overlap")
    strips = [judged_strip(line, strip_root) for _, line in items]
    order = list(range(len(items)))
    random.Random(seed).shuffle(order)
    (folder / "strips").mkdir(parents=True, exist_ok=True)
    lines: List[Row] = []
    mapping: List[Row] = []
    for n, i in enumerate(order, 1):
        name, line = items[i]
        jid = f"j{n}"
        shutil.copyfile(strips[i], folder / "strips" / f"{jid}.jpg")
        lines.append({"jid": jid, "text": line["text"]})
        mapping.append({"jid": jid, "set": name, "sid": line["sid"]})
    write_csv(folder / "lines.csv", LINES_FIELDS, lines)
    write_csv(folder / "map.csv", MAP_FIELDS, mapping)
    print(f"{len(lines)} lines and strips in {folder}. Give a judge pass the rubric, lines.csv and strips/ only, never map.csv.")


def read_verdicts(path: Path, jids: Sequence[str]) -> Dict[str, Pair]:
    """jid -> (verdict, failure type) from one pass: `<jid> <yes|no|unclear> [type] <reason>` per line, the type (with or
    without brackets) required for no and unclear and absent for yes. Every jid exactly once; anything else stops with the
    full list of problems."""
    if not path.is_file():
        raise SystemExit(f"No verdict file {path}")
    found: Dict[str, Pair] = {}
    bad: List[str] = []
    repeated: List[str] = []
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not raw.strip():
            continue
        m = VERDICT_LINE.fullmatch(raw.strip())
        if not m or m.group(1) not in jids:
            bad.append(str(n))
            continue
        jid, verdict, rest = m.groups()
        first, _, reason = rest.partition(" ")
        bracketed = first.startswith("[") and first.endswith("]")
        word = first[1:-1] if bracketed else first
        if verdict == "yes":
            ftype, ok = "", not (bracketed and word in br.FTYPES)
        else:
            ftype, ok = word, word in br.FTYPES and bool(reason.strip())
        if not ok:
            bad.append(str(n))
        elif jid in found:
            repeated.append(jid)
        else:
            found[jid] = (verdict, ftype)
    problems = []
    missing = [j for j in jids if j not in found]
    if missing:
        problems.append("missing " + ", ".join(missing))
    if repeated:
        problems.append("repeated " + ", ".join(repeated))
    if bad:
        problems.append("invalid line number " + ", ".join(bad))
    if problems:
        raise SystemExit(f"{path.name}: " + "; ".join(problems))
    return found


def load_packet(folder: Path, samples: Dict[str, Path], blind_dir: Path) -> List[Row]:
    """Every packet line in jid order as a key row: verdict and ftype are pass A's, b_* pass B's, v3_* the pool's."""
    judgments = load_judgments(blind_dir)
    expected = {(name, line["sid"]): line for name, path in samples.items() for line in sample_lines(path, judgments)}
    mapping = read_csv(folder / "map.csv")
    texts = {r["jid"]: r["text"] for r in read_csv(folder / "lines.csv")}
    jids = [m["jid"] for m in mapping]
    if (sorted((m["set"], m["sid"]) for m in mapping) != sorted(expected) or len(set(jids)) != len(jids) or set(texts) != set(jids)
            or any(texts[m["jid"]] != expected[(m["set"], m["sid"])]["text"] for m in mapping)):
        raise SystemExit(f"{folder} does not match the samples; the samples or the packet changed since it was built")
    a, b = (read_verdicts(folder / f"verdicts_{p}.txt", jids) for p in PASSES)
    rows = []
    for m in mapping:
        line = expected[(m["set"], m["sid"])]
        rows.append({**line, "jid": m["jid"], "set": m["set"], "v3_verdict": line["verdict"], "v3_ftype": line["ftype"],
                     "verdict": a[m["jid"]][0], "ftype": a[m["jid"]][1], "b_verdict": b[m["jid"]][0], "b_ftype": b[m["jid"]][1]})
    return rows


# --- rating page ---

RUBRIC_V3_HTML = r"""<details><summary>Rubric v3 and addendum (summary)</summary>
<p>Judge the line against the strip only (frames at t-1.5 s, t, t+1.5 s). Humor and idiom are ignored.</p>
<ul>
<li><b>yes</b>: every concrete claim matches the frames, or the statement is true even if trivial ("the beat has been there all along").</li>
<li>Also yes: a wrong color name when the lion is unambiguous (pink called purple, grey or white); ear, face, mouth and head actions when the strip shows them; a figurative reading of a visible behavior ("forgot the beat" for a lion behind the beat, "bailed" for a lion leaving).</li>
<li><b>no</b>: a claim the frames contradict: wrong lion, wrong pose or direction, a lift, hug, lock, hop, stunt or banner drop that is not there. Lions overlapping in depth are not in contact. Drummers carrying the drum off are not "still playing", and "the main event is coming" after the dance ended is a no.</li>
<li><b>unclear</b>: the claim cannot be told from the stills (micro-motions the strip does not show, a head shake, a scroll in the mouth read as a grin).</li>
<li>Addendum: a comparison or slang label ("aura farming", "like Mario Kart") is not a factual claim; judge only the observed part of the line. It counts as a claim only when it asserts a pose, motion or event: "Leg day" on crouched lions is yes; a "Mario Kart" move on a lion that did not move is no (pose). A comparison does not turn a wrong observation into a yes ("Fanum tax collected" on an envelope no lion is on is no).</li>
</ul>
<p>Failure types: <b>inv</b> invented event, prop or story; <b>pose</b> pose, motion or direction wrong at t; <b>face</b> face, head, ear or gaze claim; <b>who</b> wrong lion or time; <b>unread</b> pose unreadable from stills; <b>named</b> names a specific move or routine part the strip does not show.</p>
</details>"""

PAGE = r"""<!doctype html><meta charset="utf-8"><title>@@TITLE@@</title>
<style>
body{font-family:sans-serif;max-width:1480px;margin:auto;padding:0 16px}
#strip{width:100%;display:block;background:#111;min-height:200px}
#text{font-size:1.7em;margin:.5em 0}
#state{font-size:1.2em;min-height:1.4em}
#pending{background:#ffe9a8;padding:4px 8px;min-height:1.2em}
#pending:empty{visibility:hidden}
#note{width:100%;font-size:1.1em}
kbd{border:1px solid #999;border-radius:3px;padding:0 5px}
</style>
<body>
<p><b id="count"></b> &nbsp; <span id="rated"></span> &nbsp; <button id="save" style="font-size:1.2em">Save ratings</button> <span id="msg"></span></p>
<div id="meta"></div>
<img id="strip" alt="frames at t-1.5 s, t and t+1.5 s">
<div id="text"></div>
<div id="state"></div>
<p id="pending"></p>
<p><kbd>y</kbd> yes <kbd>n</kbd> no <kbd>u</kbd> unclear (each moves on). After n or u, optionally the failure type:
<kbd>1</kbd> inv <kbd>2</kbd> pose <kbd>3</kbd> face <kbd>4</kbd> who <kbd>5</kbd> unread <kbd>6</kbd> named.
<kbd>Backspace</kbd> or <kbd>&larr;</kbd> back, <kbd>&rarr;</kbd> forward, <kbd>Shift</kbd>+<kbd>N</kbd> note for the line on screen (<kbd>Enter</kbd> leaves it).</p>
<p><input id="note" placeholder="optional note (Shift+N)" autocomplete="off"></p>
@@RUBRIC@@
<script>
const ROWS = @@ROWS@@, TYPES = @@TYPES@@, FOLDER = @@FOLDER@@, STORE = @@STORE@@;
const WORDS = {y: "yes", n: "no", u: "unclear"};
const el = id => document.getElementById(id);
let saved = {}; try { saved = JSON.parse(localStorage.getItem(STORE) || "{}"); } catch (e) {}
const get = sid => saved[sid] || {v: "", f: "", note: ""};
function put(sid, change) { saved[sid] = Object.assign({}, get(sid), change); try { localStorage.setItem(STORE, JSON.stringify(saved)); } catch (e) {} }
let at = ROWS.findIndex(r => !get(r.sid).v); if (at < 0) at = 0;
let pending = null; /* index of the line just rated no or unclear: 1-6 apply to it */
function describe(i) { const s = get(ROWS[i].sid); return s.v ? s.v + (s.f ? " (" + s.f + ")" : "") : "not rated"; }
function show() {
  const r = ROWS[at], s = get(r.sid);
  el("count").textContent = (at + 1) + " of " + ROWS.length;
  el("rated").textContent = ROWS.filter(x => get(x.sid).v).length + " rated";
  el("meta").textContent = r.clip + "  t=" + Number(r.t).toFixed(1) + "s";
  el("strip").src = r.strip;
  el("text").textContent = r.text;
  el("state").textContent = "This line: " + describe(at);
  el("note").value = s.note;
  el("pending").textContent = pending === null ? "" : "Line " + (pending + 1) + ": " + describe(pending) + ". Press 1-6 to set its failure type, or rate the next line.";
}
function go(i) { at = Math.min(Math.max(i, 0), ROWS.length - 1); pending = null; show(); }
function rate(v) {
  const sid = ROWS[at].sid, rated = at;
  put(sid, {v: v, f: v === "yes" || get(sid).v !== v ? "" : get(sid).f});
  at = Math.min(at + 1, ROWS.length - 1);
  pending = v === "yes" ? null : rated;
  show();
}
function setType(n) {
  const i = pending !== null ? pending : at, v = get(ROWS[i].sid).v;
  if (v !== "no" && v !== "unclear") return;
  put(ROWS[i].sid, {f: TYPES[n]}); show();
}
el("note").addEventListener("input", e => put(ROWS[at].sid, {note: e.target.value}));
document.addEventListener("keydown", e => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.target === el("note")) { if (e.key === "Enter" || e.key === "Escape") { e.preventDefault(); e.target.blur(); } return; }
  const k = e.key.toLowerCase();
  if (k === "n" && e.shiftKey) { e.preventDefault(); pending = null; show(); el("note").focus(); }
  else if (WORDS[k]) { e.preventDefault(); if (!e.repeat) rate(WORDS[k]); }
  else if (/^[1-6]$/.test(k)) { e.preventDefault(); setType(Number(k) - 1); }
  else if (e.key === "Backspace" || e.key === "ArrowLeft") { e.preventDefault(); go(at - 1); }
  else if (e.key === "ArrowRight") { e.preventDefault(); go(at + 1); }
});
function csv() {
  const q = v => '"' + String(v).replace(/"/g, '""') + '"';
  const lines = [@@FIELDS@@.join(",")];
  ROWS.forEach(r => { const s = get(r.sid); lines.push([r.sid, q(r.clip), r.t, q(r.text), s.v, s.f, q(s.note)].join(",")); });
  return "﻿" + lines.join("\r\n") + "\r\n";
}
el("save").onclick = async () => {
  el("save").blur();
  const msg = el("msg"), data = csv();
  try {
    const h = await window.showSaveFilePicker({suggestedName: "sheet.csv", types: [{description: "CSV", accept: {"text/csv": [".csv"]}}]});
    const w = await h.createWritable(); await w.write(data); await w.close(); msg.textContent = "Saved. Make sure it replaced sheet.csv in " + FOLDER; return;
  } catch (e) { if (e && e.name === "AbortError") return; }
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([data], {type: "text/csv"})); a.download = "sheet.csv"; a.click();
  msg.textContent = "Downloaded sheet.csv: move it to " + FOLDER + " (replace the old one).";
};
show();
</script></body>
"""


def _js(value: object) -> str:
    """JSON that is safe inside a <script> element (line texts come from a model)."""
    return json.dumps(value, ensure_ascii=False).replace("<", "\\u003c")


def rubric_v4_html(path: Path = RUBRIC_V4) -> str:
    """The rubric text the judge passes were given, without its output format, folded away like the s61 summary."""
    body = path.read_text(encoding="utf-8").split("\n## Output")[0].strip()
    return f'<details><summary>Rubric v4</summary>\n<pre style="white-space:pre-wrap">{html.escape(body, quote=False)}</pre>\n</details>'


def render_page(rows: List[Row], folder: str, tag: str = DEFAULT_TAG) -> str:
    title, rubric = ("Judge check", RUBRIC_V3_HTML) if tag == "s61" else (f"Judge check {tag}", rubric_v4_html())
    return (PAGE.replace("@@TITLE@@", title).replace("@@RUBRIC@@", rubric).replace("@@STORE@@", _js(f"judge-check-{tag}"))
            .replace("@@TYPES@@", _js(list(br.FTYPES))).replace("@@FIELDS@@", _js(SHEET_FIELDS))
            .replace("@@FOLDER@@", _js(folder)).replace("@@ROWS@@", _js(rows)))


def make(sample_path: Path, blind_dir: Path, strip_root: Path, out: Path, tag: str = DEFAULT_TAG,
         earlier: Path = SAMPLE_PATH) -> None:
    """The rating folder for a frozen sample. Each strip is a copy of the image the judge's page was built from (the
    pool's `image`, under `strip_root`), not a new render: not every judged strip came from the same copy of the clips.
    For s62 the key takes the judge's call from pass A of the packet in `out`; `earlier` is the packet's s61 sample."""
    sheet_path = out / "sheet.csv"
    if sheet_path.exists() and any((r.get("owner_verdict") or "").strip() or (r.get("owner_note") or "").strip() for r in read_csv(sheet_path)):
        raise SystemExit(f"{sheet_path} already holds ratings; move it away before running make again")
    lines = sample_lines(sample_path, load_judgments(blind_dir))
    images = {r["sid"]: judged_strip(r, strip_root) for r in lines}
    key_fields = KEY_FIELDS
    if tag == "s62":
        folder = out / PACKET_DIR
        judged = {r["sid"]: r for r in load_packet(folder, {"s61": earlier, "s62": sample_path}, blind_dir) if r["set"] == "s62"}
        for sid, image in images.items():
            if (folder / "strips" / f"{judged[sid]['jid']}.jpg").read_bytes() != image.read_bytes():
                raise SystemExit(f"Sample line {sid}: the packet strip {judged[sid]['jid']} is not the judged strip")
        lines = [judged[r["sid"]] for r in lines]
        key_fields = S62_KEY_FIELDS
    (out / "strips").mkdir(parents=True, exist_ok=True)
    page_rows: List[Row] = []
    for r in lines:
        name = f"strips/{int(r['sid']):02d}.jpg"
        shutil.copyfile(images[r["sid"]], out / name)
        page_rows.append({"sid": r["sid"], "clip": r["clip"], "t": r["t"], "text": r["text"], "strip": name})
    write_csv(out / "key.csv", key_fields, lines)
    write_csv(sheet_path, SHEET_FIELDS, page_rows)
    (out / "index.html").write_text(render_page(page_rows, str(out), tag), encoding="utf-8")
    print(f"{len(page_rows)} lines and strips in {out}. Rate them in index.html, Save ratings over sheet.csv, then run report. Do not open key.csv.")


# --- statistics ---

def kappa(pairs: Sequence[Pair]) -> Optional[float]:
    """Cohen's kappa for (rater a, rater b) label pairs; None when it is undefined (no pairs, or expected agreement 1).
    Integer counts until the one division, so a kappa of exactly 0.6 or 0.4 compares equal to the band threshold."""
    n = len(pairs)
    a, b = Counter(p[0] for p in pairs), Counter(p[1] for p in pairs)
    chance = sum(a[label] * b[label] for label in a)  # expected agreement times n*n
    if n == 0 or chance == n * n:
        return None
    return (n * sum(1 for x, y in pairs if x == y) - chance) / (n * n - chance)


def _quantile(values: List[float], q: float) -> float:
    """Linear-interpolated quantile of sorted values."""
    pos = q * (len(values) - 1)
    low = int(pos)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (pos - low)


def bootstrap_interval(pairs: Sequence[Pair], resamples: int = RESAMPLES, seed: int = SEED) -> Tuple[Optional[Tuple[float, float]], int]:
    """Percentile 95% interval of kappa over resampled pairs, and how many resamples had no defined kappa (left out)."""
    rng = random.Random(seed)
    pairs = list(pairs)
    values = []
    for _ in range(resamples if pairs else 0):
        k = kappa(rng.choices(pairs, k=len(pairs)))
        if k is not None:
            values.append(k)
    undefined = resamples - len(values)
    if not values:
        return None, undefined
    values.sort()
    return (_quantile(values, 0.025), _quantile(values, 0.975)), undefined


def band(value: Optional[float], lower: Optional[float]) -> Optional[str]:
    """The D22 band for the binary kappa and its interval's lower end; None when kappa is undefined."""
    if value is None:
        return None
    if value < FIX_KAPPA:
        return "fix"
    if value >= TRUST_KAPPA and lower is not None and lower >= TRUST_LOWER:
        return "trust"
    return "caveat"


def binary(pairs: Sequence[Pair]) -> List[Pair]:
    """yes against not grounded (no or unclear)."""
    return [("yes" if a == "yes" else "not", "yes" if b == "yes" else "not") for a, b in pairs]


def agreement(pairs: Sequence[Pair]) -> float:
    return sum(1 for a, b in pairs if a == b) / len(pairs)


def _num(value: Optional[float]) -> str:
    return "undefined" if value is None else f"{value:.3f}"


def _interval(pairs: Sequence[Pair]) -> Tuple[Optional[float], str]:
    """(lower end, text) of the bootstrap interval."""
    ci, undefined = bootstrap_interval(pairs)
    left_out = f"; {undefined} resamples undefined and left out" if undefined else ""
    text = "undefined" if ci is None else f"{ci[0]:.3f} to {ci[1]:.3f}"
    return (None if ci is None else ci[0]), f"{text} ({RESAMPLES} resamples, seed {SEED}{left_out})"


def _share(pairs: Sequence[Pair]) -> str:
    return f"{sum(1 for a, b in pairs if a == b)} of {len(pairs)} ({agreement(pairs):.1%})"


# --- retest ---

def retest_pairs(judgments: List[Row]) -> List[Tuple[Row, Row]]:
    """(earliest, later) judgments of every line judged in more than one pool."""
    return [(g[0], later) for g in group_lines(judgments) for later in g[1:]]


def retest_section(judgments: List[Row]) -> List[str]:
    found = retest_pairs(judgments)
    lines = ["## Retest: the judge against itself", "", f"Pairs (earliest judgment, each later one) on lines judged in more than one pool: {len(found)}"]
    for (a, b), n in sorted(Counter((x["pool"], y["pool"]) for x, y in found).items()):
        lines.append(f"- {a} then {b}: {n}")
    if len(found) < MIN_RETEST_PAIRS:
        return lines + ["", f"Fewer than {MIN_RETEST_PAIRS} pairs: kappa skipped."]
    three = [(a["verdict"], b["verdict"]) for a, b in found]
    two = binary(three)
    return lines + ["", f"- grounded against not grounded: kappa {_num(kappa(two))}, raw agreement {_share(two)}",
                    f"- yes / no / unclear: kappa {_num(kappa(three))}, raw agreement {_share(three)}"]


# --- report ---

def read_ratings(out: Path) -> List[Row]:
    """sheet.csv joined with key.csv by sid: judge columns as in the key, owner columns normalized."""
    key = {r["sid"]: r for r in read_csv(out / "key.csv")}
    sheet = read_csv(out / "sheet.csv")
    sids = [r["sid"] for r in sheet]
    if len(set(sids)) != len(sids) or set(sids) - set(key):
        raise SystemExit("sheet.csv has repeated or unknown sid values; it does not belong to this key.csv")
    rows, bad = [], []
    for r in sheet:
        verdict = (r.get("owner_verdict") or "").strip().lower()
        verdict = SHORT_VERDICTS.get(verdict, verdict)
        ftype = (r.get("owner_ftype") or "").strip().lower()
        if verdict not in ("", *VERDICTS) or ftype not in ("", *br.FTYPES):
            bad.append(r["sid"])
        rows.append({**key[r["sid"]], "clip": r["clip"], "t": r["t"], "text": r["text"], "owner_verdict": verdict,
                     "owner_ftype": ftype, "owner_note": (r.get("owner_note") or "").strip()})
    if bad:
        raise SystemExit(f"sheet.csv has an unknown owner_verdict or owner_ftype on sid {', '.join(bad)}")
    return rows


def disagreement_type(row: Row) -> str:
    """The judge's failure type when it said no or unclear, else the owner's, else untyped."""
    judge = row["ftype"] if row["verdict"] != "yes" else ""
    return judge or row["owner_ftype"] or "untyped"


def build_report(rows: List[Row], mix: Dict[str, float], tag: str = DEFAULT_TAG) -> List[str]:
    """The owner against the judge. The s62 sample was stratified by the rubric v3 verdict, so its reweighting uses that."""
    s62 = tag == "s62"
    stratum, bands = ("v3_verdict", S62_BAND_TEXT) if s62 else ("verdict", BAND_TEXT)
    three = [(r["verdict"], r["owner_verdict"]) for r in rows]  # (judge, owner)
    two = binary(three)
    k2, k3 = kappa(two), kappa(three)
    lower, interval2 = _interval(two)
    _, interval3 = _interval(three)
    chosen = band(k2, lower)
    by_verdict = {v: [p for p in three if p[0] == v] for v in VERDICTS}
    present = [v for v in VERDICTS if by_verdict[v]]
    strata = {v: [(r["verdict"], r["owner_verdict"]) for r in rows if r[stratum] == v] for v in VERDICTS}
    filled = [v for v in VERDICTS if strata[v]]
    weight = sum(mix[v] for v in filled)
    re2 = sum(mix[v] * agreement(binary(strata[v])) for v in filled) / weight
    re3 = sum(mix[v] * agreement(strata[v]) for v in filled) / weight
    reweighted = ("raw agreement reweighted from the sample's rubric v3 strata to the pools' natural v3 mix" if s62
                  else "raw agreement reweighted to the pools' natural verdict mix")
    out = [f"# Judge check {tag}: owner against the judge", "",
           f"n = {len(rows)} rated lines (" + ("rubric v4, pass A" if s62 else "rubric v3") + ")", "",
           "## Primary (DECISIONS D22): grounded (yes) against not grounded (no or unclear)", "",
           f"- Cohen's kappa: {_num(k2)}", f"- bootstrap 95% interval: {interval2}",
           f"- D22 band: {chosen}: {bands[chosen]}" if chosen else "- D22 band: none, kappa is undefined",
           f"- raw agreement: {_share(two)}", "",
           "## Reported, not deciding", "",
           f"- three-class kappa: {_num(k3)}, bootstrap 95% interval {interval3}",
           f"- three-class raw agreement: {_share(three)}",
           f"- {reweighted} (" + ", ".join(f"{v} {mix[v]:.1%}" for v in VERDICTS)
           + f"): grounded against not {re2:.1%}, three-class {re3:.1%}", "",
           "### Confusion matrix (rows judge, columns owner)", "",
           "| judge \\ owner | " + " | ".join(VERDICTS) + " | total |", "|---|" + "---|" * (len(VERDICTS) + 1)]
    for v in VERDICTS:
        counts = Counter(owner for _, owner in by_verdict[v])
        out.append(f"| {v} | " + " | ".join(str(counts[o]) for o in VERDICTS) + f" | {len(by_verdict[v])} |")
    out += ["", "### Agreement per judge verdict", "", "| judge verdict | n | same verdict | same side (grounded or not) |", "|---|---|---|---|"]
    for v in present:
        out.append(f"| {v} | {len(by_verdict[v])} | {_share(by_verdict[v])} | {_share(binary(by_verdict[v]))} |")
    differ = sorted((r for r in rows if r["verdict"] != r["owner_verdict"]), key=lambda r: int(r["sid"]))
    flips = {r["sid"] for r in differ if (r["verdict"] == "yes") != (r["owner_verdict"] == "yes")}
    out += ["", "### Disagreements by failure type", "",
            f"{len(differ)} lines differ; {len(flips)} of them change grounded against not grounded."]
    if differ:
        out += ["", "| type | lines | change grounded | sid |", "|---|---|---|---|"]
        groups: Dict[str, List[str]] = {}
        for r in differ:
            groups.setdefault(disagreement_type(r), []).append(r["sid"])
        for name, ids in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            out.append(f"| {name} | {len(ids)} | {sum(i in flips for i in ids)} | {', '.join(ids)} |")
        out += ["", "### Every disagreement", ""]
        for r in differ:
            out.append(f"- sid {r['sid']}, {r['clip']} t={r['t']}: \"{r['text']}\"")
            out.append(f"  judge {r['verdict']} ({r['ftype'] or '-'}), owner {r['owner_verdict']} ({r['owner_ftype'] or '-'})"
                       + (f", note: {r['owner_note']}" if r["owner_note"] else ""))
    return out


# --- s62 sections: reported, not deciding ---

def agreement_lines(pairs: Sequence[Pair]) -> List[str]:
    """Kappa, interval and raw agreement for (a, b) verdict pairs, grounded against not and three-class."""
    return [f"- {name}: kappa {_num(kappa(p))}, bootstrap 95% interval {_interval(p)[1]}, raw agreement {_share(p)}"
            for name, p in (("grounded against not grounded", binary(pairs)), ("yes / no / unclear", list(pairs)))]


def passes_section(judged: List[Row]) -> List[str]:
    return [f"## Pass A against pass B, all {len(judged)} lines (reported, not deciding)", ""] + agreement_lines(
        [(r["verdict"], r["b_verdict"]) for r in judged])


def v3_section(rows: List[Row]) -> List[str]:
    return [f"## Rubric v3 against the owner, the same fresh {len(rows)} (out of sample; reported, not deciding)", ""] + agreement_lines(
        [(r["v3_verdict"], r["owner_verdict"]) for r in rows])


def insample_section(judged: List[Row], s61_dir: Path) -> List[str]:
    """Pass A against the owner's s61 ratings, on the lines v4 was written from."""
    owner = {r["sid"]: r for r in read_ratings(s61_dir)}
    lines = [r for r in judged if r["set"] == "s61"]
    if any(r["sid"] not in owner or owner[r["sid"]]["text"] != r["text"] or not owner[r["sid"]]["owner_verdict"] for r in lines):
        raise SystemExit(f"{s61_dir / 'sheet.csv'} does not hold an owner rating for every s61 line of the packet")
    pairs = [(r["verdict"], owner[r["sid"]]["owner_verdict"]) for r in lines]
    before = binary([(r["v3_verdict"], owner[r["sid"]]["owner_verdict"]) for r in lines])
    return [f"## Rubric v4 pass A against the owner, the s61 {len(lines)} (in-sample: v4 was written from these lines; reported, not deciding)",
            ""] + agreement_lines(pairs) + [f"- rubric v3 on the same lines, grounded against not grounded: kappa {_num(kappa(before))}"]


def mix_section(judged: List[Row]) -> List[str]:
    fresh = [r for r in judged if r["set"] == "s62"]
    out = [f"## Verdict mix on the fresh {len(fresh)} (reported, not deciding)", "",
           "The sample was stratified by the rubric v3 verdict, so the v3 row is set by the sampling, not by the clips.", "",
           "| judge | " + " | ".join(VERDICTS) + " |", "|---|" + "---|" * len(VERDICTS)]
    for name, field in (("rubric v3", "v3_verdict"), ("rubric v4, pass A", "verdict"), ("rubric v4, pass B", "b_verdict")):
        counts = Counter(r[field] for r in fresh)
        out.append(f"| {name} | " + " | ".join(f"{counts[v]} ({counts[v] / len(fresh):.1%})" for v in VERDICTS) + " |")
    return out


def insample(out: Path, blind_dir: Path, samples: Dict[str, Path], s61_dir: Path) -> None:
    """The s62 numbers that need no new owner ratings; the s62 sheet is not read."""
    judged = load_packet(out / PACKET_DIR, samples, blind_dir)
    text = "\n".join(["# Judge check s62: numbers that need no new owner ratings", ""] + passes_section(judged) + [""]
                     + insample_section(judged, s61_dir) + [""] + mix_section(judged)) + "\n"
    (out / "insample.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {out / 'insample.md'}")


def report(out: Path, blind_dir: Path, tag: str = DEFAULT_TAG, samples: Optional[Dict[str, Path]] = None,
           s61_dir: Path = OUT_DIR) -> int:
    rows = read_ratings(out)
    rated = sum(1 for r in rows if r["owner_verdict"])
    if rated < REQUIRED_RATINGS:
        print(f"{rated} of {REQUIRED_RATINGS} lines rated in {out / 'sheet.csv'}; rate all of them before running report")
        return 1
    judgments = load_judgments(blind_dir)
    body = build_report(rows, verdict_mix(unique_lines(judgments)), tag)
    if tag == "s62":
        judged = load_packet(out / PACKET_DIR, samples or {t: sample_file(t) for t in TAGS}, blind_dir)
        fields = ("verdict", "ftype", "b_verdict", "v3_verdict", "text")
        in_packet = {r["sid"]: tuple(r[f] for f in fields) for r in judged if r["set"] == "s62"}
        if in_packet != {r["sid"]: tuple(r[f] for f in fields) for r in rows}:
            raise SystemExit("key.csv and sheet.csv do not match the judge packet; the verdicts changed since make")
        for section in (passes_section(judged), v3_section(rows), insample_section(judged, s61_dir), mix_section(judged)):
            body += [""] + section
    else:
        body += [""] + retest_section(judgments)
    text = "\n".join(body) + "\n"
    (out / "report.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {out / 'report.md'}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name, help_text in (("sample", "freeze the sample"), ("packet", "s62: write the judge's input"),
                            ("insample", "s62: the numbers that need no new owner ratings"),
                            ("make", "write the rating page, sheet, key and strips"),
                            ("report", "agreement of the rated sheet with the judge"), ("retest", "the rubric v3 judge against itself")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--blind-dir", type=Path, default=br.BLIND_DIR)
        if name == "retest":
            continue
        p.add_argument("--tag", choices=TAGS, default=DEFAULT_TAG, help="which check (default %(default)s)")
        p.add_argument("--sample-file", type=Path, help="default eval/judge_check_<tag>.csv")
        p.add_argument("--s61-sample", type=Path, default=SAMPLE_PATH, help="s62: the s61 sample file")
        if name == "sample":
            p.add_argument("--seen-sheet", type=Path, default=SEEN_SHEET)
        if name in ("packet", "make"):
            p.add_argument("--strip-root", type=Path, default=gc.OUT_DIR, help="folder the pools' image paths are relative to")
        if name != "sample":
            p.add_argument("--dir", type=Path, help="the rating folder (default logs/grounding/judge_check/<tag>)")
        if name in ("insample", "report"):
            p.add_argument("--s61-dir", type=Path, default=OUT_DIR, help="s62: the rated s61 folder")
    a = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a Windows console may lack a character a model wrote
    if a.cmd == "retest":
        print("\n".join(retest_section(load_judgments(a.blind_dir))))
        return 0
    if a.cmd in ("packet", "insample") and a.tag != "s62":
        parser.error(f"{a.cmd} is a step of the s62 check: add --tag s62")
    path = a.sample_file or sample_file(a.tag)
    samples = {"s61": a.s61_sample, "s62": path}
    if a.cmd == "sample":
        if a.tag == "s62":
            sample(a.blind_dir, a.seen_sheet, path, SAMPLE_SEEDS[a.tag], a.s61_sample, FOUR_FRAME_ARMS)
        else:
            sample(a.blind_dir, a.seen_sheet, path)
        return 0
    out = a.dir or rating_dir(a.tag)
    if a.cmd == "packet":
        packet(samples, a.blind_dir, a.strip_root, out / PACKET_DIR)
    elif a.cmd == "insample":
        insample(out, a.blind_dir, samples, a.s61_dir)
    elif a.cmd == "make":
        make(path, a.blind_dir, a.strip_root, out, a.tag, a.s61_sample)
    else:
        return report(out, a.blind_dir, a.tag, samples, a.s61_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
