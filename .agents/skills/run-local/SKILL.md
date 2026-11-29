---
name: run-local
description: Start the Deezer process and the voice process from this repository. Use when running Ragam locally, opening localhost:3000/ragam, or recovering after a port is already taken.
---

# Run Ragam locally

Run both commands from the repository root, in two terminals. `Ctrl+C` stops only the foreground process. Do not join them with `&`.

## Deezer process and pages

```sh
.venv/bin/python backend-deezer/app.py
```

Open `http://localhost:3000/ragam/`. The `Host` header must be `localhost:3000`. If port 3000 is taken, stop that process. Do not switch the port.

## Voice process

Requires `backend-voice-service/.venv` and the root `.env` (`RAGAM_LIVE_VOICE=1`, `VOICE_SERVICE_TOKEN` of at least 16 characters, `GRADIUM_API_KEY`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`).

```sh
PYTHONPATH=backend-voice-service/src backend-voice-service/.venv/bin/python -m realtime_voice
```

Health: `curl -s http://127.0.0.1:7861/health`. `ready` is true only when those settings are present. A missing root `.env` means the working directory was not the repository root.

The browser bundle must exist: `npm run build:voice` writes `dist/ragam-voice.js`. Without it, `/ragam/ragam-voice.js` returns 404 and music still plays.
