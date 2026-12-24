"""motion_track reuses the background made from the frames that were already read for the same file."""
import shutil

import pytest

from app.services import video_processor as vp
from test_frame_times import make_clip, needs_ffmpeg
from test_probe_frames import DURATION, MOVING

# the same motion, turned a quarter: a clip whose boxes differ from MOVING's
OTHER = "geq=lum='20+T+180*between(X,60,100)*between(Y-12*mod(floor(N/7),5),10,28)':cb=128:cr=128"


@pytest.fixture(autouse=True)
def empty_store():
    vp._backgrounds.clear()
    yield
    vp._backgrounds.clear()


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    root = tmp_path_factory.mktemp("background")
    return {"moving": make_clip(root / "moving.mp4", MOVING), "other": make_clip(root / "other.mp4", OTHER)}


@pytest.fixture
def probes(monkeypatch):
    """The paths of the probe passes, one entry per call of _probe_frames."""
    calls = []
    real = vp._probe_frames

    def counting(cap, duration, probe):
        calls.append(probe)
        return real(cap, duration, probe)

    monkeypatch.setattr(vp, "_probe_frames", counting)
    return calls


def from_empty_store(path, **kwargs):
    vp._backgrounds.clear()
    boxes = vp.motion_track(path, DURATION, **kwargs)
    vp._backgrounds.clear()
    return boxes


@needs_ffmpeg
def test_motion_track_after_compute_crop_box_does_not_probe(clips, probes):
    expected = from_empty_store(clips["moving"])
    assert any(expected)
    vp.compute_crop_box(clips["moving"], DURATION)
    probes.clear()
    assert vp.motion_track(clips["moving"], DURATION) == expected
    assert probes == []


@needs_ffmpeg
def test_second_track_of_another_range_does_not_probe(clips, probes):
    expected = from_empty_store(clips["moving"], start=9.0, end=15.0)
    assert any(expected)
    vp.motion_track(clips["moving"], DURATION, start=0.0, end=6.0)
    probes.clear()
    assert vp.motion_track(clips["moving"], DURATION, start=9.0, end=15.0) == expected
    assert probes == []


@needs_ffmpeg
def test_replaced_file_is_read_again(clips, probes, tmp_path):
    expected = from_empty_store(clips["other"])
    path = str(tmp_path / "clip.mp4")
    shutil.copy(clips["moving"], path)
    assert vp.motion_track(path, DURATION) != expected
    shutil.copy(clips["other"], path)
    probes.clear()
    assert vp.motion_track(path, DURATION) == expected
    assert probes == [vp.TRACK_PROBE]


@needs_ffmpeg
def test_compute_crop_box_always_reads_and_gives_the_same_box(clips, probes):
    empty = vp.compute_crop_box(clips["moving"], DURATION)
    filled = vp.compute_crop_box(clips["moving"], DURATION)
    assert empty is not None and filled == empty
    assert len(probes) == 2


@needs_ffmpeg
def test_store_keeps_only_the_most_recently_used(clips, probes, tmp_path):
    paths = [str(shutil.copy(clips["moving"], tmp_path / f"{i}.mp4")) for i in range(vp.MAX_BACKGROUNDS + 1)]
    for path in paths[:-1]:
        vp.compute_crop_box(path, DURATION)
    vp.motion_track(paths[0], DURATION, end=1.5)  # used again, so the second is now the oldest
    vp.compute_crop_box(paths[-1], DURATION)
    assert len(vp._backgrounds) == vp.MAX_BACKGROUNDS
    probes.clear()
    vp.motion_track(paths[0], DURATION, end=1.5)
    assert probes == []
    vp.motion_track(paths[1], DURATION, end=1.5)
    assert probes == [vp.TRACK_PROBE]
    assert len(vp._backgrounds) == vp.MAX_BACKGROUNDS
