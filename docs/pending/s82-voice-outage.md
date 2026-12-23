# s82: a voice service that hangs no longer holds up the job (branch s82-voice-outage)

## Decisions (no number yet)
- **Circuit breaker in tts.py for the online engine.** 2 lines in a row that could not reach the service (timeout, dropped connection, connection error) pause it for 60 s; lines in the pause get no audio at once. Then one trial line without a retry: an answer restores normal service, no answer starts a new 60 s. Shared by all jobs. 403, other HTTP answers (5xx included) and "no audio received" never count and reset the count. Module constants, not settings. Alternative: a shorter timeout, still paid on every line and it would cut off slow lines that work today. Cost: if the service recovers inside the 60 s, some lines stay text only.
- **edge-tts `WebSocketError` counts as a dropped connection.** Alternative: treat it as an answer. Why: it reports a failed socket, not a reply about the line. Cheap to reverse (one line in `_is_unreachable`).
- **A trial that fails for any other reason (empty file, local write error) closes the breaker.** Alternative: keep pausing. Why: only "could not be reached" is a reason to skip lines.

## For STATE / CONVENTIONS / README
- CONVENTIONS, TTS line: add the breaker (BREAKER_FAILED_LINES 2, BREAKER_PAUSE_SECONDS 60, online engine only; `reset_breaker()` is run around every test).
- CONVENTIONS Commands: this branch has 796 backend tests (main's 776 plus 20); other open PRs add their own.

## For BENCHMARKS
Hanging fake client, 20 lines one after another, all waits scaled to 1/100 (throwaway script outside the repo): before 40 calls, 12.77 s; after 4 calls, 1.28 s. Scaled, not the real service.

## Results
Backend 796 passed; frontend 36 passed; lint clean; build ok. The 20-line test fails on the old tts.py (40 calls, expected 4). Manual checks: none added or closed.

## Open
- Not tried against the real voice service (out of scope).
- The job still reports no progress during synthesis (backend/app/services/commentary.py:283).
- A TTS_TIMEOUT_SECONDS above 60 would let a second trial start while the first is still waiting (backend/app/services/tts.py, `admit`).
