# Pending doc updates: s84-long-clip-probe (2026-12-23)

For a later session to fold in.

## DECISIONS.md (no number yet)
- Decision: the 30-frame probe (crop box and vertical-export tracking) seeks to the next wanted frame when it is more
  than `PROBE_SEEK_GAP_FRAMES` = 250 frames ahead, and otherwise grabs forward. A failed read after a seek rewinds,
  grabs forward and stops seeking.
- Alternative considered: always seek; keep the job's crop box for the export.
- Why: grabbing costs grow with the length of the video. 250 is x264's default longest keyframe distance. The planner
  found always seeking much slower on a 40 s clip. The two callers need different things from the frames.
- Tradeoff: on a long uneven-rate clip the probe frames are spread by time, not by frame number. A module constant,
  not a setting.

## CONVENTIONS.md
- Commands, test counts: 828 backend passed with ffmpeg and ffprobe on PATH (6 of them new, in
  `test_probe_frames.py`); the count without them was not measured. 40 frontend. The file still says 776 and 36.

## STATE.md
- On videos longer than about 4 minutes (at 30 fps) the action probe seeks between its frames instead of decoding all.

## BENCHMARKS.md (laptop, 2026-12-23, other projects may have been building)
Generated `testsrc2` 1920x1080 30 fps H.264 clips, one process at a time, main and branch alternating.

| measure | main, three runs (s) | branch, three runs (s) |
|---|---|---|
| `compute_crop_box`, 40 s | 1.17, 1.16, 1.13 | 1.16, 1.17, 1.15 |
| `compute_crop_box`, 320 s | 8.27, 7.48, 7.57 | 4.60, 4.32, 4.38 |
| `motion_track`, 320 s clip, 300 to 315 s | 8.57, 11.34, 12.33 | 6.20, 7.57, 6.61 |

- The 30 probe frames were identical between main and branch on both clips. Seeks: 0 on 40 s, 29 on 320 s.

## Open issues
- `motion_track`'s second pass and window sampling are unchanged.
- Not tried: a real performance video longer than 4 minutes, or the app in a browser.
