"""The vLLM script (scripts/cloud/modal_vllm.py), with the Modal SDK faked or absent and the Hugging Face download faked.
Nothing is deployed, downloaded or sent."""
import asyncio
import importlib.util
import json
import sys
from types import SimpleNamespace

import pytest

from test_eval_backends import FAKE_KEY, SCRIPTS, block_network, clip, eb, fixed_settings  # noqa: F401  (fixtures)

REVISION = "345d467b117d1fd5eda9b879a5988de9ae5f47a7"


def load_script(monkeypatch, fake_modal):
    monkeypatch.setitem(sys.modules, "modal", fake_modal)  # None makes `import modal` raise ImportError
    spec = importlib.util.spec_from_file_location("modal_vllm_under_test", SCRIPTS / "cloud" / "modal_vllm.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeModal:
    """Records what the script asks the Modal SDK for."""

    def __init__(self):
        self.images, self.functions, self.volumes, self.web, self.concurrency = [], {}, [], [], []
        outer = self

        class Image:
            def __init__(self, steps):
                self.steps = steps
                outer.images.append(self)

            @staticmethod
            def from_registry(tag, **kw):
                return Image([("from_registry", (tag,), kw)])

            @staticmethod
            def debian_slim(**kw):
                return Image([("debian_slim", (), kw)])

            def __getattr__(self, step):
                def call(*args, **kw):
                    self.steps.append((step, args, kw))
                    return self

                return call

        class App:
            def __init__(self, name):
                self.name = name

            def function(self, **kw):
                def register(f):
                    outer.functions[f.__name__] = kw
                    return f

                return register

        def volume(name, **kw):
            outer.volumes.append((name, kw))
            return f"volume:{name}"

        self.Image, self.App = Image, App
        self.Volume = SimpleNamespace(from_name=volume)
        self.Secret = SimpleNamespace(from_name=lambda name: f"secret:{name}")

    def concurrent(self, **kw):
        self.concurrency.append(kw)
        return lambda f: f

    def web_server(self, port, **kw):
        self.web.append((port, kw))
        return lambda f: f


def test_server_runs_on_one_h200_with_the_key_secret_and_the_weights_volume(monkeypatch):
    fake = FakeModal()
    module = load_script(monkeypatch, fake)
    serve = fake.functions["serve"]
    assert serve["gpu"] == "H200" and serve["max_containers"] == 1 and serve["scaledown_window"] == 120
    assert serve["secrets"] == ["secret:maneframe-llama-key"] and serve["volumes"] == {"/weights": "volume:maneframe-vllm-weights"}
    assert fake.web == [(8000, {"startup_timeout": 1800})]
    assert fake.concurrency == [{"max_inputs": 8}]  # the one container takes several requests at once (teacher_data.py)
    assert fake.volumes == [("maneframe-vllm-weights", {"create_if_missing": True})]  # not the GGUF volume
    assert ("uv_pip_install", ("vllm==0.34.0",), {}) in serve["image"].steps


def test_download_is_a_cpu_function_without_a_gpu_or_secret(monkeypatch):
    fake = FakeModal()
    load_script(monkeypatch, fake)
    download = fake.functions["download"]
    assert "gpu" not in download and "secrets" not in download and download["max_containers"] == 1
    assert download["volumes"] == {"/weights": "volume:maneframe-vllm-weights"}
    assert download["image"] is not fake.functions["serve"]["image"]


def test_server_command_pins_model_revision_precision_and_length(monkeypatch):
    module = load_script(monkeypatch, FakeModal())
    command = module.server_command()
    value = lambda flag: command[command.index(flag) + 1]  # noqa: E731
    assert command[:3] == ["vllm", "serve", f"/weights/Qwen3.6-35B-A3B/{REVISION}"]
    assert value("--served-model-name") == "Qwen/Qwen3.6-35B-A3B" and value("--dtype") == "bfloat16"
    assert value("--max-model-len") == "8192" and json.loads(value("--limit-mm-per-prompt")) == {"image": 6, "video": 0}
    assert value("--middleware") == "modal_vllm.RequireKey"
    assert not any("quant" in part or "api-key" in part or "language-model-only" in part for part in command)
    # the eval checks for the same model, revision and length
    assert (module.MODEL_ID, module.REVISION, module.MAX_MODEL_LEN) == (eb.VLLM_MODEL, eb.VLLM_REVISION, eb.VLLM_CTX)
    spec = module.deploy_spec()
    assert (spec["gpu"], spec["dtype"], spec["revision"], spec["max_containers"]) == ("H200", "bfloat16", REVISION, 1)


def test_server_needs_the_key_and_a_finished_download(monkeypatch):
    module = load_script(monkeypatch, FakeModal())
    started = []
    monkeypatch.setattr(module.subprocess, "Popen", lambda cmd, env: started.append((cmd, env)))
    monkeypatch.delenv("LLAMA_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="LLAMA_API_KEY"):
        module.start_server()
    monkeypatch.setenv("LLAMA_API_KEY", FAKE_KEY)
    monkeypatch.setattr(module.os.path, "exists", lambda p: False)
    with pytest.raises(RuntimeError, match="download"):
        module.start_server()
    monkeypatch.setattr(module.os.path, "exists", lambda p: True)
    module.start_server()
    ((command, env),) = started
    assert command == module.server_command() and FAKE_KEY not in " ".join(command)
    assert env["VLLM_API_KEY"] == FAKE_KEY and env["HF_HUB_OFFLINE"] == "1" and env["PYTHONPATH"].split(":")[0] == "/root"


def ask(middleware, path="/v1/chat/completions", key=None, kind="http"):
    """(what reached the app, what the middleware sent) for one request."""
    reached, sent = [], []

    async def app(scope, receive, send):
        reached.append(scope.get("path"))

    async def send(message):
        sent.append(message)

    headers = [(b"authorization", key.encode())] if key else []
    asyncio.run(middleware(app)({"type": kind, "path": path, "headers": headers}, None, send))
    return reached, sent


@pytest.mark.parametrize("path", ["/v1/chat/completions", "/v1/models", "/invocations", "/tokenize", "/pooling", "/version",
                                  "/metrics", "/", "/health/../invocations", "/healthx"])
def test_every_path_but_health_needs_the_key(monkeypatch, path):
    module = load_script(monkeypatch, FakeModal())
    guard = lambda app: module.RequireKey(app, key=FAKE_KEY)  # noqa: E731
    for wrong in (None, "Bearer nope", FAKE_KEY, f"Basic {FAKE_KEY}"):
        reached, sent = ask(guard, path, wrong)
        assert reached == [] and sent[0]["status"] == 401
    assert ask(guard, path, f"Bearer {FAKE_KEY}") == ([path], [])


def test_health_and_startup_are_open_and_a_missing_key_refuses_everything(monkeypatch):
    module = load_script(monkeypatch, FakeModal())
    guard = lambda app: module.RequireKey(app, key=FAKE_KEY)  # noqa: E731
    assert ask(guard, "/health") == (["/health"], [])
    assert ask(guard, None, kind="lifespan")[1] == []
    reached, sent = ask(guard, "/v1/realtime", kind="websocket")
    assert reached == [] and sent == [{"type": "websocket.close", "code": 1008}]
    monkeypatch.delenv("VLLM_API_KEY", raising=False)
    reached, sent = ask(module.RequireKey, key="Bearer ")
    assert reached == [] and sent[0]["status"] == 401
    monkeypatch.setenv("VLLM_API_KEY", FAKE_KEY)  # how the server process gets it
    assert ask(module.RequireKey, "/v1/models", f"Bearer {FAKE_KEY}")[0] == ["/v1/models"]


def fake_download(shards, missing=()):
    calls = []

    def download(repo_id, revision, local_dir):
        from pathlib import Path

        calls.append((repo_id, revision, local_dir))
        root = Path(local_dir)
        root.mkdir(parents=True, exist_ok=True)
        weight_map = {f"w{i}": name for i, name in enumerate(shards)}
        (root / "model.safetensors.index.json").write_text(json.dumps({"weight_map": weight_map}), encoding="utf-8")
        for name in shards:
            if name not in missing:
                (root / name).write_bytes(b"1234")

    return download, calls


def test_download_fetches_the_pinned_revision_once(monkeypatch, tmp_path):
    module = load_script(monkeypatch, FakeModal())
    download, calls = fake_download(["a.safetensors", "b.safetensors"])
    ticks = iter([10.0, 70.0])
    folder = str(tmp_path / "model")
    info = module.fetch_weights(download, folder, clock=lambda: next(ticks))
    assert calls == [("Qwen/Qwen3.6-35B-A3B", REVISION, folder)]
    assert info == {"model": "Qwen/Qwen3.6-35B-A3B", "revision": REVISION, "shards": 2, "shard_bytes": 8, "seconds": 60.0}
    assert module.fetch_weights(download, folder) == {**info, "already_present": True} and len(calls) == 1


def test_incomplete_download_leaves_no_marker(monkeypatch, tmp_path):
    module = load_script(monkeypatch, FakeModal())
    download, _ = fake_download(["a.safetensors", "b.safetensors"], missing=("b.safetensors",))
    with pytest.raises(RuntimeError, match="b.safetensors"):
        module.fetch_weights(download, str(tmp_path / "model"))
    assert not (tmp_path / "model" / module.MARKER).exists()


def test_dry_run_works_without_the_sdk_and_without_network(monkeypatch, clip, tmp_path, capsys):
    module = load_script(monkeypatch, None)
    assert module.modal is None and not hasattr(module, "app")
    block_network(monkeypatch)
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **k: pytest.fail("a dry run starts nothing"))
    clips = tmp_path / "clips.txt"
    clips.write_text(f"{clip}\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["modal_vllm.py", "--dry-run", "--clips", str(clips)])
    assert module.main() == 0
    out = capsys.readouterr().out
    assert "WOULD DEPLOY" in out and '"gpu": "H200"' in out and REVISION in out
    sent = json.loads(out.split("WOULD SEND (nothing is sent by this command)\n")[1])
    assert sent["backend"] == "modal_vllm" and sent["sample_request"]["model"] == "Qwen/Qwen3.6-35B-A3B"
    assert sent["total_frames_without_retries"] == 16


def test_script_without_dry_run_deploys_nothing(monkeypatch, capsys):
    module = load_script(monkeypatch, None)
    monkeypatch.setattr(sys, "argv", ["modal_vllm.py"])
    assert module.main() == 2 and "Nothing was deployed" in capsys.readouterr().out
