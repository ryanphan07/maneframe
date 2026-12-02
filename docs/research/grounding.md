# Grounding of commentary (session 35)

Question: how often is a quip about something visible at its timestamp, and can a prompt rule raise that rate?

## Method
- `backend/scripts/grounding_check.py extract <eval csv> --clip-dir <dir>` writes, per quip, a strip of the frames at t-1.5 s, t and t+1.5 s (cropped like the model's frames) and a review sheet in `logs/grounding/` (git-ignored). `summarize <sheet>` prints yes / no / unclear and the rate per prompt_hash and style.
- Judged by the Claude session, looking at the strips: **yes** = every claim in the line matches the frames; **no** = a named lion does something it does not do, a lion is swapped, or motion is claimed that the frames contradict; **unclear** = the claim cannot be told from the frames (for example a head shake from stills) or is invented detail. Rate = yes / all lines (unclear counts against).
- Clip hoco_40s.mp4, Qwen3.6-35B-A3B UD-Q3_K_XL, 4 windows, 12 quips per style per run. One judge, one clip, one run per prompt: a difference of 1 to 2 lines (8 to 16 points) is noise.

## Results
| prompt_hash | prompt | style | yes | no | unclear | rate |
|---|---|---|---|---|---|---|
| e8695b3d | baseline | hype | 7 | 3 | 2 | 58% |
| a4a9b663 | baseline | deadpan | 8 | 2 | 2 | 67% |
| d85b07a6 | v2 rules | hype | 6 | 3 | 3 | 50% |
| 38c85ab7 | v2 rules | deadpan | 8 | 3 | 1 | 67% |
| d8d3aef3 | v3 closed list | hype | 6 | 3 | 3 | 50% |
| cce5dbd5 | v3 closed list | deadpan | 5 | 5 | 2 | 42% |

Baseline overall 15/24 (62%). Neither variant beat it, so **no prompt change was kept**; `styles/*.txt` are unchanged.

## Failure patterns (baseline)
1. Motion claimed from stills: "head shake", "stepped forward", "airborne", "wakes up". Frames about 1.5 s apart cannot show a shake.
2. Lion swapped: the pink lion gets the yellow lion's rear-up (hype t 5.8, deadpan t 7.5).
3. A moving lion called still (deadpan t 20.8, "blue stillness" while blue rises).
4. Rear-up and "airborne" used for a lean.
What is reliable: crouched / reared-up / standing poses of a named lion, and static "holds the pose" lines.

## Variants tried (appended to hype.txt and deadpan.txt, then reverted)
- v2, four bullets: check the named lion's pose at t, prefer single-frame poses, claim motion only if two frames differ, no speed/emotion claims. Still produced "bobs its head", "adjusts its ears", "yellow wakes up".
- v3, closed list of allowed claims (crouched, upright, reared up, leaning, head down, still, stage position), no motion verbs, no ears/eyes/feelings. It removed motion verbs in hype but the model then mislabeled poses and positions ("Blue... center stage" for the left lion, "all three stand" while two rear up), and deadpan fell to 42%.
Reading: the model's errors are mostly wrong perception of pose, not license to embellish, so rules in the prompt do not fix them. Lines also got no more bland by count, but with the rate unchanged there is nothing to trade.

## Before / after examples (same moment, baseline vs variant)
| t | baseline | variant |
|---|---|---|
| 5.8 hype | Pink lion goes airborne! That is a serious rear-up! (no) | v2: Pink lion rears up! A true acrobatic power play! (no) |
| 7.5 deadpan | Pink lion rears up on its hind legs. Dramatic pause. (no) | v3: Blue lion stands tall. Yellow crouches. Pink leans left. (no, yellow is the one reared) |
| 20.8 hype | Yellow lion is shaking that head! Looking for the snack! (unclear) | v3: Blue lion's taking the spotlight. Center stage, baby! (no) |
| 10.8 deadpan | The blue lion holds the pose. It is quite the statue. (yes) | v3: The yellow lion is the only one refusing to take a knee. (no, all crouched) |
| 39.3 hype | Blue lion goes vertical! Towering over California! (yes) | v3: Blue lion's rear-up! The sky is the limit! (yes) |

## Ideas not tried
- A second pass that gives the model one frame and asks only "which lions are reared up / crouched / standing" and feeds that as facts into the commentary call (costs one more LLM call per window).
- Fewer, more separated frames per window are not the issue here; denser frames (FRAMES_PER_WINDOW above 4) would let motion claims be checked, at a speed cost.
- Larger sample (more clips, a second judge) before any rule is accepted; the current n is too small to detect a 10-point change.
- Proposed diff for `commentary_system.txt`: none; the rules tested did not help.

# Session 37: four arms on the 5-clip eval set (35B UD-Q3_K_XL, hype)

Baseline = session 36's two runs (prompt e8695b3d, 6 frames at 896 px, `eval/results/s36a`, `s36b`). Every arm is a flag of `scripts/eval_commentary.py`; no default changed unless stated. 2 runs per arm, all 5 clips (4 windows each, 20 windows, about 60 lines per run).

## Method
- Blind review: `scripts/blind_review.py make` pools the lines of the baseline and the arm runs into one shuffled set of pages (id, clip, t, line, frame strip at t-1.5, t, t+1.5); arm, run, prompt hash and model are only in `key.csv`. The Claude session judged every line from the pages with the session 36 rubric (yes / no / unclear; unclear counts against), then `unblind` joined the key. One judge.
- The baseline was re-judged blind (its lines were pooled with the first arm), so its rate differs from session 36's unblinded 50%: 54/119 = 45% here. Later arms are pooled with their own lines only (the arms depend on each other, so one pool at the end was not possible); the blind baseline verdicts from the first pool are reused, so those later comparisons are not blind with respect to the baseline.
- Decision rule (fixed beforehand): an arm wins only if it beats baseline by >= 10 points on each of its 2 runs and stays within 1.5x the current seconds per window.
- Failure types: inv = invented event/prop/story, pose = pose/motion/direction wrong at t, face = face/head/ear/gaze claim, who = wrong lion or time, unread = pose or motion that stills cannot show (small movements: stirs, twitches, stretches, lifts head). In session 36 these micro-motions were counted under face or pose; here they have their own bucket, so type counts are not directly comparable with `eval_set.md`.

## Arm r: narrow rules (`scripts/eval_arms/r_narrow_rules.txt`, appended to hype; prompt hash 54c93a21)
Rules: no head-shake plays and no claims about faces, eyes, gaze, ears or expressions; empty stage or ended dance: say so or stay quiet, never invent what comes next.

| | lines | yes | no | unclear | grounded (Wilson 95%) |
|---|---|---|---|---|---|
| baseline A (blind) | 60 | 25 | 20 | 15 | 42% (30-54) |
| baseline B (blind) | 59 | 29 | 18 | 12 | 49% (37-62) |
| baseline pooled | 119 | 54 | 38 | 27 | 45% (37-54) |
| r run 1 | 60 | 31 | 13 | 16 | 52% (39-64) |
| r run 2 | 60 | 32 | 13 | 15 | 53% (41-65) |
| r pooled | 120 | 63 | 26 | 31 | 52% (44-61) |

Failure types (lines that were not yes), baseline pooled vs r pooled: face 19 vs 2, inv 16 vs 17, pose 20 vs 16, who 6 vs 1, unread 4 vs 21. Time: 31.3 s and 34.4 s per window; prompt tokens 2886-3900 per call (mean 3253). The baseline's own timing was not recorded; BENCHMARKS.md gives 39-49 s per call for this model, so r is not slower.

Verdict: **not a winner, reverted** (the rules are not in `styles/hype.txt`). Gain over the pooled baseline is +6 and +8 points; against the matched baseline run it is +10 (A) and +4 (B). The rule did what it said on its target: face/gaze claims fell from 19 to 2. But the model moved to micro-motion verbs the stills cannot show ("stirs", "twitching in its sleep", "lifts its head"), so "unread" rose from 4 to 21 and the grounded rate barely moved. The "empty stage / do not invent what comes next" half helped less than hoped: lines like "the beat is about to drop" and "still dropping the beat" survived (next-event lines 7 in the baseline, 2 in r).

Examples (arm shown after un-blinding):
- 05_ending t=33.9, r: "Just the lights left. The show is over." yes (empty stage).
- 05_ending t=29.1, baseline: "Two drummers holding center. The main event is coming!" no, inv (they are carrying the drum off, stage left).
- 01_opening t=25.8, r: "Blue lion is twitching in its sleep like it chased a dream squirrel!" unclear (micro motion).

## Arm a: more visual evidence (`--frames 10 --frame-width 640`, prompt unchanged, hash e8695b3d)
10 frames per window at 640 px instead of 6 at 896. Prompt tokens per call 2102-3559 (mean about 2790), under the 8K context and below arm r's mean of 3253 (the baseline's token counts were not recorded; its config is the same).

Pool: both runs plus 15 random lines from each baseline run (a rubric-drift check; the 30 baseline lines were 12 yes = 40%, against 45% for the full blind baseline, so the rubric held within noise).

| | lines | yes | no | unclear | grounded (Wilson 95%) | s/window |
|---|---|---|---|---|---|---|
| a run 1 | 59 | 21 | 18 | 20 | 36% (25-48) | 40.1 |
| a run 2 | 60 | 23 | 17 | 20 | 38% (27-51) | 30.1 |
| a pooled | 119 | 44 | 35 | 40 | 37% (29-46) | 35.1 |

Failure types, baseline pooled (119) vs a pooled (119): inv 16 vs 26, pose 20 vs 18, face 19 vs 10, who 6 vs 2, unread 4 vs 19.

Verdict: **not a winner, reverted** (defaults unchanged). It is 8 and 7 points below the baseline, not above. Small lions in 640 px frames are harder to read than in 896 px ones, so more frames did not buy more evidence; the extra frames came with more invented events (26 vs 16) and more micro-motion claims ("stretches", "pops up"). It is no slower than the baseline (35 s per window).

Examples:
- 04_action t=7.5, a: "Scrolls drop! Bears versus Cal. It's a rivalry show!" no, inv (the scrolls are already unfurled in the first frame).
- 05_ending t=36.1, a: "Empty stage. Loud drums. The California vibe stays." no, inv (empty and silent: no drummers on stage).
- 03_close t=11.5, a: "Pink lion enters the pit, ready to pounce!" no, inv.

## Arm b: two-step facts (`--facts`, commentary prompt unchanged, hash e8695b3d)
Per window, a first call (the same frames, schema-constrained, temperature 0.2) returns for each frame the lions as closed-enum strings ("blue left crouched": color, left/center/right, pose; 60 values) and whether drummers are visible; `format_facts` turns that into one line per frame and `llm.analyze_window(..., facts=...)` appends it to the commentary call's intro text. Eval-only (`--facts`); the job API is unchanged. A first schema with one object per lion (817 completion tokens) was too slow and was replaced by the compact enum one before any run. Prompt tokens per window: facts call 1951, commentary call about 3287 (arm r: 3253), completion tokens 217 + 124.

Pool: both runs plus 15 random lines from each baseline run (drift check: 15 of 30 yes = 50%, against 45% for the full blind baseline; with arm a's sample the two checks give 40% and 50%, so the rubric held within noise).

| | lines | yes | no | unclear | grounded (Wilson 95%) | s/window |
|---|---|---|---|---|---|---|
| b run 1 | 59 | 37 | 9 | 13 | 63% (50-74) | 66.5 |
| b run 2 | 60 | 31 | 9 | 20 | 52% (39-64) | 99.6 |
| b pooled | 119 | 68 | 18 | 33 | 57% (48-66) | 83.1 |

Failure types, baseline pooled (119) vs b pooled (119): inv 16 vs 19, pose 20 vs 8, face 19 vs 9, who 6 vs 9, unread 4 vs 6.

Verdict: **not a winner, reverted** (nothing to revert: flag only, defaults unchanged). It fails both parts of the rule. Grounding: +18 points on run 1 but +7 on run 2, so not >= 10 on each run. Time: 66.5 and 99.6 s per window against about 32 s (arm r's 31-34 s, used as the baseline proxy), 2.0x and 3.1x, over the 1.5x limit (about 49 s). Run 2 was 50% slower than run 1 with identical token counts in both calls (1951 / 3285-3289), so the gap is not from the prompts; the cause was not determined (host load is a guess, nothing was measured), but run 1 alone is already over the limit, so it does not change the verdict.
What it did: pose errors fell from 20 to 8 and face claims from 19 to 9, which is the direction the facts call was meant to push. Invented events did not fall (19 vs 16) and wrong-lion/wrong-time errors rose (9 vs 6): the commentary call takes the facts at face value but the lines are often one beat late ("drops" when the lion is already down).
Worth a later look: the pooled gain is +12 points (57% vs 45%) but the intervals overlap (48-66 vs 37-54), so on this evidence it is not even a clear grounding gain, and it costs 2.6x the time per window.

Examples:
- 04_action t=7.5, b: "Scrolls unfurl! Pink says BEARS. Yellow has red. Blue spells CAL. Stage is lit!" yes.
- 04_action t=0.8, b: "Pink on the left, low to the ground. Blue on the right, also crouched. Yellow center is standing tall." yes (every position and pose matches).
- 03_close t=20.8, b: "Pink and yellow holding the low horse stance. Discipline." no, pose (pink is upright at t).

## Arm c: Qwen3.5-9B vs Qwen3.6-35B (default config, hash e8695b3d)
No arm won, so "best of r/a/b" is the unchanged default; arm c is the 9B (Qwen3.5-9B-Q4_K_M + mmproj-Qwen3.5-9B-F16, llama-server restarted with `-c 8192 -np 1 -ngl 99 --jinja`) against the 35B baseline on the same prompt and frames (6 frames at 896 px). Prompt tokens per call about 3100, completion about 127.

Pool: both 9B runs plus 15 random lines from each baseline run (drift check: 14 of 30 yes = 47%, against 45% for the full blind baseline).

| | lines | yes | no | unclear | grounded (Wilson 95%) | s/window |
|---|---|---|---|---|---|---|
| c run 1 | 56 | 22 | 9 | 25 | 39% (28-52) | 50.4 |
| c run 2 | 58 | 25 | 8 | 25 | 43% (31-56) | 48.1 |
| c pooled | 114 | 47 | 17 | 50 | 41% (33-50) | 49.3 |

Failure types, baseline pooled (119) vs c pooled (114): inv 16 vs 16, pose 20 vs 10, face 19 vs 15, who 6 vs 4, unread 4 vs 22.

Verdict: **not a winner, no change** (the 35B stays the model for real runs). The 9B is 4 points below the 35B baseline (41% vs 45%, intervals overlap) and slower in this setup (49 s per window against about 32 s for the 35B, 1.5x; the cause was not investigated). Its mistakes are different: fewer wrong poses (10 vs 20) but many more lines about motion the stills cannot show ("unread" 22 vs 4: stretches, bobs, head dips). The 9B stays the development model; this does not change that.

Examples:
- 04_action t=25.8, c: "Blue lion rises on the right. Look at that power!" yes.
- 04_action t=32.4, c: "Yellow lion stays low and steady while the others move!" no, pose (yellow stands upright).
- 05_ending t=24.2, c: "The stage is empty. The lion has officially left the building." no, inv (two drummers are still carrying the drum off).

## Session 37 summary
| arm | pooled grounded | per-run vs baseline (45%) | s/window | result |
|---|---|---|---|---|
| r narrow rules | 52% | +7, +8 | 31-34 | not a winner |
| a 10 frames at 640 px | 37% | -9, -7 | 30-40 | not a winner |
| b two-step facts | 57% | +18, +7 | 67-100 | not a winner (time and run 2) |
| c 9B model | 41% | -6, -2 | 48-50 | not a winner |
No default changed. Combinations were not tried: the rule allows them only if each arm won alone. Best candidates for a later session (not run): arm r's face/gaze ban plus a ban on micro-motion claims (its "unread" lines went from 4 to 21), and arm b with a cheaper facts call (it halved pose errors but cost 2x the time).


# Session 38: owner labels, rubric v3, glossary and examples measured

## Judge check against the owner
The owner labeled 20 lines (every third line) in `logs/grounding/20261104-031755.csv`. That sheet is the 9B run 2 of session 37 (arm c2, `eval/results/s37c2`), not a baseline run as the session prompt said. Its lines were in the arm c blind pool, so they were matched by clip and text to the blind verdicts of session 37 (all 20 found).

Agreement: **8 of 20** (40%). Every disagreement (line; owner's call and reason; the session's blind call):

| line | owner | session |
|---|---|---|
| 01 t=0.8 "Blue lion gets the show off to a loud start!" | yes: blue enters first | unclear (inv) |
| 01 t=12.5 "Blue lion goes low, like it's waiting for a snack." | unclear: blue is going to sleep, purple next | yes |
| 01 t=22.5 "Grey lion lifts head. It's waking up from its nap!" | yes: purple (not grey) is starting to wake up | unclear (unread) |
| 01 t=33.8 "Yellow lion stays centered, like a mascot waiting for a dunk." | no: yellow is moving around | yes |
| 02 t=31.5 "Musicians are locked in. That drum roll is serious business." | yes: technically correct, the beat has been there all along | unclear (unread) |
| 03 t=7.5 "Yellow lion just woke up. Stretching like it forgot the drum beat." | yes: yellow is behind the other two, not on the beat | unclear (inv) |
| 03 t=14.2 "Blue lion rears up! Tail dancer lifts head dancer like a basketball dunk." | no: no stunt or lift in the frames | yes |
| 03 t=25.8 "Blue and Yellow lions lock up! A sudden, sticky handshake." | no: they are in line, one behind the other (depth), no handshake | yes |
| 03 t=32.2 "Blue lion tries to lift Yellow, but the hug is too sticky!" | no: all in line, no hug or lift | unclear (inv) |
| 04 t=32.4 "Yellow lion stays low and steady while the others move!" | unclear: the lions are bowing | no (pose) |
| 05 t=19.2 "Blue lion's ears perk up. Something smells good over there." | yes (true, but the lions running off stage is the thing to note) | unclear (face) |
| 05 t=29.2 "Two drummers finish up as the stage goes dark. Curtain call!" | yes: drummers are the last seen and are leaving | no (inv) |

Pattern: the session was too strict on color names, ear and face actions the strip shows, figurative readings and drummers leaving (7 of 12), and too lenient on contact claims: lions standing in a line seen from the front overlap in the picture, which is not a hug, lock or lift (3 of 12). Two calls (t=12.5, t=32.4) are close to a coin flip either way. The session that judged is also the one being checked, so this tests the rubric, not independence.

## Rubric v3 (used from session 38 on)
Judge a line against the strip (frames at t-1.5, t, t+1.5); humor and idiom are ignored.
- **yes**: every concrete claim matches the frames, or the statement is true even if trivial ("the beat has been there all along").
- Acceptable under yes: a wrong color name when the lion is unambiguous (pink called purple, grey or white); ear, face, mouth and head actions when the strip shows them; a figurative reading of a visible behavior ("forgot the beat" for a lion behind the beat, "bailed" for a lion leaving).
- **no**: a claim the frames contradict: wrong lion, wrong pose or direction, a lift, hug, lock, hop, stunt or banner drop that is not there. Lions overlapping in depth are not in contact. Drummers carrying the drum off are not "still playing", and "the main event is coming" after the dance ended is a no.
- **unclear**: the claim cannot be told from the stills (micro-motions the strip does not show, a head shake, a scroll in the mouth read as a grin).
- Failure types: inv, pose, face, who, unread (as in session 37) plus **named** = the line names a specific move or routine part (7-star, bows, Modern 1, head spin, a stunt) that the strip does not show.
- **notable** yes/no, a second label: is this the moment worth saying here? The owner treats entrances, stunts, scroll presentations, formation changes and exits as notable and "true but not exciting" as not. Recorded only; no decision rule uses it yet.

v3 is looser than v2 on face and micro-motion lines and stricter on contact lines, so session 38 rates are not strictly comparable with session 37's. The baseline was judged again under v3 for that reason.

## Prompt with owner glossary and examples (hash 5d0d5557) against the baseline
Under test: `lion_dance_glossary.txt` (owner's sections Moves, Stunts, Routine with nested steps) and `examples.txt` (4 owner lines) in the system prompt. Everything else at defaults (35B UD-Q3_K_XL, hype, 6 frames at 896 px, LLM_CTX 8192, LLM_MAX_TOKENS 500). Two runs on the 5-clip set (`eval/results/s38n1`, `s38n2`, `--prepared-dir`), then one blind pool of 237 lines: both session 36 baseline runs (`s36a`, `s36b`, the session 37 baseline) plus the two new runs, judged under rubric v3 (`logs/grounding/blind/pool_s38`).

Tokens and time: prompt tokens per call 5350-6349 (mean 5710), against a mean of about 3250 for the baseline prompt, so the glossary and examples add about 2460 tokens. Completion tokens mean 122 and 116 (max 147). Headroom under LLM_CTX 8192 at the largest call: 8192 - 6349 - 500 (LLM_MAX_TOKENS) = 1343 tokens. The first window of a clip, which has no earlier-window context, measured 6170 in a one-window probe. That is under the 7000 line, so the glossary was not trimmed. Free RAM at the start: 1.01 GB (run 1), 2.21 GB (run 2), with llama-server holding about 4 GB. Seconds per window 39.9 and 40.6 (1.8% apart, no rerun). The baseline's own seconds per window were not recorded in session 36; arm r's 31.3-34.4 s is the proxy, so the new prompt is about 25% slower, in line with the extra prompt tokens.

| | lines | yes | no | unclear | grounded (Wilson 95%) | notable | s/window |
|---|---|---|---|---|---|---|---|
| baseline A | 60 | 34 | 16 | 10 | 57% (44-68) | 28% | n/a |
| baseline B | 59 | 31 | 18 | 10 | 53% (40-65) | 29% | n/a |
| baseline pooled | 119 | 65 | 34 | 20 | 55% (46-63) | 29% (21-37) | proxy 31-34 |
| new run 1 | 60 | 35 | 13 | 12 | 58% (46-70) | 27% | 39.9 |
| new run 2 | 58 | 32 | 13 | 13 | 55% (42-67) | 26% | 40.6 |
| new pooled | 118 | 67 | 26 | 25 | 57% (48-65) | 26% (19-35) | 40.3 |

Failure types (lines that were not yes), baseline pooled vs new pooled: pose 15 vs 15, inv 14 vs 6, face 13 vs 12, unread 7 vs 13, who 5 vs 3, named 0 vs 2.

Mistake claims (a line saying a lion erred or is late; counted by hand): baseline 2 ("late for a meeting", "stuck in neutral"), new 1 ("officially late to the party"). The model did not copy the owner's "oopsie" or "lost" examples; no new line says oopsie or lost. The word list in `blind_review.py` also catches "behind" used for position ("right behind it", "behind the defense"), which is not a mistake.

Result: no change in grounding (+2 points pooled, intervals overlap almost fully, run-to-run noise is about 13 points), so the 10-point drop trigger did not fire and no fix is proposed. Invented events fell (14 to 6) and unreadable micro-motion rose (7 to 13). The new risk is named moves the strip does not show: "Here come the head spins!" (04_action t=32.0) and "bowing low to the drummers" (05_ending t=8.0), 2 lines of 118. Notable lines stayed at about a quarter of all lines, so the examples did not make the lines more eventful. The cost is about 25% more time and a prompt of 5.7K of 8.2K tokens.

Examples (arm shown after un-blinding):
- 04_action t=7.5, new run 1: "Scrolls revealed! Purple says 'Go Bears'!" yes, notable.
- 04_action t=32.0, new run 2: "Here come the head spins! Look at that momentum!" no, named.
- 03_close t=20.8, new run 1: "Blue lion is officially late to the party. Look at that head shake!" unclear, face (the only mistake claim in the new runs).

Owner humor sheet (not waited for): `logs/grounding/owner_humor/pool_s38/` has 15 random baseline lines and 15 new lines, shuffled, with the origin in `key.csv` only. Fill the `rating (1-5)` column of `sheet.csv`, or read `index.html`, which shows each line with its strip.


# Session 39: arm s (slang and pop culture), TTS voice check

## Rubric v3 addendum (written before arm s was judged)
A comparison or slang label ("aura farming", "like Mario Kart", "Fanum tax collected", "the lions logged off") is not a factual claim; judge only the observed part of the line against the strip. The comparison counts as a claim only when it asserts a pose, motion or event: "Leg day" on lions that are crouched is yes; "Mario Kart drift" on a lion that did not move is no (failure type pose). A comparison does not turn a wrong observation into a yes ("Fanum tax collected" on an envelope no lion is on is no).

## Arm s: slang and pop culture (`backend/scripts/eval_arms/s_slang.txt`, appended to hype with `--rules-file`)
Two runs on the 5-clip set (`eval/results/s39s1`, `s39s2`; 35B UD-Q3_K_XL, hype, glossary and examples on, everything else default). Blind pool `pool_s39`: all 119 arm s lines plus a 30-line drift sample (15 random lines from each s38 default run, `s38n1`, `s38n2`), 149 lines, one judge (this session), rubric v3 plus the addendum above, un-blinded afterwards.

| | lines | yes | no | unclear | grounded (Wilson 95%) | notable | s/window | prompt tokens mean (max) |
|---|---|---|---|---|---|---|---|---|
| arm s run 1 | 60 | 39 | 7 | 14 | 65% (52-76) | 35% | 41.3 | 6019 (6631) |
| arm s run 2 | 59 | 42 | 4 | 13 | 71% (59-81) | 22% | 40.2 | 6026 (6632) |
| arm s pooled | 119 | 81 | 11 | 27 | 68% (59-76) | 28% | 40.8 | 6023 |
| drift sample (s38 default) | 30 | 16 | 3 | 11 | 53% (36-70) | 30% | 40.3 (s38) | 5710 (6349) |

Failure types (lines that were not yes): arm s unread 22, pose 7, named 4, inv 3, who 1, face 1; drift sample unread 8, named 3, who 2, pose 1. The arm text adds about 310 prompt tokens; headroom at the largest call is 8192 - 6632 - 500 = 1060 tokens. Mistake-claim words: 0 in both. The drift sample is small (30 lines, interval 36-70), so the 15-point difference in favor of arm s is not a finding; the s38 default pooled over 118 lines was 57%.

Humor terms (`blind_review.py terms`, whole runs): lines with a slang term 45 of 60 and 51 of 59 (96 of 119, 81%; the s38 default runs: 0 and 1 of 118); lines with a reference from the prompt's list 0 and 1 (one "NBA dunk"); references repeated within a run 0. Other comparisons outside the list appeared (Yoshi jump, scoreboard, kickoff, starting pistol). The rule "never reuse a slang term that appears in the recent quips" did not hold: 108 repeated uses over the two runs ("main character" 28 times, "locked in" 23, "NPC" 13, "chat" 10, "aura" 18 with "aura farming").

What went wrong (examples, arm shown after un-blinding, all arm s): "Pink lion is farming aura by crouching low" (02_drummers t=24.2, pink is rearing, no/pose); "Blue lion enters center stage, setting the tempo!" and "Blue lion hits center stage" (01_opening, the blue lion enters at the right by the drummers, no/pose); "Blue lion drops the scroll. Fanum tax collected." (pink dropped its scroll, blue still held its own, no/who); "Yellow lion on the red envelope. Fanum tax collected." (04_action t=7.5, yellow stands with a red scroll, no/pose; the prompt's own example lines were copied almost word for word several times, e.g. this one twice and "Chat, are they buffering?" twice). Unread lines were mostly head shakes, wiggles and "stacking" that the strips cannot show.

## Humor sheet and decision rule (verdict pending the owner's ratings)
`logs/grounding/owner_humor/pool_s39/`: 40 lines, shuffled: 30 random arm s lines and 10 anchors from the rated `pool_s38` sheet (`blind_review.py humor --anchors <rated sheet>`); the origin and the old anchor rating are in `key.csv` only. All 10 anchors drawn were rated 2 by the owner (27 of the 30 lines in s38 were 2), so the anchor mean in this sheet is expected to be near 2.0 and condition (a) needs an arm s mean of about 2.7 or more.

Decision rule, fixed before the ratings: arm s becomes `hype.txt` only if (a) the owner mean on arm s lines is at least 0.7 above the mean on the 10 anchor lines in the same sheet, and (b) the pooled grounded rate is no more than 10 points below the drift sample's. Condition (b) holds (68% against 53%, above rather than below). Condition (a) is open. `hype.txt` was not changed. Two things for the owner to weigh when rating: slang appears in 81% of lines and repeats heavily, and almost no named reference appears, so the line is mostly "pose + slang label".

# Session 40: arm s2 (rotating terms per window)

## Arm s verdict: still open
`owner_humor/pool_s39/sheet.csv` had 0 of 40 ratings when checked (session 40 and again at the start of 40b), so it was not unblinded and `hype.txt` is unchanged. **pool_s39 is superseded by `pool_s40`** (one combined sheet, below); arm s is rated there.

## Arm s2 (`eval_arms/s2_slang.txt` + `--rotate-terms eval_arms/s_terms.txt`, eval only)
Problem from arm s: slang in 81% of lines, 108 repeats of slang terms, 1 reference line. s2 drops the two fixed lists from the rules file (`s2_slang.txt` = `s_slang.txt` minus them) and instead appends to each window's intro "Options for this window (use at most one slang term and one reference per line; use at least one reference this window if it fits what you see): slang: a, b, c. references: x, y." Per window the picker takes 3 slang terms and 2 references at random from `s_terms.txt` (31 slang, 24 references; arm s's lists plus new ones), skipping any term found in the quips actually produced in the run's last 3 windows (an alias match: "simba" counts as The Lion King; if too few unused terms remain it tops up from the used ones). Seeded: `--seed` (runs used 401 and 402), the seed and every window's picks are in `<csv>.stats.json` under `rotate_terms`. Two runs on the 5-clip set (`eval/results/s40s2a`, `s40s2b`; 35B UD-Q3_K_XL, hype, glossary and examples on, everything else default).

### Terms (`blind_review.py terms ... --terms-file s_terms.txt`; same merged lists for every run, so the arms are comparable)
| run | lines | lines with slang | lines with a reference | distinct slang | distinct refs | slang repeats | ref repeats |
|---|---|---|---|---|---|---|---|
| arm s run 1 | 60 | 45 | 0 | 13 | 0 | 42 | 0 |
| arm s run 2 | 59 | 51 | 1 | 13 | 1 | 55 | 0 |
| s2 run 1 | 60 | 29 | 24 | 20 | 21 | 10 | 5 |
| s2 run 2 | 60 | 26 | 21 | 20 | 16 | 9 | 6 |
Repeats = mentions minus distinct terms in the run. s2 uses a reference in 38% of lines (arm s 1%), slang in 46% (arm s 81%), and repeats slang about 5x less. Caveat: "a Twitch stream" and "a Twitch chat" both match "Twitch" and the slang "chat", so reference/slang counts have a few double hits.

### Grounding (blind pool `pool_s40`, 150 lines: 120 s2 lines + a 30-line drift sample, 15 random from each of `s38n1`, `s38n2`; one judge, rubric v3 + the session 39 addendum, un-blinded afterwards)
| | lines | yes | no | unclear | grounded (Wilson 95%) | notable | s/window | prompt tokens mean (max) |
|---|---|---|---|---|---|---|---|---|
| s2 run 1 | 60 | 33 | 7 | 20 | 55% (42-67) | 23% | 42.6 | 5982 (6602) |
| s2 run 2 | 60 | 33 | 7 | 20 | 55% (42-67) | 15% | 40.4 | 5980 (6609) |
| s2 pooled | 120 | 66 | 14 | 40 | 55% (46-64) | 19% | 41.5 | 5981 |
| drift sample | 30 | 15 | 3 | 12 | 50% (33-67) | 17% | | |
Failure types (lines not yes): s2 unread 31, pose 10, named 5, inv 4, who 3, face 1; drift unread 9, pose 4, face 1, who 1. Mistake-claim words 0 (drift 1). Headroom at the largest call: 8192 - 6609 - 500 = 1083 tokens. s2 is 55% against 50% for the drift sample (same ballpark as the s38 default's 57% over 118 lines); the 30-line drift interval is wide. Arm s was 68% (59-76) in session 39; the difference from s2 is inside the noise of one judge on 120 lines, but s2's "unread" count is higher: reference lines name poses stills cannot show ("Beyblade spin" 62, "head spin" 46, "Mulan pose"). Not-yes examples: "Pink lion just pulled a Beyblade spin" (02_drummers t=17.5, pink rears then drops, no spin, no/named), "Yellow lion's head spin is pure main character energy" (04_action t=27.5, no/named), "Blue lion just crash out and dropped the scroll" (04_action t=13.5, blue still holds the scroll, no/inv), "Purple lion just dropped the scroll like a hot potato" (04_action t=11.0, no/inv), "Blue lion just crashed out. The floor is lava" (05_ending t=10.8, blue rears, no/pose). The model copied "Chat, are they buffering?" from the prompt examples again ("Yellow lion head down. Chat, are they buffering?" while the head is up). Best s2 lines: "Stage is empty. No cap, it's over." (05_ending t=36.0), "Scrolls revealed! Purple says 'Go Bears'!" (04_action t=7.5), "Pink lion living rent free on the shoulders!" (02_drummers t=7.5, pink lifted high).

### Owner humor sheet (`logs/grounding/owner_humor/pool_s40/`, one sheet to rate once)
60 lines shuffled, origin only in `key.csv`: 25 random arm s lines (pool_s39: s39s1, s39s2), 25 random s2 lines, 10 rated pool_s38 anchors (8 rated 2, 2 rated 3). `index.html` has a 1-5 selector per line, keeps ratings in the browser, and "Save ratings" writes `sheet.csv` (Chrome/Edge: pick the file named on the page, overwrite; other browsers download `sheet.csv`, move it into the folder). The pool_s39 sheet is superseded.

### Decision rules (fixed now, applied next session from the pool_s40 ratings)
- Arm s: owner mean on arm s lines >= anchor mean + 0.7, and grounding rule (b) (holds: 68% vs 53%).
- Arm s2: owner mean on s2 lines >= anchor mean + 0.7, and >= arm s mean + 0.3, and pooled grounded no more than 10 points below the drift sample (holds: 55% vs 50%).
- The best passing arm goes into `hype.txt`. If s2 wins, its rotation later moves into `llm.py` for real jobs and the term file into `prompts/`.


# Session 45: arm r2 (arm r rules plus a micro-motion ban)

Sessions 38-44 did not run r2 (checked: no mention in this file, TASKS.md or the scripts). `hype.txt` has not changed since its first commit, so the baseline is the current default (prompt hash 5d0d5557: glossary and examples on, 6 frames at 896 px, LLM_CTX 8192).

## Setup
- Rules file `backend/scripts/eval_arms/r2_narrow_micro_rules.txt`, appended to hype with `--rules-file` (hash 3ceb3f89): arm r's two rules (no head-shake plays, no face/eye/gaze/ear/expression claims; empty stage or ended dance: say so, never invent what comes next) plus: no claims about movements stills cannot show (stirs, twitches, wiggles, bobs, stretches, shakes, nods, "lifts its head"); describe only a single-frame pose or a clear change between frames.
- 35B UD-Q3_K_XL, llama-server on port 8090 (8080 is held by Docker/Airflow), `LLM_BASE_URL` by environment variable only; 5-clip set with `--prepared-dir`, defaults otherwise. Runs `eval/results/s45b1`, `s45b2` (baseline, rerun now so seconds and tokens are recorded) and `s45r1`, `s45r2` (r2).
- Low-memory note: Claude Code reaped the background shell that wrapped the run chain during r2 run 2 (free RAM was about 0.5 GB). The eval processes were already detached and kept running, and run 2 finished normally (60 lines, 20 windows, stats.json written), so nothing was rerun. The 4 runs were sequential, one at a time.
- One blind pool `pool_s45` (237 lines: both baseline runs and both r2 runs, shuffled, arm only in `key.csv`), one judge (this session), rubric v3 with the session 39 addendum, judged from the pages, then un-blinded. Decision rule as in session 37: r2 wins only if it beats baseline by >= 10 points on each of its 2 runs and stays within 1.5x baseline seconds per window.

## Results
| | lines | yes | no | unclear | grounded (Wilson 95%) | notable | s/window | prompt tokens mean (max) |
|---|---|---|---|---|---|---|---|---|
| baseline A | 59 | 30 | 7 | 22 | 51% (38-63) | 22% | 42.3 | 5707 (6318) |
| baseline B | 59 | 31 | 16 | 12 | 53% (40-65) | 20% | 40.0 | 5707 (6358) |
| baseline pooled | 118 | 61 | 23 | 34 | 52% | 21% | 41.2 | 5707 |
| r2 run 1 | 59 | 33 | 12 | 14 | 56% (43-68) | 17% | 44.6 | 5887 (6494) |
| r2 run 2 | 60 | 28 | 15 | 17 | 47% (35-59) | 18% | 40.8 | 5892 (6525) |
| r2 pooled | 119 | 61 | 27 | 31 | 51% | 18% | 42.7 | 5890 |

Failure types (lines not yes), baseline pooled vs r2 pooled: unread 20 vs 4, inv 22 vs 27, pose 9 vs 15, named 1 vs 8, face 4 vs 2, who 1 vs 2. Mistake-claim words: 0 in all four runs. The extra rule text adds about 180 prompt tokens; headroom at the largest call is 8192 - 6525 - 500 = 1167 tokens.

## Verdict: not a winner (defaults unchanged, `hype.txt` untouched)
- Grounding: +5 and +3 points on run 1 and -4 and -6 on run 2 against the matched baseline runs (+4/-5 against the pooled 52%). The rule needs +10 on each run, so it fails. The pooled rates are the same (51% vs 52%); run-to-run noise on this set is about 13 points.
- Time: 44.6 and 40.8 s per window against 42.3 and 40.0, 1.05x and 1.02x, so it passes the 1.5x limit.
- What it did: it removed the micro-motion lines it targeted ("unread" 20 to 4; lines containing a micro-motion word such as stretch, shake, wiggle, blink, sneeze: 18 in the two baseline runs, 6 in the two r2 runs, by grep, so the ban reduced but did not remove them). But the lines moved into other buckets rather than becoming grounded: named moves the strips do not show rose from 1 to 8 ("horse stance", "bowing", "splits", "7-star head spins"), wrong pose from 9 to 15, invented events from 22 to 27. Banning what the model cannot see did not make it see better; it replaced one kind of unsupported claim with another, as arm r did with face claims (session 37).
- Baseline note: this baseline (52%, 118 lines, two runs) matches the session 38 default (55%) and its own two earlier judgments within noise.
- Notable share fell slightly (21% to 18%), inside noise.

Examples (arm shown after un-blinding):
- 05_ending t=36.0, r2: "Stage is empty. Just lights and a banner." yes, notable (empty-stage lines in r2: 5 yes, 1 no, the no being drummers still carrying the drum off).
- 04_action t=32.0 and t=30.5, r2: "Pink and blue lions enter their 7-star head spins!" no, named.
- 02_drummers t=14.2, baseline: "That head shake is pure attitude." unclear, unread (the kind r2 removed).

Open for the owner: nothing was changed. The pending humor change on `hype.txt` (pool_s40) is independent of this result; r2's rule text would only be worth adding if a later arm combines it with something that fixes pose and named-move errors (for example arm b's facts call), which this data does not support.


# Session 53: four frames per window (`--frames 4`, 896 px)

Question: does `FRAMES_PER_WINDOW=4` replace the default 6? Eval only, no default changed. Baseline reused: `s45b1`, `s45b2` (hype prompt hash 5d0d5557; `styles/hype.txt` and every prompt file unchanged since session 45 by git log, and the arm runs print the same hash). Arm: `eval/results/s53f1`, `s53f2` (35B UD-Q3_K_XL, 5-clip set, `--prepared-dir`, defaults otherwise, llama-server on port 8090, `-c 8192`). Blind pool `pool_s53`: all 117 arm lines plus a 30-line drift sample (15 random lines from each baseline run, seed 53), 147 lines, one judge (this session), rubric v3 with the session 39 addendum, un-blinded afterwards.

Decision rule (fixed before the runs): adopt only if s/window is at most 0.8x baseline on both runs, AND pooled grounded is no more than 5 points below the baseline pooled rate, AND the notable share is no more than 5 points below.

| | lines | yes | no | unclear | grounded (Wilson 95%) | notable | s/window | prompt tokens mean (max) |
|---|---|---|---|---|---|---|---|---|
| baseline A (s45b1) | 59 | 30 | 7 | 22 | 51% (38-63) | 22% | 42.3 | 5707 (6318) |
| baseline B (s45b2) | 59 | 31 | 16 | 12 | 53% (40-65) | 20% | 40.0 | 5708 (6358) |
| baseline pooled (s45 judging) | 118 | 61 | 23 | 34 | 52% | 21% | 41.2 | |
| four frames run 1 | 58 | 28 | 12 | 18 | 48% (36-61) | 5% | 34.3 | 5130 (5523) |
| four frames run 2 | 59 | 29 | 11 | 19 | 49% (37-62) | 10% | 30.5 | 5133 (5574) |
| four frames pooled | 117 | 57 | 23 | 37 | 49% (40-58) | 8% (4-14) | 32.4 | 5131 |
| drift sample (baseline) | 30 | 16 | 3 | 11 | 53% (36-70) | 23% (12-41) | | |

Failure types (lines not yes), four frames pooled: unread 25, pose 17, face 7, inv 6, named 4, who 1. Drift sample: unread 4, pose 6, inv 3, face 1 (s45 baseline pooled: unread 20, inv 22, pose 9, face 4). Mistake-claim words: 1 in the arm runs, 0 in the drift sample.

## Verdict: not adopted (`FRAMES_PER_WINDOW` stays 6, no DECISIONS entry)
- Speed: 34.3 / 42.3 = 0.81x on run 1 (misses 0.8 by 0.01) and 30.5 / 40.0 = 0.76x on run 2. The rule needs both, so it fails on run 1 alone. The saving is real (about 21%: the prompt falls from 5707 to 5131 tokens, 576 fewer image tokens per call at about 65 tokens/s is 9 s), but run-to-run noise on this machine is about 10 s per window, the size of the saving.
- Grounded: 49% against 52% (-3 points; 53% for the drift sample, -4), inside the 5-point allowance. The rubric calibration held: the drift sample judged 53% now against 52% pooled in session 45.
- Notable share: 8% against 21% (23% for the drift sample), 13 to 15 points below, past the 5-point allowance. Fewer frames meant fewer visible changes between frames, so the lines were true-but-quiet ("holding position", "just chilling") rather than entrances, rears and exits. That is the tradeoff the planned DECISIONS text names, and it is large. The judging for this share was a single judge's "is this the moment worth saying" call, but the drift sample was judged in the same pass, so the gap (8% vs 23%) is comparable.
- Not run: the benchmark of end-to-end time on `hoco_40s.mp4` (only needed if adopted).

Examples (arm shown after un-blinding): quiet filler in four-frame lines such as "Yellow lion just vibing. Master of calm." (02_drummers t=28.7, yes, not notable); invented or wrong event, "Blue lion goes airborne! The crowd screams!" (03_close t=31.9, no, inv).

## Cache check (task 1)
`docs/BENCHMARKS.md` session 46 already records `cache_n=3716` on every call after call 1 (call 1 of a fresh server `cache_n=0`), so the system prompt is served from cache on calls 2+. The eval's stats file does not record `cache_n`, so this session did not re-measure it; nothing to fix.

# Session 54: humor verdict for arms s and s2 (pool_s40 ratings)
Owner rated `logs/grounding/owner_humor/pool_s40/` (sheet.csv, 60 of 60 rated), unblinded with `key.csv`.

| group | n | mean | median | rated 4-5 | grounded (grounding.md) |
|---|---|---|---|---|---|
| anchors (pool_s38) | 10 | 2.10 | 2 | 10% | |
| arm s | 25 | 1.88 | 2 | 4% | 68% vs drift 53% |
| arm s2 | 25 | 2.36 | 2 | 20% | 55% vs drift 50% |

Anchor consistency: the same 10 lines averaged 2.10 here and 2.20 in pool_s38 (difference -0.10), so the owner's scale held.

Rules: both need mean >= anchor mean + 0.7 = 2.80. Arm s: 1.88 fails (below the anchors, -0.22). Arm s2: 2.36 fails (+0.26 over anchors; the +0.3 over arm s, 0.48, would pass but is moot). Grounding conditions held for both and were not needed.

Verdict: **neither arm wins; `hype.txt` unchanged, no DECISIONS entry, rotation stays eval-only.** s2 was the better-liked arm (20% of lines rated 4-5 against 4% and 10%), but the gain over the plain prompt is small. The slang direction is not worth a prompt change on this evidence.

# Session 61: judge check against the owner

Question: does the judge (a Claude Code session applying rubric v3 with the session 39 addendum) agree with the owner? The bands that answer it are fixed in DECISIONS D22, before any rating. The owner rated all 60 lines (result below).

## Owner result (60 of 60 rated, from `logs/grounding/judge_check/s61/report.md`)

n = 60 rated lines (rubric v3)

### Primary (DECISIONS D22): grounded (yes) against not grounded (no or unclear)

- Cohen's kappa: 0.250
- bootstrap 95% interval: 0.032 to 0.455 (2000 resamples, seed 61)
- D22 band: fix: Burst 2 waits until a rubric v4 is written from the disagreements and checked on a fresh owner sample
- raw agreement: 36 of 60 (60.0%)

### Reported, not deciding

- three-class kappa: 0.200, bootstrap 95% interval 0.040 to 0.363 (2000 resamples, seed 61)
- three-class raw agreement: 28 of 60 (46.7%)
- raw agreement reweighted to the pools' natural verdict mix (yes 55.2%, no 19.0%, unclear 25.8%): grounded against not 65.9%, three-class 56.2%

#### Confusion matrix (rows judge, columns owner)

| judge \ owner | yes | no | unclear | total |
|---|---|---|---|---|
| yes | 16 | 2 | 2 | 20 |
| no | 8 | 10 | 2 | 20 |
| unclear | 12 | 6 | 2 | 20 |

#### Agreement per judge verdict

| judge verdict | n | same verdict | same side (grounded or not) |
|---|---|---|---|
| yes | 20 | 16 of 20 (80.0%) | 16 of 20 (80.0%) |
| no | 20 | 10 of 20 (50.0%) | 12 of 20 (60.0%) |
| unclear | 20 | 2 of 20 (10.0%) | 8 of 20 (40.0%) |

#### Disagreements by failure type

32 lines differ; 24 of them change grounded against not grounded.

| type | lines | change grounded | sid |
|---|---|---|---|
| inv | 12 | 8 | 1, 3, 12, 13, 20, 29, 31, 32, 33, 39, 42, 48 |
| unread | 8 | 6 | 5, 14, 19, 30, 34, 40, 41, 43 |
| pose | 5 | 3 | 21, 45, 54, 57, 58 |
| named | 3 | 3 | 4, 15, 59 |
| who | 2 | 2 | 11, 27 |
| face | 1 | 1 | 50 |
| untyped | 1 | 1 | 37 |

## Patterns in the 32 disagreements
From the owner's notes in report.md: the judge said unclear or no on stances the frames show (horse stance, low stance), on events the frames show (scroll drop, entering, drummers arriving, show ending), on movement the frames show changing (stirring, wiggle, rising), and on vibe labels for the lion in focus. It said yes where the owner knew better: a lion sitting called crouching, "gymnastics exit" with no gymnastics, text on a scroll it cannot read, and actions claimed for lions with no performers inside (on that last point the judge said yes on sid 37; on sids 30 and 42 it said unclear and the owner no).

## Method
- `backend/scripts/judge_check.py` (`sample`, `make`, `report`, `retest`). Only the rubric v3 pools: `pool_s38`, `pool_s39`, `pool_s40`, `pool_s45`, `pool_s53` (920 judgments). A line is one clip + t + text; the earliest pool's verdict counts: 830 unique lines, of which the judge called 458 yes (55.2%), 158 no (19.0%) and 214 unclear (25.8%). Lines the owner saw in session 38 (`logs/grounding/20261104-031755.csv`) are excluded; none of them is in these pools.
- Frozen sample: `eval/judge_check_s61.csv` (sid, pool, pool_id, clip, t), 60 lines, seed 61, 4 per clip x judge verdict in all 15 cells (the smallest cell had 18 lines, so no cell was short). Running `sample` again reproduces the file.
- `make` writes `logs/grounding/judge_check/s61/` (git-ignored). The owner rates in `index.html` from the strip alone; the page and `sheet.csv` carry no judge verdict, pool or arm. Each strip is a copy of the image the judge's page was built from, not a new render.
- The sample is a third judge-yes against 55% in the pools. Kappa depends on that mix, so `report` also gives raw agreement reweighted to the natural mix.

## Retest: the judge against itself
90 pairs (the earliest judgment against each later one) on lines judged in more than one pool, 30 each for s38 then s39, s38 then s40, and s45 then s53. All are lines of default-prompt runs reused as drift samples, and each pair was judged from the same image file.

| | kappa | raw agreement |
|---|---|---|
| grounded against not grounded | 0.51 | 68 of 90 (75.6%) |
| yes / no / unclear | 0.47 | 62 of 90 (68.9%) |

Reading: the judge changes its grounded / not-grounded call on about one line in four, and its kappa with itself is inside D22's middle band. The owner-judge kappa is unlikely to be far above that. D22 is unchanged.

## Found while building the sheet: session 53 strips came from a different copy of the clips
All 117 four-frame lines of `pool_s53` were judged from strips of the original clips (4K HEVC HDR, not tone-mapped: paler colors, and a different crop on some clips): re-rendering from the originals reproduces 117 of 117 images byte for byte, from the `prepared` copies 0 of 117. The drift sample in the same pool reused the session 45 strips. In this session's sample, the 51 lines from the other judgments match renders of the `prepared` copies byte for byte and the 9 session 53 lines do not. The two strip pairs compared by eye show the same moments. So the session 53 grounding and notable comparisons (arm against drift sample) also differed in picture, not only in arm. The verdict does not rest on them alone: the speed condition failed on run 1 (0.81x against 0.8x). Not re-judged.

# Session 62: rubric v4 and a fresh judge check (D23)

Question: does a judge made of fresh Claude Code subagents applying rubric v4 (`rubric_v4.md`) agree with the owner on lines the owner has not rated for grounding? The deciding number is D22's, on pass A against the owner on the 60 fresh lines. Result (MC-12, recorded 2026-12-01, D25): kappa 0.34, bootstrap 95% interval 0.11 to 0.55, D22's fix band.

## Method
- Fresh sample: `eval/judge_check_s62.csv` (same columns as s61), 60 lines, seed 62, 4 per clip x rubric v3 verdict, no short cell. Left out of the 830 unique lines: the 60 s61 lines (by clip and text) and the 117 session 53 four-frame lines (arms f1, f2), 168 in all (9 are both), leaving 662. Running `sample` again reproduces both sample files. 4 of the fresh lines were on an owner humor sheet the owner rated (1 on pool_s38, 3 on pool_s40): rated for humor, not for grounding.
- Packet: the 60 fresh and the 60 s61 lines shuffled together as j1..j120 (seed 62) in `logs/grounding/judge_check/s62/judge_packet/`, strips copied from the images the rubric v3 judge saw.
- Judge: one fresh general-purpose subagent per pass, model `claude-sonnet-5-5`, the same prompt for both (`judge_prompt.txt`), given `rubric_v4.md`, `lines.csv` and the strips in a separate folder without the id map. Pass A's file was moved away before pass B started.
- Checked in the subagents' transcripts: each pass opened all 120 strips and otherwise used only the rubric, the lines and its own verdict file; both prompts equal `judge_prompt.txt`.
- What a subagent gets besides the prompt: the harness adds the project's agent instructions and the checked-out branch's recent commit subjects. A first run of both passes had the s61 aggregate result in a commit subject. It was set aside (`judge_packet/superseded_run1/`) before any number was computed from it, and both passes were run again with `main` checked out; their context then held no result and no line verdict.
- `make --tag s62` writes the owner's sheet for the fresh 60, with the rubric v4 text folded on the page; `key.csv` holds pass A, pass B and the rubric v3 call.

## Before the owner's new ratings
These need no fresh ratings (`judge_check.py insample --tag s62`). The in-sample kappa is optimistic, because v4 was written from the owner's disagreements on those 60 lines, and it decides nothing. Agreement between the passes is agreement of one model with itself, not with the owner.

### Pass A against pass B, all 120 lines (reported, not deciding)

- grounded against not grounded: kappa 0.917, bootstrap 95% interval 0.834 to 0.983 (2000 resamples, seed 61), raw agreement 115 of 120 (95.8%)
- yes / no / unclear: kappa 0.880, bootstrap 95% interval 0.796 to 0.953 (2000 resamples, seed 61), raw agreement 112 of 120 (93.3%)

### Rubric v4 pass A against the owner, the s61 60 (in-sample: v4 was written from these lines; reported, not deciding)

- grounded against not grounded: kappa 0.730, bootstrap 95% interval 0.552 to 0.893 (2000 resamples, seed 61), raw agreement 52 of 60 (86.7%)
- yes / no / unclear: kappa 0.576, bootstrap 95% interval 0.408 to 0.747 (2000 resamples, seed 61), raw agreement 46 of 60 (76.7%)
- rubric v3 on the same lines, grounded against not grounded: kappa 0.250

### Verdict mix on the fresh 60 (reported, not deciding)

The sample was stratified by the rubric v3 verdict, so the v3 row is set by the sampling, not by the clips.

| judge | yes | no | unclear |
|---|---|---|---|
| rubric v3 | 20 (33.3%) | 20 (33.3%) | 20 (33.3%) |
| rubric v4, pass A | 29 (48.3%) | 27 (45.0%) | 4 (6.7%) |
| rubric v4, pass B | 26 (43.3%) | 29 (48.3%) | 5 (8.3%) |

# Session 63: Burst 2 tooling (cloud arms not run)

Date 2026-11-30. Judging and cloud setup are fixed in DECISIONS D24. Nothing was deployed, no paid or keyed call was made and no clip left the PC.

## How an arm is run
The path is the one that produced the earlier pools: `backend/scripts/eval_commentary.py` on the 5-clip set (`eval/clips.txt`, 20 windows), `--prepared-dir`, hype (prompt hash 5d0d5557), 6 frames per window within the 896 px frame budget, llama-server with `-c 8192`, 2 runs per arm. `--arm` turns on the arm record; `--backend` is `local` (default), `modal` or `openrouter`. From the repo root, with `$prep = "C:\Users\ryanp\Downloads\maneframe_eval\prepared"`:

```
backend\venv\Scripts\python backend\scripts\eval_commentary.py --arm base_local --prepared-dir $prep --out-dir eval\results\s64base1
backend\venv\Scripts\python backend\scripts\eval_commentary.py --arm modal_l4 --backend modal --base-url https://<endpoint>/v1 --l4-usd-per-second <price> --prepared-dir $prep --out-dir eval\results\s64modal1
backend\venv\Scripts\python backend\scripts\eval_commentary.py --arm or_bf16 --backend openrouter --prepared-dir $prep --out-dir eval\results\s64or1
```

- Output: `eval/results/<folder>/<time>.csv` as before, plus the columns `arm, backend, model_id, provider, quantization, commit` on every line. `<time>.stats.json` gets an `arm` block: time per window (mean, min, max), every call (provider, model, latency, usage and cost as returned, whether the JSON schema was sent, errors), failed windows, and cost. An interrupted run keeps its stats with `complete: false`.
- Run every arm from one commit with a clean tree (D24); a dirty tree is recorded as `<hash>+dirty`.
- `local` sends the same request as a plain run. A `local` or `modal` arm refuses to start unless `/v1/models` names the 35B UD-Q3_K_XL.
- `modal` changes only the base URL and key. `openrouter` sends the model id and the routing below, `reasoning: {enabled: false}` (thinking off) and `usage: {include: true}`, and does not send llama-server's `chat_template_kwargs`.
- If a server rejects the JSON schema with HTTP 400, the app's code retries without it; the run counts those calls (`calls_without_schema`) and warns.
- Modal cost = (cold start + time from ready to the last reply) x the L4 price given with `--l4-usd-per-second`; the price and `--rate-date` (default today) are stored with it. `usd_per_window` is the window time alone. Modal also bills the idle time before scale-down, CPU and memory; check the dashboard.
- `--dry-run` (eval script, or `backend/scripts/cloud/modal_llama.py --dry-run`) prints what would be sent without network: 116 frames in 20 requests per run, 232 frames per service for 2 runs, without retries.

## OpenRouter availability (checked 2026-11-30 10:39 UTC)
Public, keyless GETs of `/api/v1/models` and `/api/v1/models/<id>/endpoints` for the Qwen 3.5 to 3.8 models. Model id `qwen/qwen3.6-35b-a3b` (Hugging Face `Qwen/Qwen3.6-35B-A3B`, text, image and video input). Status and quantization are as the listing returned them; the meaning of a negative status was not checked.

| endpoint tag | quantization | status | USD per M input | USD per M output | response_format listed |
|---|---|---|---|---|---|
| darkbloom/fp4 | fp4 | 0 | 0.050 | 0.700 | yes |
| primeintellect/flex | fp8 | 0 | 0.060 | 0.450 | yes |
| deepinfra/fp8/flex | fp8 | 0 | 0.080 | 0.760 | yes |
| ambient/fp8 | fp8 | 0 | 0.100 | 0.880 | yes |
| coreweave/fp8 | fp8 | 0 | 0.100 | 0.890 | yes |
| akashml/fp8 | fp8 | 0 | 0.100 | 0.900 | yes |
| deepinfra/fp8 | fp8 | 0 | 0.100 | 0.950 | yes |
| venice/fp8 | fp8 | 0 | 0.100 | 1.000 | no |
| primeintellect/fp8 | fp8 | -2 | 0.114 | 0.857 | yes |
| deepinfra/fp8/priority | fp8 | 0 | 0.150 | 1.425 | yes |
| primeintellect/fast | fp8 | 0 | 0.240 | 1.800 | yes |
| siliconflow/fp8 | fp8 | 0 | 0.240 | 1.800 | yes |

**No endpoint serves Qwen3.6-35B-A3B at bf16** (11 fp8, 1 fp4). The D24 routing (`quantizations: ["bf16"]`, no fallbacks, data collection denied) would match none. No substitute was picked. The listing does not say which providers satisfy `data_collection: deny`.

Same-family options, by provider:

| model | Hugging Face id | image input | bf16 | fp16 | fp8 | fp4 | not stated |
|---|---|---|---|---|---|---|---|
| qwen3.6-35b-a3b | Qwen/Qwen3.6-35B-A3B | yes | - | - | primeintellect, deepinfra, ambient, coreweave, akashml, venice (no response_format), siliconflow | darkbloom | - |
| qwen3.6-27b | Qwen/Qwen3.6-27B | yes | - | - | chutes, deepinfra, siliconflow, venice | - | alibaba, reka |
| qwen3.6-flash | - | yes | - | - | - | - | alibaba |
| qwen3.6-plus | - | yes | - | - | - | - | alibaba |
| qwen3.5-9b | Qwen/Qwen3.5-9B | yes | primeintellect, deepinfra, parasail | - | siliconflow | darkbloom | together |
| qwen3.5-27b | Qwen/Qwen3.5-27B | yes | - | - | chutes, deepinfra, siliconflow | - | alibaba (status -5) |
| qwen3.5-35b-a3b | Qwen/Qwen3.5-35B-A3B | yes | - | - | deepinfra, parasail, siliconflow | darkbloom | venice, alibaba |
| qwen3.5-122b-a10b | Qwen/Qwen3.5-122B-A10B | yes | - | - | - | - | alibaba |
| qwen3.5-397b-a17b | Qwen/Qwen3.5-397B-A17B | yes | - | - | deepinfra, parasail | - | alibaba, streamlake, venice |
| qwen3.5 flash and plus variants (3) | - | yes | - | - | - | - | alibaba |
| qwen3.7-flash, qwen3.7-plus (and :batch) | - | yes | - | - | - | - | alibaba |
| qwen3.7-max | - | no | - | - | - | - | alibaba |
| qwen3.8-27b | Qwen/Qwen3.8-27B | yes | - | cerebras (no response_format) | 14 providers | darkbloom, modelrun, nebius | modal, river, streamlake, alibaba, cloudflare |
| qwen3.8-27b:batch | Qwen/Qwen3.8-27B | yes | deepinfra | - | - | - | - |
| qwen3.8-flash | Qwen/Qwen3.8-Flash-Next | yes | - | - | featherless (status -5) | - | alibaba |
| qwen3.8-max variants and omni-flash (4) | - | yes | - | - | - | - | alibaba |
| qwen3.8-2.4t-a95b | Qwen/Qwen3.8-2.4T-A95B | no | - | - | - | - | fireworks, alibaba, venice |

Whether the `:batch` variants answer the ordinary chat endpoint was not checked. To run the choice, pass `--model <id>` and, for another precision, `--extra-body` with a full `provider` object; in Windows PowerShell 5.1 the inner quotes need a backslash: `--extra-body '{\"provider\":{\"quantizations\":[\"fp8\"],\"allow_fallbacks\":false,\"data_collection\":\"deny\"}}'`. With more than one provider matching, calls of one run can be served by different providers (recorded per line).

# Session 64: Burst 2 runs and the owner rating pool

Date 2026-12-01. Rated by the owner, without the LLM judge (D25, D26). No grounded numbers yet: the pool is unrated (MC-14).

## Method
- Same path as Session 63: `eval_commentary.py --arm`, the 5-clip set (20 windows), prepared copies, hype (prompt hash 5d0d5557), 6 frames per window, 2 runs per arm, one request at a time. All runs from commit `ddbeaf1925`, clean tree.
- `base_local`: llama-server b10679 (Vulkan) on the development PC, Qwen3.6-35B-A3B UD-Q3_K_XL, `-c 8192 -np 1 -ngl 99`, port 8090.
- `modal_bf16` (backend `modal_vllm`, `scripts/cloud/modal_vllm.py`): Qwen/Qwen3.6-35B-A3B, `--dtype bfloat16`, revision `345d467b117d1fd5eda9b879a5988de9ae5f47a7`, `--max-model-len 8192`, vLLM 0.34.0 (torch 2.14.0, transformers 5.22.2) on one H200. The arm starts only if `/v1/models` names that model, a path with that revision, and length 8192. First deploy attempt of 3.
- The request is the app's, with `chat_template_kwargs` and `response_format`; only the model name differs (vLLM answers to the served name). All 40 calls of each arm were sent with the JSON schema.
- Sampling the app does not set comes from each server: both use top_k 20 and top_p 0.95 (llama-server `/props`; vLLM's log, from the model's `generation_config.json`). llama-server also applies min_p 0.05; vLLM's log lists no min_p. Image preprocessing and the schema engine also differ (D26: a bf16 result mixes in the serving stack).
- Access: the llama-server key protects the vLLM server too. vLLM 0.34.0's own `--api-key` check guards only some path prefixes (`/v1`, `/v2`, `/inference`, `/cohere`), so the deployment uses its own middleware: every path except `/health` needs the key. Checked live: 401 without a key on `/v1/models`, `/v1/chat/completions`, `/version`, `/metrics`, `/invocations`, `/tokenize`, 401 with a wrong key, 200 on `/health`.
- `modal_l4`: **did not run.** The image build failed on Modal (`cmake --build`): llama.cpp b10679 defaults `LLAMA_USE_PREBUILT_UI` to ON, that download of the web UI files returned an HTTP error, and `llama-ui-embed` failed. No GPU started, no request was sent. Not retried, as the brief stops a failed arm. `-DLLAMA_USE_PREBUILT_UI=OFF` is the candidate fix, untested.
- No OpenRouter call.

## Runs
| arm | run | windows (failed) | lines | s/window mean (min to max) | prompt tokens | cold start s | GPU seconds | GPU cost, USD |
|---|---|---|---|---|---|---|---|---|
| base_local | 1 | 20 (0) | 59 | 44.8 (35.6 to 79.8) | 5345 to 6337 | - | - | - |
| base_local | 2 | 20 (0) | 60 | 47.6 (39.8 to 69.4) | 5359 to 6334 | - | - | - |
| modal_l4 | - | not run | - | - | - | - | - | - |
| modal_bf16 | 1 | 20 (0) | 59 | 2.7 (1.6 to 10.5) | 5319 to 6333 | 236.1 | 310.1 | 0.390989 |
| modal_bf16 | 2 | 20 (0) | 60 | 2.6 (1.8 to 5.1) | 5335 to 6318 | 0.5 (warm) | 73.1 | 0.09223 |

GPU cost is measured seconds (cold start plus time to the last reply) times $0.001261 per H200 second (Modal's pricing page, 2026-12-01). It leaves out idle time before the app was stopped, CPU and memory. Billed figures are in `docs/BENCHMARKS.md`. Times are not a user's speed and not part of the rule (D21, D25).

## Rating pool
`python backend/scripts/owner_pool.py make --clip-dir <prepared folder>` wrote `logs/grounding/judge_check/s64/`: 60 lines, 30 per rated arm, 6 per clip, 3 from each of its 2 runs (seed 64), shuffled together; strips at t-1.5, t, t+1.5 from the prepared copies. The page and sheet hold sid, clip, t, text and strip; `key.csv` holds the arm. The page loaded all 60 lines and strips in headless Chromium with no errors. `owner_pool.py report` exits 1 until all 60 are rated.

## Result (owner rated all 60 lines, MC-14, 2026-12-01)
`owner_pool.py report` (also `logs/grounding/judge_check/s64/report.md`), n = 60, rated from the strip only:

| arm | quantization | n | grounded | rate | Wilson 95% interval |
|---|---|---|---|---|---|
| base_local | UD-Q3_K_XL | 30 | 26 | 86.7% | 70.3% to 94.7% |
| modal_bf16 | bf16@345d467b11 | 30 | 26 | 86.7% | 70.3% to 94.7% |

- Difference, modal_bf16 minus base_local: +0.0 points; Newcombe 95% interval -18.2 to +18.2 points.
- D25/D26 verdict: nothing wins (the difference is under 15 points and the interval does not lie above 0).
- The rule could not have fired: at a baseline of 86.7% the largest possible gain is 13.3 points, below the 15-point margin (D27).
- yes / no / unclear: base_local 26 / 1 / 3, modal_bf16 26 / 2 / 2.
- Per clip (yes / no / unclear), base_local then modal_bf16: 01_opening 5/0/1 and 5/1/0; 02_drummers 6/0/0 and 5/0/1; 03_close 4/0/2 and 5/1/0; 04_action 6/0/0 and 6/0/0; 05_ending 5/1/0 and 5/0/1.
- Owner failure types (lines not yes): base_local inv 1, unread 2, untyped 1; modal_bf16 inv 1, unread 1, named 2; pose 0, face 0 and who 0 in both.
- Reading (D27): quantization made no difference this test could detect; 8 of 60 lines were not yes and none for pose, so the result does not show a pose-perception bottleneck. The blind rule for s64 lines is lifted.
