# Distillation scoping (session 65, DECISIONS D27)

Plan: the 35B (teacher) writes commentary for the owner's own footage, a smaller Qwen vision model (student) is fine-tuned on it with LoRA on Modal, converted to GGUF, and rated blind by the owner on the 5 eval clips. No model, LLM, Modal or OpenRouter call was made for this report. Measured numbers have a source; **Estimate** marks arithmetic on measured numbers or cited prices; **Unverified** marks facts I could not confirm.

Decisions (D28): the answers to section i are in docs/DECISIONS.md D28 (5 h, Modal bf16 teacher, 9B student, hype only, margin 20 with 10 anchors, weights for the owner only).

## a. Footage inventory (live run, 2026-12-02)
`footage_triage.py make "C:\Users\ryanp\Downloads\maneframe_videos" --out C:\Users\ryanp\Downloads\maneframe_triage`, 4 workers, `make took 924.8 s`. The footage folder was only read (545 files before and after, none modified).

| fact | measured |
|---|---|
| media files | 545 (0 other files) |
| total size | 161,146,345,881 bytes (161.1 GB) |
| total length | 22.32 h; shortest 0.53 s, median 36.87 s, longest 2169 s |
| video codecs | hevc 325, h264 181, vp9 33, mjpeg 6 |
| resolutions | 1920x1080 398, 3840x2160 67, 1280x720 21, 1080x1920 20, 568x320 14, 1920x1440 8, 720x1280 6, 320x240 4, other 7 |
| frame rate | 22 files at about 120 fps (119.94 to 120), most others 30 or 29.97 |
| audio | every file has an audio stream |

Automatic flags (hints only, nothing was dropped): short (under 15 s) 166 files, 0.36 h; audio only 0; unreadable 0; no frames 0; likely duplicates (same size and duration) 0; name word `2026` 52 files (all are dated phone names such as `20260127_205736.mp4`, not Homecoming); `dragon`, `music`, `drum`, `hoco`, `homecoming` 0. Names are phone defaults (`IMG_####`, `PXL_`, dates), so the name flags say little: the owner's eyes on the contact sheets are the filter.

Likely Homecoming 2026: `IMG_3655.MOV` is **the eval source**: 6,044,900,483 bytes, the size of `hoco2026.MOV` (docs/research/eval_set.md), 326.59 s against 327 s, 3840x2160 hevc 119.94 fps. Never train on it. Other cameras at the same performance cannot be found by size; `IMG_4154.MOV` (422.7 s) and `IMG_4165.MOV` (562.6 s) are also 4K 120 fps but are not matches by size. The owner must say which other files show that performance (question 3).

Usable hours are known only after MC-15: 21.96 h of the 22.32 h are in files of 15 s or longer, and some share of that is dragon-only or music-only. Assume nothing about the share.

## b. How much footage training needs
Settings (config.py): WINDOW_SECONDS 10, FRAMES_PER_WINDOW 6, FRAME_WIDTH 896, so **360 windows per hour** of footage (Estimate, arithmetic). The eval set is 20 windows for 5 clips, about 3 lines a window (59 and 60 lines per run, grounding.md Session 64).

Teacher times use the measured s/window of s64: local Q3 **46.2** (mean of 44.8 and 47.6), Modal bf16 **2.65** (mean of 2.7 and 2.6; cold start 236.1 s once), one request at a time. Cost uses $0.001261 per H200 second (the price s64 used); a fetch of modal.com/pricing on 2026-12-02 showed $0.001386, so both are given (Unverified which is current).

| kept footage | windows | local Q3 | Modal bf16 time | Modal cost at 0.001261 | at 0.001386 |
|---|---|---|---|---|---|
| 1 h | 360 | 4.6 h | 954 s | $1.20 | $1.32 |
| 2 h | 720 | 9.2 h | 1908 s | $2.41 | $2.64 |
| 5 h | 1800 | 23.1 h | 4770 s | $6.02 | $6.61 |
| 10 h | 3600 | 46.2 h | 9540 s | $12.03 | $13.22 |

Add about $0.30 for the cold start of each deploy. Windows inside one clip run in order (each prompt carries the last 2 windows' summaries); different clips could run at once on Modal, which would shorten the times, not measured.

Options: **(1)** 2 h: one overnight local run (10 h is about 780 windows, 2.2 h of footage), $0 but tied to the PC; thin for a LoRA, fine for a smoke test. **(2)** 5 h on Modal: about $6 and 80 minutes of GPU. **(3)** 10 h on Modal: about $12. **Recommendation: 5 h**, run on Modal, with a 1 h pilot first (about $1.20) to catch format problems. More footage helps only if it adds different performances; 5 h of mixed events beats 10 h of one.

Teacher quality: the 35B's lines were 26 of 30 grounded (86.7%) on the owner's ratings, so about 13% of training lines are wrong in some way and the student learns them too. There is no trustworthy automatic filter (the grounding judge reached kappa 0.34 against the owner, D23). Recommendation: keep every schema-valid window and drop failed ones.

## c. Teacher
Options: **local Q3 overnight** (free, 46.2 s/window, only 2.2 h of footage per night, the PC is busy), **Modal bf16 on an H200** (2.65 s/window, about $1.20 per footage hour, weights already in the Volume, vLLM deployment proven in s64; but bf16 and Q3 scored the same (D27), so Q3 text is no worse). **Recommendation: Modal bf16** for 5 h (cost above); local only for a pilot.

Frames are prepared locally and uploaded as frames, never video. Measured: 15 windows from the eval clips through `sample_window_frames` (6 frames, 896 px, JPEG quality 85, no crop box) came to 286,922 bytes on average (261,285 to 304,563). Estimate: about 103 MB per footage hour, so 2 h 207 MB, 5 h 517 MB, 10 h 1.03 GB. The cost of preparing frames locally is **not measured**: the footage is mostly HEVC (325 of 545 files) and 67 files are 4K; seeking per window avoids a full conversion but s66 must time it on one hour first. Upload and egress prices: Unverified (s64 billed $0.13 of egress for the 72 GB weight download, BENCHMARKS.md).

Style: the rated baseline is `hype` (prompt hash 5d0d5557). **Recommendation: hype only**, with the app's full system prompt in each training example (the student is then a drop-in model: about 5.3K to 6.3K prompt tokens per window, measured in s64). Alternative: all three styles, three times the teacher cost and a student that must obey a style line; later.

## d. Student candidates
llama.cpp's `docs/multimodal.md` (read 2026-12-02) names Qwen2-VL and Qwen2.5-VL (3B, 7B, 32B, 72B) and Qwen2.5-Omni and Qwen3-Omni, **not Qwen3-VL, Qwen3.5 or Qwen3.6**. In practice this app already serves Qwen3.5-9B and Qwen3.6-35B-A3B with `--mmproj` on llama-server b10679 (docs/BENCHMARKS.md, packaging/models.json), so that family works here even though the docs page does not list it.

| model | params | license | Q4 file (measured or Estimate) | vision in llama.cpp | note |
|---|---|---|---|---|---|
| Qwen3.5-9B | 9B | apache-2.0 | 5.68 GB Q4_K_M + 0.92 mmproj, measured (packaging/models.json) | works in the app | 43.1 s/call, about the 35B's 39 s (BENCHMARKS.md), so memory is the gain, not speed |
| Qwen3.5-4B | 4B | apache-2.0 | about 2.5 to 3.2 GB (Estimate: the 9B file scaled by 4/9 and 5/9; the card's sidebar says 5B) | same family, Unverified, mmproj file Unverified | the laptop-sized option |
| Qwen3.5-2B | 2B | apache-2.0 | about 1.3 GB (Estimate) | same, Unverified | probably too weak for 6-frame commentary |
| Qwen3-VL-4B or 2B | 4B, 2B | apache-2.0 | similar | not named on the docs page, Unverified | different architecture, skip |

Licenses and "Image-Text-to-Text, causal LM with vision encoder" are from the Hugging Face cards of `Qwen/Qwen3.5-9B`, `-4B`, `-2B` and `Qwen3-VL-4B-Instruct`, `-2B-Instruct` (read 2026-12-02). The 35B for comparison: 16.85 GB Q3 + 0.90 GB mmproj, measured. Memory above is file size only; the KV cache comes on top.

**Recommendation: the 9B first.** It is the only student whose whole path (GGUF, mmproj, llama-server, the app) is proven, it fits laptops the 35B cannot (6.6 GB against 17.7 GB, and MC-9's laptop ran it), and an untuned 9B arm exists as the control. The 4B is the stretch goal if the 9B works. Untuned 9B history: 41% against the 35B's 45% on the judge, 49 s/window against 32 s (grounding.md arm c, judge numbers, not the owner's).

## e. Training
LoRA on the language model only, vision encoder and projector frozen, so the existing `mmproj-Qwen3.5-9B-F16.gguf` stays valid. Loss on the answer tokens only. Library: Hugging Face transformers + peft + trl on a Modal function (same pattern as `scripts/cloud/`); Unsloth is the faster alternative. Qwen3.5 uses gated delta networks (the cards' highlights), so support in peft, trl and Unsloth is **Unverified**: s67 starts with a 20-step smoke run.

Sequence: about 6K tokens per example, so 5 h is 1800 examples, about 10.8 M tokens per epoch (Estimate); 2 epochs, rank 16 to 64, one seed. Training speed is **not measured** and not guessed here; the table is cost per GPU hour at the two prices I found (Modal: A100 80 GB $0.000694 or $0.000747 per second, H100 $0.001192, H200 $0.001261 or $0.001386; the sources disagree, Unverified):

| GPU hours | A100 80 GB | H100 |
|---|---|---|
| 1 | $2.50 to $2.69 | $4.29 |
| 3 | $7.50 to $8.07 | $12.87 |
| 6 | $15.00 to $16.14 | $25.74 |

Against the $30 monthly credit: teacher 5 h ($6) + training up to 3 A100 hours ($8) + eval inference ($1) is about $15, one month. Two training attempts still fit. **Recommendation: A100 80 GB, stop at 3 GPU hours per attempt**, measure tokens/s on the smoke run first and cut the footage if the projection exceeds the cap.

Split by performance: whole events, never by window or file. Hold out about 15% of windows as validation, chosen by event (the owner groups files in MC-15 notes or by date for dated names). Homecoming 2026 (including `IMG_3655.MOV` and any other angle of it) is in neither train nor validation. Validation loss is a smoke signal only; the verdict is the owner's rating.

## f. Conversion and serving
Steps: merge the LoRA into bf16 weights, `convert_hf_to_gguf.py`, `llama-quantize` to Q4_K_M, serve with llama-server `-m student.gguf --mmproj <existing 9B mmproj>`. Alternative that skips merging: `convert_lora_to_gguf.py` and `llama-server --lora`; adapter support for this architecture is Unverified. Risks: (1) the converter and quantizer for a merged Qwen3.5 are Unverified (the unsloth GGUFs prove the architecture converts, not that a merge does); (2) the text model's tensor names must match the original so the old mmproj fits; (3) Q4 loses some of the tuning; (4) chat template and `--jinja` must be unchanged. Check: the converted GGUF answers the app's request with schema-valid JSON on 4 windows.

Fallback: if conversion fails, rate the student served by vLLM on Modal (the s64 vLLM deployment with the merged bf16 weights). That keeps the quality verdict but not the "runs on a laptop" claim, which stays untested.

## g. Evaluation
Arms on the same 5 clips, same prompt, same settings, 2 runs each: **tuned student** (Q4_K_M), **untuned student** (the 9B Q4_K_M the app ships), **35B baseline**. The 35B arm reuses the 30 lines the owner already rated (base_local, 26 of 30): no new minutes. Rating is blind from the strip, as `owner_pool.py` does, about 1 minute a line (D25: 40 more lines about 40 more minutes).

Rules that can fire at about 87% (numbers from `owner_pool.newcombe`, exact):
- **A, tuning helps** (tuned against untuned, same size): tuned at least 15 points above untuned and the Newcombe 95% interval above 0. At 40 lines each: untuned 26 of 40 (65%) needs tuned at least 34 of 40 (85%); untuned 22 (55%) needs 31 (77.5%); untuned 28 (70%) needs 36 (90%). It can fire while untuned is at or below about 75%; above that nothing is detectable, so it is a stated limit, not a failure. The 9B's untuned owner rate is unknown (the judge's 41% is not comparable).
- **B, student is close to the 35B** (non-inferiority): lower end of the Newcombe interval of (student minus 35B) above -20 points. With 40 student lines against the 30 reused: student 34 of 40 (85%) gives -17.9 and passes, 33 of 40 gives -20.7 and fails. At -15 points the same test needs about 50 lines each, or 60 for room (equal rates at 86.7% give a half-width of 18.2 at n = 30, 15.3 at 40, 14.1 at 50, 12.6 at 60, 9.5 at 100). **Recommendation: margin 20 and 40 lines per student arm**, stated as "no more than 20 points worse", which is generous; it is the owner's call.
- Both can pass, one, or neither; the report states each separately.

Owner minutes: 40 + 40 new lines is **80 minutes**, inside the 1.5 h break window. Adding a humor rating (`blind_review.py humor`, 1 to 5 with anchors) is **not recommended** this round: it costs minutes the grounding rules need, and a student trained on the 35B's text copies its humor; add it only if minutes remain.

Measured without the owner, per arm: schema-valid rate, failed windows, s/window (same PC), peak memory of llama-server (process working set, GPU memory from Task Manager), file size.

## h. Session plan
Steps in order, at the owner's pace, no fixed dates:
1. s66: teacher data (frame preparation, 1 h pilot, then the rest of the 5 h on Modal; dataset kept outside the repo). No owner time.
2. s67: training and conversion (smoke run, LoRA on an A100 with the 3 GPU hour stop, merge, GGUF, Q4, 4-window schema check). No owner time.
3. s68: eval runs (tuned and untuned 9B, 2 runs each) and the blind rating pool: 40 lines per student arm plus 10 anchors from the owner's Dec 1 35B lines. No owner time.
4. Owner rating: 90 lines, about 90 minutes.
5. s69: report and decision. No owner time.

## i. Questions for the owner before s66
1. **Footage (MC-15):** sort it. In notes, mark which files are the Homecoming 2026 performance (other angles besides `IMG_3655.MOV`) and, if you can, which performance or event each kept file belongs to (the split is by event).
2. **Size:** 2, 5 or 10 kept hours? Recommended 5 (about $6 teacher). If less than 5 h are kept, use all of it.
3. **Teacher:** Modal bf16 (recommended, about $1.20 per hour) or local Q3 overnight (free, 2.2 h per night)?
4. **Student:** the 9B first (recommended) or go straight to the 4B (smaller, riskier)?
5. **Style:** hype only (recommended) or all three?
6. **Margin:** is "no more than 20 points worse than the 35B" an acceptable bar for B, with 40 lines per arm and about 80 minutes of rating? Or accept 15 points and 60 lines per arm (about 120 minutes, over the 1.5 h you offered)?
7. **Budget:** may s66 and s67 together use about $15 of the $30 monthly Modal credit, and stop a training attempt at 3 GPU hours?
8. **Clearance:** the footage is cleared for Modal (2026-12-01). Is the trained model's output only for your own use, or might the weights be shared? Sharing needs a separate decision, since the weights are trained on frames showing people.
9. **Filter:** train on every schema-valid teacher window (recommended) or drop windows you would consider bad? The second needs your ratings and costs minutes.

## j. The dataset (s66, 2026-12-02)
Built by `backend/scripts/teacher_data.py` (seed 66) into `C:\Users\ryanp\Downloads\maneframe_distill`, outside the repo. Costs and timing: docs/BENCHMARKS.md, session 66.
- Per-event cap c = 10.768 min; 32 groups; 161 kept files usable, 101 used; left out: 363 not keep, 10 without a note, 11 under 10 s. Selected 1803 windows, 298.2 footage minutes, 183 segments of up to 2 min (each its own clip: times, crop box and context start fresh).
- 1803 examples, 0 failed windows. Train 1568 windows in 28 groups; validation 235 windows (13.0%) in 4 whole groups.
- On disk: `dataset.jsonl` 31,884,621 bytes, 10,788 frames 1,026,839,956 bytes, the whole folder 1,092,682,802 bytes (`du -sb`). One example is the messages as sent with relative image paths, the raw teacher JSON as the assistant message, and metadata.
- Teacher output: 5363 lines, 5254 distinct; 1758 windows have 3 quips, 44 have 2, 1 has 1; 1 quip has a time outside its window; no empty `seen`; longest prompt 6702 tokens, longest answer 169.
- Checked on the written dataset: every image path is relative and exists, no window from IMG_3655.MOV, a Homecoming 2026 note or an empty note, every file is a keep, no group in both splits. The `hoco` group is one file noted 2025.
- Not checked: whether each line is true to its frames (D28 accepts about 13% imperfect lines). One pilot clip is stored with a wrong rotation flag by its phone, so its frames are sideways, as they would be in the app; the other segments were not looked at.

| group | files | kept min | selected min | windows | split |
|---|---|---|---|---|---|
| 100 birthday celebration | 1 | 12.8 | 10.7 | 64 | train |
| aam | 3 | 34.4 | 10.7 | 64 | train |
| alhambra high school | 2 | 27.2 | 10.7 | 64 | train |
| all cal | 2 | 43.2 | 10.7 | 64 | train |
| axe rally | 5 | 34.6 | 10.7 | 64 | train |
| berkeley high school | 6 | 49.4 | 10.6 | 64 | train |
| cal academy | 3 | 27.7 | 10.7 | 65 | train |
| cal day | 2 | 24.9 | 10.7 | 64 | train |
| children fairyland | 4 | 35.3 | 10.7 | 64 | train |
| community college performance | 2 | 7.6 | 7.6 | 46 | train |
| culture show | 2 | 8.7 | 8.7 | 52 | train |
| demo video | 1 | 0.9 | 0.9 | 6 | train |
| duc vien mid autumn festival | 15 | 42.5 | 10.7 | 66 | train |
| eau night market | 5 | 19.1 | 10.8 | 65 | train |
| elementary school performance | 5 | 60.6 | 10.7 | 64 | train |
| emeryville lny | 1 | 9.8 | 9.8 | 59 | train |
| high school | 3 | 6.0 | 6.0 | 36 | train |
| hoco | 1 | 4.6 | 4.6 | 28 | train |
| horse gen debut | 10 | 25.5 | 10.7 | 67 | train |
| lny | 2 | 23.4 | 10.7 | 64 | train |
| mahjong night | 2 | 18.8 | 10.7 | 64 | validation |
| misc performance | 1 | 7.3 | 7.3 | 44 | train |
| monster pho | 2 | 12.5 | 10.7 | 64 | train |
| on campus performance | 1 | 7.0 | 7.0 | 42 | validation |
| open house | 7 | 4.2 | 4.2 | 28 | train |
| practice | 57 | 200.8 | 10.7 | 65 | train |
| preschool performance | 4 | 32.9 | 10.6 | 64 | train |
| san leandro night market | 4 | 29.5 | 10.7 | 65 | validation |
| snake gen debut | 1 | 7.3 | 7.3 | 44 | train |
| uc berkeley performance | 1 | 10.6 | 10.6 | 64 | validation |
| vsa first gen meeting | 4 | 14.0 | 10.7 | 65 | train |
| wedding | 2 | 16.8 | 10.7 | 64 | train |

## k. Training (s67, 2026-12-03)
Done with `backend/scripts/cloud/modal_train.py` (DECISIONS D29). All times, losses, costs, file hashes and the schema check: docs/BENCHMARKS.md, session 67. Files are in `C:\Users\ryanp\Downloads\maneframe_distill\student`, outside the repo, and in the Modal Volume `maneframe-train`.
- **Base and libraries:** Qwen/Qwen3.5-9B, revision c202236235762e1c871ad0ccb60c8ee5ba337b9a; Unsloth 2026.11.13, torch 2.14.1 (cu130), transformers 5.17.0, peft 0.22.0. Unsloth loaded the model and attached the LoRA without changes (the "Unverified" library support in section e is settled). 248 modules, 43,278,336 trainable parameters, all in `model.language_model` (attention, the gated delta layers' projections, MLP); the run refuses any other trainable parameter.
- **Prompt format:** on all 1803 rows, with the real tokenizer, the rendered training text is the inference prompt (`enable_thinking=False`) followed by exactly the raw answer and `<|im_end|>`, and no token spans the join. Labels mask everything before the answer. The shipped GGUF's chat template differs from Qwen's in tool calls and in the default for thinking; with thinking off and no tools both give the same prompt (from reading the difference, not from rendering both).
- **Lengths:** longest example 6836 tokens, maximum length 6868 (longest plus 32), nothing truncated, no packing. Answers are 49 to 169 tokens with the end-of-turn token.
- **Image tokens per frame:** 448 for 9584 of 10,788 frames; the rest (other aspect ratios): 432 (240), 308 (240), 440 (168), 280 (144), 441 (144), 456 (124), 364 (72), 336 (72). One validation window: 6 frames of 448, 6504 prompt tokens; llama-server reports 6506 for it. Mean over the 235 validation windows 6534.8, longest 6682.
- **Run:** 20-step smoke run, then 2 epochs, 196 steps (98 per epoch), cosine with 10 warmup steps. Validation loss on all 235 windows went from 0.8700 to 0.7000; from step 100 on it moved by less than 0.006, while single-step train loss fell to about 0.6. Not used to choose a checkpoint.
- **Merge:** the LoRA is added to the base safetensors shard by shard, so tensor names are unchanged; 248 tensors adapted, 333 vision tensors untouched; for 3 modules the merged change equals the trained one (difference 0.0).
- **Conversion:** b10679's `convert_hf_to_gguf.py` and `llama-quantize` worked on both arms (section f's risks 1 to 4 did not occur). `--no-mtp`, because the shipped 9B has 32 blocks and no MTP tensors.
- **Result:** both GGUFs load in llama-server b10679 with the shipped mmproj and answered the app's request with schema-valid JSON on 4 of 4 windows. Whether the tuned lines are better is s68's question; nothing here measures it.
- **Budget (D28, about $15):** s66 metered +$2.18, s67 +$6.87 (GPU $5.12 of it at Modal's $0.000747 per second).

## l. Eval runs and pool (s68, 2026-12-03)
Done by the s64 path (`eval_commentary.py --arm`, 5 clips, 20 windows, prepared copies, hype, prompt hash 5d0d5557, 6 frames, `-c 8192`), DECISIONS D30. All four runs come from commit `51e1f4f56d`, clean tree. Per-run numbers: docs/BENCHMARKS.md, session 68.
- **Runs:** llama-server b10679 (Vulkan, port 8077, start.ps1's arguments), one server per arm in the order tuned1, tuned2, base1, base2. Each GGUF was checked by `--expect-gguf` (exact file name) before the first window. 20 of 20 windows in every run, 0 failed, every call sent with the JSON schema and ended with `stop`, no retry. Lines: tuned 60 and 60, base 58 and 59. `--expect-gguf` is new; without it the local arm still needs the 35B.
- **Pool:** `backend/scripts/student_pool.py make` wrote `logs/grounding/judge_check/s68/`: 90 lines (40 student_tuned, 40 student_base, 10 base_local anchors, 2 per clip; seed 68), 90 strips, `index.html`, `sheet.csv`, `key.csv`. No cell was short. In headless Chromium the page loaded 90 lines and 90 strips with 0 console errors; its saved answers use their own key, so the Dec 1 verdicts do not appear on it. One quip contains the word "anchor" as commentary; nothing else on the page or the sheet names an arm or an anchor.
- **Report:** `student_pool.py report` exits 1 until all 90 are rated; it is tested on synthetic ratings and not yet run on real ones (s69). It applies rules A and B (B also for student_base, not deciding), the anchor drift flag, and the per-run measured numbers.
- **Not measured:** whether the tuned lines are better. The owner rates them in MC-16.

## m. Result (s69)
`student_pool.py report` on the owner's 90 ratings (MC-16, 2026-12-03), rated from the strip only; decision D31. Burst 3 closes with no win: tuning did not help, and the tuned student is not shown to be within 20 points of the 35B. It is also not shown to be worse than the untuned one: rule A's interval includes 0.

| group | n | grounded (yes) | no | unclear | rate | Wilson 95% interval |
|---|---|---|---|---|---|---|
| student_tuned | 40 | 29 | 8 | 3 | 72.5% | 57.2% to 83.9% |
| student_base | 40 | 34 | 4 | 2 | 85.0% | 70.9% to 92.9% |
| base_local (Dec 1) | 30 | 26 | 1 | 3 | 86.7% | 70.3% to 94.7% |
| anchors (new ratings) | 10 | 9 | 1 | 0 | 90.0% | 59.6% to 98.2% |

- **Rule A (tuning helps): fails.** student_tuned minus student_base -12.5 points, Newcombe 95% interval -29.8 to +5.6. With the untuned arm at 34 of 40, only 40 of 40 tuned would have passed (39 of 40 gives -0.6 to +26.7).
- **Rule B (deciding, no more than 20 points below the 35B): fails.** student_tuned minus base_local -14.2 points, interval -31.5 to +5.8. Reported, not deciding: student_base minus base_local -1.7 points, interval -17.9 to +16.5, passes. That holds for our own Q4_K_M from the s67 pipeline on these 5 clips, not for the file the app ships.
- **Anchors:** 9 of 10 keep their Dec 1 side; 1 moved (hoco2026_03_close t=10.8, unclear to yes). No drift flagged (flag at 3).

Owner failure types on lines rated no or unclear:

| group | inv | pose | face | who | unread | named | untyped |
|---|---|---|---|---|---|---|---|
| student_tuned | 2 | 2 | 2 | 0 | 1 | 3 | 1 |
| student_base | 2 | 1 | 0 | 0 | 0 | 2 | 1 |
| anchors (new) | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| base_local (Dec 1) | 1 | 0 | 0 | 0 | 2 | 0 | 1 |

Measured per run, no owner (commit `51e1f4f56d`):

| arm | run | windows | failed | schema-valid | calls | s/window mean | peak working set | GGUF size |
|---|---|---|---|---|---|---|---|---|
| student_tuned | 1 (s68tuned1) | 20 | 0 | 20 | 20 | 43.9 | 0.92 GiB | 5.24 GiB |
| student_tuned | 2 (s68tuned2) | 20 | 0 | 20 | 20 | 46.1 | 0.92 GiB | 5.24 GiB |
| student_base | 1 (s68base1) | 20 | 0 | 20 | 20 | 48.5 | 0.92 GiB | 5.24 GiB |
| student_base | 2 (s68base2) | 20 | 0 | 20 | 20 | 42.5 | 0.92 GiB | 5.24 GiB |

GPU memory is not recorded (integrated GPU); the working set is far below the GGUF size and is not the model's memory (BENCHMARKS session 68).
- **Not measured:** why tuning did not help (the teacher's imperfect lines, the merge and Q4 step, or chance); humor.
