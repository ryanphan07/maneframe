# s88: a full disk is named when converting or exporting (branch s88-disk-full-video)

## Decisions (no number yet)
- **A full disk is recognised after the fact, not predicted.** `DiskFullError(ExportError)`, status 507: ffmpeg failed and its output has "No space left on device", or an `OSError` with ENOSPC or winerror 39/112. The message names the drive only. Alternative: check free space first; the needed size can only be guessed. Cost: if ffmpeg's wording changes, the general message returns.
- **The launcher's rule is copied, not imported.** The launcher must run without the backend.
- **The export folder is now created inside `render_export`'s try**, so its `OSError` is covered by the same handler. Alternative: a second handler around it.

## For CHANGELOG
- When the disk fills up while a clip is converted or an mp4 is rendered, the app now says the disk is full instead of blaming the video.

## For STATE / CONVENTIONS
- CONVENTIONS Commands: this branch has 911 backend tests (11 new in test_disk_full.py); CONVENTIONS still says 875. Other open PRs add their own.

## Results
Backend 911 passed; frontend 42 passed; lint clean; build ok. With the three app files stashed, the full-disk export and conversion tests fail. Manual checks: none added or closed.

## Open
- A really full disk was not tried; ffmpeg is faked in the tests.
- A full disk while the upload itself is saved is not named (backend/app/main.py, changed by another open branch).
- A full disk while voice files are written is not named (backend/app/services/tts.py).
