"""The eval script's backend choice (scripts/eval_backends.py). Only boundaries are faked: HTTP (httpx.MockTransport
under the real openai SDK), the app's client in the default-path test, and git."""
import csv
import json
import logging
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import httpx
import numpy as np
import pytest
from openai import AsyncOpenAI

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import eval_backends as eb  # noqa: E402
import eval_commentary as ev  # noqa: E402

from app.config import Settings, settings  # noqa: E402
from app.services import llm  # noqa: E402

REPLY = json.dumps({"seen": "a lion", "quips": [{"t": 1.0, "text": "Blue lion rears up"}, {"t": 7.0, "text": "Still up"}]})
APP_BODY = {"chat_template_kwargs": {"enable_thinking": False}}
GGUF = r"C:\AI\models\Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf"
FAKE_KEY = "test-key-not-real"
REAL_GIT_COMMIT = eb.git_commit


@pytest.fixture(autouse=True)
def fixed_settings(monkeypatch, tmp_path):
    """backend/.env and the shell may not change what these tests expect; no arm state leaks between tests."""
    for name, value in {
        "LLM_BASE_URL": "http://127.0.0.1:8080/v1", "LLM_API_KEY": "local-key", "LLM_MODEL": "local",
        "LLM_TEMPERATURE": 0.8, "LLM_MAX_TOKENS": 500, "LLM_ENABLE_THINKING": False, "LLM_JSON_SCHEMA": True,
        "FRAMES_PER_WINDOW": 6, "FRAME_WIDTH": 896, "WINDOW_SECONDS": 10.0, "MAX_QUIPS_PER_WINDOW": 3,
    }.items():
        monkeypatch.setattr(settings, name, value)
    for name in ("OPENROUTER_API_KEY", "MODAL_LLAMA_API_KEY", "MODAL_LLAMA_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(eb.read_env, "__defaults__", (tmp_path / "no.env",))
    monkeypatch.setattr(eb, "git_commit", lambda *a: "abc1234567")
    monkeypatch.setattr(ev, "ARM", None)
    monkeypatch.setattr(ev, "STATS_LOG", [])
    monkeypatch.setattr(llm, "llm_client", llm.llm_client)  # restored after a test installs a wrapper
    logger = logging.getLogger("maneframe.llm")
    handlers, level = list(logger.handlers), logger.level
    yield
    logger.handlers[:] = handlers  # main() adds a usage handler and sets the level
    logger.setLevel(level)


@pytest.fixture
def clip(tmp_path):
    path = tmp_path / "clips" / "tiny.avi"
    path.parent.mkdir()
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 5.0, (160, 90))
    for i in range(60):  # 12 s: two windows
        frame = np.full((90, 160, 3), 30, np.uint8)
        cv2.rectangle(frame, (10 + i, 20), (40 + i, 70), (255, 255, 255), -1)
        writer.write(frame)
    writer.release()
    return path


class FakeAppClient:
    """Stands where the app's client stands and keeps every request exactly as it was sent."""

    def __init__(self):
        self.requests = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    async def _create(self, **kwargs):
        self.requests.append(kwargs)
        message = SimpleNamespace(content=REPLY)
        return SimpleNamespace(choices=[SimpleNamespace(message=message, finish_reason="stop")], usage=None, model="local")


def run_main(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["eval_commentary.py", *map(str, args)])
    return ev.main()


def outputs(out_dir):
    (path,) = out_dir.glob("*.csv")
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        header = reader.fieldnames
    return header, rows, json.loads(path.with_suffix(".stats.json").read_text(encoding="utf-8"))


def completion(provider="ProviderX", cost=0.00042, model="qwen/qwen3.6-35b-a3b-0000"):
    return {
        "id": "gen-1", "object": "chat.completion", "created": 1, "model": model, "provider": provider,
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": REPLY}}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120, "cost": cost,
                  "cost_details": {"upstream_inference_cost": 0.0004}},
    }


def mock_sdk(monkeypatch, handler):
    """The real AsyncOpenAI, with its HTTP transport replaced."""
    def build(**kwargs):
        return AsyncOpenAI(**kwargs, http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    monkeypatch.setattr(llm, "AsyncOpenAI", build)


def mock_get(monkeypatch, handler):
    """The httpx client ArmRun.start() builds for /health and /v1/models, with its transport replaced."""
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))


def model_list(model=GGUF):
    return httpx.Response(200, json={"object": "list", "data": [{"id": model, "object": "model"}]})


# --- the default path -------------------------------------------------------------------------------------------------

def test_default_run_uses_the_app_client_request_and_output_unchanged(monkeypatch, clip, tmp_path):
    fake = FakeAppClient()
    monkeypatch.setattr(llm, "llm_client", fake)
    monkeypatch.setattr(eb, "git_commit", lambda *a: pytest.fail("a plain run must not look at git"))
    monkeypatch.setattr(httpx, "Client", lambda **kw: pytest.fail("a plain run must not probe the server"))
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out") == 0
    assert llm.llm_client is fake and ev.ARM is None
    assert len(fake.requests) == 2
    for request in fake.requests:
        assert set(request) == {"model", "messages", "temperature", "max_tokens", "extra_body", "response_format"}
        assert (request["model"], request["temperature"], request["max_tokens"]) == ("local", 0.8, 500)
        assert request["extra_body"] == APP_BODY and request["response_format"] == llm.response_format()
        assert request["messages"][0] == {"role": "system", "content": llm.load_system_prompt("hype")}
    header, rows, stats = outputs(tmp_path / "out")
    assert header == ev.FIELDS and rows
    assert set(stats) == {"frames_per_window", "frame_width", "facts", "rotate_terms", "seconds_per_window", "windows", "calls"}


def test_local_arm_sends_the_same_requests_and_labels_every_line(monkeypatch, clip, tmp_path):
    plain, armed = FakeAppClient(), FakeAppClient()
    monkeypatch.setattr(llm, "llm_client", plain)
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "plain") == 0
    monkeypatch.setattr(llm, "llm_client", armed)
    mock_get(monkeypatch, lambda request: model_list())
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "arm", "--arm", "base_local") == 0
    assert armed.requests == plain.requests
    header, rows, stats = outputs(tmp_path / "arm")
    assert header == ev.FIELDS + eb.ARM_FIELDS
    for row in rows:
        assert [row[f] for f in eb.ARM_FIELDS] == [
            "base_local", "local", "Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf", "llama-server, this PC", "UD-Q3_K_XL", "abc1234567"]
    arm = stats["arm"]
    assert arm["complete"] is True and len(arm["calls"]) == 2 and arm["calls_without_schema"] == 0 and "cost" not in arm
    seconds = [w["seconds"] for w in stats["windows"]]
    assert (arm["window_seconds_min"], arm["window_seconds_max"]) == (min(seconds), max(seconds))


@pytest.mark.parametrize("model", [r"C:\AI\models\Qwen3.5-9B-Q4_K_M.gguf", "/models/Qwen3.6-35B-A3B-Q4_K_M.gguf"])
def test_local_arm_refuses_another_model_and_writes_nothing(monkeypatch, clip, tmp_path, model):
    fake = FakeAppClient()
    monkeypatch.setattr(llm, "llm_client", fake)
    mock_get(monkeypatch, lambda request: model_list(model))
    with pytest.raises(SystemExit, match="needs that model"):
        run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "base_local")
    assert fake.requests == [] and not (tmp_path / "out").exists()


def test_local_arm_without_a_server_stops_before_any_call(monkeypatch, clip, tmp_path):
    def refuse(request):
        raise httpx.ConnectError("refused")

    fake = FakeAppClient()
    monkeypatch.setattr(llm, "llm_client", fake)
    mock_get(monkeypatch, refuse)
    with pytest.raises(SystemExit, match="No model list"):
        run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "base_local")
    assert fake.requests == []


@pytest.mark.parametrize("extra", [
    ["--backend", "openrouter"], ["--backend", "modal"], ["--model", "other"], ["--base-url", "http://x/v1"],
    ["--extra-body", "{}"], ["--api-key-env", "X"],
])
def test_backend_options_need_an_arm_name(monkeypatch, clip, tmp_path, extra, capsys):
    original = llm.llm_client
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", *extra) == 2
    assert "--arm" in capsys.readouterr().err and llm.llm_client is original and not (tmp_path / "out").exists()


# --- OpenRouter -------------------------------------------------------------------------------------------------------

def test_openrouter_request_body_routing_and_recorded_fields(monkeypatch, clip, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)
    seen = []
    replies = iter([completion("ProviderA", 0.001), completion("ProviderB", 0.002)])

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=next(replies))

    mock_sdk(monkeypatch, handler)
    monkeypatch.setattr(httpx, "Client", lambda **kw: pytest.fail("openrouter needs no server probe"))
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "or_fp8", "--backend", "openrouter") == 0

    assert len(seen) == 2
    for request, frames in zip(seen, (6, 2)):  # the second window is 2 s long
        assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
        body = json.loads(request.content)
        assert body["model"] == "qwen/qwen3.6-35b-a3b"
        assert body["provider"] == {  # D25
            "quantizations": ["fp8"], "allow_fallbacks": False, "data_collection": "deny", "require_parameters": True}
        assert body["reasoning"] == {"enabled": False} and body["usage"] == {"include": True}
        assert "chat_template_kwargs" not in body
        assert body["response_format"]["json_schema"]["name"] == "commentary"
        assert (body["temperature"], body["max_tokens"]) == (0.8, 500)
        images = [p for p in body["messages"][1]["content"] if p["type"] == "image_url"]
        assert len(images) == frames and images[0]["image_url"]["url"].startswith("data:image/jpeg;base64,")
        assert body["messages"][0]["content"] == llm.load_system_prompt("hype")

    header, rows, stats = outputs(tmp_path / "out")
    assert header == ev.FIELDS + eb.ARM_FIELDS
    assert {r["provider"] for r in rows if r["window"] == "1"} == {"ProviderA"}
    assert {r["provider"] for r in rows if r["window"] == "2"} == {"ProviderB"}
    assert {(r["arm"], r["backend"], r["model_id"], r["quantization"], r["commit"]) for r in rows} == {
        ("or_fp8", "openrouter", "qwen/qwen3.6-35b-a3b-0000", "fp8", "abc1234567")}
    arm = stats["arm"]
    first = arm["calls"][0]
    assert first["provider"] == "ProviderA" and first["model"] == "qwen/qwen3.6-35b-a3b-0000" and first["ok"] is True
    assert first["usage"]["prompt_tokens"] == 100 and first["cost"] == 0.001
    assert first["cost_details"] == {"upstream_inference_cost": 0.0004} and first["latency_s"] >= 0 and first["schema_sent"]
    assert arm["cost"] == {"total_usd": 0.003, "calls_with_cost": 2, "calls_without_cost": 0, "failed_calls": 0}
    assert arm["providers"] == ["ProviderA", "ProviderB"]
    written = "".join(p.read_text(encoding="utf-8-sig") for p in (tmp_path / "out").iterdir())
    assert FAKE_KEY not in written


@pytest.mark.parametrize("status", [401, 402, 404])
def test_fatal_status_stops_the_arm_and_keeps_the_record(monkeypatch, clip, tmp_path, status):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(status, json={"error": {"message": "no", "code": status}})

    mock_sdk(monkeypatch, handler)
    with pytest.raises(Exception) as err:
        run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "or_bf16", "--backend", "openrouter")
    assert getattr(err.value, "status_code", None) == status
    assert len(seen) <= 2  # one window (and its one retry), never the rest of the run
    _, rows, stats = outputs(tmp_path / "out")
    assert rows == [] and stats["arm"]["complete"] is False
    assert stats["arm"]["calls"][0]["status"] == status and stats["arm"]["calls"][0]["ok"] is False


def test_schema_rejected_with_400_is_recorded(monkeypatch, clip, tmp_path, capsys):
    monkeypatch.setenv("OPENROUTER_API_KEY", FAKE_KEY)

    def handler(request):
        if "response_format" in json.loads(request.content):
            return httpx.Response(400, json={"error": {"message": "no schema"}})
        return httpx.Response(200, json=completion())

    mock_sdk(monkeypatch, handler)
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "or", "--backend", "openrouter") == 0
    _, _, stats = outputs(tmp_path / "out")
    assert stats["arm"]["calls_without_schema"] == 2 and stats["arm"]["cost"]["failed_calls"] == 2
    assert "without the JSON schema" in capsys.readouterr().out


def test_missing_openrouter_key_sends_nothing(monkeypatch, clip, tmp_path):
    mock_sdk(monkeypatch, lambda request: pytest.fail("nothing may be sent without a key"))
    with pytest.raises(SystemExit, match="OPENROUTER_API_KEY is not set"):
        run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "or", "--backend", "openrouter")


def test_overrides_come_from_the_script_and_the_quantization_follows_the_routing():
    routing = {"quantizations": ["bf16"], "allow_fallbacks": False, "data_collection": "deny", "require_parameters": True}
    spec = eb.resolve_backend("openrouter", model="qwen/other", api_key_env="MY_KEY", extra_body={"provider": routing, "seed": 3})
    assert (spec.model, spec.api_key_env, spec.extra_body["provider"], spec.extra_body["seed"]) == ("qwen/other", "MY_KEY", routing, 3)
    run = eb.ArmRun("a", spec, "c")
    run.start()
    assert run.quantization == "bf16"
    assert eb.OPENROUTER_ROUTING["quantizations"] == ["fp8"]  # the default is untouched


@pytest.mark.parametrize("routing", [
    {"quantizations": ["fp8"], "allow_fallbacks": True, "data_collection": "deny", "require_parameters": True},
    {"quantizations": ["fp8"], "allow_fallbacks": False, "data_collection": "allow", "require_parameters": True},
    {"quantizations": [], "allow_fallbacks": False, "data_collection": "deny", "require_parameters": True},
    {"quantizations": ["fp8"], "allow_fallbacks": False, "require_parameters": True},
    {"quantizations": ["fp8"], "allow_fallbacks": False, "data_collection": "deny"},
    {"quantizations": ["fp8"], "allow_fallbacks": False, "data_collection": "deny", "require_parameters": False},
    {"quantizations": ["fp8"], "allow_fallbacks": False, "data_collection": "deny", "require_parameters": "yes"},
])
def test_openrouter_routing_may_not_be_loosened(routing):
    with pytest.raises(ValueError, match="D24"):
        eb.resolve_backend("openrouter", extra_body={"provider": routing})


def test_api_cost_counts_missing_costs_instead_of_guessing():
    calls = [{"ok": True, "cost": 0.5}, {"ok": True, "cost": None}, {"ok": False}]
    assert eb.api_cost(calls) == {"total_usd": 0.5, "calls_with_cost": 1, "calls_without_cost": 1, "failed_calls": 1}
    assert eb.api_cost([{"ok": True, "cost": None}])["total_usd"] is None


# --- keys and settings ------------------------------------------------------------------------------------------------

def test_key_is_read_from_the_environment_first_then_the_env_file(monkeypatch, tmp_path):
    env_file = tmp_path / "backend.env"
    env_file.write_text("OPENROUTER_API_KEY=from-file\n", encoding="utf-8")
    assert eb.read_env("OPENROUTER_API_KEY", env_file) == "from-file"
    monkeypatch.setenv("OPENROUTER_API_KEY", "from-shell")
    assert eb.read_env("OPENROUTER_API_KEY", env_file) == "from-shell"
    assert eb.read_env("MODAL_LLAMA_API_KEY", env_file) is None


def test_app_settings_ignore_the_eval_only_keys_and_still_reject_others(tmp_path):
    env_file = tmp_path / "a.env"
    env_file.write_text(
        "LLM_MODEL=m\nOPENROUTER_API_KEY=x\nMODAL_LLAMA_API_KEY=y\nMODAL_LLAMA_BASE_URL=https://z/v1\n", encoding="utf-8")
    loaded = Settings(_env_file=env_file)
    assert not any(hasattr(loaded, name) for name in ("OPENROUTER_API_KEY", "MODAL_LLAMA_API_KEY", "MODAL_LLAMA_BASE_URL"))
    env_file.write_text("NOT_A_SETTING=1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not_a_setting"):
        Settings(_env_file=env_file)


# --- Modal ------------------------------------------------------------------------------------------------------------

class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_cold_start_is_timed_from_the_first_health_request_to_ready():
    answers = iter([httpx.ConnectError("starting"), 503, 200])
    urls = []

    def handler(request):
        urls.append((str(request.url), request.headers.get("authorization")))
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return httpx.Response(answer)

    clock = Clock()
    http = httpx.Client(transport=httpx.MockTransport(handler))
    assert eb.wait_ready("https://w.modal.run/v1", "k", http, poll=5, clock=clock, sleep=clock.sleep) == 10
    assert urls == [("https://w.modal.run/health", "Bearer k")] * 3


@pytest.mark.parametrize("status,waited", [(503, 30), (401, 0)])
def test_waiting_gives_up(status, waited):
    clock = Clock()
    http = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(status)))
    with pytest.raises(SystemExit, match=f"after {waited} s"):
        eb.wait_ready("https://w/v1", None, http, timeout=30, poll=10, clock=clock, sleep=clock.sleep)


def test_modal_cost_arithmetic():
    cost = eb.modal_cost(0.0002, cold_start=100.0, run=500.0, window_seconds=[20.0, 30.0, 40.0, 10.0])
    assert cost["gpu_seconds"] == 600.0 and cost["window_seconds_total"] == 100.0 and cost["windows"] == 4
    assert cost["cold_start_usd"] == pytest.approx(0.02) and cost["run_usd"] == pytest.approx(0.1)
    assert cost["total_usd"] == pytest.approx(0.12) and cost["usd_per_window"] == pytest.approx(0.005)
    assert eb.modal_cost(0.0002, 1.0, 1.0, [])["usd_per_window"] is None


@pytest.mark.parametrize("rate", [None, 0.0, -1.0])
def test_modal_needs_a_price(rate):
    spec = eb.resolve_backend("modal", base_url="https://w/v1", env=lambda name: None)
    with pytest.raises(ValueError, match="--l4-usd-per-second"):
        eb.ArmRun("m", spec, "c", rate)


def test_modal_base_url_comes_from_the_argument_or_the_env_name():
    assert eb.resolve_backend("modal", env={"MODAL_LLAMA_BASE_URL": "https://e/v1/"}.get).base_url == "https://e/v1"
    spec = eb.resolve_backend("modal", base_url="https://a/v1", env=lambda name: pytest.fail("not needed"))
    assert (spec.base_url, spec.api_key_env, spec.extra_body, spec.drop_body_keys) == ("https://a/v1", "MODAL_LLAMA_API_KEY", {}, ())
    with pytest.raises(ValueError, match="--base-url"):
        eb.resolve_backend("modal", env=lambda name: None)
    with pytest.raises(ValueError, match="/v1"):
        eb.resolve_backend("modal", base_url="https://a", env=lambda name: None)


def test_modal_arm_run_records_cold_start_cost_and_columns(monkeypatch, clip, tmp_path):
    monkeypatch.setenv("MODAL_LLAMA_API_KEY", FAKE_KEY)
    bodies, probes = [], []

    def chat(request):
        assert str(request.url) == "https://w.modal.run/v1/chat/completions"
        assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=completion(provider=None, cost=None, model=GGUF))

    def get(request):
        probes.append(request.url.path)
        return httpx.Response(200) if request.url.path == "/health" else model_list("/models/Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf")

    mock_sdk(monkeypatch, chat)
    mock_get(monkeypatch, get)
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "modal_l4", "--backend", "modal",
                    "--base-url", "https://w.modal.run/v1", "--l4-usd-per-second", "0.0002", "--rate-date", "2026-12-01") == 0
    assert probes == ["/health", "/v1/models"]
    assert bodies[0]["model"] == "local" and bodies[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "provider" not in bodies[0]
    _, rows, stats = outputs(tmp_path / "out")
    assert {(r["backend"], r["model_id"], r["provider"], r["quantization"]) for r in rows} == {
        ("modal", "Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf", "Modal L4, llama-server", "UD-Q3_K_XL")}
    cost = stats["arm"]["cost"]
    assert cost["usd_per_gpu_second"] == 0.0002 and cost["rate_date"] == "2026-12-01" and cost["windows"] == 2
    assert cost["gpu_seconds"] == pytest.approx(cost["cold_start_seconds"] + cost["run_seconds"], abs=0.15)
    assert cost["cold_start_seconds"] >= 0 and cost["total_usd"] >= 0


# --- full precision on Modal (vLLM, D26) ------------------------------------------------------------------------------

VLLM_URL = "https://v.modal.run/v1"
SNAPSHOT = f"/weights/Qwen3.6-35B-A3B/{eb.VLLM_REVISION}"


def vllm_models(model=eb.VLLM_MODEL, root=SNAPSHOT, length=8192):
    return httpx.Response(200, json={"object": "list", "data": [{"id": model, "root": root, "max_model_len": length}]})


def vllm_gets(probes, models=None):
    def get(request):
        probes.append((request.url.path, request.headers.get("authorization")))
        if request.url.path == "/health":
            return httpx.Response(200)
        if request.url.path == "/version":
            return httpx.Response(200, json={"version": "0.34.0"})
        return models or vllm_models()

    return get


def vllm_args(clip, out, *more):
    return ["--clip", clip, "--out-dir", out, "--arm", "modal_bf16", "--backend", "modal_vllm", "--base-url", VLLM_URL,
            "--gpu-usd-per-second", "0.001261", *more]


def test_vllm_arm_sends_the_app_request_and_records_bf16_revision_and_cost(monkeypatch, clip, tmp_path):
    monkeypatch.setenv("MODAL_LLAMA_API_KEY", FAKE_KEY)
    monkeypatch.setenv("MODAL_LLAMA_BASE_URL", "https://llama.modal.run/v1")  # the other deployment: not used here
    app = FakeAppClient()
    monkeypatch.setattr(llm, "llm_client", app)
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "plain") == 0
    bodies, probes = [], []

    def chat(request):
        assert str(request.url) == VLLM_URL + "/chat/completions"
        assert request.headers["authorization"] == f"Bearer {FAKE_KEY}"
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=completion(provider=None, cost=None, model=eb.VLLM_MODEL))

    mock_sdk(monkeypatch, chat)
    mock_get(monkeypatch, vllm_gets(probes))
    assert run_main(monkeypatch, *vllm_args(clip, tmp_path / "out", "--rate-date", "2026-12-01")) == 0

    assert len(bodies) == len(app.requests) == 2
    for body, plain in zip(bodies, app.requests):  # the app's own request; only the served model's name differs
        sent = {k: v for k, v in plain.items() if k != "extra_body"}
        sent.update(plain["extra_body"], model=eb.VLLM_MODEL)
        assert body == sent
        assert body["chat_template_kwargs"] == {"enable_thinking": False} and body["response_format"] == llm.response_format()
    assert [p for p, _ in probes] == ["/health", "/v1/models", "/version"]
    assert {a for _, a in probes} == {f"Bearer {FAKE_KEY}"}
    _, rows, stats = outputs(tmp_path / "out")
    assert {tuple(r[f] for f in eb.ARM_FIELDS) for r in rows} == {
        ("modal_bf16", "modal_vllm", "Qwen/Qwen3.6-35B-A3B", "Modal H200, vLLM", "bf16@345d467b11", "abc1234567")}
    arm = stats["arm"]
    assert arm["revision"] == "345d467b117d1fd5eda9b879a5988de9ae5f47a7" and arm["server"]["server_version"] == "0.34.0"
    assert arm["server"]["root"] == SNAPSHOT and arm["server"]["max_model_len"] == 8192
    cost = arm["cost"]
    assert cost["usd_per_gpu_second"] == 0.001261 and cost["rate_date"] == "2026-12-01" and cost["windows"] == 2
    assert cost["total_usd"] == pytest.approx((cost["cold_start_seconds"] + cost["run_seconds"]) * 0.001261, abs=2e-4)
    assert FAKE_KEY not in "".join(p.read_text(encoding="utf-8-sig") for p in (tmp_path / "out").iterdir())


@pytest.mark.parametrize("models,message", [
    (dict(model="Qwen/Qwen3.6-27B"), "needs that model"),
    (dict(root="/weights/Qwen3.6-35B-A3B/main"), "not revision"),
    (dict(root=None), "not revision"),
    (dict(length=16384), "not 8192"),
])
def test_vllm_arm_refuses_another_server_before_any_call(monkeypatch, clip, tmp_path, models, message):
    monkeypatch.setenv("MODAL_LLAMA_API_KEY", FAKE_KEY)
    mock_sdk(monkeypatch, lambda request: pytest.fail("nothing may be sent to the wrong server"))
    mock_get(monkeypatch, vllm_gets([], vllm_models(**models)))
    with pytest.raises(SystemExit, match=message):
        run_main(monkeypatch, *vllm_args(clip, tmp_path / "out"))
    assert not (tmp_path / "out").exists()


def test_vllm_arm_never_sends_a_request_without_the_schema(monkeypatch, clip, tmp_path):
    monkeypatch.setenv("MODAL_LLAMA_API_KEY", FAKE_KEY)
    bodies = []

    def chat(request):
        bodies.append(json.loads(request.content))
        return httpx.Response(400, json={"error": {"message": "bad request"}})

    mock_sdk(monkeypatch, chat)
    mock_get(monkeypatch, vllm_gets([]))
    assert run_main(monkeypatch, *vllm_args(clip, tmp_path / "out")) == 0
    assert bodies and all("response_format" in body for body in bodies)
    _, rows, stats = outputs(tmp_path / "out")
    arm = stats["arm"]
    assert rows == [] and len(arm["failed_windows"]) == 2 and arm["calls_without_schema"] == 0
    assert any(c.get("status") == 400 for c in arm["calls"])
    assert any("without the JSON schema" in c.get("error", "") for c in arm["calls"])


def test_vllm_backend_defaults_and_requirements():
    spec = eb.resolve_backend("modal_vllm", base_url=VLLM_URL + "/", env=lambda name: pytest.fail("not needed"))
    assert (spec.base_url, spec.model, spec.api_key_env, spec.extra_body, spec.drop_body_keys, spec.require_schema) == (
        VLLM_URL, "Qwen/Qwen3.6-35B-A3B", "MODAL_LLAMA_API_KEY", {}, (), True)
    with pytest.raises(ValueError, match="--base-url"):
        eb.resolve_backend("modal_vllm", env={"MODAL_LLAMA_BASE_URL": "https://llama/v1"}.get)
    with pytest.raises(ValueError, match="--gpu-usd-per-second"):
        eb.ArmRun("v", spec, "c")
    assert eb.resolve_backend("modal_vllm", dry_run=True).base_url == "<vLLM endpoint>/v1"
    assert not eb.resolve_backend("modal", base_url="https://a/v1").require_schema


def test_gpu_price_is_refused_for_backends_without_a_gpu_bill(monkeypatch, clip, tmp_path, capsys):
    for flag in ("--gpu-usd-per-second", "--l4-usd-per-second"):
        assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "a", flag, "0.1") == 2
        assert "modal_vllm" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


# --- dry run ----------------------------------------------------------------------------------------------------------

def block_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a dry run must not touch the network")

    connect = socket.socket.connect

    def loopback_only(sock, address):  # asyncio on Windows connects a socket pair to itself
        if address[0] not in ("127.0.0.1", "::1"):
            refuse()
        return connect(sock, address)

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(httpx.Client, "send", refuse)
    monkeypatch.setattr(httpx.AsyncClient, "send", refuse)


def test_eval_dry_run_prints_the_request_without_network_key_or_files(monkeypatch, clip, tmp_path, capsys):
    block_network(monkeypatch)
    original = llm.llm_client
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--backend", "openrouter", "--dry-run") == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["send_to"] == "https://openrouter.ai/api/v1/chat/completions" and plan["api_key_env"] == "OPENROUTER_API_KEY"
    (row,) = plan["clips"]
    assert (row["clip"], row["windows"], row["frames_per_run"], row["frames_all_runs"]) == ("tiny.avi", 2, 8, 16)
    width, height = map(int, row["frame_size"].split("x"))
    assert 0 < width <= 896 and 0 < width * height <= 896 * 896 * 9 // 16  # the app's frame budget
    assert plan["total_requests_without_retries"] == 4 and plan["total_frames_without_retries"] == 16
    request = plan["sample_request"]
    assert request["extra_body"]["provider"] == eb.OPENROUTER_ROUTING and request["model"] == "qwen/qwen3.6-35b-a3b"
    assert "base64," not in json.dumps(request)
    assert llm.llm_client is original and not (tmp_path / "out").exists()


def test_commit_marks_a_dirty_tree(monkeypatch, tmp_path):
    status = {"text": ""}

    def fake_run(args, **kwargs):
        return SimpleNamespace(stdout="deadbeef01\n" if "rev-parse" in args else status["text"])

    monkeypatch.setattr(eb.subprocess, "run", fake_run)
    assert REAL_GIT_COMMIT(tmp_path) == "deadbeef01"
    status["text"] = " M backend/app/config.py\n"
    assert REAL_GIT_COMMIT(tmp_path) == "deadbeef01+dirty"


def test_quantization_of_gguf_names():
    assert eb.quantization_of("Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf") == "UD-Q3_K_XL"
    assert eb.quantization_of("Qwen3.5-9B-Q4_K_M.gguf") == "Q4_K_M"
    assert eb.quantization_of("local") == "unknown"
