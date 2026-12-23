# Pending doc updates: s80-real-frame-times (2026-12-23)

For a later session to fold in.

## DECISIONS.md (no number yet)
- Decision: frame sampling and the 9:16 motion track read each frame's real time (`CAP_PROP_POS_MSEC` after `grab()`),
  seeking further back (1, 2, 4 s, ... down to 0) when a seek lands late.
- Alternative considered: convert every upload to a constant frame rate; keep counting with the average rate.
- Why: the times are already in the file. Conversion costs time and quality on every such clip. The average rate sampled
  frames up to 4.07 s from their labels on a 20 s test clip.
- Tradeoff: on a long uneven-rate video a seek can land far from the wanted time, and the gap is grabbed through (see
  Open issues).

- Decision: the wanted time is rounded to the average frame grid before "first frame later than half a frame before it".
- Alternative considered: the same rule on the unrounded time.
- Why: saved evaluation runs need constant-rate clips to give the frames they gave before. The unrounded rule picks the
  next frame on some exact half-frame ties that float rounding puts just below (for example t = 2.45 s at 10 fps).
- Tradeoff: on an uneven-rate clip the threshold moves by up to half an average frame.

- Decision: frame times are counted from the first frame's reported time, and a reported 0 on any later frame means
  "no time" (count frames).
- Alternative considered: use the reported times as they are.
- Why: an H.264 AVI with B-frames reports its first frame at 0.067 s (30 fps) and its last frames at 0, which would have
  changed the frames picked from a constant-rate clip. The mp4 and mov files tried report 0 for the first frame.
- Tradeoff: one extra grab of the first frame per window.

## CONVENTIONS.md
- Commands, test counts: 787 backend passed (776 before, plus 11 in `test_frame_times.py`), with ffmpeg and ffprobe on
  PATH; the count without them was not measured. Frontend 36, unchanged.

## STATE.md
- Frame sampling (`sample_window_frames`) and `motion_track` use real frame times, so uneven-rate clips stay in sync.

## BENCHMARKS.md (laptop, OpenCV 5.0.0, 2026-12-23)
Generated 20 s clips, two 10 s windows, 6 frames each. Error is the time read from the frame's brightness against its
label; the constant-rate row shows the reading's own error (0.137 s).

| clip | frames before | worst error before | frames after | worst error after |
|---|---|---|---|---|
| 30 to 15 fps at 10 s | 10 of 12 | 2.842 s | 12 of 12 | 0.137 s |
| 30 to 10 fps at 10 s | 9 of 12 | 4.072 s | 12 of 12 | 0.120 s |
| 15 to 30 fps at 10 s | 12 of 12 | 3.096 s | 12 of 12 | 0.137 s |
| constant 30 fps | 12 of 12 | 0.137 s | 12 of 12 | 0.137 s |

- `hoco_40s.mp4`, 24 frames, three runs each: before 7.2, 5.73, 5.16 s; after 6.4, 5.69, 5.35 s. `motion_track` over
  the whole clip: before 9.49, 8.36, 7.59 s; after 8.41, 8.17, 7.78 s.
- 300 s 1080p clip made from it, 30 fps to 150 s and then 15 fps, one run, windows at 10, 140, 200 and 280 s: before
  0.6, 0.5, 0.5, 0.9 s (wrong times; 5 of 6 frames in the last); after 0.7, 0.8, 2.6, 1.8 s (6 of 6 in each).

## What was checked
- Old and new code on ten constant-rate clips (mp4 at 30 and 29.97 fps, mov, H.264 and MJPEG avi, `hoco_40s.mp4`,
  `shorter_test.mp4`): sampled frames and motion boxes identical.
- The upload transcode keeps uneven timing: a 30-to-10 fps HEVC clip had the same frame times before and after
  `normalize_video`. Above `TRANSCODE_MAX_FPS` the `fps` filter still makes it constant.
- With main's `video_processor.py`, the three uneven-rate tests and the motion test fail.
- Not checked: any real uneven-rate phone clip, any model run, the app in a browser.

## Open issues
- Long uneven-rate videos: the further a clip's rate is from its average, the more frames are grabbed per window. A
  30 minute video was not measured (`_grab_from` in backend/app/services/video_processor.py).
- Two frames with the same time would make the rest of that pass count frames with the average rate.
- `_probe_frames` still uses the average rate (rough spread only; out of scope).
- The docstring of `needs_transcode` (backend/app/services/transcode.py) says sampling seeks, so frame rate barely
  affects analysis. That was not true for uneven rates before this change.
- A saved evaluation run made from an uneven-rate source would sample different frames now.

## Manual check: a real phone clip filmed in dim light (about 10 minutes; no MC number yet)
1. On a second device, start a stopwatch with large digits.
2. In a lit room, start a video on your phone with the stopwatch in view.
3. After about 20 s, turn off most of the lights.
4. At about 60 s, stop the video.
5. Copy the original file to `$env:USERPROFILE\Downloads\dim.mov` (use `dim.mp4` in the steps below if it is an mp4).
6. In PowerShell in the repo root (this branch, or main after the merge), run
   `$env:PYTHONPATH = "$PWD\backend"; $py = "$PWD\backend\venv\Scripts\python.exe"`.
7. Run `mkdir "$env:TEMP\mf-dim"`.
8. Run `cd "$env:TEMP\mf-dim"`.
9. Run `ffprobe -v error -select_streams v:0 -show_entries stream=r_frame_rate,avg_frame_rate -of default=nw=1 "$env:USERPROFILE\Downloads\dim.mov"`
10. Run `& $py -c "import base64, sys; from app.services import video_processor as v; p = sys.argv[1]; [open('frame_%06.2f.jpg' % f['timestamp'], 'wb').write(base64.b64decode(f['image_data'])) for s, e in v.plan_windows(v.get_video_duration(p), 10) for f in v.sample_window_frames(p, s, e, 6, 896)]" "$env:USERPROFILE\Downloads\dim.mov"`
11. Run `explorer .`
12. In each picture, subtract the number in the file name from the stopwatch reading.

Expected: the difference is the same in every picture, within 0.3 s. If the two rates in step 9 are equal, the phone
probably kept a constant rate, so the clip does not test the fix.

Paste back: the two lines from step 9, and pass, or the file names that differ with their stopwatch readings.
