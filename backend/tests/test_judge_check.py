import csv
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import judge_check as jc  # noqa: E402

CLIPS = [f"clip_{n}.mp4" for n in range(1, 6)]
UNBLINDED = ["id", "arm", "source", "prompt_hash", "window", "image", "clip", "t", "text", "verdict", "ftype", "reason", "notable", "mistake_claim"]


def judged(clip, n, verdict, text=None, ftype="", arm="armzeta"):
    return {"clip": clip, "t": f"{n}.5", "text": text or f"{clip} line {n} {verdict}", "verdict": verdict, "ftype": ftype,
            "arm": arm, "prompt_hash": "feedc0de", "notable": "no", "image": f"run_zz/{clip}_{n}_feedc0de.jpg"}


def write_pool(blind_dir, pool, rows):
    (blind_dir / pool).mkdir(parents=True, exist_ok=True)
    jc.write_csv(blind_dir / pool / "unblinded.csv", UNBLINDED, [{**r, "id": str(i)} for i, r in enumerate(rows, 1)])


def make_pools(tmp_path, per_cell=6):
    """Five rubric v3 pools; the first holds per_cell lines for every clip x verdict, the rest are empty."""
    blind = tmp_path / "blind"
    rows = [judged(clip, 10 * v + i, verdict, ftype="" if verdict == "yes" else "pose")
            for clip in CLIPS for v, verdict in enumerate(jc.VERDICTS) for i in range(per_cell)]
    write_pool(blind, jc.POOLS[0], rows)
    for pool in jc.POOLS[1:]:
        write_pool(blind, pool, [])
    seen = tmp_path / "seen.csv"
    jc.write_csv(seen, ["clip", "text"], [{"clip": rows[0]["clip"], "text": rows[0]["text"]}])
    return blind, seen, rows


# --- kappa, bootstrap, bands ---

def table(counts):
    return [pair for pair, n in counts.items() for _ in range(n)]


def test_kappa_two_by_two_by_hand():
    # judge x owner: yy 20, yn 5, ny 10, nn 15. po = 35/50 = 0.7, pe = (25*30 + 25*20)/2500 = 0.5, kappa = 0.4
    pairs = table({("y", "y"): 20, ("y", "n"): 5, ("n", "y"): 10, ("n", "n"): 15})
    assert jc.kappa(pairs) == pytest.approx(0.4)


def test_kappa_three_by_three_by_hand():
    # rows 15/20/15, columns 17/18/15, diagonal 10+12+9 = 31, po = 0.62. pe = (15*17 + 20*18 + 15*15)/2500 = 0.336
    pairs = table({("a", "a"): 10, ("a", "b"): 3, ("a", "c"): 2, ("b", "a"): 4, ("b", "b"): 12, ("b", "c"): 4,
                   ("c", "a"): 3, ("c", "b"): 3, ("c", "c"): 9})
    assert jc.kappa(pairs) == pytest.approx((0.62 - 0.336) / (1 - 0.336))


def test_kappa_identical_independent_and_undefined():
    assert jc.kappa([("y", "y"), ("n", "n"), ("u", "u")] * 4) == 1.0
    rng = random.Random(1)
    independent = [(rng.choice("yn"), rng.choice("yn")) for _ in range(20000)]
    assert abs(jc.kappa(independent)) < 0.02
    assert jc.kappa([("y", "y")] * 10) is None  # expected agreement 1
    assert jc.kappa([]) is None


def test_kappa_is_exact_at_the_band_thresholds():
    assert jc.kappa(table({("y", "y"): 4, ("y", "n"): 1, ("n", "y"): 1, ("n", "n"): 4})) == 0.6
    assert jc.kappa(table({("y", "y"): 7, ("y", "n"): 3, ("n", "y"): 3, ("n", "n"): 7})) == 0.4


def test_bootstrap_is_deterministic_and_contains_the_estimate():
    pairs = table({("y", "y"): 25, ("y", "n"): 5, ("n", "y"): 8, ("n", "n"): 22})
    first, undefined = jc.bootstrap_interval(pairs)
    assert (first, undefined) == jc.bootstrap_interval(pairs)
    assert first[0] < jc.kappa(pairs) < first[1]
    assert jc.bootstrap_interval(pairs, seed=1)[0] != first
    assert jc.bootstrap_interval([("y", "y")] * 5) == (None, jc.RESAMPLES)


@pytest.mark.parametrize("value, lower, expected", [
    (0.6, 0.40, "trust"), (0.6, 0.39, "caveat"), (0.9, 0.2, "caveat"), (0.59, 0.55, "caveat"),
    (0.4, 0.1, "caveat"), (0.3999, 0.39, "fix"), (-0.1, -0.3, "fix"), (None, None, None),
])
def test_band_boundaries(value, lower, expected):
    assert jc.band(value, lower) == expected


# --- sampling ---

def test_sample_is_stratified_unseen_unique_and_repeatable(tmp_path):
    blind, seen, rows = make_pools(tmp_path)
    write_pool(blind, jc.POOLS[1], rows[:30])  # judged again: must not appear twice
    out = tmp_path / "sample.csv"
    picked = jc.sample(blind, seen, out)
    assert len(picked) == 60 and [r["sid"] for r in picked] == [str(n) for n in range(1, 61)]
    assert set(Counter((r["clip"], r["verdict"]) for r in picked).values()) == {4}
    assert len({jc.line_key(r) for r in picked}) == 60
    assert all(r["pool"] == jc.POOLS[0] for r in picked)  # the earliest pool's judgment
    assert rows[0]["text"] not in {r["text"] for r in picked}
    assert [r["verdict"] for r in picked] != sorted((r["verdict"] for r in picked))  # sid order does not follow the cells
    first = out.read_bytes()
    assert first.startswith(b"\xef\xbb\xbfsid,pool,pool_id,clip,t\r\n")
    assert [jc.line_key(r) for r in jc.sample(blind, seen, out)] == [jc.line_key(r) for r in picked]
    assert out.read_bytes() == first


def test_excluded_line_is_never_picked():
    lines = [{**judged("clip_1.mp4", i, "yes"), "pool": "p"} for i in range(13)]
    for seed in range(20):
        rows, _ = jc.pick_sample(lines, {("clip_1.mp4", lines[3]["text"])}, seed)
        assert len(rows) == 12 and lines[3]["text"] not in {r["text"] for r in rows}


def test_short_cell_is_filled_from_the_same_clip_and_named():
    lines = [judged(clip, 10 * v + i, verdict) for clip in CLIPS[:2] for v, verdict in enumerate(jc.VERDICTS) for i in range(8)]
    lines = [r for r in lines if not (r["clip"] == "clip_1.mp4" and r["verdict"] == "no" and r["t"] != "10.5")]  # one "no" left
    rows, short = jc.pick_sample(lines, set())
    assert short == ["clip_1.mp4 / no: 1 of 4"]
    assert Counter(r["clip"] for r in rows) == {"clip_1.mp4": 12, "clip_2.mp4": 12}
    assert sum(r["clip"] == "clip_1.mp4" and r["verdict"] == "no" for r in rows) == 1
    assert len({jc.line_key(r) for r in rows}) == 24


def test_too_few_lines_for_a_clip_stops():
    with pytest.raises(SystemExit, match="too few lines"):
        jc.pick_sample([judged("clip_1.mp4", i, "yes") for i in range(11)], set())


# --- make ---

@pytest.fixture
def made(tmp_path):
    """Pools whose judged strips are small files, a sample of them, and the rating folder."""
    blind, seen, rows = make_pools(tmp_path)
    strips = tmp_path / "grounding"
    for r in rows:
        path = strips / r["image"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(r["text"].encode())  # a stand-in whose bytes say which line it belongs to
    sample_file, out = tmp_path / "sample.csv", tmp_path / "rating"
    jc.sample(blind, seen, sample_file)
    jc.make(sample_file, blind, strips, out)
    return {"blind": blind, "strips": strips, "sample": sample_file, "out": out}


def page_rows(out):
    html = (out / "index.html").read_text(encoding="utf-8")
    return json.loads(re.search(r"const ROWS = (\[.*?\]), TYPES = ", html).group(1))


def test_make_hides_the_judge_from_the_page_and_sheet(made):
    out = made["out"]
    assert len(list((out / "strips").glob("*.jpg"))) == 60
    sheet = jc.read_csv(out / "sheet.csv")
    assert list(sheet[0]) == ["sid", "clip", "t", "text", "owner_verdict", "owner_ftype", "owner_note"]
    assert all(not (r["owner_verdict"] or r["owner_ftype"] or r["owner_note"]) for r in sheet)
    rows = page_rows(out)
    assert len(rows) == 60 and all(set(r) == {"sid", "clip", "t", "text", "strip"} for r in rows)
    assert all((out / r["strip"]).read_bytes() == r["text"].encode() for r in rows)  # the judged strip of that very line
    key = jc.read_csv(out / "key.csv")
    assert list(key[0]) == jc.KEY_FIELDS and [k["sid"] for k in key] == [r["sid"] for r in sheet]
    for name in ("index.html", "sheet.csv"):
        content = (out / name).read_text(encoding="utf-8-sig")
        for hidden in (*jc.POOLS, "pool_s", "armzeta", "feedc0de", "pool_id", "prompt_hash", "notable"):
            assert hidden not in content, (name, hidden)


def test_make_will_not_overwrite_ratings(made):
    sheet = made["out"] / "sheet.csv"
    rows = jc.read_csv(sheet)
    rows[0]["owner_verdict"] = "yes"
    jc.write_csv(sheet, jc.SHEET_FIELDS, rows)
    before = sheet.read_bytes()
    with pytest.raises(SystemExit, match="already holds ratings"):
        jc.make(made["sample"], made["blind"], made["strips"], made["out"])
    assert sheet.read_bytes() == before


def test_make_stops_when_a_judged_strip_is_missing(made, tmp_path):
    with pytest.raises(SystemExit, match="judged strip is missing"):
        jc.make(made["sample"], made["blind"], tmp_path / "nowhere", tmp_path / "other")
    assert not (tmp_path / "other").exists()


def test_make_stops_when_the_pools_no_longer_match_the_sample(made, tmp_path):
    rows = jc.read_csv(made["sample"])
    rows[0]["t"] = "999.0"
    jc.write_csv(made["sample"], jc.SAMPLE_FIELDS, rows)
    with pytest.raises(SystemExit, match="pools changed"):
        jc.make(made["sample"], made["blind"], made["strips"], tmp_path / "other")


def test_page_keeps_model_text_inside_the_script():
    page = jc.render_page([{"sid": "1", "text": "</script><b>x"}], r"C:\users\x")
    assert "</script><b>" not in page and page.count("</script>") == 1


# --- report ---

def rate(out, owner, count=60):
    """Fill the first `count` sheet rows with owner(key row) -> (verdict, ftype)."""
    key = {r["sid"]: r for r in jc.read_csv(out / "key.csv")}
    rows = jc.read_csv(out / "sheet.csv")
    for r in rows[:count]:
        r["owner_verdict"], r["owner_ftype"] = owner(key[r["sid"]])
    jc.write_csv(out / "sheet.csv", jc.SHEET_FIELDS, rows)


def agree(k):
    return k["verdict"], k["ftype"]


def test_report_refuses_a_partial_sheet(made, capsys):
    rate(made["out"], agree, count=30)
    capsys.readouterr()
    assert jc.main(["report", "--dir", str(made["out"]), "--blind-dir", str(made["blind"])]) == 1
    assert "30 of 60 lines rated" in capsys.readouterr().out
    assert not (made["out"] / "report.md").exists()


def test_report_full_agreement_is_kappa_one_and_trust(made, capsys):
    rate(made["out"], agree)
    assert jc.main(["report", "--dir", str(made["out"]), "--blind-dir", str(made["blind"])]) == 0
    text = (made["out"] / "report.md").read_text(encoding="utf-8")
    assert "Cohen's kappa: 1.000" in text and "D22 band: trust: trust the judge" in text
    assert "three-class kappa: 1.000" in text and "0 lines differ" in text
    assert "kappa skipped" in text  # no line was judged twice in these pools
    assert text in capsys.readouterr().out


def test_report_lists_disagreements_by_type(made):
    out = made["out"]
    rate(out, agree)
    rows = jc.read_csv(out / "sheet.csv")
    key = {r["sid"]: r for r in jc.read_csv(out / "key.csv")}
    judge_yes = next(r for r in rows if key[r["sid"]]["verdict"] == "yes")
    judge_no = next(r for r in rows if key[r["sid"]]["verdict"] == "no")
    judge_unclear = next(r for r in rows if key[r["sid"]]["verdict"] == "unclear")
    judge_yes.update(owner_verdict="n", owner_ftype="who", owner_note="wrong lion")
    judge_no.update(owner_verdict="yes", owner_ftype="")
    judge_unclear.update(owner_verdict="no", owner_ftype="inv")
    jc.write_csv(out / "sheet.csv", jc.SHEET_FIELDS, rows)
    joined = jc.read_ratings(out)
    text = "\n".join(jc.build_report(joined, {"yes": 0.5, "no": 0.2, "unclear": 0.3}))
    assert "3 lines differ; 2 of them change grounded against not grounded." in text
    assert f"| who | 1 | 1 | {judge_yes['sid']} |" in text  # judge said yes: the owner's type
    assert "| pose | 2 | 1 |" in text  # judge said no or unclear: the judge's type, even though the owner gave another
    assert "judge yes (-), owner no (who), note: wrong lion" in text
    assert "| yes | 19 | 1 | 0 | 20 |" in text
    # per judge verdict 19/20 agree on yes, 19/20 on no, 19/20 on unclear (unclear -> no stays not grounded)
    assert "grounded against not 96.5%, three-class 95.0%" in text


def test_report_rejects_an_unknown_verdict(made):
    rate(made["out"], lambda k: ("maybe", ""))
    with pytest.raises(SystemExit, match="unknown owner_verdict"):
        jc.read_ratings(made["out"])


# --- retest ---

def test_retest_pairs_earliest_with_each_later_pool(tmp_path):
    blind, _, rows = make_pools(tmp_path)
    again = [dict(r) for r in rows[:15]]
    third = [{**rows[0], "verdict": "no"}, {**rows[1]}, {**rows[1]}]  # the same line twice in one pool counts once
    write_pool(blind, jc.POOLS[1], again)
    write_pool(blind, jc.POOLS[3], third)
    pairs = jc.retest_pairs(jc.load_judgments(blind))
    assert len(pairs) == 17
    assert all(a["pool"] == jc.POOLS[0] and b["pool"] in (jc.POOLS[1], jc.POOLS[3]) for a, b in pairs)
    assert [b["verdict"] for a, b in pairs if a["text"] == rows[0]["text"]] == ["yes", "no"]
    text = "\n".join(jc.retest_section(jc.load_judgments(blind)))
    assert "each later one) on lines judged in more than one pool: 17" in text and "kappa skipped" in text


def test_retest_reports_kappa_from_twenty_pairs(tmp_path):
    blind, _, rows = make_pools(tmp_path)
    write_pool(blind, jc.POOLS[1], rows[:24])  # 6 yes, 6 no, 6 unclear, 6 yes
    text = "\n".join(jc.retest_section(jc.load_judgments(blind)))
    assert "kappa 1.000, raw agreement 24 of 24" in text and "skipped" not in text
