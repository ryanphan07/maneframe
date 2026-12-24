# Pending doc updates: s86-reuse-track-background (2026-12-23)

For a later session to fold in.

## DECISIONS.md (no number yet)
- Decision: the background that 9:16 tracking compares against (median gray and lit mask of the 30 probe frames) is
  kept in memory per video, keyed by absolute path, size, `st_mtime_ns` and duration, 4 most recently used.
  `compute_crop_box` and `motion_track` both fill it; only `motion_track` reads it.
- Alternative considered: save the arrays to disk beside the job; keep the job's crop box for the export.
- Why: each new trim re-read the same 30 frames. Jobs do not survive a restart, so disk gains nothing and adds files
  to clean up. The box is not what tracking needs.
- Tradeoff: 162,000 bytes per remembered 16:9 video (129,600 median, 32,400 lit), 648,000 for four. Taller frames
  take more.

- Decision: a `motion_track` call with a non-default `min_brightness` neither reads nor fills the store.
- Alternative considered: keep the per-pixel maximum instead of the lit mask; add the brightness to the key.
- Why: the stored mask is made with the default. No caller passes another value, and this is the smallest guard.
- Tradeoff: such a call reads the frames every time.

## CONVENTIONS.md
- Commands, test counts: 905 backend passed (5 of them new, in `test_track_background.py`), 42 frontend. The file
  still says 875.

## STATE.md
- A 9:16 export reuses the video background learned by the job or an earlier export, until the backend restarts.

## CHANGELOG.md
- Faster: vertical (9:16) exports no longer re-read frames from the whole video each time.

## BENCHMARKS.md (laptop, 2026-12-23, other projects may have been building)
A 40 s 1920x1080 30 fps `testsrc2` H.264 clip (libx264, no audio) joined 8 times with `-stream_loop 7 -c copy` to
320 s. One process at a time, main and branch alternating, three rounds. Each process ran `compute_crop_box`, then
`render_export` 9:16, no captions, 15 s cuts at 60, 150 and 300 s. Throwaway script outside the repo. Seconds.

| measure | main, rounds 1, 2, 3 | branch, rounds 1, 2, 3 |
|---|---|---|
| `compute_crop_box` | 17.56, 15.70, 37.63 | 23.00, 15.54, 15.44 |
| export 60 to 75 s | 20.35, 25.42, 39.61 | 11.02, 5.97, 6.92 |
| export 150 to 165 s | 21.15, 25.35, 27.90 | 8.12, 5.25, 9.55 |
| export 300 to 315 s | 21.56, 20.19, 28.46 | 7.45, 7.95, 6.81 |

- `compute_crop_box` timings are noisy. The added work (30 tracking grays and the median), timed alone on 30 random
  1080p frames, took 0.352, 0.273, 0.261 s.

## Open issues
- Not tried: a real performance video, or the app in a browser.
- The store is per process and empty after a restart.
