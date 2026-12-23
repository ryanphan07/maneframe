# Pending doc updates: qt-readme-polish (2026-12-22)

For a later session to fold in.

## README.md (done in this PR)
- New order: what it does, demo, Results, Interesting parts of the code, then download, design, setup, reference.
- "Highlights" and "Benchmarks" merged into the top and Results; "How it was tested" merged into Tests.

## CONVENTIONS.md
- Nothing to change. README points to Commands for test counts.

## BENCHMARKS.md
- The 2026-11-05 long-clip run has no session number; README cites it by date. Add the number if known.
- README no longer quotes figures that are not in this file (judge kappa, bf16 and LoRA grounded counts, training
  cost, second-laptop times, humor rating, download time). Add rows here if they should return to README.

## DECISIONS.md (no number yet)
- Decision: Results rows whose numbers are only in docs/research/ state the verdict in words and link there.
- Alternative considered: quote the research-doc numbers, as README did before.
- Why: the task allowed only numbers that are in docs/BENCHMARKS.md.
- Tradeoff: the judge, bf16 and LoRA rows are less concrete.

## Merge with main (2026-12-23)
- origin/main merged. README conflict: kept both bullet edits; added the CI browser smoke check to Tests.
- Not folded in: the README lines proposed in `s78-first-run-fixes.md` (late lines, download retries, one running copy,
  job expiry).
- CONVENTIONS Commands still says 776 backend and 36 frontend; the merged tree has 869 and 40.

## Open issues
- The demo GIF and video were not re-recorded or compared with the current UI.
- The latest release zip (v0.3.1) predates the Unreleased changes in CHANGELOG.md.
