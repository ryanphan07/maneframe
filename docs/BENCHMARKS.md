# Benchmarks

Measured by `backend/scripts/benchmark.py` against a running backend. Each run appends a dated section; earlier sections are never overwritten.

## 2026-10-28 17:07

### Environment

- Date: 2026-10-28 17:07
- Git commit: 36c2edb (uncommitted changes)
- Model (GET /v1/models): C:\AI\models\Qwen3.5-9B-Q4_K_M.gguf
- edge-tts: 7.3.1
- Python: 3.12.10
- OS: Windows-11-10.0.26200-SP0
- Settings (as loaded by this script from backend/.env; the server must have been started from the same folder): LLM_BASE_URL=http://127.0.0.1:8080/v1, LLM_MODEL=local, LLM_TIMEOUT=300.0, LLM_ENABLE_THINKING=False, LLM_MAX_TOKENS=500, LLM_TEMPERATURE=0.8, WINDOW_SECONDS=10.0, FRAMES_PER_WINDOW=6, FRAME_WIDTH=896, MAX_QUIPS_PER_WINDOW=3, MIN_QUIP_GAP_SEC=4.5, TTS_VOICE=en-US-GuyNeural, TTS_RATE=+10%, TTS_ENABLED=True, TTS_TIMEOUT_SECONDS=30.0, TTS_CONCURRENCY=1, TTS_START_STAGGER_SECONDS=0.3, TTS_RETRIES=1, MAX_SHIFT_SEC=2.0, MAX_VIDEO_SECONDS=1800.0

### Results

| Run | Clip (length / size) | Total s | Extract / analyze / synth s | Final status | Quips (total / audio / no audio) | Spoken s | Audio overlaps | LLM calls (incl. retries) / avg s / max s | Avg prompt / completion tokens | Shifting / Dropping / TTS failed |
|---|---|---|---|---|---|---|---|---|---|---|
| shorter_test.mp4 | 4.8 s / 12.3 MB | 124.3 | 12.0 / 110.3 / 2.0 | completed | 1 / 1 / 0 | 4.0 | 0 | 2 / 54.3 / 54.4 | 2972 / 129 | 0 / 0 / 0 |
| hoco2026.MOV | 326.6 s / 6044.9 MB | n/a | n/a / n/a / n/a | error: upload rejected 400: {"detail":"File size exceeds the maximum limit of 2048MB."} | n/a | n/a | n/a | n/a | n/a | n/a |
| hoco_40s.mp4 | 40.2 s / 101.7 MB | 298.6 | 12.0 / 278.5 / 8.0 | completed | 7 / 7 / 0 | 27.5 | 0 | 5 / 53.6 / 61.5 | 2961 / 136 | 0 / 0 / 0 |
| shorter_test.mp4 - warm (prompt cache) | 4.8 s / 12.3 MB | 50.1 | 12.0 / 38.1 / n/a | completed | 1 / 1 / 0 | 3.1 | 0 | 2 / 18.3 / 19.0 | 2972 / 142 | 0 / 0 / 0 |

Phase seconds come from polling every 2 s (about +/-2 s). Total is wall clock from upload accepted to the first poll that saw `completed`/`error`. Overlap = consecutive audio quips where timestamp + duration_sec exceeds the next timestamp by more than 0.05 s.
Window, token and Shifting/Dropping/TTS failed columns are from the backend log of that run (not committed); n/a means the job was not found in the log.

Per-window LLM seconds:

- shorter_test.mp4: 54.4s, 54.3s
- hoco_40s.mp4: 55.2s, 42.8s, 50.2s, 58.5s, 61.5s
- shorter_test.mp4 - warm (prompt cache): 17.6s, 19.0s

Notes on this run (written by hand after it; nothing was fixed or tuned during the run):
- LLM calls are one per window plus retries. shorter_test needed 1 window but made 2 calls and hoco_40s had 4 windows but 5 calls, because the model replied with two JSON objects (`{"seen": ...}` then `{"t": ..., "text": ...}`) or fenced JSON without a `quips` list ("unusable reply on attempt 1" in the log), which triggers the one JSON-nudge retry. That retry roughly doubled the cold shorter_test time. 3 of 9 calls hit it.
- hoco2026.MOV (326.6 s, 6045 MB) was rejected at upload by the default `MAX_UPLOAD_MB=2048`; no processing happened. No long-clip number exists. Session 34: a 40 s stream-copy cut of it (752 MB, 3840x2160 120 fps HLG HEVC) converted in about 1 min after the transcode fix (25+ min before, extrapolated from progress; output 1080p 30 fps SDR) and was analyzed end to end; see docs/research/verify_2026-11-03.md.
- The warm run (same 4.8 s clip, same server, llama-server prompt cache) took 17.6 s and 19.0 s per call versus 54 s cold, 50.1 s total versus 124.3 s.
- The 12.0 s extracting-to-analyzing step is identical in all four runs; not investigated. Session 23 timed the extracting work alone (`get_video_duration` + `compute_crop_box`) on hoco_40s.mp4 (1080p, 30 fps, H.264), no model needed: 5.5 to 6.1 s with 30 seeks, 1.6 to 2.1 s with the sequential pass, identical crop box (0.109, 0.295, 0.885, 0.927).
- The server for this run listened on port 8001 because port 8000 was held by another uvicorn process that the benchmark did not start.
- Quality of the commentary and the audio were not judged here; that needs eyes and ears.

## 2026-10-28 20:41

### Environment

- Date: 2026-10-28 20:41
- Git commit: 316383a
- Model (GET /v1/models): C:\AI\models\Qwen3.5-9B-Q4_K_M.gguf
- edge-tts: 7.3.1
- Python: 3.12.10
- OS: Windows-11-10.0.26200-SP0
- Settings (as loaded by this script from backend/.env; the server must have been started from the same folder): LLM_BASE_URL=http://127.0.0.1:8080/v1, LLM_MODEL=local, LLM_TIMEOUT=300.0, LLM_ENABLE_THINKING=False, LLM_MAX_TOKENS=500, LLM_TEMPERATURE=0.8, WINDOW_SECONDS=10.0, FRAMES_PER_WINDOW=6, FRAME_WIDTH=896, MAX_QUIPS_PER_WINDOW=3, MIN_QUIP_GAP_SEC=4.5, TTS_VOICE=en-US-GuyNeural, TTS_RATE=+10%, TTS_ENABLED=True, TTS_TIMEOUT_SECONDS=30.0, TTS_CONCURRENCY=1, TTS_START_STAGGER_SECONDS=0.3, TTS_RETRIES=1, MAX_SHIFT_SEC=2.0, MAX_VIDEO_SECONDS=1800.0

### Results

| Run | Clip (length / size) | Total s | Extract / analyze / synth s | Final status | Quips (total / audio / no audio) | Spoken s | Audio overlaps | LLM calls (incl. retries) / avg s / max s | Avg prompt / completion tokens | Shifting / Dropping / TTS failed |
|---|---|---|---|---|---|---|---|---|---|---|
| hoco_40s.mp4 | 40.2 s / 101.7 MB | 250.8 | 14.2 / 228.5 / 8.1 | completed | 6 / 6 / 0 | 22.8 | 0 | 4 / 54.9 / 57.5 | 2950 / 116 | 0 / 0 / 0 |
| shorter_test.mp4 | 4.8 s / 12.3 MB | 66.1 | 12.0 / 52.1 / 2.0 | completed | 1 / 1 / 0 | 3.2 | 0 | 1 / 52.0 / 52.0 | 2962 / 110 | 0 / 0 / 0 |

Phase seconds come from polling every 2 s (about +/-2 s). Total is wall clock from upload accepted to the first poll that saw `completed`/`error`. Overlap = consecutive audio quips where timestamp + duration_sec exceeds the next timestamp by more than 0.05 s.
Window, token and Shifting/Dropping/TTS failed columns are from `maneframe_bench.log`; n/a means the job was not found in the log.

Per-window LLM seconds:

- hoco_40s.mp4: 53.9s, 57.5s, 52.5s, 55.5s
- shorter_test.mp4: 52.0s

Notes on this run (with the multi-object JSON fix; nothing was tuned during the run):
- `LLM_JSON_SCHEMA=true` (the default; not in the settings list above because the script does not print it). Unusable-reply retries: 0 ("unusable reply" appears 0 times in the backend log). LLM calls equal windows: 4 for hoco_40s, 1 for shorter_test. The 2026-10-28 17:07 run had 3 retries in 9 calls.
- hoco_40s: 250.8 s versus 298.6 s before (about 6.2x real time versus 7.4x); shorter_test cold: 66.1 s versus 124.3 s. Per-call time is unchanged at about 54 s; the gain is the removed retries. Quips went 7 to 6 (model output varies run to run).
- hoco2026.MOV and the warm repeat were not run this time. Model: Qwen3.5-9B Q4_K_M, not the 35B-A3B.
- Quality of the commentary and the audio were not judged here.

## 2026-11-02 22:13: 9B vs 35B-A3B, live verification (session 26)

Git commit ea1d2b8. Clip: hoco_40s.mp4 (40.2 s, 101.7 MB), style hype, default settings (same as the 2026-10-28 section), edge-tts 7.3.1, uvicorn started by hand on port 8000, llama-server with `-np 1 -ngl 99 --port 8080 --jinja`. Baseline for comparison is the 2026-10-28 20:41 row: 251 s, 54.9 s per window, 2950 prompt tokens.

| Model | llama-server `-c` | Total s | s/window (4 windows) | Prompt tokens (avg) | Quips (audio) | Retries | Skipped | Failures (TTS / LLM) |
|---|---|---|---|---|---|---|---|---|
| Qwen3.5-9B Q4_K_M | 32768 | 188.5 | 43.1 (45.5, 40.9, 43.0, 43.1) | 3560 | 7 (7) | 0 | 0 | 0 / 0 |
| Qwen3.6-35B-A3B UD-Q3_K_XL | 8192 | 172.8 | 38.5 (45.2, 36.6, 36.8, 35.5) | 3582 | 7 (7) | 0 | 0 | 0 / 0 |

Notes:
- Both runs: 4 LLM calls for 4 windows, 0 "unusable reply" lines in the backend log, no audio overlaps. The benchmark table row for the 35B shows 1 shift, but that line (t=37.62 to 37.88, 22:29:42) was written by the eval_commentary run that followed and is attributed to the benchmark job only because the log has no job id; the benchmark job itself shifted nothing. The later 35B smoke job shifted one quip by 0.41 s (25.83 to 26.24). Spoken seconds: 28.7 (9B), 31.7 (35B).
- Prompt tokens are about 600 higher than the 2026-10-28 baseline (3560 vs 2950), from the prompt and context changes since then, yet the 9B took 43.1 s per window against 54.9 s. Not investigated; llama-server build and GPU state may differ from the earlier run (the 2026-10-28 build is not recorded).
- The 35B fits `-c 8192` for these prompts (about 3600 prompt tokens plus 140 completion tokens per call). The 35B is a mixture-of-experts model with about 3B active parameters, which is the likely reason it is not slower than the 9B; not measured separately.
- `eval_commentary.py` on the same clip, styles hype and deadpan (4 windows each): 9B wrote 23 quips (11 hype, 12 deadpan), 35B wrote 24 (12 and 12). Quality was not rated here.
- API smoke test, both models: upload completed (162 s 9B, 135 s 35B including TTS, so faster than the benchmark pass because of the prompt cache); POST export returned a url; the mp4 is 40.17 s, 1920x1080 H.264 (High) plus AAC LC 48 kHz stereo; a frame extracted while a quip was active shows the caption at the bottom (looked at: 9B at 12 s, 35B at 17 s); adding, listing, deleting and CSV of a label worked. The first label attempt returned 422 because the smoke script sent `quality` as a number; the API takes the strings in `qualities` ("good", "needs work", "none"), which is by design.
- Smoke-test labels were deleted afterwards. Models were not changed; the default stays the 9B.


## 2026-11-03: Qwen3.6-35B-A3B re-measure, TTS cost (session 31)

Git commit 012f23c. Clip hoco_40s.mp4 (40.2 s, 101.7 MB), style hype, default settings, Qwen3.6-35B-A3B UD-Q3_K_XL at `-c 8192` (`-np 1 -ngl 99 --jinja`, llama-server b10679 Vulkan, started by hand), uvicorn started by hand, `benchmark.py` with `--log`. Before the runs no other heavy process was running: top CPU load was 0.8% (the machine had two leftover `find /` searches from earlier sessions, each using a full core; they were stopped first). The model was loaded once and the three runs were back to back, so runs 2 and 3 had the llama-server prompt cache from the earlier runs.

| Run | Total s | Analyze s | Window s | Prompt tokens (avg) | Quips (audio) | Shifting / Dropping / TTS failed |
|---|---|---|---|---|---|---|
| 1 (cold) | 211.9 | 203.8 | 51.2, 48.9, 49.3, 47.3 | 3588 | 7 (7) | 1 / 0 / 0 |
| 2 | 165.4 | 157.3 | 15.0, 45.4, 44.3, 46.0 | 3564 | 7 (7) | 1 / 0 / 0 |
| 3, `TTS_ENABLED=false` | 181.7 | 175.6 | 15.5, 52.8, 48.9, 50.8 | 3571 | 6 (0) | 0 / 0 / n/a |

- All runs: 4 LLM calls for 4 windows, no overlaps. Run 3 ended "Commentary ready (audio unavailable)" with no audio, as intended; there is no synthesizing phase.
- Window 1 in runs 2 and 3 took 15 s against about 50 s in run 1: the first window's prompt and frames are identical across runs, so llama-server reused its cache. The other windows are not cached.
- Run 3 (no TTS) was not faster than run 2 (181.7 s against 165.4 s), and its uncached windows were as slow as run 1's (about 49 to 53 s). So TTS is not what slows the windows here; per-call time varies by about 10 s between runs and one run each does not separate that from noise. TTS adds about 2 s after the last window plus the work done in the background while later windows run.
- Session 26 measured the same model at 172.8 s (38.5 s per window) and session 29 at 221.5 s (about 52 s per window). Today's uncached windows (45 to 53 s) match session 29, not session 26. The cause of the session 26 speed is not established.
- Run 1 is the figure to quote for a cold start: 211.9 s, about 5.3x real time. Not measured: the 9B on this build, quality of the commentary or audio.


## 2026-11-03: edge-tts against Piper (session 32)

Clip hoco_40s.mp4 (40.2 s, 101.7 MB), style hype, default settings except `TTS_ENGINE`, Qwen3.6-35B-A3B UD-Q3_K_XL at `-c 8192` (llama-server b10679 Vulkan, started by hand), uvicorn restarted for each run, `benchmark.py` with `--log`. Piper 1.8.0 (piper-tts) with the `en_US-lessac-medium` voice, `PIPER_LENGTH_SCALE=0.9`, CPU only. Runs back to back in the order edge, piper, edge, piper; the model stayed loaded, so runs 2 to 4 had llama-server's prompt cache for window 1.

| Run | Engine | Total s | Analyze s | Synthesizing phase s | Avg LLM s per call | Quips (audio) | Spoken s | TTS failed |
|---|---|---|---|---|---|---|---|---|
| 1 | edge | 148.2 | 142.2 | 2.0 | 35.2 | 7 (6) | 23.8 | 1 |
| 2 | piper | 128.2 | 124.2 | n/a (under the poll interval) | 30.5 | 6 (6) | 17.9 | 0 |
| 3 | edge | 134.2 | 120.2 | 10.0 | 29.5 | 8 (8) | 33.8 | 0 |
| 4 | piper | 120.2 | 116.2 | n/a (under the poll interval) | 28.6 | 6 (6) | 17.5 | 0 |

TTS alone (the app's own `generate_audio_clip`, the same 7 fixed lines of 7 to 9 words, one at a time, no model running; two passes each, alternating):

| Engine | Pass | Per clip s | Total s | Spoken s |
|---|---|---|---|---|
| edge | 1 | 1.05, 3.61, 1.51, 1.06, 1.27, 1.55, 1.55 | 11.60 | 22.1 |
| piper | 1 | 1.87 (voice load), then 0.05 to 0.07 | 2.23 | 16.6 |
| edge | 2 | 0.80 to 1.07 | 6.13 | 22.1 |
| piper | 2 | 0.04 to 0.06 | 0.39 | 16.6 |

- Piper's synthesis cost is negligible next to the model: about 0.05 s per line after a one-time voice load of about 2 s on the first line, against 0.8 to 3.6 s per line for edge-tts (network). Total job time is dominated by the 4 uncached model calls (about 30 to 50 s each), so the job-time gap in the first table (148 and 134 s against 128 and 120 s) is mostly model-time variation between runs (analyze s differs by 20 s between the two edge runs), not TTS; TTS time in the pipeline overlaps with later windows, so only the part after the last window shows as "synthesizing" (2 s and 10 s with edge, not visible with piper).
- Run 1 lost one clip to edge-tts ("No audio was received", retried once, failed again): quip 7 had text only. Piper had no failures in 2 runs, 12 clips.
- Piper speaks about 25% less audio for the same text (16.6 s against 22.1 s), so its voice is faster even at `PIPER_LENGTH_SCALE=0.9`; the scheduler uses the measured duration, so overlaps are unaffected (0 overlaps in all 4 runs). The quips differ between runs (the model writes new lines each time), which is why "Spoken s" in the first table is not comparable between engines.
- Not measured: voice quality (subjective; the lessac voice is a flat, clear American voice, edge's GuyNeural is more expressive), other Piper voices, `TTS_ENGINE=piper` through the browser player, a wav in the mp4 export (export reads the file with ffmpeg, which decodes wav; the export tests use mp3).


## 2026-11-04: Kokoro (af_nicole) end to end, and Kokoro against edge-tts (session 39)

Kokoro 0.5.0 (`kokoro-onnx`, CPU onnxruntime), `kokoro-v1.0.onnx` (326 MB) with `voices-v1.0.bin`, voice `af_nicole`, speed 1.0, no gain. Job: hoco_40s.mp4 (40.2 s), hype, Qwen3.6-35B-A3B UD-Q3_K_XL at `-c 8192` started by `start.ps1` (llama-server on Vulkan and the backend share the machine), `benchmark.py`. One run, so run-to-run noise (about 10 s per call, see the 2026-11-03 sections) applies.

| Run | Engine | Total s | Extract / analyze / synth s | Quips (audio) | Spoken s | Overlaps | Shifting / Dropping / TTS failed |
|---|---|---|---|---|---|---|---|
| 1 | kokoro af_nicole | 215.1 | 6.4 / 204.7 / 4.0 | 6 (6) | 24.8 | 0 | 0 / 0 / 0 (counted by hand in the log) |

Seconds per line in the job (from the `TTS kokoro` log line), against the audio each line produced:

| Line t | 2.50 | 9.17 | 14.17 | 20.83 | 30.85 | 37.62 |
|---|---|---|---|---|---|---|
| Words | 10 | 9 | 9 | 9 | 7 | 6 |
| Synthesis s | 5.58 (includes the one-time model load) | 2.94 | 2.31 | 2.42 | 2.11 | 1.89 |
| Audio s | 4.95 | 4.69 | 4.07 | 4.07 | 3.50 | 3.52 |

So 1.9 to 2.9 s per line while llama-server is working, about 0.5 of real time, and 3 to 4 s extra once for the load. The model windows took 68, 46, 42 and 43 s (prompt 6000 to 6160 tokens). The benchmark script reads `logs/backend.log` but uvicorn writes its log to `backend.log.err` under `start.ps1`, so its Shifting/Dropping/TTS failed and token columns were n/a; the counts above are from the `.err` file (no Shifting, Dropping or TTS failed lines).

The app's tts_check lines (6 lines, 37 words), TTS alone, nothing else running, edge-tts GuyNeural +10% against Kokoro:

| Voice | Integrated LUFS (peak dBFS) | Audio s | Words/s (audio only) | Synthesis s per line |
|---|---|---|---|---|
| edge GuyNeural | -19.6 (-1.4) | 17.54 | 2.11 | 1.0 to 1.2 |
| kokoro af_nicole, full | -21.0 (-2.7) | 18.05 | 2.05 | 1.2 to 1.8 (3.8 for the first, model load) |
| kokoro af_nicole, int8 | -21.4 (-2.5) | 18.28 | 2.02 | 1.3 to 1.5 (3.9 for the first) |

- Loudness: nicole is 1.4 dB quieter than GuyNeural, under the 3 dB bar, so no gain is applied (`KOKORO_GAIN_DB=0`). Per line nicole varied -20.4 to -21.5, GuyNeural -18.3 to -21.3. The "whisper" is therefore not a level difference in LUFS; whether it sounds thin or breathy is a listening question (see not verified).
- Speech rate: nicole at speed 1.0 is 2.05 words/s of audio (the job: 50 words in 24.8 s, 2.02), the same as edge's 2.11 raw. CONVENTIONS' 1.8 words/s counts padding. Both are above 1.5, so `MIN_QUIP_GAP_SEC` (4.5) and the 10-word limit stay as they are; nothing was changed.
- int8 (92 MB) is not faster than the full model on this CPU (1.3 to 1.5 s against 1.2 to 1.8 s per line), is 0.4 dB quieter and 1.3% slower in speech. The full model stays the default; int8 listening was not done (no way to listen in the session).
- mp4 export path (acompressor, then loudnorm to -14 LUFS, then alimiter), applied to the six nicole clips of the job: speech goes from -21.4 to -22.1 LUFS to -14.4 to -15.0 LUFS (peaks -1.4 to -1.5 dBFS, +7 dB). The quietest 100 ms of each clip (breath and room floor) goes from -82.5 to -84.9 dBFS to -68.3 to -71.3 dBFS (+14 dB), so the floor sits about 54 dB below the speech and about 7 dB closer to it than before. That is far below audibility next to the ducked original (-14 dB); no breath-noise blow-up. edge's mp3 has digital silence between words (-180 dBFS), so it has no floor to lift. Measured on the clips, not by listening to the finished mp4.
- Phonemes (kokoro-onnx's default espeak-ng phonemizer): Fanum "fˈænəm", Labubu "lˈæbuːbˌuː", NPC letter by letter, unc "ˈʌŋk", cooked "kˈʊkt", aura farming "ˈɔːɹə fˈɑːɹmɪŋ". None looks wrong; misaki was not tried.

## 2026-11-05 02:24 (long clip: hoco2026, 327 s, Qwen3.6-35B-A3B)

### Environment

- Date: 2026-11-05 02:24
- Git commit: a32af2a plus the uncommitted benchmark.py timeout/first-partial change (committed afterwards)
- Model: Qwen3.6-35B-A3B-UD-Q3_K_XL with mmproj-Qwen3.6-35B-F16, llama-server on port 8090, LLM_CTX 8192 (the script queried 8080, which Docker holds, so its own model lookup failed)
- edge-tts: 7.3.1
- Python: 3.12.10
- OS: Windows-11-10.0.26300-SP0
- Settings (as loaded by this script from backend/.env; the server must have been started from the same folder): LLM_BASE_URL=http://127.0.0.1:8090/v1 (set by environment variable for the backend; the script printed the .env value), LLM_MODEL=local, LLM_TIMEOUT=300.0, LLM_ENABLE_THINKING=False, LLM_MAX_TOKENS=500, LLM_TEMPERATURE=0.8, WINDOW_SECONDS=10.0, FRAMES_PER_WINDOW=6, FRAME_WIDTH=896, MAX_QUIPS_PER_WINDOW=3, MIN_QUIP_GAP_SEC=4.5, TTS_ENGINE=kokoro, TTS_VOICE=en-US-GuyNeural, KOKORO_VOICE=af_nicole, KOKORO_SPEED=1.0, TTS_RATE=+10%, TTS_ENABLED=True, TTS_TIMEOUT_SECONDS=30.0, TTS_CONCURRENCY=1, TTS_START_STAGGER_SECONDS=0.3, TTS_RETRIES=1, MAX_SHIFT_SEC=2.0, MAX_VIDEO_SECONDS=1800.0

### Results

| Run | Clip (length / size) | Total s | Extract / analyze / synth s | Final status | Quips (total / audio / no audio) | Spoken s | Audio overlaps | LLM calls (incl. retries) / avg s / max s | Avg prompt / completion tokens | Shifting / Dropping / TTS failed |
|---|---|---|---|---|---|---|---|---|---|---|
| hoco2026_1080p30.mp4 | 326.6 s / 220.8 MB | 1397.1 | 12.1 / 1381.0 / 4.0 | completed | 53 / 53 / 0 | 226.2 | 0 | 33 / 41.1 / 63.4 | 5819 / 120 | 10 / 0 / 0 |

Style: hype.
Phase seconds come from polling every 2 s (about +/-2 s). Total is wall clock from upload accepted to the first poll that saw `completed`/`error`. Overlap = consecutive audio quips where timestamp + duration_sec exceeds the next timestamp by more than 0.05 s.
Window, token and Shifting/Dropping/TTS failed columns are from `backend.log.err`; n/a means the job was not found in the log.

Per-window LLM seconds:

- hoco2026_1080p30.mp4: 63.4s, 41.5s, 40.8s, 42.2s, 40.7s, 40.6s, 39.7s, 38.5s, 40.0s, 39.8s, 39.5s, 39.8s, 40.8s, 41.3s, 40.0s, 40.5s, 40.0s, 41.4s, 40.4s, 40.2s, 41.1s, 40.5s, 39.4s, 40.9s, 41.4s, 41.5s, 39.6s, 40.4s, 40.8s, 40.4s, 41.1s, 40.0s, 39.6s

Long-clip notes (hoco2026.MOV, labeled row above; the row is the 1080p copy, not the 6 GB original):
- Input: the original (4K 120 fps HLG HEVC, 6045 MB) is over the 2 GB cap, so a 1080p 30 fps SDR H.264 copy (220.8 MB) was made first with the same ffmpeg arguments as `transcode.py` (scratch folder outside the repo). That conversion took 537.8 s (about 0.6x real time) and is not in the row's Total; a real upload would add it when the file is accepted. Extract/prepare in the row is only the frame-extraction setup.
- Total 1397 s (23.3 min) for 326.6 s of video, about 4.3x real time; analyze 1381 s, synthesize tail 4 s (speech overlaps analysis).
- 33 windows, 33 LLM calls, no retries, no skipped windows. Seconds per call: 63.4 s for window 1 (cold), then 38.5 to 42.2 s (mean about 40.5 s) with no growth across windows.
- Prompt tokens per call: 5666 to 5864 (flat; the earlier-context summaries are bounded), completion 88 to 149. Highest prompt+completion about 6000 against LLM_CTX 8192.
- 53 quips, all with audio, 0 audio overlaps, 10 shifts, 0 drops, 0 TTS failures (Kokoro, `af_nicole`).
- First playable partial quip: 82.3 s after the job started (window 1 took 63.4 s, plus its TTS).
- Peak backend memory (python.exe, PeakWorkingSet64 read after the run and export, Kokoro loaded): 811 MB. llama-server and ffmpeg are separate processes and were not measured.
- Export with captions (`POST /api/jobs/{id}/export?captions=1`): 68.8 s to render, 127.2 MB output (1080p, 326.6 s).


## 2026-11-05 (session 46: where the time per LLM call goes, and llama-server flags)

Setup: Qwen3.6-35B-A3B-UD-Q3_K_XL + mmproj-F16, llama-b10679 Vulkan, `-c 8192 -np 1 -ngl 99 --jinja`, port 8090, hoco_40s.mp4 (4 windows, 6 frames at width 896), hype style, default settings, 2 runs per config on a warm server (the first call of run 1 also starts with an empty prompt cache). Per-call numbers from llama-server's `timings` object, now logged by `services/llm.py` (`prompt_n` = prompt tokens actually processed, `cache_n` = tokens served from the prompt cache, `prompt_ms`, `predicted_n`, `predicted_ms`).

Timing breakdown, baseline, calls 2+ (typical): 6150 prompt tokens in total = 3716 from cache + about 2440 processed (the 6 images and the window text); prompt processing 36 to 38 s (about 65 tokens/s), generation about 120 tokens in 6 to 8.5 s (about 16 tokens/s), wall 42 to 47 s. Prompt processing is about 82% of a call, generation about 17%.
- The system prompt is reused: call 1 of a fresh server has `cache_n=0` (6002 tokens, 60 s prompt, 74 s wall); every later call, including call 1 of the next job, has `cache_n=3716`. Only the images and per-window text are processed each time, and they cannot be cached. No fix needed.

| Config (flags added to the base command) | Run 1 mean s/call (all 4 / calls 2-4) | Run 2 mean s/call | vs baseline |
|---|---|---|---|
| baseline (defaults: `-b 2048 -ub 512`, `-fa auto`) | 53.0 / 46.0 | 44.1 | n/a |
| `-b 2048 -ub 2048` | 53.0 / 44.9 | 44.0 | 0% |
| `-fa on` | 49.0 / 43.4 | 42.6 | -3% (run 2), -8% (run 1, mostly a faster cold call) |
| `--cache-reuse 256` | 49.2 / 43.3 | 42.6 | -3% |

- No flag reaches the 10% bar on both runs, so none was adopted. All runs completed with no retries and normal quips.
- `-b` is already 2048 by default; the real change was `-ub 2048`. `--cache-reuse` is disabled by this build for multimodal models ("cache_reuse is not supported by multimodal, it will be disabled" in the llama-server log), so that row is a no-op and its difference is run-to-run noise.
- Caveat: the three trials ran against one backend process that was not restarted between them, so their backend log lines all landed in `trial_ub2048.backend.log.err` (jobs in order: ub2048, fa, reuse). Flags were confirmed only by the command line (llama-server prints no flash-attention line at its default verbosity).
- Conclusion: the cost is image prefill at about 65 tokens/s on this Vulkan build, which the flags tried do not change. Cutting it needs fewer or smaller image tokens (`FRAMES_PER_WINDOW`, `FRAME_WIDTH`), which this session did not touch because they affect quality.

## 2026-11-05 (session 47: why prefill is about 65 tokens/s, and a newer Vulkan build)

Hardware and placement (from llama-server startup log, `-lv 5`): AMD Radeon 860M iGPU (integrated, RDNA 3.5, shares system RAM; Vulkan reports 24394 MiB addressable), 15.6 GB system RAM, no NVIDIA GPU (no nvidia-smi). Build b10679 Vulkan (0.3.0-dev, Clang 20.1.8). Offloaded 41/41 layers; model buffer 15539 MiB on Vulkan0 (all MoE experts included, no `--n-cpu-moe` needed), 515 MiB host buffer; KV cache 160 MiB and recurrent state 63 MiB on Vulkan0; mmproj (vision encoder) runs on Vulkan0 ("CLIP using Vulkan0 backend"), 248 MiB compute buffer. Flash attention auto-enabled. Nothing is left on the CPU, so there is no offload setting to fix.

Is 65 tokens/s expected? Yes. The setup is already the best one available for this GPU: full offload, Vulkan is the right backend for AMD, and the iGPU is the limit (8 compute units, DDR5 memory shared with the CPU, Q3_K dequantization plus the vision encoder in the same prefill). A discrete NVIDIA card would be several times faster; this machine has none.

Candidate: official llama-b12131 Vulkan x64 (C:\AI\llama-b12131-bin-win-vulkan-x64, same flags as the baseline), hoco_40s.mp4, 2 runs:

| Build | Run 1 s/call (windows) | Run 2 s/call | Total s run 1 / run 2 | Prefill t/s (calls 2+) |
|---|---|---|---|---|
| b10679 (baseline, session 46) | 53.0 | 44.1 | 229 / 192 | about 65 |
| b12131 | 47.4 (70.1, 40.0, 37.6, 41.7) | 47.2 (40.8, 43.4, 54.1, 50.4) | 206 / 205 | about 70 to 78 (run 2 slowed to 58 to 62) |

- Run 1 improved 11% (mostly the cold first call), run 2 got 7% worse. The 25% bar is missed on both runs, so nothing was adopted. Both jobs completed with no retries.
- Not tried: the ROCm/HIP release (win-rocm-10.0) is aimed at discrete Radeon cards and this iGPU is unlikely to be a supported target; the task named Vulkan for AMD.


## Session 53: four frames per window (eval, not adopted)
35B UD-Q3_K_XL, hype, 5-clip set (20 windows), `eval_commentary.py --frames 4`, 896 px, llama-server b10679 on :8090 with `-c 8192`. Baseline (6 frames) from session 45, same prompt hash.

| | s/window | prompt tokens mean (max) |
|---|---|---|
| 6 frames, run A / B | 42.3 / 40.0 | 5707 (6358) |
| 4 frames, run 1 / 2 | 34.3 / 30.5 | 5131 (5574) |

Ratio 0.81 and 0.76. The 0.8x bar was missed by run 1, and the notable-line share fell from 21% to 8% (`docs/research/grounding.md`, session 53), so the default stays 6. Prefill remains about 65 tokens/s.

## 2026-11-13 (session 59: llama-server without `-ngl 99`, D20)
Portable zip built from the s59 branch (llama-server b10679 Vulkan, `-c 8192 -np 1 --jinja`, the launcher's own command line), `MANEFRAME_DATA_DIR` with hardlinked models, shorter_test.mp4, one job each, default settings (hype, kokoro). Dev PC: AMD Radeon 860M iGPU (15.6 GB RAM, no discrete GPU). "Main" = the launcher from main with `-ngl 99` in the same zip.

| Model | Setting | Total s | analyze s | LLM call s (prompt / completion tokens) |
|---|---|---|---|---|
| 35B UD-Q3_K_XL | `-ngl 99` (main launcher) | 90.9 | 84.2 | 84.2 (5967 / 160) |
| 35B UD-Q3_K_XL | no `-ngl` (new launcher) | 92.2 | 87.3 | 87.3 (5967 / 118) |
| 9B Q4_K_M | no `-ngl` (new launcher) | 102.6 | 98.1 | 98.1 (5967 / 200) |

- `load_tensors: offloaded 41/41 layers to GPU` for the 35B with `-ngl 99` and without it (`-lv 5` runs of the zip's llama-server with the launcher's arguments; the default log level does not print this line). The automatic fit projected 15839 MiB of 23111 MiB free and changed nothing, so the placement is the same on this PC. Load to listening: 36 s with `-ngl 99`, 33 s without.
- Design choice 1 rule: 92.2 s is 1.4% longer than 90.9 s (limit 10%), so the fallback was not built; D20 keeps the plain no-`-ngl` command. One job per setting, so differences of a few seconds are within run-to-run noise (the completion token counts differ).
- The 9B being slower than the 35B here is the iGPU (completion length and prefill), as in earlier sessions.

## 2026-12-01 (session 64: Burst 2 arms, local Q3 and Modal H200 bf16)
`eval_commentary.py --arm`, 5-clip set (20 windows per run), hype, 6 frames, 896 px budget, 2 runs per arm, one request at a time, commit `ddbeaf1925`. Times are measured by the eval script on the development PC; for Modal they include the network. Source: each run's `stats.json` in `eval/results/s64base1`, `s64base2`, `s64bf16_1`, `s64bf16_2`.

| Model, precision | Hardware, server | Run | s/window mean (min to max) | Cold start s | GPU seconds | GPU cost USD (per window) |
|---|---|---|---|---|---|---|
| Qwen3.6-35B-A3B UD-Q3_K_XL | dev PC, Radeon 860M, llama-server b10679 Vulkan, `-c 8192 -np 1 -ngl 99` | 1 | 44.8 (35.6 to 79.8) | - | - | - |
| same | same | 2 | 47.6 (39.8 to 69.4) | - | - | - |
| Qwen3.6-35B-A3B bf16, revision 345d467b11 | Modal H200 (us-east endpoint), vLLM 0.34.0 | 1 | 2.7 (1.6 to 10.5) | 236.1 | 310.1 | 0.390989 (0.003348) |
| same | same, warm | 2 | 2.6 (1.8 to 5.1) | 0.5 | 73.1 | 0.09223 (0.003304) |

- bf16 arm GPU cost, both runs: $0.483219 at $0.001261 per H200 second (Modal pricing page, 2026-12-01). Per window is the window time alone.
- Inside the bf16 cold start, from the server log: weights loaded in 32.81 s; engine init (profile, KV cache, warmup) 141.38 s.
- One-time weight download (Modal CPU function, 8 cores, 16 GiB, no GPU): 26 shards, 71,903,776,776 bytes in 247.5 s.
- Modal L4 arm (llama-server, UD-Q3_K_XL): not run, the image build failed; no time or cost.
- Billed by Modal (`modal billing summary`, month to date, read 2026-12-01 11:31 UTC, after the last app stopped; may still lag): metered $0.91 (deployed apps $0.66, ephemeral apps $0.13, network egress $0.13), credits -$0.78, egress allowance -$0.13, billed $0.00.
- Read again at 11:39 UTC: metered $0.81 (deployed apps $0.56, ephemeral apps $0.11, network egress $0.13), credits -$0.68, egress allowance -$0.13, billed $0.00. The two reads differ, so neither is final. No billed figure per arm was available: the per-app report showed only the 10:00 UTC hour.
- `modal billing report --show-resources`, hour from 10:00 UTC (the download run): network egress $0.12611272, CPU $0.03405842, memory $0.00957273.

## 2026-12-02 (session 66: teacher data, frame preparation and Modal H200 bf16)
`backend/scripts/teacher_data.py`, commit `8665c695f1`, hype, prompt hash `5d0d5557`, 6 frames per window, 896 px budget. Sources: `prep.jsonl`, `sessions.jsonl` and `report` in the output folder (outside the repo); numbers marked "memory log" come from a wrapper that logged the PC's free physical memory, every 20 s (5 s from 21:32 on).

**Frame preparation** (dev PC, 15.6 GB RAM; ffmpeg cut with the app's conversion, then `sample_window_frames`). Headline, the clean pilot run:

| Run | Workers | Segments / windows | Footage s | Wall s | Wall s per footage hour | Projected for all 298.2 min | Free memory at start / lowest seen |
|---|---|---|---|---|---|---|---|
| Pilot, 20:19 to 20:58 | 2 | 32 / 371 | 3686.8 | 2332.8 | 2277.8 | 3.145 h (limit 6 h) | 6.15 GB / 3.28 GB |

The rest (2 workers, 151 segments, 1432 windows) took three runs:

| Run | Segments | Footage s | Wall s | Source of the wall time | Free memory at start / lowest seen | Ended |
|---|---|---|---|---|---|---|
| 21:07:15 to 21:31:28 | 21 | 2247.9 | 1453 | memory log, start to last sample | 6.70 GB / 4.17 GB | killed by Claude Code, low memory |
| 21:32:40 to 22:55:17 | 76 | 7886.0 | 4957 | memory log, start to last sample | 4.55 GB / 2.37 GB | killed by Claude Code, low memory |
| 23:06:23 to 23:56:06 | 54 | 4072.1 | 2981.2 | prep.jsonl | 6.78 GB / 3.86 GB | finished |
| Sum | 151 | 14205.9 | 9391.2 | two of three runs log-derived | | 2379.9 s per footage hour |

- Pilot and rest together: 11724.0 s (3.26 h) for 17892.7 s of footage, partly log-derived. The wall time includes segments a killed run had started and the next run did again.
- Earlier attempts on the pilot, none of which wrote timing: 4 workers was killed by Claude Code for low memory (21 of 32 segments, later deleted; free memory not logged). 2 workers with Edge open: free 1.97 GB at start, 0.53 GB lowest, stopped by the 1.5 GB floor after 20 s. 1 worker with Edge open: 2.27 GB at start, 1.43 GB lowest, stopped by the floor after 20 s. Both floor runs finished 0 segments.
- In both logged kills the last free memory sample was far above the 1.5 GB floor (4.59 GB and 3.90 GB). The cause is not known.

**Teacher** (Qwen/Qwen3.6-35B-A3B bf16, revision 345d467b11, vLLM 0.34.0, one Modal H200, 4 segments in flight, `@modal.concurrent`):

| Part | Windows sent | Schema-valid | Failed windows | Cold start s | Ready to last reply s (s/window) | Mean request s | GPU s | USD at $0.001261 / at $0.001386 |
|---|---|---|---|---|---|---|---|---|
| Pilot | 371 | 371 (100.0%) | 0 | 272.4 | 168.0 (0.453) | 1.74 | 445.0 | 0.561102 / 0.616723 |
| Rest | 1432 | 1432 (100.0%) | 0 | 235.7 | 611.2 (0.427) | 1.63 | 851.1 | 1.073253 / 1.179643 |
| Total | 1803 | 1803 (100.0%) | 0 | | | 1.65 | 1296.1 | 1.634355 / 1.796365 |

- GPU seconds run from the first request to the recorded app stop, cold start included. CPU, memory and network are not in the cost.
- No failed calls, no retries, no call without the schema. Concurrency stayed at 4.
- `modal billing summary`, month to date: metered $1.10 before the session, $3.28 right after the second stop (may still lag), billed $0.00.

## 2026-12-03 (session 67: student training and conversion, Modal A100 80 GB)
`backend/scripts/cloud/modal_train.py`, DECISIONS D29. Student Qwen/Qwen3.5-9B, revision c202236235762e1c871ad0ccb60c8ee5ba337b9a; Unsloth 2026.11.13, torch 2.14.1 (cu130), transformers 5.17.0, peft 0.22.0, trl 1.15.0 (installed, the loop does not use it), accelerate 1.16.0, triton 3.8.0; `causal_conv1d` and `flash-linear-attention` not installed. LoRA rank 16, alpha 16, 248 modules, 43,278,336 trainable parameters, learning rate 2e-4, seed 67, micro-batch 1, effective batch 16. Sources: `sessions.jsonl`, `full_stats.json`, `full_log.jsonl`, `smoke.log`, `conversion.json` and `billing.json` in Downloads\maneframe_distill\student (outside the repo).

| Run | Steps | Mean s/step from step 3 | Tokens/s from step 3 | First step s | Load s | Validation pass s (235 windows) | In-function s | Peak GPU memory |
|---|---|---|---|---|---|---|---|---|
| Smoke | 20 | 21.119 | 5085.1 | 132.4 | 27.1 | 195.2, 144.2 | 939.1 | 57.8 GB |
| Full, 2 epochs | 196 | 21.714 | 4943.3 | 151.7 | 27.9 | 202.6, then 149.4 to 150.5 | 5871.4 | 57.8 GB |

- Tokens/s counts every token of the examples (text and image tokens). The first step includes the block compile.
- Projection from the smoke run: 2 epochs 5923.1 s (1.645 h), 1 epoch 3072.7 s (0.854 h). Limit 2.5 h, so 2 epochs ran. The projection leaves out the first step's compile and assumes every validation takes as long as the first.

| Validation loss at step | 0 | 25 | 50 | 75 | 100 | 125 | 150 | 175 | 196 |
|---|---|---|---|---|---|---|---|---|---|
| all 235 windows, 27,873 answer tokens | 0.8700 | 0.7406 | 0.7224 | 0.7108 | 0.7049 | 0.7058 | 0.7035 | 0.7003 | 0.7000 |

Train loss of single steps (16 windows each): step 1 0.8277, 25 0.7948, 50 0.7134, 75 0.7536, 100 0.6401, 125 0.6255, 150 0.5894, 175 0.6110, 196 0.6268.

| Step | Hardware | Seconds | GPU cost at $0.000694 / $0.000747 | Metered by Modal (GPU, CPU, memory, egress) |
|---|---|---|---|---|
| Base weights into the Volume, 19,306,310,880 bytes | CPU | 222.7 (image builds included) | none | $0.0361 |
| Version check | CPU | 35.3 | none | $0.0018 |
| Token counts and render check, 1803 rows | CPU | 548.0 | none | $0.0941 |
| Smoke | A100 80 GB | 962.7 | $0.6681 / $0.7191 | $0.9034 (GPU 0.7039) |
| Full run | A100 80 GB | 5923.0 | $4.1106 / $4.4245 | $5.6734 (GPU 4.4206, memory 0.6310, CPU 0.6218) |
| Merge, conversion and quantization, both GGUFs | CPU | 450.8 | none | $0.1515 |
| Sum | | GPU 6885.7 | $4.7787 / $5.1436 | $6.8603 |

- Seconds run from the launch of the command to the app stop. The full run's come from `modal app list` (created 01:31:35, stopped 03:10:18): Claude Code killed the local driver for low memory at about 02:33. The run was detached and finished all 196 steps.
- Metered figures are `modal billing report --show-resources` for 08:00 to 12:00 UTC, read at 11:52 UTC, and may still lag. The A100 line for one full hour is $2.69, which is $0.000747 per second. `modal billing summary`, month to date: metered $3.26 before the session, $10.13 after, billed $0.00.
- Dataset upload from the PC: 10,789 files, 1,058,724,577 bytes, 508.3 s.

**Files** (Q4_K_M by llama.cpp b10679, commit 50f068ffffc3e0e4c9c2e4139281c6075224f429, from bf16, no imatrix, `--no-mtp`; the vision side is the shipped `mmproj-F16.gguf`, sha256 f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f as in packaging/models.json, unchanged):

| File | Bytes | sha256 |
|---|---|---|
| student-9b-tuned-Q4_K_M.gguf | 5,629,109,024 | 2da527a4fd235287b9cf5473b695d59dcb6c2688a03ca3ab21fc036178a6409e |
| student-9b-base-Q4_K_M.gguf | 5,629,109,056 | 9af74cb994aed01731d82a62c5154c5f6fb7f41e32cd55c0fc4fcd3aa22ba3dc |

**Schema check** (dev PC, Radeon 860M, llama-server b10679 Vulkan with start.ps1's arguments, `-c 8192 -np 1 -ngl 99 --jinja`; the app's hype request through `llm._call`, 4 windows: 2 each from 2 validation segments, which are cut from one file; one request at a time; 2026-12-03):

| GGUF | Free memory at start | Load s | Schema-valid | s/window mean (each) | prompt_tokens from llama-server | Counted for training | Answer tokens |
|---|---|---|---|---|---|---|---|
| tuned | 8.15 GB | 17.9 | 4 of 4 | 63.3 (92.1, 53.5, 52.5, 55.1) | 6506, 6609, 6506, 6619 | 6504, 6608, 6504, 6618 | 107, 118, 119, 122 |
| base (untuned) | 8.26 GB | 9.7 | 4 of 4 | 61.1 (87.4, 56.8, 49.1, 51.0) | 6506, 6609, 6506, 6619 | same | 112, 160, 87, 96 |

- The schema is enforced by the server's grammar in the app's request, so a valid answer shows that the model loads and runs, not that the text is good. No failed call and no retry.
- The first window of each run has no cached system prompt. Four windows per file are too few to compare speed.

## 2026-12-03 (session 68: student eval runs, dev PC)
`eval_commentary.py --arm`, commit `51e1f4f56d`, clean tree, hype, prompt hash `5d0d5557`, 6 frames per window, 5-clip set (20 windows) from the prepared copies, llama-server b10679 Vulkan with start.ps1's arguments (`-c 8192 -np 1 -ngl 99 --jinja`), port 8077, shipped `mmproj-Qwen3.5-9B-F16.gguf`. Dev PC, 15.6 GB RAM, Radeon 860M; Edge, Docker Desktop, WSL and the Claude desktop app closed before the first run. Sources: the stats files in `eval/results/s68*` (git-ignored) and the driver's memory log in `eval/results/s68_server`.

| Arm | Run | Model file (bytes) | Windows | Failed | Schema-valid | Calls | Lines | s/window mean (min to max) | Prompt tokens | Free memory at server start |
|---|---|---|---|---|---|---|---|---|---|---|
| student_tuned | 1 | student-9b-tuned-Q4_K_M.gguf (5,629,109,024) | 20 | 0 | 20 | 20 | 60 | 43.9 (36.0 to 76.2) | 5346 to 6307 | 8.22 GB |
| student_tuned | 2 | same | 20 | 0 | 20 | 20 | 60 | 46.1 (37.1 to 59.2) | 5354 to 6316 | same server |
| student_base | 1 | student-9b-base-Q4_K_M.gguf (5,629,109,056) | 20 | 0 | 20 | 20 | 58 | 48.5 (37.8 to 84.8) | 5351 to 6382 | 8.26 GB |
| student_base | 2 | same | 20 | 0 | 20 | 20 | 59 | 42.5 (34.1 to 52.7) | 5367 to 6363 | same server |

- Schema-valid: the answer was sent with the JSON schema and ended with `stop`, which the server's grammar makes valid. Raw replies are not kept, so it was not parsed again.
- Peak working set of llama-server (sampled every 5 s over both runs of an arm): student_tuned 983,863,296 bytes (369 samples), student_base 984,993,792 bytes (372); the operating system's own peak counter 1,011,425,280 and 1,034,338,304. This is far below the model file, so it is not the memory the model needs; the likely reason is that the offloaded weights (`-ngl 99`) are not counted in the process working set, not checked. GPU memory from Task Manager was not recorded (integrated GPU, shared system memory). Lowest free memory sampled: 7.16 GB tuned, 7.05 GB base.
- Server ready after 15.7 s (tuned) and 9.8 s (base). Means of the two runs of one arm differ by 2.2 s (tuned) and 6.0 s (base), the first window of a server has no cached system prompt, and tuned always ran before base; the numbers do not show a speed difference between the arms. Speed is not part of any rule.
- The driver was started detached (WMI process creation) and both servers were stopped; no run was cut off or repeated.

## 2026-12-06 (session 71: b13042, Q3 and Qwen4, Burst 4 gate 1)
Measured 2026-12-08 on the dev PC (15.6 GB RAM, Radeon 860M). `eval_commentary.py --arm`, commit `83387a0864`, clean tree, hype, prompt hash `5d0d5557`, 6 frames per window at 896 px, 5-clip set (20 windows) from the prepared copies, one request at a time, one run per row, port 8077, start.ps1's arguments (`-c 8192 -np 1 -ngl 99 --jinja`, f16 KV cache). Q3 = Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf (16,845,511,648 bytes, the AppData copy backend\.env points at) with mmproj-Qwen3.6-35B-F16.gguf. Qwen4 = Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf (20,516,282,464 bytes) plus part 2 (11,520,258,240 bytes) and mmproj-F16.gguf (899,283,200 bytes), with `--lazy-mode on -ot per_layer_token_embd=CPU`. b10679 and b13042 (commit 90a6562cd) are the Vulkan builds. Edge and Docker Desktop closed; WSL see the notes. Free memory is the operating system's available physical memory, sampled every 5 s from server start to server stop. Sources: the stats files in `eval/results/s71_*` and the driver's logs in `eval/results/s71_server/` (git-ignored).

| Run | Model, build | Windows | Failed | Schema-valid | Calls | Lines | s/window mean (min to max) | Prompt tokens mean (max) | Completion tokens mean (max) | Load s | Free memory at server start, minimum |
|---|---|---|---|---|---|---|---|---|---|---|---|
| a q3_b10679 | Q3, b10679 | 20 | 0 | 20 | 20 | 59 | 39.6 (32.5 to 66.9) | 5706.5 (6321) | 114.8 (137) | 28.0 | 7.19 GB, 2.50 GB |
| b q3_b13042 | Q3, b13042 | 20 | 0 | 20 | 20 | 58 | 31.3 (23.6 to 50.8) | 5704.0 (6326) | 114.4 (141) | 27.3 | 6.04 GB, 1.99 GB |
| c qwen4_iq4xs | Qwen4 IQ4_XS, b13042 | 20 | 0 | 20 | 20 | 57 | 37.2 (28.4 to 57.0) | 5760.6 (6445) | 148.2 (180) | 32.3 | 7.58 GB, 1.09 GB |

- Run c was pinned with `--expect-gguf Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf`, the file name /v1/models reports for part 1. Runs a and b used the default Q3 check.
- Schema-valid: sent with the JSON schema and ended with `stop` (as in session 68).
- WSL: the Ubuntu distro started at 04:19:22, during run a (04:15:32 to 04:29:35), not by this session, and ran through run b (04:29:49 to 04:41:00; vmmemWSL about 430 MB after it). It was shut down (`wsl --shutdown`) before the Qwen4 runs. Run b's lower free memory at start is partly this.
- Qwen4 load check (separate start with `-lv 5`, b13042, same arguments): `load_tensors: offloaded 42/42 layers to GPU`; Vulkan0 model buffer 18,655.54 MiB, Vulkan_Host 333.44 MiB, CPU_Mapped 10,986.57 MiB (`per_layer_token_embd.weight`, lazy read enabled); KV cache 160.00 + 40.00 MiB at f16, so `-ctk/-ctv q8_0` was not needed; `--fit` (on by default in b13042) projected 19,075 MiB of 23,174 MiB free device memory and changed nothing. Ready after 34.7 s.
- Image tokens (task 4): prompt tokens per window, b minus a, range from -35 to +27, means -0.04% apart, under the 5% bar, so the log was not searched for image token counts. Both b13042 server logs (Q3 and Qwen4) print `image max tokens is capped to 2116 by default, the model supports up to 4096`; b10679 prints no such line. Nothing was changed.
- Context headroom (task 5), LLM_CTX 8192 minus (largest prompt + LLM_MAX_TOKENS 500): a 1371, b 1366, c 1247 tokens. App jobs below: Q3 8192 - (6170 + 500) = 1522, Qwen4 8192 - (6259 + 500) = 1433. Nothing was changed.

Full app job (task 6): `start.ps1` with LLAMA_SERVER_PATH (b13042), LLM_MODEL_PATH, LLM_MMPROJ_PATH, LLAMA_EXTRA_ARGS (Qwen4 only) and TTS_ENGINE=kokoro (af_nicole) from the environment, llama-server on port 8090 (backend\.env LLM_BASE_URL); then `benchmark.py --clips C:\Users\ryanp\Downloads\hoco_40s.mp4 --style hype --out logs\s71_app_<run>.md`, commit `83387a0`, with a headless Chromium 1255 page open on http://localhost:8000 during the job. start.ps1 opens the default browser (Edge) when it is ready; those Edge processes were ended at once (4 and 14 processes). start.ps1 printed the llama-server command with the Qwen4 flags appended. Free memory: before start.ps1, at job start (model loaded, Chromium open), and the minimum from start.ps1 to stop.

| Run | Model, build | Total s | Extract / analyze / synth s | Status | Quips (total / audio / no audio) | s/window mean (max), per window | Prompt / completion tokens (avg) | Shifting / Dropping / TTS failed | Free memory before, at job start, minimum |
|---|---|---|---|---|---|---|---|---|---|
| Q3 | Q3, b13042 | 181.5 | 6.1 / 171.4 / 4.0 | completed | 7 / 7 / 0 | 41.1 (52.9): 52.9, 35.8, 35.4, 40.3 | 6110 / 119 | 1 / 0 / 0 | 8.09, 3.88, 1.79 GB |
| Qwen4 | Qwen4 IQ4_XS, b13042 | 202.2 | 6.2 / 190.1 / 6.0 | completed | 7 / 7 / 0 | 46.1 (59.2): 59.2, 42.5, 39.8, 43.1 | 6170 / 159 | 2 / 0 / 0 | 8.23, 1.85, 0.37 GB |

- Both jobs: 4 LLM calls, no retries, no skipped windows, no audio overlaps; start.ps1 reached "running" 50 s after launch. Everything the session started (llama-server, backend, Chromium, start.ps1) was stopped after each job.

Gate 1 (DECISIONS D32): **PASS**. Qwen4 mean s/window over Q3 mean s/window on b13042 (runs c and b, unrounded window seconds): 743.5 / 20 = 37.175 s against 625.4 / 20 = 31.270 s, ratio 37.175 / 31.270 = 1.189, at most 1.25. The hoco_40s job through start.ps1 with Kokoro and a browser page open completed on Qwen4 (7 of 7 quips with audio). Free memory is recorded, not deciding: the Qwen4 job went down to 0.37 GB free. For comparison, b13042 against b10679 on Q3 (runs b and a): 31.270 / 39.615 = 0.789.

## 2026-12-08 (session 72: Burst 4 gate 2 runs)
Measured 2026-12-08 on the dev PC (15.6 GB RAM, Radeon 860M). `eval_commentary.py --arm` through the session's git-ignored driver (`eval/results/s72_server/run_arm.py`, the s71 driver plus a run-folder name and a host check), commit `a4ab5b58ea` (main after PR #26), clean tree, hype, prompt hash `5d0d5557`, 6 frames per window at 896 px, 5-clip set (20 windows) from the prepared copies, one request at a time, a fresh llama-server per run on port 8077, start.ps1's arguments (`-c 8192 -np 1 -ngl 99 --jinja`, f16 KV cache), llama.cpp b13042 Vulkan. Q3 = arm `q3_b13042`, Qwen3.6-35B-A3B-UD-Q3_K_XL.gguf (16,845,511,648 bytes, the AppData copy backend\.env points at) with mmproj-Qwen3.6-35B-F16.gguf, `--expect-gguf Qwen3.6-35B-A3B-UD-Q3_K_XL`. Qwen4 = arm `qwen4_iq4xs`, Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf plus part 2 (32,036,540,704 bytes together) with mmproj-F16.gguf and `--lazy-mode on -ot per_layer_token_embd=CPU`, `--expect-gguf Qwen4-35B-A3B-UD-IQ4_XS-00001-of-00002.gguf`. Run order alternates arms. Free memory is the operating system's available physical memory, sampled every 5 s from server start to server stop. Host state is checked by the driver before the server starts (Edge, Docker Desktop, a running WSL distro); it stops the run if any is found. Sources: the stats files in `eval/results/s72q3_1`, `s72qwen4_1`, `s72q3_2`, `s72qwen4_2` and the driver's logs in `eval/results/s72_server/` (git-ignored). No grounding numbers here: the lines are rated blind in MC-18.

| Run | Model, build | Start | Windows | Failed | Schema-valid | Calls | Lines | s/window mean (min to max) | Prompt tokens mean (max) | Completion tokens mean (max) | Load s | Free memory at server start, minimum | Edge / Docker / WSL |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 s72q3_1 | Q3 UD-Q3_K_XL, b13042 | 17:54:39 | 20 | 0 | 20 | 20 | 60 | 30.3 (24.9 to 44.2) | 5704.9 (6326) | 117.3 (127) | 25.2 | 8.02 GB, 2.50 GB | closed / closed / none running |
| 2 s72qwen4_1 | Qwen4 UD-IQ4_XS, b13042 | 18:05:44 | 20 | 0 | 20 | 20 | 58 | 40.1 (31.1 to 59.9) | 5747.2 (6379) | 143.6 (176) | 34.5 | 7.36 GB, 0.04 GB | closed / closed / none running |
| 3 s72q3_2 | Q3 UD-Q3_K_XL, b13042 | 18:20:19 | 20 | 0 | 20 | 20 | 60 | 32.2 (27.2 to 51.6) | 5708.9 (6318) | 119.8 (137) | 30.7 | 8.05 GB, 0.88 GB | closed / closed / none running |
| 4 s72qwen4_2 | Qwen4 UD-IQ4_XS, b13042 | 18:40:25 | 20 | 0 | 20 | 20 | 59 | 37.4 (29.9 to 58.7) | 5762.7 (6375) | 152.9 (199) | 32.6 | 8.08 GB, 0.03 GB | closed / closed / none running |

- Schema-valid: sent with the JSON schema and ended with `stop` (as in sessions 68 and 71).
- Edge was open at the start of the session (19 processes); it was closed at the owner's word before run 1. Docker Desktop was not running.
- A first attempt at run 4 (18:32:09) was stopped about 5 s into model load by Claude Code's background-shell low-memory reaper (not by llama-server or the eval): no window ran, no run folder was written, no process was left; its logs are kept as `s72qwen4_2_killed_*`. Before the rerun a WSL distro (Ubuntu) was running, started by another session on this PC; it was shut down (`wsl --shutdown`) at the owner's word, and run 4 started with none running.
- Another Claude Code session (Python cleanup on this PC) was active during runs 2 to 4 at times not recorded here (package installs, a test run, a Defender scan); it held heavy work during run 4. Free memory numbers of runs 2 and 3 may include its load.
- Peak llama-server working set (Windows, mmap pages not all counted): Q3 3.41 GiB both runs, Qwen4 6.56 and 6.55 GiB.

## 2026-12-08 (session 73: Burst 4 gate 2 verdict)
Owner rating of the s72 pool (MC-18), rated 2026-12-08 from the strip only in one sitting (DECISIONS D32), unblinded by `qwen4_pool.py report` on 2026-12-08. Arms: `qwen4_iq4xs` = Qwen4-35B-A3B-UD-IQ4_XS (two-part GGUF, mmproj-F16.gguf, `--lazy-mode on -ot per_layer_token_embd=CPU`) and `q3_b13042` = Qwen3.6-35B-A3B-UD-Q3_K_XL (mmproj-Qwen3.6-35B-F16.gguf), both llama.cpp b13042 Vulkan, eval runs from commit `a4ab5b58ea` (session 72 above). n = 80 lines, 40 per arm (4 per clip per run). Source: `logs/grounding/judge_check/s72/report.md` (git-ignored).

| arm | n | grounded | rate | Wilson 95% interval | yes / no / unclear | failure types (inv / pose / face / who / unread / named / untyped) |
|---|---|---|---|---|---|---|
| qwen4_iq4xs | 40 | 37 | 92.5% | 80.1% to 97.4% | 37 / 2 / 1 | 0 / 0 / 0 / 0 / 1 / 0 / 2 |
| q3_b13042 | 40 | 34 | 85.0% | 70.9% to 92.9% | 34 / 4 / 2 | 0 / 1 / 0 / 0 / 2 / 2 / 1 |

- Difference, qwen4_iq4xs minus q3_b13042: +7.5 points; Newcombe 95% interval -7.2 to +22.4 points.
- Gate 2 (D32): **PASS** (lower end > -20 points). The interval includes 0, so Qwen4 is not shown to be better. Decision: D34.
- Memory, recorded and not deciding: minimum free memory with Qwen4 was 0.37 GB in the s71 app job and 0.04 and 0.03 GB in the s72 eval runs (Q3 on b13042: 1.79 GB in the s71 app job, 2.50 and 0.88 GB in the s72 runs).

## 2026-12-09 (session 74: motion probe smoke, Burst 5)
Smoke measurement only, no move results (D35: probe answers stay hidden until the owner has labeled). Measured 2026-12-09 on the dev PC (15.65 GB RAM, Radeon 860M): Qwen4-35B-A3B UD-IQ4_XS (two-part GGUF, mmproj-F16.gguf), llama.cpp b13042 Vulkan, started with start.ps1's command from backend\.env (`-c 8192 -np 1 -ngl 99 --jinja --lazy-mode on -ot per_layer_token_embd=CPU`); `motion_probe.py probe --set dev --limit 2`, commit `9cb1a27f05` (clean tree), probe prompt hash `f9ef0838`, 6 frames per window at 896 px, one schema-constrained call per window, thinking off.

| window | clip, range | schema-valid | s/window | prompt tokens |
|---|---|---|---|---|
| d01 | hoco2026_01_opening, 0-10 s | yes | 26.3 | 2163 |
| d02 | hoco2026_01_opening, 10-20 s | yes | 22.3 | 2170 |

- 2 of 2 schema-valid; mean 24.3 s/window; server ready 28.5 s after start (polled /health).
- Free memory (Win32_OperatingSystem, sampled every 2 s): 6.08 GB at server start, 0.79 GB minimum. Edge closed, a WSL session running; below the brief's 7 GB bar, run at the owner's choice. The s/window may include paging.

## 2026-12-19 (session 75: motion dev runs before the labels, Burst 5)
Run measurements only, no move results (D35, D36: answers, facts and rule output stay hidden until the owner has labeled; nothing is scored yet). Measured 2026-12-19, 03:51 to 04:18, on the dev PC (15.65 GB RAM, Radeon 860M): `motion_probe.py` on the 20 dev windows, commit `ac201cfaee` (clean tree) for all five runs, Qwen4-35B-A3B UD-IQ4_XS (two-part GGUF, mmproj-F16.gguf), llama.cpp b13042 Vulkan, start.ps1's arguments (`-c 8192 -np 1 -ngl 99 --jinja --lazy-mode on -ot per_layer_token_embd=CPU`), probe prompt hash `f9ef0838`, facts_version `ef5ab268`, 6 frames per window at 896 px, thinking off, temperature 0.2. One llama-server for the four probe runs, ready 40.7 s after start (polled /health), no restart. **Every s/window figure: measured with other sessions running** (WSL sessions, Docker Desktop and Edge open; the owner's choice).

| Run | Input | Windows attempted | Schema-valid | s/window mean (min to max) | Prompt tokens mean (max) | Facts extraction s/window mean (max) | Free memory at run start, minimum |
|---|---|---|---|---|---|---|---|
| s75_base_r1 | 6 frames | 20 | 20 | 30.3 (21.3 to 43.3) | 2270.2 (2842) | none | 1.20 GB, 0.02 GB |
| s75_base_r2 | 6 frames | 20 | 20 | 5.8 (3.6 to 9.2), cached prompts | 2270.2 (2842) | none | 0.57 GB, 0.18 GB |
| s75_facts_r1 | 6 frames + facts text | 20 | 20 | 27.1 (20.1 to 33.1) | 2432.4 (3024) | 1.54 (2.32) | 0.75 GB, 0.00 GB |
| s75_facts_r2 | 6 frames + facts text | 20 | 20 | 4.7 (3.8 to 7.0), cached prompts | 2432.4 (3024) | 1.72 (2.11) | 0.13 GB, 0.00 GB |
| s75_facts_rule | OpenCV only, no LLM | 20 | 20 (rule answer for 60 of 60 lion-windows) | no LLM call | none | 1.40 (1.88) | 8.34 GB, 8.22 GB (llama-server stopped) |

- Run 2 of each arm is not a cold timing: the server kept run 1's prompts in its prompt cache and evaluated 4 prompt tokens per call (40 of the 80 calls, server log). Use run 1 for s/window.
- The facts text adds 162.3 prompt tokens per window on average (facts run 1 minus base run 1; about 100 was planned).
- s/window is the LLM call only; frame sampling and facts extraction come on top, as in session 74.
- Free memory (available physical memory, sampled every 2 s) was 2.57 GB before llama-server started, far below the 7 GB target; minimum over the session 0.00 GB (rounded to 2 decimals). Base run 1 against facts run 1 is therefore not a clean speed comparison.
- Sources: `logs/motion/runs/s75_*/run.json`, `logs/motion/s75/` (driver, server and memory logs), all git-ignored.

## 2026-12-19 (session 76: video input at 1 fps, dev runs before the labels, Burst 5)
Run measurements only, no move results (D36, D37: answers stay hidden until the owner has labeled; nothing is scored yet). Measured 2026-12-19, 05:47 to 06:01, on the dev PC (15.65 GB RAM, Radeon 860M): `motion_probe.py probe --set dev --video 1fps`, commit `e0738702af` (clean tree) for all three runs, Qwen4-35B-A3B UD-IQ4_XS (two-part GGUF, mmproj-F16.gguf), llama.cpp b13042 Vulkan, start.ps1's arguments plus `--video-fps 1` (`-c 8192 -np 1 -ngl 99 --jinja --lazy-mode on -ot per_layer_token_embd=CPU --video-fps 1`), probe prompt hash `f9ef0838` (the baseline's), thinking off, temperature 0.2. Per window one H.264 clip (896 px wide, 1 fps, no audio) as one `input_video` part. Two server starts, both planned: one for the smoke check (ready after 55.5 s), a fresh one for the two runs (ready after 42.4 s), so that the smoke windows are not in run 1's prompt cache; no crash. **Every timing and memory figure: measured with other sessions running.**

| Run | Windows attempted | Schema-valid | s/window mean (min to max) | Prompt tokens mean (max) | Clip prep s/window mean (max) | Clip bytes mean (min to max) | Free memory at run start, minimum | llama-server working set mean, max |
|---|---|---|---|---|---|---|---|---|
| s76_video_smoke (`--limit 2`) | 2 | 2 | 29.6 (24.4 to 34.9) | 1852.5 (1853) | 1.11 (1.24) | 473,812 (461,933 to 485,691) | 0.39 GB, 0.01 GB | 1.50 GB, 5.35 GB |
| s76_video_r1 | 20 | 20 | 24.3 (15.0 to 37.4) | 1849.2 (2413) | 0.99 (1.29) | 458,010 (219,120 to 734,745) | 0.27 GB, 0.03 GB | 0.82 GB, 4.35 GB |
| s76_video_r2 | 20 | 20 | 7.1 (3.9 to 17.3), mostly cached prompts | 1849.2 (2413) | 0.74 (0.98) | 458,010 (219,120 to 734,745) | 0.51 GB, 0.27 GB | 1.14 GB, 1.44 GB |

- The build accepts video for this model. `llama-server --help` (b13042) lists `--video-fps N` (default 4.0), `--video-timestamp-interval N` (default 5000 ms) and `--video-ffmpeg-dir DIR` (default: search in PATH). The last one was not needed, ffmpeg and ffprobe are on PATH.
- `--video-fps 1` has no effect here: for Qwen3-VL projectors the b13042 source fixes the rate at 2 fps (`mtmd_video_config_init`, tools/mtmd/mtmd.cpp) and the model's rate wins over the flag (`mtmd_helper_video_seq::configure`, mtmd-helper.cpp), but it never takes more frames than the file has. The clips are therefore encoded at 1 fps, one frame from the middle of each second (checked on d01, d14 and d20 against the source frames: 0.47 s, 1.47 s and so on). The server stamps those frames 0 s, 1 s and so on, about half a second early.
- 1 fps is confirmed by the prompt tokens: 10 frames give 5 merged pairs, 280 image tokens each at 896x326, plus 452 text tokens = 1852 (measured 1852 on d01). 2 fps would be 10 pairs. On average 421 tokens per window fewer than the six stills of session 75 (2270.2).
- Run 2 is not a cold timing: 16 of its 20 calls evaluated 4 prompt tokens (prompt cache, server log). The 5 s windows d04, d08, d12 and d16 were evaluated again (891 to 1227 tokens, 13.9 to 17.3 s); why was not looked into. Use run 1 for s/window. It is not a clean speed comparison with session 75 (other sessions running, different free memory).
- s/window is the LLM call only, including the server's own ffmpeg decoding; clip prep comes on top.
- Free memory (available physical memory, sampled every 2 s) was 3.34 GB before the first server start and 6.44 GB before the second; minimum over the session 0.00 GB (rounded to 2 decimals), while the first server was loading. The working set is far below the model's size on disk, so it is not the model's full footprint. This is not the clean memory measurement s70 skipped.
- Sources: `logs/motion/runs/s76_*/run.json`, `logs/motion/s76/` (driver, server and memory logs, video_flags.txt), all git-ignored.

## 2026-12-22 (session 77: motion dev runs scored, Burst 5)
First scores against the owner's move labels (MC-19, 2026-12-21), dev set only (20 windows, 60 lion-windows), with `motion_probe.py score`. No new probe run, no model, no llama-server. The LLM runs are Qwen4-35B-A3B UD-IQ4_XS on llama.cpp b13042 (s75 at commit `ac201cfaee`, s76 video at `e0738702af`; s75_facts_rule uses no model); timings: sessions 75 and 76. A hit: the probe names the owner's main move exactly, on lion-windows whose main move is one of the 9 movement classes. A false move: a movement class named where the owner labeled still or asleep, or empty. The 15 test windows were not scored or probed.

| run | hit rate (moving lion-windows) | false moves (still or asleep, or empty) | off stage, left out | no answer |
|---|---|---|---|---|
| s75_base_r1 | 10 of 51 = 19.6% (Wilson 95% 11.0% to 32.5%) | 2 of 6 = 33.3% (Wilson 95% 9.7% to 70.0%) | 3 | 0 |
| s75_base_r2 | 9 of 51 = 17.6% (Wilson 95% 9.6% to 30.3%) | 3 of 6 = 50.0% (Wilson 95% 18.8% to 81.2%) | 3 | 0 |
| s75_facts_r1 | 14 of 51 = 27.5% (Wilson 95% 17.1% to 40.9%) | 3 of 6 = 50.0% (Wilson 95% 18.8% to 81.2%) | 3 | 0 |
| s75_facts_r2 | 14 of 51 = 27.5% (Wilson 95% 17.1% to 40.9%) | 3 of 6 = 50.0% (Wilson 95% 18.8% to 81.2%) | 3 | 0 |
| s75_facts_rule | 10 of 51 = 19.6% (Wilson 95% 11.0% to 32.5%) | 1 of 6 = 16.7% (Wilson 95% 3.0% to 56.4%) | 3 | 0 |
| s76_video_r1 | 11 of 51 = 21.6% (Wilson 95% 12.5% to 34.6%) | 2 of 6 = 33.3% (Wilson 95% 9.7% to 70.0%) | 3 | 0 |
| s76_video_r2 | 9 of 51 = 17.6% (Wilson 95% 9.6% to 30.3%) | 2 of 6 = 33.3% (Wilson 95% 9.7% to 70.0%) | 3 | 0 |

Against s75_base_r1 (`--against s75_base_r1`):

| run | difference (points) | Newcombe 95% (points) | false moves, difference (lion-windows) | dev +20 check |
|---|---|---|---|---|
| s75_base_r2 | -2.0 | -17.1 to +13.3 | +1 | no |
| s75_facts_r1 | +7.8 | -8.6 to +23.8 | +1 | no |
| s75_facts_r2 | +7.8 | -8.6 to +23.8 | +1 | no |
| s75_facts_rule | +0.0 | -15.5 to +15.5 | -1 | no |
| s76_video_r1 | +2.0 | -13.8 to +17.6 | +0 | no |
| s76_video_r2 | -2.0 | -17.1 to +13.3 | +0 | no |

- **Gate (D35, baseline run 1 above 65% stops the burst): 19.6%, go on.**
- **Dev +20 check: no arm reaches the test run** (D39). The check is on run 1; run 2 is reported and agrees.
- Named moves on the dev set (owner labels, lion-window counts, as printed): super snaps 6, 3 blinks 3, heartbeats 3, 7-star 6, head set 6, sleeping lion 3, waking lion 6, other (see note) 12.
- Sources: `logs/motion/labels.csv`, `logs/motion/runs/s75_*` and `s76_*` (`score_vs_s75_base_r1.md`; the baseline's own row in `s75_base_r1/score.md`), git-ignored.

## 2026-12-22 (session 78: export audio with a short source sound track)

A real 10 s clip with 4 s of sound exported 4.02 s of audio before the export change (4.017125 s, `pytest backend/tests/test_export.py -k after_the_source_sound`), and 10 s with the line audible after it. Audibility was not checked by ear.

## 2026-12-23 (session 80: real frame times; laptop, OpenCV 5.0.0)

Generated 20 s clips, two 10 s windows, 6 frames each. Error is the time read from the frame's brightness against its label; the constant-rate row shows the reading's own error (0.137 s).

| clip | frames before | worst error before | frames after | worst error after |
|---|---|---|---|---|
| 30 to 15 fps at 10 s | 10 of 12 | 2.842 s | 12 of 12 | 0.137 s |
| 30 to 10 fps at 10 s | 9 of 12 | 4.072 s | 12 of 12 | 0.120 s |
| 15 to 30 fps at 10 s | 12 of 12 | 3.096 s | 12 of 12 | 0.137 s |
| constant 30 fps | 12 of 12 | 0.137 s | 12 of 12 | 0.137 s |

- `hoco_40s.mp4`, 24 frames, three runs each: before 7.2, 5.73, 5.16 s; after 6.4, 5.69, 5.35 s. `motion_track` over the whole clip: before 9.49, 8.36, 7.59 s; after 8.41, 8.17, 7.78 s.
- 300 s 1080p clip made from it, 30 fps to 150 s and then 15 fps, one run, windows at 10, 140, 200 and 280 s: before 0.6, 0.5, 0.5, 0.9 s (wrong times; 5 of 6 frames in the last); after 0.7, 0.8, 2.6, 1.8 s (6 of 6 in each).
- Old and new code on ten constant-rate clips (mp4 at 30 and 29.97 fps, mov, H.264 and MJPEG avi, `hoco_40s.mp4`, `shorter_test.mp4`): sampled frames and motion boxes identical.

## 2026-12-23 (session 81: browser smoke check)

`npm run test:smoke` locally, twice in a row: 4 passed each time, 31.3 s and 42.1 s by Playwright. CI `browser` job (PR #40, first run): 1m45s, 4 passed with no retry.

## 2026-12-23 (session 82: voice service that hangs)

Hanging fake client, 20 lines one after another, all waits scaled to 1/100 (throwaway script outside the repo): before 40 calls, 12.77 s; after 4 calls, 1.28 s. Scaled, not the real service.

## 2026-12-23 (session 84: action probe on long videos; laptop, other projects may have been building)

Generated `testsrc2` 1920x1080 30 fps H.264 clips, one process at a time, main and branch alternating.

| measure | main, three runs (s) | branch, three runs (s) |
|---|---|---|
| `compute_crop_box`, 40 s | 1.17, 1.16, 1.13 | 1.16, 1.17, 1.15 |
| `compute_crop_box`, 320 s | 8.27, 7.48, 7.57 | 4.60, 4.32, 4.38 |
| `motion_track`, 320 s clip, 300 to 315 s | 8.57, 11.34, 12.33 | 6.20, 7.57, 6.61 |

- The 30 probe frames were identical between main and branch on both clips. Seeks: 0 on 40 s, 29 on 320 s.

## 2026-12-23 (session 86: tracking background reused by 9:16 exports; laptop, other projects may have been building)

A 40 s 1920x1080 30 fps `testsrc2` H.264 clip (libx264, no audio) joined 8 times with `-stream_loop 7 -c copy` to
320 s. One process at a time, main and branch alternating, three rounds. Each process ran `compute_crop_box`, then
`render_export` 9:16, no captions, 15 s cuts at 60, 150 and 300 s. Throwaway script outside the repo. Seconds.

| measure | main, rounds 1, 2, 3 | branch, rounds 1, 2, 3 |
|---|---|---|
| `compute_crop_box` | 17.56, 15.70, 37.63 | 23.00, 15.54, 15.44 |
| export 60 to 75 s | 20.35, 25.42, 39.61 | 11.02, 5.97, 6.92 |
| export 150 to 165 s | 21.15, 25.35, 27.90 | 8.12, 5.25, 9.55 |
| export 300 to 315 s | 21.56, 20.19, 28.46 | 7.45, 7.95, 6.81 |

- `compute_crop_box` timings are noisy. The added work (30 tracking grays and the median), timed alone on 30 random 1080p frames, took 0.352, 0.273, 0.261 s.
