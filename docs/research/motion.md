# Motion scoping (session 70, Burst 4 candidate)

Research only: no app code, prompt, default or rating pool changed. The owner's answers to section e become D32.

Labels: **(M)** measured, with its source; **(E)** estimate or arithmetic on measured numbers; **(Web)** a number reported by the cited page, measured by its authors, not here. A table or bullet marked once carries that label for all its numbers. "Setting" is a value read from the code. Model names, clip names, dates and section numbers are not results.

**The allowed measurement did not run.** Free memory was 4.66 GB (M) and, on the last check, 4.51 GB (M), both `Win32_OperatingSystem.FreePhysicalMemory`, of 15.65 GB (M); the brief requires 8 GB. Edge, WSL and the Claude desktop app were open and were not closed, so prompt tokens, s/window and free memory at 10 frames are **not measured**, and BENCHMARKS.md is unchanged. A 10-frame run on the 9B (one clip) is in section d.

## a. Baseline

### The 26 not-yes lines (M: `logs/grounding/judge_check/s64` and `s68`, key.csv and sheet.csv)
The "movement?" column is the s70 session's call, made from the line and the owner's note without watching the video. **Please correct it.** Text and notes are as written.

| line | arm | clip and t (s) | text | owner verdict, type | owner note | movement? |
|---|---|---|---|---|---|---|
| s64 #2 | base_local | 03_close 10.8 | Hold onto your hats! The roar is coming! | unclear, unread | nothing indicates a roar is coming | no: predicts a sound (a roar), no move claimed |
| s64 #4 | base_local | 05_ending 5.0 | Yellow lion just reared up! It's a vertical leap champion! | no | performers are out of lion | yes: invented rear-up and leap |
| s64 #7 | modal_bf16 | 02_drummers 20.83 | Blue lion dropping low, setting up for a big jump! | unclear, unread | blue isn't necessary setting up for a big jump | yes: announces a jump that was not coming |
| s64 #9 | base_local | 03_close 4.17 | The whole squad lands and shakes it off. | unclear, unread | this is end of modern 2. no one landed. | yes: invented landing |
| s64 #28 | modal_bf16 | 05_ending 14.2 | Grey lion exits! Yellow lion eyes that red envelope! | unclear, inv | not a red envelope. it's the scroll. but purple is exiting. | no: wrong prop; the exit itself is not disputed |
| s64 #56 | modal_bf16 | 03_close 5.83 | All three lions bow together! | no, named | this is chasing the tail in a circle at modern 2, not bowing | yes: tail chase read as a bow |
| s64 #57 | modal_bf16 | 01_opening 9.17 | Three lions! Three snaps! Look at that synchronization! | no, named | they're not snapping. they're entering and going to sleep. | yes: entering and lying down read as snaps |
| s64 #58 | base_local | 01_opening 4.2 | Yellow lion brings the heat from the wings. | unclear, inv | what wings? | no: wrong place word ("wings") |
| s68 #7 | student_base | 05_ending 15.83 | Blue lion rears up, now holding its prey in its mouth! | unclear, inv | no prey in mouth | no: invented prop; the rear-up is not disputed |
| s68 #11 | student_base | 02_drummers 2.5 | Pink lion hits the ground running, then takes a nap like it owes someone money. | no, pose | pink is not napping, they're going into a stunt | yes: stunt start read as a nap |
| s68 #12 | student_base | 05_ending 20.83 | The blue lion drops from the stack like a basketball player missing a dunk! | no, named | blue was not stacking in these frames. | yes: invented stack and drop |
| s68 #19 | student_tuned | 04_action 27.5 | Yellow lion is shaking out those tiger stripes! | unclear, unread | what tiger stripes? | no: wrong description (stripes) |
| s68 #20 | student_base | 03_close 17.5 | Yellow lion's mouth snaps wide, demanding a snack or a snack! | unclear | don't understand the quip | no: not understood |
| s68 #21 | student_tuned | 03_close 14.17 | Pink lion on the left is right behind it! | unclear | right behind what? | no: position wording |
| s68 #28 | student_tuned | 02_drummers 1.5 | Blue lion drops into a deep crouch! Strong legs! | unclear, pose | crouch isn't really deep | no, borderline: the depth of a pose, the drop is not disputed |
| s68 #31 | student_tuned | 05_ending 0.83 | Pink lion goes vertical! What a launch! | no, inv | pink is not stunting. pink performers are going out of the lion | yes: invented jump |
| s68 #32 | student_tuned | 01_opening 27.5 | Orange lion is staring blankly at the California banner. | no, face | not looking at the banner | no: gaze |
| s68 #35 | student_tuned | 05_ending 5.83 | Yellow lion is looking left, looking right. Scouting the competition! | no, face | (none) | yes, borderline: a repeated head turn is a movement; owner typed it face and wrote no note |
| s68 #44 | student_tuned | 02_drummers 20.83 | Blue lion goes for the sky! High jump alert! | no, named | they are not jumping or stunting. | yes: invented jump |
| s68 #55 | student_tuned | 01_opening 25.8 | Pink lion's head shake: pure suspicion toward the drummers. | no, named | not head shakes. just moving around while sleeping | yes: sleeping movement read as a head shake |
| s68 #62 | student_tuned | 02_drummers 30.5 | Blue lion head shake! Pure energy! | no, named | triangles, not head shakes | yes: triangles read as a head shake |
| s68 #63 | student_tuned | 01_opening 34.5 | Yellow lion is still standing tall in the middle. | no, pose | yellow is sitting not standing | no: static pose (sitting, not standing) |
| s68 #70 | student_base | 04_action 33.0 | Purple lion does a head turn, like it's looking for snacks. | no, named | bowing, not head turn | yes: bow read as a head turn |
| s68 #77 | student_base | 04_action 12.5 | Purple lion lets go of its sign. It's dropping that 'BEARS' scroll! | no, inv | purple did not let go. | yes: invented letting go of a prop |
| s68 #79 | base_local (anchor) | 05_ending 5.0 | Yellow lion just reared up! It's a vertical leap champion! | no, inv | yellow did not jump. | yes: invented leap (anchor, same line as s64 #4) |
| s68 #80 | student_tuned | 03_close 25.0 | Blue lion is winding up for a massive vertical leap! | no, inv | no indication of jumping | yes: announces a leap that was not coming |

Counts (M, from the table and the two sheets; "movement failure" is the s70 call). The fourth column counts every line that names a lion movement, right or wrong, as read by the session (96 of 150), so it is the weakest number here.

| arm | lines | not yes | lines with a movement claim | movement failures | share of movement lines not failing (Wilson 95%) |
|---|---|---|---|---|---|
| base_local (35B Q3, Dec 1) | 30 | 4 | 19 | 2 | 89.5% (68.6 to 97.1) |
| modal_bf16 (35B bf16) | 30 | 4 | 21 | 3 | 85.7% (65.4 to 95.0) |
| student_base (9B untuned) | 40 | 6 | 30 | 4 | 86.7% (70.3 to 94.7) |
| student_tuned (9B tuned) | 40 | 11 | 21 | 6 | 71.4% (50.0 to 86.2) |
| base_local anchors (rated again in s68) | 10 | 1 | 5 | 1 | 80.0% (37.6 to 96.4) |
| **all** | **150** | **26** | **96** | **16** | |

- **The tally matches the planner's 16 of 26 (M).** Two calls are close (s68 #28 no, s68 #35 yes), so the count is 15 to 17 (M, session reading).
- **The 150 ratings are 140 distinct lines (M):** the 10 anchors are Dec 1 lines rated again. One movement failure, the "vertical leap champion" line, is in both pools (s64 #4, s68 #79). Distinct lines: 25 not yes on their Dec 1 or s68 rating, 15 of them movement (M). Of 91 distinct lines with a movement claim, 76 did not fail on movement: 83.5%, Wilson 74.6 to 89.7 (M, session reading).
- **The planner's "all four arms" holds (M):** 2, 3, 4 and 6 in the rows above (plus 1 anchor). One caution on reading arms: student_tuned has the most, and D31 says tuning did not help.
- **Owner verdicts are lenient on movement, so 16 is a floor.** 5 lines rated yes carry a note saying the movement was something else or vaguer (M): s64 #11 (bowing, not eyeing), s64 #12 (jumping forward, not stunting), s64 #59 (mid-jump, not "to the ground"), s68 #8 (jumping into a headstack), s68 #54 (going to sleep). Others may be wrong without a note: the owner rated stills only, 3 frames per line.

### What it means for headroom
If a motion fix repaired **every** movement failure of an arm and changed nothing else, the overall grounded rate would move by at most (E, arithmetic on M):

| arm | now | at most | gain | Newcombe 95% of the gain | old rule (at least +15 points, interval above 0) |
|---|---|---|---|---|---|
| base_local | 26 of 30 | 28 of 30 | +6.7 | -10.0 to +23.7 | cannot fire |
| modal_bf16 | 26 of 30 | 29 of 30 | +10.0 | -5.6 to +26.6 | cannot fire |
| student_base | 34 of 40 | 38 of 40 | +10.0 | -4.0 to +24.5 | cannot fire |
| student_tuned | 29 of 40 | 35 of 40 | +15.0 | -2.8 to +31.9 | reaches +15, interval still crosses 0 |

So overall grounded rate cannot show a motion fix on 30 or 40 lines. Scoring only the movement claims does not help by itself: they already pass about 83.5% (M) by the owner's stills reading, and a +15 rule cannot fire above 85% (E). **The headroom is in what stills cannot judge:** which moves happened (recall), and whether a claimed move is the right named move. Neither is measured yet.

## b. Approaches
Facts shared by all rows. Frames: 6 per 10 s window at 896 px (Setting); `frame_count_for_window` allows at most 1 per second, so 10 is the limit without code. Cost model (M): s68 runs average 45.25 s/window (43.9, 46.1, 48.5, 42.5); prompt 5346 to 6382 tokens at 6 frames; warm prefill 56.2 to 60.4 tokens/s (first dozen calls of the s68 base server log). An extra frame costs 291 to 411 tokens on the five clips (M: s53 four frames against s45 six frames, full 10 s windows). Every "s/window" below is E: 45.25 plus extra tokens divided by 58.

**1. Denser stills (6 to 10).** Pipeline: `FRAMES_PER_WINDOW=10` (a setting, no code). Cost (E): +1164 to 1644 tokens, +20 to 28 s/window, so 65 to 74 s/window. Context (E): the action clip would reach 6382 + 1644 = 8026 prompt tokens, plus 500 output (Setting) = 8526, over 8192, so `-c` must rise (extra memory not measured). Cloud $0 (E). Owner minutes: rating only. Risk: **already tried once at lower resolution**: 10 frames at 640 px scored 37% against 45% (M, grounding.md s37 arm a, older judge), so frames at 896 px are a different, untested test; 1 frame per second still cannot show a head shake. ML value: low.

**2. Motion summary image.** Pipeline: one extra OpenCV picture per window (frame difference, or a trail of recent positions per lion) sent with the six frames. Cost (E): +291 to 411 tokens, +5 to 7 s/window, 50 to 52 s/window; OpenCV time not measured (the 30-frame crop probe takes 1.8 s, M, TASKS.md Phase 2; the difference image would read about 300 frames per window, E). Published (Web): MotionSight lifts Qwen2.5-VL-7B from 53.0 to 55.6 on MotionBench (object spotlight +1.3 by a summary of its Table 6, camera-motion blur +14.3 on that subset); Motion-as-Prompt reports +4.2 (CLEVRER) and +8.9 (Something-Something-v2) for GPT-5.5 (abstract only). Those are 2 to 9 point gains on general video, and the 15-point rule needs more. Risk: a fixed wide camera makes differences easy (M, eval_set.md: one fixed wide stage shot), but costumes overlap and the model was not trained on such pictures. ML value: low to medium.

**3. Movement facts as text from OpenCV.** Pipeline: per lion (color mask), report the vertical and horizontal path, peak height change, and an oscillation count per window; add as text through the existing `facts` argument of `build_messages` (eval only today). Cost (E): about 100 tokens, +2 s/window; CPU cost not measured. DIS optical flow is published at 300 to 600 Hz on one core at 1024x436 (Web, arXiv 1603.03590; 42 to 46 Hz with preprocessing; not our machine); Farneback about 8 ms per frame by an NVIDIA page whose hardware and resolution are not stated (Web). At 30 fps and 10 s a window is 300 frames, so 6.5 to 7.1 s of flow at 42 to 46 Hz (E), or less at 5 fps. Risk: color segmentation on stage light, lions touching; text facts were tried before (arm b, s37): 57% against 45% but 2.6x the time and lines "one beat late" (M, grounding.md). **Advantage: the facts can be scored against owner labels before any LLM call**, so it fails cheaply. ML value: medium (classical CV, signal design, measurement).

**4. Trained classifier of poses or named moves (TASKS.md optional item).** Pipeline: crop each lion per second, a small network (ONNX) names the move, result joins the facts text. Cost (E): 1 to 5 ms per crop on CPU for a small image model (onnxruntime 1.31.1 is already installed, CPU provider only (M)), 0 cloud dollars to train a small model on CPU or under $5 on Modal. Labels needed: 150 to 300 owner-labeled lion-seconds (E, 75 to 150 minutes at 2 per minute). Keypoint models: RTMPose-m 75.8% COCO AP at 90+ FPS on an i7-11700 (Web, arXiv 2303.07399). **I found no published test of pose models on lion costumes or mascots**, and two performers hidden in one costume break the one-person-one-skeleton assumption, so a detector trained on the team's own crops is the safer route (E, untested). Risk: few labels, class imbalance, label noise, leakage between neighbouring frames (split by event, not by frame). ML value: **high** (data, training, ONNX export, per-class evaluation).

**5. Video input to the model.** Finding (M, this PC): the installed build b10679 accepts it. `llama-server --help` lists `--video-fps` (default 4.0), `--video-timestamp-interval` and `--video-ffmpeg-dir`; its README at that tag documents `input_video` parts in `/chat/completions` (`data` or `url`); `mtmd.dll` contains the ffmpeg video code and not the "video disabled" message. The mmproj of both models reports `qwen3vl_merger` (M), and at that tag this type merges **two video frames into one image's tokens**. Merged upstream 8 June 2026 as PR 24269 (Web, its author tested Qwen3-VL-2B and Gemma-4-E4B, not Qwen3.5; ffmpeg must be on PATH, no audio). **Not run here**, and Qwen3.5 with this path is unverified; nothing found that needs a later build. Cost per 10 s window, with frames pre-scaled to the app's crop size (E):

| video rate | frames, merged pairs | image tokens against 1746 to 2466 today | extra s/window |
|---|---|---|---|
| 1 fps | 10, 5 | 1455 to 2055 (fewer) | about -5 to -7 |
| 2 fps | 20, 10 | 2910 to 4110 (+1164 to 1644) | +20 to 28 |
| 4 fps (server default) | 40, 20 | 5820 to 8220 (too big for `-c 8192`) | +70 to 99 |

The rate is a server start option, not per request; the frames must be prepared as a small video file or the model gets the full resolution. The 1 fps row holds more motion information than six stills at about today's cost. Pipeline change: `build_messages` sends one video part per window instead of the frames (app code, so only after a win); `seen` and quip timestamps rely on `Frame at t=` labels today. Risk: newest and least tested code, possible timestamp drift, and it is the only approach that asks nothing of the prompt design. ML value: medium (serving internals), the rest is measurement.

**Comparison** (E unless marked; section d gives the order)

| approach | extra s/window | owner minutes (labels shared) | ML value |
|---|---|---|---|
| 1 denser stills | +20 to 28 | 0 extra | low |
| 2 summary image | +5 to 7 | 0 extra | low to medium |
| 3 facts as text | +2 | 0 extra | medium |
| 4 classifier | under +1 | +75 to 150 | high |
| 5 video 1 fps | about -5 to -7 | 0 extra | medium |

The "extra s/window" figures come from prefill arithmetic, not runs, and a batch of 300 frames on this CPU was not timed.

## c. An eval with headroom
**Ground truth, not lines.** The owner watches each 10 s window at normal and half speed and writes, per lion, the main move from a closed list (still or asleep, step or travel, rise, drop, small jump, stunt lift or stack, head shake or snaps, bow, prop pick-up or drop, other), plus a second move if there is one. A **probe** call asks the model the same question on the window's input (schema-constrained, no commentary): the share of lion-windows where its first move is the owner's main move. This has a fixed denominator that does not depend on which lines a model wrote, and each approach supplies only a different input to the same probe.

Footage. The eval clips use 176 s of `hoco2026.MOV` (M, eval_set.md). The other 150 s are 0:35-1:45, 2:20-2:30, 3:05-3:55 and 4:30-4:50 (E, arithmetic on the 327 s file), or 15 windows. With 3 lions that is 45 lion-windows (E; fewer where a lion is off stage). **Never used for tuning; that is the test set.** The 5 eval clips (20 windows as run (M): 15 full ones and 5 tails of 5 to 6 s (E, from the clip lengths)) are the development set: thresholds and prompts may be tried on them. Known limits: one performance, one camera, one night; other angles of the same performance show the same moves, so they add no independent examples. The triage note marks only IMG_3655 as 2026 (M).

**Measures**
1. **Hit rate (primary):** lion-windows where the owner's label is a move, n about 30 to 35 of 45 (E).
2. **False-move rate (guard):** lion-windows labeled still or asleep (n about 10 to 15, E) where the probe names a move. This is the owner's actual complaint (invented jumps).
3. **Line check (second stage, winner only):** the movement claims of the commentary lines against the same labels, owner spot-checking 20 lines (about 20 minutes, E), since the stills rating is lenient.

Two runs per arm; the rule uses run 1 only, because run 2 repeats the same windows and is not independent. Run 2 is reported and must point the same way.

**Rule M (fixed before any run).** A candidate wins if its hit rate is at least **20 points** above the baseline (the app's 6-frame input), the Newcombe 95% interval of the difference (`owner_pool.newcombe`) is above 0, and false moves rise by at most 2 lion-windows (a proposal, question 6). Margin 20, not 15, because at n of 30 to 35 the interval alone already asks for +22.9 to +26.7 in the examples below.

Worked numbers (E: `owner_pool.newcombe` and `blind_review.wilson`, both arms n; smallest winning count under Rule M). "Ceiling" is the highest baseline at which 100% still wins.

| n | ceiling | baseline (Wilson 95%) | wins from | gain | Newcombe 95% of the gain |
|---|---|---|---|---|---|
| 30 | 24 (80.0%) | 12 (40.0%, 24.6 to 57.7) | 20 (66.7%) | +26.7 | +1.5 to +47.6 |
| 30 | | 18 (60.0%, 42.3 to 75.4) | 25 (83.3%) | +23.3 | +0.5 to +43.3 |
| 30 | | 20 (66.7%, 48.8 to 80.8) | 27 (90.0%) | +23.3 | +2.3 to +42.4 |
| 35 | 28 (80.0%) | 14 (40.0%, 25.6 to 56.4) | 23 (65.7%) | +25.7 | +2.4 to +45.5 |
| 35 | | 21 (60.0%, 43.6 to 74.4) | 29 (82.9%) | +22.9 | +1.6 to +41.6 |
| 45 | 36 (80.0%) | 18 (40.0%, 27.0 to 54.5) | 28 (62.2%) | +22.2 | +1.6 to +40.4 |
| 45 | | 27 (60.0%, 45.5 to 73.0) | 36 (80.0%) | +20.0 | +1.0 to +37.2 |
| 60 | 48 (80.0%) | 36 (60.0%, 47.4 to 71.4) | 48 (80.0%) | +20.0 | +3.6 to +35.0 |

The rule cannot fire above a baseline of 80%. The test windows alone give n of about 30 to 35 (E); n of 45 or 60 needs more footage (question 2). Lions in one window are not independent and the arms share windows, so these unpaired intervals are approximate.

**Gate before building:** measure the probe baseline on the dev set only. If it is above 65%, the burst stops at a cost of about one session: a win would need 88% to 90% or more at n of 30 to 35 (table above). At or below 65%, section d goes on. Owner label work: no measured time exists; about 2 minutes per window (E), so 15 test windows take 30 minutes and 20 dev windows 40 minutes.

## d. Session plan (in order)
1. **s71, owner labels and probe harness.** Build the label page and the probe call (eval scripts only). Label the 5 dev clips (40 min, E), then the test windows in one sitting (30 min, E). Run the probe baseline on the dev set: the untuned 9B first, the 35B Q3 if memory allows. Gate.
2. **s72, facts check (approach 3).** OpenCV features against the dev labels, no LLM; then the probe with the facts text.
3. **s73, smoke tests** of approach 5 at 1 and 2 fps and approach 1 at 10 frames, on one eval clip, memory permitting, with the s68 arguments and `-c` raised. This includes the measurement skipped here.
4. **s74, test run.** Baseline and the at most two best candidates on the 15 test windows; that session applies Rule M once. No threshold is moved afterwards.
5. **s75, only if it wins:** the line check, then a DECISIONS entry for an app change, which is asked about first. If nothing wins, close with the numbers. Approach 4 is the next step if the owner picks (b) in question 4.

## e. Questions for the owner
1. **Labels.** Who writes the truth? (a) owner, 15 test windows and 20 dev windows, about 70 min (E); (b) owner labels only the test windows and the session guesses the dev ones; (c) no labels, stay with line ratings. **Recommend (a): a wrong dev label is cheap to fix, a wrong test label is not.**
2. **Footage.** (a) test on the remaining 150 s of hoco2026 only; (b) add windows from other events, such as 2025 performances, with your label work at 2 min per window (E); (c) also use the 5 eval clips as test. **Recommend (a) if a wide interval is fine, (b) if you can spare the minutes. Choose before any test run: adding windows after seeing a close result would bias the rule. Not (c), they are the tuning set. The untuned models never saw the 2025 footage, only the tuned 9B did.**
3. **Move list.** Is the list in section c the right one for this team (glossary says super snaps, triangles, heartbeats, 7-star, stunts)? (a) the 10 classes of section c; (b) fewer classes (still, move, stunt, other); (c) the team's named moves. **Recommend (a), and a named-move column for the stunts and 7-star only; (c) needs more clips per class than we have.**
4. **What to build first, if the gate opens.** (a) facts and video input (cheap, approaches 3 and 5); (b) the trained classifier (approach 4, high ML value, more labels and minutes); (c) denser frames only. **Recommend (a), then (b) as its own burst: it is the resume piece, and it needs its own labels on other events, because Homecoming 2026 is never used for training (D28).**
5. **The skipped measurement.** (a) You close Edge, WSL and other programs and a later session runs it; (b) skip it for good. **Recommend (a), at the start of s73, in one go.**
6. **Margin and gate.** Is +20 points on n of about 30 to 35, the baseline gate at 65% and 2 extra false moves acceptable? (a) yes; (b) margin 15 with about 60 moving lion-windows or more (about 11 to 15 more windows at 2 to 2.3 moving lions per window, E). **Recommend (a): 20 points is about what 30 to 35 lion-windows can show.**

Answered 2026-12-09 (MC-17): DECISIONS D35. Section d's sessions are now s74 onward.

## Sources (web, read 2026-12-03)
- llama.cpp: [PR 24269](https://github.com/ggml-org/llama.cpp/pull/24269), [multimodal docs](https://github.com/ggml-org/llama.cpp/blob/master/docs/multimodal.md); the b10679 source and README were read at the tag, files `mtmd.cpp`, `mtmd-helper.cpp`, `clip.cpp`, `server-common.cpp`.
- [MotionSight, arXiv 2506.01674](https://arxiv.org/html/2506.01674v2) (read partly; the spotlight and blur figures come from a summary), [Motion-as-Prompt, arXiv 2608.11655](https://arxiv.org/abs/2608.11655) (abstract only), [MotionBench, arXiv 2501.02955](https://arxiv.org/html/2501.02955v1).
- [RTMPose, arXiv 2303.07399](https://arxiv.org/pdf/2303.07399.pdf), [DIS optical flow, arXiv 1603.03590](https://arxiv.org/abs/1603.03590), [NVIDIA OpenCV optical flow](https://developer.nvidia.com/blog/opencv-optical-flow-algorithms-with-nvidia-turing-gpus).
- Searches for pose estimation on lion dance costumes or mascots returned no direct study.

## f. Results on the dev set (session 77, 2026-12-22)
Scores (M: `motion_probe.py score`; full table with intervals in BENCHMARKS.md session 77), run 1 / run 2, hit rate of 51 moving lion-windows: baseline 19.6% / 17.6%, facts as text 27.5% / 27.5%, video at 1 fps 21.6% / 17.6%; facts_rule (one run) 19.6%. The gate is open and no arm passes the +20 check, so no test run (D39). Section c's gate and Rule M were not moved.

**What the baseline gets wrong** (M: s75_base_r1, dev windows only, counted from its probe.csv and the dev rows of labels.csv; not scorer output). No lion-window had rise or drop as the owner's main move.

| owner's main move | lion-windows | hits | what the probe said instead |
|---|---|---|---|
| other | 13 | 0 | still or asleep 9, rise 4 |
| head shake or snaps | 12 | 0 | rise 3, drop 3, stunt lift or stack 3, step or travel 2, still or asleep 1 |
| prop pick-up or drop | 6 | 1 | drop 4, still or asleep 1 |
| stunt lift or stack | 5 | 0 | rise 3, drop 1, prop pick-up or drop 1 |
| small jump | 3 | 0 | step or travel 3 |
| bow | 3 | 0 | head shake or snaps 3 |
| step or travel | 9 | 9 | |

- By count the largest misses are **other** (13) and **head shake or snaps** (12). Stunt lift or stack, small jump and bow were never hit.
- The only class it gets reliably is step or travel. It answered rise or drop although the owner gave neither as a main move.
- Not moving: of 3 still or asleep lion-windows the probe said drop for 2 (the two false moves); it said off stage for all 3 empty ones.
- Limits: one performance, one camera, lion-windows in one window are not independent, and several classes have 3 to 6 examples.

## f. Results (s77, 2026-12-22, dev set only)
All numbers (M): `motion_probe.py score` against the owner's labels (MC-19); full tables in BENCHMARKS.md session 77.

| arm | run 1 hit rate | run 2 hit rate | run 1 false moves | dev +20 |
|---|---|---|---|---|
| baseline, 6 stills | 10 of 51 (19.6%) | 9 of 51 (17.6%) | 2 of 6 | |
| facts as text | 14 of 51 (27.5%) | 14 of 51 (27.5%) | 3 of 6 | no |
| facts_rule, no LLM | 10 of 51 (19.6%) | one run | 1 of 6 | no |
| video at 1 fps | 11 of 51 (21.6%) | 9 of 51 (17.6%) | 2 of 6 | no |

The gate opened (19.6%, not above 65%), no arm passed the dev +20 check, and Burst 5 closed without a test run (D39).

### What the baseline gets wrong (M: s75_base_r1 `probe.csv` against `labels.csv`, dev rows only)
| owner's main move | lion-windows | hits, run 1 | what the probe said instead (run 1) | hits, run 2 |
|---|---|---|---|---|
| other | 13 | 0 | still or asleep 9, rise 4 | 0 |
| head shake or snaps | 12 | 0 | rise 3, drop 3, stunt lift or stack 3, step or travel 2, still or asleep 1 | 0 |
| step or travel | 9 | 9 | | 9 |
| prop pick-up or drop | 6 | 1 | drop 4, still or asleep 1 | 0 |
| stunt lift or stack | 5 | 0 | rise 3, drop 1, prop pick-up or drop 1 | 0 |
| small jump | 3 | 0 | step or travel 3 | 0 |
| bow | 3 | 0 | head shake or snaps 3 | 0 |

- 9 of the 10 run 1 hits are step or travel. Head shake or snaps, stunts, small jumps and bows are never right in run 1.
- The probe answers rise or drop for many lion-windows, but no dev lion-window has either as the owner's main move.
- Not moving: the 3 lion-windows labeled empty were answered off stage (not a false move by D35's definition); 2 of the 3 labeled still or asleep were answered drop.
