"""The s62 judge check (DECISIONS D23): fresh sample, judge packet, verdict files, key from pass A and the report."""
import re
from collections import Counter

import pytest

from test_judge_check import CLIPS, jc, judged, make_pools, page_rows, write_pool

REASON = "zzreason"


def add_four_frame_pool(blind):
    """pool_s53 holds, per clip, three f1 lines, three f2 lines and three drift (base_a) lines."""
    rows = [judged(clip, 100 + 10 * a + i, verdict, text=f"{clip} four-frame pool line {10 * a + i}", arm=arm)
            for clip in CLIPS for a, (arm, verdict) in enumerate((("f1", "yes"), ("f2", "no"), ("base_a", "yes"))) for i in range(3)]
    write_pool(blind, "pool_s53", rows)
    return rows


@pytest.fixture
def world(tmp_path):
    """Pools with their strips, both frozen samples and a built packet (no verdicts yet)."""
    blind, seen, rows = make_pools(tmp_path, per_cell=10)
    s61_file, s62_file = tmp_path / "s61.csv", tmp_path / "s62.csv"
    jc.sample(blind, seen, s61_file)
    first = jc.sample_lines(s61_file, jc.load_judgments(blind))[0]
    rows += add_four_frame_pool(blind)
    # the same text as an s61 sample line at another t: a different line, but one the owner has rated
    repeat = {**judged(first["clip"], 200, "yes", text=first["text"], arm="base_a")}
    write_pool(blind, "pool_s45", [repeat])
    strips = tmp_path / "grounding"
    for r in rows + [repeat]:
        path = strips / r["image"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(f"{r['clip']}|{r['text']}".encode())  # a stand-in whose bytes say which line it belongs to
    jc.sample(blind, seen, s62_file, jc.SAMPLE_SEEDS["s62"], s61_file, jc.FOUR_FRAME_ARMS)
    out = tmp_path / "s62"
    samples = {"s61": s61_file, "s62": s62_file}
    jc.packet(samples, blind, strips, out / jc.PACKET_DIR)
    return {"blind": blind, "seen": seen, "strips": strips, "samples": samples, "out": out, "folder": out / jc.PACKET_DIR,
            "s61_dir": tmp_path / "s61_rating", "repeat": repeat, "tmp": tmp_path}


def verdict_line(jid, verdict, brackets=False):
    ftype = "" if verdict == "yes" else ("[pose] " if brackets else "pose ")
    return f"{jid} {verdict} {ftype}{REASON}"


def write_verdicts(folder, name, call):
    """verdicts_<name>.txt with call(n) as the verdict of jid j<n>."""
    jids = [r["jid"] for r in jc.read_csv(folder / "lines.csv")]
    text = "".join(verdict_line(j, call(int(j[1:]))) + "\n" for j in jids)
    (folder / f"verdicts_{name}.txt").write_text(text, encoding="utf-8")


def pass_a(n):
    return jc.VERDICTS[n % 3]


def pass_b(n):
    return "yes" if n % 2 else "no"


def make_s62(w):
    jc.make(w["samples"]["s62"], w["blind"], w["strips"], w["out"], "s62", w["samples"]["s61"])


@pytest.fixture
def made(world):
    """The packet with both passes, the s62 rating folder and an s61 folder whose owner agrees with pass A."""
    write_verdicts(world["folder"], "A", pass_a)
    write_verdicts(world["folder"], "B", pass_b)
    make_s62(world)
    jc.make(world["samples"]["s61"], world["blind"], world["strips"], world["s61_dir"])
    calls = {r["sid"]: r for r in jc.load_packet(world["folder"], world["samples"], world["blind"]) if r["set"] == "s61"}
    rate(world["s61_dir"], lambda sid: calls[sid]["verdict"])
    return world


def rate(folder, verdict_of, count=60):
    rows = jc.read_csv(folder / "sheet.csv")
    for r in rows[:count]:
        r["owner_verdict"] = verdict_of(r["sid"])
    jc.write_csv(folder / "sheet.csv", jc.SHEET_FIELDS, rows)


def rate_like_key(w, count=60):
    key = {r["sid"]: r for r in jc.read_csv(w["out"] / "key.csv")}
    rate(w["out"], lambda sid: key[sid]["verdict"], count)


def cli(w, step, *more):
    args = [step, "--tag", "s62", "--blind-dir", str(w["blind"]), "--sample-file", str(w["samples"]["s62"]),
            "--s61-sample", str(w["samples"]["s61"]), "--dir", str(w["out"])]
    if step in ("insample", "report"):
        args += ["--s61-dir", str(w["s61_dir"])]
    return jc.main(args + list(more))


# --- sample ---

def test_s62_sample_leaves_out_the_s61_sample_and_the_four_frame_arms(world):
    judgments = jc.load_judgments(world["blind"])
    first = jc.sample_lines(world["samples"]["s61"], judgments)
    second = jc.sample_lines(world["samples"]["s62"], judgments)
    assert len(second) == 60
    assert set(Counter((r["clip"], r["verdict"]) for r in second).values()) == {4}
    rated = {(r["clip"], r["text"]) for r in first}
    assert not rated & {(r["clip"], r["text"]) for r in second}
    assert (world["repeat"]["clip"], world["repeat"]["text"]) in rated  # so the repeat at another t was left out too
    assert not {r["arm"] for r in second} & {"f1", "f2"}
    assert any(r["pool"] == "pool_s53" and r["arm"] == "base_a" for r in second)  # the drift lines stay eligible
    with open(world["seen"], encoding="utf-8-sig") as f:
        seen_text = f.read()
    assert all(r["text"] not in seen_text for r in second)


def test_s62_sample_from_the_command_line_is_repeatable(world, capsys):
    path = world["samples"]["s62"]
    before = path.read_bytes()
    capsys.readouterr()
    assert jc.main(["sample", "--tag", "s62", "--blind-dir", str(world["blind"]), "--seen-sheet", str(world["seen"]),
                    "--s61-sample", str(world["samples"]["s61"]), "--sample-file", str(path)]) == 0
    assert path.read_bytes() == before and before.startswith(b"\xef\xbb\xbfsid,pool,pool_id,clip,t\r\n")
    assert "Also left out: 61 in the earlier sample, 30 from the dropped arms (91 lines in all)" in capsys.readouterr().out


def test_default_tag_and_paths():
    assert jc.DEFAULT_TAG == "s61" and jc.sample_file("s61") == jc.SAMPLE_PATH and jc.rating_dir("s61") == jc.OUT_DIR
    assert jc.sample_file("s62").name == "judge_check_s62.csv" and jc.rating_dir("s62").name == "s62"


# --- packet ---

def test_packet_shuffles_both_sets_under_neutral_ids(world):
    folder = world["folder"]
    lines = jc.read_csv(folder / "lines.csv")
    mapping = jc.read_csv(folder / "map.csv")
    assert list(lines[0]) == ["jid", "text"] and list(mapping[0]) == ["jid", "set", "sid"]
    assert [r["jid"] for r in lines] == [f"j{n}" for n in range(1, 121)] == [r["jid"] for r in mapping]
    assert Counter(r["set"] for r in mapping) == {"s61": 60, "s62": 60}
    assert 15 < sum(r["set"] == "s61" for r in mapping[:60]) < 45  # mixed, not two blocks
    assert sorted(p.name for p in (folder / "strips").iterdir()) == sorted(f"j{n}.jpg" for n in range(1, 121))
    judgments = jc.load_judgments(world["blind"])
    by_set = {name: {r["sid"]: r for r in jc.sample_lines(path, judgments)} for name, path in world["samples"].items()}
    for line, m in zip(lines, mapping):
        source = by_set[m["set"]][m["sid"]]
        assert line["text"] == source["text"]
        assert (folder / "strips" / f"{m['jid']}.jpg").read_bytes() == f"{source['clip']}|{source['text']}".encode()
    first = [(folder / n).read_bytes() for n in ("lines.csv", "map.csv")]
    jc.packet(world["samples"], world["blind"], world["strips"], folder)
    assert [(folder / n).read_bytes() for n in ("lines.csv", "map.csv")] == first


def test_packet_will_not_rebuild_over_verdicts(world):
    write_verdicts(world["folder"], "B", pass_b)
    with pytest.raises(SystemExit, match="already holds verdicts"):
        cli(world, "packet", "--strip-root", str(world["strips"]))


def test_packet_stops_when_a_judged_strip_is_missing(world):
    with pytest.raises(SystemExit, match="judged strip is missing"):
        jc.packet(world["samples"], world["blind"], world["tmp"] / "nowhere", world["tmp"] / "other")
    assert not (world["tmp"] / "other").exists()


def test_packet_and_insample_need_the_s62_tag(capsys):
    for step in ("packet", "insample"):
        with pytest.raises(SystemExit):
            jc.main([step])
        assert "add --tag s62" in capsys.readouterr().err


# --- verdict files ---

def verdict_file(tmp_path, text):
    path = tmp_path / "verdicts_A.txt"
    path.write_text(text, encoding="utf-8")
    return path


def test_verdicts_are_read_with_or_without_brackets(tmp_path):
    path = verdict_file(tmp_path, "j1 yes the face is visible\r\n\nj2 no [pose] sitting, not crouching\nj3 unclear unread too small\nj4 yes face\n")
    assert jc.read_verdicts(path, ["j1", "j2", "j3", "j4"]) == {
        "j1": ("yes", ""), "j2": ("no", "pose"), "j3": ("unclear", "unread"), "j4": ("yes", "")}


@pytest.mark.parametrize("bad", [
    "j2 maybe pose reason",  # unknown verdict
    "j2 no sitting not crouching",  # no failure type
    "j2 no pose",  # no reason
    "j2 unclear [mood] reason",  # unknown type
    "j2 yes [pose] reason",  # a type on a yes
    "j2 yes",  # no reason
    "j9 yes reason",  # not in the packet
    "id verdict reason",
])
def test_an_invalid_verdict_line_is_named_and_its_id_stays_missing(tmp_path, bad):
    with pytest.raises(SystemExit, match=r"verdicts_A.txt: missing j2; invalid line number 2"):
        jc.read_verdicts(verdict_file(tmp_path, f"j1 yes reason\n{bad}\n"), ["j1", "j2"])


def test_missing_and_repeated_ids_are_all_listed(tmp_path):
    path = verdict_file(tmp_path, "j1 yes a\nj1 no pose b\n")
    with pytest.raises(SystemExit, match=r"missing j2, j3; repeated j1$"):
        jc.read_verdicts(path, ["j1", "j2", "j3"])
    with pytest.raises(SystemExit, match="No verdict file"):
        jc.read_verdicts(tmp_path / "verdicts_B.txt", ["j1"])


# --- make ---

def test_s62_key_takes_pass_a_and_keeps_pass_b_and_v3(made):
    key = jc.read_csv(made["out"] / "key.csv")
    assert list(key[0]) == jc.S62_KEY_FIELDS and [r["sid"] for r in key] == [str(n) for n in range(1, 61)]
    jid = {r["sid"]: int(r["jid"][1:]) for r in jc.read_csv(made["folder"] / "map.csv") if r["set"] == "s62"}
    pool = {r["sid"]: r for r in jc.sample_lines(made["samples"]["s62"], jc.load_judgments(made["blind"]))}
    for r in key:
        a, b = pass_a(jid[r["sid"]]), pass_b(jid[r["sid"]])
        assert (r["verdict"], r["b_verdict"]) == (a, b)
        assert (r["ftype"], r["b_ftype"]) == ("" if a == "yes" else "pose", "" if b == "yes" else "pose")
        assert (r["v3_verdict"], r["v3_ftype"]) == (pool[r["sid"]]["verdict"], pool[r["sid"]]["ftype"])


def test_s62_page_and_sheet_hide_every_judge_field(made):
    out = made["out"]
    rows = page_rows(out)
    assert len(rows) == 60 and all(set(r) == {"sid", "clip", "t", "text", "strip"} for r in rows)
    assert all((out / r["strip"]).read_bytes() == f"{r['clip']}|{r['text']}".encode() for r in rows)
    sheet = jc.read_csv(out / "sheet.csv")
    assert list(sheet[0]) == jc.SHEET_FIELDS
    assert all(not (r["owner_verdict"] or r["owner_ftype"] or r["owner_note"]) for r in sheet)
    for name in ("index.html", "sheet.csv"):
        content = (out / name).read_text(encoding="utf-8-sig")
        for hidden in (*jc.POOLS, "pool_s", "armzeta", "base_a", "feedc0de", "pool_id", "prompt_hash", "notable",
                       "b_verdict", "v3_verdict", "judge_packet", REASON):
            assert hidden not in content, (name, hidden)
        assert not re.search(r"\bj\d+\b", content)
    page = (out / "index.html").read_text(encoding="utf-8")
    assert 'STORE = "judge-check-s62";' in page and "judge-check-s61" not in page
    assert "<title>Judge check s62</title>" in page
    assert "Rubric v4" in page and "A stance claim is yes" in page and "Rubric v3" not in page and "## Output" not in page


def test_s62_page_and_sheet_do_not_depend_on_the_verdicts(made):
    out = made["out"]
    before = {n: (out / n).read_bytes() for n in ("index.html", "sheet.csv", "key.csv")}
    write_verdicts(made["folder"], "A", pass_b)
    make_s62(made)
    assert (out / "index.html").read_bytes() == before["index.html"] and (out / "sheet.csv").read_bytes() == before["sheet.csv"]
    assert (out / "key.csv").read_bytes() != before["key.csv"]


def test_s62_make_needs_both_passes_complete(world):
    write_verdicts(world["folder"], "A", pass_a)
    with pytest.raises(SystemExit, match="No verdict file .*verdicts_B"):
        make_s62(world)
    write_verdicts(world["folder"], "B", pass_b)
    path = world["folder"] / "verdicts_B.txt"
    path.write_text("".join(path.read_text(encoding="utf-8").splitlines(True)[:-1]), encoding="utf-8")
    with pytest.raises(SystemExit, match="missing j120"):
        make_s62(world)
    assert not (world["out"] / "key.csv").exists()


@pytest.mark.parametrize("break_it, message", [
    (lambda w: (w["folder"] / "strips" / "j1.jpg").write_bytes(b"other"), None),
    (lambda w: jc.write_csv(w["folder"] / "lines.csv", jc.LINES_FIELDS,
                            [{**r, "text": "changed"} for r in jc.read_csv(w["folder"] / "lines.csv")]), "does not match the samples"),
    (lambda w: jc.write_csv(w["folder"] / "map.csv", jc.MAP_FIELDS, jc.read_csv(w["folder"] / "map.csv")[:-1]),
     "does not match the samples"),
])
def test_s62_make_stops_when_the_packet_changed(world, break_it, message):
    write_verdicts(world["folder"], "A", pass_a)
    write_verdicts(world["folder"], "B", pass_b)
    if message is None:  # j1 may be an s61 line, so break every strip
        for path in (world["folder"] / "strips").iterdir():
            path.write_bytes(b"other")
        message = "is not the judged strip"
    else:
        break_it(world)
    with pytest.raises(SystemExit, match=message):
        make_s62(world)
    assert not (world["out"] / "key.csv").exists()


# --- report ---

def test_s62_report_full_agreement_is_kappa_one_and_trust(made, capsys):
    rate_like_key(made)
    capsys.readouterr()
    assert cli(made, "report") == 0
    text = (made["out"] / "report.md").read_text(encoding="utf-8")
    assert text in capsys.readouterr().out
    assert text.startswith("# Judge check s62: owner against the judge\n\nn = 60 rated lines (rubric v4, pass A)")
    primary = text.split("## Reported, not deciding")[0]
    assert "Cohen's kappa: 1.000" in primary and "D22 band: trust: trust the judge" in primary
    for heading in ("## Pass A against pass B, all 120 lines", "## Rubric v3 against the owner, the same fresh 60",
                    "## Rubric v4 pass A against the owner, the s61 60 (in-sample: v4 was written from these lines",
                    "## Verdict mix on the fresh 60"):
        assert heading in text
    insample = text.split("## Rubric v4 pass A")[1].split("## Verdict mix")[0]
    assert "grounded against not grounded: kappa 1.000" in insample and "yes / no / unclear: kappa 1.000" in insample
    assert "| rubric v3 | 20 (33.3%) | 20 (33.3%) | 20 (33.3%) |" in text
    key = jc.read_csv(made["out"] / "key.csv")
    for name, field in (("rubric v4, pass A", "verdict"), ("rubric v4, pass B", "b_verdict")):
        counts = Counter(r[field] for r in key)
        assert f"| {name} | " + " | ".join(f"{counts[v]} ({counts[v] / 60:.1%})" for v in jc.VERDICTS) + " |" in text
    v3 = text.split("## Rubric v3 against the owner")[1].split("##")[0]
    assert f"grounded against not grounded: kappa {jc._num(jc.kappa(jc.binary([(r['v3_verdict'], r['verdict']) for r in key])))}" in v3
    judged_rows = jc.load_packet(made["folder"], made["samples"], made["blind"])
    passes = [(r["verdict"], r["b_verdict"]) for r in judged_rows]
    assert f"yes / no / unclear: kappa {jc._num(jc.kappa(passes))}" in text
    assert "Retest" not in text


def test_s62_report_refuses_a_half_filled_sheet(made, capsys):
    rate_like_key(made, count=30)
    capsys.readouterr()
    assert cli(made, "report") == 1
    assert "30 of 60 lines rated" in capsys.readouterr().out
    assert not (made["out"] / "report.md").exists()


def test_s62_fix_band_follows_d23(made):
    key = {r["sid"]: r for r in jc.read_csv(made["out"] / "key.csv")}
    rate(made["out"], lambda sid: "no" if key[sid]["verdict"] == "yes" else "yes")
    assert cli(made, "report") == 0
    text = (made["out"] / "report.md").read_text(encoding="utf-8")
    assert "D22 band: fix: rubric work stops" in text and "rubric v4 is written" not in text


def test_s62_report_stops_when_the_verdicts_changed_after_make(made):
    rate_like_key(made)
    write_verdicts(made["folder"], "A", pass_b)
    with pytest.raises(SystemExit, match="verdicts changed since make"):
        cli(made, "report")


def test_s62_reweighting_uses_the_v3_strata():
    # v3 stratum: (lines where the owner agrees with pass A, of 2). Pass A says yes everywhere.
    rows = [{"sid": str(n), "clip": "c", "t": "1", "text": "x", "verdict": "yes", "ftype": "", "owner_note": "", "owner_ftype": "",
             "v3_verdict": v3, "owner_verdict": owner}
            for n, (v3, owner) in enumerate([("yes", "yes"), ("yes", "yes"), ("no", "yes"), ("no", "no"),
                                             ("unclear", "no"), ("unclear", "no")], 1)]
    text = "\n".join(jc.build_report(rows, {"yes": 0.5, "no": 0.2, "unclear": 0.3}, "s62"))
    assert "rubric v3 strata" in text and "grounded against not 60.0%, three-class 60.0%" in text


# --- numbers that need no new ratings ---

def test_insample_does_not_read_the_s62_sheet(made, capsys):
    (made["out"] / "sheet.csv").unlink()
    (made["out"] / "key.csv").unlink()
    capsys.readouterr()
    assert cli(made, "insample") == 0
    text = (made["out"] / "insample.md").read_text(encoding="utf-8")
    assert text in capsys.readouterr().out
    assert "in-sample: v4 was written from these lines" in text and "grounded against not grounded: kappa 1.000" in text
    assert "## Pass A against pass B, all 120 lines" in text and "## Verdict mix on the fresh 60" in text
    assert "Rubric v3 against the owner" not in text


def test_insample_stops_when_the_s61_sheet_is_not_rated(made):
    rows = jc.read_csv(made["s61_dir"] / "sheet.csv")
    rows[5]["owner_verdict"] = ""
    jc.write_csv(made["s61_dir"] / "sheet.csv", jc.SHEET_FIELDS, rows)
    with pytest.raises(SystemExit, match="does not hold an owner rating"):
        cli(made, "insample")
