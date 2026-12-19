"""eval_commentary.py --expect-gguf: the GGUF a local arm's server must serve. Boundaries are faked as in
test_eval_backends.py (its fixtures and helpers are used here)."""
import pytest

from test_eval_backends import (  # noqa: F401 (clip and fixed_settings are fixtures)
    FakeAppClient, clip, eb, fixed_settings, llm, mock_get, model_list, outputs, run_main,
)

TUNED = "C:/Users/x/student/student-9b-tuned-Q4_K_M.gguf"
BASE = "C:/Users/x/student/student-9b-base-Q4_K_M.gguf"


@pytest.mark.parametrize("name", ["student-9b-tuned-Q4_K_M", "student-9b-tuned-Q4_K_M.gguf"])
def test_the_flag_accepts_its_file_and_records_it(monkeypatch, clip, tmp_path, name):  # noqa: F811
    fake = FakeAppClient()
    monkeypatch.setattr(llm, "llm_client", fake)
    mock_get(monkeypatch, lambda request: model_list(TUNED))
    assert run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "student_tuned", "--expect-gguf", name) == 0
    _, rows, stats = outputs(tmp_path / "out")
    assert rows and {(r["arm"], r["model_id"], r["quantization"]) for r in rows} == {
        ("student_tuned", "student-9b-tuned-Q4_K_M.gguf", "Q4_K_M")}
    assert stats["arm"]["model_id"] == "student-9b-tuned-Q4_K_M.gguf" and stats["arm"]["complete"] is True


@pytest.mark.parametrize("served,flag", [
    (BASE, ["--expect-gguf", "student-9b-tuned-Q4_K_M"]),  # the other student
    (TUNED, ["--expect-gguf", "Q4_K_M"]),  # only the whole file name counts
    (r"C:\AI\models\Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf", ["--expect-gguf", "student-9b-tuned-Q4_K_M"]),
    (TUNED, []),  # without the flag the arm still needs the 35B
    (r"C:\AI\models\Qwen3.5-9B-Q4_K_M.gguf", []),
])
def test_another_model_is_refused_and_nothing_is_written(monkeypatch, clip, tmp_path, served, flag):  # noqa: F811
    fake = FakeAppClient()
    monkeypatch.setattr(llm, "llm_client", fake)
    mock_get(monkeypatch, lambda request: model_list(served))
    with pytest.raises(SystemExit, match="needs that model"):
        run_main(monkeypatch, "--clip", clip, "--out-dir", tmp_path / "out", "--arm", "a", *flag)
    assert fake.requests == [] and not (tmp_path / "out").exists()


def test_the_flag_needs_an_arm_the_local_backend_and_a_name(monkeypatch, clip, tmp_path, capsys):  # noqa: F811
    base = ["--clip", clip, "--out-dir", tmp_path / "out", "--expect-gguf"]
    assert run_main(monkeypatch, *base, "x") == 2 and "--arm" in capsys.readouterr().err
    assert run_main(monkeypatch, *base, "x", "--arm", "a", "--backend", "openrouter") == 2
    assert "--backend local" in capsys.readouterr().err
    assert run_main(monkeypatch, *base, " ", "--arm", "a") == 2 and "GGUF name" in capsys.readouterr().err
    with pytest.raises(ValueError, match="local backend"):
        eb.ArmRun("m", eb.resolve_backend("modal_vllm", base_url="https://w/v1"), "c", 0.1, expect_gguf="x")
