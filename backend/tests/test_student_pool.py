"""The s68 rating pool (scripts/student_pool.py): what make refuses, what the rater sees, the drift check and rules A and B.
Run folders, the Dec 1 sheet and the clips are synthetic; strips are rendered from tiny generated clips."""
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
import student_pool as sp  # noqa: E402

CLIP_NAMES = [f"clip{i}.avi" for i in range(1, 6)]
COMMIT = "feedc0de12"
HASH = "5d0d5557"
LOCAL = dict(backend="local", provider="llama-server, this PC", quantization="Q4_K_M", commit=COMMIT, prompt_hash=HASH)
TUNED = dict(arm="student_tuned", model_id="student-9b-tuned-Q4_K_M.gguf", **LOCAL)
BASE = dict(arm="student_base", model_id="student-9b-base-Q4_K_M.gguf", **LOCAL)
SECRETS = ["student", "tuned", "anchor", "base_local", "modal", "llama", "Qwen", "Q4_K", "Q3_K", COMMIT, HASH, "dec1", "s64"]


def call(ok=True, finish="stop", schema=True):
    return {"ok": ok, "finish_reason": finish, "schema_sent": schema}


def stats_for(windows=20, failed=(), calls=None, per_window=1):
    calls = [call() for _ in range(windows * per_window)] if calls is None else calls
    return {"windows": [{"clip": "c", "window": i + 1, "seconds": 50.0, "calls": per_window} for i in range(windows - len(failed))],
            "arm": {"complete": True, "failed_windows": list(failed), "calls": calls, "window_seconds_mean": 50.0}}


def write_run(folder, arm, run, per_clip=6, clips=CLIP_NAMES, stats=None, server=None, **change):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "20261203-000000.csv"
    fields = {**arm, **change}
    tag = "x" if arm["arm"] == "student_tuned" else "y"
    rows = []
    for c, name in enumerate(clips):
        for i in range(per_clip):
            rows.append({"clip": name, "window": i + 1, "t": f"{0.5 + 0.3 * i:.2f}", "style": "hype", "rating": "",
                         "text": f"line {tag}{run} {c} {i}", **fields})
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=ev.FIELDS + eb.ARM_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    path.with_suffix(".stats.json").write_text(json.dumps(stats or stats_for()), encoding="utf-8")
    if server:
        (folder / "server.json").write_text(json.dumps(server), encoding="utf-8")
    return folder


@pytest.fixture
def runs(tmp_path):
    server = {"gguf_bytes": 5629109024, "peak_working_set_bytes": 7516192768}
    return {sp.TUNED: [write_run(tmp_path / f"runs/tuned{n}", TUNED, n, server=server) for n in (1, 2)],
            sp.BASE: [write_run(tmp_path / f"runs/base{n}", BASE, n) for n in (1, 2)]}


@pytest.fixture
def dec1(tmp_path):
    """A Dec 1 pool like the real one: 60 lines, 30 base_local of which 26 yes, 1 no and 3 unclear."""
    folder = tmp_path / "s64"
    folder.mkdir()
    key, sheet = [], []
    base_seen = 0
    for c, clip in enumerate(CLIP_NAMES):
        for i in range(6):
            for arm in ("base_local", "modal_bf16"):
                sid = str(len(key) + 1)
                key.append({"sid": sid, "arm": arm, "run": str(i % 2 + 1), "backend": "local" if arm == "base_local" else "modal_vllm",
                            "model_id": "Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf", "provider": "llama-server, this PC", "quantization": "UD-Q3_K_XL",
                            "commit": "ddbeaf1925", "prompt_hash": HASH, "window": str(i + 1), "source": "old.csv", "source_row": str(len(key)),
                            "clip": clip, "t": f"{0.4 + 0.2 * i:.2f}", "text": f"old {arm[0]} {c} {i}"})
                verdict, ftype = "yes", ""
                if arm == "base_local":
                    base_seen += 1
                    if base_seen <= 4:  # 1 no and 3 unclear, all in the first clip, as ftype unread
                        verdict, ftype = ("no", "inv") if base_seen == 1 else ("unclear", "unread")
                sheet.append({"sid": sid, "clip": clip, "t": key[-1]["t"], "text": key[-1]["text"], "owner_verdict": verdict,
                              "owner_ftype": ftype, "owner_note": ""})
    jc.write_csv(folder / "key.csv", op.KEY_FIELDS, key)
    jc.write_csv(folder / "sheet.csv", jc.SHEET_FIELDS, sheet)
    return folder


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


def pool_of(runs, dec1, **kw):
    reference = sp.load_reference(dec1)
    return sp.pick_pool(sp.load_runs(runs, reference), reference, **kw)


# --- drawing the pool ---

def test_pool_is_40_40_10_with_two_anchors_per_clip_and_repeatable(runs, dec1):
    pool = pool_of(runs, dec1)
    assert [r["sid"] for r in pool] == [str(i) for i in range(1, 91)]
    lines = [r for r in pool if not r["anchor"]]
    assert Counter((r["arm"], r["run"], r["clip"]) for r in lines) == {
        (arm, run, clip): 4 for arm in sp.ARMS for run in ("1", "2") for clip in CLIP_NAMES}
    assert Counter(r["arm"] for r in lines) == {"student_tuned": 40, "student_base": 40}
    anchors = [r for r in pool if r["anchor"]]
    assert Counter(r["clip"] for r in anchors) == {clip: 2 for clip in CLIP_NAMES}
    assert {r["arm"] for r in anchors} == {"base_local"} and all(r["text"].startswith("old b") for r in anchors)
    assert {r["dec1_verdict"] for r in lines} == {""} and {r["dec1_verdict"] for r in anchors} <= {"yes", "no", "unclear"}
    assert len({(r["arm"], r["source"], r["source_row"], r["text"]) for r in pool}) == 90
    assert pool_of(runs, dec1) == pool and pool_of(runs, dec1, seed=69) != pool
    assert len({r["arm"] for r in pool[:20]}) == 3  # shuffled together


def test_a_short_cell_stops_make_instead_of_being_filled(tmp_path, runs, dec1):
    short = write_run(tmp_path / "runs/short", BASE, 2, per_clip=3)
    with pytest.raises(SystemExit, match="student_base run 2 clip1.avi: 3 of 4"):
        pool_of({**runs, sp.BASE: [runs[sp.BASE][0], short]}, dec1)


@pytest.mark.parametrize("change,message", [
    (dict(commit="0123456789"), "one clean commit"),
    (dict(commit=COMMIT + "+dirty"), "one clean commit"),
    (dict(prompt_hash="0badc0de"), "prompt_hash of the Dec 1 lines"),
    (dict(arm="student_base2"), "must all be arm student_base"),
    (dict(backend="modal"), "must all be arm student_base"),
    (dict(model_id="student-9b-tuned-Q4_K_M.gguf"), "must come from student-9b-base-Q4_K_M"),
])
def test_runs_that_do_not_fit_are_refused(tmp_path, runs, dec1, change, message):
    odd = write_run(tmp_path / "runs/odd", {**BASE, **change}, 2)
    with pytest.raises(SystemExit, match=message):
        pool_of({**runs, sp.BASE: [runs[sp.BASE][0], odd]}, dec1)


def test_every_run_dirty_at_the_same_commit_is_refused(tmp_path, dec1):
    dirty = {sp.TUNED: [write_run(tmp_path / f"runs/t{n}", TUNED, n, commit=COMMIT + "+dirty") for n in (1, 2)],
             sp.BASE: [write_run(tmp_path / f"runs/b{n}", BASE, n, commit=COMMIT + "+dirty") for n in (1, 2)]}
    with pytest.raises(SystemExit, match="one clean commit"):
        pool_of(dirty, dec1)


def test_the_same_prompt_on_every_run_but_not_the_dec1_one_is_refused(tmp_path, dec1):
    other = {sp.TUNED: [write_run(tmp_path / f"runs/t{n}", TUNED, n, prompt_hash="0badc0de") for n in (1, 2)],
             sp.BASE: [write_run(tmp_path / f"runs/b{n}", BASE, n, prompt_hash="0badc0de") for n in (1, 2)]}
    with pytest.raises(SystemExit, match="prompt_hash of the Dec 1 lines"):
        pool_of(other, dec1)


def test_the_arms_cannot_be_swapped_and_need_two_finished_runs_on_the_dec1_clips(tmp_path, runs, dec1):
    with pytest.raises(SystemExit, match="must all be arm student_tuned"):
        pool_of({sp.TUNED: runs[sp.BASE], sp.BASE: runs[sp.TUNED]}, dec1)
    with pytest.raises(SystemExit, match="2 different run folders"):
        pool_of({**runs, sp.BASE: [runs[sp.BASE][0]] * 2}, dec1)
    with pytest.raises(SystemExit, match="not the Dec 1 clips"):
        pool_of({**runs, sp.BASE: [runs[sp.BASE][0], write_run(tmp_path / "runs/four", BASE, 2, clips=CLIP_NAMES[:4])]}, dec1)
    unfinished = write_run(tmp_path / "runs/unfinished", BASE, 2, stats={"arm": {"complete": False}})
    with pytest.raises(SystemExit, match="not a completed arm run"):
        pool_of({**runs, sp.BASE: [runs[sp.BASE][0], unfinished]}, dec1)


def test_the_dec1_ratings_must_be_complete(dec1):
    assert len(sp.load_reference(dec1)) == 30
    sheet = jc.read_csv(dec1 / "sheet.csv")
    sheet[0]["owner_verdict"] = ""
    jc.write_csv(dec1 / "sheet.csv", jc.SHEET_FIELDS, sheet)
    with pytest.raises(SystemExit, match="unrated base_local lines: sid 1"):
        sp.load_reference(dec1)


# --- what the rater sees ---

@pytest.fixture
def made(tmp_path, runs, dec1, clip_dir, capsys):
    out = tmp_path / "s68"
    args = ["make", "--tuned", *map(str, runs[sp.TUNED]), "--base", *map(str, runs[sp.BASE]), "--dec1", str(dec1),
            "--clip-dir", str(clip_dir), "--dir", str(out)]
    assert sp.main(args) == 0
    return out, args, capsys.readouterr().out.replace(str(tmp_path), "")


def test_page_and_sheet_hold_no_arm_or_anchor_text(tmp_path, made):
    out, _, printed = made
    page = (out / "index.html").read_text(encoding="utf-8")
    sheet_text = (out / "sheet.csv").read_text(encoding="utf-8-sig")
    for secret in SECRETS:
        assert secret not in page.replace(json.dumps(str(out)), "") and secret not in sheet_text and secret not in printed
    assert page.count("owner-pool-s68") == 1 and "Owner rating pool s68" in page  # its own saved answers, not s64's
    page_rows = json.loads(page.split("const ROWS = ")[1].split(", TYPES = ")[0])
    assert len(page_rows) == 90 and {frozenset(r) for r in page_rows} == {frozenset(["sid", "clip", "t", "text", "strip"])}
    sheet = jc.read_csv(out / "sheet.csv")
    assert list(sheet[0]) == jc.SHEET_FIELDS and len(sheet) == 90
    assert all(r["owner_verdict"] == r["owner_ftype"] == r["owner_note"] == "" for r in sheet)
    assert sorted(p.name for p in (out / "strips").iterdir()) == [f"{i:02d}.jpg" for i in range(1, 91)]
    key = jc.read_csv(out / "key.csv")
    assert list(key[0]) == op.KEY_FIELDS + ["anchor", "dec1_verdict"]
    assert Counter(r["arm"] for r in key) == {"student_tuned": 40, "student_base": 40, "base_local": 10}
    assert Counter(r["anchor"] for r in key) == {"": 80, "yes": 10}
    assert cv2.imread(str(out / page_rows[0]["strip"])).shape[1] == 3 * 480  # anchors and students rendered alike


def test_the_page_must_be_the_known_one(monkeypatch):
    monkeypatch.setattr(op, "TAG", "s99")
    with pytest.raises(SystemExit, match="exactly once"):
        sp.render_page([{"sid": "1", "clip": "c", "t": "1", "text": "Owner rating pool s99", "strip": "s"}], "x")


# --- statistics ---

def test_the_worked_numbers_of_the_distillation_report():
    assert sp.rule_a(34, 40, 26, 40) and not sp.rule_a(33, 40, 26, 40)  # 65% against 85%
    assert sp.rule_a(31, 40, 22, 40) and sp.rule_a(36, 40, 28, 40)
    assert sp.rule_b(34, 40, 26, 30) and not sp.rule_b(33, 40, 26, 30)
    assert 100 * op.newcombe(34, 40, 26, 30)[0] == pytest.approx(-17.9, abs=0.05)
    assert 100 * op.newcombe(33, 40, 26, 30)[0] == pytest.approx(-20.7, abs=0.05)


def test_drift_is_flagged_at_three_moves():
    assert [sp.drift_flagged(n) for n in (0, 2, 3, 10)] == [False, False, True, True]


def rate(out, tuned_yes, base_yes, anchor_flips=0, leave=0):
    """Fill the sheet. Anchors keep their Dec 1 verdict except `anchor_flips` of them, moved between yes and not yes."""
    key = {r["sid"]: r for r in jc.read_csv(out / "key.csv")}
    sheet = jc.read_csv(out / "sheet.csv")
    left = {"student_tuned": tuned_yes, "student_base": base_yes}
    for i, row in enumerate(sheet):
        k = key[row["sid"]]
        if k["anchor"]:
            verdict = k["dec1_verdict"]
            if anchor_flips and verdict == "yes":
                verdict, anchor_flips = "unclear", anchor_flips - 1
        else:
            verdict = "yes" if left[k["arm"]] > 0 else "no"
            left[k["arm"]] -= 1
        if i >= len(sheet) - leave:
            verdict = ""
        row["owner_verdict"] = verdict
        row["owner_ftype"] = "pose" if verdict in ("no", "unclear") else ""
    jc.write_csv(out / "sheet.csv", jc.SHEET_FIELDS, sheet)


@pytest.mark.parametrize("flips,flag", [(0, False), (2, False), (3, True)])
def test_report_rules_and_drift_flag(made, dec1, capsys, flips, flag):
    out, _, _ = made
    rate(out, 34, 26, anchor_flips=flips)
    assert sp.main(["report", "--dir", str(out), "--dec1", str(dec1)]) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert text in capsys.readouterr().out
    assert "| student_tuned | 40 | 34 | 85.0% |" in text and "| student_base | 40 | 26 | 65.0% |" in text
    assert "| base_local (Dec 1) | 30 | 26 | 86.7% | 70.3% to 94.7% |" in text
    assert "rule A: passes" in text
    b_line = next(l for l in text.splitlines() if l.startswith("- student_tuned minus base_local"))
    assert "-17.9" in b_line and "rule B (deciding): passes" in b_line
    assert "rule B (reported, not deciding): fails" in text
    assert ("POSSIBLE DRIFT" in text) == flag and ("not reliable: possible drift" in text) == flag
    assert f"{10 - flips} of 10 anchors keep" in text
    assert "| student_tuned | 1 (tuned1) | 20 | 0 | 20 | 20 | 50.0 | 7.00 GiB | 5.24 GiB |" in text
    assert "| student_base | 1 (base1) | 20 | 0 | 20 | 20 | 50.0 | not recorded | not recorded |" in text
    assert "GPU memory is not recorded" in text
    assert "| student_base | 26 | 14 | 0 |" in text and all(f"| {c} | " in text for c in CLIP_NAMES)


def test_rule_b_fails_at_33_of_40_and_rule_a_at_33(made, dec1):
    out, _, _ = made
    rate(out, 33, 26)
    assert sp.report(out, dec1) == 0
    text = (out / "report.md").read_text(encoding="utf-8")
    assert "rule B (deciding): fails" in text and "-20.7" in text
    assert "rule A: fails (the interval does not lie above 0)" in text


def test_report_waits_for_all_90_and_make_keeps_ratings(made, dec1, capsys):
    out, args, _ = made
    assert sp.report(out, dec1) == 1 and "0 of 90" in capsys.readouterr().out
    rate(out, 34, 26, leave=1)
    assert sp.report(out, dec1) == 1 and "89 of 90" in capsys.readouterr().out
    assert not (out / "report.md").exists()
    with pytest.raises(SystemExit, match="already holds ratings"):
        sp.main(args)


def test_report_refuses_changed_sheets_and_changed_dec1_ratings(made, dec1):
    out, _, _ = made
    rate(out, 34, 26)
    old = jc.read_csv(dec1 / "sheet.csv")
    anchor = next(r for r in jc.read_csv(out / "key.csv") if r["anchor"] and r["dec1_verdict"] == "yes")
    for r in old:
        if r["text"] == anchor["text"]:
            r["owner_verdict"] = "no"
    jc.write_csv(dec1 / "sheet.csv", jc.SHEET_FIELDS, old)
    with pytest.raises(SystemExit, match="do not match the Dec 1 ratings"):
        sp.report(out, dec1)
    sheet = jc.read_csv(out / "sheet.csv")
    sheet[3]["text"] += "!"
    jc.write_csv(out / "sheet.csv", jc.SHEET_FIELDS, sheet)
    with pytest.raises(SystemExit, match="does not match key.csv"):
        sp.report(out, dec1)


@pytest.mark.parametrize("stats,valid", [
    (stats_for(), 20),
    (stats_for(calls=[call()] * 19 + [call(finish="length")]), 19),
    (stats_for(calls=[call()] * 19 + [call(schema=False)]), 19),
    (stats_for(calls=[call(ok=False)] + [call()] * 20), 20),  # an error, retried
    (stats_for(per_window=2), 20),
    (stats_for(failed=[{"clip": "c", "window": 20}], calls=[call()] * 21), None),  # its replies cannot be told apart
])
def test_schema_valid_windows(stats, valid):
    assert sp.schema_valid_windows(stats) == valid
