"""Scoring quip times against labeled moments (scripts/label_timing.py). Every label and quip here is made up."""
import asyncio
import csv
import json
import random
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import eval_commentary as ev  # noqa: E402
import label_timing as lt  # noqa: E402

from app.config import settings  # noqa: E402
from app.services import commentary, llm, video_processor  # noqa: E402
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


# --- chance level ---

IRREGULAR = [4.1, 11.3, 23.8, 31.0, 47.7, 58.2, 66.9, 85.4, 97.6, 113.0]


def write_stats(run, windows):
    run.with_suffix(".stats.json").write_text(json.dumps({"windows": windows}), encoding="utf-8")


def chance_lines(out):
    return [line.split("chance:")[1].strip() for line in out.splitlines() if line.startswith("    expected by chance:")]


def test_chance_level_counted_by_hand(tmp_path, monkeypatch):
    # A 1 s clip, so 10 shifts of 0.1 s. Moments 0.2 and 0.7, quips 0.2 and 0.6, W = 0.1 s:
    # a quip hits the first moment at 0.1, 0.2 or 0.3 and the second at 0.6, 0.7 or 0.8.
    #   shift 0.0: 0.2 0.6 -> 2    shift 0.5: 0.7 0.1 -> 2 (0.6 + 0.5 wraps to 0.1)
    #   shift 0.1: 0.3 0.7 -> 2    shift 0.6: 0.8 0.2 -> 2
    #   shift 0.2: 0.4 0.8 -> 1    shift 0.7: 0.9 0.3 -> 1
    #   shift 0.3: 0.5 0.9 -> 0    shift 0.8: 0.0 0.4 -> 0
    #   shift 0.4: 0.6 0.0 -> 1    shift 0.9: 0.1 0.5 -> 1
    # Two shifts hit 0, four hit 1, four hit 2: mean (4 * 1 + 4 * 2) / 10 = 1.2 of 2 = 60%; 4 of 10 reach the observed 2.
    assert lt.hit_counts([0.2, 0.7], [0.2, 0.6], 0.1, 1.0) == [2, 4, 4]
    monkeypatch.setattr(settings, "MIN_QUIP_GAP_SEC", 0.1)
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [0.2, 0.7])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 0.2), ("a.mp4", "hype", 0.6)])
    write_stats(run, [{"clip": "a.mp4", "window": 1, "clip_seconds": 1.0}])
    out = lt.report(labels, run, 0.1)
    assert chance_lines(out) == ["1.2 of 2 = 60.0%; 40.0% of shifts score 2 or more"] * 2  # the clip, and the total of one clip
    assert "recorded in the stats file" in out and "ESTIMATED" not in out


def test_pair_count_agrees_with_match():
    rng = random.Random(85)
    for case in range(400):
        # whole and half seconds give ties and times exactly 2 s apart; hundredths give everything else
        step, top = ((0.5, 40), (1, 25), (0.01, 3000))[case % 3]
        moments, quips = ([rng.randrange(top) * step for _ in range(rng.randrange(13))] for _ in range(2))
        assert lt.pair_count(moments, quips, 2.0) == len(lt.match(moments, quips, 2.0)), (moments, quips)


def test_quips_on_irregular_moments_beat_almost_every_shift():
    counts = lt.hit_counts(IRREGULAR, IRREGULAR, 2.0, 120.0)
    assert sum(counts) == 1200 and lt.pair_count(IRREGULAR, IRREGULAR, 2.0) == 10
    assert 0 < sum(counts[10:]) / 1200 < 0.05  # only shifts of under 2 s either way
    assert sum(k * c for k, c in enumerate(counts)) / 1200 < 5


def test_evenly_spaced_quips_that_hit_everything_show_no_advantage(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "MIN_QUIP_GAP_SEC", 4.0)
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", IRREGULAR)])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", t) for t in range(0, 120, 4)])
    write_stats(run, [{"clip": "a.mp4", "window": 1, "clip_seconds": 120.0}])
    out = lt.report(labels, run)
    assert "labeled moments with a quip:  10 of 10 = 100.0%" in out
    assert chance_lines(out)[0] == "10.0 of 10 = 100.0%; 100.0% of shifts score 10 or more"


def test_two_clips_combined_equal_every_pair_of_shifts():
    clips = [([0.3, 1.1, 2.6], [0.4, 1.9], 3.0), ([0.5, 2.0], [0.1, 1.0, 2.2], 2.5)]
    hits = []
    for moments, quips, seconds in clips:
        n = round(seconds * 10)
        hits.append([len(lt.match(moments, [(t + k / 10) % seconds for t in quips], 0.25)) for k in range(n)])
    pairs = [a + b for a in hits[0] for b in hits[1]]
    combined = lt.combine_hit_counts([lt.hit_counts(m, q, 0.25, s) for m, q, s in clips])
    assert combined == [pairs.count(k) for k in range(len(combined))] and sum(combined) == len(pairs) == 30 * 25
    assert len({*pairs}) > 2  # not a trivial case


def test_the_total_combines_the_clips_and_the_report_repeats_exactly(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h1", "a.mp4", IRREGULAR), ("h2", "b.mp4", [3, 17])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", t) for t in IRREGULAR] + [("b.mp4", "hype", 9)])
    write_stats(run, [{"clip": "a.mp4", "window": 1, "clip_seconds": 120.0}, {"clip": "b.mp4", "window": 1, "clip_seconds": 20.0}])
    out = lt.report(labels, run)
    assert out == lt.report(labels, run)
    a, b, total = chance_lines(out)
    # b: one quip hits a moment while within 2 s of 3 or 17: 2 * 41 of 200 shifts, so 0.41 expected
    assert b == "0.4 of 2 = 20.5%; 100.0% of shifts score 0 or more"
    assert "combinations of shifts score 10 or more" in total and " of 12 = " in total


def test_an_old_stats_file_is_marked_as_estimated(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h1", "a.mp4", [5]), ("h2", "b.mp4", [47.5])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 5), ("b.mp4", "hype", 12)])
    write_stats(run, [{"clip": "a.mp4", "window": 1}, {"clip": "a.mp4", "window": 3}, {"clip": "b.mp4", "window": 2}])
    out = lt.report(labels, run)
    # a: window 3 of 10 s ends at 30 s. b: window 2 ends at 20 s, but the last moment is at 47.5 s
    assert "ESTIMATED, not recorded in the stats file, for: a.mp4 (30 s), b.mp4 (47.5 s)" in out
    assert len(chance_lines(out)) == 3


def test_a_time_past_the_recorded_end_does_not_wrap(tmp_path):
    assert lt.hit_counts([1.0], [1.0], 0.0, 1.0)[1] >= 1  # a quip at the very end stays there when nothing is shifted
    labels = write_labels(tmp_path / "labels.csv", [("h1", "a.mp4", [20.02]), ("h2", "b.mp4", [50])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 5), ("b.mp4", "hype", 5)])
    write_stats(run, [{"clip": c, "window": 1, "clip_seconds": 20.0} for c in ("a.mp4", "b.mp4")])
    assert "for: b.mp4 (50 s)" in lt.report(labels, run)  # 0.02 s over is rounding, 30 s over is a wrong length


def test_without_a_stats_file_there_is_no_chance_level(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [1])])
    out = lt.report(labels, write_run(tmp_path / "run.csv", [("a.mp4", "hype", 1)], stats=False))
    assert "No chance level: the run has no stats file" in out and not chance_lines(out)


def test_a_length_that_is_not_one_is_refused(tmp_path):
    labels = write_labels(tmp_path / "labels.csv", [("h", "a.mp4", [1])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 1)])
    write_stats(run, [{"clip": "a.mp4", "window": 1, "clip_seconds": float("nan")}])
    with pytest.raises(lt.LabelScoreError, match="Cannot read"):
        lt.report(labels, run)


def test_a_clip_with_no_quips_or_no_moments_has_a_chance_level_of_zero(tmp_path):
    assert lt.hit_counts([5, 9], [], 2.0, 10.0) == lt.hit_counts([], [5, 9], 2.0, 10.0) == [100]
    assert lt.combine_hit_counts([[100], [2, 4, 4]]) == [200, 400, 400]
    labels = write_labels(tmp_path / "labels.csv", [("h1", "a.mp4", [1]), ("h2", "quiet.mp4", [5, 9])])
    run = write_run(tmp_path / "run.csv", [("a.mp4", "hype", 1)])
    write_stats(run, [{"clip": c, "window": 1, "clip_seconds": 10.0} for c in ("a.mp4", "quiet.mp4")])
    assert chance_lines(lt.report(labels, run))[1] == "0.0 of 2 = 0.0%; 100.0% of shifts score 0 or more"


def test_a_30_minute_clip_is_scored_in_seconds(tmp_path):
    rng = random.Random(1)
    moments = [round(rng.uniform(0, 1799), 2) for _ in range(200)]
    labels = write_labels(tmp_path / "labels.csv", [("h", "long.mp4", moments)])
    run = write_run(tmp_path / "run.csv", [("long.mp4", "hype", i * 6) for i in range(300)])
    write_stats(run, [{"clip": "long.mp4", "window": 180, "clip_seconds": 1800.0}])
    began = time.perf_counter()
    out = lt.report(labels, run)
    assert time.perf_counter() - began < 10
    assert "0 of 300 quips" in out and len(chance_lines(out)) == 2


def test_eval_clip_records_the_length_of_the_whole_clip(monkeypatch):
    async def no_quips(*args, **kwargs):
        return llm.WindowResult(quips=[])

    monkeypatch.setattr(video_processor, "get_video_duration", lambda path: 34.56789)
    monkeypatch.setattr(video_processor, "compute_crop_box", lambda path, duration: None)
    monkeypatch.setattr(commentary, "analyze_window_with_retry", no_quips)
    log = []
    asyncio.run(ev.eval_clip("a.mp4", "hype", "p", 2, window_log=log))
    assert [(w["window"], w["clip_seconds"]) for w in log] == [(1, 34.568), (2, 34.568)]
