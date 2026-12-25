# Design decisions

Design decisions and the reasoning behind them. Add new entries at the bottom with a date.

## 2026-10-28

### D1. Long clips are a goal (10+ minutes), not a 60/90 s cap
- Processing clips longer than 10 minutes is a goal. The 60 s limit was a temporary MVP guard, not a product decision.
- Consequences, measured on the 9B model: about 54 s per LLM call (docs/BENCHMARKS.md; a 40 s clip took 299 s, about 7x real time), so a 10 minute clip would be roughly 70 minutes: extrapolated, untested. The 35B-A3B model will differ; measure it.
- Windows are independent apart from the two previous quips, so length scales linearly and memory stays flat (frames are sampled per window).
- Limits become settings: `MAX_VIDEO_SECONDS` (default 1800) and `MAX_UPLOAD_MB` (default 2048). They are guards against accidents, not promises of speed.
- Open risks for long jobs (tracked in docs/TASKS.md): one failed window currently fails the whole job after possibly 40 minutes of work (consider per-window retry or skipping with a logged gap); no persistence, so a server restart loses the job; progress needs an ETA to be tolerable; the README demo should use a short clip.

### D2. Models: develop on Qwen3.5-9B, use Qwen3.6-35B-A3B for real runs
- Defaults and docs must work with either; nothing may hard-code model behavior. Timing numbers in docs are labeled with the model they were measured on (9B so far).
- Prompt and word/gap calibration must be re-checked on the 35B before declaring quality done.

### D3. TTS provider and fallback
- Today: edge-tts only (unofficial Microsoft endpoint, needs internet, broke once with 403). On any failure the quip is kept as text with no audio and the UI shows a notice. This is honest and already implemented.
- Options considered:
  1. Keep edge-tts only, text-only fallback (current). Zero work; demo depends on internet and an unofficial endpoint.
  2. Add an offline provider (Piper is the usual choice: local, free, decent quality, Windows binaries available) behind `TTS_PROVIDER`. Moderate work; makes the app fully local, which matches "local-first" and removes demo-day risk.
  3. Windows built-in SAPI via pyttsx3: trivial, but robotic and weak for a comedy demo.
- Recommendation: do option 1 now, finish and ship the MVP, add option 2 after v0.1.0. Revisit if edge-tts breaks again. Nothing here changes the job API: `audio_url` stays nullable.
- Status: deferred until after v0.1.0.

### D4. Long-job strategy
A 10+ minute clip is one job of about 60 windows. Today one failed window fails everything and nothing is shown until the end.
- A. Keep all-or-nothing (current). Simple and honest, but a late failure wastes up to 45 minutes.
- B. Skip a failed window after one retry, log it, and tell the user which time ranges have no commentary ("skipped 2 of 60 parts"). Small change; still honest because the gap is reported, not faked. Changes the earlier "a failed window ends the job" rule.
- C. Progressive results: synthesize each window as it finishes and let the UI show and play commentary while the rest processes. Best UX for long clips; changes the job result API (partial results) and the player. Larger change.
- Recommendation: B now, C after v0.1.0.

## 2026-10-28 (later)

### D4 decision: A
- Keep all-or-nothing for v0.1.0. Revisit B (skip a failed window after one retry, report the gap) and C (progressive results) after release.

### D5. License
- MIT, copyright "Ryan Phan 2026".

## 2026-10-29

### D4 decision (revised): B
- Supersedes "D4 decision: A". The project goal is now real users (see docs/TASKS.md), and losing up to 45 minutes of work to one bad window is not acceptable for them.
- Policy: a window that fails is retried once, then skipped and logged. An unusable model reply is already retried once inside `analyze_window`; other failures (transport, timeout) get one more attempt in `commentary.analyze_window_with_retry`; frames that cannot be sampled are retried the same way. Worst case for a hung model is two timeouts per window.
- The result carries `skipped` (list of `{start, end}` seconds) and `total_windows`; the job message reads "Commentary ready, skipped n of m parts" and the player lists the skipped ranges. Nothing is invented for a skipped range, so the honesty rule holds.
- A job where every window fails still ends in `error`, with the category message of the last failure. A job where no window failed but no quips were produced is also still an error.
- Option C (progressive results) stays in phase 2.

### LLM_JSON_SCHEMA fallback
- If the server answers HTTP 400 while `LLM_JSON_SCHEMA` is on (some servers reject `response_format`), that one call is retried once without it and a warning is logged. Other statuses and a second 400 propagate. The setting itself is not changed.


### D4 skip limits (2026-10-29, session 21)
- Skipping must not hide a broken run. The job fails immediately, without retry, when the model server is unreachable (connection refused, DNS, dropped; a timeout is not, since a slow server is retried and skipped like any other failure). It also fails as soon as more than half the windows are skipped, or 3 windows in a row are skipped. The error shown is the category message of the last failure.
- Constants: `MAX_CONSECUTIVE_SKIPS` in `commentary.py`; the half rule is computed from `total_windows`.


## 2026-11-04

### D6. Phase 3 is local only
- Distribution work in phase 3 stays local: no hosted service, no accounts, no uploads to a server we run.

### D7. Default voice stays edge-tts
- The default TTS voice stays edge-tts. The owner prefers it over Piper and finds both robotic; other voice options are still to be explored.

## 2026-11-05

### D8. Workflow: session branches, PRs and CI
- Decision: each Claude Code session works on its own branch and ends with a PR. GitHub Actions runs the backend tests (windows-latest) and the frontend test, lint and build (ubuntu-latest) on every PR and on pushes to main. The owner reviews a bundle (PR, handoff, commits, diff, CI result, local re-run) and merges with a merge commit.
- Alternative considered: commit to local main and let the owner push (the workflow through session 49).
- Why: the planning chat reviewed only the handoff, never the diff, and test results were the session's own report.
- Tradeoff: one push and a CI wait per session, and session branches are visible in the public repo. Merge commits, not squash, keep the one-logical-change-per-commit history.

## 2026-11-05 (later)

### D9. Automatic framing for the 9:16 export
- Decision: the 9:16 export frames each clip automatically: a fixed-size crop window that follows the motion over time, or, when the action is wider than that window for much of the clip, the whole frame scaled to the 9:16 width with a blurred copy filling above and below. Captions are placed where they do not cover the performers. There is no user framing control.
- Alternative considered: one static crop box per video (the first 9:16 version), or a user-chosen framing option in the export controls.
- Why: the static box cut out performers who spread apart, and teams want a usable post in one click.
- Tradeoff: the automatic choice can be wrong for a clip and there is no manual override yet; tracking adds export time.


## 2026-11-09

### D10. Distribution as a portable Windows zip
- Decision: Maneframe ships as a zip with a private Python and its packages, the prebuilt frontend, the llama.cpp Vulkan llama-server and a Start Maneframe.bat. Unzip and double-click; no Python, Node, git or ffmpeg needed.
- Alternative considered: a setup script run on a git clone; an Inno Setup installer with a PyInstaller-frozen backend.
- Why: lion dance team members are not developers, and a zip has the fewest moving parts that can fail on someone else's machine.
- Tradeoff: Windows SmartScreen warns on first run (no code signing), the zip is large, Windows only, and updating means downloading a new zip.

### D11. Model chosen at first run
- Decision: on first run the launcher detects RAM and GPU memory, recommends Qwen3.6-35B-A3B or Qwen3.5-9B, lets the user override, and downloads the chosen model from Hugging Face into the data folder with a checksum check. Models are never bundled in the zip.
- Alternative considered: always the 35B; always the 9B; bundling a model in the zip.
- Why: team laptops vary; the 35B needs about 16 GB of memory, the 9B runs on less, and keeping models out of the zip keeps it small and avoids redistributing model files.
- Tradeoff: one more first-run step and a 7 to 16 GB download; the recommendation can be wrong; the 9B has not been tuned with the current prompt.

### D12. App data in %LOCALAPPDATA%\Maneframe
- Decision: models, uploads, labels and logs live in %LOCALAPPDATA%\Maneframe (overridable with MANEFRAME_DATA_DIR); the unzipped app folder holds only the program.
- Alternative considered: everything inside the unzipped folder.
- Why: the model survives unzipping a newer version, and the app folder can sit anywhere, including read-only locations.
- Tradeoff: deleting the app folder leaves the data behind, so the README must say where it is and how to remove it.

### D13. Model recommendation uses RAM only
- Decision: the first-run chooser recommends Qwen3.6-35B-A3B when Windows reports at least 15 GB of total RAM, else Qwen3.5-9B. GPU memory is shown on the chooser screen but not used.
- Alternative considered: also recommending the 35B at 16 GB of GPU memory, as specified for s56.
- Why: llama.cpp reports an integrated GPU's shared memory, not dedicated memory (23.8 GB on the development PC with 15.6 GB of RAM), so a GPU rule would recommend a 16.5 GB download to laptops that cannot run it.
- Tradeoff: a PC with a large discrete GPU but less than 15 GB of RAM is offered the 9B; the user can still type 35.

## 2026-11-10

### D14. Missing Visual C++ runtime: detect and explain
- Decision: the zip does not bundle the Visual C++ runtime. When llama-server cannot start because a DLL is missing, the launcher says which runtime to install and gives Microsoft's official installer link.
- Alternative considered: copying the runtime DLLs next to llama-server.exe (app-local deployment).
- Why: no redistribution setup and nothing extra to keep up to date in the build; most Windows PCs already have the runtime.
- Tradeoff: a user without it installs one Microsoft package once before the first run.
- Superseded by D17.

### D15. First releases are unsigned
- Decision: the zip is published without code signing. The README and Read me first.txt explain the Windows warning ("Open File - Security Warning" or SmartScreen) and how to avoid it by unblocking the zip before extracting.
- Alternative considered: buying a code-signing certificate or signing service before the first release.
- Why: no cost before anyone outside the team has used the app.
- Tradeoff: users who download the zip see an "unknown publisher" warning, which some will not get past.

### D16. Reconnect a slow download
- Decision: when a model download averages under 5 MB/s over 30 s, the launcher closes the connection and resumes with a new request (Range), at most 5 times per file, then keeps the connection it has. These reconnects do not count against the 3 error retries.
- Alternative considered: keeping one connection until it fails (s56 behavior).
- Why: on 2026-11-10 one Hugging Face connection ran at 1.8 MB/s for 29 minutes on a 1 Gbps line; the next connection ran at 67 MB/s.
- Tradeoff: on a line that is really slower than 5 MB/s, the launcher reconnects 5 times for nothing (a second or two each).

### D17. Visual C++ runtime is bundled with the zip
- Decision: the zip carries msvcp140, msvcp140_1, vcruntime140 and vcruntime140_1 next to python.exe and llama-server.exe (app-local deployment, copied by `scripts/package.ps1` since s55). Supersedes D14.
- Alternative considered: D14 as written: no runtime in the zip, and a launcher message pointing to Microsoft's installer when a DLL is missing.
- Why: it was already built and tested that way (MC-8), and teammates on a fresh PC get no missing-DLL error.
- Tradeoff: the bundled copies are the build PC's versions and are not updated by Windows Update; each new zip carries whatever the build PC has.

### D18. ffmpeg is downloaded at first run, not bundled
- Decision: the zip contains no ffmpeg executable. On first run the launcher downloads the pinned imageio-ffmpeg wheel (the version in backend/requirements.txt) from PyPI, checks its sha256, extracts the ffmpeg executable into the data folder and passes it to the backend as FFMPEG_PATH. Running from the repo is unchanged.
- Alternative considered: bundling the binary with the GPL v3 text and the corresponding source attached to each Release; or an LGPL ffmpeg build without libx264.
- Why: the imageio-ffmpeg binary is a GPL v3 build; not distributing it removes the source-offer obligation, keeps the exact binary already tested, and makes the zip smaller.
- Tradeoff: one more first-run download that depends on PyPI; if it cannot be downloaded the launcher stops with a message, like a failed model download.

### D19. mutagen stays in the zip
- Decision: mutagen (GPL-2.0-or-later, used to read audio durations) stays in the portable zip. Its licence text is in THIRD_PARTY_NOTICES, its complete source ships unchanged as .py files, and THIRD_PARTY_NOTICES\INDEX.txt says so.
- Alternative considered: replacing it with a permissively licensed duration reader.
- Why: mutagen is pure Python, so the zip already carries its source; Maneframe's own code is MIT (GPL-compatible) and public. No code change or re-test needed.
- Tradeoff: the zip as a whole is distributed on GPL-compatible terms; a closed-source build would have to replace mutagen.

## 2026-11-13

### D20. llama-server fits the model to the GPUs itself
- Decision: the launcher no longer passes `-ngl 99`; llama-server's automatic fit decides how many layers go to each GPU and keeps the rest in RAM. If llama-server still exits while loading, the launcher reads the end of llama-server.log and, for an out-of-memory error, tells the user to choose the smaller model with Change model.bat.
- Alternative considered: keeping `-ngl 99` and restarting without it only after a failed load.
- Why: in MC-9 (2026-11-13) the 35B failed to load with `-ngl 99` on a laptop with 32 GB of RAM, an Intel iGPU and an 8 GB RTX 4060 (Vulkan out of device memory); the same files loaded with the automatic fit.
- Tradeoff: llama.cpp chooses the split, so speed can differ from `-ngl 99`; measured on the development PC in s59.

## 2026-11-29

### D21. Cloud compute for evals and training only
- Decision: the app stays local (D6). Cloud services are used only by eval and training scripts: Modal for GPU jobs driven from the command line (llama-server, training) and OpenRouter for hosted models. Only clips the owner has cleared for sharing are sent. No Gemini free tier.
- Alternative considered: Colab notebooks or free student GPU services; running every eval on the development PC.
- Why: the development PC has no discrete GPU (prefill about 65 tokens/s on the Radeon 860M, BENCHMARKS session 47), which caps model size and eval speed; scripted command-line services keep runs repeatable without notebooks or manual steps.
- Tradeoff: cloud numbers are not a user's speed, so each is labeled with service, GPU and date; runs cost money, with a budget per burst.

### D22. The grounding judge is checked against the owner before Phase 4 evals rely on it
- Decision: the owner rates 60 already-judged lines blind, from the same strips the judge saw. Primary number: Cohen's kappa between owner and judge on grounded (yes) against not grounded (no or unclear), with a bootstrap 95% interval (2000 resamples, seed 61). Bands, fixed before any rating: kappa >= 0.6 and interval lower end >= 0.4: trust the judge. Kappa 0.4 to 0.6, or >= 0.6 with a lower end below 0.4: use the judge, and label every judge-based result with the kappa and its interval. Kappa < 0.4: Burst 2 waits until a rubric v4 is written from the disagreements and checked on a fresh owner sample. Reported but not deciding: three-class kappa, the confusion matrix, agreement per judge verdict, disagreements by failure type, and the judge's agreement with itself on lines it judged twice.
- Alternative considered: three-class kappa as the primary number; trusting the judge on the session 38 check.
- Why: every arm decision counts unclear against a line, so the yes / not-yes split is where judge errors change outcomes; the session 38 check was 20 lines under rubric v2.
- Tradeoff: about an hour of owner rating; 60 lines leave an interval of roughly +/-0.2, so a borderline result is reported as borderline, not resolved.

## 2026-11-30

### D23. Rubric v4 and a second, fresh judge check
- Decision: the s61 check gave kappa 0.25 (bootstrap 95% interval 0.03 to 0.46) on grounded against not grounded, D22's fix band. Rubric v4 (docs/research/rubric_v4.md) is written from the owner's disagreements and notes, and the judge becomes fresh Claude Code subagents that see only the rubric, the line and its strip, in two independent passes. v4 is checked on 60 lines the owner has not rated, stratified by clip and rubric v3 verdict (seed 62), leaving out the s61 sample and the session 53 four-frame lines (their strips came from un-tone-mapped originals). Pass A is the judge's call and D22's bands apply unchanged. If v4 also lands below 0.4, rubric work stops: the Burst 2 quality comparison is rated by the owner on a blind pool of 30 lines per arm, without the LLM judge.
- Alternative considered: judging the s61 lines again with v4 (in-sample, so optimistic: reported, not deciding); a fresh sample of 40 (about 15 minutes less rating, but a wider interval that makes the trust band nearly unreachable); dropping the LLM judge now.
- Why: on 12 of the 20 lines the judge called unclear the owner said yes, mostly stances and visible events; the judge also changed its own call on 22 of 90 re-judged lines. A self-contained rubric and independent passes target both; a fresh sample keeps the check honest.
- Tradeoff: about another hour of owner rating; v4 leans toward yes when the frames fit, so v4 grounded rates are not comparable with v3's.

### D24. Burst 2 judging and cloud arm setup
- Decision: if the s62 check lands in the trust or caveat band, every Burst 2 arm (local baseline, Modal L4, OpenRouter full precision) is judged in one shuffled packet by two fresh subagent passes with the s62 setup (claude-sonnet-5-5, docs/research/judge_prompt_v4.txt, rubric v4); pass A decides, pass B is reported as judge noise. The local baseline is re-run from the same commit as the cloud arms rather than taken from older pools. The OpenRouter arm pins full-precision (bf16) providers with no fallback and data collection denied, and records the provider that served each call. Cloud code is eval-only (D21).
- Alternative considered: pass A only (cheaper, judge noise unseen); counting a line grounded only when both passes say yes (filters flips, but that combined judge was never checked against the owner); reusing older pool lines as the baseline.
- Why: past arm gaps were as small as 1 point, so the judge's own noise has to be visible next to the arm difference; a fresh baseline from the same commit removes prompt and code drift from the comparison.
- Tradeoff: double the judge tokens; one more local run.

## 2026-12-01

### D25. s62 result and the owner-rated Burst 2 comparison
- Decision: the s62 check gave kappa 0.34 (bootstrap 95% interval 0.11 to 0.55) for rubric v4 pass A against the owner on 60 fresh lines, D22's fix band, so under D23 rubric work stops and the LLM judge is not used for Burst 2; D24's judging clause does not apply. Burst 2 quality is rated by the owner on a blind pool of 30 lines per rated arm: the local baseline and the OpenRouter arm, which runs qwen/qwen3.6-35b-a3b at fp8 (no provider serves bf16; labeled fp8, not full precision) with provider routing {quantizations: ["fp8"], allow_fallbacks: false, data_collection: "deny", require_parameters: true}. The Modal arm serves the same GGUF on other hardware, so it is timed and costed, not rated. Each rated arm's 30 lines are 6 per clip, 3 from each of its 2 runs (seed 64), shuffled together and rated from the strip only. Rule fixed before rating: the fp8 arm wins clearly only if its grounded rate (yes against no or unclear) is at least 15 points above the baseline's and the 95% interval of the difference (Newcombe) excludes 0; otherwise nothing wins. Speed is not part of this rule: a hosted API's time is not comparable with the PC's.
- Alternative considered: Qwen3.8-27B at bf16 or fp16 (full precision, but a different model, and the bf16 endpoint is batch-only); no OpenRouter arm; 50 lines per arm (narrower interval, about 40 more minutes of rating); the old rule of +10 points on each run (15 lines per run is noise); a rubric v5.
- Why: fp8 of the same model isolates quantization better than a different model at bf16; at 30 lines per arm only a large gap is distinguishable, which matches the gate's "wins clearly"; D23 fixed that rubric work stops after a second fix band.
- Tradeoff: fp8 is not full precision, so an fp8 loss does not rule out a gain at bf16; the rule detects only gaps of about 25 points; about an hour of owner rating.

### D26. The full-precision arm runs on Modal at bf16
- Decision: the rated quality arm runs Qwen/Qwen3.6-35B-A3B at bf16 (full precision) with vLLM on one Modal H200, paid from the owner's Modal credit, instead of OpenRouter fp8. Everything else in D25 holds with that arm in place of the fp8 arm: 30 lines per rated arm, the same rule, the Modal L4 arm timed and costed, not rated. If the bf16 deployment cannot serve the eval's requests within this session's limits, the arm falls back to D25's OpenRouter fp8 setup, labeled as such, after the owner buys the credit.
- Alternative considered: OpenRouter fp8 (tooling built; about $5.80 out of pocket; not full precision); bf16 on one H100 80 GB (weights of about 70 GB leave little room for the cache).
- Why: bf16 is the full-precision test Burst 2 asked for, the owner's $30 monthly Modal credit covers it, and frames go only to Modal, which the owner already cleared.
- Tradeoff: new, untested serving code (vLLM image, a roughly 70 GB weight download, multimodal settings), so the session is longer and may fall back; vLLM differs from llama.cpp in serving as well as precision, so a bf16 win also mixes in the serving stack.

### D27. Burst 2 result; Maneframe moves to distillation
- Decision: Burst 2's verdict is "nothing wins": base_local and modal_bf16 are both 26 of 30 grounded (86.7%), difference 0.0 points, Newcombe 95% interval -18.2 to +18.2. The D25 rule could not have fired: at a baseline of 86.7% the largest possible gain is 13.3 points. Reading: quantization made no difference this test could detect, and on the owner's ratings grounding is already high (8 of 60 lines not yes, none for pose), so the result does not show a pose-perception bottleneck and the gated pose work loses its reason. Maneframe's next work is distillation: the 35B writes commentary for the owner's training footage, a smaller Qwen vision model is fine-tuned on it with LoRA on Modal, quantized to GGUF for llama-server, and rated blind by the owner on the 5 eval clips, which are never trained on. The pose classifier and motion watcher become optional later work. The Modal L4 timing arm is dropped, not measured.
- Alternative considered: the pose classifier as planned (an image model on LLM pose labels with about 150 owner labels; the same shape as the owner's GC Wrapped classifier, and aimed at an error the owner did not find); humor work (the product's named weakness, but no training); stopping Maneframe builds.
- Why: neural model training is the resume gap no other planned project fills; fine-tuning a generative model is a different skill from the owner's other classifier; it needs no hand labels and reuses the arm and rating tooling; a smaller model that holds up would let Maneframe run on laptops that cannot fit the 35B.
- Tradeoff: new, untested training and conversion code (multimodal LoRA, GGUF conversion). A smaller dense model may be no faster than the 35B-A3B, which uses about 3B parameters per token, so only memory is an expected gain. Every decision rule must be able to fire at a grounding baseline near 87%.

### D28. Distillation design (owner's answers to distillation.md section i)
- Decision: about 5 h (1800 windows) of kept footage, spread evenly over events with one per-event cap; practice counts as one event under the same cap; files with no event note and anything from Homecoming 2026 are never used. Teacher: Qwen3.6-35B-A3B bf16 on a Modal H200 (vLLM), after a 1 h pilot. Student: Qwen3.5-9B first; the 4B only as a later attempt if the 9B works and budget allows. Style: hype only, with the app's full system prompt in every example. Every schema-valid teacher window is a training example; failed windows are dropped. Budget: about $15 of the owner's $30 monthly Modal credit for teacher plus training, and a training attempt stops at 3 GPU hours. Evaluation: rule A as in distillation.md g; rule B with a margin of 20 points and 40 lines per student arm, plus 10 of the owner's Dec 1 35B lines shuffled back into the pool as drift anchors (about 90 owner minutes in all). The trained weights are for the owner's own use only; sharing them needs a new decision and the consent of the people in the footage.
- Alternative considered: 2 h (local, thin) or 10 h (about twice the training time); a local Q3 teacher (free, 2 to 3 nights); the 4B first; all three styles (3x teacher cost); margin 15 with 60 lines per arm (about 120 minutes), or no anchors; owner-filtered teacher lines (hours of rating); shareable weights.
- Why: 5 h spread over about 30 events gives variety within the budget; bf16 and Q3 rated the same (D27), so the faster teacher wins; the 9B is the only student whose whole path already runs in the app; hype matches the rated baseline; anchors check that the owner's standard did not drift between Dec 1 and the new rating.
- Tradeoff: about 13% of teacher lines are imperfect and the student learns them; 11 minutes or so per event is thin for any single event; with 40 lines rule B passes only when the student is about as good as the 35B; the anchors are 10 lines and catch only a large drift.

## 2026-12-03

### D29. Student training and conversion recipe (s67)
- Decision: Unsloth (pinned versions) on one Modal A100 80 GB, bf16 LoRA on the language model only (vision encoder and projector frozen, so the shipped mmproj stays valid), loss on the assistant answer only, rank 16, alpha 16, learning rate 2e-4, 2 epochs, seed 67, after a 20-step smoke run. Merge to bf16, convert and quantize to Q4_K_M with llama.cpp b10679 (the app's build), and build the untuned 9B through the same steps so s68 compares tuning, not two quantizers.
- Alternative considered: plain transformers + peft + trl (no patched internals, but slower and no documented Qwen3.5 vision recipe); an H100 (faster, about 1.7x the price per second); a LoRA GGUF served with llama-server --lora (no merge, adapter support for this architecture unverified); comparing against Unsloth's published Q4_K_M.
- Why: Unsloth documents Qwen3.5 vision LoRA and is faster, which matters under the 3 GPU hour stop; a frozen vision side keeps the app's mmproj; one quantization pipeline for both arms removes a confound.
- Tradeoff: Unsloth patches transformers internals, so failures are harder to read; rank 16 and 2 epochs are untuned defaults; the untuned control is our own Q4_K_M, not the file users download today.

### D30. Student eval runs and rating pool (s68)
- Decision: two eval runs per student arm on the 5-clip set by the s64 path (eval_commentary.py, prepared copies, hype prompt hash 5d0d5557, llama-server b10679 with start.ps1's arguments): student_tuned (student-9b-tuned-Q4_K_M.gguf) and student_base (student-9b-base-Q4_K_M.gguf, the untuned control from the same pipeline, D29), both with the shipped mmproj-F16.gguf. One blind pool of 90 lines under neutral ids: 4 lines per clip per run per arm (40 per arm, seed 68) plus 10 anchors, 2 per clip, drawn with seed 68 from the 30 base_local lines the owner rated on Dec 1. Rule A (student_tuned against student_base: at least 15 points and the Newcombe 95% interval above 0) and rule B (student_tuned minus the 30 Dec 1 base_local ratings: lower end of the Newcombe interval above -20 points) as in distillation.md g; B is also reported for student_base, not deciding. Drift: if 3 or more of the 10 anchors move between yes and not yes from their Dec 1 verdict, the report flags possible drift and marks rule B as not reliable; rule A is unaffected, since both student arms are rated in one sitting.
- Alternative considered: re-rating all 30 base_local lines (B from one sitting, about 20 more minutes); generalizing owner_pool.py (one script, but it changes verified s64 code); a drift threshold of 2 (more sensitive, more false alarms).
- Why: the same path and prompt as the 35B lines keeps B comparable; anchors are what D28 chose; a separate script leaves the s64 tooling untouched.
- Tradeoff: B compares ratings made days apart; 10 anchors catch only a large drift; four 9B runs take about 1.5 h on this PC with other programs closed.

### D31. Burst 3 result: distillation closes with no win (s69)
- Decision: Burst 3 closes with no win. Owner rating of the s68 pool (MC-16, 2026-12-03): student_tuned 29 of 40 grounded (72.5%), student_base 34 of 40 (85.0%), base_local 26 of 30 on Dec 1 (86.7%). Rule A fails: tuned minus untuned -12.5 points, Newcombe 95% interval -29.8 to +5.6. Rule B fails for student_tuned: -14.2 points, interval -31.5 to +5.8. Reported, not deciding: student_base minus base_local -1.7 points, interval -17.9 to +16.5. Anchors: 9 of 10 kept their Dec 1 side, no drift flagged. The app keeps its models; the tuned GGUF is not used in the app or released (D28: own use only). No retraining and no 4B attempt.
- Alternative considered: a diagnostic of where the gain was lost (rate the tuned model before merge and Q4, more Modal time and owner minutes); a second training attempt (filtered teacher lines, lower learning rate, or the 4B) within the about $6 left of the distillation budget.
- Why: with the untuned 9B at 34 of 40, a further 9B attempt could pass rule A only at 40 of 40, and the point estimate runs the wrong way.
- Tradeoff: we do not learn why tuning did not help (the teacher's imperfect lines, the merge and Q4 step, or chance); 40 lines per arm on 5 clips; the untuned control is our own Q4_K_M from the s67 pipeline, not the file the app ships, so "the untuned 9B is about as grounded as the 35B" holds for that file and these 5 clips only.

## 2026-12-06

### D32. Burst 4: Qwen4-35B-A3B as the development laptop's real-run model, and how it is tested
- Decision: Burst 4 tests whether Qwen4-35B-A3B UD-IQ4_XS (unsloth revision 85a51187d9, two-part GGUF, engram kept on the SSD with `--lazy-mode on -ot per_layer_token_embd=CPU`, llama.cpp b13042 Vulkan) replaces Qwen3.6-35B-A3B UD-Q3_K_XL as the owner's real-run model on the development laptop. Motion moves to Burst 5. Gate 1 (s71, before any rating): a hoco_40s job through start.ps1 with Kokoro and a browser page open completes, and Qwen4's mean s/window on the 5-clip set is at most 1.25 times Q3's, both on b13042 with start.ps1's arguments; free memory is recorded, not deciding. If gate 1 fails, Burst 4 closes without rating. Gate 2: two eval runs per arm (q3_b13042, qwen4_iq4xs) from one commit, pinned with --expect-gguf, 40 lines per arm (4 per clip per run), one blind pool rated in one sitting with no anchors; Qwen4 becomes the real-run model only if the lower end of the Newcombe 95% interval of its grounded rate minus Q3's is above -20 points. UD-Q4_K_S and KV-cache quantization are not tested unless the f16 cache does not fit. The packaged app keeps Qwen3.6 and b10679 (D11, D13, D20 unchanged); moving it is a later, separate decision.
- Alternative considered: rating Qwen4 against the Dec 1 base_local ratings (b10679 and an older commit, so build and model are mixed); a rule that Qwen4 wins (cannot fire at an 86.7% baseline, D27); a paired preference test (could show "better", but new tooling and about 30 more owner minutes); UD-Q4_K_S (0.1 GB of RAM left with only llama-server loaded, 2026-12-06).
- Why: the published Qwen4 scores are thinking-mode benchmarks, not this task, so the switch is earned by measurement; both arms on one build isolate the model; "not worse" is what 40 lines per arm can test near 87%.
- Tradeoff: the rule passes only when Qwen4 is about as grounded as Q3 and cannot show it is better; about 80 minutes of owner rating; IQ4_XS leaves under 1 GB free, so a pass can still mean a slower, memory-tight laptop.

### D33. start.ps1 passes extra llama-server arguments from LLAMA_EXTRA_ARGS
- Decision: start.ps1 reads LLAMA_EXTRA_ARGS (backend\.env or the environment), splits it on whitespace and appends it after its own llama-server arguments. When LLM_MODEL_PATH is part 1 of a split GGUF (-00001-of-0000N.gguf), start.ps1 checks that every part exists and stops with a message naming the missing one. It prints the full llama-server command line.
- Alternative considered: starting the Qwen4 server by hand (start.ps1 leaves a healthy server alone); a per-model flags file.
- Why: Qwen4 needs two flags start.ps1 cannot pass; one setting keeps every run reproducible from .env.
- Tradeoff: an argument containing a space cannot be passed; the packaged launcher does not read the setting.

### D34. Burst 4 closes: Qwen4-35B-A3B UD-IQ4_XS is the development laptop's real-run model
- Decision: Gate 2 passed in s73: Qwen4 37/40 against Q3 34/40 grounded, Newcombe 95% interval of the difference -7.2 to +22.4 points, lower end above -20. backend\.env on the development laptop points at Qwen4 UD-IQ4_XS, llama.cpp b13042 and LLAMA_EXTRA_ARGS `--lazy-mode on -ot per_layer_token_embd=CPU`. The packaged app keeps Qwen3.6 and b10679 (D11, D13, D20 unchanged). Motion is Burst 5.
- Alternative considered: keeping Qwen3.6 UD-Q3_K_XL, which is faster (Qwen4 took 1.19 times its time per window in s71) and leaves more free memory.
- Why: the owner wanted Qwen4 as the real-run model if it is not worse on grounding; D32's rule passed.
- Tradeoff: about 19% slower per window and as little as 0.03 GB free during runs, so other apps may need closing; the rule cannot show Qwen4 is better.

## 2026-12-09

### D35. Burst 5: motion, scored against owner move labels (MC-17 answers)
- Decision: Burst 5 measures whether the model sees lion movement with a probe scored against owner labels (docs/research/motion.md section c), not with line ratings. MC-17 (2026-12-09): s70's movement calls stand (s68 #28 is not a movement failure, the drop happened and only its depth was wrong; s68 #35 is one, nobody was in the lion; the other 24 were not re-checked), so 16 of the 26 not-yes lines are movement failures. The owner labels every window: the 20 dev windows (the 5 eval clips as run) and the test windows (hoco2026.MOV outside the eval clips, about 15). Per lion: a main move and an optional second move from 10 classes (still or asleep, step or travel, rise, drop, small jump, stunt lift or stack, head shake or snaps, bow, prop pick-up or drop, other), or empty (on stage, nobody in it) or off stage, plus an optional named move from the glossary. Only the main move is scored; named moves are reported per name and kept as labels for a later classifier. Dev windows may be used for tuning; test windows are probed once per arm, in one test session. Baseline: the app's input (6 frames at 896 px per 10 s window) on Qwen4-35B-A3B UD-IQ4_XS, b13042 (D34). Order: movement facts as text from OpenCV (approach 3), then video input at 1 fps (approach 5); the trained classifier (approach 4) is a separate later burst. Gate: if the baseline's run 1 hit rate on the dev set is above 65%, the burst stops. A candidate reaches the test run only if its dev hit rate is at least 20 points above the baseline's. Rule M on the test set, run 1: hit rate at least 20 points above the baseline, Newcombe 95% interval of the difference above 0, and false moves (lion-windows labeled still or asleep, or empty, where the probe names a move) up by at most 2; run 2 is reported and must point the same way. The memory measurement skipped in s70 runs in the video input session, with Edge closed only if free memory is below 7 GB.
- Alternative considered: labeling only the test windows; adding footage from other events (more owner minutes for a narrower interval); scoring the team's named moves (too few examples per name in about 35 windows); a 15-point margin (needs about 60 moving lion-windows); building the classifier first (more ML value, 75 to 150 more label minutes, and it needs other events' footage, D28).
- Why: overall grounded rate cannot show a motion fix (motion.md section a), and a fixed set of owner-labeled lion-windows can; the OpenCV facts can be scored against the labels before any LLM call, so they fail cheaply.
- Tradeoff: about 70 to 90 minutes of owner labeling; one performance and one camera; about 30 to 35 moving lion-windows on test, so only a large gain can win, and the rule cannot fire above an 80% baseline.

## 2026-12-19

### D36. s75 runs the dev probes before the owner's labels exist
- Decision: s75 runs, on the 20 dev windows only and before MC-19, two baseline probe runs (the app's input, Qwen4 UD-IQ4_XS, b13042), two runs of a facts arm (the same probe prompt and frames, with OpenCV movement facts added as text: approach 3) and one facts_rule run (a fixed rule maps the facts to one move per lion, no LLM). The color ranges, features and rule thresholds are set from the dev frames alone and frozen in this session, before any label exists. Scoring, the 65% gate and the dev +20 check run after MC-19 (s76). If the gate stops the burst, the facts runs are recorded and not used. No probe answer, facts value or rule output reaches the owner before labeling. Session numbers shift by one (s76 score and gate, s77 video input, s78 test run).
- Alternative considered: D35's order (labels, then the baseline and gate, then build the facts), which skips the facts work if the gate stops the burst; tuning the facts rule on the dev labels.
- Why: the owner's minutes are the constraint and the laptop is free overnight; the label page never shows probe output, so labels stay blind; a rule frozen before labels exist is a pre-registered test rather than a fit.
- Tradeoff: about one session of Claude usage is spent for nothing if the gate stops the burst; color ranges and thresholds set without labels may be wrong under stage light, and they are not re-tuned on dev labels in this burst.

### D37. s76 runs video input at 1 fps on the dev set before the labels (approach 5)
- Decision: the probe gets a video-input arm: per dev window, the window is cut from its windows.csv source, cropped to the probe's crop box, scaled to 896 px wide, encoded as H.264 without audio and sent as one input_video part to llama-server started with --video-fps 1 (Qwen4 UD-IQ4_XS, b13042), with the same system prompt and schema as the baseline. Two dev runs (s76_video_r1, s76_video_r2) before MC-19, unscored, under D36's blind rules. A smoke check comes first: if this build does not accept video for this model, s76 records why and makes no runs. Session numbers shift: s77 scores all dev runs and applies the gate, s78 is the test run.
- Alternative considered: waiting for the labels and the gate (D35's order); 2 fps (about 20 to 28 s more per window, motion.md b); sending the app's six stills as a video.
- Why: the laptop is idle while the owner sleeps and the labels stay blind; 1 fps holds more motion than six stills at about today's token cost (motion.md b).
- Tradeoff: the work is unused if the gate stops the burst; it is the newest and least tested path in llama.cpp and unverified with this model; memory is measured with other sessions running, so it is not the clean measurement s70 skipped.

## 2026-12-21

### D38. Planning moves to Gemini, and another session reviews each PR
- Decision: planning runs in `agy` or a Gemini chat (docs/planner.md), Claude Code builds, and a separate `agy` session reviews an exported copy of each PR (docs/reviewer.md). AGENTS.md points each role to its file. Briefs carry `Model:`, `Effort:` and `Protected files allowed:` lines. `.github/pr-guard.json` lists protected files; a hook blocks edits the brief did not allow and a CI job checks that deny rules stay and the number of tests never falls.
- Alternative considered: keep planning and review in claude.ai; label-gated merges in CI.
- Why: planning, reviewing and building on one Claude plan ran into its weekly limit, and a different model has different blind spots than the one that wrote the code.
- Tradeoff: planning and review of this repo use the same model, in separate sessions, so they can share a blind spot. The hook covers the edit tools only; a shell edit is caught later, in CI and at the merge. No footage goes to either role.

## 2026-12-22

### D39. Burst 5 closes: the gate opened, no arm reaches the test run
- Decision: D35's gate is open (s75_base_r1 hit rate 10 of 51 = 19.6%, not above 65%). No candidate passes the dev +20 check on run 1 (s75_facts_r1 +7.8 points, s75_facts_rule +0.0, s76_video_r1 +2.0), so **no arm goes to s78**, there is no test run, and Burst 5 closes with the dev numbers (BENCHMARKS session 77). The app is unchanged. The 15 test windows stay labeled and unprobed.
- Alternative considered: taking the best arm (facts as text) to the test windows anyway; tuning the facts, colors or prompt on the dev labels and scoring again.
- Why: D35 set the +20 check before any label existed, and motion.md d says to close with the numbers if nothing wins; a rule changed after seeing the scores would not be a test.
- Tradeoff: a small gain from facts as text (+7.8 points, interval -8.6 to +23.8, one more false move) is neither confirmed nor ruled out; one performance and one camera, 51 moving lion-windows.

### D40. Dropped quips are a separate field of the final result
- Decision: dropped quips go in a separate `dropped` field of the final result, with the reason worded by the backend.
- Alternative considered: keep them in `quips` with a flag; or also send them in `partial` while the job runs.
- Why: playback, export and trim read `quips`, so they need no change. One optional field was what the task allowed.
- Tradeoff: a dropped line appears in the list only once the job completes.
- Scope: only overlap drops from `schedule_quips` (and, since D44, its late-line drops). Quips removed for `MIN_QUIP_GAP_SEC` spacing (`finalize_timeline`) and by export trim are not listed.

### D41. Quip timing is scored one to one against the owner's moment labels
- Decision: `eval_commentary.py --labels <csv> --run <csv>` pairs quips and labeled moments one to one when they are at most `LABEL_MATCH_SECONDS` apart (new setting, 2.0; `--label-window` overrides). The pairing has the most pairs, then the smallest total distance, then the earlier moment and the earlier quip. Quip time is the run's `t` after the app's `MIN_QUIP_GAP_SEC` filter (`commentary.finalize_timeline`). Clips are matched by sanitized file name, and only the all-videos export (`GET /api/labels.csv`) is accepted.
- Alternative considered: pair nearest first; score every row of the run without the gap filter; reuse `MAX_SHIFT_SEC` as the window; accept the per-video CSV for a one-clip run.
- Why: nearest first can leave a moment unpaired that another arrangement covers, and depends on visiting order. A quip the app drops is never spoken. Changing the scheduling tolerance must not change a metric. The per-video CSV does not say which clip it is from.
- Tradeoff: the audio step (`schedule_quips`: shift or drop) is not reproduced because a run has no audio. Two different videos with the same file name cannot be told apart. A run with more quips gets more pairs by chance. The Wilson intervals treat lines of one clip as independent. The score says nothing about humor, grounding or whether a line is about the labeled move. The 2.0 s default is a choice, not a measurement: a little above the spacing of the sampled frames (10 s windows, 6 frames, about 1.67 s).
- Smaller calls (choice / alternative / why):
  - Each style in a run is scored on its own / pool them / pooled styles would double the quips per moment.
  - A clip of the run with no labels is listed and left out of the totals (it fails when no clip of the run has labels) / fail / the labels export holds only labeled videos.
  - Every label row is a moment, whatever its term or quality / filter by quality or term / least to undo.
  - A missing `.stats.json` is a warning, and an arm run marked incomplete is refused / refuse both / the CSV alone can still be scored.

### D42. One launcher per data folder
- Decision: one launcher per data folder, held by a named Windows mutex, with the running app's URL in `running.json`. A second start opens that URL, or says Maneframe is still starting.
- Alternative considered: a lock file holding a process id; probing ports 8000 and up; making `sweep_uploads` skip recent files.
- Why: Windows frees a mutex when its process ends, so a closed window or a crash leaves nothing stale. A port probe cannot see a copy that is still downloading.
- Tradeoff: Windows only (as the package is). A copy whose backend has hung is reported as "starting or downloading".
- Smaller calls: `--change-model` while a copy runs waits for Enter, because `Change model.bat` closes its window on exit code 0. Download retries reset when the partial file passes its largest size at any earlier failure, not just the last one, because a server that ignores Range and restarts from 0 could otherwise be retried forever.

### D43. The newest completed job never expires while the server runs
- Decision: the newest completed job never expires while the server runs.
- Alternative considered: a longer `JOB_TTL_SECONDS`; keeping every completed job.
- Why: the result a user comes back to is the last one; keeping all of them grows the disk without bound.
- Tradeoff: its video, audio and exports stay on disk until a later job completes or the app restarts.
- Smaller call: `JobStore.create` no longer purges, because it forgot jobs without deleting their files.

### D44. A line that would run past the end of the video moves earlier or is dropped
- Decision: a spoken line that would run past the end of the video moves earlier by at most `MAX_SHIFT_SEC`, keeping 0.3 s after the previous audio, else it is dropped and listed with the reason. The only spoken line is kept.
- Alternative considered: leave it and let it be cut off (the earlier behavior); cut or speed up the audio.
- Why: a cut-off line is worse than a slightly early one or a reported gap.
- Tradeoff: a line can be dropped for overrunning by no more than the silence at the end of its audio file.
- Smaller calls (each cheap to reverse):
  - The only spoken line, when it cannot fit, also moves `MAX_SHIFT_SEC` earlier (not before 0). Alternative: leave it at its own time. Why: more of it is heard, and that shift is already accepted.
  - "Only spoken line" means no other line would be spoken; the first dropped one is kept. Partial timelines do not make this call, so a partial never shows a line the final result drops.
  - The export pads with `apad=whole_dur=<length>`, a finite pad, instead of an endless one cut by `-t`.
  - The scheduled timeline is returned sorted by time, since a line moved earlier can pass a silent one.

## 2026-12-23

### D45. Frames are picked by their real time
- Decision: frame sampling and the 9:16 motion track read each frame's real time (`CAP_PROP_POS_MSEC` after `grab()`), seeking further back (1, 2, 4 s, ... down to 0) when a seek lands late.
- Alternative considered: convert every upload to a constant frame rate; keep counting with the average rate.
- Why: the times are already in the file. Conversion costs time and quality on every such clip. The average rate sampled frames up to 4.07 s from their labels on a 20 s test clip.
- Tradeoff: on a long uneven-rate video a seek can land far from the wanted time, and the gap is grabbed through.

### D46. The wanted time is rounded to the average frame grid
- Decision: the wanted time is rounded to the average frame grid before "first frame later than half a frame before it".
- Alternative considered: the same rule on the unrounded time.
- Why: saved evaluation runs need constant-rate clips to give the frames they gave before. The unrounded rule picks the next frame on some exact half-frame ties that float rounding puts just below (for example t = 2.45 s at 10 fps).
- Tradeoff: on an uneven-rate clip the threshold moves by up to half an average frame.

### D47. Frame times are counted from the first frame's reported time
- Decision: frame times are counted from the first frame's reported time, and a reported 0 on any later frame means "no time" (count frames).
- Alternative considered: use the reported times as they are.
- Why: an H.264 AVI with B-frames reports its first frame at 0.067 s (30 fps) and its last frames at 0, which would have changed the frames picked from a constant-rate clip. The mp4 and mov files tried report 0 for the first frame.
- Tradeoff: one extra grab of the first frame per window.

### D48. CI's browser check runs the real app against a fake model
- Decision: CI's browser check runs the real backend and built page against a fake model server that only the test folder holds, with TTS off.
- Alternative considered: a small real model in CI; recorded replies inside the app behind a test setting.
- Why: a real model needs gigabytes and minutes per window; a test switch inside the app would let canned text reach a user. CI must not call the online voice service.
- Tradeoff: says nothing about model output, prompt handling or sound. A change in what llama-server itself returns is not caught.
- Smaller calls:
  - The four tests run in series on one shared page, so the reload and download use the job the first test uploaded. Alternative: one test with steps. Why: separate names in the CI log.
  - The closed port for the unreachable-model test is 9. Alternative: a random free port.
  - The smoke backend also sets `WINDOW_SECONDS`, `FRAMES_PER_WINDOW` and `MIN_QUIP_GAP_SEC`, so a developer's `backend/.env` cannot change the expected rows. Other settings still come from `backend/.env`.
  - The global setup is its own file, `e2e/smoke.setup.js`, and builds with an empty `VITE_API_BASE`, so `frontend/.env` cannot point the page at another port.
  - `stack.js` also exports the Python path (`PYTHON`), which the check uses to find ffmpeg.

### D49. A circuit breaker for the online voice service
- Decision: in tts.py, for the online engine only, 2 lines in a row that could not reach the service (timeout, dropped connection, connection error) pause it for 60 s; lines in the pause get no audio at once. Then one trial line without a retry: an answer restores normal service, no answer starts a new 60 s. Shared by all jobs. 403, other HTTP answers (5xx included) and "no audio received" never count and reset the count. Module constants, not settings.
- Alternative considered: a shorter timeout.
- Why: a shorter timeout is still paid on every line and would cut off slow lines that work today.
- Tradeoff: if the service recovers inside the 60 s, some lines stay text only.
- Smaller calls:
  - edge-tts `WebSocketError` counts as a dropped connection. Alternative: treat it as an answer. Why: it reports a failed socket, not a reply about the line. Cheap to reverse (one line in `_is_unreachable`).
  - A trial that fails for any other reason (empty file, local write error) closes the breaker. Alternative: keep pausing. Why: only "could not be reached" is a reason to skip lines.

### D50. The 30-frame probe seeks over long gaps
- Decision: the 30-frame probe (crop box and vertical-export tracking) seeks to the next wanted frame when it is more than `PROBE_SEEK_GAP_FRAMES` = 250 frames ahead, and otherwise grabs forward. A failed read after a seek rewinds, grabs forward and stops seeking.
- Alternative considered: always seek; keep the job's crop box for the export.
- Why: grabbing costs grow with the length of the video. 250 is x264's default longest keyframe distance. The planner found always seeking much slower on a 40 s clip. The two callers need different things from the frames.
- Tradeoff: on a long uneven-rate clip the probe frames are spread by time, not by frame number. A module constant, not a setting.

### D51. The timing score is shown next to its chance level
- Decision: the `--labels --run` report adds, per clip and in total, the hits expected by chance and the share of shifts that score at least the observed hits. All quips of a clip move later by one amount, wrapping at the end of the clip, and are scored again, for even shifts over the whole clip (one every 0.1 s, at most 2000, zero included). Clips shift independently: the total convolves their hit counts in whole numbers. Eval runs record `clip_seconds` in each `windows` entry of the stats file. An older run gets an estimated length (highest window number times `WINDOW_SECONDS`, or the last moment or quip if later) and is marked as estimated; without a stats file there is no chance level.
- Alternative considered: random quip times; random shifts with a seed.
- Why: random times lose the spacing and compare against something the app never produces. Even shifts need no seed and always give the same output.
- Tradeoff: quips and moments may both follow the music, so beating chance does not show that a line is about the move. Short clips with few moments can show little. The first and last quip can come close together where the shift wraps. Quips also move into windows that failed or were left out by `--max-windows`. It is not a pass or fail rule; a win rule is the owner's decision.
- Smaller calls (choice / alternative / why):
  - A quip or moment up to 0.1 s past a recorded length extends it silently; further out, the length is extended and marked as estimated / trust the record / otherwise a quip at the very end would wrap with no shift and change the observed score.
  - The windows of an arm run's `failed_windows` count towards an estimated length / only `windows` / the clip did last that long.
  - A length that is not a finite number of 0 or more is refused like any unreadable stats file / fall back to an estimate / it would hide a broken file.
  - A share under 0.1% is printed as "under 0.1%" / 0.0% / the share is never zero.

### D52. README results without a number in BENCHMARKS state the verdict in words
- Decision: Results rows whose numbers are only in docs/research/ state the verdict in words and link there.
- Alternative considered: quote the research-doc numbers, as README did before.
- Why: the task allowed only numbers that are in docs/BENCHMARKS.md.
- Tradeoff: the judge, bf16 and LoRA rows are less concrete.

### D53. The player's mute and volume cover the commentary
- Decision: muting the player also silences the spoken lines. During a line the video drops to the smaller of the listener's volume and 0.3; the line plays at the listener's own volume.
- Alternative considered: commentary goes on while the video is muted; a fixed 0.3 for the video and full volume for the line, as before.
- Why: someone who mutes the player expects silence, and a quiet video must never get louder.
- Tradeoff: nobody can mute only the crowd (the volume slider cannot do that either). At 0.3 or below the video is not lowered under the line at all, so the line has less room over the crowd.

### D54. The motion scorer and the write-up report the constant-answer score
- Decision: `motion_probe.py score` prints, under its results table, what always giving the owner's most common main move on the scored set would score (tie: first in `MOVES`).
- Alternative considered: make it a gate or a win condition.
- Why: the gate, the +20 check and Rule M were fixed before the labels existed, and D39 stands.
- Tradeoff: it is picked with the labels in view, so it is a reference point and not a usable method, and nothing acts on it.

### D55. The 9:16 tracking background is kept in memory per video
- Decision: the background that 9:16 tracking compares against (median gray and lit mask of the 30 probe frames) is kept in memory per video, keyed by absolute path, size, `st_mtime_ns` and duration, 4 most recently used. `compute_crop_box` and `motion_track` both fill it; only `motion_track` reads it.
- Alternative considered: save the arrays to disk beside the job; keep the job's crop box for the export.
- Why: each new trim re-read the same 30 frames. Jobs do not survive a restart, so disk gains nothing and adds files to clean up. The box is not what tracking needs.
- Tradeoff: 162,000 bytes per remembered 16:9 video (129,600 median, 32,400 lit), 648,000 for four. Taller frames take more.
- Smaller calls:
  - A `motion_track` call with a non-default `min_brightness` neither reads nor fills the store. Alternative: keep the per-pixel maximum instead of the lit mask; add the brightness to the key. Why: the stored mask is made with the default; no caller passes another value, and this is the smallest guard. Such a call reads the frames every time.

### D56. The server checks who is calling
- Decision: one ASGI middleware (`backend/app/local_only.py`) for HTTP and WebSocket. The Host name must be `localhost`, `127.0.0.1`, `::1` or the host of `PUBLIC_BASE_URL`; an `Origin`, when sent, must match the Host's host and port or be listed in `CORS_ORIGINS`. Refusals are 403 before the body is read, or a WebSocket close 1008 before accept. No new setting.
- Alternative considered: Starlette `TrustedHostMiddleware` (host only, so foreign uploads and WebSockets would still work); a token on every request (changes the API for the same protection).
- Why: the server has no login, so other websites in the same browser could otherwise start jobs on it, listen to them or read its data.
- Tradeoff: opening the app from another device needs `PUBLIC_BASE_URL` set to that address.
- Smaller calls:
  - `Origin: null` is refused even when `CORS_ORIGINS` holds `*`. Alternative: let `*` cover it. Why: the brief says null is refused, and any web page can send it from a sandboxed frame. One line in `origin_allowed`.
  - Origin ports are compared with the scheme's default filled in (`localhost:80` equals `http://localhost`). The scheme itself is not compared, only host and port, as the brief says.

### D57. A full disk during conversion or export is recognised after the fact
- Decision: `DiskFullError(ExportError)`, status 507: ffmpeg failed and its output has "No space left on device", or an `OSError` with ENOSPC or winerror 39/112. The message names the drive only.
- Alternative considered: check free space first.
- Why: the needed size can only be guessed.
- Tradeoff: if ffmpeg's wording changes, the general message returns.
- Smaller calls:
  - The launcher's rule is copied, not imported, because the launcher must run without the backend.
  - The export folder is created inside `render_export`'s try, so its `OSError` is covered by the same handler. Alternative: a second handler around it.

### D58. A failed upload restores the finished job
- Decision: if the job on screen was finished, any failed upload restores it (as for "server busy") and shows the reason as a toast.
- Alternative considered: keep the red error box above the restored commentary.
- Why: a red box would look as if the finished job had failed.
- Tradeoff: the reason disappears with the toast.

### D59. Addresses on this PC are called without the system proxy
- Decision: a model or app address on this PC is called without the system proxy; every other address is unchanged. The backend builds its client in `llm.make_client`, which turns `trust_env` off when the host is in `local_only.LOCAL_HOSTS`; the launcher uses `open_local` for its health checks and warm-up, and keeps the proxy for downloads. No new setting.
- Alternative considered: rely on the Windows bypass list or `NO_PROXY`; turn the proxy off for every address.
- Why: the backend's client went to the proxy even with 127.0.0.1 on the bypass list; a remote `LLM_BASE_URL` or a download may need the proxy.
- Tradeoff: for a local address the client also ignores the other environment settings `trust_env` covers, such as `SSL_CERT_FILE`.

### D60. Upload space is checked from Content-Length before the body is read
- Decision: `main.reject_oversized_upload` needs twice the size when the temp folder and `UPLOAD_DIR/videos` share a volume, else once on each; expired jobs are purged once before refusing; the answer is a 507 with `detail`.
- Alternative considered: only catch the write errors.
- Why: an upload's size is known, and the framework's temp-file error is hard to catch cleanly.
- Tradeoff: the check can refuse or accept wrongly if other programs use or free space during the upload; a small clip that never reaches the temp folder is still counted twice.
- Smaller calls:
  - GB means 1024^3, the need rounds up and the free space rounds down. Alternative: plain rounding. Why: the two numbers never read as if the clip would fit. Under 0.1 GB free reads "0.0 GB".
  - Only a lettered drive is named; a network share or other path gets no location. Why: a message never carries a path.

### D61. The release zip is checked by a local script, not by CI
- Decision: `scripts/check_package.py` runs the packaged launcher from a built zip with the real 9B model and the real voice service.
- Alternative considered: a CI job.
- Why: the model is 6 GB, and this is what a user runs.
- Tradeoff: someone has to run it (about 5 minutes); it needs internet (ffmpeg download, voices).
- Smaller calls:
  - No audio is a WARN, not a FAIL, including a finished job with no lines, because the voice service is outside the zip. A run can exit 0 with no spoken line.
  - The launcher's child processes are listed with PowerShell (`Win32_Process`) and then held by Windows handles, so a reused pid is never stopped. Alternative: add `psutil`. The script uses the standard library and `httpx` only.
  - The script is 287 lines, over the brief's "about 250". Alternative: drop the `backend.log` lines on a failed start; they were kept because they name the cause.
- What it covers of the manual checks (neither is closed):
  - MC-20: from step 5, the app starts, prints its address and completes a clip with audio. Still by hand: steps 1 to 3, double-clicking, the browser opening, Windows security prompts, hearing the audio.
  - MC-23: step 2 (extracting, not through Explorer), steps 11 and 12, step 15's length and amount of sound (9:16 only), a second start while running (not during loading, step 10, or a job, step 13), servers stopping when the launcher process is killed (not by closing the window, step 16). Still by hand: steps 3 to 8, 10, 13's browser tab, 14, 15's listening, 16's restart, double-clicking and security prompts.

### D62. The packaged app's model port needs a new key at every start
- Decision: the launcher makes a random key (`secrets.token_urlsafe(32)`) and sets `LLAMA_API_KEY` for llama-server, `LLM_API_KEY` for the backend and the `Authorization` header for the warm-up. It replaces any key already in the user's environment and is never printed or written to disk. `/health` stays open.
- Alternatives considered: `--cors-origins localhost` (the request would still run, and Host is not checked); sending model traffic through the backend (far more code).
- Why: a web page could use llama-server's port. The key goes by environment variable, not `--api-key`, because a command line shows in the process list.
- Tradeoff: another program can no longer use the packaged app's model port; that was never a documented feature.
- Checked by hand (llama-server b10679, no model loaded, 2026-12-23): `/health` without a key 200; `/v1/chat/completions`, `/props` and `/v1/models` without a key 401; with the key 400 "model 'x' not found". A full packaged job with the key passed in the s95 dry run (commit 68be985: 6 PASS, 0 WARN).

### D63. A video's only spoken line moves as far earlier as it needs to finish
- Decision: a video's only spoken line that would run past the end moves as far earlier as it needs to finish before the end (not before 0), however far that is. This replaces D44's smaller call that the only line also moves `MAX_SHIFT_SEC` earlier.
- Alternative considered: keep the `MAX_SHIFT_SEC` limit and let the end be cut off.
- Why: a cut-off line is worse than an early one, and dropping it leaves the video silent.
- Tradeoff: the line can be spoken well before the moment it describes.
- Smaller calls:
  - "Only spoken line" means only one quip has audio at all. With two or more spoken lines of which none fits, the kept one still moves `MAX_SHIFT_SEC`, as before (multi-line logic was out of scope).
  - The start is rounded down to 2 decimals, so rounding cannot push the end past the video.
  - Two existing assertions expected the old limit and were changed: `test_audio.py` (7.0 to 6.0) and `test_progressive.py` (6.0 to 5.0).

### D64. A release is one local command that publishes only after a typed `y`
- Decision: `scripts/release.ps1` does the whole release and publishes only after a typed `y`.
- Alternative considered: a GitHub Actions release workflow.
- Why: the check needs the 6 GB model and the graphics card on this PC.
- Tradeoff: a release can only be made from this PC.
- Smaller calls:
  - Every stop before the tag push removes the local tag, an answer of "n" included. The built zip and its pass are kept in `build\release-state.json`, so the next run does not build again.
  - After the tag is pushed it stays, and the next run finishes the release. Alternative: delete the tag on GitHub after a failure. Why: nothing remote is removed by a script, and the tag already points at the checked commit.
  - `-DryRun` asks nothing: check warnings and Unreleased entries are printed only. A later real run asks about the stored warnings before it publishes. On a branch other than main, the main, level-with-origin and CI checks are notes.
  - A declined warning discards the pass, so the next run builds and checks again (the voice service may have been down).
  - An untracked file blocks only under `backend/`, `frontend/`, `packaging/` or `scripts/`. Alternative: block on any. Why: only those folders reach the zip.
  - The checksum goes into the release text when the release is created, not by a second edit.
  - The test is a plain script with stand-ins plus a syntax check, not Pester or PSScriptAnalyzer. Why: this PC has Pester 3 and no analyzer, CI has newer ones; a plain script behaves the same on both.
  - `release.ps1` has a `-Python` parameter so the test can pass a stand-in.
  - CHANGELOG v0.4.0 is dated 2026-12-24, the day the date was added, which may not be the day of the release.

### D65. A running job can be cancelled and ends as `error`
- Decision: `POST /api/jobs/{job_id}/cancel` stops a running job, which ends as `error` with the message `Cancelled.`
- Alternatives considered: `DELETE` on the job; a new `cancelled` status.
- Why: the job record stays so an open page can read why it ended, and every page, the WebSocket and polling already treat `error` as an end state.
- Tradeoff: another program can tell a cancelled job from a failed one only by its message.
- Smaller calls:
  - A finished job is never cancelled (409). Alternative: discard its result. Why: the result took many minutes to make. Tradeoff: none for the page, which shows no button then.
  - The route waits up to 5 s for the task (`CANCEL_WAIT_SECONDS`, a constant). Alternative: answer at once. Why: files are normally gone when it answers. Tradeoff: after 5 s it answers 200 while the task may still be ending.
  - The button asks once (`window.confirm`) and appears only after the server accepted the clip. Tradeoff: one more click; an upload in progress cannot be stopped.
