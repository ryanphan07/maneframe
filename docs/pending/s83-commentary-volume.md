# s83: the player's volume and mute also apply to the commentary (branch s83-commentary-volume)

## Decisions (no number yet)
- **Mute covers the commentary too.** Alternative: commentary goes on while the video is muted. Why: someone who mutes the player expects silence. Cost: nobody can mute only the crowd (the volume slider cannot do that either).
- **During a line the video drops to the smaller of the listener's volume and 0.3; the line plays at the listener's own volume.** Alternative: a fixed 0.3 for the video and full volume for the line, as before. Why: a quiet video must never get louder. Cost: at 0.3 or below the video is not lowered under the line at all, so the line has less room over the crowd.

## For STATE / CONVENTIONS
- STATE, player: volume and mute apply to the spoken lines, including changes made while one plays; a quiet video is never raised.
- CONVENTIONS Commands: this branch has 46 frontend tests and 869 backend tests, run on 2026-12-23 (`npm test`; `backend\venv\Scripts\python -m pytest backend/tests -q`). The section's 36 and 776 were measured on 2026-12-19, before later PRs merged. This branch adds 6 frontend tests and no backend tests.
- qt-player-small-fixes open issue "A listener volume below 0.3 is still raised to 0.3" is fixed.

## Results
Backend 869 passed; frontend 46 passed; lint clean; build ok. 5 of the 6 new tests fail on the old VideoPlayer.jsx (the full-volume one passes there, as it should).

## Manual check (not verified, about 2 minutes, not needed to merge; add to MANUAL_CHECKS.md)
1. Run `.\start.ps1`.
2. Open a finished clip with commentary in the player (upload one and wait if there is none).
3. Set the player's volume slider to about a tenth.
4. Press play.
5. While a line is speaking, click the player's mute button.
6. While a line is still speaking, click it again to unmute.
Expected: the line and the crowd are both quiet, neither gets louder when a line starts, mute silences both at once, unmute brings both back at the low level.
Paste back: pass, or what you heard and at which step.

## Open
- Real sound was not checked; the tests use a fake `Audio`.
- On browsers where the page cannot set volume (iOS Safari), only mute applies; not tried.
