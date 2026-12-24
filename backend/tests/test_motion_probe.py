"""Burst 5 motion eval (scripts/motion_probe.py, D35): window planning, the overlap stop, the label page, the probe call's
schema and request with and without the OpenCV facts (D36) or the window as video (D37), the facts_rule run, scoring with
the D35 checks, and the --confirm-test refusal. ffmpeg, OpenCV I/O and the LLM are faked."""
import asyncio
import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import eval_commentary as ev  # noqa: E402
import motion_facts as mf  # noqa: E402
import motion_probe as mp  # noqa: E402
import owner_pool as op  # noqa: E402
from app.services import video_processor as vp  # noqa: E402

EVAL_MD = mp.EVAL_SET_MD.read_text(encoding="utf-8")
DEV_DURATIONS = [35.006, 35.009, 35.001, 35.014, 36.612]  # the prepared eval clips' lengths
TEST_DURATIONS = [70.0, 10.0, 50.0, 20.0]


def make_windows(dev=4, test=3):
    rows = [{"wid": f"d{i:02d}", "set": "dev", "source": "a.mp4", "start": f"{10 * (i - 1)}.000", "end": f"{10 * i}.000"} for i in range(1, dev + 1)]
    rows += [{"wid": f"t{i:02d}", "set": "test", "source": "b.mp4", "start": f"{10 * (i - 1)}.000", "end": f"{10 * i}.000"} for i in range(1, test + 1)]
    return rows


def labels_for(windows, mains, set_name="dev"):
    """mains: {(wid, lion): main}; every other lion-window of the set is still or asleep."""
    out = []
    for w in windows:
        if w["set"] != set_name:
            continue
        for lion in mp.LIONS:
            out.append({"wid": w["wid"], "set": set_name, "lion": lion, "main": mains.get((w["wid"], lion), mp.STILL),
                        "second": "none", "named": "none", "note": ""})
    return out


def probe_rows(windows, answers, set_name="dev", default=mp.STILL):
    return [{"wid": w["wid"], "set": set_name, "lion": lion, "probe_main": answers.get((w["wid"], lion), default)}
            for w in windows if w["set"] == set_name for lion in mp.LIONS]


# --- windows ---

def test_eval_ranges_come_from_eval_set_md_and_the_test_ranges_only_touch_them():
    ranges = mp.eval_ranges(EVAL_MD)
    assert ranges == {"hoco2026_01_opening": (0, 35), "hoco2026_02_drummers": (105, 140), "hoco2026_03_close": (150, 185),
                      "hoco2026_04_action": (235, 270), "hoco2026_05_ending": (290, 326)}
    assert mp.overlaps(mp.TEST_RANGES, ranges) == []
    assert sum(b - a for a, b in mp.TEST_RANGES) == 150


def test_overlaps_names_each_clash():
    clash = mp.overlaps([(30, 40), (100, 110)], {"x": (0, 35), "y": (40, 100)})
    assert clash == ["30-40 s overlaps x (0-35 s)"]


def test_plan_makes_20_dev_and_15_test_windows_like_eval_clip():
    sources = [("dev", f"d{i}.mp4", d) for i, d in enumerate(DEV_DURATIONS)] + [("test", f"t{i}.mp4", d) for i, d in enumerate(TEST_DURATIONS)]
    rows = mp.plan(sources, 10.0)
    dev = [r for r in rows if r["set"] == "dev"]
    test = [r for r in rows if r["set"] == "test"]
    assert [r["wid"] for r in dev] == [f"d{i:02d}" for i in range(1, 21)]
    assert [r["wid"] for r in test] == [f"t{i:02d}" for i in range(1, 16)]
    for name, d in [("d0.mp4", 35.006), ("t0.mp4", 70.0)]:
        got = [(float(r["start"]), float(r["end"])) for r in rows if r["source"] == name]
        assert got == pytest.approx(vp.plan_windows(d, 10.0))
    assert float(dev[3]["end"]) == pytest.approx(35.006) and float(dev[19]["start"]) == 30.0


def fake_tools(monkeypatch, durations):
    """Fake prepare_clip (it runs ffmpeg), ffmpeg itself and the duration read (OpenCV)."""
    calls = []

    async def prepare(clip, prepared_dir):
        return str(Path(prepared_dir) / Path(clip).name)

    def run(cmd):
        calls.append(cmd)
        Path(cmd[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(cmd[-1]).write_bytes(b"x")

    monkeypatch.setattr(ev, "prepare_clip", prepare)
    monkeypatch.setattr(mp, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(mp, "run_ffmpeg", run)
    monkeypatch.setattr(vp, "get_video_duration", lambda path: durations[Path(path).name])
    return calls


def test_build_windows_cuts_prepares_and_writes_windows_and_label_clips(tmp_path, monkeypatch):
    names = ["hoco2026_05_ending", "hoco2026_01_opening", "hoco2026_02_drummers", "hoco2026_03_close", "hoco2026_04_action"]
    clips = [str(tmp_path / "eval" / f"{n}.mp4") for n in names]  # listed out of order: dev follows source time
    source = tmp_path / "hoco2026.MOV"
    durations = {f"{n}.mp4": d for n, d in zip(sorted(names), DEV_DURATIONS)}
    durations.update({mp.test_clip_name(source, a, b): d for (a, b), d in zip(mp.TEST_RANGES, TEST_DURATIONS)})
    calls = fake_tools(monkeypatch, durations)
    out = tmp_path / "motion"
    rows = asyncio.run(mp.build_windows(source, clips, EVAL_MD, out))
    assert len(rows) == 35
    written = mp.read_csv(out / "windows.csv")
    assert written == rows and list(written[0]) == mp.WINDOW_FIELDS
    assert Path(written[0]["source"]).name == "hoco2026_01_opening.mp4" and Path(written[19]["source"]).name == "hoco2026_05_ending.mp4"
    assert Path(written[20]["source"]).parent == tmp_path / "eval" / "motion_test" / "prepared"
    cuts = [c for c in calls if "copy" in c]
    assert len(cuts) == 4
    assert cuts[0][cuts[0].index("-ss") + 1] == "35" and cuts[0][cuts[0].index("-t") + 1] == "70"
    assert cuts[0][cuts[0].index("-ss") + 1:].count("-map") == 2
    encodes = [c for c in calls if "libx264" in c]
    assert len(encodes) == 35 and "aac" in encodes[0]
    assert sorted(p.name for p in (out / "clips").iterdir()) == sorted(f"{r['wid']}.mp4" for r in rows)


def test_build_windows_stops_before_cutting_when_a_test_range_overlaps_an_eval_clip(tmp_path, monkeypatch):
    calls = fake_tools(monkeypatch, {})
    md = EVAL_MD.replace("| hoco2026_02_drummers | 1:45-2:20 |", "| hoco2026_02_drummers | 1:40-2:20 |")
    clips = [str(tmp_path / f"{n}.mp4") for n in mp.eval_ranges(EVAL_MD)]
    with pytest.raises(SystemExit, match="overlaps hoco2026_02_drummers"):
        asyncio.run(mp.build_windows(tmp_path / "hoco2026.MOV", clips, md, tmp_path / "motion"))
    assert calls == [] and not (tmp_path / "motion").exists()


# --- label page ---

def test_page_has_every_window_in_order_every_option_and_no_probe_output(tmp_path):
    windows = make_windows(dev=3, test=2)
    windows = windows[3:] + windows[:3]  # test rows first in the file: the page still shows dev first
    mp.write_csv(tmp_path / "windows.csv", mp.WINDOW_FIELDS, windows)
    run = tmp_path / "runs" / "secret_run"
    mp.write_csv(run / "probe.csv", mp.PROBE_FIELDS, [{"wid": "d01", "lion": "blue", "probe_main": "bow", "schema_valid": "yes"}])
    page = mp.write_page(tmp_path).read_text(encoding="utf-8")
    order = [page.index(f'data-wid="{w}"') for w in ("d01", "d02", "d03", "t01", "t02")]
    assert order == sorted(order)
    assert page.count('<section class="win"') == 5 and page.count("<video ") == 5
    for w in ("d01", "d02", "d03", "t01", "t02"):
        assert f'src="clips/{w}.mp4"' in page
    assert page.count('data-rate="1"') == 5 and page.count('data-rate="0.5"') == 5 and page.count(" loop ") == 5
    for option in mp.OPTIONS + mp.SECOND + mp.NAMED:
        assert f'<option value="{option}">' in page.replace("&#x27;", "'")
    assert page.count('class="main"') == 15 and page.count('class="named"') == 15 and page.count('class="wnote"') == 5
    assert mp.STORE in page and json.dumps(mp.LABEL_FIELDS) in page
    assert "probe" not in page.lower() and "secret_run" not in page


# --- probe ---

def test_schema_has_one_enum_per_lion_with_the_12_options():
    schema = mp.PROBE_SCHEMA["json_schema"]
    assert schema["strict"] is True
    body = schema["schema"]
    assert body["required"] == ["blue", "yellow", "pink"] and body["additionalProperties"] is False
    assert all(body["properties"][l] == {"type": "string", "enum": mp.OPTIONS} for l in mp.LIONS)
    assert len(mp.OPTIONS) == 12 and len(mp.MOVES) == 9 and len(mp.CLASSES) == 10


def test_prompt_defines_each_option_in_one_line():
    lines = mp.prompt_text().splitlines()
    for option in mp.OPTIONS:
        assert sum(line.startswith(f"- {option}: ") for line in lines) == 1


def test_parse_answer_accepts_only_the_schema():
    good = {"blue": "rise", "yellow": "empty", "pink": "off stage"}
    assert mp.parse_answer(json.dumps(good)) == good
    assert mp.parse_answer(json.dumps({**good, "pink": "jump"})) is None
    assert mp.parse_answer(json.dumps({"blue": "rise", "yellow": "rise"})) is None
    assert mp.parse_answer("not json") is None and mp.parse_answer(None) is None


class FakeCompletions:
    def __init__(self, replies):
        self.replies, self.requests = list(replies), []

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        reply = self.replies.pop(0)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=reply))],
                               usage=SimpleNamespace(prompt_tokens=4321, completion_tokens=20))


def fake_probe_io(monkeypatch, replies):
    from app.services import llm

    boxes = []
    monkeypatch.setattr(vp, "get_video_duration", lambda path: 35.0)
    monkeypatch.setattr(vp, "compute_crop_box", lambda path, d: boxes.append(path) or (0.1, 0.1, 0.9, 0.9))
    monkeypatch.setattr(vp, "sample_window_frames", lambda path, s, e, n, w, box: [
        {"timestamp": round(s + i, 2), "image_data": "AAAA"} for i in range(n)])
    monkeypatch.setattr(mp, "served_model", lambda: "Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf")
    monkeypatch.setattr(mp.eval_backends, "git_commit", lambda: "abc1234567")
    fake = FakeCompletions(replies)
    monkeypatch.setattr(llm, "llm_client", SimpleNamespace(chat=SimpleNamespace(completions=fake)))
    return fake, boxes


def test_probe_sends_the_app_frames_with_the_schema_and_records_the_run(tmp_path, monkeypatch):
    from app.config import settings

    good = json.dumps({"blue": "rise", "yellow": "still or asleep", "pink": "off stage"})
    fake, boxes = fake_probe_io(monkeypatch, [good, "{broken", good])
    windows = make_windows(dev=3, test=2)
    windows[2]["source"] = "c.mp4"
    info = asyncio.run(mp.run_probe(windows, "dev", tmp_path / "runs" / "r1", None))
    assert boxes == ["a.mp4", "c.mp4"]  # crop box once per source clip
    req = fake.requests[0]
    assert req["response_format"] == mp.PROBE_SCHEMA
    assert req["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
    assert req["messages"][0] == {"role": "system", "content": mp.prompt_text()}
    images = [c for c in req["messages"][1]["content"] if c["type"] == "image_url"]
    assert len(images) == settings.FRAMES_PER_WINDOW
    rows = mp.read_csv(tmp_path / "runs" / "r1" / "probe.csv")
    assert len(rows) == 9 and list(rows[0]) == mp.PROBE_FIELDS
    assert [r["probe_main"] for r in rows[:3]] == ["rise", "still or asleep", "off stage"]
    assert {r["schema_valid"] for r in rows[3:6]} == {"no"} and {r["probe_main"] for r in rows[3:6]} == {""}
    run = json.loads((tmp_path / "runs" / "r1" / "run.json").read_text(encoding="utf-8"))
    assert run == info
    assert run["set"] == "dev" and run["windows"] == 3 and run["schema_valid"] == 2
    assert run["model_id"].startswith("Qwen4") and run["commit"] == "abc1234567"
    assert run["prompt_hash"] == mp.prompt_hash(mp.prompt_text()) and run["prompt_tokens"] == [4321] * 3
    assert run["frames_per_window"] == settings.FRAMES_PER_WINDOW and run["frame_width"] == settings.FRAME_WIDTH


def test_probe_limit_takes_the_first_windows_of_the_set(tmp_path, monkeypatch):
    good = json.dumps({"blue": "rise", "yellow": "rise", "pink": "rise"})
    fake, _ = fake_probe_io(monkeypatch, [good, good])
    info = asyncio.run(mp.run_probe(make_windows(dev=4, test=2), "dev", tmp_path / "r", 2))
    assert info["windows"] == 2 and info["limit"] == 2 and len(fake.requests) == 2
    assert {r["wid"] for r in mp.read_csv(tmp_path / "r" / "probe.csv")} == {"d01", "d02"}


def test_test_set_needs_confirm_test(tmp_path, monkeypatch, capsys):
    mp.write_csv(tmp_path / "windows.csv", mp.WINDOW_FIELDS, make_windows())
    monkeypatch.setattr(mp, "served_model", lambda: pytest.fail("the server must not be asked"))
    assert mp.main(["--out", str(tmp_path), "probe", "--set", "test"]) == 2
    assert "--confirm-test" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_confirm_test_lets_the_test_set_run(tmp_path, monkeypatch):
    good = json.dumps({"blue": "rise", "yellow": "rise", "pink": "rise"})
    fake_probe_io(monkeypatch, [good] * 3)
    mp.write_csv(tmp_path / "windows.csv", mp.WINDOW_FIELDS, make_windows(dev=2, test=3))
    assert mp.main(["--out", str(tmp_path), "probe", "--set", "test", "--confirm-test", "--name", "t1"]) == 0
    assert {r["wid"] for r in mp.read_csv(tmp_path / "runs" / "t1" / "probe.csv")} == {"t01", "t02", "t03"}


# --- OpenCV facts (D36) ---

def lion_values(**over):
    return {**{name: 0.0 for name in mf.FEATURES}, "presence": 1.0, "top_max": 0.5, **over}


def fake_features(monkeypatch):
    """window_features without video: yellow travels in windows that start at 0 s, pink is never seen, blue stands still."""
    calls = []

    def features(source, start, end, box):
        calls.append((source, start, end, box))
        return {"blue": lion_values(), "yellow": lion_values(travel_path=0.4 if start == 0 else 0.0, travel_net=0.3),
                "pink": lion_values(presence=0.0)}

    monkeypatch.setattr(mf, "window_features", features)
    return calls


def test_probe_with_facts_puts_the_text_before_the_frames_and_records_it(tmp_path, monkeypatch):
    good = json.dumps({"blue": "rise", "yellow": "rise", "pink": "off stage"})
    fake, _ = fake_probe_io(monkeypatch, [good, good])
    calls = fake_features(monkeypatch)
    mp.write_csv(tmp_path / "windows.csv", mp.WINDOW_FIELDS, make_windows(dev=2, test=1))
    assert mp.main(["--out", str(tmp_path), "probe", "--set", "dev", "--name", "f1", "--facts", "opencv"]) == 0
    assert calls == [("a.mp4", 0.0, 10.0, (0.1, 0.1, 0.9, 0.9)), ("a.mp4", 10.0, 20.0, (0.1, 0.1, 0.9, 0.9))]  # the probe's crop box
    content = fake.requests[0]["messages"][1]["content"]
    lines = content[0]["text"].splitlines()
    assert lines[0] == "These frames cover 0.0s to 10.0s." and lines[1] == mf.FACTS_HEAD
    assert [line.split(":")[0] for line in lines[2:]] == ["blue", "yellow", "pink"] and "moved 40% of the width" in lines[3]
    assert not any(mf.FACTS_HEAD in c.get("text", "") for c in content[1:])
    assert fake.requests[0]["messages"][0]["content"] == mp.prompt_text() and fake.requests[0]["response_format"] == mp.PROBE_SCHEMA
    run = json.loads((tmp_path / "runs" / "f1" / "run.json").read_text(encoding="utf-8"))
    assert run["facts"] == "opencv" and run["facts_version"] == mf.facts_version() and len(run["facts_seconds"]) == 2
    assert run["prompt_hash"] == mp.prompt_hash(mp.prompt_text())


def test_probe_without_facts_is_unchanged(tmp_path, monkeypatch):
    fake, _ = fake_probe_io(monkeypatch, [json.dumps({"blue": "rise", "yellow": "rise", "pink": "rise"})])
    monkeypatch.setattr(mf, "window_features", lambda *a: pytest.fail("facts must not be measured"))
    info = asyncio.run(mp.run_probe(make_windows(dev=1, test=0), "dev", tmp_path / "r", None))
    assert fake.requests[0]["messages"][1]["content"][0]["text"] == "These frames cover 0.0s to 10.0s."
    assert not any(k.startswith("facts") for k in info)


def test_facts_run_is_scored_like_a_probe_run_and_prints_no_moves(tmp_path, monkeypatch, capsys):
    boxes = fake_probe_io(monkeypatch, [])[1]
    fake_features(monkeypatch)
    monkeypatch.setattr(mp, "served_model", lambda: pytest.fail("no LLM in the facts run"))
    windows = make_windows(dev=3, test=2)
    mp.write_csv(tmp_path / "windows.csv", mp.WINDOW_FIELDS, windows)
    assert mp.main(["--out", str(tmp_path), "facts", "--set", "dev", "--name", "rule"]) == 0
    printed = capsys.readouterr().out
    assert "3 windows measured" in printed and not any(move in printed for move in mp.OPTIONS) and "travel" not in printed
    assert boxes == ["a.mp4"]
    folder = tmp_path / "runs" / "rule"
    rows = mp.read_csv(folder / "probe.csv")
    assert list(rows[0]) == mp.PROBE_FIELDS and len(rows) == 9
    assert [r["probe_main"] for r in rows[:3]] == [mp.STILL, "step or travel", mp.OFF]
    assert {r["schema_valid"] for r in rows} == {"yes"} and {r["prompt_tokens"] for r in rows} == {""}
    facts = mp.read_csv(folder / "facts.csv")
    assert list(facts[0]) == ["wid", "set", "lion", *mf.FEATURES] and len(facts) == 9 and facts[1]["travel_path"] == "0.4"
    run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
    assert run["arm"] == "facts_rule" and run["facts_version"] == mf.facts_version() and run["windows"] == run["schema_valid"] == 3
    assert mp.main(["--out", str(tmp_path), "score", "--run", "rule"]) == 1  # no labels yet
    assert "No labels at" in capsys.readouterr().out
    labels = labels_for(windows, {("d01", "yellow"): "step or travel", ("d02", "yellow"): "step or travel", ("d03", "pink"): mp.OFF})
    mp.write_csv(tmp_path / "labels.csv", mp.LABEL_FIELDS, labels)
    assert mp.main(["--out", str(tmp_path), "score", "--run", "rule"]) == 0
    assert "1 of 2 = 50.0%" in (folder / "score.md").read_text(encoding="utf-8")


def test_facts_run_refuses_the_test_set_and_an_existing_name(tmp_path, monkeypatch, capsys):
    fake_probe_io(monkeypatch, [])
    fake_features(monkeypatch)
    mp.write_csv(tmp_path / "windows.csv", mp.WINDOW_FIELDS, make_windows())
    assert mp.main(["--out", str(tmp_path), "facts", "--set", "test", "--name", "x"]) == 2
    assert "--confirm-test" in capsys.readouterr().err and not (tmp_path / "runs").exists()
    assert mp.main(["--out", str(tmp_path), "facts", "--set", "dev", "--name", "x"]) == 0
    assert mp.main(["--out", str(tmp_path), "facts", "--set", "dev", "--name", "x"]) == 2


# --- video input (D37) ---

def test_video_clip_command_crops_scales_and_drops_the_audio():
    cmd = mp.video_clip_command("ffmpeg", "a.mp4", 10.0, 20.0, (0.1, 0.25, 0.9, 0.75), 896, Path("out.mp4"))
    assert cmd == ["ffmpeg", "-v", "error", "-y", "-ss", "10.000", "-t", "10.000", "-i", "a.mp4", "-an",
                   "-vf", "fps=1,crop=iw*0.800000:ih*0.500000:iw*0.100000:ih*0.250000,scale=896:-2",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart", "out.mp4"]
    whole = mp.video_clip_command("ffmpeg", "a.mp4", 30.0, 36.6, None, 896, Path("out.mp4"))  # no crop box: the full frame
    assert whole[whole.index("-vf") + 1] == "fps=1,scale=896:-2" and whole[whole.index("-t") + 1] == "6.600"


def fake_video_io(monkeypatch, replies):
    """fake_probe_io plus ffmpeg: each clip's bytes are its command line."""
    fake, boxes = fake_probe_io(monkeypatch, replies)
    cmds = []

    def run(cmd):
        cmds.append(cmd)
        Path(cmd[-1]).write_bytes(" ".join(cmd[:-1]).encode())

    monkeypatch.setattr(mp, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(mp, "run_ffmpeg", run)
    monkeypatch.setattr(vp, "sample_window_frames", lambda *a: pytest.fail("the video arm must not sample stills"))
    return fake, boxes, cmds


def test_probe_with_video_sends_one_text_and_one_video_part_and_records_the_run(tmp_path, monkeypatch, capsys):
    from app.config import settings

    good = json.dumps({"blue": "rise", "yellow": "rise", "pink": "off stage"})
    fake, boxes, cmds = fake_video_io(monkeypatch, [good, "", good])
    mp.write_csv(tmp_path / "windows.csv", mp.WINDOW_FIELDS, make_windows(dev=3, test=1))
    assert mp.main(["--out", str(tmp_path), "probe", "--set", "dev", "--name", "v1", "--video", "1fps",
                    "--server-video-args", "--video-fps 1"]) == 0
    assert boxes == ["a.mp4"] and len(cmds) == 3  # the crop box once per source, one clip per window
    for i, cmd in enumerate(cmds):
        assert cmd == mp.video_clip_command("ffmpeg", "a.mp4", 10.0 * i, 10.0 * (i + 1), (0.1, 0.1, 0.9, 0.9), settings.FRAME_WIDTH, Path(cmd[-1]))
        assert not Path(cmd[-1]).exists()  # the temporary clip is gone
    req = fake.requests[1]
    assert req["messages"][0] == {"role": "system", "content": mp.prompt_text()} and req["response_format"] == mp.PROBE_SCHEMA
    assert (req["temperature"], req["max_tokens"]) == (0.2, 200) and req["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}}
    clip = " ".join(cmds[1][:-1]).encode()
    assert req["messages"][1]["content"] == [
        {"type": "text", "text": "This video covers 10.0s to 20.0s."},
        {"type": "input_video", "input_video": {"data": base64.b64encode(clip).decode()}}]
    run = json.loads((tmp_path / "runs" / "v1" / "run.json").read_text(encoding="utf-8"))
    assert run["input"] == "video_1fps" and run["server_video_args"] == "--video-fps 1" and run["frames_per_window"] == 10
    assert run["clip_bytes"] == [len(" ".join(c[:-1])) for c in cmds] and len(run["clip_seconds"]) == 3
    assert run["clip_seconds_per_window"] is not None and "facts" not in run and "errors" not in run
    assert run["schema_valid"] == 2 and run["prompt_tokens"] == [4321] * 3 and run["prompt_hash"] == mp.prompt_hash(mp.prompt_text())
    assert not any(move in capsys.readouterr().out for move in mp.OPTIONS)


def test_probe_with_video_records_the_server_error_text(tmp_path, monkeypatch):
    fake, _, _ = fake_video_io(monkeypatch, [])

    async def refuse(**kwargs):
        raise RuntimeError("video input is not supported")

    fake.create = refuse
    info = asyncio.run(mp.run_probe(make_windows(dev=2, test=0), "dev", tmp_path / "v", None, video=True))
    assert info["schema_valid"] == 0 and info["server_video_args"] is None
    assert info["errors"] == ["d01: RuntimeError: video input is not supported", "d02: RuntimeError: video input is not supported"]


def test_probe_refuses_video_and_facts_together(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(mp, "served_model", lambda: pytest.fail("the server must not be asked"))
    mp.write_csv(tmp_path / "windows.csv", mp.WINDOW_FIELDS, make_windows())
    with pytest.raises(SystemExit) as stop:
        mp.main(["--out", str(tmp_path), "probe", "--set", "dev", "--video", "1fps", "--facts", "opencv"])
    assert stop.value.code == 2 and "not allowed with argument" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


def test_probe_without_video_records_no_video_fields(tmp_path, monkeypatch):
    fake, _ = fake_probe_io(monkeypatch, [json.dumps({"blue": "rise", "yellow": "rise", "pink": "rise"})])
    monkeypatch.setattr(mp, "find_ffmpeg", lambda: pytest.fail("no clip is cut without --video"))
    info = asyncio.run(mp.run_probe(make_windows(dev=1, test=0), "dev", tmp_path / "r", None))
    assert not {"input", "server_video_args", "clip_seconds", "clip_bytes", "clip_seconds_per_window", "errors"} & set(info)
    assert all(c["type"] != "input_video" for c in fake.requests[0]["messages"][1]["content"])


# --- scoring ---

def test_score_hits_false_moves_and_off_stage():
    w = make_windows(dev=2, test=0)
    labels = labels_for(w, {("d01", "blue"): "rise", ("d01", "yellow"): "bow", ("d01", "pink"): mp.EMPTY,
                            ("d02", "blue"): mp.OFF, ("d02", "yellow"): "small jump"})  # d02 pink: still
    probe = probe_rows(w, {("d01", "blue"): "rise", ("d01", "yellow"): "head shake or snaps", ("d01", "pink"): "drop",
                           ("d02", "blue"): "rise", ("d02", "yellow"): "small jump", ("d02", "pink"): ""})
    s = mp.score(w, labels, probe, "dev")
    # moving: d01 blue (hit), d01 yellow (miss), d02 yellow (hit); still or empty: d01 pink (empty, probe names a move),
    # d02 pink (still, no answer); d02 blue off stage is left out even though the probe named a move
    assert s == {"moving": 3, "hits": 2, "not_moving": 2, "false_moves": 1, "off_stage": 1, "no_answer": 1}


def test_probe_saying_empty_or_off_stage_on_a_still_lion_is_no_false_move():
    w = make_windows(dev=1, test=0)
    s = mp.score(w, labels_for(w, {}), probe_rows(w, {("d01", "blue"): mp.EMPTY, ("d01", "yellow"): mp.OFF}), "dev")
    assert s["false_moves"] == 0 and s["not_moving"] == 3


def counts(hits, moving, false_moves=0, not_moving=10):
    return {"moving": moving, "hits": hits, "not_moving": not_moving, "false_moves": false_moves, "off_stage": 0, "no_answer": 0}


def test_gate_stops_only_above_65_percent():
    assert not mp.gate_stops(counts(13, 20))  # exactly 65%: go on
    assert mp.gate_stops(counts(14, 20))
    assert not mp.gate_stops(counts(0, 0))


def test_plus_20_check_at_its_boundary():
    assert mp.margin_reached(counts(14, 20), counts(10, 20))  # exactly +20
    assert not mp.margin_reached(counts(13, 20), counts(10, 20))


def test_rule_m_uses_newcombe_and_the_false_move_cap():
    base = counts(12, 30, false_moves=1)
    assert op.newcombe(20, 30, 12, 30)[0] > 0
    assert mp.rule_m(counts(20, 30, false_moves=3), base) == (True, [])  # +26.7, interval above 0, false moves +2
    won, reasons = mp.rule_m(counts(20, 30, false_moves=4), base)
    assert not won and reasons == ["false moves rose by more than 2"]
    # +20 points exactly but on 5 lion-windows: the interval crosses 0
    assert op.newcombe(3, 5, 2, 5)[0] <= 0
    won, reasons = mp.rule_m(counts(3, 5), counts(2, 5))
    assert not won and reasons == ["the Newcombe interval of the difference does not lie above 0"]
    won, reasons = mp.rule_m(counts(17, 30), base)  # +16.7
    assert not won and reasons[0] == "the hit rate is less than 20 points above the baseline"


def write_scoring_folder(tmp, windows, labels, runs):
    mp.write_csv(tmp / "windows.csv", mp.WINDOW_FIELDS, windows)
    mp.write_csv(tmp / "labels.csv", mp.LABEL_FIELDS, labels)
    for name, (set_name, rows) in runs.items():
        mp.write_csv(tmp / "runs" / name / "probe.csv", mp.PROBE_FIELDS, rows)
        (tmp / "runs" / name / "run.json").write_text(json.dumps({"set": set_name, "model_id": "m"}), encoding="utf-8")


def test_score_exits_1_until_every_window_of_the_set_is_labeled(tmp_path, capsys):
    w = make_windows(dev=3, test=2)
    labels = labels_for(w, {})
    labels[4]["main"] = ""  # d02 yellow
    write_scoring_folder(tmp_path, w, labels[:-1], {"base": ("dev", probe_rows(w, {}))})
    assert mp.main(["--out", str(tmp_path), "score", "--run", "base"]) == 1
    assert "2 dev lion-windows have no main move" in capsys.readouterr().out
    assert not (tmp_path / "runs" / "base" / "score.md").exists()


def test_score_refuses_a_partial_run(tmp_path, capsys):
    w = make_windows(dev=3, test=0)
    write_scoring_folder(tmp_path, w, labels_for(w, {}), {"smoke": ("dev", probe_rows(w[:2], {}))})
    assert mp.main(["--out", str(tmp_path), "score", "--run", "smoke"]) == 1
    assert "covers 2 of the 3 dev windows" in capsys.readouterr().out


def test_score_report_dev_gate_plus_20_and_named_counts(tmp_path):
    w = make_windows(dev=10, test=0)
    mains = {(f"d{i:02d}", "blue"): "rise" for i in range(1, 11)}
    labels = labels_for(w, mains)
    labels[0]["named"] = "heartbeats"
    labels[3]["named"] = "heartbeats"
    base = probe_rows(w, {(f"d{i:02d}", "blue"): "rise" for i in range(1, 5)})  # 4 of 10
    cand = probe_rows(w, {(f"d{i:02d}", "blue"): "rise" for i in range(1, 7)})  # 6 of 10: +20
    write_scoring_folder(tmp_path, w, labels, {"base": ("dev", base), "cand": ("dev", cand)})
    assert mp.main(["--out", str(tmp_path), "score", "--run", "cand", "--against", "base"]) == 0
    text = (tmp_path / "runs" / "cand" / "score_vs_base.md").read_text(encoding="utf-8")
    assert "6 of 10 = 60.0%" in text and "4 of 10 = 40.0%" in text
    assert "read on base: go on" in text and "dev +20 check (reaches the test run): yes" in text
    assert "- heartbeats: 2" in text and "Rule M" not in text


def test_score_report_rule_m_on_test(tmp_path):
    w = make_windows(dev=0, test=12)
    mains = {(f"t{i:02d}", lion): "step or travel" for i in range(1, 11) for lion in mp.LIONS}  # 30 moving
    labels = labels_for(w, mains, "test")
    base = probe_rows(w, {k: "step or travel" for k in list(mains)[:12]}, "test")
    cand = probe_rows(w, {k: "step or travel" for k in list(mains)[:20]}, "test")
    write_scoring_folder(tmp_path, w, labels, {"base": ("test", base), "cand": ("test", cand)})
    assert mp.main(["--out", str(tmp_path), "score", "--run", "cand", "--against", "base"]) == 0
    text = (tmp_path / "runs" / "cand" / "score_vs_base.md").read_text(encoding="utf-8")
    low, high = op.newcombe(20, 30, 12, 30)
    assert f"Newcombe 95% {op._points(low)} to {op._points(high)} points" in text
    assert "Rule M (run 1 decides; run 2 must point the same way): WIN" in text
    assert "applies to the dev set only" in text


def test_score_refuses_runs_on_different_sets(tmp_path):
    w = make_windows(dev=2, test=2)
    labels = labels_for(w, {}) + labels_for(w, {}, "test")
    write_scoring_folder(tmp_path, w, labels, {"a": ("dev", probe_rows(w, {})), "b": ("test", probe_rows(w, {}, "test"))})
    assert mp.main(["--out", str(tmp_path), "score", "--run", "a", "--against", "b"]) == 2


def test_window_note_rows_are_ignored_by_scoring():
    w = make_windows(dev=1, test=0)
    labels = labels_for(w, {}) + [{"wid": "d01", "set": "dev", "lion": mp.WINDOW_NOTE, "main": "", "second": "", "named": "", "note": "drummers move"}]
    assert mp.missing_labels(w, labels, "dev") == []
    assert mp.score(w, labels, probe_rows(w, {}), "dev")["not_moving"] == 3


# --- constant answer ---

def test_constant_answer_is_the_most_common_move_and_counts_moving_like_score():
    w = make_windows(dev=3, test=0)
    labels = labels_for(w, {("d01", "blue"): "bow", ("d01", "yellow"): "bow", ("d02", "blue"): "rise",
                            ("d02", "yellow"): mp.OFF, ("d02", "pink"): mp.EMPTY})  # the rest are still
    assert mp.constant_answer(w, labels, "dev") == ("bow", 2, 3)
    assert mp.constant_answer(w, labels, "dev")[2] == mp.score(w, labels, probe_rows(w, {}), "dev")["moving"]


def test_constant_answer_tie_goes_to_the_first_in_moves():
    w = make_windows(dev=2, test=0)
    labels = labels_for(w, {("d01", "blue"): "other", ("d01", "yellow"): "drop", ("d02", "blue"): "other",
                            ("d02", "yellow"): "drop"})
    assert mp.MOVES.index("drop") < mp.MOVES.index("other")
    assert mp.constant_answer(w, labels, "dev") == ("drop", 2, 4)


def test_constant_answer_ignores_the_other_set():
    w = make_windows(dev=1, test=2)
    labels = labels_for(w, {("d01", "blue"): "rise"}) + labels_for(
        w, {(wid, lion): "bow" for wid in ("t01", "t02") for lion in mp.LIONS}, "test")
    assert mp.constant_answer(w, labels, "dev") == ("rise", 1, 1)
    assert mp.constant_answer(w, labels, "test") == ("bow", 6, 6)


def test_constant_answer_with_no_moving_lion_windows(tmp_path):
    w = make_windows(dev=2, test=0)
    labels = labels_for(w, {("d01", "blue"): mp.EMPTY, ("d01", "yellow"): mp.OFF})
    assert mp.constant_answer(w, labels, "dev") == (None, 0, 0)
    write_scoring_folder(tmp_path, w, labels, {"base": ("dev", probe_rows(w, {}))})
    assert mp.main(["--out", str(tmp_path), "score", "--run", "base"]) == 0
    text = (tmp_path / "runs" / "base" / "score.md").read_text(encoding="utf-8")
    assert "- constant answer: no moving lion-windows, so there is none" in text


@pytest.mark.parametrize("set_name", ["dev", "test"])
def test_report_puts_the_constant_answer_under_the_table_and_leaves_the_checks_alone(tmp_path, set_name):
    w = make_windows(dev=10, test=0) if set_name == "dev" else make_windows(dev=0, test=10)
    wids = [r["wid"] for r in w]
    mains = {(wid, "blue"): "rise" if i < 4 else "bow" for i, wid in enumerate(wids)}  # 4 rise, 6 bow
    labels = labels_for(w, mains, set_name)
    base = probe_rows(w, {(wid, "blue"): "rise" for wid in wids[:2]}, set_name)
    cand = probe_rows(w, {(wid, "blue"): "rise" for wid in wids[:4]}, set_name)
    write_scoring_folder(tmp_path, w, labels, {"base": (set_name, base), "cand": (set_name, cand)})
    assert mp.main(["--out", str(tmp_path), "score", "--run", "cand", "--against", "base"]) == 0
    lines = (tmp_path / "runs" / "cand" / "score_vs_base.md").read_text(encoding="utf-8").splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith("| base |"))
    assert lines[at + 1] == ""
    assert lines[at + 2].startswith('- constant answer (always "bow", picked with the labels in view: a reference point, '
                                    "not a usable method): 6 of 10 = 60.0% (Wilson 95% ")
    gate = "go on" if set_name == "dev" else "applies to the dev set only"
    assert f"- dev gate (D35, baseline run 1 above 65% stops the burst), read on base: {gate}" in lines
    if set_name == "dev":
        assert "- dev +20 check (reaches the test run): yes" in lines
    else:
        assert ("- Rule M (run 1 decides; run 2 must point the same way): no win: "
                "the Newcombe interval of the difference does not lie above 0") in lines
