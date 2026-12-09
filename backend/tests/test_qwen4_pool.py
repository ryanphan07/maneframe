"""The s72 rating pool (scripts/qwen4_pool.py): what make refuses, the draw, what the rater sees and the gate 2 rule.
Run folders and clips are synthetic; strips are rendered from tiny generated clips."""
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
import qwen4_pool as qp  # noqa: E402

CLIP_NAMES = [f"clip{i}.avi" for i in range(1, 6)]
COMMIT = "a4ab5b58ea"
HASH = "5d0d5557"
LOCAL = dict(backend="local", provider="llama-server, this PC", commit=COMMIT, prompt_hash=HASH)
Q3 = dict(arm="q3_b13042", model_id="Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf", quantization="UD-Q3_K_XL", **LOCAL)
QWEN4 = dict(arm="qwen4_iq4xs", model_id="Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf", quantization="unknown", **LOCAL)
SECRETS = ["q3_b13042", "qwen4", "Qwen", "IQ4", "Q3_K", "b13042", "llama", COMMIT, HASH, "s64", "s68"]


def stats_for(windows=20):
    calls = [{"ok": True, "finish_reason": "stop", "schema_sent": True} for _ in range(windows)]
    return {"windows": [{"clip": "c", "window": i + 1, "seconds": 37.0, "calls": 1} for i in range(windows)],
            "arm": {"complete": True, "failed_windows": [], "calls": calls, "window_seconds_mean": 37.2}}


def write_run(folder, arm, run, per_clip=6, clips=CLIP_NAMES, server=None, short=None, **change):
    """A finished run: `per_clip` lines per clip, except `short` = (clip, lines) for one clip."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "20261208-000000.csv"
    fields = {**arm, **change}
    tag = "x" if arm["arm"] == "qwen4_iq4xs" else "y"
    rows = []
    for c, name in enumerate(clips):
        count = short[1] if short and short[0] == name else per_clip
        for i in range(count):
            rows.append({"clip": name, "window": i + 1, "t": f"{0.5 + 0.3 * i:.2f}", "style": "hype", "rating": "",
                         "text": f"line {tag}{run} {c} {i}", **fields})
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=ev.FIELDS + eb.ARM_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    path.with_suffix(".stats.json").write_text(json.dumps(stats_for()), encoding="utf-8")
    if server:
        (folder / "server.json").write_text(json.dumps(server), encoding="utf-8")
    return folder


@pytest.fixture
def runs(tmp_path):
    server = {"free_gb_at_start": 7.58, "free_gb_min": 1.09, "peak_working_set_bytes": 7516192768, "gguf_bytes": 5629109024}
    return {qp.QWEN4: [write_run(tmp_path / f"runs/qwen4_{n}", QWEN4, n, server=server) for n in (1, 2)],
            qp.Q3: [write_run(tmp_path / f"runs/q3_{n}", Q3, n) for n in (1, 2)]}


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


def pool_of(runs, **kw):
    return qp.pick_pool(qp.load_runs(runs), **kw)


# --- drawing the pool ---

def test_pool_is_40_per_arm_4_per_clip_per_run_and_repeatable(runs):
    pool = pool_of(runs)
    assert [r["sid"] for r in pool] == [str(i) for i in range(1, 81)]
    assert Counter((r["arm"], r["run"], r["clip"]) for r in pool) == {
        (arm, run, clip): 4 for arm in qp.ARMS for run in ("1", "2") for clip in CLIP_NAMES}
    assert Counter(r["arm"] for r in pool) == {"qwen4_iq4xs": 40, "q3_b13042": 40}
    assert len({(r["source"], r["source_row"]) for r in pool}) == 80
    assert pool_of(runs) == pool and pool_of(runs, seed=73) != pool
    assert len({r["arm"] for r in pool[:10]}) == 2  # shuffled together


def test_a_clip_with_3_lines_stops_make_instead_of_being_filled(tmp_path, runs):
    short = write_run(tmp_path / "runs/short", Q3, 2, short=("clip3.avi", 3))
    with pytest.raises(SystemExit, match="q3_b13042 run 2 clip3.avi: 3 of 4"):
        pool_of({**runs, qp.Q3: [runs[qp.Q3][0], short]})


@pytest.mark.parametrize("change,message", [
    (dict(arm="q3_b10679"), "must all be arm q3_b13042"),
    (dict(backend="modal_vllm"), "must all be arm q3_b13042 on the local backend"),
    (dict(model_id="Qwen3.6-35B-A3B-UD-Q4_K_S.gguf"), "must come from Qwen3.6-35B-A3B-UD-Q3_K_XL"),
    (dict(model_id="Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf"), "must come from Qwen3.6-35B-A3B-UD-Q3_K_XL"),
    (dict(commit="0123456789"), "one clean commit"),
    (dict(prompt_hash="0badc0de"), "different prompts"),
])
def test_runs_that_do_not_fit_are_refused(tmp_path, runs, change, message):
    odd = write_run(tmp_path / "runs/odd", {**Q3, **change}, 2)
    with pytest.raises(SystemExit, match=message):
        pool_of({**runs, qp.Q3: [runs[qp.Q3][0], odd]})


def test_the_qwen4_arm_needs_its_own_gguf(tmp_path, runs):
    odd = write_run(tmp_path / "runs/odd", {**QWEN4, "model_id": "Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf"}, 2)
    with pytest.raises(SystemExit, match="must come from Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002"):
        pool_of({**runs, qp.QWEN4: [runs[qp.QWEN4][0], odd]})


def test_every_run_dirty_at_the_same_commit_is_refused(tmp_path):
    dirty = {qp.QWEN4: [write_run(tmp_path / f"runs/w{n}", QWEN4, n, commit=COMMIT + "+dirty") for n in (1, 2)],
             qp.Q3: [write_run(tmp_path / f"runs/q{n}", Q3, n, commit=COMMIT + "+dirty") for n in (1, 2)]}
    with pytest.raises(SystemExit, match="one clean commit"):
        pool_of(dirty)


def test_four_different_finished_runs_on_the_same_clips(tmp_path, runs):
    with pytest.raises(SystemExit, match="4 different folders"):
        pool_of({**runs, qp.Q3: [runs[qp.Q3][0]] * 2})
    with pytest.raises(SystemExit, match="4 different folders"):
        pool_of({**runs, qp.Q3: runs[qp.QWEN4]})
    with pytest.raises(SystemExit, match="must all be arm qwen4_iq4xs"):
        pool_of({qp.QWEN4: runs[qp.Q3], qp.Q3: runs[qp.QWEN4]})
    four = write_run(tmp_path / "runs/four", Q3, 2, clips=CLIP_NAMES[:4])
    with pytest.raises(SystemExit, match="not the 5 clips"):
        pool_of({**runs, qp.Q3: [runs[qp.Q3][0], four]})
    unfinished = write_run(tmp_path / "runs/unfinished", Q3, 2)
    (unfinished / "20261208-000000.stats.json").write_text(json.dumps({"arm": {"complete": False}}), encoding="utf-8")
    with pytest.raises(SystemExit, match="not a completed arm run"):
        pool_of({**runs, qp.Q3: [runs[qp.Q3][0], unfinished]})


# --- what the rater sees ---

@pytest.fixture
def made(tmp_path, runs, clip_dir, capsys):
    out = tmp_path / "s72"
    args = ["make", "--qwen4", *map(str, runs[qp.QWEN4]), "--q3", *map(str, runs[qp.Q3]),
            "--clip-dir", str(clip_dir), "--dir", str(out)]
    assert qp.main(args) == 0
    return out, args, capsys.readouterr().out.replace(str(tmp_path), "")


def test_page_and_sheet_hold_no_arm_text(tmp_path, made):
    out, _, printed = made
    page = (out / "index.html").read_text(encoding="utf-8")
    sheet_text = (out / "sheet.csv").read_text(encoding="utf-8-sig")
    for secret in SECRETS:
        assert secret not in page.replace(json.dumps(str(out)), "") and secret not in sheet_text and secret not in printed
    assert page.count("owner-pool-s72") == 1 and "Owner rating pool s72" in page
    page_rows = json.loads(page.split("const ROWS = ")[1].split(", TYPES = ")[0])
    assert len(page_rows) == 80 and {frozenset(r) for r in page_rows} == {frozenset(["sid", "clip", "t", "text", "strip"])}
    sheet = jc.read_csv(out / "sheet.csv")
    assert list(sheet[0]) == jc.SHEET_FIELDS and len(sheet) == 80
    assert all(r["owner_verdict"] == r["owner_ftype"] == r["owner_note"] == "" for r in sheet)
    assert sorted(p.name for p in (out / "strips").iterdir()) == [f"{i:02d}.jpg" for i in range(1, 81)]
    key = jc.read_csv(out / "key.csv")
    assert list(key[0]) == op.KEY_FIELDS
    assert Counter(r["arm"] for r in key) == {"qwen4_iq4xs": 40, "q3_b13042": 40}


# --- the rule ---

def test_gate2_on_both_sides_of_minus_20_points():
    # Q3 at 34 of 40 (85%): Qwen4 at 33 passes (lower end -19.0 points), at 32 fails (-21.8)
    assert 100 * op.newcombe(33, 40, 34, 40)[0] == pytest.approx(-18.99, abs=0.01)
    assert 100 * op.newcombe(32, 40, 34, 40)[0] == pytest.approx(-21.76, abs=0.01)
    assert qp.gate2(33, 40, 34, 40) and not qp.gate2(32, 40, 34, 40)
    assert qp.gate2(30, 40, 30, 40) and not qp.gate2(29, 40, 30, 40)  # -18.7 and -21.3
    assert qp.gate2(40, 40, 30, 40)


def rate(out, qwen4_yes, q3_yes, leave=0):
    key = {r["sid"]: r for r in jc.read_csv(out / "key.csv")}
    sheet = jc.read_csv(out / "sheet.csv")
    left = {"qwen4_iq4xs": qwen4_yes, "q3_b13042": q3_yes}
    for i, row in enumerate(sheet):
        arm = key[row["sid"]]["arm"]
        verdict = "yes" if left[arm] > 0 else "no"
        left[arm] -= 1
        if i >= len(sheet) - leave:
            verdict = ""
        row["owner_verdict"] = verdict
        row["owner_ftype"] = "pose" if verdict == "no" else ""
    jc.write_csv(out / "sheet.csv", jc.SHEET_FIELDS, sheet)


@pytest.mark.parametrize("qwen4_yes,verdict", [(33, "PASS"), (32, "FAIL")])
def test_report_gives_the_gate_2_verdict(made, capsys, qwen4_yes, verdict):
    out, _, _ = made
    rate(out, qwen4_yes, 34)
    assert qp.main(["report", "--dir", str(out)]) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert text in capsys.readouterr().out
    assert f"| qwen4_iq4xs | 40 | {qwen4_yes} |" in text and "| q3_b13042 | 40 | 34 | 85.0% |" in text
    assert f"Gate 2: {verdict} (lower end > -20 points)" in text
    assert f"{100 * (qwen4_yes - 34) / 40:+.1f} points" in text
    assert "| qwen4_iq4xs | 1 (qwen4_1) | 20 | 0 | 20 | 20 | 37.2 | 7.58 GB | 1.09 GB | 7.00 GiB | 5.24 GiB |" in text
    assert "| q3_b13042 | 2 (q3_2) | 20 | 0 | 20 | 20 | 37.2 | not recorded | not recorded | not recorded | not recorded |" in text
    assert all(f"| {c} | " in text for c in CLIP_NAMES) and "- commit: " + COMMIT in text


def test_report_exits_1_until_all_80_are_rated_and_make_keeps_ratings(made, capsys):
    out, args, _ = made
    assert qp.report(out) == 1 and "0 of 80" in capsys.readouterr().out
    rate(out, 30, 30, leave=1)
    assert qp.report(out) == 1 and "79 of 80" in capsys.readouterr().out
    assert not (out / "report.md").exists()
    with pytest.raises(SystemExit, match="already holds ratings"):
        qp.main(args)


def test_report_refuses_a_changed_sheet(made):
    out, _, _ = made
    rate(out, 30, 30)
    sheet = jc.read_csv(out / "sheet.csv")
    sheet[3]["text"] += "!"
    jc.write_csv(out / "sheet.csv", jc.SHEET_FIELDS, sheet)
    with pytest.raises(SystemExit, match="does not match key.csv"):
        qp.report(out)

