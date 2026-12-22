# Pending doc updates: qt-player-small-fixes (2026-12-22)

For a later session to fold in.

## TASKS.md
- Phase 2 "Smaller items": showing dropped quips as skipped and keeping the volume while a clip ducks the video are done.
- Parked list: remove "Launcher stdout buffering when redirected".

## STATE.md
- Player: a quip the scheduler drops is listed in the finished quip list as skipped, with the reason. A volume change made while a clip ducks the video is kept when the clip ends.
- Launcher: redirected output is line-buffered.

## CONVENTIONS.md
- Commands, test counts: 779 backend (measured with ffmpeg and ffprobe available, none skipped), 40 frontend. The count without ffmpeg was not measured.
- API contract: the completed `result` has an optional `dropped` list of `{timestamp, text, reason}` (default empty). `partial` does not carry it.

## DECISIONS.md (no number yet)
- Decision: dropped quips go in a separate `dropped` field of the final result, with the reason worded by the backend.
- Alternative considered: keep them in `quips` with a flag; or also send them in `partial` while the job runs.
- Why: playback, export and trim read `quips`, so they need no change. One optional field was what the task allowed.
- Tradeoff: a dropped line appears in the list only once the job completes.
- Scope: only overlap drops from `schedule_quips`. Quips removed for `MIN_QUIP_GAP_SEC` spacing (`finalize_timeline`) and by export trim are not listed.

## Manual checks (not verified; add to MANUAL_CHECKS.md)
Skipped line in the list:
1. In backend/.env set MAX_SHIFT_SEC=0.
2. Run start.ps1.
3. Upload a clip and wait for completion.
4. Look at the quip list.
Expected: any line that would have overlapped is struck through with "Skipped:" and a reason, in time order. If none overlapped, there is no such line. Paste back one of those lines, then remove the setting.

Volume:
1. Play a finished clip in the player.
2. While a commentary line is speaking, move the video's volume slider.
3. Wait for the line to end.
Expected: the volume stays where you put it. Paste back pass or what it did.

## Open issues
- A listener volume below 0.3 is still raised to 0.3 when the next clip ducks (`duck` in frontend/src/components/VideoPlayer.jsx; same as before this change).
