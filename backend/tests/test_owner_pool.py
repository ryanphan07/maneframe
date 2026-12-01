"""The owner's rating pool (scripts/owner_pool.py): sampling, what the rater sees, the intervals and the verdict.
Real strips are rendered from tiny generated clips; nothing leaves the test folder."""
import csv
import json
import sys
from collections import Counter
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import eval_backends as eb  # noqa: E402
import eval_commentary as ev  # noqa: E402
import judge_check as jc  # noqa: E402
import owner_pool as op  # noqa: E402

CLIP_NAMES = [f"clip{i}.avi" for i in range(1, 6)]
COMMIT = "feedc0de12"
BASE = dict(arm="base_local", backend="local", model_id="Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf",
            provider="llama-server, this PC", quantization="UD-Q3_K_XL", commit=COMMIT)
FULL = dict(arm="modal_bf16", backend="modal_vllm", model_id="Qwen/Qwen3.6-35B-A3B", provider="Modal H200, vLLM",
            quantization="bf16@345d467b11", commit=COMMIT)
SECRETS = ["base_local", "modal", "Modal", "H200", "llama", "bf16", "Qwen", "Q3_K", "vLLM", COMMIT, "5d0d5557"]


def write_run(folder, arm, run, per_clip=5, complete=True, name="20261201-000000"):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.csv"
    rows = []
    for c, clip in enumerate(CLIP_NAMES):
        for i in range(per_clip):
            # texts are neutral and unique per arm and run, so a test can trace a line without naming its arm
            tag = f"{'x' if arm['backend'] == 'local' else 'y'}{run}"
            rows.append({"clip": clip, "window": i + 1, "t": f"{0.5 + 0.3 * i:.2f}", "style": "hype",
                         "prompt_hash": "5d0d5557", "text": f"line {tag} {c} {i}", "rating": "", **arm})
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=ev.FIELDS + eb.ARM_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    path.with_suffix(".stats.json").write_text(json.dumps({"arm": {"complete": complete}}), encoding="utf-8")
    return folder


@pytest.fixture
def runs(tmp_path):
    base = [write_run(tmp_path / f"runs/base{n}", BASE, n) for n in (1, 2)]
    full = [write_run(tmp_path / f"runs/full{n}", FULL, n) for n in (1, 2)]
    return base, full


@pytest.fixture
def clip_dir(tmp_path):
    folder = tmp_path / "prepared"
    folder.mkdir()
    for n, name in enumerate(CLIP_NAMES):
        writer = cv2.VideoWriter(str(folder / name), cv2.VideoWriter_fourcc(*"MJPG"), 5.0, (160, 90))
        for i in range(20):
            frame = np.full((90, 160, 3), 20 + 10 * n, np.uint8)
            cv2.rectangle(frame, (10 + 3 * i, 20), (40 + 3 * i, 70), (255, 255, 255), -1)
            writer.write(frame)
        writer.release()
    return folder


def test_pool_is_six_per_clip_per_arm_three_from_each_run_and_repeatable(runs):
    arms = op.load_arms(*runs)
    pool = op.pick_pool(arms)
    assert op.PER_ARM == 30 and len(pool) == 60 and [r["sid"] for r in pool] == [str(i) for i in range(1, 61)]
    assert Counter((r["arm"], r["run"], r["clip"]) for r in pool) == {
        (arm, run, clip): 3 for arm in ("base_local", "modal_bf16") for run in ("1", "2") for clip in CLIP_NAMES}
    assert set(Counter((r["arm"], r["clip"]) for r in pool).values()) == {6}
    assert len({(r["source"], r["source_row"]) for r in pool}) == 60
    assert op.pick_pool(arms) == pool and op.pick_pool(arms, seed=65) != pool
    assert len({r["arm"] for r in pool[:15]}) == 2  # shuffled together, not one arm after the other


def test_pool_is_never_filled_from_elsewhere_when_a_cell_is_short(tmp_path, runs):
    base, full = runs
    short = write_run(tmp_path / "runs/short", FULL, 2, per_clip=2)
    with pytest.raises(SystemExit, match="run 2 clip1.avi: 2 of 3"):
        op.pick_pool(op.load_arms(base, [full[0], short]))


@pytest.mark.parametrize("change,message", [
    (dict(commit="0123456789"), "one clean commit"),
    (dict(commit=COMMIT + "+dirty"), "one clean commit"),
    (dict(arm="other"), "share one arm name"),
    (dict(backend="modal"), "share one arm name"),
])
def test_runs_that_do_not_belong_together_are_refused(tmp_path, runs, change, message):
    base, full = runs
    odd = write_run(tmp_path / "runs/odd", {**FULL, **change}, 2)
    with pytest.raises(SystemExit, match=message):
        op.load_arms(base, [full[0], odd])


def test_the_l4_timing_arm_and_unfinished_or_ambiguous_runs_are_refused(tmp_path, runs):
    base, full = runs
    l4 = [write_run(tmp_path / f"runs/l4_{n}", {**BASE, "arm": "modal_l4", "backend": "modal"}, n) for n in (1, 2)]
    with pytest.raises(SystemExit, match="full-precision runs"):
        op.load_arms(base, l4)
    unfinished = write_run(tmp_path / "runs/unfinished", FULL, 2, complete=False)
    with pytest.raises(SystemExit, match="not a completed arm run"):
        op.load_arms(base, [full[0], unfinished])
    with pytest.raises(SystemExit, match="2 different run folders"):
        op.load_arms(base, [full[0], full[0]])
    write_run(full[1], FULL, 2, name="20261201-999999")
    with pytest.raises(SystemExit, match="exactly one run CSV"):
        op.load_arms(base, full)


def test_page_and_sheet_hold_no_arm_data(tmp_path, runs, clip_dir, capsys):
    out = tmp_path / "s64"
    assert op.main(["make", "--base", *map(str, runs[0]), "--full", *map(str, runs[1]), "--clip-dir", str(clip_dir),
                    "--dir", str(out)]) == 0
    page = (out / "index.html").read_text(encoding="utf-8")
    sheet_text = (out / "sheet.csv").read_text(encoding="utf-8-sig")
    printed = capsys.readouterr().out.replace(str(tmp_path), "")
    for secret in SECRETS:
        assert secret not in page.replace(json.dumps(str(out)), "") and secret not in sheet_text and secret not in printed
    assert "ubric" not in page and "owner-pool-s64" in page and "judge-check" not in page
    sheet = jc.read_csv(out / "sheet.csv")
    assert list(sheet[0]) == jc.SHEET_FIELDS and len(sheet) == 60
    assert all(r["owner_verdict"] == r["owner_ftype"] == r["owner_note"] == "" for r in sheet)
    page_rows = json.loads(page.split("const ROWS = ")[1].split(", TYPES = ")[0])
    assert {frozenset(r) for r in page_rows} == {frozenset(["sid", "clip", "t", "text", "strip"])}
    assert sorted(p.name for p in (out / "strips").iterdir()) == [f"{i:02d}.jpg" for i in range(1, 61)]
    assert sorted(p.name for p in out.iterdir()) == ["index.html", "key.csv", "sheet.csv", "strips"]
    strip = cv2.imread(str(out / page_rows[0]["strip"]))
    assert strip.shape[1] == 3 * 480  # frames at t-1.5, t and t+1.5
    key = jc.read_csv(out / "key.csv")
    assert Counter(r["arm"] for r in key) == {"base_local": 30, "modal_bf16": 30}


def rate(out, full_yes, base_yes, leave=0):
    """Fill the sheet: the first `full_yes` full-precision and `base_yes` baseline lines are yes, the rest no (pose)."""
    key = {r["sid"]: r for r in jc.read_csv(out / "key.csv")}
    sheet = jc.read_csv(out / "sheet.csv")
    left = {"modal_bf16": full_yes, "base_local": base_yes}
    for i, row in enumerate(sheet):
        arm = key[row["sid"]]["arm"]
        yes = left[arm] > 0
        left[arm] -= 1
        if i >= len(sheet) - leave:
            row["owner_verdict"], row["owner_ftype"] = "", ""
        else:
            row["owner_verdict"], row["owner_ftype"] = ("yes", "") if yes else ("no", "pose")
    jc.write_csv(out / "sheet.csv", jc.SHEET_FIELDS, sheet)


@pytest.fixture
def pool_dir(tmp_path, runs, clip_dir):
    out = tmp_path / "s64"
    op.make(runs[0], runs[1], clip_dir, out)
    return out


def test_report_waits_for_every_rating_and_make_keeps_ratings(pool_dir, runs, clip_dir, capsys):
    assert op.report(pool_dir) == 1 and "0 of 60" in capsys.readouterr().out
    rate(pool_dir, 20, 10, leave=1)
    assert op.report(pool_dir) == 1 and "59 of 60" in capsys.readouterr().out
    assert not (pool_dir / "report.md").exists()
    with pytest.raises(SystemExit, match="already holds ratings"):
        op.make(runs[0], runs[1], clip_dir, pool_dir)


def test_report_when_full_precision_wins(pool_dir, capsys):
    rate(pool_dir, 27, 12)
    assert op.main(["report", "--dir", str(pool_dir)]) == 0
    text = (pool_dir / "report.md").read_text(encoding="utf-8")
    assert "| base_local | UD-Q3_K_XL | 30 | 12 | 40.0% |" in text
    assert "| modal_bf16 | bf16@345d467b11 | 30 | 27 | 90.0% | 74.4% to 96.5% |" in text
    assert "difference, modal_bf16 minus base_local: +50.0 points" in text
    assert "D25/D26 verdict: modal_bf16 wins clearly" in text
    assert "| base_local | 12 (40.0%) | 18 (60.0%) | 0 (0.0%) |" in text
    assert "| base_local | 0 | 18 | 0 | 0 | 0 | 0 | 0 |" in text  # failure types: pose
    assert all(f"| {clip} | " in text for clip in CLIP_NAMES)
    assert text in capsys.readouterr().out


@pytest.mark.parametrize("full_yes,reason", [
    (22, "the interval does not lie above 0"),  # +16.7 points, interval includes 0
    (19, "the difference is under 15 points"),
    (5, "the difference is under 15 points"),  # clearly worse: still nothing wins
])
def test_report_when_nothing_wins(pool_dir, full_yes, reason):
    rate(pool_dir, full_yes, 17)
    assert op.report(pool_dir) == 0
    text = (pool_dir / "report.md").read_text(encoding="utf-8")
    assert "D25/D26 verdict: nothing wins" in text and reason in text and "wins clearly" not in text


def test_report_refuses_a_sheet_that_changed(pool_dir):
    rate(pool_dir, 20, 10)
    sheet = jc.read_csv(pool_dir / "sheet.csv")
    sheet[3]["text"] += "!"
    jc.write_csv(pool_dir / "sheet.csv", jc.SHEET_FIELDS, sheet)
    with pytest.raises(SystemExit, match="does not match"):
        op.report(pool_dir)


def test_wilson_and_newcombe_on_known_values():
    assert op.br.wilson(15, 30) == pytest.approx((0.3315, 0.6685), abs=5e-4)
    assert op.br.wilson(0, 10) == pytest.approx((0.0, 0.2775), abs=5e-4)
    # Newcombe 1998 (Statistics in Medicine 17:873), table II, method 10
    assert op.newcombe(56, 70, 48, 80) == pytest.approx((0.0524, 0.3339), abs=5e-5)
    assert op.newcombe(9, 10, 3, 10) == pytest.approx((0.1705, 0.8090), abs=5e-5)
    assert op.newcombe(10, 10, 0, 20)[1] == pytest.approx(1.0)
    low, high = op.newcombe(15, 30, 15, 30)
    assert low == pytest.approx(-high)


def test_the_margin_is_exact_and_both_conditions_are_needed():
    assert op.wins_clearly(190, 200, 160, 200)  # exactly 15 points, interval above 0
    assert not op.wins_clearly(189, 200, 160, 200)  # 14.5 points
    assert not op.wins_clearly(20, 30, 15, 30)  # 16.7 points, interval includes 0
    assert not op.wins_clearly(10, 30, 25, 30)  # the other way round
