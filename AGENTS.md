# Agent contract

Ragam is a local Deezer hackathon app. The Deezer process on port 3000 owns OAuth, the catalogue, recommendations, listener profiles, and the pages under `frontend-webapp/`. The voice process on port 7861 owns live speech. They share `VOICE_SERVICE_TOKEN` and nothing else. The browser talks only to `http://localhost:3000`.

## Boundaries

- `backend-deezer/` may import its own modules. It must not import `realtime_voice`.
- `backend-voice-service/` must not import the Flask app. It authenticates signaling with `Authorization: Bearer` plus `X-Ragam-Owner`.
- `frontend-webapp/` calls same-origin paths (`/api/session`, `/login`, `/catalog/search`, `/recommendations`, `/api/voice/webrtc`). Do not put provider keys, the voice token, or the JFrog token in browser code.
- `data/` holds the co-occurrence index and listener profiles. It is gitignored. Dataset song ids are not Deezer ids.

## Layout

| Path | Role |
| --- | --- |
| `backend-deezer/app.py` | Flask process, `127.0.0.1:3000` |
| `frontend-webapp/` | Pages served by that process, including `/ragam/` |
| `backend-voice-service/` | Pipecat process, `127.0.0.1:7861` |
| `scripts/ragam-voice.mjs` | Browser voice bundle built to `dist/ragam-voice.js` |
| `docs/ARCHITECTURE.md` | Boundary and data-flow map |
| `docs/DEVELOPMENT.md` | Local setup and the sandbox |
| `docs/DELIVERY.md` | Tracker connection |
| `docs/RELEASE.md` | Version the owner accepts |

## Verified commands

From the repository root. Python commands use the repo `.venv` after `pip install -r backend-deezer/requirements.txt`. CI is `.github/workflows/checks.yml`.

```sh
pip install -r backend-deezer/requirements.txt
PYTHONPATH=backend-deezer python -W error::ResourceWarning -m unittest discover -s backend-deezer/tests -v
npm ci
npm run build:voice
npm run test:playground
```

Humans start both with `python3 scripts/up.py` from the root. That installs both requirements files, then stops whatever is listening on port 3000 or 7861. Ctrl+C stops both processes it started. That script runs the two commands below.

Deezer process: `.venv/bin/python backend-deezer/app.py`

Voice process, still from the root so it reads the shared `.env`:

```sh
PYTHONPATH=backend-voice-service/src backend-voice-service/.venv/bin/python -m realtime_voice
```

Player SDK, only with `JFROG_TOKEN` in the shell, never in a file that is committed: `npm run sdk:install`

There is no separate lint, format, or typecheck command. This is a private app, not a published library.

## Invariants

- OAuth redirect is `http://localhost:3000/callback`. The process rejects any other `Host` except a configured tunnel.
- Do not log the callback query, cookies, `Authorization`, or `.env` values. Werkzeug access logs stay disabled.
- `VOICE_SERVICE_TOKEN` is at least 16 characters and is not a Gradium or LLM key.
- Live voice is on only when `RAGAM_LIVE_VOICE=1` and the token is long enough.
- Trace export is off unless `OTEL_EXPORTER_OTLP_ENDPOINT` is set. Spans record the route and `llm.chat`, not the prompt or secrets. The voice process and the browser do not export yet. The operator names the store.
- Online eval is off unless `RAGAM_ONLINE_EVAL=1`. Cases go only to Phoenix at `http://127.0.0.1:6006` (or `localhost`). Do not put listener words on the request spans. The judge is Ollama at `http://127.0.0.1:11434` when `RAGAM_EVAL_BASE_URL` is set. Otherwise it uses the chat model.
- Coding agents run command execution inside `docker compose -f compose.sandbox.yaml run --rm workspace` when they need isolation. That file mounts this repository only. Do not mount host SSH keys, cloud credential files, or a production env. Humans may still run the verified commands on the host.

## Change discipline

A change is done when the unittest command and, if `frontend-webapp/` or `scripts/ragam-voice.mjs` changed, `npm run test:playground` pass. Do not commit `.env`, `data/`, `dist/`, or `node_modules/`.

Read `docs/DELIVERY.md` before editing a tracked work item. Read `docs/RELEASE.md` before tagging. Do not choose a version and do not create a tag.

## Persistent agent

This repository stays request-response. Do not add a process that keeps a session after the client disconnects.
