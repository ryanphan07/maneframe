"""The owner's blind rating pool for Burst 3 (DECISIONS D30): the tuned 9B student against the untuned one, with anchors.

    python scripts/student_pool.py make --clip-dir <folder with the prepared clips>
        reads eval/results/s68tuned1, s68tuned2, s68base1, s68base2 (--tuned and --base name other folders) and the
        owner's Dec 1 ratings (logs/grounding/judge_check/s64) and writes logs/grounding/judge_check/s68/: strips/,
        index.html (the owner rates here, from the strip only), sheet.csv (owner columns empty) and key.csv (sid -> arm,
        run, anchor; do not open it before rating)
    python scripts/student_pool.py report
        grounded rates, rules A and B, the drift check, also written to report.md; exits 1 until every line is rated
90 lines: 4 per clip per run of each student arm (40 per arm) and 10 anchors, 2 per clip, from the 30 base_local lines of
Dec 1, drawn with seed 68 and shuffled together under neutral ids. Strips, page, sheet reading and intervals are those of
owner_pool.py and judge_check.py. A run folder may hold server.json ({"gguf_bytes", "peak_working_set_bytes", ...}, from
the run's memory log); the report shows "not recorded" for what is missing.
"""
import argparse
import json
import random
import sys
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "scripts"))

import blind_review as br  # noqa: E402
import eval_backends  # noqa: E402
import judge_check as jc  # noqa: E402
import owner_pool as op  # noqa: E402

TAG = "s68"
SEED = 68
CLIPS = 5
RUNS = 2
PER_CLIP_RUN = 4
PER_ARM = CLIPS * RUNS * PER_CLIP_RUN
ANCHORS_PER_CLIP = 2
ANCHORS = CLIPS * ANCHORS_PER_CLIP
TOTAL = 2 * PER_ARM + ANCHORS
TUNED, BASE = "student_tuned", "student_base"
ARMS = (TUNED, BASE)
ARM_GGUF = {TUNED: "student-9b-tuned-Q4_K_M", BASE: "student-9b-base-Q4_K_M"}
REFERENCE = "base_local"  # the 35B arm the owner rated on Dec 1
REFERENCE_LINES = 30
MARGIN_B_POINTS = 20  # rule B: no more than this far below the 35B
DRIFT_MOVES = 3  # anchors that change sides before drift is flagged
RUN_DIRS = {TUNED: [op.RESULTS_DIR / "s68tuned1", op.RESULTS_DIR / "s68tuned2"],
            BASE: [op.RESULTS_DIR / "s68base1", op.RESULTS_DIR / "s68base2"]}
OUT_DIR = jc.rating_dir(TAG)
DEC1_DIR = jc.rating_dir(op.TAG)
KEY_FIELDS = op.KEY_FIELDS + ["anchor", "dec1_verdict"]

Row = Dict[str, str]


def load_reference(folder: Path) -> List[Row]:
    """The 30 base_local lines of the Dec 1 pool with the owner's verdict (dec1_verdict). Stops unless all are rated."""
    rows = [r for r in jc.read_ratings(folder) if r["arm"] == REFERENCE]
    if len(rows) != REFERENCE_LINES:
        raise SystemExit(f"{folder} holds {len(rows)} {REFERENCE} lines, not {REFERENCE_LINES}")
    unrated = [r["sid"] for r in rows if not r["owner_verdict"]]
    if unrated:
        raise SystemExit(f"{folder} has unrated {REFERENCE} lines: sid {', '.join(unrated)}")
    if len({r["prompt_hash"] for r in rows}) != 1 or len({r["clip"] for r in rows}) != CLIPS:
        raise SystemExit(f"The {REFERENCE} lines in {folder} must share one prompt_hash and cover {CLIPS} clips")
    return [{**r, "dec1_verdict": r["owner_verdict"]} for r in rows]


def load_runs(folders: Dict[str, Sequence[Path]], reference: List[Row]) -> Dict[str, List[List[Row]]]:
    """arm -> its two runs. Stops unless the four runs fit D30: the right arm name, GGUF and local backend, one clean
    commit, the prompt and the clips of the Dec 1 base_local lines."""
    arms: Dict[str, List[List[Row]]] = {}
    for arm in ARMS:
        paths = folders[arm]
        if len(paths) != RUNS or len({p.resolve() for p in paths}) != RUNS:
            raise SystemExit(f"{arm} needs {RUNS} different run folders")
        runs = [op.run_rows(p) for p in paths]
        names = {(r["arm"], r["backend"]) for rows in runs for r in rows}
        if names != {(arm, "local")}:
            raise SystemExit(f"The {arm} runs must all be arm {arm} on the local backend: {sorted(names)}")
        models = {r["model_id"] for rows in runs for r in rows}
        if {eval_backends.gguf_stem(m) for m in models} != {ARM_GGUF[arm].lower()}:
            raise SystemExit(f"The {arm} runs must come from {ARM_GGUF[arm]}: {sorted(models)}")
        arms[arm] = runs
    every = [(r, arm, n) for arm in ARMS for n, rows in enumerate(arms[arm], 1) for r in rows]
    commits = {r["commit"] for r, _, _ in every}
    if len(commits) != 1 or "+dirty" in next(iter(commits)):
        raise SystemExit(f"Every run must come from one clean commit (D24): {', '.join(sorted(commits))}")
    wanted = reference[0]["prompt_hash"]
    hashes = {r["prompt_hash"] for r, _, _ in every}
    if hashes != {wanted}:
        raise SystemExit(f"Every run needs the prompt_hash of the Dec 1 lines ({wanted}): {', '.join(sorted(hashes))}")
    clips = {r["clip"] for r in reference}
    for arm in ARMS:
        for n, rows in enumerate(arms[arm], 1):
            got = {r["clip"] for r in rows}
            if got != clips:
                raise SystemExit(f"{arm} run {n} has clips {sorted(got)}, not the Dec 1 clips {sorted(clips)}")
    return arms


def pick_pool(arms: Dict[str, List[List[Row]]], reference: List[Row], seed: int = SEED) -> List[Row]:
    """PER_CLIP_RUN random lines for every arm x run x clip and ANCHORS_PER_CLIP Dec 1 lines per clip, shuffled together
    and numbered sid 1..n. Stops when a cell has too few lines: it is never filled from elsewhere."""
    rng = random.Random(seed)
    clips = sorted({r["clip"] for r in reference})
    picked: List[Row] = []
    short: List[str] = []
    for arm in ARMS:
        for n, rows in enumerate(arms[arm], 1):
            for clip in clips:
                cell = [r for r in rows if r["clip"] == clip]
                if len(cell) < PER_CLIP_RUN:
                    short.append(f"{arm} run {n} {clip}: {len(cell)} of {PER_CLIP_RUN}")
                    continue
                picked += [{**r, "run": str(n), "anchor": "", "dec1_verdict": ""} for r in rng.sample(cell, PER_CLIP_RUN)]
    for clip in clips:
        cell = [r for r in reference if r["clip"] == clip]
        if len(cell) < ANCHORS_PER_CLIP:
            short.append(f"{REFERENCE} anchors {clip}: {len(cell)} of {ANCHORS_PER_CLIP}")
            continue
        picked += [{**r, "anchor": "yes"} for r in rng.sample(cell, ANCHORS_PER_CLIP)]
    if short:
        raise SystemExit("Too few lines to draw the pool: " + "; ".join(short))
    rng.shuffle(picked)
    return [{**r, "sid": str(n)} for n, r in enumerate(picked, 1)]


def render_page(rows: List[Row], folder: str) -> str:
    """owner_pool's page with this pool's title and localStorage key: under the s64 key the browser would show the
    owner's Dec 1 verdicts on these lines."""
    page = op.render_page(rows, folder)
    for old, new in ((f"Owner rating pool {op.TAG}", f"Owner rating pool {TAG}"), (f"owner-pool-{op.TAG}", f"owner-pool-{TAG}")):
        if page.count(old) != 1:
            raise SystemExit(f"The rating page must contain {old!r} exactly once, found {page.count(old)}")
        page = page.replace(old, new)
    return page


def make(folders: Dict[str, Sequence[Path]], dec1: Path, clip_dir: Path, out: Path) -> None:
    sheet = out / "sheet.csv"
    if sheet.exists() and any((r.get(f) or "").strip() for r in jc.read_csv(sheet) for f in ("owner_verdict", "owner_ftype", "owner_note")):
        raise SystemExit(f"{sheet} already holds ratings; move it away before running make again")
    reference = load_reference(dec1)
    lines = pick_pool(load_runs(folders, reference), reference)
    names = op.render_strips(lines, clip_dir, out)
    page_rows = [{"sid": r["sid"], "clip": r["clip"], "t": r["t"], "text": r["text"], "strip": names[r["sid"]]} for r in lines]
    jc.write_csv(out / "key.csv", KEY_FIELDS, lines)
    jc.write_csv(sheet, jc.SHEET_FIELDS, page_rows)
    (out / "index.html").write_text(render_page(page_rows, str(out)), encoding="utf-8")
    print(f"{len(page_rows)} lines and strips in {out}. Rate them in index.html, Save ratings over sheet.csv, then run report. Do not open key.csv.")


# --- rules ---

def rule_a(k_tuned: int, n_tuned: int, k_base: int, n_base: int) -> bool:
    """Tuning helps: at least 15 points above the untuned student and the Newcombe interval above 0."""
    return op.wins_clearly(k_tuned, n_tuned, k_base, n_base)


def rule_b(k_student: int, n_student: int, k_ref: int, n_ref: int) -> bool:
    """Close to the 35B: the lower end of the Newcombe interval of (student minus 35B) is above -20 points."""
    return op.newcombe(k_student, n_student, k_ref, n_ref)[0] > -MARGIN_B_POINTS / 100


def moved_anchors(anchors: List[Row]) -> List[Row]:
    """The anchors that moved between yes and not yes since Dec 1."""
    return [r for r in anchors if (r["owner_verdict"] == "yes") != (r["dec1_verdict"] == "yes")]


def drift_flagged(moves: int) -> bool:
    return moves >= DRIFT_MOVES


# --- measured, without the owner ---

def schema_valid_windows(stats: Dict[str, Any]) -> Optional[int]:
    """Windows whose answer was sent with the JSON schema and ended by itself ("stop"), which the server's grammar makes
    schema-valid. None when the replies cannot be matched to windows (a failed window's replies are not counted per window)."""
    arm = stats["arm"]
    replies = [c for c in arm["calls"] if c.get("ok")]
    if arm["failed_windows"] or len(replies) != sum(w["calls"] for w in stats["windows"]):
        return None
    valid = at = 0
    for window in stats["windows"]:
        at += window["calls"]
        last = replies[at - 1] if window["calls"] else {}
        valid += bool(last.get("schema_sent") and last.get("finish_reason") == "stop")
    return valid


def run_measures(source: Path) -> Dict[str, Any]:
    """The measured numbers of one run: its stats file, and server.json beside it if there is one."""
    stats = json.loads(source.with_suffix(".stats.json").read_text(encoding="utf-8"))
    arm = stats["arm"]
    beside = source.parent / "server.json"
    server = json.loads(beside.read_text(encoding="utf-8")) if beside.is_file() else {}
    windows = len(stats["windows"]) + len(arm["failed_windows"])
    return {"folder": source.parent.name, "windows": windows, "failed": len(arm["failed_windows"]),
            "schema_valid": schema_valid_windows(stats), "seconds": arm["window_seconds_mean"],
            "calls": len(arm["calls"]), "peak": server.get("peak_working_set_bytes"), "bytes": server.get("gguf_bytes")}


def _gb(value: Optional[float]) -> str:
    return "not recorded" if value is None else f"{value / 2 ** 30:.2f} GiB"


def measured_table(rows: List[Row]) -> List[str]:
    out = ["| arm | run | windows | failed | schema-valid | calls | s/window mean | peak working set | GGUF size |",
           "|---|---|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        for run in range(1, RUNS + 1):
            sources = {r["source"] for r in rows if r["arm"] == arm and r["run"] == str(run) and not r["anchor"]}
            m = run_measures(Path(sources.pop()))
            valid = "not derivable" if m["schema_valid"] is None else str(m["schema_valid"])
            out.append(f"| {arm} | {run} ({m['folder']}) | {m['windows']} | {m['failed']} | {valid} | {m['calls']} | {m['seconds']} | {_gb(m['peak'])} | {_gb(m['bytes'])} |")
    return out


# --- report ---

def _rate_row(name: str, k: int, n: int) -> str:
    low, high = br.wilson(k, n)
    return f"| {name} | {n} | {k} | {k / n:.1%} | {low:.1%} to {high:.1%} |"


def build_report(rows: List[Row], reference: List[Row]) -> List[str]:
    """`rows` are the rated lines of this pool (judge_check.read_ratings), `reference` the Dec 1 base_local lines."""
    groups = {arm: [r for r in rows if r["arm"] == arm and not r["anchor"]] for arm in ARMS}
    anchors = [r for r in rows if r["anchor"]]
    k = {arm: sum(r["owner_verdict"] == "yes" for r in g) for arm, g in groups.items()}
    n = {arm: len(g) for arm, g in groups.items()}
    k_ref, n_ref = sum(r["dec1_verdict"] == "yes" for r in reference), len(reference)
    k_anchor = sum(r["owner_verdict"] == "yes" for r in anchors)
    out = [f"# Owner rating {TAG}: {TUNED} against {BASE}, and against the 35B (Dec 1)", "",
           f"n = {len(rows)} lines ({n[TUNED]} {TUNED}, {n[BASE]} {BASE}, {len(anchors)} anchors), rated from the strip only (DECISIONS D30)", "",
           "## Grounded rate (yes against no or unclear)", "",
           "| group | n | grounded | rate | Wilson 95% interval |", "|---|---|---|---|---|",
           _rate_row(TUNED, k[TUNED], n[TUNED]), _rate_row(BASE, k[BASE], n[BASE]),
           _rate_row(f"{REFERENCE} (Dec 1)", k_ref, n_ref), _rate_row("anchors (new ratings)", k_anchor, len(anchors))]

    low, high = op.newcombe(k[TUNED], n[TUNED], k[BASE], n[BASE])
    passed = rule_a(k[TUNED], n[TUNED], k[BASE], n[BASE])
    diff = k[TUNED] / n[TUNED] - k[BASE] / n[BASE]
    reasons = []
    if Fraction(k[TUNED], n[TUNED]) - Fraction(k[BASE], n[BASE]) < Fraction(op.MARGIN_POINTS, 100):
        reasons.append(f"the difference is under {op.MARGIN_POINTS} points")
    if not low > 0:
        reasons.append("the interval does not lie above 0")
    out += ["", "## Rule A (tuning helps)", "",
            f"- difference, {TUNED} minus {BASE}: {op._points(diff)} points; Newcombe 95% interval {op._points(low)} to {op._points(high)} points",
            f"- rule A: {'passes' if passed else 'fails'}" + ("" if passed else " (" + " and ".join(reasons) + ")")]

    moved = moved_anchors(anchors)
    drift = drift_flagged(len(moved))
    out += ["", f"## Rule B (no more than {MARGIN_B_POINTS} points below the 35B)", ""]
    for arm in ARMS:
        low, high = op.newcombe(k[arm], n[arm], k_ref, n_ref)
        verdict = "passes" if rule_b(k[arm], n[arm], k_ref, n_ref) else "fails"
        role = "deciding" if arm == TUNED else "reported, not deciding"
        out.append(f"- {arm} minus {REFERENCE} (Dec 1): {op._points(k[arm] / n[arm] - k_ref / n_ref)} points; Newcombe 95% interval {op._points(low)} to {op._points(high)} points; rule B ({role}): {verdict}"
                   + (" [not reliable: possible drift]" if drift else ""))
    agree = len(anchors) - len(moved)
    out += ["", "## Anchors (drift check)", "",
            f"- {agree} of {len(anchors)} anchors keep their Dec 1 side (yes against not yes); {len(moved)} moved (flag at {DRIFT_MOVES})"]
    for r in moved:
        out.append(f"  - {r['clip']} t={r['t']}: Dec 1 {r['dec1_verdict']}, now {r['owner_verdict']}")
    out.append("- POSSIBLE DRIFT: rule B is not reliable. Rule A is unaffected (both student arms are rated in one sitting)." if drift
               else "- no drift flagged")

    sets = [(TUNED, groups[TUNED], "owner_verdict"), (BASE, groups[BASE], "owner_verdict"),
            ("anchors (new)", anchors, "owner_verdict"), (f"{REFERENCE} (Dec 1)", reference, "dec1_verdict")]
    out += ["", "## Reported, not deciding", "", "### yes / no / unclear", "",
            "| group | " + " | ".join(jc.VERDICTS) + " |", "|---|" + "---|" * len(jc.VERDICTS)]
    for name, group, field in sets:
        c = Counter(r[field] for r in group)
        out.append(f"| {name} | " + " | ".join(str(c[v]) for v in jc.VERDICTS) + " |")
    out += ["", "### Per clip (yes / no / unclear)", "", "| clip | " + " | ".join(s[0] for s in sets) + " |", "|---|" + "---|" * len(sets)]
    for clip in sorted({r["clip"] for r in reference}):
        cells = []
        for _, group, field in sets:
            c = Counter(r[field] for r in group if r["clip"] == clip)
            cells.append(" / ".join(str(c[v]) for v in jc.VERDICTS))
        out.append(f"| {clip} | " + " | ".join(cells) + " |")
    kinds = list(br.FTYPES) + ["untyped"]
    out += ["", "### Owner failure types (lines rated no or unclear)", "",
            "| group | " + " | ".join(kinds) + " |", "|---|" + "---|" * len(kinds)]
    for name, group, field in sets:
        c = Counter(r["owner_ftype"] or "untyped" for r in group if r[field] != "yes")
        out.append(f"| {name} | " + " | ".join(str(c[t]) for t in kinds) + " |")
    out += ["", "### Failure types per clip (no or unclear)", ""]
    for name, group, field in sets:
        for clip in sorted({r["clip"] for r in group}):
            c = Counter(r["owner_ftype"] or "untyped" for r in group if r["clip"] == clip and r[field] != "yes")
            if c:
                out.append(f"- {name}, {clip}: " + ", ".join(f"{t} {c[t]}" for t in kinds if c[t]))
    out += ["", "### Measured, per run (no owner)", "", *measured_table(rows), "",
            "GPU memory is not recorded (integrated GPU: it shares system memory).", "", "### Arms", ""]
    for arm in ARMS:
        out.append(f"- {arm}: " + "; ".join(sorted({f"{r['model_id']}, {r['provider']}, {r['quantization']}" for r in groups[arm]})))
    out.append("- commit: " + ", ".join(sorted({r["commit"] for arm in ARMS for r in groups[arm]})))
    return out


def report(out: Path, dec1: Path) -> int:
    rows = jc.read_ratings(out)
    key = {r["sid"]: r for r in jc.read_csv(out / "key.csv")}
    if any((r["clip"], r["t"], r["text"]) != tuple(key[r["sid"]][f] for f in ("clip", "t", "text")) for r in jc.read_csv(out / "sheet.csv")):
        raise SystemExit("sheet.csv does not match key.csv (clip, t or text changed)")
    rated = sum(1 for r in rows if r["owner_verdict"])
    if len(rows) != TOTAL or len(key) != TOTAL or rated < TOTAL:
        print(f"{rated} of {TOTAL} lines rated in {out / 'sheet.csv'}; rate all of them before running report")
        return 1
    reference = load_reference(dec1)
    before = {(r["clip"], r["t"], r["text"]): r["dec1_verdict"] for r in reference}
    if any(before.get((r["clip"], r["t"], r["text"])) != r["dec1_verdict"] for r in rows if r["anchor"]):
        raise SystemExit("The anchors in key.csv do not match the Dec 1 ratings")
    text = "\n".join(build_report(rows, reference)) + "\n"
    (out / "report.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {out / 'report.md'}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("make", help="draw the pool and write the rating page, sheet, key and strips")
    mk.add_argument("--tuned", nargs=RUNS, type=Path, default=RUN_DIRS[TUNED], metavar="FOLDER", help="the tuned student's two run folders")
    mk.add_argument("--base", nargs=RUNS, type=Path, default=RUN_DIRS[BASE], metavar="FOLDER", help="the untuned student's two run folders")
    mk.add_argument("--clip-dir", type=Path, required=True, help="the prepared clip copies the arms used")
    rp = sub.add_parser("report", help="rates, rules A and B, the drift check and the measured numbers")
    for p in (mk, rp):
        p.add_argument("--dir", type=Path, default=OUT_DIR, help="the rating folder (default logs/grounding/judge_check/s68)")
        p.add_argument("--dec1", type=Path, default=DEC1_DIR, help="the Dec 1 rating folder (default logs/grounding/judge_check/s64)")
    a = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a Windows console may lack a character a model wrote
    if a.cmd == "make":
        make({TUNED: a.tuned, BASE: a.base}, a.dec1, a.clip_dir, a.dir)
        return 0
    return report(a.dir, a.dec1)


if __name__ == "__main__":
    sys.exit(main())
