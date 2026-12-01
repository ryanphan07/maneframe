"""The owner's blind rating pool for Burst 2 (DECISIONS D25 and D26): the local baseline against full precision.

    python scripts/owner_pool.py make --clip-dir <folder with the prepared clips>
        reads eval/results/s64base1, s64base2 (baseline runs) and s64bf16_1, s64bf16_2 (full-precision runs) and writes
        logs/grounding/judge_check/s64/: strips/, index.html (the owner rates here, from the strip only), sheet.csv
        (owner columns empty) and key.csv (sid -> arm and run; do not open it before rating)
    python scripts/owner_pool.py report
        grounded rate per arm, the difference and the D25/D26 verdict, also written to report.md; exits 1 until every
        line is rated
30 lines per arm: 6 per clip, 3 from each of the arm's 2 runs (seed 64), shuffled together under neutral ids. The page,
the sheet reading and the strips are those of judge_check.py and grounding_check.py.
"""
import argparse
import contextlib
import io
import json
import math
import random
import shutil
import sys
import tempfile
from collections import Counter
from fractions import Fraction
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "scripts"))

import blind_review as br  # noqa: E402
import eval_backends  # noqa: E402
import grounding_check as gc  # noqa: E402
import judge_check as jc  # noqa: E402

TAG = "s64"
SEED = 64
CLIPS = 5
RUNS = 2
PER_CLIP_RUN = 3
PER_ARM = CLIPS * RUNS * PER_CLIP_RUN
MARGIN_POINTS = 15  # D25: full precision must be at least this far above the baseline
RESULTS_DIR = REPO_DIR / "eval" / "results"
BASE_RUNS = (RESULTS_DIR / "s64base1", RESULTS_DIR / "s64base2")
FULL_RUNS = (RESULTS_DIR / "s64bf16_1", RESULTS_DIR / "s64bf16_2")
BASE_BACKENDS = ("local",)
FULL_BACKENDS = ("modal_vllm", "openrouter")  # D26: bf16 on Modal; D25's fp8 setup is the fallback
OUT_DIR = jc.rating_dir(TAG)
KEY_FIELDS = ["sid", "arm", "run", "backend", "model_id", "provider", "quantization", "commit", "prompt_hash", "window",
              "source", "source_row", "clip", "t", "text"]

Row = Dict[str, str]


def run_rows(folder: Path) -> List[Row]:
    """The lines of one finished arm run: the folder's only CSV, whose stats file says the run completed."""
    found = sorted(folder.glob("*.csv"))
    if len(found) != 1:
        raise SystemExit(f"{folder} must hold exactly one run CSV, found {len(found)}")
    path = found[0]
    stats = path.with_suffix(".stats.json")
    if not stats.is_file() or not json.loads(stats.read_text(encoding="utf-8")).get("arm", {}).get("complete"):
        raise SystemExit(f"{path} is not a completed arm run (see {stats.name})")
    rows = jc.read_csv(path)
    if not rows or any(f not in rows[0] for f in eval_backends.ARM_FIELDS):
        raise SystemExit(f"{path} has no lines with arm columns")
    return [{**r, "source": str(path), "source_row": str(n)} for n, r in enumerate(rows, 1)]


def load_arms(base: Sequence[Path], full: Sequence[Path]) -> List[List[List[Row]]]:
    """[baseline, full precision], each a list of two runs. Stops unless the four runs fit D24: two per arm, one arm name
    and backend per arm, one clean commit, one prompt, the same five clips."""
    arms = []
    for label, folders, backends in (("baseline", base, BASE_BACKENDS), ("full-precision", full, FULL_BACKENDS)):
        if len(folders) != RUNS or len({f.resolve() for f in folders}) != RUNS:
            raise SystemExit(f"The {label} arm needs {RUNS} different run folders")
        runs = [run_rows(f) for f in folders]
        names = {(r["arm"], r["backend"]) for rows in runs for r in rows}
        if len(names) != 1 or next(iter(names))[1] not in backends:
            raise SystemExit(f"The {label} runs must share one arm name and a backend in {', '.join(backends)}: {sorted(names)}")
        arms.append(runs)
    every = [r for runs in arms for rows in runs for r in rows]
    commits = {r["commit"] for r in every}
    if len(commits) != 1 or "+dirty" in next(iter(commits)):
        raise SystemExit(f"Every run must come from one clean commit (D24): {', '.join(sorted(commits))}")
    if len({r["prompt_hash"] for r in every}) != 1:
        raise SystemExit("The runs used different prompts (prompt_hash)")
    if arms[0][0][0]["arm"] == arms[1][0][0]["arm"]:
        raise SystemExit("The two arms have the same name")
    clips = {r["clip"] for r in every}
    if len(clips) != CLIPS:
        raise SystemExit(f"Expected {CLIPS} clips, found {len(clips)}")
    return arms


def pick_pool(arms: List[List[List[Row]]], seed: int = SEED) -> List[Row]:
    """PER_CLIP_RUN random lines for every arm x run x clip, shuffled together and numbered sid 1..n. Stops when a cell
    has too few lines: it is never filled from elsewhere."""
    rng = random.Random(seed)
    clips = sorted({r["clip"] for runs in arms for rows in runs for r in rows})
    picked: List[Row] = []
    short: List[str] = []
    for runs in arms:
        for n, rows in enumerate(runs, 1):
            for clip in clips:
                cell = [r for r in rows if r["clip"] == clip]
                if len(cell) < PER_CLIP_RUN:
                    short.append(f"{cell[0]['arm'] if cell else rows[0]['arm']} run {n} {clip}: {len(cell)} of {PER_CLIP_RUN}")
                    continue
                picked += [{**r, "run": str(n)} for r in rng.sample(cell, PER_CLIP_RUN)]
    if short:
        raise SystemExit("Too few lines to draw the pool: " + "; ".join(short))
    rng.shuffle(picked)
    return [{**r, "sid": str(n)} for n, r in enumerate(picked, 1)]


def render_strips(lines: List[Row], clip_dir: Path, out: Path) -> Dict[str, str]:
    """sid -> strip path under `out`, rendered by grounding_check.extract (t-1.5, t, t+1.5, cropped as the model saw it).
    extract's own files carry arm columns, so they stay in a temporary folder."""
    (out / "strips").mkdir(parents=True, exist_ok=True)
    names: Dict[str, str] = {}
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "pool.csv"
        jc.write_csv(source, ["clip", "t", "style", "prompt_hash"], lines)
        with contextlib.redirect_stdout(io.StringIO()):
            sheet = gc.extract(source, clip_dir, Path(tmp) / "strips")
        for line, row in zip(lines, jc.read_csv(sheet)):
            if not row["image"]:
                raise SystemExit(f"No frames for {line['clip']} at t={line['t']}")
            names[line["sid"]] = f"strips/{int(line['sid']):02d}.jpg"
            shutil.copyfile(Path(tmp) / "strips" / row["image"], out / names[line["sid"]])
    return names


def render_page(rows: List[Row], folder: str) -> str:
    """judge_check's rating page without a rubric, with its own title and localStorage key."""
    return (jc.PAGE.replace("@@TITLE@@", f"Owner rating pool {TAG}").replace("@@RUBRIC@@", "")
            .replace("@@STORE@@", jc._js(f"owner-pool-{TAG}")).replace("@@TYPES@@", jc._js(list(br.FTYPES)))
            .replace("@@FIELDS@@", jc._js(jc.SHEET_FIELDS)).replace("@@FOLDER@@", jc._js(folder))
            .replace("@@ROWS@@", jc._js(rows)))


def make(base: Sequence[Path], full: Sequence[Path], clip_dir: Path, out: Path) -> None:
    sheet = out / "sheet.csv"
    if sheet.exists() and any((r.get("owner_verdict") or "").strip() or (r.get("owner_note") or "").strip() for r in jc.read_csv(sheet)):
        raise SystemExit(f"{sheet} already holds ratings; move it away before running make again")
    lines = pick_pool(load_arms(base, full))
    names = render_strips(lines, clip_dir, out)
    page_rows = [{"sid": r["sid"], "clip": r["clip"], "t": r["t"], "text": r["text"], "strip": names[r["sid"]]} for r in lines]
    jc.write_csv(out / "key.csv", KEY_FIELDS, lines)
    jc.write_csv(sheet, jc.SHEET_FIELDS, page_rows)
    (out / "index.html").write_text(render_page(page_rows, str(out)), encoding="utf-8")
    print(f"{len(page_rows)} lines and strips in {out}. Rate them in index.html, Save ratings over sheet.csv, then run report. Do not open key.csv.")


# --- statistics ---

def newcombe(k1: int, n1: int, k2: int, n2: int, z: float = 1.96) -> Tuple[float, float]:
    """Newcombe's hybrid score interval (his method 10) for the difference of two independent proportions, p1 - p2."""
    p1, p2 = k1 / n1, k2 / n2
    low1, high1 = br.wilson(k1, n1, z)
    low2, high2 = br.wilson(k2, n2, z)
    d = p1 - p2
    return (d - math.sqrt((p1 - low1) ** 2 + (high2 - p2) ** 2), d + math.sqrt((high1 - p1) ** 2 + (p2 - low2) ** 2))


def wins_clearly(k_full: int, n_full: int, k_base: int, n_base: int) -> bool:
    """D25: at least MARGIN_POINTS above the baseline (exact fractions) and the interval of the difference above 0."""
    margin = Fraction(k_full, n_full) - Fraction(k_base, n_base)
    return margin >= Fraction(MARGIN_POINTS, 100) and newcombe(k_full, n_full, k_base, n_base)[0] > 0


def _points(value: float) -> str:
    return f"{100 * value:+.1f}"


def build_report(rows: List[Row]) -> List[str]:
    """`rows` are the rated lines (judge_check.read_ratings). The baseline is the arm on a BASE_BACKENDS backend."""
    base = sorted({r["arm"] for r in rows if r["backend"] in BASE_BACKENDS})
    full = sorted({r["arm"] for r in rows if r["backend"] in FULL_BACKENDS})
    if len(base) != 1 or len(full) != 1:
        raise SystemExit("key.csv must hold one baseline arm and one full-precision arm")
    arms = [base[0], full[0]]
    of = {a: [r for r in rows if r["arm"] == a] for a in arms}
    k = {a: sum(r["owner_verdict"] == "yes" for r in of[a]) for a in arms}
    n = {a: len(of[a]) for a in arms}
    out = [f"# Owner rating {TAG}: {arms[1]} against {arms[0]}", "",
           f"n = {len(rows)} rated lines, rated by the owner from the strip only (DECISIONS D25 and D26)", "",
           "## Grounded rate (yes against no or unclear)", "",
           "| arm | quantization | n | grounded | rate | Wilson 95% interval |", "|---|---|---|---|---|---|"]
    for a in arms:
        low, high = br.wilson(k[a], n[a])
        quant = ", ".join(sorted({r["quantization"] for r in of[a]}))
        out.append(f"| {a} | {quant} | {n[a]} | {k[a]} | {k[a] / n[a]:.1%} | {low:.1%} to {high:.1%} |")
    b, f = arms
    diff = k[f] / n[f] - k[b] / n[b]
    low, high = newcombe(k[f], n[f], k[b], n[b])
    won = wins_clearly(k[f], n[f], k[b], n[b])
    reasons = []
    if Fraction(k[f], n[f]) - Fraction(k[b], n[b]) < Fraction(MARGIN_POINTS, 100):
        reasons.append(f"the difference is under {MARGIN_POINTS} points")
    if not low > 0:
        reasons.append("the interval does not lie above 0")
    verdict = (f"{f} wins clearly: at least {MARGIN_POINTS} points above {b} and the interval excludes 0" if won
               else f"nothing wins: " + " and ".join(reasons))
    out += ["", f"- difference, {f} minus {b}: {_points(diff)} points",
            f"- Newcombe 95% interval of the difference: {_points(low)} to {_points(high)} points",
            f"- D25/D26 verdict: {verdict}", "",
            "## Reported, not deciding", "",
            "### yes / no / unclear per arm", "",
            "| arm | " + " | ".join(jc.VERDICTS) + " |", "|---|" + "---|" * len(jc.VERDICTS)]
    for a in arms:
        c = Counter(r["owner_verdict"] for r in of[a])
        out.append(f"| {a} | " + " | ".join(f"{c[v]} ({c[v] / n[a]:.1%})" for v in jc.VERDICTS) + " |")
    out += ["", "### Per clip (yes / no / unclear)", "", "| clip | " + " | ".join(arms) + " |", "|---|" + "---|" * len(arms)]
    for clip in sorted({r["clip"] for r in rows}):
        cells = []
        for a in arms:
            c = Counter(r["owner_verdict"] for r in of[a] if r["clip"] == clip)
            cells.append(" / ".join(str(c[v]) for v in jc.VERDICTS))
        out.append(f"| {clip} | " + " | ".join(cells) + " |")
    kinds = list(br.FTYPES) + ["untyped"]
    out += ["", "### Owner failure types (lines rated no or unclear)", "",
            "| arm | " + " | ".join(kinds) + " |", "|---|" + "---|" * len(kinds)]
    for a in arms:
        c = Counter(r["owner_ftype"] or "untyped" for r in of[a] if r["owner_verdict"] != "yes")
        out.append(f"| {a} | " + " | ".join(str(c[t]) for t in kinds) + " |")
    commits = ", ".join(sorted({r["commit"] for r in rows}))
    out += ["", "### Arms", ""]
    for a in arms:
        about = sorted({f"{r['model_id']}, {r['provider']}, {r['quantization']}" for r in of[a]})
        out.append(f"- {a}: " + "; ".join(about))
    out.append(f"- commit: {commits}")
    return out


def report(out: Path) -> int:
    rows = jc.read_ratings(out)
    key = jc.read_csv(out / "key.csv")
    expected = {r["sid"]: (r["clip"], r["t"], r["text"]) for r in key}
    if any((r["clip"], r["t"], r["text"]) != expected[r["sid"]] for r in jc.read_csv(out / "sheet.csv")):
        raise SystemExit("sheet.csv does not match key.csv (clip, t or text changed)")
    rated = sum(1 for r in rows if r["owner_verdict"])
    if rated < len(key) or len(key) != 2 * PER_ARM:
        print(f"{rated} of {2 * PER_ARM} lines rated in {out / 'sheet.csv'}; rate all of them before running report")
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
    mk.add_argument("--base", nargs=RUNS, type=Path, default=list(BASE_RUNS), metavar="FOLDER", help="the baseline's two run folders")
    mk.add_argument("--full", nargs=RUNS, type=Path, default=list(FULL_RUNS), metavar="FOLDER", help="the full-precision arm's two run folders")
    mk.add_argument("--clip-dir", type=Path, required=True, help="the prepared clip copies the arms used")
    rp = sub.add_parser("report", help="rates, difference and the D25/D26 verdict from the rated sheet")
    for p in (mk, rp):
        p.add_argument("--dir", type=Path, default=OUT_DIR, help="the rating folder (default logs/grounding/judge_check/s64)")
    a = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # a Windows console may lack a character a model wrote
    if a.cmd == "make":
        make(a.base, a.full, a.clip_dir, a.dir)
        return 0
    return report(a.dir)


if __name__ == "__main__":
    sys.exit(main())
