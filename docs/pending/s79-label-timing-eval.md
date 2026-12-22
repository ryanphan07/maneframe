# s79: label timing eval (pending doc updates)

Written here because several PRs are open at once. A later session folds these into the shared docs and deletes this file.

## DECISIONS.md (no number yet)

**Scoring quip timing against the owner's moment labels**

- Decision: `eval_commentary.py --labels <csv> --run <csv>` pairs quips and labeled moments one to one when they are at most `LABEL_MATCH_SECONDS` apart (new setting, 2.0; `--label-window` overrides). The pairing has the most pairs, then the smallest total distance, then the earlier moment and the earlier quip. Quip time is the run's `t` after the app's `MIN_QUIP_GAP_SEC` filter (`commentary.finalize_timeline`). Clips are matched by sanitized file name, and only the all-videos export (`GET /api/labels.csv`) is accepted.
- Alternative considered: pair nearest first; score every row of the run without the gap filter; reuse `MAX_SHIFT_SEC` as the window; accept the per-video CSV for a one-clip run.
- Why: nearest first can leave a moment unpaired that another arrangement covers, and depends on visiting order. A quip the app drops is never spoken. Changing the scheduling tolerance must not change a metric. The per-video CSV does not say which clip it is from.
- Tradeoff: the audio step (`schedule_quips`: shift or drop) is not reproduced because a run has no audio. Two different videos with the same file name cannot be told apart. A run with more quips gets more pairs by chance. The Wilson intervals treat lines of one clip as independent. The score says nothing about humor, grounding or whether a line is about the labeled move.

The 2.0 s default is a choice, not a measurement. It is a little above the spacing of the sampled frames (10 s windows, 6 frames, about 1.67 s).

## STATE.md (backend table, new row)

`scripts/label_timing.py` (used by `eval_commentary.py --labels --run`): scores a saved run against the labels export, per clip, per style and in total (moments with a quip, quips near no moment, median pair distance, Wilson intervals), no model. Verified: `tests/test_label_timing.py` and one command-line run on made-up files. Untested on a real labels export.

## TASKS.md

The "Labeling tool" follow-up (use the labels as eval ground truth in `scripts/eval_commentary.py`) is done for timing. Using labels for anything beyond timing (which move, quality, notes) is not done.

## CONVENTIONS.md

- Commands, test counts: 808 backend passed with ffmpeg and ffprobe on PATH (776 before, 32 new in `test_label_timing.py`); 36 frontend. The count without ffmpeg was not measured this session; by the same difference it should be 806 passed and 2 skipped.
- File layout or the eval script paragraph: `eval_commentary.py --labels <labels.csv> --run <run.csv> [--label-window S]` scores quip timing (`scripts/label_timing.py`).

## Session handoff

**Done**
- `backend/scripts/label_timing.py`: new; reading, matching rule (in its docstring), report.
- `backend/scripts/eval_commentary.py`: `--labels`, `--run`, `--label-window`.
- `backend/app/config.py`, `backend/.env.example`: `LABEL_MATCH_SECONDS`.
- `backend/tests/test_label_timing.py`: new, with a hand-computed example and the tie cases.
- `README.md`: how to run it, and the setting.

**Decisions not made by the brief** (choice / alternative / why): the DECISIONS entry above, plus:
- Each style in a run is scored on its own / pool them / pooled styles would double the quips per moment.
- A clip of the run with no labels is listed and left out of the totals / fail / the labels export holds only labeled videos. It fails when no clip of the run has labels.
- Every label row is a moment, whatever its term or quality / filter by quality or term / least to undo.
- A missing `.stats.json` is a warning / refuse / the CSV alone can still be scored. An arm run marked incomplete is refused.

**Results**: backend 808 passed; frontend 36 passed; lint and build pass. CI on PR #36: backend, frontend and guard passed.

**Resume log**: no entry (an eval script, checked on made-up data only).

**Manual checks** (add to MANUAL_CHECKS.md under "Open" with the next MC number)
1. Start the backend: `cd backend; venv\Scripts\python -m uvicorn app.main:app --port 8000`.
2. Open `http://localhost:8000/api/labels.csv` in a browser and save the file. The "Download CSV" link in the player is the per-video file and is refused.
3. Stop the backend (Ctrl+C).
4. From `backend/`: `venv\Scripts\python scripts\eval_commentary.py --labels <saved file> --run <a finished eval run csv of the same clips>`.

Expected: a report per clip and a total, or a message naming both sets of clip names when they differ. Paste back the report (it holds clip file names) or the message.

**Open issues and risks**
- `backend/scripts/label_timing.py` `read_labels`: the labels file keeps the first name a video was labeled under, so a renamed eval clip does not match; rename it or edit the CSV's filename.
- `backend/scripts/label_timing.py` `read_run`: the run does not record the window length or `--max-windows`, so moments outside what was run count as missed.
- A clip whose every window failed in a plain (non-arm) run appears in neither the CSV nor the stats file, so it is not scored.

**Suggested next session**: label the eval clips, run the score on a saved run, and judge whether 2.0 s fits how the labels were placed.
