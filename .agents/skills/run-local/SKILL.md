---
name: run-local
description: Start the Deezer process and the voice process from this repository. Use when running Ragam locally, opening localhost:3000/ragam, or recovering after a port is already taken.
---

# Run Ragam locally

From the repository root:

```sh
python3 scripts/up.py
```

That installs `backend-deezer/requirements.txt` and `backend-voice-service/requirements.txt` on every run, creates a missing venv, builds a missing voice bundle, stops whatever is listening on port 3000 or 7861, then starts the Deezer process and the voice process. Ctrl+C stops both. Open `http://localhost:3000/ragam/`. The `Host` header must be `localhost:3000`. Do not switch the port.

The root `.env` needs `RAGAM_LIVE_VOICE=1`, a `VOICE_SERVICE_TOKEN` of at least 16 characters, `GRADIUM_API_KEY`, `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL`. The script refuses to start when one of those is empty, and it does not print the values.

Health after startup is `llmReady`, `voiceReady`, and `liveVoice` on `GET /api/session` with `Host: localhost:3000`, and `ready` true on `http://127.0.0.1:7861/health`. Do not print the session body. It contains the CSRF token.
