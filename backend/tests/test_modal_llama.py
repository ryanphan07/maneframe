"""The Modal script (scripts/cloud/modal_llama.py), with the Modal SDK faked or absent. Nothing is deployed or sent."""
import json
import sys
from types import SimpleNamespace

import pytest

from test_eval_backends import FAKE_KEY, SCRIPTS, block_network, clip, eb, fixed_settings  # noqa: F401  (fixtures)


def load_modal_script(monkeypatch, fake_modal):
    import importlib.util

    monkeypatch.setitem(sys.modules, "modal", fake_modal)  # None makes `import modal` raise ImportError
    spec = importlib.util.spec_from_file_location("modal_llama_under_test", SCRIPTS / "cloud" / "modal_llama.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeModal:
    """Records what the script asks the Modal SDK for."""

    def __init__(self):
        self.log = []
        outer = self

        class Image:
            @staticmethod
            def from_registry(tag, **kw):
                outer.log.append(("from_registry", tag, kw))
                return Image()

            def __getattr__(self, step):
                def call(*args):
                    outer.log.append((step, args))
                    return self

                return call

        class App:
            def __init__(self, name, image=None):
                outer.log.append(("App", name))

            def function(self, **kw):
                outer.log.append(("function", kw))
                return lambda f: f

        self.Image, self.App = Image, App
        self.Volume = SimpleNamespace(from_name=lambda name: f"volume:{name}")
        self.Secret = SimpleNamespace(from_name=lambda name: f"secret:{name}")

    def web_server(self, port, **kw):
        self.log.append(("web_server", port, kw))
        return lambda f: f


def test_modal_app_asks_for_one_l4_with_the_volume_and_secret(monkeypatch):
    fake = FakeModal()
    module = load_modal_script(monkeypatch, fake)
    calls = {entry[0]: entry for entry in fake.log}
    assert calls["App"][1] == "maneframe-llama"
    assert calls["from_registry"][1:] == (module.BASE_IMAGE, {"add_python": "3.12"})
    assert any("--branch b10679" in c for c in calls["run_commands"][1])
    (configure,) = [c for c in calls["run_commands"][1] if "-DGGML_CUDA=ON" in c]
    assert "-DCMAKE_CUDA_ARCHITECTURES=89" in configure.split()  # the L4 only
    assert calls["function"][1] == {
        "gpu": "L4", "volumes": {"/models": "volume:maneframe-models"}, "secrets": ["secret:maneframe-llama-key"],
        "timeout": 3600, "scaledown_window": 120, "max_containers": 1,
    }
    assert calls["web_server"][1:] == (8080, {"startup_timeout": 900})
    command = module.server_command()
    assert command[command.index("-m") + 1] == "/models/" + eb.LLAMA_GGUF + ".gguf"
    assert command[command.index("--mmproj") + 1] == "/models/mmproj-Qwen3.6-35B-F16.gguf"
    assert command[command.index("-c") + 1] == "8192" and "--jinja" in command


def test_modal_server_needs_a_key_and_both_files(monkeypatch):
    module = load_modal_script(monkeypatch, FakeModal())
    started = []
    monkeypatch.setattr(module.subprocess, "Popen", started.append)
    monkeypatch.delenv("LLAMA_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="LLAMA_API_KEY"):
        module.start_server()
    monkeypatch.setenv("LLAMA_API_KEY", FAKE_KEY)
    monkeypatch.setattr(module.os.path, "exists", lambda p: "mmproj" not in p)
    with pytest.raises(RuntimeError, match="mmproj"):
        module.start_server()
    monkeypatch.setattr(module.os.path, "exists", lambda p: True)
    module.start_server()
    assert started == [module.server_command()] and FAKE_KEY not in " ".join(started[0])


def test_modal_dry_run_works_without_the_sdk_and_without_network(monkeypatch, clip, tmp_path, capsys):
    module = load_modal_script(monkeypatch, None)
    assert module.modal is None and not hasattr(module, "app")
    block_network(monkeypatch)
    monkeypatch.setattr(module.subprocess, "Popen", lambda *a, **k: pytest.fail("a dry run starts nothing"))
    clips = tmp_path / "clips.txt"
    clips.write_text(f"# one\n{clip}\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["modal_llama.py", "--dry-run", "--clips", str(clips)])
    assert module.main() == 0
    out = capsys.readouterr().out
    assert "WOULD DEPLOY" in out and '"gpu": "L4"' in out and "WOULD SEND" in out
    sent = json.loads(out.split("WOULD SEND (nothing is sent by this command)\n")[1])
    assert sent["backend"] == "modal" and sent["send_to"] == "<MODAL_LLAMA_BASE_URL>/v1/chat/completions"
    assert sent["total_frames_without_retries"] == 16


def test_modal_script_without_dry_run_deploys_nothing(monkeypatch, capsys):
    module = load_modal_script(monkeypatch, None)
    monkeypatch.setattr(sys, "argv", ["modal_llama.py"])
    assert module.main() == 2 and "Nothing was deployed" in capsys.readouterr().out
