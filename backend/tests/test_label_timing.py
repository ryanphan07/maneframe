"""Scoring quip times against labeled moments (scripts/label_timing.py). Every label and quip here is made up."""
import csv
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import eval_commentary as ev  # noqa: E402
import label_timing as lt  # noqa: E402

from app.config import settings  # noqa: E402
from app.services import labels as labels_service  # noqa: E402


def write_labels(path, clips):
    """A labels file written by the app's own export code. `clips` is [(video hash, file name, [times])]."""
    entries = [
        {"hash": digest, "filename": name,
         "labels": [{"id": f"{digest}{i}", "t": t, "label": "other", "quality": "good", "note": "", "created_at": "x"}
                    for i, t in enumerate(times)]}
        for digest, name, times in clips
    ]
    path.write_text(labels_service.all_to_csv(entries), encoding="utf-8", newline="")
    return path


def write_run(path, rows, stats=True, **stats_extra):
    """An eval run as run_eval saves it. `rows` is [(clip, style, t)]."""
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=ev.FIELDS)
        writer.writeheader()
        for clip, style, t in rows:
            writer.writerow({"clip": clip, "window": 1, "t": t, "style": style, "prompt_hash": "p", "text": "a line", "rating": ""})
    if stats:
        windows = [{"clip": clip, "window": 1} for clip in dict.fromkeys(r[0] for r in rows)]
        path.with_suffix(".stats.json").write_text(json.dumps({"windows": windows, **stats_extra}), encoding="utf-8")
    return path


def test_hand_computed_example(tmp_path):
    # W = 2 s. Every quip is at least 4.5 s after the one before it, so the gap filter drops none.
    #
    # a.mp4: moments 5, 12, 20, 30; quips 6, 13.5, 25, 31
    #   pairs: (5, 6) 1.0 s, (12, 13.5) 1.5 s, (30, 31) 1.0 s; moment 20 has no quip within 2 s
    #   moments with a quip 3 of 4; quip 25 is 5 s from 20 and 5 s from 30: near none 1 of 4; median(1, 1, 1.5) = 1.0
    # b.mp4: moments 2, 40; quips 2.5, 8
    #   pairs: (2, 2.5) 0.5 s. moments 1 of 2; quip 8 is 6 s from 2: near none 1 of 2; median 0.5
    # total: moments (3 + 1) of (4 + 2) = 4 of 6; near none (1 + 1) of (4 + 2) = 2 of 6; median(0.5, 1, 1, 1.5) = 1.0
    #
    # Wilson 95% for 4 of 6 (z = 1.96, z*z = 3.8416):
    #   denominator 1 + 3.8416/6 = 1.6403
    #   centre (0.6667 + 3.8416/12) / 1.6403 = 0.9868 / 1.6403 = 0.6016
    #   half 1.96 * sqrt(0.6667 * 0.3333/6 + 3.8416/144) / 1.6403 = 1.96 * 0.2524 / 1.6403 = 0.3016
    #   interval 30.0% to 90.3%
    # For 2 of 6 it is the mirror image: 9.7% to 70.0%
    labels = write_labels(tmp_path / "labels.csv", [("h1", "a.mp4", [5, 12, 20, 30]), ("h2", "b.mp4", [2, 40])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", t) for t in (6, 13.5, 25, 31)] + [("b.mp4", "hype", t) for t in (2.5, 8)])
    out = lt.report(labels, run)
    assert "Window W = 2 s (from the config's LABEL_MATCH_SECONDS)" in out
    assert "0 of 6 quips" in out and "WARNING" not in out and "Not scored" not in out
    a, rest = out.split("  b.mp4\n")
    b, total = rest.split("  total (2 clips)\n")
    assert "labeled moments with a quip:  3 of 4 = 75.0%" in a
    assert "quips near no labeled moment: 1 of 4 = 25.0%" in a and "1.00 s over 3 pairs" in a
    assert "labeled moments with a quip:  1 of 2 = 50.0%" in b
    assert "quips near no labeled moment: 1 of 2 = 50.0%" in b and "0.50 s over 1 pairs" in b
    assert "labeled moments with a quip:  4 of 6 = 66.7% (Wilson 95% 30.0% to 90.3%)" in total
    assert "quips near no labeled moment: 2 of 6 = 33.3% (Wilson 95% 9.7% to 70.0%)" in total
    assert "1.00 s over 4 pairs" in total


@pytest.mark.parametrize("moments, quips, pairs", [
    ([1, 3], [2], [(1, 2)]),  # a quip halfway between two moments takes the earlier moment
    ([5], [4, 6], [(5, 4)]),  # of two quips equally far from one moment the earlier one takes it
    ([2, 4], [1, 3, 5], [(2, 1), (4, 3)]),  # three pairings with total 2: the earlier quips win
    ([5], [4, 5.5], [(5, 5.5)]),  # not a tie: the nearer quip beats the earlier one
    ([5, 5], [5], [(5, 5)]),  # two labels at one instant and one quip: one pair
    ([5], [5, 5], [(5, 5)]),
    # most pairs beats nearest first: 3 is nearest to both moments, but 0.5 can only reach 2, so 3 goes to 4
    ([2, 4], [0.5, 3], [(2, 0.5), (4, 3)]),
    ([1], [3], [(1, 3)]),  # exactly W apart counts
    ([1], [3.01], []),
    ([0.1], [2.1], [(0.1, 2.1)]),  # 2.1 - 0.1 is above 2 in floating point; times are compared in milliseconds
    ([], [1], []),
    ([1], [], []),
])
def test_match_rule_and_ties(moments, quips, pairs):
    assert lt.match(moments, quips, 2.0) == pairs
    assert lt.match(moments[::-1], quips[::-1], 2.0) == pairs  # input order does not matter


def test_a_second_quip_beside_a_paired_moment_is_not_near_none():
    s = lt.score([10], [9, 11.5], 2.0)
    assert s.distances == [1.0] and s.near_none == 0 and s.quips == 2


def test_quips_the_app_would_drop_for_the_minimum_gap_are_not_scored(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MIN_QUIP_GAP_SEC", 4.5)
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [8])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 3), ("a.mp4", "hype", 7)])  # 4 s apart: the app drops 7
    out = lt.report(labels, run)
    assert "1 of 2 quips" in out and "labeled moments with a quip:  0 of 1" in out
    assert "quips near no labeled moment: 1 of 1" in out and "median distance of the pairs: no pairs" in out


def test_window_comes_from_the_config_or_the_option(tmp_path, monkeypatch):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [10])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 13)])
    assert "with a quip:  0 of 1" in lt.report(labels, run)
    wider = lt.report(labels, run, 3)
    assert "with a quip:  1 of 1" in wider and "W = 3 s (from --label-window)" in wider
    monkeypatch.setattr(settings, "LABEL_MATCH_SECONDS", 3.5)
    assert "W = 3.5 s (from the config's" in lt.report(labels, run)
    for bad in (-1, float("nan"), float("inf")):
        with pytest.raises(lt.LabelScoreError, match="window"):
            lt.report(labels, run, bad)


def test_each_style_is_scored_on_its_own_and_unlabeled_clips_are_listed(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [10]), ("z", "elsewhere.mp4", [1])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 10), ("a.mp4", "deadpan", 30), ("c.mp4", "hype", 1)])
    out = lt.report(labels, run)
    deadpan, hype = out.split("style hype")
    assert "Not scored, no labels for: c.mp4" in deadpan
    assert "with a quip:  0 of 1" in deadpan.split("style deadpan")[1] and "with a quip:  1 of 1" in hype
    assert "elsewhere" not in out


def test_clip_names_are_compared_as_an_upload_stores_them(tmp_path):
    # the app stores "My Clip (1).MP4" sanitized, and the export adds ' before a name starting with "-"
    labels = write_labels(tmp_path / "labels.csv", [("h1", "My_Clip__1_.mp4", [1]), ("h2", "-take.mp4", [1])])
    run = write_run(tmp_path / "run.csv", [("My Clip (1).MP4", "hype", 1), ("-take.mp4", "hype", 1)])
    assert "total (2 clips)" in lt.report(labels, run)


def test_a_clip_with_windows_but_no_quips_counts_as_missed(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h1", "a.mp4", [1]), ("h2", "quiet.mp4", [5, 9])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 1)])
    stats = {"windows": [{"clip": "a.mp4", "window": 1}, {"clip": "quiet.mp4", "window": 1}]}
    run.with_suffix(".stats.json").write_text(json.dumps(stats), encoding="utf-8")
    out = lt.report(labels, run)
    assert "with a quip:  0 of 2" in out and "0 of 0 (no rate)" in out and "with a quip:  1 of 3" in out


def test_a_run_without_its_stats_file_is_scored_with_a_warning(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [1])])
    out = lt.report(labels, write_run(tmp_path / "run.csv", [("a.mp4", "hype", 1)], stats=False))
    assert "WARNING: no run.stats.json" in out and "with a quip:  1 of 1" in out


def test_an_unfinished_arm_run_is_refused(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [1])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 1)], arm={"complete": False, "failed_windows": []})
    with pytest.raises(lt.LabelScoreError, match="did not finish"):
        lt.report(labels, run)


HEADER = "hash,filename,id,t,label,quality,note,created_at\n"


@pytest.mark.parametrize("labels_text, message", [
    (HEADER + "h,another.mp4,1,1.0,other,good,,x\n", "from another clip: the run has a.mp4 and the CSV has another.mp4"),
    (HEADER + "h,,1,1.0,other,good,,x\n", "no file names"),
    ("", "is empty"),
    (HEADER, "is empty: it has a header and no labels"),
    ("id,t,label,quality,note,created_at\n1,1.0,other,good,,x\n", "Use the all-videos export"),  # the per-video download
    (HEADER + "h,a.mp4,1,soon,other,good,,x\n", "data row 1: t is 'soon'"),
    (HEADER + "h,a.mp4,1,-3,other,good,,x\n", "not a time"),
    (HEADER + "h1,a.mp4,1,1.0,other,good,,x\nh2,a.mp4,2,1.0,other,good,,x\n", "2 different videos named a.mp4"),
])
def test_labels_that_cannot_be_scored_say_why(tmp_path, capsys, monkeypatch, labels_text, message):
    labels = tmp_path / "labels.csv"
    labels.write_text(labels_text, encoding="utf-8")
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 1)])
    monkeypatch.setattr(sys, "argv", ["eval_commentary.py", "--labels", str(labels), "--run", str(run)])
    assert ev.main() == 2
    captured = capsys.readouterr()
    assert message in captured.err and not captured.out


def test_a_run_with_no_quips_is_refused(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [1])])
    run = write_run(tmp_path / "run.csv", [])
    with pytest.raises(lt.LabelScoreError, match="has no quips"):
        lt.report(labels, run)


def test_missing_files_and_other_csvs_are_refused(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [1])])
    with pytest.raises(lt.LabelScoreError, match="Cannot read the run CSV"):
        lt.report(labels, tmp_path / "nope.csv")
    with pytest.raises(lt.LabelScoreError, match="not an eval run CSV"):
        lt.report(labels, labels)


def test_the_option_prints_the_report_and_needs_both_files(tmp_path, capsys, monkeypatch):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [1])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 1.5)])
    monkeypatch.setattr(sys, "argv", ["eval_commentary.py", "--labels", str(labels), "--run", str(run), "--label-window", "1"])
    assert ev.main() == 0
    assert "0.50 s over 1 pairs" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["eval_commentary.py", "--labels", str(labels)])
    assert ev.main() == 2
    assert "both --labels CSV and --run CSV" in capsys.readouterr().err
