"""Score when an eval run's quips land against the moments the owner labeled in the player.

    python scripts/eval_commentary.py --labels maneframe_labels.csv --run eval/results/<timestamp>.csv [--label-window 2]

Inputs. The labels file is the all-videos export (`GET /api/labels.csv`: hash, filename, id, t, label, quality, note,
created_at); every row is one moment, whatever its term or quality. The per-video download has no filename and is
refused. The run is an eval_commentary.py CSV (one row per quip: clip, style, t, text), with its .stats.json beside it
when there is one. Clips are matched by file name, sanitized as an upload is and ignoring case: a different video
that has the same name cannot be told apart. Each style of the run is scored on its own.

Quip time. `t` is the model's timestamp; the run has no audio. Quips the app would drop for its minimum gap
(commentary.finalize_timeline, MIN_QUIP_GAP_SEC) are dropped here too. The later audio step (schedule_quips: a shift of
up to MAX_SHIFT_SEC, or a drop) needs real TTS durations and is not reproduced.

Matching rule. A quip and a moment may be paired when |quip t - moment t| <= W (W itself counts; times are compared in
whole milliseconds). Each quip is paired with at most one moment and each moment with at most one quip. Of all such
pairings the one chosen:
  1. has the most pairs (so a quip may take its second-nearest moment to leave the nearest free for another quip);
  2. then has the smallest total distance;
  3. then, reading the pairs in time order, uses the earlier moment, and for the same moment the earlier quip.
So a quip halfway between two moments takes the earlier one, and of two quips equally far from one moment the earlier
quip takes it. Pairs never cross in time.

Reported per clip and in total: moments that have a paired quip, quips with no labeled moment within W (a second quip
beside an already paired moment is not one of these), and the median distance of the pairs. Each rate has its counts and
a Wilson 95% interval. The interval treats every moment or quip as independent, which lines of one clip are not.
Moments are counted over the whole clip, so a window that failed, or that --max-windows left out, counts as missed.
The score is about timing only: it says nothing about whether a line is funny, grounded or about the labeled move, and
a run with more quips gets more pairs by chance.

Chance level. The same quips scored at unrelated times: all quips of a clip are moved later by one amount, wrapping
around at the end of the clip, and the pairs are counted again. That keeps the number of quips and their spacing and
breaks only the link to the moments. Nothing is random: the shifts are spread evenly over the whole clip, one every
SHIFT_STEP_MS but at most MAX_SHIFTS, and include no shift. Reported per clip: the mean number of moments hit over all
shifts, and the share of shifts that hit at least as many as observed (never 0, since no shift is one of them). Clips
shift independently, so the total's mean is the sum of the clip means and its share is over all combinations of shifts.
The clip length is `clip_seconds` in the run's stats file. A run from before that was recorded gets an estimate: its
highest window number times the current WINDOW_SECONDS, or the last moment or quip if that is later.
Limits of the chance level:
  - Quips and moments may both follow the music, so beating chance does not show that a line is about the move.
  - A short clip with few moments can show little: many shifts score the same.
  - The first and last quip can come close together where the shift wraps, closer than the app would allow.
  - Quips are moved over the whole clip, also into windows that failed or that --max-windows left out.
It is a comparison, not a pass or fail rule.
"""
import csv
import json
import math
import statistics
from pathlib import Path
from typing import Dict, List, NamedTuple, Optional, Tuple

from blind_review import wilson

from app.config import settings
from app.services.commentary import finalize_timeline
from app.services.video_processor import sanitize_filename


SHIFT_STEP_MS = 100
MAX_SHIFTS = 2000  # per clip


class LabelScoreError(ValueError):
    """The labels or the run cannot be scored; the message says why."""


class Score(NamedTuple):
    moments: int
    quips: int
    near_none: int
    distances: List[float]  # one per pair, seconds


def match(moments: List[float], quips: List[float], window: float) -> List[Tuple[float, float]]:
    """The (moment, quip) pairs chosen by the matching rule in the module docstring, in time order."""
    m = sorted(round(t * 1000) for t in moments)
    q = sorted(round(t * 1000) for t in quips)
    w = round(window * 1000)
    # Dynamic program from the end: row[j] is the best pairing of moments[i:] with quips[j:] as
    # (-pairs, total distance, index pairs), so min() applies rules 1, 2 and 3 in that order.
    empty: Tuple[int, int, tuple] = (0, 0, ())
    below = [empty] * (len(q) + 1)
    for i in range(len(m) - 1, -1, -1):
        row = [empty] * (len(q) + 1)
        for j in range(len(q) - 1, -1, -1):
            best = min(below[j], row[j + 1])
            distance = abs(m[i] - q[j])
            if distance <= w:
                count, total, pairs = below[j + 1]
                best = min(best, (count - 1, total + distance, ((i, j),) + pairs))
            row[j] = best
        below = row
    return [(m[i] / 1000, q[j] / 1000) for i, j in below[0][2]]


def _count_ms(m: List[int], q: List[int], w: int) -> int:
    """Most pairs at most w apart, from sorted times. When the two earliest times cannot pair, the earlier of them can
    pair with nothing later either, so it is skipped."""
    i = j = pairs = 0
    while i < len(m) and j < len(q):
        distance = q[j] - m[i]
        if distance > w:
            i += 1
        elif distance < -w:
            j += 1
        else:
            pairs, i, j = pairs + 1, i + 1, j + 1
    return pairs


def pair_count(moments: List[float], quips: List[float], window: float) -> int:
    """len(match(moments, quips, window)) without choosing the pairs, which is much faster."""
    return _count_ms(sorted(round(t * 1000) for t in moments), sorted(round(t * 1000) for t in quips), round(window * 1000))


def hit_counts(moments: List[float], quips: List[float], window: float, clip_seconds: float) -> List[int]:
    """One clip's chance level: item k is the number of shifts at which k moments have a quip."""
    m = sorted(round(t * 1000) for t in moments)
    q = [round(t * 1000) for t in quips]
    w = round(window * 1000)
    length = max([round(clip_seconds * 1000), 1] + [t + 1 for t in m + q])  # no time may wrap when nothing is shifted
    shifts = max(1, min(MAX_SHIFTS, length // SHIFT_STEP_MS))
    counts = [0] * (min(len(m), len(q)) + 1)
    for k in range(shifts):
        shift = k * length // shifts
        counts[_count_ms(m, sorted((t + shift) % length for t in q), w)] += 1
    return counts


def combine_hit_counts(clips: List[List[int]]) -> List[int]:
    """The same for several clips together, over every combination of their shifts (a convolution, in whole numbers)."""
    total = [1]
    for counts in clips:
        longer = [0] * (len(total) + len(counts) - 1)
        for i, a in enumerate(total):
            for j, b in enumerate(counts):
                longer[i + j] += a * b
        total = longer
    return total


def score(moments: List[float], quips: List[float], window: float) -> Score:
    w = round(window * 1000)
    near_none = sum(all(abs(round(t * 1000) - round(m * 1000)) > w for m in moments) for t in quips)
    pairs = match(moments, quips, window)
    return Score(len(moments), len(quips), near_none, [abs(round(m * 1000) - round(t * 1000)) / 1000 for m, t in pairs])


def _read_csv(path: Path, what: str) -> Tuple[List[str], List[Dict[str, str]]]:
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            return list(reader.fieldnames or []), list(reader)
    except OSError as exc:
        raise LabelScoreError(f"Cannot read the {what} {path}: {exc.strerror or exc}") from exc
    except (UnicodeDecodeError, csv.Error) as exc:
        raise LabelScoreError(f"The {what} {path} is not a UTF-8 CSV ({exc})") from exc


def _seconds(value: Optional[str], path: Path, line: int) -> float:
    try:
        t = float(value or "")
    except ValueError:
        t = math.nan
    if not math.isfinite(t) or t < 0:
        raise LabelScoreError(f"{path}, data row {line}: t is {value!r}, not a time in seconds")
    return t


def _key(name: str) -> str:
    return sanitize_filename(name).casefold()


def read_labels(path: Path) -> Dict[str, Dict[str, List[float]]]:
    """{clip key: {video hash: moment times}} from the all-videos labels export."""
    fields, rows = _read_csv(path, "labels CSV")
    if not fields:
        raise LabelScoreError(f"The labels CSV {path} is empty")
    if not {"hash", "filename", "t"} <= set(fields):
        raise LabelScoreError(
            f"The labels CSV {path} needs the columns hash, filename and t (it has: {', '.join(fields)}). Use the "
            "all-videos export, GET /api/labels.csv; the per-video download does not say which clip it is from."
        )
    if not rows:
        raise LabelScoreError(f"The labels CSV {path} is empty: it has a header and no labels")
    clips: Dict[str, Dict[str, List[float]]] = {}
    for line, row in enumerate(rows, 1):
        t = _seconds(row["t"], path, line)
        # the export puts ' before a name a spreadsheet would read as a formula; a sanitized name never holds one
        name = (row["filename"] or "").removeprefix("'")
        clips.setdefault(_key(name), {}).setdefault(row["hash"], []).append(t)
    return clips


class ClipLength(NamedTuple):
    seconds: float
    recorded: bool  # False: worked out from the window numbers


def _clip_lengths(windows: List[Dict[str, object]]) -> Dict[str, ClipLength]:
    """The length of each clip in a stats file's window entries."""
    lengths: Dict[str, ClipLength] = {}
    for w in windows:
        recorded = w.get("clip_seconds") is not None
        seconds = float(w["clip_seconds"]) if recorded else float(w.get("window") or 0) * settings.WINDOW_SECONDS
        if not math.isfinite(seconds) or seconds < 0:
            raise ValueError(f"{w['clip']} has the length {seconds}")
        known = lengths.get(w["clip"], ClipLength(0.0, False))
        lengths[w["clip"]] = max(known, ClipLength(seconds, recorded), key=lambda n: (n.recorded, n.seconds))
    return lengths


def read_run(path: Path) -> Tuple[Dict[Tuple[str, str], List[Dict[str, object]]], List[str], List[str], List[str],
                                  Optional[Dict[str, ClipLength]]]:
    """(quips by (style, clip), styles, clips, warnings, clip lengths) for a saved eval run. The clips include those the
    stats file knows of that have no quip. The lengths are None without a stats file."""
    fields, rows = _read_csv(path, "run CSV")
    if not {"clip", "t", "style", "text"} <= set(fields):
        raise LabelScoreError(f"{path} is not an eval run CSV: it needs the columns clip, t, style and text")
    if not rows:
        raise LabelScoreError(f"The run {path} has no quips: nothing to score")
    quips: Dict[Tuple[str, str], List[Dict[str, object]]] = {}
    for line, row in enumerate(rows, 1):
        quips.setdefault((row["style"], row["clip"]), []).append(
            {"timestamp": _seconds(row["t"], path, line), "text": row["text"] or ""})
    styles = sorted({style for style, _ in quips})
    clips = list(dict.fromkeys(clip for _, clip in quips))
    warnings: List[str] = []
    lengths: Optional[Dict[str, ClipLength]] = None
    stats_path = path.with_suffix(".stats.json")
    if not stats_path.exists():
        warnings.append(f"no {stats_path.name} beside the run: it may be unfinished, and a clip with no quips cannot be seen")
    else:
        try:
            stats = json.loads(stats_path.read_text(encoding="utf-8"))
            arm = stats.get("arm") or {}
            windows = stats["windows"] + arm.get("failed_windows", [])
            seen = [w["clip"] for w in windows]
            lengths = _clip_lengths(windows)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            raise LabelScoreError(f"Cannot read {stats_path}: {type(exc).__name__}: {exc}") from exc
        if arm and not arm.get("complete"):
            raise LabelScoreError(f"The run {path} did not finish (its stats file says complete: false)")
        clips = list(dict.fromkeys(clips + seen))
    return quips, styles, clips, warnings, lengths


def _rate(k: int, n: int) -> str:
    if not n:
        return "0 of 0 (no rate)"
    low, high = wilson(k, n)
    return f"{k} of {n} = {k / n:.1%} (Wilson 95% {max(low, 0.0):.1%} to {min(high, 1.0):.1%})"


def _chance(observed: int, moments: int, counts: List[int], shifts: str) -> str:
    n = sum(counts)
    expected = sum(k * c for k, c in enumerate(counts)) / n
    share = sum(counts[observed:]) / n
    return (f"{expected:.1f} of {moments} = {expected / moments:.1%}; "
            f"{'under 0.1%' if share < 0.001 else f'{share:.1%}'} of {shifts} score {observed} or more")


def _lines(name: str, s: Score, counts: Optional[List[int]], shifts: str = "shifts") -> List[str]:
    matched = len(s.distances)
    median = f"{statistics.median(s.distances):.2f} s over {matched} pairs" if matched else "no pairs"
    return [
        f"  {name}",
        f"    labeled moments with a quip:  {_rate(matched, s.moments)}",
        *([f"    expected by chance:           {_chance(matched, s.moments, counts, shifts)}"] if counts else []),
        f"    quips near no labeled moment: {_rate(s.near_none, s.quips)}",
        f"    median distance of the pairs: {median}",
    ]


def _chance_head(lengths: Optional[Dict[str, ClipLength]]) -> List[str]:
    """The header lines on the chance level. `lengths` holds the scored clips, or is None without a stats file."""
    if lengths is None:
        return ["No chance level: the run has no stats file, so the length of its clips is not known."]
    estimated = [f"{clip} ({n.seconds:g} s)" for clip, n in lengths.items() if not n.recorded]
    return [
        "Expected by chance: all quips of a clip moved later by the same amount, wrapping at the end of the clip, and "
        f"scored again; the mean over even shifts, one every {SHIFT_STEP_MS / 1000:g} s, at most {MAX_SHIFTS} per clip, "
        "counting the unshifted quips as one of them.",
        f"Clip length ESTIMATED, not recorded in the stats file, for: {', '.join(estimated)}" if estimated
        else "Clip lengths are the ones recorded in the stats file.",
    ]


def report(labels_path: Path, run_path: Path, window: Optional[float] = None) -> str:
    """The printed report: each style of the run, per clip and in total."""
    source = "--label-window"
    if window is None:
        window, source = settings.LABEL_MATCH_SECONDS, "the config's LABEL_MATCH_SECONDS"
    if not math.isfinite(window) or window < 0:
        raise LabelScoreError(f"The window must be 0 seconds or more, not {window}")
    labels = read_labels(labels_path)
    quips, styles, clips, warnings, lengths = read_run(run_path)

    moments: Dict[str, List[float]] = {}
    for clip in clips:
        videos = labels.get(_key(clip))
        if not videos:
            continue
        if len(videos) > 1:
            raise LabelScoreError(
                f"The labels CSV has {len(videos)} different videos named {clip} (hashes "
                f"{', '.join(sorted(h[:12] for h in videos))}); delete the rows of the ones the run did not use"
            )
        moments[clip] = next(iter(videos.values()))
    if not moments:
        named = sorted({k for k in labels if k})
        raise LabelScoreError(
            f"The labels CSV is from another clip: the run has {', '.join(clips)} and the CSV has "
            f"{', '.join(named) if named else 'no file names'} (names are compared as sanitized, ignoring case)"
        )

    if lengths is not None:
        for clip, times in moments.items():
            last = max(times + [q["timestamp"] for style in styles for q in quips.get((style, clip), [])])
            known = lengths.get(clip, ClipLength(0.0, False))
            if last > known.seconds:  # a time just past a recorded end is rounding; further out the record is wrong
                known = ClipLength(last, known.recorded and last - known.seconds <= SHIFT_STEP_MS / 1000)
            lengths[clip] = known
        lengths = {clip: lengths[clip] for clip in moments}

    total_rows = dropped = 0
    sections: List[str] = []
    for style in styles:
        sections.append(f"style {style}")
        scores: List[Score] = []
        chances: List[List[int]] = []
        for clip, times in moments.items():
            rows = quips.get((style, clip), [])
            kept = finalize_timeline(rows, math.inf) if rows else []
            total_rows += len(rows)
            dropped += len(rows) - len(kept)
            kept_times = [q["timestamp"] for q in kept]
            s = score(times, kept_times, window)
            scores.append(s)
            if lengths is not None:
                chances.append(hit_counts(times, kept_times, window, lengths[clip].seconds))
            sections += _lines(clip, s, chances[-1] if chances else None)
        pooled = Score(sum(s.moments for s in scores), sum(s.quips for s in scores), sum(s.near_none for s in scores),
                       [d for s in scores for d in s.distances])
        sections += _lines(f"total ({len(scores)} clip{'s' if len(scores) != 1 else ''})", pooled,
                           combine_hit_counts(chances) if chances else None,
                           "shifts" if len(scores) == 1 else "combinations of shifts")

    head = [
        f"Labels {labels_path.name}, run {run_path.name}",
        f"Window W = {window:g} s (from {source}): a quip pairs with a moment at most W away, one to one.",
        f"Quip times are the run's t. {dropped} of {total_rows} quips on the scored clips fall inside the app's "
        f"{settings.MIN_QUIP_GAP_SEC:g} s minimum gap and are left out, as in a job; audio shifting is not reproduced.",
        "Timing only: not humor, grounding, or whether the line is about the labeled move.",
        *_chance_head(lengths),
    ]
    head += [f"WARNING: {w}" for w in warnings]
    unlabeled = [c for c in clips if c not in moments]
    if unlabeled:
        head.append(f"Not scored, no labels for: {', '.join(unlabeled)}")
    return "\n".join(head + sections)
