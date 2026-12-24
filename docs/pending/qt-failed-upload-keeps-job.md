# Pending doc updates: qt-failed-upload-keeps-job

## CHANGELOG.md
- Fixed: a failed upload no longer clears the finished commentary on screen; the reason appears as a toast.

## DECISIONS.md
### A failed upload restores the finished job
- Decision: if the job on screen was finished, any failed upload restores it (as for "server busy") and shows the reason as a toast.
- Alternative considered: keep the red error box above the restored commentary.
- Why: a red box would look as if the finished job had failed.
- Tradeoff: the reason disappears with the toast.

## CONVENTIONS.md Commands (test counts)
Measured 2026-12-23 on this branch: 952 backend passed, 52 frontend passed. CONVENTIONS.md says 875 and 42.
