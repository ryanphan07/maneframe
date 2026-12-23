"""Frames carry their real time in the video, also when the frame rate changes partway (phones lower it in dim light).

The clips' brightness encodes time: mean gray g of a decoded frame is shown at t = (g - 4.66) / 11.64."""
import base64
import subprocess

import cv2
import numpy as np
import pytest

from app.services import export as export_module
from app.services import framing
from app.services import video_processor as vp

needs_ffmpeg = pytest.mark.skipif(not export_module.ffmpeg_available(), reason="no ffmpeg binary available")

W, H = 160, 96
# Frames kept from a 30 fps source (`n` is the source frame number): the rate changes at 10 s.
UNEVEN = {
    "30to15": "if(lt(t,10),1,not(mod(n,2)))",
    "30to10": "if(lt(t,10),1,not(mod(n,3)))",
    "15to30": "if(lt(t,10),not(mod(n,2)),1)",
}
BRIGHTNESS = "geq=lum='20+10*T':cb=128:cr=128"


def make_clip(path, picture, select=None):
    """20 s of `picture` (a geq filter); `select` drops frames and leaves the others at their own times."""
    filters = f"format=yuv420p,{picture}" + (f",select='{select}'" if select else "")
    subprocess.run(
        [export_module.resolve_ffmpeg(), "-hide_banner", "-loglevel", "error", "-y",
         "-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r=30:d=20", "-vf", filters,
         *(("-fps_mode", "vfr") if select else ()), "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return str(path)


@pytest.fixture(scope="module")
def clips(tmp_path_factory):
    root = tmp_path_factory.mktemp("frame_times")
    made = {name: make_clip(root / f"{name}.mp4", BRIGHTNESS, select) for name, select in UNEVEN.items()}
    made["constant"] = make_clip(root / "constant.mp4", BRIGHTNESS)
    # H.264 with B-frames in an AVI: OpenCV reports every frame two frames late and the last ones at 0
    made["avi"] = make_clip(root / "constant.avi", BRIGHTNESS)
    return made


def decode(frame):
    return cv2.imdecode(np.frombuffer(base64.b64decode(frame["image_data"]), np.uint8), cv2.IMREAD_GRAYSCALE)


@needs_ffmpeg
@pytest.mark.parametrize("name", [*UNEVEN, "constant", "avi"])
def test_every_sampled_frame_is_from_the_time_on_its_label(clips, name):
    frames = [f for window in ((0.0, 10.0), (10.0, 20.0)) for f in vp.sample_window_frames(clips[name], *window, 6, W)]
    assert len(frames) == 12
    for f in frames:
        assert (decode(f).mean() - 4.66) / 11.64 == pytest.approx(f["timestamp"], abs=0.25)


@needs_ffmpeg
@pytest.mark.parametrize("name", ["constant", "avi"])
def test_constant_rate_clip_gives_the_frame_a_seek_lands_on(clips, name):
    start, end = 0.0, 2.26  # the last sample is halfway between two frames, and float rounding puts it just below
    cap = cv2.VideoCapture(clips[name])
    expected = []
    for i in range(3):
        cap.set(cv2.CAP_PROP_POS_MSEC, (start + (end - start) * (i + 0.5) / 3) * 1000)
        ok, frame = cap.read()
        assert ok
        frame = cv2.resize(frame, vp._frame_size(W, H, W), interpolation=cv2.INTER_AREA)
        expected.append(cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
    cap.release()
    frames = vp.sample_window_frames(clips[name], start, end, 3, W)
    assert [base64.b64decode(f["image_data"]) for f in frames] == expected


class UntimedCap:
    """A capture that reports time 0 for every frame; frame i is flat gray i."""
    FPS, TOTAL = 10.0, 200

    def __init__(self):
        self.position, self.current = 0, -1

    def isOpened(self):
        return True

    def get(self, prop):
        return {cv2.CAP_PROP_FPS: self.FPS, cv2.CAP_PROP_POS_FRAMES: self.position}.get(prop, 0)

    def set(self, prop, value):
        self.position = int(value) if prop == cv2.CAP_PROP_POS_FRAMES else int(value / 1000 * self.FPS + 0.5)
        return True

    def grab(self):
        if self.position >= self.TOTAL:
            return False
        self.current, self.position = self.position, self.position + 1
        return True

    def retrieve(self):
        return True, np.full((48, 64, 3), self.current, np.uint8)

    def release(self):
        pass


@pytest.mark.parametrize("window", [(0.0, 6.0), (7.0, 13.0)])
def test_capture_without_frame_times_is_counted_in_frames(monkeypatch, window):
    monkeypatch.setattr(vp.cv2, "VideoCapture", lambda path: UntimedCap())
    frames = vp.sample_window_frames("x.mp4", *window, 6, 64)
    wanted = [int((window[0] + i + 0.5) * UntimedCap.FPS + 0.5) for i in range(6)]
    assert [decode(f).mean() for f in frames] == pytest.approx(wanted, abs=1.5)


def test_times_that_stop_advancing_are_counted_from_there():
    grabbed = vp._grab_from(UntimedCap(), 0.0, UntimedCap.FPS)  # time 0 is believable for frame 0 only
    assert [next(grabbed) for _ in range(3)] == [(0, 0.0), (1, 0.1), (2, 0.2)]


@needs_ffmpeg
def test_motion_track_puts_a_change_in_the_right_segment_of_an_uneven_clip(tmp_path):
    # A bright block left of the middle until 14 s, then right of it, hopping between two places so that it moves.
    block = "between(Y,30,70)*between(X-30*floor(mod(T*3.3,2))-90*gte(T,14),10,28)"
    clip = make_clip(tmp_path / "block.mp4", f"geq=lum='20+220*{block}':cb=128:cr=128", UNEVEN["30to10"])
    centers = framing.segment_centers(vp.motion_track(clip, 20.0, seg_sec=2.0))
    assert len(centers) == 10
    assert all(c < 0.4 for c in centers[:7]) and all(c > 0.6 for c in centers[7:]), centers
    part = framing.segment_centers(vp.motion_track(clip, 20.0, start=12.0, end=16.0, seg_sec=2.0))  # a trimmed export
    assert len(part) == 2 and part[0] < 0.4 and part[1] > 0.6, part
