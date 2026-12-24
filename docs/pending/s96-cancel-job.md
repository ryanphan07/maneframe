# s96: cancel a clip that is being worked on (branch s96-cancel-job)

## Decisions (no number yet)
- **A running job can be cancelled with `POST /api/jobs/{job_id}/cancel`; it ends as `error` with the message `Cancelled.`** Alternatives: `DELETE` on the job; a new `cancelled` status. Why: the job record stays so an open page can read why it ended, and every page, the WebSocket and polling already treat `error` as an end state. Tradeoff: another program can tell a cancelled job from a failed one only by its message.
- **A finished job is never cancelled (409).** Alternative: discard its result. Why: the result took many minutes to make. Tradeoff: none for the page, which shows no button then.
- **The route waits up to 5 s for the task (`CANCEL_WAIT_SECONDS`, a constant).** Alternative: answer at once. Why: files are normally gone when it answers. Tradeoff: after 5 s it answers 200 while the task may still be ending.
- **The button asks once (`window.confirm`) and appears only after the server accepted the clip.** Tradeoff: one more click; an upload in progress cannot be stopped.

## For README, API table
| `POST /api/jobs/{job_id}/cancel` | Stops a running job and deletes its files; returns `{job_id, status, message}` with status `error` and message `Cancelled.` A job that already failed is returned unchanged (200). 409 if completed, 404 if unknown |

## For STATE
- A running job can be cancelled from the page (`Cancel` under the progress bar) or with `POST /api/jobs/{job_id}/cancel`; another clip can be uploaded right away.
- Known limit: a video frame read already running in a thread finishes on its own. On Windows it can keep the video file open; the delete then logs a warning with a traceback and is retried at the next upload or cleanup pass (seen on a real server when cancelling as analysis started).
- Known limit: closing the connection should make llama-server stop, but that was not checked with a real model. The next clip's first request may wait for it.

## For CONVENTIONS
- API contract: `POST /api/jobs/{job_id}/cancel` returns `{job_id, status, message}`; a cancelled job is `error` with `Cancelled.`; 409 `This clip is already finished.` for a completed job, 404 for an unknown one. Cancelling twice is 200 both times.
- Test counts on this branch: 993 backend passed (985 on main plus 8 new), 58 frontend passed (52 plus 6). Commands still says 982.

## For CHANGELOG, the release after v0.4.0
- You can now cancel a clip that is being worked on and upload another one right away.

## Measured
- Browser check, with a stand-in model that never answers (not a real model): file button enabled 934 ms after the click (`npm run test:smoke`, 2026-12-24).

## Manual check (no number yet)
1. Run `.\start.ps1`.
2. Upload `hoco_40s.mp4`.
3. Wait until the page says `Analyzing video`.
4. Click `Cancel`.
5. Click `OK`.
6. Upload `shorter_test.mp4`.
7. Note the time from `Analyzing video` until the first commentary line appears.

Expected: the notice `Cancelled. You can choose another clip.`, the second clip is accepted and finishes. Paste back: the time from step 7 and anything red on the page or in the llama-server window.
