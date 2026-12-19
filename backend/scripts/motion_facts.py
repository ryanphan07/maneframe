"""Movement facts per lion from OpenCV, no LLM (DECISIONS D35 approach 3, D36). Eval only: never imported by backend/app.
Used by motion_probe.py: `probe --facts opencv` adds facts_text to the model's input, `facts` writes every feature and the
fixed rule's move (rule_move).

A window is sampled at SAMPLE_FPS inside the probe's crop box. Each lion is found by its costume color (HSV) as the
largest group of blobs of that color; all heights and distances are shares of the crop. The color ranges and thresholds below were
set from the dev frames before any owner label existed and are frozen (D36): a change is a new facts_version.
"""
import hashlib
import json
from typing import Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

LIONS = ("blue", "yellow", "pink")

# --- frozen constants (facts_version covers every one of them) ---
SAMPLE_FPS = 5.0  # sampled frames per second of the window
MASK_WIDTH = 640  # the crop is resized to this width before masking
HSV_RANGES = {  # costume colors as (low, high) H, S, V in OpenCV units (H 0-179); pink wraps around red
    "blue": [((123, 45, 50), (150, 200, 255))],
    "yellow": [((9, 195, 100), (19, 255, 255))],
    "pink": [((176, 85, 105), (179, 170, 255)), ((0, 85, 105), (9, 170, 255))],
}
FLOOR_ROW_SHARE = 0.35  # the first row with more than this share of its width in a lion's color is where the stage floor starts
BANNER_LETTERS = ((21, 150, 120), (30, 255, 255))  # the stage banner's letters, used to find its rows
BANNER_ROW_SHARE = 0.08  # a row with more than this share of its width in letter color crosses the banner
BANNER_BLUE_V = 100  # blue pixels in the banner's rows must be at least this bright: the banner cloth is dark navy
BLUR_PX = 5  # median blur before masking: evens out fur and film grain
CLOSE_PX = {"blue": 11, "yellow": 11, "pink": 7}  # closing kernel: joins the stripes of one costume (pink has none, and drummers stand near it)
OPEN_PX = (15, 3)  # opening kernel (width, height): removes light beams (narrower) and thin floor edges
PART_AREA = 0.0015  # smallest blob, as a share of the crop area, that can join another blob above or below it
MIN_AREA = 0.006  # smallest group of blobs, as a share of the crop area, that counts as the lion being present
TOP_PERCENTILE = 2.0  # the top edge is this percentile of the mask's rows, so a few stray pixels do not move it
HEAD_SHARE = 0.35  # the top region (the head) is this share of the lion's height
REVERSAL_SPEED = 0.06  # the head must move at least this share of the crop width per second for a reversal to count
PRESENCE_MIN = 0.25  # seen in fewer than this share of the sampled frames: off stage
STACK_TOP = 0.69  # top edge at or above this share of the crop height: a stunt lift or stack (gap in the dev heights)
RISE_MIN = 0.08  # top edge this much higher in the last third than in the first: rise (camera drift reaches 0.06)
DROP_MIN = 0.08  # the same, lower: drop
HOP_MIN = 0.10  # up and down by this much within one second (about a third of a standing lion): small jump
TRAVEL_MIN = 0.15  # sideways path, share of the crop width: step or travel (gap in the dev paths; camera drift reaches 0.10)
SHAKE_REVERSALS = 4  # this many side-to-side head reversals (two full shakes): head shake or snaps
FACTS_HEAD = "Movement measured by OpenCV (may be wrong):"  # first line of the text the probe adds


# --- frames and masks ---

def sample_frames(path: str, start: float, end: float, box: Optional[Tuple[float, float, float, float]]) -> List[np.ndarray]:
    """The window's frames at SAMPLE_FPS, cropped to `box` as the probe's frames are, resized to MASK_WIDTH."""
    cap = cv2.VideoCapture(path)
    frames: List[np.ndarray] = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) if cap.isOpened() else 0
        if not fps or fps <= 0:
            raise ValueError(f"Cannot read {path}")
        times = [start + (i + 0.5) / SAMPLE_FPS for i in range(max(1, int(round((end - start) * SAMPLE_FPS))))]
        cap.set(cv2.CAP_PROP_POS_MSEC, times[0] * 1000)
        index = int(cap.get(cv2.CAP_PROP_POS_FRAMES))
        for t in times:
            target = int(t * fps + 0.5)
            while index < target and cap.grab():
                index += 1
            ok, frame = cap.read()
            index += 1
            if not ok or frame is None:
                break
            if box:
                h, w = frame.shape[:2]
                x0, y0, x1, y1 = box
                frame = frame[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
            fh, fw = frame.shape[:2]
            frames.append(cv2.resize(frame, (MASK_WIDTH, max(1, int(fh * MASK_WIDTH / fw))), interpolation=cv2.INTER_AREA))
    finally:
        cap.release()
    return frames


def to_hsv(frame: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(cv2.medianBlur(frame, BLUR_PX), cv2.COLOR_BGR2HSV)


def banner_rows(hsv: np.ndarray) -> Tuple[int, int]:
    """(first, last + 1) row that crosses the stage banner's letters; (0, 0) when there is none."""
    letters = cv2.inRange(hsv, np.array(BANNER_LETTERS[0], np.uint8), np.array(BANNER_LETTERS[1], np.uint8))
    rows = np.flatnonzero((letters > 0).mean(axis=1) > BANNER_ROW_SHARE)
    if not len(rows):
        return 0, 0
    pad = (rows[-1] - rows[0]) // 2  # the cloth goes past the letters above and below
    return max(0, int(rows[0] - pad)), int(rows[-1] + pad + 1)


def lion_mask(hsv: np.ndarray, lion: str) -> Optional[np.ndarray]:
    """The lion in one HSV frame as a 0/255 mask: the largest group of blobs of its color that stand in one another's
    columns. None when that group is under MIN_AREA."""
    mask = np.zeros(hsv.shape[:2], np.uint8)
    for low, high in HSV_RANGES[lion]:
        mask |= cv2.inRange(hsv, np.array(low, np.uint8), np.array(high, np.uint8))
    if lion == "blue":
        top, bottom = banner_rows(hsv)
        mask[top:bottom][hsv[top:bottom, :, 2] < BANNER_BLUE_V] = 0
    floor = np.flatnonzero((mask > 0).mean(axis=1) > FLOOR_ROW_SHARE)
    if len(floor):
        mask[floor[0]:] = 0
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((CLOSE_PX[lion], CLOSE_PX[lion]), np.uint8))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((OPEN_PX[1], OPEN_PX[0]), np.uint8))
    count, labels, stats, centers = cv2.connectedComponentsWithStats(mask)
    area, left, width = stats[:, cv2.CC_STAT_AREA], stats[:, cv2.CC_STAT_LEFT], stats[:, cv2.CC_STAT_WIDTH]
    parts: List[int] = []
    for i in range(1, count):  # each blob with the ones over or under it; the biggest such group is the lion
        group = [j for j in range(1, count) if j == i or
                 (area[j] >= PART_AREA * mask.size and left[i] <= centers[j][0] <= left[i] + width[i])]
        if area[group].sum() > (area[parts].sum() if parts else 0):
            parts = group
    if not parts or area[parts].sum() < MIN_AREA * mask.size:
        return None
    return np.where(np.isin(labels, parts), 255, 0).astype(np.uint8)


# --- features ---

FEATURES = ("presence", "travel_net", "travel_path", "top_max", "top_range", "top_change", "rise_1s", "drop_1s", "hop_1s",
            "head_reversals", "frame_diff")


def _median3(values: Sequence[float]) -> List[float]:
    """3-sample running median (ends kept), against single bad masks."""
    v = list(values)
    return [v[i] if i in (0, len(v) - 1) else sorted(v[i - 1:i + 2])[1] for i in range(len(v))]


def _second_means(index: Sequence[int], values: Sequence[float]) -> List[float]:
    """Mean per second of the window, seconds without a sample left out."""
    groups: Dict[int, List[float]] = {}
    for i, v in zip(index, values):
        groups.setdefault(int(i / SAMPLE_FPS), []).append(v)
    return [sum(g) / len(g) for _, g in sorted(groups.items())]


def count_reversals(index: Sequence[int], x: Sequence[float], min_speed: float) -> int:
    """Changes of direction between moves faster than min_speed (shares of the crop width per second)."""
    count, last = 0, 0
    for k in range(1, len(x)):
        speed = (x[k] - x[k - 1]) * SAMPLE_FPS / (index[k] - index[k - 1])
        if abs(speed) < min_speed:
            continue
        direction = 1 if speed > 0 else -1
        count += last == -direction
        last = direction
    return count


def lion_features(frames: Sequence[np.ndarray], hsvs: Sequence[np.ndarray], lion: str) -> Dict[str, float]:
    """Every FEATURES value of one lion in one window. Heights count up from the crop's bottom edge (0) to its top (1);
    travel_net is positive to the right of the frame."""
    index: List[int] = []
    cx: List[float] = []
    head: List[float] = []
    top: List[float] = []
    diffs: List[float] = []
    previous: Optional[Tuple[int, np.ndarray, np.ndarray]] = None
    for i, (frame, hsv) in enumerate(zip(frames, hsvs)):
        mask = lion_mask(hsv, lion)
        if mask is None:
            continue
        h, w = mask.shape
        ys, xs = np.nonzero(mask)
        top_y, bottom_y = np.percentile(ys, TOP_PERCENTILE), ys.max()
        index.append(i)
        cx.append(float(xs.mean()) / w)
        head.append(float(xs[ys <= top_y + HEAD_SHARE * (bottom_y - top_y)].mean()) / w)
        top.append(1.0 - float(top_y) / h)
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        if previous is not None and previous[0] == i - 1:
            diffs.append(float(cv2.absdiff(gray, previous[1])[(mask | previous[2]) > 0].mean()) / 255)
        previous = (i, gray, mask)
    out = {name: 0.0 for name in FEATURES}
    if not index:
        return out
    out["presence"] = len(index) / len(frames)
    cx, top = _median3(cx), _median3(top)
    seconds = _second_means(index, cx)
    out["travel_net"] = seconds[-1] - seconds[0]
    out["travel_path"] = sum(abs(b - a) for a, b in zip(seconds, seconds[1:]))
    out["top_max"], out["top_range"] = max(top), max(top) - min(top)
    third = len(frames) / 3
    first = [t for i, t in zip(index, top) if i < third]
    last = [t for i, t in zip(index, top) if i >= 2 * third]
    if first and last:
        out["top_change"] = sum(last) / len(last) - sum(first) / len(first)
    reach = int(SAMPLE_FPS)  # samples in one second
    for a in range(len(top)):
        for b in range(a + 1, len(top)):
            if index[b] - index[a] > reach:
                break
            out["rise_1s"] = max(out["rise_1s"], top[b] - top[a])
            out["drop_1s"] = max(out["drop_1s"], top[a] - top[b])
            peak = max(top[a:b + 1])
            out["hop_1s"] = max(out["hop_1s"], min(peak - top[a], peak - top[b]))
    out["head_reversals"] = float(count_reversals(index, head, REVERSAL_SPEED))
    out["frame_diff"] = sum(diffs) / len(diffs) if diffs else 0.0
    return out


def window_features(path: str, start: float, end: float,
                    box: Optional[Tuple[float, float, float, float]]) -> Dict[str, Dict[str, float]]:
    """{lion: {feature: value}} for one window of a source clip."""
    frames = sample_frames(path, start, end, box)
    if not frames:
        raise ValueError(f"No frames in {start:.1f}-{end:.1f} s of {path}")
    hsvs = [to_hsv(f) for f in frames]
    return {lion: lion_features(frames, hsvs, lion) for lion in LIONS}


# --- rule and text ---

def rule_move(f: Dict[str, float]) -> str:
    """The frozen rule (D36): one of the probe's options, first match wins. It never answers bow, prop pick-up or drop,
    other, or empty."""
    if f["presence"] < PRESENCE_MIN:
        return "off stage"
    if f["top_max"] >= STACK_TOP:
        return "stunt lift or stack"
    if f["top_change"] >= RISE_MIN:
        return "rise"
    if f["top_change"] <= -DROP_MIN:
        return "drop"
    if f["hop_1s"] >= HOP_MIN:
        return "small jump"
    if f["travel_path"] >= TRAVEL_MIN:
        return "step or travel"
    if f["head_reversals"] >= SHAKE_REVERSALS:
        return "head shake or snaps"
    return "still or asleep"


def _pct(value: float) -> int:
    return int(round(100 * abs(value)))


def lion_line(lion: str, f: Dict[str, float]) -> str:
    if f["presence"] < PRESENCE_MIN:
        return f"{lion}: not seen"
    seen = "" if f["presence"] >= 0.95 else f"seen {_pct(f['presence'])}% of the time, "
    side = "right" if f["travel_net"] > 0 else "left"
    level = "higher" if f["top_change"] > 0 else "lower"
    return (f"{lion}: {seen}moved {_pct(f['travel_path'])}% of the width, ending {_pct(f['travel_net'])}% {side}; "
            f"head {_pct(f['top_change'])}% {level} at the end, height range {_pct(f['top_range'])}%, "
            f"fastest rise {_pct(f['rise_1s'])}%/s, drop {_pct(f['drop_1s'])}%/s; "
            f"{int(f['head_reversals'])} side-to-side head turns")


def facts_text(features: Dict[str, Dict[str, float]]) -> str:
    """The text the probe adds: FACTS_HEAD, then one line per lion."""
    return "\n".join([FACTS_HEAD] + [lion_line(lion, features[lion]) for lion in LIONS])


def facts_version() -> str:
    """Hash of every constant of this module (the upper-case names)."""
    constants = {k: v for k, v in globals().items() if k.isupper()}
    return hashlib.sha256(json.dumps(constants, sort_keys=True).encode("utf-8")).hexdigest()[:8]
