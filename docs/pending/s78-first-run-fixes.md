# Pending doc updates: s78-first-run-fixes (2026-12-22)

For a later session to fold in. The branch starts from `qt-player-small-fixes` (PR #35), so
`docs/pending/qt-player-small-fixes.md` still applies.

## DECISIONS.md (no number yet)
- Decision: one launcher per data folder, held by a named Windows mutex, with the running app's URL in `running.json`.
  A second start opens that URL, or says Maneframe is still starting.
- Alternative considered: a lock file holding a process id; probing ports 8000 and up; making `sweep_uploads` skip
  recent files.
- Why: Windows frees a mutex when its process ends, so a closed window or a crash leaves nothing stale. A port probe
  cannot see a copy that is still downloading.
- Tradeoff: Windows only (as the package is). A copy whose backend has hung is reported as "starting or downloading".

- Decision: the newest completed job never expires while the server runs.
- Alternative considered: a longer `JOB_TTL_SECONDS`; keeping every completed job.
- Why: the result a user comes back to is the last one; keeping all of them grows the disk without bound.
- Tradeoff: its video, audio and exports stay on disk until a later job completes or the app restarts.

- Decision: a spoken line that would run past the end of the video moves earlier by at most `MAX_SHIFT_SEC`, keeping
  0.3 s after the previous audio, else it is dropped and listed with the reason. The only spoken line is kept.
- Alternative considered: leave it and let it be cut off (before this change); cut or speed up the audio.
- Why: a cut-off line is worse than a slightly early one or a reported gap.
- Tradeoff: a line can be dropped for overrunning by no more than the silence at the end of its audio file.

### Smaller calls made while building (each cheap to reverse)
- The only spoken line, when it cannot fit, also moves `MAX_SHIFT_SEC` earlier (not before 0). Alternative: leave it at
  its own time. Why: more of it is heard, and that shift is already accepted.
- "Only spoken line" means no other line would be spoken; the first dropped one is kept. Partial timelines do not make
  this call, so a partial never shows a line the final result drops.
- Download retries reset when the partial file passes its largest size at any earlier failure, not just the last one.
  Why: a server that ignores Range and restarts from 0 could otherwise be retried forever.
- `--change-model` while a copy runs waits for Enter, because `Change model.bat` closes its window on exit code 0.
- `JobStore.create` no longer purges: it forgot jobs without deleting their files.
- The export pads with `apad=whole_dur=<length>`, a finite pad, instead of an endless one cut by `-t`.
- The scheduled timeline is returned sorted by time, since a line moved earlier can pass a silent one.

## README.md (line numbers as on this branch; PR #37 rewrites the file)
- Line 48, scheduling: after "otherwise dropped" add: "A line that would run past the end of the video starts up to 2 s
  earlier, otherwise it is dropped, unless it is the only spoken line."
- Line 75, download: add: "Only three failures in a row without any new data stop a download. A choice whose download did
  not finish is offered again as the Enter default."
- Line 77 or 79, add: "One copy runs per data folder. Starting Maneframe again opens the running one in your browser."
- Line 170, `MAX_SHIFT_SEC`: "Largest move, later to avoid audio overlap or earlier to finish before the video ends".
- Line 176, `JOB_TTL_SECONDS`: add: "the newest completed job does not expire while the server runs".

## CONVENTIONS.md
- Commands, test counts: 806 backend (with ffmpeg and ffprobe available, none skipped), 40 frontend. The count without
  ffmpeg was not measured. The file says 776 and 36.
- Backend Rules: the source video of a successful job is deleted when the job passes `JOB_TTL_SECONDS`, except for the
  newest completed job. `JobStore.create` does not purge.
- Timing: add the late-line rule above.

## STATE.md
- Launcher: one running copy per data folder; downloads retry while they progress; an unfinished model choice is the
  default.
- Jobs: the newest completed job is kept while the server runs.
- Timeline and export: late lines move earlier or are reported as dropped; a short source sound track no longer cuts off
  the export's audio.

## What was checked
- Backend tests 806 passed; frontend 40 tests, lint and build passed.
- A real 10 s clip with 4 s of sound exported 4.02 s of audio before the export change, and 10 s with the line audible
  after it.
- Live, from the source tree with a fake llama-server and the real backend: a second start during loading stopped with
  the message; a second start and `--change-model` while running opened the browser, exited 0 and left an upload in
  place; after the first copy was killed, the next start ran and removed the old `running.json`.
- Not checked: the packaged zip, a real download, listening to the audio.

## Open issues
- `start.ps1` has no such lock (out of scope).
- A late line that cannot fit and is the only one is still cut off at the end of the video
  (`schedule_quips` in backend/app/services/commentary.py).

## Manual check: the packaged zip (about 15 minutes; needs a model already in %LOCALAPPDATA%\Maneframe)
1. In the repo root on this branch run `.\scripts\package.ps1`.
2. Right-click the new `build\maneframe-*-win64.zip`, choose Extract All, and extract to a new folder.
3. In PowerShell run `$env:MANEFRAME_DATA_DIR = "$env:TEMP\mf-choice"`.
4. In the same PowerShell, in the extracted folder, run `& ".\Start Maneframe.bat"`.
5. Type `9` and press Enter.
6. When the download percentage shows, close the window.
7. Repeat steps 3 and 4 in a new PowerShell. Expected: "Press Enter for 9 (your last choice)". Close the window.
8. Delete the folder `%TEMP%\mf-choice`.
9. Double-click `Start Maneframe.bat`.
10. While it says "Loading the language model", double-click `Start Maneframe.bat` again. Expected: "already starting or
    downloading in another window", and the first window carries on.
11. Make a clip with 10 s of picture and 4 s of sound:
    `ffmpeg -i "$env:USERPROFILE\Downloads\hoco_40s.mp4" -filter_complex "[0:v]trim=0:10,setpts=PTS-STARTPTS[v];[0:a]atrim=0:4[a]" -map "[v]" -map "[a]" "$env:USERPROFILE\Downloads\short_sound.mp4"`
12. Upload `short_sound.mp4` in the app.
13. While it is processing, double-click `Start Maneframe.bat`. Expected: a browser tab opens, the new window closes by
    itself, and the clip still finishes.
14. Double-click `Change model.bat`. Expected: a message to close the Maneframe window first. Press Enter.
15. Click the mp4 export button and play the downloaded file. Expected: 10 s long, lines after the 4 s mark are heard,
    and the last line finishes before the video ends (or is listed as skipped in the app).
16. Close the Maneframe window, then double-click `Start Maneframe.bat`. Expected: it starts normally. Close it.

Paste back: pass, or the step number with what the window or the file showed.
