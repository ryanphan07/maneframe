# s87: other websites cannot use the local app (branch s87-local-only-guard)

## Decisions (no number yet)
- **The server checks who is calling, in one ASGI middleware (`backend/app/local_only.py`) for HTTP and WebSocket.** The Host name must be `localhost`, `127.0.0.1`, `::1` or the host of `PUBLIC_BASE_URL`; an `Origin`, when sent, must match the Host's host and port or be listed in `CORS_ORIGINS`. Refusals are 403 before the body is read, or a WebSocket close 1008 before accept. No new setting. Alternatives: Starlette `TrustedHostMiddleware` (host only, so foreign uploads and WebSockets would still work); a token on every request (changes the API for the same protection). Cost: opening the app from another device needs `PUBLIC_BASE_URL` set to that address.
- **`Origin: null` is refused even when `CORS_ORIGINS` holds `*`.** Alternative: let `*` cover it. Why: the brief says null is refused, and any web page can send it from a sandboxed frame. One line in `origin_allowed`.
- **Origin ports are compared with the scheme's default filled in** (`localhost:80` equals `http://localhost`). The scheme itself is not compared, only host and port, as the brief says.

## For STATE / CONVENTIONS / README / CHANGELOG
- README, settings and run notes: to open the app from another device, set `PUBLIC_BASE_URL` to the address typed there. For `npm run dev`, the page's origin must be in `CORS_ORIGINS` (`http://127.0.0.1:5173` is not in the default).
- CONVENTIONS: every backend request passes `local_only.py`; tests get `testserver` allowed by an autouse fixture in `conftest.py`.
- CONVENTIONS Commands: this branch has 947 backend tests (900 before it plus 47). The written count of 875 was already behind.
- CHANGELOG: "Security: other websites can no longer start jobs on, listen to or read data from the app running on your PC."

## Results
Backend 947 passed; frontend 42 passed; lint clean; build ok; browser smoke 4 of 4 passed locally. With the middleware line removed from main.py, 27 of the 47 new tests fail. Real uvicorn on port 8765: foreign Host, foreign-Origin upload and foreign-Origin WebSocket 403; own-Origin WebSocket 101. Manual checks: none added or closed.

## Open
- A page can still send a plain GET without an `Origin` (an image tag); it cannot read the answer (`backend/app/local_only.py`, `_refusal`).
- llama-server's own port is not covered (out of scope).
