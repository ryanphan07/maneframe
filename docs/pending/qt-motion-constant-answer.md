# qt-motion-constant-answer: the constant-answer score beside the motion results

## Decisions (no number yet)
- **The motion scorer and the write-up report the constant-answer score.** Decision: `motion_probe.py score` prints, under its results table, what always giving the owner's most common main move on the scored set would score (tie: first in `MOVES`). Alternative considered: make it a gate or a win condition. Why: the gate, the +20 check and Rule M were fixed before the labels existed, and D39 stands. Tradeoff: it is picked with the labels in view, so it is a reference point and not a usable method, and nothing acts on it.

## For STATE
- Burst 5 motion results: always answering "other" scores 13 of 51 (25.5%), above the baseline (10 of 51) and one below the best variant (14 of 51); calculated after the fact from the owner's counts.

## For CONVENTIONS
- Commands: this branch ran 875 backend tests (875 passed; 6 of them new) and 40 frontend tests, against 776 and 36 written there.

## For BENCHMARKS
Nothing new was measured: no run was scored again.

## Results
Backend 875 passed; motion tests 55 passed; frontend 40 passed; lint clean; build ok. Manual checks: none added or closed.
