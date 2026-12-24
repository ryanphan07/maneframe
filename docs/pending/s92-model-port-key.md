# s92: the model's port refuses callers without a key (branch s92-model-port-key)

## Decisions (no number yet)
- **The packaged launcher gives llama-server a new random key at every start** (`secrets.token_urlsafe(32)`): `LLAMA_API_KEY` for llama-server, `LLM_API_KEY` for the backend, the `Authorization` header for the warm-up. It goes by environment variable, not `--api-key`, because a command line shows in the process list. It is never printed or written to disk, and it replaces any key already in the user's environment. `/health` stays open. Alternatives: `--cors-origins localhost` (the request would still run, and Host is not checked); sending model traffic through the backend (far more code). Cost: another program can no longer use the packaged app's model port; that was never a documented feature.

## For STATE
- Open issues, "Local server and proxy": "llama-server's own port is not covered by the Host and Origin check" is fixed for the packaged app only. `start.ps1` and running from source are unchanged: that llama-server still answers without a key, so a web page can use it.
- A full job with the key is still to be checked: run `scripts/check_package.py` on the release zip. A wrong key would make its job check fail.

## For CONVENTIONS
- Test counts on this branch: 985 backend passed (982 on main plus 3 new), 52 frontend passed.

## For CHANGELOG, v0.4.0
- A web page you visit can no longer use the language model running on your PC: the model's port now asks for a key that the app makes at each start.

## Hand check (llama-server b10679, no model loaded, 2026-12-23)
`/health` without a key 200; `/v1/chat/completions` without a key 401, also with a foreign Origin or Host; `/props` and `/v1/models` without a key 401; `/v1/chat/completions` with the key 400 "model 'x' not found". The full key did not appear in the server's output.

## Open
- With a foreign Origin the 401 reply still carries `Access-Control-Allow-Origin` for that origin, so such a page can read the refusal. It gets no model output.
