# s91: release v0.4.0 prepared, and one command checks the zip (branch s91-release-v0-4-0)

## Decisions (no number yet)
- **The zip is checked by a local script, `scripts/check_package.py`, not by CI.** It runs the packaged launcher with the real 9B model and the real voice service. Alternative: a CI job. Why: the model is 6 GB, and this is what a user runs. Cost: someone has to run it; it also needs internet (ffmpeg download, voices).
- **No audio is a WARN, not a FAIL**, including a finished job with no lines. Why: the voice service is outside the zip. Cost: a run can exit 0 with no spoken line.
- **The launcher's child processes are listed with PowerShell (`Win32_Process`) and then held by Windows handles.** Alternative: add `psutil`. Why: standard library and `httpx` only; a held handle means a reused pid is never stopped.
- **The script is 287 lines, over the brief's "about 250".** Alternative: drop the `backend.log` lines on a failed start or pack statements together. Why: those lines name the cause when a start fails.

## For STATE
- v0.4.0 is described in CHANGELOG.md and `docs/releases/v0.4.0.md`; not tagged or published.

## For CONVENTIONS
- Commands: `backend\venv\Scripts\python scripts\check_package.py <zip> --models C:\AI\models [--clip <file>]` (default clip `docs/demo.mp4`), about 5 minutes.
- Test counts on this branch: 982 backend passed, 52 frontend passed, the same as CONVENTIONS on main after PR #54.

## Manual checks: what the script now covers
- MC-20: from step 5, the packaged app starts, prints its address and completes a clip with audio. Still for a person: steps 1 to 3 (upload refusal in the browser), double-clicking, the browser opening, Windows security prompts, hearing the audio.
- MC-23: step 2 (extracting, not through Explorer), steps 11 and 12 (10 s picture with 4 s sound, made from the demo clip), step 15's length and amount of sound (9:16 export only), a second start while the app is running (not while loading, step 10, or during a job, step 13), and the servers stopping when the launcher process is killed (not by closing the window, step 16). Still for a person: steps 3 to 8 (download chooser and "your last choice"), 10, 13's browser tab, 14 (Change model.bat), 15's listening, 16's restart, double-clicking and Windows security prompts.
- Neither check is closed. No new check added.

## Results
Check on the built zip (`v0.3.1-146-ge505b92`, 116.9 MB, built in 179 s): 6 PASS, 0 WARN, exit 0, 308 s. The same zip without `backend/app/local_only.py`: FAIL at check 1, exit 1. Backend 982 passed; frontend 52 passed; lint clean; build ok.

## Open
- The zip the owner tags and builds is a new build; run the check on it again.
- PR #54 merged during this session and main was then merged into this branch (dc08102, not by this session), which left six changes listed twice under v0.4.0; the six repeats were removed.
- `packaging/Read me first.txt` still says to double-click Change model.bat without saying to close Maneframe first; the launcher says so itself.
