"""The owner's blind rating pool for Burst 4 gate 2 (DECISIONS D32): Qwen4 IQ4_XS against Qwen3.6 Q3, both on llama.cpp b13042.

    python scripts/qwen4_pool.py make --clip-dir <folder with the prepared clips>
        reads eval/results/s72q3_1, s72q3_2, s72qwen4_1, s72qwen4_2 (--q3 and --qwen4 name other folders) and writes
        logs/grounding/judge_check/s72/: strips/, index.html (the owner rates here, from the strip only), sheet.csv (owner
        columns empty) and key.csv (sid -> arm, run; do not open it before rating)
    python scripts/qwen4_pool.py report
        grounded rate per arm, the difference with its Newcombe 95% interval and the gate 2 verdict, also written to
        report.md; exits 1 until every line is rated
80 lines: 4 per clip per run of each arm (40 per arm), drawn with seed 72 and shuffled together under neutral ids. No
anchors, no reference ratings, no drift check: both arms are rated in one sitting. Strips, page, sheet reading and
intervals are those of owner_pool.py, judge_check.py and student_pool.py. A run folder may hold server.json (from the
run's memory log: free_gb_at_start, free_gb_min, peak_working_set_bytes, gguf_bytes); the report shows "not recorded"
for what is missing.
"""
import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "scripts"))

import blind_review as br  # noqa: E402
import eval_backends  # noqa: E402
import judge_check as jc  # noqa: E402
import owner_pool as op  # noqa: E402
import student_pool as sp  # noqa: E402

TAG = "s72"
SEED = 72
CLIPS = 5
RUNS = 2
PER_CLIP_RUN = 4
PER_ARM = CLIPS * RUNS * PER_CLIP_RUN
TOTAL = 2 * PER_ARM
Q3, QWEN4 = "q3_b13042", "qwen4_iq4xs"
ARMS = (QWEN4, Q3)
ARM_GGUF = {Q3: "Qwen3.6-35B-A3B-UD-Q3_K_XL", QWEN4: "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002"}
MARGIN_POINTS = 20  # D32: Qwen4 passes when the interval's lower end is above minus this
RUN_DIRS = {Q3: [op.RESULTS_DIR / "s72q3_1", op.RESULTS_DIR / "s72q3_2"],
            QWEN4: [op.RESULTS_DIR / "s72qwen4_1", op.RESULTS_DIR / "s72qwen4_2"]}
OUT_DIR = jc.rating_dir(TAG)
KEY_FIELDS = op.KEY_FIELDS

Row = Dict[str, str]


def load_runs(folders: Dict[str, Sequence[Path]]) -> Dict[str, List[List[Row]]]:
    """arm -> its two runs. Stops unless the four runs fit D32: four different folders, the right arm name, GGUF and
    local backend, one clean commit, one prompt and the same clips."""
    paths = [p.resolve() for arm in ARMS for p in folders[arm]]
    if any(len(folders[arm]) != RUNS for arm in ARMS) or len(set(paths)) != len(ARMS) * RUNS:
        raise SystemExit(f"Each arm needs {RUNS} run folders, {len(ARMS) * RUNS} different folders in all")
    arms: Dict[str, List[List[Row]]] = {}
    for arm in ARMS:
        runs = [op.run_rows(p) for p in folders[arm]]
        names = {(r["arm"], r["backend"]) for rows in runs for r in rows}
        if names != {(arm, "local")}:
            raise SystemExit(f"The {arm} runs must all be arm {arm} on the local backend: {sorted(names)}")
        models = {r["model_id"] for rows in runs for r in rows}
        if {eval_backends.gguf_stem(m) for m in models} != {ARM_GGUF[arm].lower()}:
            raise SystemExit(f"The {arm} runs must come from {ARM_GGUF[arm]}: {sorted(models)}")
        arms[arm] = runs
    every = [r for arm in ARMS for rows in arms[arm] for r in rows]
    commits = {r["commit"] for r in every}
    if len(commits) != 1 or "+dirty" in next(iter(commits)):
        raise SystemExit(f"Every run must come from one clean commit (D24): {', '.join(sorted(commits))}")
    hashes = {r["prompt_hash"] for r in every}
    if len(hashes) != 1:
        raise SystemExit(f"The runs used different prompts (prompt_hash): {', '.join(sorted(hashes))}")
    clips = {r["clip"] for r in every}
    if len(clips) != CLIPS:
        raise SystemExit(f"Expected {CLIPS} clips, found {len(clips)}")
    for arm in ARMS:
        for n, rows in enumerate(arms[arm], 1):
            got = {r["clip"] for r in rows}
            if got != clips:
                raise SystemExit(f"{arm} run {n} has clips {sorted(got)}, not the {CLIPS} clips of the other runs")
    return arms


def pick_pool(arms: Dict[str, List[List[Row]]], seed: int = SEED) -> List[Row]:
    """PER_CLIP_RUN random lines for every arm x run x clip, shuffled together and numbered sid 1..n. Stops when a cell
    has too few lines: it is never filled from elsewhere."""
    rng = random.Random(seed)
    clips = sorted({r["clip"] for runs in arms.values() for rows in runs for r in rows})
    picked: List[Row] = []
    short: List[str] = []
    for arm in ARMS:
        for n, rows in enumerate(arms[arm], 1):
            for clip in clips:
                cell = [r for r in rows if r["clip"] == clip]
                if len(cell) < PER_CLIP_RUN:
                    short.append(f"{arm} run {n} {clip}: {len(cell)} of {PER_CLIP_RUN}")
                    continue
                picked += [{**r, "run": str(n)} for r in rng.sample(cell, PER_CLIP_RUN)]
    if short:
        raise SystemExit("Too few lines to draw the pool: " + "; ".join(short))
    rng.shuffle(picked)
    return [{**r, "sid": str(n)} for n, r in enumerate(picked, 1)]


def render_page(rows: List[Row], folder: str) -> str:
    """owner_pool's page with this pool's title and localStorage key, so no earlier pool's saved verdicts show."""
    page = op.render_page(rows, folder)
    for old, new in ((f"Owner rating pool {op.TAG}", f"Owner rating pool {TAG}"), (f"owner-pool-{op.TAG}", f"owner-pool-{TAG}")):
        if page.count(old) != 1:
            raise SystemExit(f"The rating page must contain {old!r} exactly once, found {page.count(old)}")
        page = page.replace(old, new)
    return page


def make(folders: Dict[str, Sequence[Path]], clip_dir: Path, out: Path) -> None:
    sheet = out / "sheet.csv"
    if sheet.exists() and any((r.get(f) or "").strip() for r in jc.read_csv(sheet) for f in ("owner_verdict", "owner_ftype", "owner_note")):
        raise SystemExit(f"{sheet} already holds ratings; move it away before running make again")
    lines = pick_pool(load_runs(folders))
    names = op.render_strips(lines, clip_dir, out)
    page_rows = [{"sid": r["sid"], "clip": r["clip"], "t": r["t"], "text": r["text"], "strip": names[r["sid"]]} for r in lines]
    jc.write_csv(out / "key.csv", KEY_FIELDS, lines)
    jc.write_csv(sheet, jc.SHEET_FIELDS, page_rows)
    (out / "index.html").write_text(render_page(page_rows, str(out)), encoding="utf-8")
    print(f"{len(page_rows)} lines and strips in {out}. Rate them in index.html, Save ratings over sheet.csv, then run report. Do not open key.csv.")


# --- the rule ---

def gate2(k_qwen4: int, n_qwen4: int, k_q3: int, n_q3: int) -> bool:
    """D32: the lower end of the Newcombe 95% interval of (Qwen4 minus Q3) is above -MARGIN_POINTS points."""
    return op.newcombe(k_qwen4, n_qwen4, k_q3, n_q3)[0] > -MARGIN_POINTS / 100


# --- measured, without the owner ---

def run_measures(source: Path) -> Dict[str, Any]:
    """student_pool's numbers of one run, plus free memory at start and its minimum from server.json beside it."""
    beside = source.parent / "server.json"
    server = json.loads(beside.read_text(encoding="utf-8")) if beside.is_file() else {}
    return {**sp.run_measures(source), "free_start": server.get("free_gb_at_start"), "free_min": server.get("free_gb_min")}


def _free(value: Optional[float]) -> str:
    return "not recorded" if value is None else f"{value:.2f} GB"


def measured_table(rows: List[Row]) -> List[str]:
    out = ["| arm | run | windows | failed | schema-valid | calls | s/window mean | free memory at start | free memory min | peak working set | GGUF size |",
           "|---|---|---|---|---|---|---|---|---|---|---|"]
    for arm in ARMS:
        for run in range(1, RUNS + 1):
            sources = {r["source"] for r in rows if r["arm"] == arm and r["run"] == str(run)}
            m = run_measures(Path(sources.pop()))
            valid = "not derivable" if m["schema_valid"] is None else str(m["schema_valid"])
            out.append(f"| {arm} | {run} ({m['folder']}) | {m['windows']} | {m['failed']} | {valid} | {m['calls']} | {m['seconds']} | "
                       f"{_free(m['free_start'])} | {_free(m['free_min'])} | {sp._gb(m['peak'])} | {sp._gb(m['bytes'])} |")
    return out


# --- report ---

def build_report(rows: List[Row]) -> List[str]:
    """`rows` are the rated lines of this pool (judge_check.read_ratings)."""
    groups = {arm: [r for r in rows if r["arm"] == arm] for arm in ARMS}
    k = {arm: sum(r["owner_verdict"] == "yes" for r in g) for arm, g in groups.items()}
    n = {arm: len(g) for arm, g in groups.items()}
    low, high = op.newcombe(k[QWEN4], n[QWEN4], k[Q3], n[Q3])
    passed = gate2(k[QWEN4], n[QWEN4], k[Q3], n[Q3])
    out = [f"# Owner rating {TAG}: {QWEN4} against {Q3} (Burst 4 gate 2)", "",
           f"n = {len(rows)} lines ({n[QWEN4]} {QWEN4}, {n[Q3]} {Q3}), rated from the strip only in one sitting (DECISIONS D32)", "",
           "## Grounded rate (yes against no or unclear)", "",
           "| arm | n | grounded | rate | Wilson 95% interval |", "|---|---|---|---|---|",
           *(sp._rate_row(arm, k[arm], n[arm]) for arm in ARMS), "",
           "## Gate 2", "",
           f"- difference, {QWEN4} minus {Q3}: {op._points(k[QWEN4] / n[QWEN4] - k[Q3] / n[Q3])} points; "
           f"Newcombe 95% interval {op._points(low)} to {op._points(high)} points",
           f"- Gate 2: {'PASS' if passed else 'FAIL'} (lower end > -{MARGIN_POINTS} points)"]
    out += ["", "## Reported, not deciding", "", "### yes / no / unclear", "",
            "| arm | " + " | ".join(jc.VERDICTS) + " |", "|---|" + "---|" * len(jc.VERDICTS)]
    for arm in ARMS:
        c = Counter(r["owner_verdict"] for r in groups[arm])
        out.append(f"| {arm} | " + " | ".join(str(c[v]) for v in jc.VERDICTS) + " |")
    out += ["", "### Per clip (yes / no / unclear)", "", "| clip | " + " | ".join(ARMS) + " |", "|---|" + "---|" * len(ARMS)]
    for clip in sorted({r["clip"] for r in rows}):
        cells = []
        for arm in ARMS:
            c = Counter(r["owner_verdict"] for r in groups[arm] if r["clip"] == clip)
            cells.append(" / ".join(str(c[v]) for v in jc.VERDICTS))
        out.append(f"| {clip} | " + " | ".join(cells) + " |")
    kinds = list(br.FTYPES) + ["untyped"]
    out += ["", "### Owner failure types (lines rated no or unclear)", "",
            "| arm | " + " | ".join(kinds) + " |", "|---|" + "---|" * len(kinds)]
    for arm in ARMS:
        c = Counter(r["owner_ftype"] or "untyped" for r in groups[arm] if r["owner_verdict"] != "yes")
        out.append(f"| {arm} | " + " | ".join(str(c[t]) for t in kinds) + " |")
    out += ["", "### Measured, per run (no owner)", "", *measured_table(rows), "",
            "GPU memory is not recorded (integrated GPU: it shares system memory).", "", "### Arms", ""]
    for arm in ARMS:
        out.append(f"- {arm}: " + "; ".join(sorted({f"{r['model_id']}, {r['provider']}, {r['quantization']}" for r in groups[arm]})))
    out.append("- commit: " + ", ".join(sorted({r["commit"] for r in rows})))
    return out


def report(out: Path) -> int:
    rows = jc.read_ratings(out)
    key = {r["sid"]: r for r in jc.read_csv(out / "key.csv")}
    if any((r["clip"], r["t"], r["text"]) != tuple(key[r["sid"]][f] for f in ("clip", "t", "text")) for r in jc.read_csv(out / "sheet.csv")):
        raise SystemExit("sheet.csv does not match key.csv (clip, t or text changed)")
    rated = sum(1 for r in rows if r["owner_verdict"])
    if len(rows) != TOTAL or len(key) != TOTAL or rated < TOTAL:
        print(f"{rated} of {TOTAL} lines rated in {out / 'sheet.csv'}; rate all of them before running report")
        return 1
    text = "\n".join(build_report(rows)) + "\n"
    (out / "report.md").write_text(text, encoding="utf-8")
    print(text)
    print(f"Wrote {out / 'report.md'}")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("make", help="draw the pool and write the rating page, sheet, key and strips")
    mk.add_argument("--q3", nargs=RUNS, type=Path, default=RUN_DIRS[Q3], metavar="FOLDER", help=f"the {Q3} arm's two run folders")
    mk.add_argument("--qwen4", nargs=RUNS, type=Path, default=RUN_DIRS[QWEN4], metavar="FOLDER", help=f"the {QWEN4} arm's two run folders")
    mk.add_argument("--clip-dir", type=Path, required=True, help="the prepared clip copies the arms used")
    rp = sub.add_parser("report", help="grounded rates, the gate 2 verdict and the measured numbers")
    for p in (mk, rp):
        p.add_argument("--dir", type=Path, default=OUT_DIR, help=f"the rating folder (default logs/grounding/judge_check/{TAG})")
    a = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a Windows console may lack a character a model wrote
    if a.cmd == "make":
        make({Q3: a.q3, QWEN4: a.qwen4}, a.clip_dir, a.dir)
        return 0
    return report(a.dir)


if __name__ == "__main__":
    sys.exit(main())
