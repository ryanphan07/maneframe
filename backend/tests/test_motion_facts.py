"""Burst 5 movement facts (scripts/motion_facts.py, D36): masks, features and the fixed rule on tiny synthetic videos written
with OpenCV (a costume-colored block on a black stage), and the facts text. No real footage, no LLM."""
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import motion_facts as mf  # noqa: E402
import motion_probe as mp  # noqa: E402

W, H, FPS, SECONDS = 640, 360, 10, 5
HSV = {"blue": (130, 110, 180), "yellow": (14, 240, 220), "pink": (3, 130, 200), "navy": (120, 85, 85), "letters": (25, 220, 210)}


def bgr(name):
    return tuple(int(c) for c in cv2.cvtColor(np.uint8([[HSV[name]]]), cv2.COLOR_HSV2BGR)[0, 0])


def block(frame, color, cx, top, width=70, bottom=300):
    """A lion `width` px wide from `top` down to `bottom` (px)."""
    cv2.rectangle(frame, (int(cx - width / 2), int(top)), (int(cx + width / 2), int(bottom)), bgr(color), -1)


def video(path, draw, seconds=SECONDS):
    """Write a black clip; draw(frame, t) paints each frame, t running from 0 to 1."""
    out = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), FPS, (W, H))
    n = int(seconds * FPS)
    for i in range(n):
        frame = np.zeros((H, W, 3), np.uint8)
        draw(frame, i / (n - 1))
        out.write(frame)
    out.release()
    return str(path)


def facts_of(tmp_path, draw, box=None):
    return mf.window_features(video(tmp_path / "clip.mp4", draw), 0.0, float(SECONDS), box)


# --- features and rule on synthetic clips ---

def test_still_lion_is_seen_all_the_time_and_does_not_move(tmp_path):
    f = facts_of(tmp_path, lambda fr, t: block(fr, "yellow", 200, 200))
    y = f["yellow"]
    assert y["presence"] == 1.0
    assert abs(y["travel_net"]) < 0.01 and y["travel_path"] < 0.01 and y["top_range"] < 0.02
    assert y["top_max"] == pytest.approx(1 - 200 / H, abs=0.02)
    assert y["head_reversals"] == 0 and y["frame_diff"] < 0.02
    assert mf.rule_move(y) == "still or asleep"
    assert f["blue"]["presence"] == 0 and mf.rule_move(f["blue"]) == "off stage" and mf.rule_move(f["pink"]) == "off stage"


@pytest.mark.parametrize("lion", mf.LIONS)
def test_travel_is_signed_net_and_a_path(tmp_path, lion):
    f = facts_of(tmp_path, lambda fr, t: block(fr, lion, 450 - 300 * t, 200))[lion]
    assert f["presence"] == 1.0
    assert f["travel_net"] == pytest.approx(-300 / W * 0.8, abs=0.04)  # between the first and last second's means
    assert f["travel_path"] == pytest.approx(-f["travel_net"], abs=0.01)
    assert mf.rule_move(f) == "step or travel"


def test_rise_and_drop_compare_the_last_third_with_the_first(tmp_path):
    up = facts_of(tmp_path, lambda fr, t: block(fr, "yellow", 200, 240 - 80 * t))["yellow"]
    assert 0.1 < up["top_change"] < 80 / H and up["top_range"] == pytest.approx(80 / H, abs=0.05)
    assert mf.rule_move(up) == "rise"
    down = facts_of(tmp_path, lambda fr, t: block(fr, "yellow", 200, 160 + 80 * t))["yellow"]
    assert -80 / H < down["top_change"] < -0.1 and mf.rule_move(down) == "drop"


def test_quick_up_and_down_is_a_small_jump(tmp_path):
    def jump(fr, t):
        up = 60 if 0.45 < t < 0.57 else 0  # about 0.6 s in the air
        block(fr, "pink", 200, 200 - up, bottom=290 - up)

    f = facts_of(tmp_path, jump)["pink"]
    assert f["hop_1s"] == pytest.approx(60 / H, abs=0.04) and abs(f["top_change"]) < mf.RISE_MIN
    assert f["rise_1s"] >= f["hop_1s"] and f["drop_1s"] >= f["hop_1s"]
    assert mf.rule_move(f) == "small jump"


def test_high_top_edge_is_a_stack(tmp_path):
    f = facts_of(tmp_path, lambda fr, t: block(fr, "pink", 200, 70))["pink"]
    assert f["top_max"] > mf.STACK_TOP and mf.rule_move(f) == "stunt lift or stack"


def test_head_moving_side_to_side_over_a_still_body_is_a_shake(tmp_path):
    def shake(fr, t):
        block(fr, "yellow", 200, 230)
        block(fr, "yellow", 200 + 20 * np.sign(np.sin(2 * np.pi * 4 * t + 0.3)), 180, width=60, bottom=230)

    f = facts_of(tmp_path, shake)["yellow"]
    assert f["head_reversals"] >= mf.SHAKE_REVERSALS and f["travel_path"] < mf.TRAVEL_MIN
    assert mf.rule_move(f) == "head shake or snaps"


def test_lion_seen_too_briefly_is_off_stage(tmp_path):
    f = facts_of(tmp_path, lambda fr, t: block(fr, "blue", 200, 200) if t < 0.15 else None)["blue"]
    assert 0 < f["presence"] < mf.PRESENCE_MIN and mf.rule_move(f) == "off stage"


def test_shares_are_of_the_crop_box(tmp_path):
    f = facts_of(tmp_path, lambda fr, t: block(fr, "yellow", 100 + 100 * t, 200), box=(0.0, 0.5, 0.5, 1.0))["yellow"]
    assert f["travel_net"] == pytest.approx(100 / (W / 2) * 0.8, abs=0.04)
    assert f["top_max"] == pytest.approx(1 - (200 - 180) / 180, abs=0.03)


def test_banner_and_floor_are_not_lions(tmp_path):
    def stage(fr, t):
        cv2.rectangle(fr, (150, 30), (500, 100), bgr("navy"), -1)
        cv2.putText(fr, "BANNER", (170, 85), cv2.FONT_HERSHEY_SIMPLEX, 2, bgr("letters"), 12)
        cv2.rectangle(fr, (0, 300), (W, H), bgr("pink"), -1)  # the stage floor has the pink lion's color

    empty = facts_of(tmp_path, stage)
    assert {lion: empty[lion]["presence"] for lion in mf.LIONS} == {"blue": 0, "yellow": 0, "pink": 0}

    def with_lions(fr, t):
        stage(fr, t)
        block(fr, "blue", 200, 200)
        block(fr, "pink", 400, 220)

    full = facts_of(tmp_path, with_lions)
    assert full["blue"]["top_max"] == pytest.approx(1 - 200 / H, abs=0.02)
    assert full["pink"]["presence"] == 1.0 and full["pink"]["top_max"] == pytest.approx(1 - 220 / H, abs=0.02)


def test_unreadable_clip_is_an_error(tmp_path):
    with pytest.raises(ValueError):
        mf.window_features(str(tmp_path / "missing.mp4"), 0.0, 5.0, None)


# --- rule order, text, version ---

def values(**over):
    return {**{name: 0.0 for name in mf.FEATURES}, "presence": 1.0, "top_max": 0.5, **over}


def test_rule_order_and_options():
    everything = dict(top_max=0.9, top_change=0.3, hop_1s=0.3, travel_path=0.5, head_reversals=9.0)
    expected = ["stunt lift or stack", "rise", "small jump", "step or travel", "head shake or snaps", "still or asleep"]
    got = []
    for name in ["top_max", "top_change", "hop_1s", "travel_path", "head_reversals", None]:
        got.append(mf.rule_move(values(**everything)))
        everything.pop(name, None)
    assert got == expected
    assert mf.rule_move(values(top_change=-0.3, hop_1s=0.3)) == "drop"
    assert mf.rule_move(values(presence=0.1, top_max=0.9)) == "off stage"
    assert set(got + ["drop", "off stage"]) <= set(mp.OPTIONS)
    assert not {"bow", "prop pick-up or drop", "other", "empty"} & set(got)


def test_thresholds_count_at_their_value():
    assert mf.rule_move(values(presence=mf.PRESENCE_MIN)) == "still or asleep"
    assert mf.rule_move(values(top_max=mf.STACK_TOP)) == "stunt lift or stack"
    assert mf.rule_move(values(top_change=mf.RISE_MIN)) == "rise" and mf.rule_move(values(top_change=-mf.DROP_MIN)) == "drop"
    assert mf.rule_move(values(hop_1s=mf.HOP_MIN)) == "small jump"
    assert mf.rule_move(values(travel_path=mf.TRAVEL_MIN)) == "step or travel"
    assert mf.rule_move(values(head_reversals=float(mf.SHAKE_REVERSALS))) == "head shake or snaps"


def test_facts_text_has_a_heading_and_one_rounded_line_per_lion():
    text = mf.facts_text({
        "blue": values(travel_path=0.204, travel_net=-0.118, top_change=0.081, top_range=0.196, rise_1s=0.1, drop_1s=0.049, head_reversals=3.0),
        "yellow": values(presence=0.6, travel_net=0.02), "pink": values(presence=0.0)})
    lines = text.splitlines()
    assert lines[0] == "Movement measured by OpenCV (may be wrong):"
    assert lines[1] == ("blue: moved 20% of the width, ending 12% left; head 8% higher at the end, height range 20%, "
                        "fastest rise 10%/s, drop 5%/s; 3 side-to-side head turns")
    assert lines[2].startswith("yellow: seen 60% of the time, moved 0% of the width, ending 2% right;")
    assert lines[3] == "pink: not seen" and len(lines) == 4


def test_facts_version_follows_the_constants(monkeypatch):
    before = mf.facts_version()
    assert len(before) == 8 and mf.facts_version() == before
    monkeypatch.setattr(mf, "HOP_MIN", mf.HOP_MIN + 0.01)
    assert mf.facts_version() != before
