"""The evenly spaced probe seeks over long gaps (long videos) and grabs through short ones.

The clips are short, so the threshold is lowered with monkeypatch to reach the seek path."""
import cv2
import numpy as np
import pytest

from app.services import video_processor as vp
from test_frame_times import BRIGHTNESS, UNEVEN, make_clip, needs_ffmpeg

DURATION, FRAMES, PROBE = 20.0, 600, 30
# A bright block that hops with the frame number over a slowly brightening picture: frames differ and there is motion.
MOVING = "geq=lum='20+T+180*between(Y,30,70)*between(X-20*mod(floor(N/7),5),30,48)':cb=128:cr=128"


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    root = tmp_path_factory.mktemp("probe")
    return {
        "moving": make_clip(root / "moving.mp4", MOVING),
        "uneven": make_clip(root / "uneven.mp4", BRIGHTNESS, UNEVEN["30to10"]),
        "avi": make_clip(root / "constant.avi", BRIGHTNESS),
    }


class CountingCap:
    """A real capture that counts set, grab and read calls."""

    def __init__(self, path):
        self.cap = cv2.VideoCapture(path)
        self.sets = self.grabs = self.reads = 0

    def get(self, prop):
        return self.cap.get(prop)

    def set(self, prop, value):
        self.sets += 1
        return self.cap.set(prop, value)

    def grab(self):
        self.grabs += 1
        return self.cap.grab()

    def read(self):
        self.reads += 1
        return self.cap.read()


def probe(path):
    cap = CountingCap(path)
    try:
        return list(vp._probe_frames(cap, DURATION, PROBE)), cap
    finally:
        cap.cap.release()


@needs_ffmpeg
def test_seek_and_forward_paths_give_the_same_frames_and_box(clips, monkeypatch):
    forward, _ = probe(clips["moving"])
    box = vp.compute_crop_box(clips["moving"], DURATION)
    monkeypatch.setattr(vp, "PROBE_SEEK_GAP_FRAMES", 5)
    seeked, cap = probe(clips["moving"])
    assert cap.sets == PROBE
    assert len(forward) == len(seeked) == PROBE
    assert all(np.array_equal(a, b) for a, b in zip(forward, seeked))
    assert box is not None
    assert vp.compute_crop_box(clips["moving"], DURATION) == box


@needs_ffmpeg
def test_gaps_up_to_the_threshold_are_grabbed_through(clips):
    frames, cap = probe(clips["moving"])
    assert len(frames) == PROBE
    assert cap.sets == 0


@needs_ffmpeg
def test_seeking_grabs_far_fewer_frames_than_the_clip_has(clips, monkeypatch):
    monkeypatch.setattr(vp, "PROBE_SEEK_GAP_FRAMES", 5)
    frames, cap = probe(clips["moving"])
    assert len(frames) == PROBE
    assert cap.grabs + cap.reads < FRAMES / 4


@needs_ffmpeg
def test_clip_whose_rate_drops_still_gives_every_probe_frame(clips, monkeypatch):
    monkeypatch.setattr(vp, "PROBE_SEEK_GAP_FRAMES", 5)
    frames, cap = probe(clips["uneven"])
    assert cap.sets > 0
    assert len(frames) == PROBE


@needs_ffmpeg
def test_avi_probe_frames_are_near_their_wanted_times(clips, monkeypatch):
    monkeypatch.setattr(vp, "PROBE_SEEK_GAP_FRAMES", 5)
    frames, cap = probe(clips["avi"])
    assert cap.sets > 0 and len(frames) == PROBE
    for i, frame in enumerate(frames):  # mean gray g is shown at (g - 4.66) / 11.64 s, see test_frame_times
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        assert (gray.mean() - 4.66) / 11.64 == pytest.approx(DURATION * (i + 0.5) / PROBE, abs=0.25)


class FailingSeekCap:
    """Frame i is the number i. The read after the third seek fails."""

    def __init__(self):
        self.position = 0
        self.seeks = []
        self.broken = False

    def get(self, prop):
        return {cv2.CAP_PROP_FPS: 30.0, cv2.CAP_PROP_FRAME_COUNT: FRAMES}[prop]

    def set(self, prop, value):
        self.position = int(value)
        self.seeks.append(self.position)
        self.broken = len(self.seeks) == 3
        return True

    def grab(self):
        self.position += 1
        return self.position <= FRAMES

    def read(self):
        if self.broken:
            self.broken = False
            return False, None
        frame = self.position
        return self.grab(), frame


def test_failed_seek_is_read_forward_from_the_start_and_seeking_stops(monkeypatch):
    monkeypatch.setattr(vp, "PROBE_SEEK_GAP_FRAMES", 5)
    cap = FailingSeekCap()
    wanted = [int(DURATION * (i + 0.5) / PROBE * 30) for i in range(PROBE)]
    assert list(vp._probe_frames(cap, DURATION, PROBE)) == wanted
    assert cap.seeks == [*wanted[:3], 0]  # three seeks, the rewind, and nothing after it
