# s85: chance level for the timing score (pending doc updates)

Written here because several PRs are open at once. A later session folds these into the shared docs and deletes this file.

## DECISIONS.md (no number yet)

**The timing score is shown next to its chance level**

- Decision: the `--labels --run` report adds, per clip and in total, the hits expected by chance and the share of shifts that score at least the observed hits. All quips of a clip move later by one amount, wrapping at the end of the clip, and are scored again, for even shifts over the whole clip (one every 0.1 s, at most 2000, zero included). Clips shift independently: the total convolves their hit counts in whole numbers. Eval runs record `clip_seconds` in each `windows` entry of the stats file. An older run gets an estimated length (highest window number times `WINDOW_SECONDS`, or the last moment or quip if later) and is marked as estimated; without a stats file there is no chance level.
- Alternative considered: random quip times; random shifts with a seed.
- Why: random times lose the spacing and compare against something the app never produces. Even shifts need no seed and always give the same output.
- Tradeoff: quips and moments may both follow the music, so beating chance does not show that a line is about the move. Short clips with few moments can show little. The first and last quip can come close together where the shift wraps. Quips also move into windows that failed or were left out by `--max-windows`. It is not a pass or fail rule; a win rule is the owner's decision.

## STATE.md

`scripts/label_timing.py` row: add "and the chance level of the moments score". Verified on made-up files only; untested on a real labels export.

## CONVENTIONS.md

Commands, test counts: 835 backend passed with ffmpeg and ffprobe on PATH (822 on main at the start of this session, 13 new in `test_label_timing.py`); 40 frontend. The count without ffmpeg was not measured.

## MANUAL_CHECKS.md

The timing score check from session 79 (steps in `docs/pending/s79-label-timing-eval.md`) now also shows the chance level. Paste back both numbers, "labeled moments with a quip" and "expected by chance", for each clip and the total, plus the header line that says whether a clip length is estimated. No new check.

## Session handoff

**Done**
- `backend/scripts/label_timing.py`: `pair_count`, `hit_counts`, `combine_hit_counts`, clip lengths in `read_run`, the new report lines, docstring.
- `backend/scripts/eval_commentary.py`: `clip_seconds` in each `window_log` entry.
- `backend/tests/test_label_timing.py`: 13 new tests; no existing test changed.

**Decisions not made by the brief** (choice / alternative / why)
- A quip or moment up to 0.1 s past a recorded length extends it silently; further out, the length is extended and marked as estimated / trust the record / otherwise a quip at the very end would wrap with no shift and change the observed score.
- The windows of an arm run's `failed_windows` count towards an estimated length / only `windows` / the clip did last that long.
- A length that is not a finite number of 0 or more is refused like any unreadable stats file / fall back to an estimate / it would hide a broken file.
- A share under 0.1% is printed as "under 0.1%" / 0.0% / the share is never zero.

**Results**: backend 835 passed (run as four parallel shards that cover all 39 test files); frontend 40 passed; lint and build pass. CI: see the PR.

**Resume log**: no entry (an eval script, checked on made-up data only).

**Open issues and risks**
- `backend/scripts/label_timing.py` `_clip_lengths`: an estimated length uses the current `WINDOW_SECONDS`, not the run's, and can be several seconds off, since the last window is usually shorter or longer than a full one.

**Suggested next session**: score a saved run on the owner's real labels and read both numbers together.
