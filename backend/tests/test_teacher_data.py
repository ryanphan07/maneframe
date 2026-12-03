"""Teacher data (scripts/teacher_data.py): selection, quota, segments, split, frames, requests, dataset and the cost stop.
Only the LLM client, the Modal CLI and ffmpeg/OpenCV I/O are faked; nothing is deployed or sent."""
import asyncio
import base64
import json
import random
from types import SimpleNamespace

import pytest

from test_eval_backends import FAKE_KEY, eb, fixed_settings  # noqa: F401  (fixture)

import teacher_data as td  # noqa: E402

from app.services import llm  # noqa: E402
from app.services import video_processor as vp  # noqa: E402


def row(path, note="show", decision="keep"):
    return {"path": path, "decision": decision, "note": note}


def files(*specs):
    """(path, seconds) pairs of one group."""
    return [{"path": p, "note": "show", "event": "show", "group": "show", "seconds": s} for p, s in specs]


# --- selection ---

@pytest.mark.parametrize("note", [
    "eval source - 2026 hoco", "EVAL", "2026 Hoco", "hoco 2026 side angle", "Homecoming 2026", "2026  hoco", "", "   ", "!!!",
])
def test_notes_that_are_never_used(note):
    assert td.exclusion(row("a.mp4", note))


def test_only_keep_is_used_and_the_eval_source_never():
    assert td.exclusion(row("a.mp4", "hoco 2025")) is None  # another performance
    assert td.exclusion(row("a.mp4", "2026 horse gen debut")) is None
    for decision in ("drop", "unsure", ""):
        assert td.exclusion(row("a.mp4", "show", decision)) == "not keep"
    assert td.exclusion(row("sub/IMG_3655.MOV", "practice")) == "eval source"
    assert td.exclusion(row("img_3655.mov", "practice")) == "eval source"


@pytest.mark.parametrize("note, event, group", [
    ("EAU night market.", "eau night market", "eau night market"),
    ("Children's  Fairyland", "children fairyland", "children fairyland"),
    ("children fairyland", "children fairyland", "children fairyland"),
    ("wedding performance", "wedding", "wedding"),
    ("high school performance", "high school", "high school"),
    ("duc vien", "duc vien mid autumn festival", "duc vien mid autumn festival"),
    ("2025 duc vien mid autumn festival", "2025 duc vien mid autumn festival", "duc vien mid autumn festival"),
    ("2026 VSA culture show", "2026 culture show", "culture show"),
    ("2026 culture show", "2026 culture show", "culture show"),
    ("LNY", "lny", "lny"), ("2026 lny", "2026 lny", "lny"), ("emeryville lny", "emeryville lny", "emeryville lny"),
    ("pre-school performance", "preschool performance", "preschool performance"),
    ("100 birthday celebration", "100 birthday celebration", "100 birthday celebration"),  # 3 digits are not a year
    ("hoco 2025", "hoco 2025", "hoco"),
])
def test_event_and_group_keys(note, event, group):
    assert td.event_key(note) == event and td.group_key(event) == group


def test_select_files_orders_by_path_and_counts_what_is_left_out():
    rows = [row("b.mp4"), row("a.mp4", "2026 show"), row("c.mp4", ""), row("d.mp4", decision="drop"), row("e.mp4"), row("f.mp4")]
    seconds = {"a.mp4": 60.0, "b.mp4": 10.0, "c.mp4": 60.0, "d.mp4": 60.0, "e.mp4": 9.99}  # f.mp4 is not in the inventory
    chosen, left_out = td.select_files(rows, seconds)
    assert [(f["path"], f["group"], f["event"]) for f in chosen] == [("a.mp4", "show", "2026 show"), ("b.mp4", "show", "show")]
    assert left_out == {"no note": 1, "not keep": 1, "under 10 s": 2}


def test_cap_is_the_largest_that_fits_the_total():
    assert td.cap_for([100, 5, 100], 65) == 30  # 5 + 30 + 30
    assert td.cap_for([100, 20, 10], 60) == 30
    assert td.cap_for([3, 4], 300) == 4  # everything fits
    assert td.cap_for([], 300) == 0
    kept = [200.8, 60.6, 0.9, 4.2, 12.8, 34.4] * 6
    c = td.cap_for(kept)
    assert sum(min(m, c) for m in kept) == pytest.approx(300) and sum(min(m, c + 0.01) for m in kept) > 300


# --- segments ---

def test_file_segments():
    assert td.file_segments(9.9) == []
    assert td.file_segments(10.0) == [(0.0, 10.0)]
    assert td.file_segments(119.0) == [(0.0, 119.0)]
    assert td.file_segments(120.0) == [(0.0, 120.0)]
    assert td.file_segments(129.0) == [(0.0, 120.0)]  # a 9 s left-over is skipped
    assert td.file_segments(250.5) == [(0.0, 120.0), (120.0, 120.0), (240.0, 10.5)]


def test_group_segments_go_round_robin_in_path_order():
    segs = td.group_segments(files(("c.mp4", 300), ("a.mp4", 250), ("b.mp4", 40)), 10_000)
    assert [(s["path"], s["start"], s["seconds"]) for s in segs] == [
        ("a.mp4", 0, 120), ("b.mp4", 0, 40), ("c.mp4", 0, 120), ("a.mp4", 120, 120), ("c.mp4", 120, 120),
        ("a.mp4", 240, 10), ("c.mp4", 240, 60)]
    assert [s["windows"] for s in segs] == [12, 4, 12, 12, 12, 1, 6]
    assert len({s["id"] for s in segs}) == len(segs)


def test_group_segments_stop_at_the_quota_in_whole_windows():
    segs = td.group_segments(files(("a.mp4", 600), ("b.mp4", 600)), 295)
    assert [(s["path"], s["start"], s["seconds"]) for s in segs] == [("a.mp4", 0, 120), ("b.mp4", 0, 120), ("a.mp4", 120, 50)]
    assert sum(s["seconds"] for s in td.group_segments(files(("a.mp4", 600)), 125)) == 120  # 5 s left: no window
    assert sum(s["seconds"] for s in td.group_segments(files(("a.mp4", 45.3)), 45.3)) == 45.3  # a whole small group


def test_windows_follow_the_apps_tail_rule():
    assert td.window_count(120.0) == 12 and td.window_count(121.5) == 12 and td.window_count(122.5) == 13


# --- plan and split ---

def big_triage():
    rows, seconds = [], {}
    for g in range(20):
        for i in range(3):
            path = f"g{g:02d}_{i}.mp4"
            rows.append(row(path, f"202{5 + i % 2} event {chr(97 + g)}"))
            seconds[path] = 300.0 + 17 * g
    rows += [row("IMG_3655.MOV", "practice"), row("x.mov", "2026 hoco"), row("y.mov", ""), row("z.mov", "practice", "drop")]
    seconds.update({"IMG_3655.MOV": 326.0, "x.mov": 300.0, "y.mov": 300.0, "z.mov": 300.0})
    return rows, seconds


def test_plan_is_deterministic_even_if_the_csv_is_shuffled():
    rows, seconds = big_triage()
    plan = td.make_plan(rows, seconds)
    shuffled = list(rows)
    random.Random(1).shuffle(shuffled)
    assert td.make_plan(shuffled, seconds) == plan
    assert td.audit_plan(plan, rows) == []
    assert {s["path"] for s in plan["segments"]}.isdisjoint({"IMG_3655.MOV", "x.mov", "y.mov", "z.mov"})
    assert all(g["selected_min"] <= plan["cap_minutes"] + 1e-6 for g in plan["groups"])
    assert 290 < sum(g["selected_min"] for g in plan["groups"]) <= 300


def test_plan_splits_whole_groups():
    rows, seconds = big_triage()
    plan = td.make_plan(rows, seconds)
    sides = {s["group"]: set() for s in plan["segments"]}
    for s in plan["segments"]:
        sides[s["group"]].add(s["split"])
    assert all(len(v) == 1 for v in sides.values())
    held = sum(s["windows"] for s in plan["segments"] if s["split"] == "validation")
    total = sum(s["windows"] for s in plan["segments"])
    assert 0.12 <= held / total <= 0.18


def test_choose_validation_is_seeded_and_skips_a_group_that_is_too_big():
    windows = {"practice": 500, **{f"g{i}": 20 for i in range(25)}}
    chosen = td.choose_validation(windows)
    assert chosen == td.choose_validation(dict(reversed(list(windows.items())))) and "practice" not in chosen
    assert 0.12 * 1000 <= sum(windows[g] for g in chosen) <= 0.18 * 1000
    assert chosen != td.choose_validation(windows, seed=67)
    with pytest.raises(SystemExit, match="No whole-group split"):
        td.choose_validation({"a": 50, "b": 50})


def test_pilot_takes_the_first_segment_of_each_group_then_the_second():
    segs = {g: [{"id": f"{g}{i}", "windows": 12} for i in range(n)] for g, n in (("b", 3), ("a", 1), ("c", 2))}
    ordered = td.pilot_order(segs)
    assert [s["id"] for s in ordered] == ["a0", "b0", "c0", "b1", "c1", "b2"]
    td.mark_pilot(ordered, 40)  # whole segments: 48 windows
    assert [s["part"] for s in ordered] == ["pilot"] * 4 + ["rest"] * 2


def test_audit_finds_a_bad_segment():
    rows = [row("IMG_3655.MOV", "practice"), row("h.mov", "Homecoming - 2026"), row("n.mov", ""), row("d.mov", "x", "drop"), row("ok.mov")]
    plan = {"segments": [{"path": r["path"]} for r in rows]}
    assert len(td.audit_plan(plan, rows)) == 4


def test_output_is_refused_inside_the_repo_or_the_footage(tmp_path):
    footage = tmp_path / "footage"
    footage.mkdir()
    for bad in (footage, footage / "sub", td.REPO_DIR, td.REPO_DIR / "logs" / "x"):
        with pytest.raises(SystemExit, match="must be outside"):
            td.check_out(bad, footage)
    assert td.check_out(tmp_path / "out", footage) == (tmp_path / "out").resolve()


# --- frames ---

SEG = {"id": "seg1", "path": "a.mp4", "event": "2026 show", "group": "show", "start": 120.0, "seconds": 30.0, "windows": 3,
       "part": "pilot", "split": "train"}


def test_cut_converts_as_the_app_does_and_is_lossless_otherwise(tmp_path):
    convert = td.cut_command("ff", tmp_path / "a.mov", 120, 30, {"convert": True, "fps": 119.9, "hdr": True}, tmp_path / "o.mp4")
    text = " ".join(convert)
    assert "-ss 120.000 -t 30.000 -i" in text and "fps=30" in text and "tonemap" in text and "-crf 20" in text and "-an" in convert
    plain = td.cut_command("ff", tmp_path / "a.mp4", 0, 30, {"convert": False, "fps": 30, "hdr": False}, tmp_path / "o.mp4")
    assert "-qp 0" in " ".join(plain) and "-vf" not in plain


def fake_video(monkeypatch, cuts, duration=30.0):
    def cut(source, start, seconds, dest):
        cuts.append((source, start, seconds))
        dest.write_bytes(b"clip")
        return {"convert": True}

    def sample(path, start, end, n, width, box):
        assert (n, width, box) == (6, 896, (0, 0, 1, 1))
        return [{"timestamp": round(start + (i + 0.5) * (end - start) / n, 2), "image_data": base64.b64encode(f"{start}-{i}".encode()).decode()}
                for i in range(n)]

    monkeypatch.setattr(td, "cut_segment", cut)
    monkeypatch.setattr(vp, "get_video_duration", lambda p: duration)
    monkeypatch.setattr(vp, "compute_crop_box", lambda p, d: (0, 0, 1, 1))
    monkeypatch.setattr(vp, "sample_window_frames", sample)


def test_frames_come_from_the_apps_sampler_and_are_kept_on_a_rerun(monkeypatch, tmp_path):
    cuts = []
    fake_video(monkeypatch, cuts)
    footage, out = tmp_path / "footage", tmp_path / "out"
    index = td.prepare_segment(SEG, footage, out)
    assert cuts == [(footage / "a.mp4", 120.0, 30.0)]
    assert [(w["start"], w["end"], len(w["frames"])) for w in index["windows"]] == [(0, 10, 6), (10, 20, 6), (20, 30, 6)]
    first = index["windows"][1]["frames"][0]
    assert first["file"] == "frames/seg1/w01_f0.jpg" and (out / first["file"]).read_bytes() == b"10.0-0"
    assert not (out / "tmp" / "seg1.mp4").exists() and not footage.exists()
    assert td.prepare_segment(SEG, footage, out) == json.loads(json.dumps(index)) and len(cuts) == 1


def test_prepare_part_times_the_pilot_and_projects_the_whole(monkeypatch, tmp_path):
    fake_video(monkeypatch, [])
    rest = {**SEG, "id": "seg2", "part": "rest", "seconds": 90.0}
    entry = td.prepare_part({"segments": [SEG, rest]}, "pilot", tmp_path / "footage", tmp_path / "out", workers=1)
    assert (entry["segments"], entry["windows"], entry["footage_seconds"], entry["errors"]) == (1, 3, 30.0, [])
    assert td.read_jsonl(tmp_path / "out" / "prep.jsonl") == [entry]
    assert td.project_hours(100, 30, 120) == pytest.approx(400 / 3600)


# --- teacher ---

GOOD = '{"seen": "a lion", "quips": [{"t": 1.0, "text": "Blue lion rears up"}]}'


@pytest.mark.parametrize("raw, problem", [
    (GOOD, None), ('{"seen": "", "quips": []}', None),
    ("```json\n" + GOOD + "\n```", "not JSON"), (GOOD[:-3], "not JSON"), ("[]", "keys"),
    ('{"quips": []}', "keys"), ('{"seen": 1, "quips": []}', "seen"), ('{"seen": "x", "quips": {}}', "list"),
    ('{"seen": "x", "quips": [], "extra": 1}', "keys"),
    ('{"seen": "x", "quips": [{"t": "1", "text": "y"}]}', "number"), ('{"seen": "x", "quips": [{"t": true, "text": "y"}]}', "number"),
    ('{"seen": "x", "quips": [{"t": NaN, "text": "y"}]}', "number"),
    ('{"seen": "x", "quips": [{"t": 1, "text": 2}]}', "string"), ('{"seen": "x", "quips": [{"t": 1}]}', "keys"),
    ('{"seen": "x", "quips": [' + ", ".join(['{"t": 1, "text": "y"}'] * 4) + "]}", "more than 3"),
])
def test_answers_are_checked_against_the_apps_schema(raw, problem):
    got = td.validate_answer(raw, llm.response_format())
    assert got is None if problem is None else problem in got


class FakeServer:
    """The OpenAI client boundary: answers from a list, keeps every request."""

    def __init__(self, replies):
        self.replies, self.requests = list(replies), []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.requests.append(kwargs)
        await asyncio.sleep(0)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=reply), finish_reason="stop")], model=eb.VLLM_MODEL,
            usage=SimpleNamespace(prompt_tokens=100, completion_tokens=20, model_dump=lambda: {"prompt_tokens": 100}))


META = {"part": "pilot", "teacher_model": eb.VLLM_MODEL, "teacher_revision": eb.VLLM_REVISION, "commit": "abc1234567",
        "prompt_hash": "5d0d5557", "quantization": "bf16", "server_version": "0.34.0", "concurrency": 4}


def serve(monkeypatch, replies):
    server = FakeServer(replies)
    spec = eb.resolve_backend("modal_vllm", "https://x.modal.run/v1")
    monkeypatch.setattr(llm, "llm_client", td.Tap(eb.RecordingClient(server, spec, [])))
    return server


def say(seen, text="Line"):
    return json.dumps({"seen": seen, "quips": [{"t": 1.0, "text": text}]})


@pytest.fixture
def prepared(monkeypatch, tmp_path):
    fake_video(monkeypatch, [])
    out = tmp_path / "out"
    td.prepare_segment(SEG, tmp_path / "footage", out)
    return out


def test_a_segment_sends_the_apps_request_in_order_with_a_fresh_context(monkeypatch, prepared):
    raw = [say("one"), say("two"), say("three")]
    server = serve(monkeypatch, raw + [say("again")] * 3)
    answer = asyncio.run(td.answer_segment(SEG, prepared, META))
    asyncio.run(td.answer_segment(SEG, prepared, META))
    assert [w["raw"] for w in answer["windows"]] == raw and all(w["ok"] for w in answer["windows"])
    texts = [r["messages"][1]["content"][0]["text"] for r in server.requests]
    assert "Earlier context" not in texts[0] and '["one"]' in texts[1] and '["one", "two"]' in texts[2]
    assert "Earlier context" not in texts[3]  # a new segment starts empty
    for r in server.requests:
        assert r["response_format"] == llm.response_format() and r["model"] == eb.VLLM_MODEL
        assert r["messages"][0]["content"] == llm.load_system_prompt("hype")
        assert r["extra_body"] == {"chat_template_kwargs": {"enable_thinking": False}} and r["temperature"] == 0.8
    sent = server.requests[0]["messages"][1]["content"][2]["image_url"]["url"]
    assert sent == "data:image/jpeg;base64," + base64.b64encode(b"0.0-0").decode()


def test_concurrent_segments_keep_their_own_exchanges(monkeypatch, tmp_path):
    fake_video(monkeypatch, [])
    segs = [{**SEG, "id": f"s{i}", "path": f"{i}.mp4"} for i in range(4)]
    for s in segs:
        td.prepare_segment(s, tmp_path / "footage", tmp_path / "out")
    server = serve(monkeypatch, [say(f"r{i}") for i in range(12)])
    state = asyncio.run(td.run_segments(segs, tmp_path / "out", META, 4, 0.0, 0.0, now=lambda: 1.0))
    assert state["windows"] == 12 and state["stopped_because"] is None and len(server.requests) == 12
    seen = []
    for s in segs:
        for w in td.read_json(tmp_path / "out" / "answers" / f"{s['id']}.json")["windows"]:
            assert w["ok"] and w["messages"][1]["content"][2]["image_url"]["url"].startswith(f"frames/{s['id']}/w{w['index']:02d}_f0")
            seen.append(w["raw"])
    assert sorted(seen) == sorted(say(f"r{i}") for i in range(12))


def test_a_failed_window_is_recorded_and_the_segment_goes_on(monkeypatch, prepared):
    four = json.dumps({"seen": "x", "quips": [{"t": i, "text": "y"} for i in range(4)]})  # parses, but breaks the schema
    serve(monkeypatch, ["no json", "still none", four, say("ok")])
    answer = asyncio.run(td.answer_segment(SEG, prepared, META))
    assert [w["ok"] for w in answer["windows"]] == [False, False, True]
    assert "unusable answer" in answer["windows"][0]["error"] and answer["windows"][0]["rejected"] == ["no json"]
    assert "more than 3" in answer["windows"][1]["error"]


class Transport(Exception):
    status_code = 503


def test_lost_segments_are_not_stored_and_three_stop_the_run(monkeypatch, tmp_path):
    fake_video(monkeypatch, [])
    segs = [{**SEG, "id": f"s{i}"} for i in range(5)]
    for s in segs:
        td.prepare_segment(s, tmp_path / "footage", tmp_path / "out")
    server = serve(monkeypatch, [Transport("down")] * 20)
    state = asyncio.run(td.run_segments(segs, tmp_path / "out", META, 1, 0.0, 0.0, now=lambda: 1.0))
    assert len(state["lost"]) == 3 and "transport" in state["stopped_because"] and len(server.requests) == 6  # one retry each
    assert not (tmp_path / "out" / "answers").exists()


# --- cost ---

def test_gpu_cost_runs_from_the_first_request_to_the_stop():
    session = {"first_request": 1000.0, "last_reply": 2000.0, "stopped": 2010.0}
    assert td.session_gpu_seconds(session) == 1010.0
    assert td.session_gpu_seconds({"first_request": 1000.0, "last_reply": 2000.0}) == 1120.0  # idle window, no stop recorded
    assert td.gpu_cost(1000) == {"0.001261": 1.261, "0.001386": 1.386}
    assert td.spent_usd([session, session]) == pytest.approx(2020 * 0.001386)


def test_the_ten_dollar_stop():
    assert td.projected_usd(1.0, 1000, 500, 2.0) == pytest.approx(1.0 + 2000 * 0.001386)
    assert not td.over_limit(10.0) and td.over_limit(10.01)


def test_a_run_stops_when_the_projection_passes_the_limit(monkeypatch, tmp_path):
    fake_video(monkeypatch, [])
    segs = [{**SEG, "id": f"s{i}"} for i in range(4)]
    for s in segs:
        td.prepare_segment(s, tmp_path / "footage", tmp_path / "out")
    server = serve(monkeypatch, [say("x")] * 12)
    ticks = iter([0.0, 1500.0, 1500.0])  # 500 s a window: 12 windows project to 6000 s, $8.32, over with $2 spent
    state = asyncio.run(td.run_segments(segs, tmp_path / "out", META, 1, 2.0, 0.0, now=lambda: next(ticks)))
    assert "$10" in state["stopped_because"] and len(server.requests) == 3


def test_run_part_refuses_a_projection_over_the_limit_before_any_request(monkeypatch, prepared):
    td.append_jsonl(prepared / "sessions.jsonl", {"first_request": 0.0, "last_reply": 0.0, "stopped": 7300.0})  # $10.12
    monkeypatch.setattr(eb.ArmRun, "start", lambda self: pytest.fail("the server was woken"))
    with pytest.raises(SystemExit, match="over \\$10"):
        td.run_part({"segments": [SEG]}, "pilot", prepared, "https://x.modal.run/v1", 4)


def test_run_part_stops_the_app_even_when_the_server_never_starts(monkeypatch, prepared):
    monkeypatch.setenv("MODAL_LLAMA_API_KEY", FAKE_KEY)
    stopped = []
    monkeypatch.setattr(td, "stop_modal_app", lambda: stopped.append(1) or True)

    def fail(self):
        raise SystemExit("not ready")

    monkeypatch.setattr(eb.ArmRun, "start", fail)
    with pytest.raises(SystemExit, match="not ready"):
        td.run_part({"segments": [SEG]}, "pilot", prepared, "https://x.modal.run/v1", 4)
    (session,) = td.read_jsonl(prepared / "sessions.jsonl")
    assert stopped == [1] and session["stopped"] >= session["first_request"] and FAKE_KEY not in json.dumps(session)


def test_stop_modal_app_names_the_app_and_reports_failure():
    calls = []

    def run(command, **kw):
        calls.append(command)
        return SimpleNamespace(returncode=len(calls) - 1, stderr=b"no such app")

    assert td.stop_modal_app(run) is True and td.stop_modal_app(run) is False
    assert calls[0][1:] == ["-m", "modal", "app", "stop", "maneframe-vllm", "--yes"]


def answer_file(out, seg, oks):
    windows = [{"index": i, "start": 0.0, "end": 10.0, "ok": ok, "raw": GOOD, "messages": [], "finish_reason": "stop",
                **({} if ok else {"error": "bad"})} for i, ok in enumerate(oks)]
    td.write_json(out / "answers" / f"{seg['id']}.json", {**META, "segment": seg["id"], "windows": windows})


def test_the_rest_waits_for_prep_time_and_a_good_pilot(tmp_path):
    plan = {"segments": [SEG, {**SEG, "id": "seg2", "part": "rest", "seconds": 18000.0}]}
    assert "not been timed" in td.gate_rest(plan, tmp_path)
    td.append_jsonl(tmp_path / "prep.jsonl", {"part": "pilot", "wall_seconds": 60.0, "footage_seconds": 30.0, "projected_hours_total": 10.0})
    assert "over 6 h" in td.gate_rest(plan, tmp_path)
    (tmp_path / "prep.jsonl").unlink()
    td.append_jsonl(tmp_path / "prep.jsonl", {"part": "pilot", "wall_seconds": 6.0, "footage_seconds": 30.0, "projected_hours_total": 1.0})
    assert "0 of 1" in td.gate_rest(plan, tmp_path)
    answer_file(tmp_path, SEG, [True] * 8 + [False])
    assert "under 90%" in td.gate_rest(plan, tmp_path)
    answer_file(tmp_path, SEG, [True] * 9 + [False])
    assert td.gate_rest(plan, tmp_path) is None


# --- dataset ---

def test_dataset_lines_hold_the_request_the_raw_answer_and_the_metadata(monkeypatch, prepared):
    raw = '{ "seen":"a lion",  "quips":[] }'  # odd spacing must survive
    server = serve(monkeypatch, [raw, "no json", "still none", say("ok")])
    asyncio.run(td.answer_segment(SEG, prepared, META))
    facts = td.write_dataset({"segments": [SEG]}, prepared)
    rows = td.read_jsonl(prepared / "dataset.jsonl")
    assert (facts["examples"], facts["failed"], facts["train"], facts["validation"], facts["frames"]) == (2, 1, 2, 0, 18)
    assert [r["metadata"]["window"] for r in rows] == [0, 2]
    system, user, assistant = rows[0]["messages"]
    assert system == {"role": "system", "content": llm.load_system_prompt("hype")}
    assert assistant == {"role": "assistant", "content": raw}
    sent = server.requests[0]["messages"][1]["content"]
    assert user["role"] == "user" and [p for p in user["content"] if p["type"] == "text"] == [p for p in sent if p["type"] == "text"]
    images = [p["image_url"]["url"] for p in user["content"] if p["type"] == "image_url"]
    assert images == [f"frames/seg1/w00_f{i}.jpg" for i in range(6)] and all((prepared / u).is_file() for u in images)
    assert rows[0]["metadata"] == {
        "file": "a.mp4", "event": "2026 show", "group": "show", "segment": "seg1", "segment_start": 120.0, "window": 0,
        "window_start": 0.0, "window_end": 10.0, "split": "train", "part": "pilot", "teacher_model": eb.VLLM_MODEL,
        "teacher_revision": eb.VLLM_REVISION, "prompt_hash": "5d0d5557", "commit": "abc1234567", "attempts": 1}
    (failed,) = td.read_jsonl(prepared / "failed.jsonl")
    assert failed["metadata"]["window"] == 1 and "unusable answer" in failed["error"] and failed["raw"] == "still none"
    assert "base64" not in (prepared / "dataset.jsonl").read_text(encoding="utf-8")


def test_relative_messages_need_one_file_per_image():
    message = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:x"}}]}]
    assert td.relative_messages(message, ["a.jpg"])[0]["content"][0]["image_url"]["url"] == "a.jpg"
    with pytest.raises(ValueError):
        td.relative_messages(message, ["a.jpg", "b.jpg"])
