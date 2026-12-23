# s81: a browser check of the whole app on every PR (2026-12-23)

Pending doc changes and handoff notes. A later session folds these into the files named below and deletes this one.

## For docs/CONVENTIONS.md
- Commands, new bullet: Smoke check: `cd frontend; npm run test:smoke` (Playwright, `frontend/e2e/smoke.config.js`, about 1 minute; needs the bundled Chromium from `npx playwright install chromium`, no llama-server and no model files; ports 8123 and 8099 free; rebuilds `frontend/dist`). Real backend and built page, a fake model (`e2e/fake-llm.js`, its lines say they are test lines), `TTS_ENABLED=false`, a generated VP9 clip. `E2E_PYTHON` overrides the Python path (default `backend\venv`), `E2E_PORT` the backend port.
- Workflow, CI bullet: add a third job, `browser` on windows-latest (15 min limit), which runs the smoke check and uploads traces and `logs/e2e/*.log` as an artifact on failure.

## For README.md (Tests)
`cd frontend; npm run test:smoke    # upload to downloaded mp4 in a browser with a fake model and no voice service; runs in CI`

## For docs/STATE.md (tests)
CI follows an uploaded clip in Chromium to a finished, downloadable mp4, through a reload, and through an unreachable model. It checks nothing about sound, commentary quality, Firefox or Safari.

## For docs/DECISIONS.md (no number yet)
- Decision: CI's browser check runs the real backend and built page against a fake model server that only the test folder holds, with TTS off.
- Alternative considered: a small real model in CI; recorded replies inside the app behind a test setting.
- Why: a real model needs gigabytes and minutes per window; a test switch inside the app would let canned text reach a user. CI must not call the online voice service.
- Tradeoff: says nothing about model output, prompt handling or sound. A change in what llama-server itself returns is not caught.

## Choices the brief did not make
- The four tests run in series on one shared page, so the reload and download use the job the first test uploaded. Alternative: one test with steps. Why: separate names in the CI log.
- The closed port for the unreachable-model test is 9. Alternative: a random free port.
- The smoke backend also sets `WINDOW_SECONDS`, `FRAMES_PER_WINDOW` and `MIN_QUIP_GAP_SEC`, so a developer's `backend/.env` cannot change the expected rows. Other settings still come from `backend/.env`.
- The global setup is its own file, `e2e/smoke.setup.js`, and builds with an empty `VITE_API_BASE`, so `frontend/.env` cannot point the page at another port.
- `stack.js` also exports the Python path (`PYTHON`), which the check uses to find ffmpeg.

## Results
- Backend 776 passed; frontend 36 passed, lint and build pass.
- Smoke check: 4 passed, twice in a row locally (31.3 s and 42.1 s by Playwright), nothing left listening or running.
- Break proof: the page changed to read `result.lines` instead of `result.quips`; the first test failed on both tries with a trace each; change undone.
- `npx playwright test --list` output is identical to main.
- No app bug found.
- CI (PR #40, first run): all checks passed; the `browser` job took 1m45s, 4 passed with no retry.

## Open risks
- Ports 8099 and 9 are fixed (`frontend/e2e/fake-llm.js`, `frontend/e2e/smoke.check.js`).
- The smoke check and the real-model specs share `logs/e2e/`; do not run both at once.

## Suggested next session
Fold this file into the docs named above.
