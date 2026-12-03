"""The student training script (scripts/cloud/modal_train.py): dataset reading, rendering and label masking, length checks,
projection and spend rules, the LoRA merge keys, the deploy spec and the local driver. Only the Modal SDK, the model, the
tokenizer/processor and file I/O are faked; nothing is deployed, downloaded, sent or trained."""
import base64
import json
import sys
from types import SimpleNamespace

import pytest

from test_eval_backends import block_network, fixed_settings  # noqa: F401  (block_network is a helper, fixed_settings a fixture)
from test_modal_vllm import FakeModal, SCRIPTS

import importlib.util

END = "<|im_end|>"
ANSWER = '{"seen": "A lion.", "quips": [{"t": 1.0, "text": "Whoa!"}]}'


def load_script(monkeypatch, fake=None):
    """The script with the Modal SDK faked (or absent when fake is None)."""
    monkeypatch.setitem(sys.modules, "modal", fake)
    spec = importlib.util.spec_from_file_location("modal_train_under_test", SCRIPTS / "cloud" / "modal_train.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def mt(monkeypatch):
    return load_script(monkeypatch, FakeModal())


# --- the fixture dataset and the fake tokenizer/processor ---

def make_row(split="train", frames=6, segment="0123456789_00000", window=0, answer=ANSWER, **meta):
    content = [{"type": "text", "text": f"These frames cover {window}.0s to {window + 10}.0s of the video."}]
    for i in range(frames):
        content.append({"type": "text", "text": f"Frame at t={i}s:"})
        content.append({"type": "image_url", "image_url": {"url": f"frames/{segment}/w{window:02d}_f{i}.jpg"}})
    return {
        "messages": [
            {"role": "system", "content": "You are the announcer."},
            {"role": "user", "content": content},
            {"role": "assistant", "content": answer},
        ],
        "metadata": {"split": split, "segment": segment, "window": window, **meta},
    }


def write_dataset(tmp_path, rows):
    path = tmp_path / "dataset.jsonl"
    path.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return path


class FakeTokenizer:
    """The chat-template output of the pinned model, for our message shape: ChatML, image placeholders, a closed think block."""

    def __init__(self, broken=None):
        self.broken = broken  # how the template deviates

    def apply_chat_template(self, messages, tokenize, add_generation_prompt, enable_thinking):
        assert tokenize is False
        out = []
        for m in messages:
            if isinstance(m["content"], str):
                text = m["content"].strip()
            else:
                text = "".join("<|image_pad|>" if p["type"] == "image" else p["text"] for p in m["content"]).strip()
            if m["role"] == "assistant":
                think = "" if self.broken == "no_think_block" else "<think>\n\n</think>\n\n"
                if self.broken == "drop_answer":
                    text = ""
                out.append(f"<|im_start|>assistant\n{think}{text}{END}\n")
            else:
                out.append(f"<|im_start|>{m['role']}\n{text}{END}\n")
        prompt = "".join(out)
        if add_generation_prompt:
            prompt += "<|im_start|>assistant\n" + ("<think>\n\n</think>\n\n" if not enable_thinking else "<think>\n")
        return prompt

    def ids(self, text):
        out = []
        while text:
            special = next((s for s in ("<|im_start|>", END, "<|image_pad|>") if text.startswith(s)), None)
            out.append({"<|im_start|>": 100001, END: 100002, "<|image_pad|>": 100003}[special] if special else ord(text[0]))
            text = text[len(special) if special else 1:]
        return out

    def __call__(self, text, add_special_tokens=False):
        assert add_special_tokens is False
        return {"input_ids": self.ids(text)}


class FakeProcessor:
    """Expands each image placeholder to `per_image` tokens, as the real processor does."""

    def __init__(self, per_image=3, tokenizer=None, corrupt_tail=False):
        self.tokenizer = tokenizer or FakeTokenizer()
        self.per_image, self.corrupt_tail = per_image, corrupt_tail
        self.seen_images = []

    def __call__(self, text, images, return_tensors):
        assert return_tensors == "pt"
        self.seen_images = list(images)
        ids = []
        for t in self.tokenizer.ids(text[0]):
            ids += [100003] * self.per_image if t == 100003 else [t]
        if self.corrupt_tail:
            ids[-2] += 1
        n = len(images)
        return {"input_ids": [ids], "attention_mask": [[1] * len(ids)], "pixel_values": object(), "image_grid_thw": [[1, 2, 2]] * n}


# --- reading the dataset ---

def test_read_dataset_splits_and_accepts_rows_with_fewer_frames(mt, tmp_path):
    rows = [make_row("train"), make_row("validation", frames=4, window=1), make_row("train", frames=2, window=2)]
    got = mt.read_dataset(write_dataset(tmp_path, rows))
    assert got == rows
    assert mt.split_rows(got, "train") == [0, 2] and mt.split_rows(got, "validation") == [1]
    assert [len(mt.image_paths(r)) for r in got] == [6, 4, 2]
    assert mt.image_paths(got[0])[0] == "frames/0123456789_00000/w00_f0.jpg"


@pytest.mark.parametrize("change, message", [
    (lambda r: r["metadata"].update(split="test"), "split"),
    (lambda r: r["messages"][1]["content"].__delitem__(slice(1, None)), "no images"),
    (lambda r: r["messages"][1]["content"][2]["image_url"].update(url="C:/frames/0123456789_00000/w00_f0.jpg"), "relative"),
    (lambda r: r["messages"][1]["content"][2]["image_url"].update(url="frames/../uploads/w00_f0.jpg"), "relative"),
    (lambda r: r["messages"][1]["content"][2]["image_url"].update(url="frames/0123456789_00000/clip.mp4"), "relative"),
    (lambda r: r["messages"].pop(0), "roles"),
    (lambda r: r["messages"][2].update(content=""), "non-empty"),
])
def test_a_row_that_is_not_as_the_app_sent_it_stops_the_run(mt, tmp_path, change, message):
    row = make_row()
    change(row)
    with pytest.raises(mt.DatasetError, match=message):
        mt.read_dataset(write_dataset(tmp_path, [make_row(), row]))


def test_an_empty_dataset_stops_the_run(mt, tmp_path):
    (tmp_path / "dataset.jsonl").write_text("\n", encoding="utf-8")
    with pytest.raises(mt.DatasetError, match="empty"):
        mt.read_dataset(tmp_path / "dataset.jsonl")


# --- rendering and label masking ---

def test_the_training_text_is_the_inference_prompt_then_the_raw_answer_and_end_of_turn(mt):
    row = make_row(answer='{"seen": "Lions “here”", "quips": []}')
    prompt, target = mt.render(FakeTokenizer(), row)
    assert prompt.endswith("<|im_start|>assistant\n<think>\n\n</think>\n\n")
    assert prompt.count("<|image_pad|>") == 6 and "<|im_start|>system\nYou are the announcer." in prompt
    assert target == '{"seen": "Lions “here”", "quips": []}' + END
    assert mt.boundary_holds(FakeTokenizer(), prompt, target)


@pytest.mark.parametrize("broken", ["no_think_block", "drop_answer"])
def test_a_template_that_renders_something_else_is_refused(mt, broken):
    with pytest.raises(mt.RenderError):
        mt.render(FakeTokenizer(broken), make_row())


def test_labels_mask_everything_before_the_answer(mt):
    processor = FakeProcessor(per_image=5)
    images = ["img"] * 4
    row = make_row(frames=4)
    out = mt.encode_example(processor, row, images, max_len=10_000)
    target = mt.token_ids(processor.tokenizer, ANSWER + END)
    labels = out["labels"]
    assert labels[-len(target):] == target and set(labels[:-len(target)]) == {mt.IGNORE_INDEX}
    assert out["answer_tokens"] == len(target) and out["tokens"] == len(labels)
    assert processor.seen_images == images
    assert out["tokens"] == len(out["inputs"]["input_ids"][0])


def test_nothing_is_truncated(mt):
    row = make_row()
    processor = FakeProcessor()
    total = mt.encode_example(processor, row, ["i"] * 6, 10_000)["tokens"]
    with pytest.raises(mt.DatasetError, match="nothing is truncated"):
        mt.encode_example(processor, row, ["i"] * 6, total - 1)
    assert mt.encode_example(processor, row, ["i"] * 6, total)["tokens"] == total
    with pytest.raises(mt.DatasetError, match="over the maximum"):
        mt.check_lengths([100, 200], 150)
    mt.check_lengths([100, 150], 150)
    assert mt.max_length([100, 250]) == 250 + mt.LENGTH_MARGIN


def test_an_example_whose_last_tokens_are_not_the_answer_is_refused(mt):
    with pytest.raises(mt.RenderError, match="answer"):
        mt.encode_example(FakeProcessor(corrupt_tail=True), make_row(), ["i"] * 6, 10_000)


# --- schedule ---

def test_each_epoch_uses_every_training_row_once_in_its_own_order(mt):
    steps = mt.training_batches(37, epochs=2, batch=16, seed=67)
    assert len(steps) == 2 * 3 and [len(s) for s in steps[:3]] == [16, 16, 5]
    first, second = [i for s in steps[:3] for i in s], [i for s in steps[3:] for i in s]
    assert sorted(first) == sorted(second) == list(range(37)) and first != second
    assert mt.training_batches(37, 2, 16, 67) == steps and mt.training_batches(37, 2, 16, 68) != steps


def test_the_learning_rate_warms_up_then_falls_to_zero(mt):
    total = 196
    warm = mt.warmup_steps(total)
    assert warm == 10  # 5%, rounded up
    rates = [mt.learning_rate(s, total) for s in range(total)]
    assert rates[0] == pytest.approx(2e-4 / warm) and max(rates) == pytest.approx(2e-4)
    assert rates.index(max(rates)) == warm - 1 and rates == sorted(rates[:warm]) + sorted(rates[warm:], reverse=True)
    assert rates[-1] < 1e-7 and mt.learning_rate(total, total) == pytest.approx(0)


def test_validation_is_measured_at_the_start_every_25_steps_and_at_the_end(mt):
    assert mt.eval_steps(196) == [0, 25, 50, 75, 100, 125, 150, 175, 196]
    assert mt.eval_steps(50) == [0, 25, 50]


# --- projection and spend ---

SMOKE = {"load_seconds": 100.0, "seconds_per_step": 20.0, "eval_seconds": 60.0}


def test_projection_adds_load_steps_and_validations(mt):
    p = mt.project_seconds(SMOKE, rows=1568, epochs=2)
    assert p["steps"] == 196 and p["evals"] == 9
    assert p["seconds"] == 100 + 196 * 20 + 9 * 60 and p["hours"] == round(p["seconds"] / 3600, 3)


@pytest.mark.parametrize("seconds_per_step, expected", [(20.0, 2), (45.0, 1), (500.0, 0)])
def test_epochs_fall_to_one_and_then_to_none_when_the_projection_passes_the_limit(mt, seconds_per_step, expected):
    smoke = {**SMOKE, "seconds_per_step": seconds_per_step}
    projections = {e: mt.project_seconds(smoke, 1568, e) for e in (1, 2)}
    assert mt.choose_epochs(projections) == expected


def test_the_spend_rule_uses_the_higher_price_and_stops_over_ten_dollars(mt):
    out = mt.check_spend(1000, 3600)
    assert out["total_usd"] == pytest.approx(4600 * 0.000747 + mt.CPU_ALLOWANCE_USD, abs=1e-3)
    with pytest.raises(mt.SpendLimit, match=r"\$10"):
        mt.check_spend(1000, 14000)
    assert mt.gpu_cost(1000) == {"at_0.000694": 0.694, "at_0.000747": 0.747}


def test_train_plan_reads_the_smoke_projection_and_the_sessions_so_far(mt):
    stats = {"projection": {"1": {"hours": 1.0, "seconds": 3600}, "2": {"hours": 2.0, "seconds": 7200}}}
    sessions = [{"gpu": True, "seconds": 200}, {"gpu": False, "seconds": 900}, {"gpu": True, "seconds": 300}]
    plan = mt.train_plan(stats, sessions)
    assert plan["epochs"] == 2 and plan["gpu_seconds_so_far"] == 500
    over = {"projection": {"1": {"hours": 2.6, "seconds": 9360}, "2": {"hours": 5.0, "seconds": 18000}}}
    assert mt.train_plan(over, [])["epochs"] == 0
    with pytest.raises(mt.SpendLimit):
        mt.train_plan({"projection": {"1": {"hours": 1.0, "seconds": 3600}, "2": {"hours": 2.0, "seconds": 7200}}}, [{"gpu": True, "seconds": 11000}])


# --- the LoRA merge keys ---

def test_lora_pairs_map_to_the_base_tensors_of_the_language_model_only(mt):
    names = [
        "base_model.model.model.language_model.layers.0.self_attn.q_proj.lora_A.weight",
        "base_model.model.model.language_model.layers.0.self_attn.q_proj.lora_B.weight",
        "base_model.model.model.language_model.layers.3.linear_attn.in_proj_qkv.lora_A.default.weight",
        "base_model.model.model.language_model.layers.3.linear_attn.in_proj_qkv.lora_B.default.weight",
    ]
    pairs = mt.lora_pairs(names)
    assert set(pairs) == {"model.language_model.layers.0.self_attn.q_proj.weight", "model.language_model.layers.3.linear_attn.in_proj_qkv.weight"}
    assert pairs["model.language_model.layers.0.self_attn.q_proj.weight"] == {"A": names[0], "B": names[1]}
    mt.check_pairs_in_base(pairs, ["model.language_model.layers.0.self_attn.q_proj.weight", "model.language_model.layers.3.linear_attn.in_proj_qkv.weight", "lm_head.weight"])
    with pytest.raises(mt.MergeError, match="not in the base"):
        mt.check_pairs_in_base(pairs, ["lm_head.weight"])
    with pytest.raises(mt.MergeError, match="outside the language model"):
        mt.lora_pairs([n.replace("language_model", "visual") for n in names[:2]])
    with pytest.raises(mt.MergeError, match="unexpected"):
        mt.lora_pairs(["base_model.model.lm_head.modules_to_save.weight"])
    with pytest.raises(mt.MergeError, match="unpaired"):
        mt.lora_pairs(names[:1])


# --- the deploy spec ---

def test_training_runs_on_one_a100_80gb_with_pinned_libraries_and_a_three_hour_timeout(monkeypatch):
    fake = FakeModal()
    module = load_script(monkeypatch, fake)
    train = fake.functions["train"]
    assert train["gpu"] == "A100-80GB" and train["timeout"] == 3 * 3600 and train["max_containers"] == 1
    assert train["volumes"] == {"/train": "volume:maneframe-train"}
    assert fake.volumes == [("maneframe-train", {"create_if_missing": True})]
    steps = train["image"].steps
    assert steps[0] == ("debian_slim", (), {"python_version": "3.12"})
    assert ("uv_pip_install", tuple(module.TRAIN_PINS), {}) in steps
    assert all("==" in p for p in module.TRAIN_PINS) and "unsloth==2026.11.13" in module.TRAIN_PINS
    spec = module.deploy_spec()
    assert spec["base"] == {"model": "Qwen/Qwen3.5-9B", "revision": "c202236235762e1c871ad0ccb60c8ee5ba337b9a"}
    assert spec["train"]["gpu"] == "A100-80GB" and spec["lora"]["vision_layers"] is False
    assert (spec["lora"]["rank"], spec["lora"]["alpha"], spec["lora"]["learning_rate"], spec["lora"]["seed"]) == (16, 16, 2e-4, 67)


def test_the_other_steps_have_no_gpu_and_conversion_builds_llama_cpp_b10679(monkeypatch):
    fake = FakeModal()
    module = load_script(monkeypatch, fake)
    for name in ("base", "env", "prepare", "convert"):
        assert "gpu" not in fake.functions[name]
    convert = fake.functions["convert"]["image"].steps
    built = [args for step, args, _ in convert if step == "run_commands"][0]
    assert any("--branch b10679" in c for c in built) and any("50f068ffffc3e0e4c9c2e4139281c6075224f429" in c for c in built)
    assert not any("llama-server" in c for c in built)  # only the quantizer is built
    assert module.deploy_spec()["convert"]["outputs"] == ["student-9b-tuned-Q4_K_M.gguf", "student-9b-base-Q4_K_M.gguf"]


# --- the local driver ---

class Recorder:
    """A subprocess.run stand-in."""

    def __init__(self, listing="[]", code=0):
        self.calls, self.listing, self.code = [], listing, code

    def __call__(self, command, **kw):
        self.calls.append(command)
        listing = self.listing if "list" in command else ""
        return SimpleNamespace(returncode=self.code, stdout=listing)


def test_only_running_apps_of_this_name_are_stopped(mt):
    listing = json.dumps([
        {"app_id": "ap-1", "description": "maneframe-train", "state": "stopped"},
        {"app_id": "ap-2", "description": "maneframe-train", "state": "ephemeral (detached)"},
        {"app_id": "ap-3", "description": "maneframe-vllm", "state": "deployed"},
    ])
    assert mt.running_app_ids(listing) == ["ap-2"]
    run = Recorder(listing)
    assert mt.stop_app(run) == ["ap-2"]
    assert run.calls[-1][-3:] == ["stop", "ap-2", "--yes"] and len(run.calls) == 2


def test_launch_always_stops_the_app_and_records_the_gpu_seconds(mt, tmp_path, monkeypatch):
    ticks = iter([1000.0, 1250.5])
    run = Recorder()
    assert mt.launch("train", tmp_path, ["--mode", "smoke"], gpu=True, run=run, clock=lambda: next(ticks)) == 0
    assert run.calls[0] == mt.modal_command("train", ["--mode", "smoke"]) and run.calls[0][2:4] == ["modal", "run"]
    assert run.calls[1][-3:] == ["app", "list", "--json"]
    record = json.loads((tmp_path / "sessions.jsonl").read_text())
    assert record["seconds"] == 250.5 and record["gpu"] is True and record["returncode"] == 0

    def boom(command, **kw):
        if "run" in command:
            raise KeyboardInterrupt
        return SimpleNamespace(returncode=0, stdout="[]")

    with pytest.raises(KeyboardInterrupt):
        mt.launch("train", tmp_path, gpu=True, run=boom, clock=iter([1.0, 2.0]).__next__)
    sessions = mt.read_sessions(tmp_path)
    assert len(sessions) == 2 and sessions[1]["returncode"] == -1 and mt.gpu_seconds(sessions) == 251.5


def test_the_full_run_and_the_conversion_are_detached_and_the_smoke_run_is_not(mt, monkeypatch, tmp_path):
    launched = []
    monkeypatch.setattr(mt, "launch", lambda step, out, args=(), gpu=False, detach=False, **k: launched.append((step, list(args), gpu, detach)) or 0)
    monkeypatch.setattr(mt, "volume_handle", lambda: SimpleNamespace(read_file=lambda path: [json.dumps(
        {"projection": {"1": {"hours": 1.0, "seconds": 3600}, "2": {"hours": 2.0, "seconds": 7200}}}).encode()]))
    assert mt.main(["smoke", "--out", str(tmp_path)]) == 0
    assert mt.main(["train", "--out", str(tmp_path)]) == 0
    assert mt.main(["convert", "--out", str(tmp_path)]) == 0
    assert launched == [("train", ["--mode", "smoke", "--epochs", "2"], True, False),
                        ("train", ["--mode", "full", "--epochs", "2"], True, True), ("convert", [], False, True)]


def test_train_starts_nothing_when_no_epoch_fits(mt, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(mt, "launch", lambda *a, **k: pytest.fail("nothing may be started"))
    monkeypatch.setattr(mt, "volume_handle", lambda: SimpleNamespace(read_file=lambda path: [json.dumps(
        {"projection": {"1": {"hours": 2.6, "seconds": 9360}, "2": {"hours": 5.0, "seconds": 18000}}}).encode()]))
    assert mt.main(["train", "--out", str(tmp_path)]) == 2 and "stopping" in capsys.readouterr().out


# --- upload ---

class FakeVolume:
    def __init__(self, marker=None):
        self.put, self.marker, self.reads = [], marker, []

    def read_file(self, path):
        self.reads.append(path)
        if self.marker is None:
            raise FileNotFoundError(path)
        yield self.marker

    def batch_upload(self, force):
        outer = self

        class Batch:
            def put_file(self, local, remote):
                outer.put.append((local, remote))

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        return Batch()


def frame_folder(tmp_path, rows):
    for row in rows:
        for part in row["messages"][1]["content"]:
            if part["type"] == "image_url":
                path = tmp_path / part["image_url"]["url"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"jpeg")
    write_dataset(tmp_path, rows)
    return tmp_path


def test_upload_sends_the_jsonl_and_the_named_frames_only(mt, tmp_path):
    folder = frame_folder(tmp_path, [make_row(), make_row("validation", frames=4, window=1)])
    (folder / "frames" / "0123456789_00000" / "extra.jpg").write_bytes(b"x")
    (folder / "clip.mp4").write_bytes(b"video")
    items = mt.upload_plan(mt.read_dataset(folder / "dataset.jsonl"), folder)
    remotes = [remote for _, remote in items]
    assert len(items) == 11 and remotes[0] == "dataset/dataset.jsonl"
    assert all(r.startswith("dataset/frames/0123456789_00000/w0") and r.endswith(".jpg") for r in remotes[1:])
    (folder / "frames" / "0123456789_00000" / "w00_f0.jpg").unlink()
    with pytest.raises(mt.DatasetError, match="missing"):
        mt.upload_plan(mt.read_dataset(folder / "dataset.jsonl"), folder)


def test_upload_runs_once(mt, tmp_path, capsys):
    folder = frame_folder(tmp_path, [make_row()])
    volume = FakeVolume()
    assert mt.upload(folder, lambda: volume) == 0
    assert len(volume.put) == 1 + 6 + 1 and volume.put[-1][1].endswith("upload_complete.json")
    done = FakeVolume(marker=b'{"files": 7}')
    assert mt.upload(folder, lambda: done) == 0 and done.put == [] and "already uploaded" in capsys.readouterr().out


# --- the local schema check ---

def test_the_check_uses_four_validation_windows_from_two_segments(mt):
    rows = [make_row("train", window=w) for w in range(3)]
    rows += [make_row("validation", segment="b_00000", window=w) for w in (1, 0, 2)]
    rows += [make_row("validation", segment="a_00000", window=0)]  # one window only: skipped
    rows += [make_row("validation", segment="c_00000", window=w) for w in (0, 1)]
    picked = [(r["metadata"]["segment"], r["metadata"]["window"]) for r in mt.pick_windows(rows)]
    assert picked == [("b_00000", 0), ("b_00000", 1), ("c_00000", 0), ("c_00000", 1)]


def test_the_check_sends_the_messages_as_the_app_does(mt, tmp_path):
    row = make_row(frames=2)
    folder = frame_folder(tmp_path, [row])
    messages = mt.request_messages(row, folder)
    assert messages[0] == row["messages"][0] and len(messages) == 2
    urls = [p["image_url"]["url"] for p in messages[1]["content"] if p["type"] == "image_url"]
    assert urls == ["data:image/jpeg;base64," + base64.b64encode(b"jpeg").decode()] * 2
    assert [p["text"] for p in messages[1]["content"] if p["type"] == "text"][1] == "Frame at t=0s:"


def test_llama_server_is_started_as_start_ps1_starts_it(mt):
    command = mt.server_command("server.exe", "m.gguf", "mm.gguf", 8077)
    start = (SCRIPTS.parent.parent / "start.ps1").read_text(encoding="utf-8")
    line = next(l for l in start.splitlines() if "$llmArgs = @(" in l)
    expected = [p.strip().strip("'") for p in line.split("@(")[1].split(")")[0].split(",")]
    substitutions = {"$model": "m.gguf", "$mmproj": "mm.gguf", "$ctx": "8192", "$llmHost": "127.0.0.1", "$llmPort": "8077"}
    assert command[1:] == [substitutions.get(p, p) for p in expected]


def test_schema_validity_is_the_prompts_own_schema(mt):
    good = json.dumps({"seen": "a", "quips": [{"t": 1, "text": "x"}]})
    assert mt.schema_valid(good)
    for bad in ["", "not json", json.dumps({"quips": []}), json.dumps({"seen": "a", "quips": []}),
                json.dumps({"seen": "a", "quips": [{"t": 1, "text": " "}]}), json.dumps({"seen": "a", "quips": [{"t": True, "text": "x"}]}),
                json.dumps({"seen": "a", "quips": [{"t": 1, "text": "x"}] * 4})]:
        assert not mt.schema_valid(bad)


def test_check_refuses_when_memory_is_low(mt, monkeypatch, capsys):
    monkeypatch.setattr(mt, "free_memory_gb", lambda: 5.0)
    monkeypatch.setattr(mt, "check_model", lambda *a, **k: pytest.fail("must not start"))
    assert mt.main(["check"]) == 2 and "close Edge" in capsys.readouterr().out


def test_check_adds_each_arm_to_the_result_file(mt, monkeypatch, tmp_path):
    monkeypatch.setattr(mt, "free_memory_gb", lambda: 9.0)
    monkeypatch.setattr(mt, "check_model", lambda arm, gguf, *a: {"summary": {"schema_valid": 4}, "gguf": gguf.name})
    for arm in ("tuned", "base"):
        assert mt.main(["check", "--arms", arm, "--out", str(tmp_path)]) == 0
    results = json.loads((tmp_path / "schema_check.json").read_text(encoding="utf-8"))
    assert {a: r["gguf"] for a, r in results.items()} == mt.GGUF_NAMES and results["base"]["free_memory_gb_at_start"] == 9.0


# --- downloads, dry run ---

def test_fetch_checks_size_and_hash_of_both_ggufs(mt, tmp_path):
    import hashlib

    data = b"GGUF-data"
    good = {"file": "x", "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    info = {"tuned": good, "base": good}

    class Volume:
        def read_file(self, path):
            assert path == "gguf/conversion.json"
            return [json.dumps(info).encode()]

    def run(command, **kw):
        dest = command[-2]
        (tmp_path / dest.split("\\")[-1].split("/")[-1]).write_bytes(data)
        return SimpleNamespace(returncode=0)

    assert mt.fetch(tmp_path, Volume(), run) == 0
    assert json.loads((tmp_path / "conversion.json").read_text()) == info
    info["base"] = {**good, "sha256": "0" * 64}
    with pytest.raises(SystemExit, match="does not match"):
        mt.fetch(tmp_path, Volume(), run)


def test_dry_run_prints_the_plan_without_the_sdk_or_network(monkeypatch, tmp_path, capsys):
    block_network(monkeypatch)
    module = load_script(monkeypatch, None)
    assert module.modal is None
    folder = frame_folder(tmp_path, [make_row(window=w) for w in range(17)] + [make_row("validation", window=20)])
    monkeypatch.setattr(module, "DATA_DIR", folder)
    monkeypatch.setattr(module.subprocess, "run", lambda *a, **k: pytest.fail("a dry run starts nothing"))
    assert module.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert '"A100-80GB"' in out and '"steps_per_epoch": 2' in out and '"train_rows": 17' in out
    assert module.main([]) == 2
