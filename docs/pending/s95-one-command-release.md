# s95: a release is one command (branch s95-one-command-release, stacked on s93, PR #58)

## Decisions (no number yet)
- **`scripts/release.ps1` does the whole release and publishes only after a typed `y`.** Alternative: a GitHub Actions release workflow. Why: the check needs the 6 GB model and the graphics card on this PC. Cost: a release can only be made from this PC.
- **Every stop before the tag push removes the local tag, an answer of "n" included.** The built zip and its pass are kept in `build\release-state.json`, so the next run does not build again.
- **After the tag is pushed it stays, and the next run finishes the release.** Alternative: delete the tag on GitHub after a failure. Why: nothing remote is removed by a script, and the tag already points at the checked commit.
- **`-DryRun` asks nothing:** check warnings and Unreleased entries are printed only. A later real run asks about the stored warnings before it publishes. On a branch other than main, the main, level-with-origin and CI checks are notes.
- **A declined warning discards the pass**, so the next run builds and checks again (the voice service may have been down).
- **An untracked file blocks only under `backend/`, `frontend/`, `packaging/` or `scripts/`.** Alternative: block on any. Why: only those folders reach the zip.
- **The checksum goes into the release text when the release is created**, not by a second edit.
- **The test is a plain script with stand-ins plus a syntax check**, not Pester or PSScriptAnalyzer. Why: this PC has Pester 3 and no analyzer, CI has newer ones; a plain script behaves the same on both.
- `release.ps1` has a `-Python` parameter so the test can pass a stand-in.
- CHANGELOG v0.4.0 is dated 2026-12-24, the day the date was added, which may not be the day of the release.

## For STATE
- v0.4.0 is ready to publish with `scripts/release.ps1`; not tagged or published.
- The s92 model-port key and the s93 build are now covered by a packaged run: `-DryRun` on commit 68be985, 6 PASS, 0 WARN, zip 116.7 MB, build 127 s, check 301 s.

## For CONVENTIONS
- Commands: `powershell -ExecutionPolicy Bypass -File scripts\release.ps1 -Version vX.Y.Z [-Models <folder>] [-DryRun]`; its test: `powershell -ExecutionPolicy Bypass -File scripts\test_release.ps1` (15 cases).
- CI has a fourth job, `release-script`: the test in Windows PowerShell 5.1 and in PowerShell 7.
- Test counts on this branch: 986 backend passed, 52 frontend passed; lint clean; build ok. Commands still says 982.

## Manual checks
- The real publish path (tag push, release creation, download and compare, opening the page) has only run against stand-ins. The first release is its first real run.
  1. Merge this PR, then in the repo folder: `powershell -ExecutionPolicy Bypass -File scripts\release.ps1 -Version v0.4.0`
  2. Type `y` at `Publish this?`
  - Expected: "Released v0.4.0. The downloaded zip matches." and the release page opens, marked Latest, with a SHA256 line.
  - Paste back: everything from "5/7" to the end.

## Open
- PowerShell 7 is not installed on this PC: the script has run here in 5.1 only.
- A running backend from source is recognised by "maneframe" in its command line or Python path (`scripts/release.ps1`, the running-processes check).
