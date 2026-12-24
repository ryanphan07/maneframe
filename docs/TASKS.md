# Maneframe roadmap (v0.1.0 shipped 2026-10-28; v0.2.0 tagged 2026-11-04; the documents describe v0.4.0)

Design decisions are in `docs/DECISIONS.md`; what is implemented is in `docs/STATE.md`.

## Maintenance mode (2026-11-13)
The documents describe v0.4.0 ([latest release](https://github.com/ryanphan07/maneframe/releases/latest)); Phase 4's bursts 1 to 5 below are closed; the Parked list stays parked.
v0.4.0 adds: a second start opens the running copy, lines that could not fit are listed with the reason and the last line is no longer cut off, volume and mute apply to the commentary, and a running clip can be cancelled.
It also adds: fixes for phone clips with uneven frame rates or short sound tracks, faster long clips and repeat 9:16 exports, and clearer full-disk messages.
And: downloads survive repeated drops, a system proxy no longer breaks the app, and other websites can no longer use the app or its language model.

Parked (pick up from here):
- Humor and commentary quality: pool_s40 verdict about 2/5 for every group (`docs/research/grounding.md`, Phase 1 below).
- A cheaper facts call (`docs/research/grounding.md`, arm b).
- Streaming upload, option 3 (`docs/research/large_uploads.md`; needs owner sign-off, changes the upload route).
- Code signing (DECISIONS D15).
- A real 4K H.264 clip through the conversion path (Phase 2, "H.264 size and HDR").
- HEVC fallback player in a real browser (MC-4).
- The 5 s polling fallback in a browser (the WebSocket-drop spec passes; a manual browser look is not done).
- Open manual checks: MC-2, MC-3, MC-4, MC-6, MC-20 to MC-26 (`docs/MANUAL_CHECKS.md`).

## Phase 4: measurement, then perception (started 2026-11-29)
Numbered bursts, each ending in reviewed PRs. Cloud compute for evals and training only (D21). Only measured numbers.
Committed:
- Burst 1 (s61): check the grounding judge against the owner: 60 already-judged lines, stratified by clip and verdict, rated blind; bands in D22. Result: kappa 0.25, D22 fix band. s62: rubric v4 checked on a fresh owner sample (D23): kappa 0.34, fix band, so Burst 2 is owner-rated (D25).
- Burst 2 (s63 tooling, s64 runs, s65 close): CLOSED 2026-12-01, nothing wins (D27). Local baseline (35B Q3) and bf16 (Qwen3.6-35B-A3B, vLLM, Modal H200) are both 26 of 30 grounded (86.7%), difference +0.0 points, Newcombe 95% interval -18.2 to +18.2; the D25 rule could not have fired at that baseline. Owner failure types had no pose lines. The Modal L4 timing arm is dropped, not measured. Details: `docs/research/grounding.md` Session 64.
- Burst 3 (distillation, redefined by D27; s65 triage and scoping, s66 teacher data, s67 training and conversion, s68 eval runs and pool, s69 close): CLOSED 2026-12-03, no win (D31). Tuned 9B 29 of 40 grounded (72.5%), untuned 9B 34 of 40 (85.0%), 35B 26 of 30 on Dec 1 (86.7%). Rule A fails (-12.5 points, Newcombe 95% interval -29.8 to +5.6); rule B fails for the tuned student (-14.2, -31.5 to +5.8). Tuning did not help and is not shown to be worse. The app keeps its models; no retraining, no 4B. Details: `docs/research/distillation.md` sections j to m.
- Burst 4 (Qwen4 on the dev laptop, D32; s71 launch support and gate 1, s72 eval runs and pool, s73 close): CLOSED 2026-12-08, Qwen4 adopted on the dev laptop (D34). Gate 1 passed (1.19 times Q3's s/window); gate 2 passed: Qwen4 UD-IQ4_XS 37 of 40 grounded (92.5%), Q3 UD-Q3_K_XL 34 of 40 (85.0%), both b13042, difference +7.5 points, Newcombe 95% interval -7.2 to +22.4 (lower end above -20). backend\.env on the dev laptop now runs Qwen4; the packaged app keeps Qwen3.6 and b10679. Details: docs/BENCHMARKS.md session 73.
- Burst 5 (motion, D35; scoping in docs/research/motion.md, s70): COMMITTED 2026-12-09, CLOSED 2026-12-22 with no arm for the test run (D39). s74 tooling (scripts/motion_probe.py: windows, label page, probe, scorer), s75 done as D36 (2026-12-19): the two baseline dev runs, OpenCV movement facts (approach 3, scripts/motion_facts.py) with two dev runs and one facts_rule run, all before the labels and not scored. s76 done as D37 (2026-12-19): `probe --video 1fps` (approach 5, video input) with two dev runs, also before the labels and not scored; the clean memory measurement skipped in s70 is still not done (other sessions were running). s77 done (2026-12-22): owner labels (MC-19) in, all dev runs scored; baseline 19.6% so the 65% gate is open, but no arm passed the dev +20 check (BENCHMARKS session 77), so there is no s78 test run and the test windows stay unprobed. The trained classifier (approach 4) is a separate later burst.
Optional later work (was Bursts 3 to 5, lost its reason in D27): pose dataset and classifier (LLM pose labels, about 150 owner-labeled test frames, ONNX export, the classifier as the facts arm under the usual rule), motion watcher and named moves.
Not doing: TypeScript conversion, the lion dance team pilot (until a quality win ships), Gemini free tier.

## Done
- Upload validation, job store, WebSocket progress, background pipeline with cleanup of job files.
- Motion-based crop and windowed frame sampling with OpenCV.
- Vision-LLM commentary through an OpenAI-compatible endpoint (llama-server, multimodal), with tolerant JSON parsing and constrained output.
- edge-tts synthesis with retries, and server-side scheduling so audio never overlaps.
- React player: blob-URL video, quip queue, ducking while a clip plays, seek and pause handling.
- Limits as settings, ETA in progress messages, safety and robustness fixes.
- Benchmark script and results (`docs/BENCHMARKS.md`), browser playback check, demo GIF and video.

## Direction
The goal is a better product for real users: lion dance teams turning performance clips into shareable posts. Honesty rules stay: no canned LLM text, no fake audio.

## Phase 1: shareable output and commentary quality
- mp4 export (done, session 21): the video with the commentary audio mixed in and optional burned-in captions; `GET /api/jobs/{id}/export.mp4`. Session 34: quips normalized and the original ducked deeper (verify report). Follow-ups: try it on a real clip (done on hoco_40s and a phone cut), progress for long renders. Output size options (done, session 49): `aspect=9:16` (first version: static motion-box crop, 1080x1920 or source height, captions in the lower third; session 51: automatic per-segment framing, crop window that follows the motion or the whole frame over a blur, captions placed off the performers) and `start`/`end` trim, with controls next to "Download video"; rendered on hoco_40s (35B, hype): 9:16 full clip 10.7 s, 9:16 15 s trim 6.8 s. Not done: other aspect ratios, a manual framing override, upload to social apps.
- Commentary quality (groundwork done, session 22): glossary (DRAFT, needs owner review), `seen` continuity across windows, styles (hype, deadpan, broadcast) and `scripts/eval_commentary.py`. Session 36-38: eval set, blind grounding review and four arms (none beat the baseline); the owner's glossary and examples are in the prompt (session 38: grounding unchanged at about 55% (rubric v3 judge; owner agreement kappa 0.25, D22), about 25% slower; named-move lines are the new risk). Session 45: arm r2 (arm r rules plus a micro-motion ban) was not a winner (51% against 52%, unread lines 20 to 4 but named-move and pose errors rose; see grounding.md). Still to do: a cheaper facts call, a short commentary glossary if more prompt room is needed.

- Humor arm s (session 39, eval only): slang and pop-culture voice, `backend/scripts/eval_arms/s_slang.txt`. Grounding 68% against 53% on a 30-line drift sample (`docs/research/grounding.md`); the owner humor sheet `logs/grounding/owner_humor/pool_s39/` is superseded by the single pool_s40 sheet (see arm s2). Fixed rule: arm s replaces `hype.txt` only if the owner mean on its lines is at least 0.7 above the anchors in the same sheet and grounding is no more than 10 points below the drift sample. Session 54 verdict: owner mean 1.88 against anchors 2.10, not a winner; `hype.txt` unchanged.
- Humor arm s2 (session 40, eval only): arm s with a rotating per-window option list (`--rotate-terms backend/scripts/eval_arms/s_terms.txt`, rules `s2_slang.txt`): references in 38% of lines (arm s 1%), slang repeats about 5x fewer, grounded 55% against 50% on the drift sample. The owner rates ONE sheet, `logs/grounding/owner_humor/pool_s40/` (25 arm s, 25 s2, 10 anchors; replaces pool_s39). Rules are in `docs/research/grounding.md` (session 40); Session 54 verdict: owner mean 2.36 against anchors 2.10 (needed 2.80), not a winner; `hype.txt` unchanged and the rotation stays eval-only. The pool_s38 sheet is rated.

- Labeling tool (done, session 25): moment labels in the player, stored by video hash in `data/labels/`, CSV download. Session 27: `GET /api/labels.csv` exports all labeled videos without a live job; label files keep the filename and duration. Follow-up, use the labels as eval ground truth in `scripts/eval_commentary.py`: done for timing (D41, D51), untested on a real labels export. Using labels for anything beyond timing (which move, quality, notes) is not done.

## Phase 2: speed and robustness
- 9B vs 35B-A3B throughput table (`FRAME_WIDTH` 640, `FRAMES_PER_WINDOW` 4, `WINDOW_SECONDS` 20, optionally `llama-server -np 2`).
- Sequential crop sampling (done, session 23): the crop-box probe reads its 30 frames in one forward pass; 5.9 s to 1.8 s on hoco_40s.mp4. `sample_window_frames` (done, session 27) seeks once per window and reads forward: identical frames on hoco_40s.mp4 (24 frames), extraction 9.7 s to 5.3 s.
- Progressive results (D4 option C): done in session 28.
- Per-call timing (done, session 46): `services/llm.py` logs llama-server's `timings`. 82% of a call is prompt processing (about 2440 image/window tokens at 65 tokens/s; the 3716-token system prompt is cached from call 2); `-ub 2048`, `-fa on` and `--cache-reuse` (disabled for multimodal) each gave 3% or less, so no flag adopted (`docs/BENCHMARKS.md`). Further speed needs fewer image tokens, a quality decision (session 53 measured 4 frames per window: 0.76 to 0.81x time, grounding -3 points, notable lines 21% to 8%; not adopted, default stays 6).
- Prefill speed (done, session 47): diagnosed, not a setup problem. The Radeon 860M iGPU runs everything (41/41 layers, KV, experts, mmproj) on Vulkan, so about 65 tokens/s is the hardware limit. A newer official Vulkan build (b12131) changed s/call by -11% and +7%, not adopted (`docs/BENCHMARKS.md`). Faster needs fewer image tokens or a discrete GPU.
- Phone clips (done, session 23; session 34: a real 4K 120 fps HDR iPhone cut ran end to end, conversion capped at 1080p/30 fps and tone-mapped, 25+ min down to about 1 min): HEVC, other codecs OpenCV may not decode and clips with rotation metadata are transcoded to upright H.264 (session 27: as the job's first step, not in the upload request). Session 34 ran a real HEVC phone cut end to end; that is the only real phone clip so far. The player falls back to `GET /api/jobs/{id}/video` when the browser cannot decode the local file (session 27); untested with a real HEVC clip in a browser.
- Export hardening (done, session 23): filter graph via `-filter_complex_script`, quip inputs as relative paths (300 quips tested), and the browser no longer buffers the mp4 (`POST /api/jobs/{id}/export` renders, then the download is a plain link).
- Hardening and tests (done, session 29): transcode progress and timeout, frame-sampling edge cases, Vitest frontend tests, progressive results run live.
- Smaller items: show dropped quips as skipped (done, D40); keep the volume setting while a clip ducks the video (done); offline TTS (done in session 32 as `TTS_ENGINE=piper`; D3; session 39 added `TTS_ENGINE=kokoro` with af_nicole; model files in the git-ignored `models/kokoro/`, setup in the README).

- Large uploads (`docs/research/large_uploads.md`): a 5 min iPhone 4K clip is 6 GB. Option 1 done and tested: a Content-Length above MAX_UPLOAD_MB plus 1 MiB is a 413 before the body is read, and the client checks the file against `max_upload_mb` from `/api/styles` first. Option 3 (streaming upload with a higher cap) is open and needs owner sign-off because it changes the upload route.
- H.264 size and HDR (done, session 43): an H.264 upload whose long side is above `TRANSCODE_MAX_SIDE` or that is HLG/PQ HDR goes through the same conversion; frame rate alone is no trigger. Tested on tiny generated clips (over max side, HLG, 1080p30 untouched); not run on a real 4K H.264 clip.

## Phase 3: distribution (done: v0.3.0, v0.3.1 and v0.4.0)
Local only, no hosted service (D6). Packaging is a portable Windows zip (D10), model chosen at first run (D11), data in %LOCALAPPDATA%\Maneframe (D12).
- Done (s55): `scripts/package.ps1` builds the zip; `packaging/` holds the launcher and Start Maneframe.bat. Models were placed by hand.
- Done (s56): first-run chooser and downloader (`packaging/models.json`, Hugging Face, resume, sha256), Change model.bat.
- Done (v0.3.0, 2026-11-10): the zip released, ffmpeg downloaded at first run (D18), MC-8 and MC-9 run on two PCs.
- Done (v0.3.1, 2026-11-13): the launcher no longer passes `-ngl 99` (D20); load failures explained; every GPU listed; MC-10 passed.
- Done (v0.4.0, s95): a release is prepared with one command, `scripts/release.ps1` (D64).
- Parked: code signing (D15), auto-update, voice options beyond edge-tts (D7).

## Out of scope
Auth, persistence or a database, a multi-user queue, S3 or presigned uploads, Docker, deployment, an MCP server, an analytics dashboard.
