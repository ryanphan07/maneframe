"""The keys start.ps1 reads from backend/.env must also load in the app, which rejects unknown keys."""
from app.config import Settings


def test_env_file_with_start_ps1_keys_loads(tmp_path, monkeypatch):
    monkeypatch.delenv("LLAMA_EXTRA_ARGS", raising=False)
    env_file = tmp_path / "a.env"
    env_file.write_text(
        "LLAMA_SERVER_PATH=C:/ai/llama-b13042-bin-win-vulkan-x64/llama-server.exe\n"
        "LLM_MODEL_PATH=C:/ai/models/Qwen4-35B-A3B/UD-IQ4_XS/Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf\n"
        "LLM_MMPROJ_PATH=C:/ai/models/Qwen4-35B-A3B/mmproj-F16.gguf\n"
        "LLM_CTX=8192\n"
        "LLAMA_EXTRA_ARGS=--lazy-mode on -ot per_layer_token_embd=CPU\n",
        encoding="utf-8")
    loaded = Settings(_env_file=env_file)
    assert loaded.LLAMA_EXTRA_ARGS == "--lazy-mode on -ot per_layer_token_embd=CPU"


def test_extra_args_default_to_empty(tmp_path, monkeypatch):
    monkeypatch.delenv("LLAMA_EXTRA_ARGS", raising=False)
    env_file = tmp_path / "empty.env"
    env_file.write_text("", encoding="utf-8")
    assert Settings(_env_file=env_file).LLAMA_EXTRA_ARGS == ""
