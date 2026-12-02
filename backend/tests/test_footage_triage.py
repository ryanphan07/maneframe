"""Footage triage (scripts/footage_triage.py): flags, contact sheets, a page that holds no decision, summary counts.
Clips are tiny generated files; ffprobe/ffmpeg tests skip where the tools are absent."""
import json
import re
import shutil
import sys
import wave
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import footage_triage as ft  # noqa: E402

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffprobe") and shutil.which("ffmpeg")), reason="ffprobe and ffmpeg are needed")


def video(path: Path, seconds: float, fps: int = 5, shade: int = 0):
    path.parent.mkdir(parents=True, exist_ok=True)
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), float(fps), (160, 90))
    for i in range(int(seconds * fps)):
        w.write(np.full((90, 160, 3), (shade + i * 3) % 256, np.uint8))
    w.release()


def wav(path: Path, seconds: float):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(8000)
        f.writeframes(b"\0\0" * int(8000 * seconds))


@pytest.fixture
def folder(tmp_path):
    root = tmp_path / "footage"
    video(root / "a_lion.avi", 20)
    video(root / "sub" / "Dragon_show.avi", 130, fps=1)
    video(root / "tiny.avi", 5)
    (root / "sub").mkdir(exist_ok=True)
    shutil.copyfile(root / "a_lion.avi", root / "sub" / "copy_of_a_lion.avi")  # same bytes: a duplicate
    wav(root / "music.wav", 30)
    (root / "notes.txt").write_text("not media")
    return root


def test_name_flags_use_whole_path_case_insensitive():
    assert ft.name_flags("HoCo2026/Dragon_1.mp4") == ["name:dragon", "name:hoco", "name:2026"]
    assert ft.name_flags("lion.mp4") == []


def test_file_flags_audio_only_short_and_unreadable():
    video_info = {"duration": 10.0, "video": {"codec_name": "h264"}, "audio": None}
    assert ft.file_flags(video_info, "x.mp4") == ["short"]
    assert ft.file_flags({**video_info, "duration": 15.0}, "x.mp4") == []
    assert ft.file_flags({"duration": 60.0, "video": None, "audio": {}}, "music.mp3") == ["audio_only", "name:music"]
    assert ft.file_flags({"error": "bad"}, "x.mp4") == ["unreadable"]


def test_duplicates_need_same_size_and_duration():
    rows = [{"sid": "1", "size_bytes": "100", "duration_s": "20.00"}, {"sid": "2", "size_bytes": "100", "duration_s": "20.004"},
            {"sid": "3", "size_bytes": "100", "duration_s": "21.00"}, {"sid": "4", "size_bytes": "", "duration_s": ""}]
    assert ft.duplicate_flags(rows) == {"1": "dup:2", "2": "dup:1"}


def test_tile_count_between_6_and_9():
    assert ft.tile_count(10) == 6 and ft.tile_count(119) == 6 and ft.tile_count(120) == 9


@needs_ffmpeg
def test_make_writes_one_sheet_per_video_with_flags(folder, tmp_path):
    out = tmp_path / "out"
    before = sorted(p.name for p in folder.rglob("*"))
    rows = {r["path"]: r for r in ft.make(folder, out, workers=2)}
    assert sorted(rows) == ["a_lion.avi", "music.wav", "sub/Dragon_show.avi", "sub/copy_of_a_lion.avi", "tiny.avi"]  # notes.txt ignored
    assert sorted(p.name for p in folder.rglob("*")) == before  # the footage folder is untouched
    assert rows["music.wav"]["sheet"] == "" and "audio_only" in rows["music.wav"]["flags"]
    assert "short" in rows["tiny.avi"]["flags"]
    assert "name:dragon" in rows["sub/Dragon_show.avi"]["flags"]
    assert "dup:" in rows["a_lion.avi"]["flags"] and "dup:" in rows["sub/copy_of_a_lion.avi"]["flags"]
    assert len(list((out / "sheets").glob("*.jpg"))) == 4  # every video, no sheet for audio only
    small = cv2.imread(str(out / rows["a_lion.avi"]["sheet"]))
    big = cv2.imread(str(out / rows["sub/Dragon_show.avi"]["sheet"]))
    assert small.shape[1] == ft.TILE_W * 3 and small.shape[0] == ft.TILE_H * 2  # 6 tiles
    assert big.shape[0] == ft.TILE_H * 3  # 9 tiles
    assert len(ft.read_csv(out / "inventory.csv")) == 5
    assert (out / "index.html").is_file()


@needs_ffmpeg
def test_make_resumes_without_redrawing(folder, tmp_path):
    out = tmp_path / "out"
    first = ft.make(folder, out, workers=1)
    sheet = out / first[0]["sheet"]
    stamp = sheet.stat().st_mtime_ns
    ft.make(folder, out, workers=1)
    assert sheet.stat().st_mtime_ns == stamp


def test_make_refuses_out_inside_footage_or_repo(tmp_path):
    root = tmp_path / "footage"
    root.mkdir()
    with pytest.raises(SystemExit, match="outside the footage"):
        ft.make(root, root / "out")
    with pytest.raises(SystemExit, match="outside the repo"):
        ft.make(root, ft.REPO_DIR / "triage_out")
    assert not (root / "out").exists() and not (ft.REPO_DIR / "triage_out").exists()


def test_page_holds_no_decision_until_rated():
    rows = [{"sid": "0001", "path": "a</script>.mp4", "size_bytes": "5", "duration_s": "20.00", "video_codec": "h264", "width": "160",
             "height": "90", "fps": "5", "audio_codec": "", "flags": "short", "sheet": "sheets/0001_x.jpg"}]
    page = ft.render_page(rows, r"C:\out")
    data = json.loads(re.search(r"const ROWS = (.*?), FOLDER = ", page, re.S).group(1))
    assert len(data) == 1 and "decision" not in data[0] and "keep" not in json.dumps(data)
    assert "</script>.mp4" not in page  # escaped inside the script element
    assert 'let saved = {}' in page and 'path,decision,note' in page
    assert 'STORE = "footage-triage-v2"' in page and "footage-triage-v1" not in page
    assert "get(r.path)" in page and "get(x.path)" in page and "ROWS[at].path" in page and ".sid" not in page


def test_summary_counts_and_minutes(tmp_path):
    ft.write_csv(tmp_path / "inventory.csv", ft.FIELDS, [
        {"sid": "1", "path": "a.mp4", "duration_s": "600"}, {"sid": "2", "path": "b.mp4", "duration_s": "120"},
        {"sid": "3", "path": "c.mp4", "duration_s": "60"}, {"sid": "4", "path": "d.mp4", "duration_s": "30"}])
    ft.write_csv(tmp_path / "triage.csv", ["path", "decision", "note"], [
        {"path": "a.mp4", "decision": "keep"}, {"path": "b.mp4", "decision": "drop"},
        {"path": "c.mp4", "decision": "unsure", "note": "?"}, {"path": "d.mp4", "decision": ""}])
    text = "\n".join(ft.summarize(tmp_path / "triage.csv"))
    assert "| keep | 1 | 10.0 |" in text and "| drop | 1 | 2.0 |" in text
    assert "| unsure | 1 | 1.0 |" in text and "| undecided | 1 | 0.5 |" in text
    assert "| total | 4 | 13.5 |" in text and "1 files are not decided yet" in text


def test_summary_without_inventory_says_minutes_unknown(tmp_path):
    ft.write_csv(tmp_path / "triage.csv", ["path", "decision", "note"], [{"path": "a.mp4", "decision": "keep", "note": ""}])
    text = "\n".join(ft.summarize(tmp_path / "triage.csv"))
    assert "| keep | 1 | n/a |" in text and "minutes unknown" in text
