# s89: calls to this PC never go through a system proxy (branch s89-local-calls-skip-proxy)

## Decisions (no number yet)
- **A model or app address on this PC is called without the system proxy; every other address is unchanged.** The backend builds its client in `llm.make_client`, which turns `trust_env` off when the host is in `local_only.LOCAL_HOSTS`; the launcher uses `open_local` for its health checks and warm-up, and keeps the proxy for downloads. No new setting. Alternatives: rely on the Windows bypass list or `NO_PROXY` (the backend's client went to the proxy even with 127.0.0.1 on the bypass list); turn the proxy off for every address (a remote `LLM_BASE_URL` or a download may need it). Cost: for a local address the client also ignores the other environment settings `trust_env` covers, such as `SSL_CERT_FILE`.

## For STATE / CONVENTIONS / README / CHANGELOG
- CHANGELOG: "Fixed: Maneframe now works on a PC with a system proxy switched on, and video frames are no longer sent to the proxy."
- CONVENTIONS Commands: this branch has 959 backend tests and 48 frontend tests. The written counts (875, 42) were already behind.

## Results
Backend 959 passed; frontend 48 passed; lint clean; build ok; browser smoke 4 of 4 passed locally. With the proxy rule undone in `llm.py` and `launcher.py`, the two "proxy records nothing" tests fail (5 others pass). Tested with local stand-in servers and `HTTP_PROXY`, not with a real proxy product. Manual checks: none added or closed.

## Open
- Only `localhost`, `127.0.0.1` and `::1` count as this PC; a model addressed by another name or address of this PC still uses the proxy.
- `start.ps1` and the eval and cloud scripts were out of scope; their local calls were not checked against a proxy.
