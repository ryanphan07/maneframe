# s90: a full disk is named at upload (branch s90-upload-disk-full)

## Decisions (no number yet)
- **Upload space is checked from Content-Length before the body is read** (`main.reject_oversized_upload`): twice the size when the temp folder and `UPLOAD_DIR/videos` share a volume, else once on each; expired jobs are purged once before refusing; a 507 with `detail`. Alternative: only catch the write errors. Why: an upload's size is known, and the framework's temp-file error is hard to catch cleanly. Cost: the check can refuse or accept wrongly if other programs use or free space during the upload; a small clip that never reaches the temp folder is still counted twice.
- **GB means 1024^3, the need rounds up and the free space rounds down.** Alternative: plain rounding. Why: the two numbers never read as if the clip would fit. Under 0.1 GB free reads "0.0 GB".
- **Only a lettered drive is named**; a network share or other path gets no location. Why: a message never carries a path.

## For STATE / CONVENTIONS / README / CHANGELOG
- CONVENTIONS API: `POST /api/upload` answers 507 with `detail` when the clip does not fit on the disk (before the body is read, when Content-Length is sent) or the disk fills while it is saved.
- CONVENTIONS Commands: this branch has 964 backend and 48 frontend tests; the written counts (875, 42) were already behind.
- CHANGELOG: "Uploading a clip that does not fit on the disk now says how much space is needed, instead of an internal server error."

## Results
Backend 964 passed; frontend 48 passed; lint clean; build ok; browser smoke 4 of 4. With main.py from origin/main, 7 of the 12 new tests fail. Real uvicorn with free space faked at 50 MB, Chromium: 300 MB and 1500 MB uploads showed the 507 text on the page, and the videos folder stayed empty. A really full disk was not tried. Manual checks: none added or closed.

## Open
- The temp file filling up mid-request (space used by something else after the check, or no Content-Length) still answers 400 "There was an error parsing the body" (`backend/app/main.py`, `upload_video`).
- The 507, like the 413, is sent from middleware outside CORS (`backend/app/main.py`, `reject_oversized_upload`), so a page on another origin (`npm run dev`) cannot read its text. The built app is same-origin.
