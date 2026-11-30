# Ragam

First prize. [The post](https://www.linkedin.com/feed/update/urn:li:activity:7532887237739614208/).

![Ragam](docs/images/ragam-first-slide.png)

![Winning moment](docs/images/winning-moment.jpg)

Play a track and talk. Ragam hears why it moves you, finds songs on Deezer that do the same, and learns your taste as you go.

The browser talks only to `http://localhost:3000`. That process serves the pages, including [Ragam](http://localhost:3000/ragam/). A second process handles live speech. One command installs what is missing and runs both. Ctrl+C stops both.

Python 3.11 or newer, and Node.js 22.18 or newer. The 30-second previews work without the player SDK. Phoenix and Ollama are only for optional scoring.

## Start

Put the team `.env` at the repository root. If you do not have one yet, the command below copies `.env.example` and stops so you can fill it. The redirect registered with Deezer is exactly `http://localhost:3000/callback`.

From the repository root:

```sh
python3 scripts/up.py
```

Then open [http://localhost:3000/ragam/](http://localhost:3000/ragam/). The host must be `localhost` and the port must be `3000`.

The command creates `.venv` and `backend-voice-service/.venv` when they are absent. Every run installs `backend-deezer/requirements.txt` into `.venv` and `backend-voice-service/requirements.txt` into `backend-voice-service/.venv`. It runs `npm ci` and `npm run build:voice` when the voice bundle is absent. It then stops whatever is already listening on port 3000 or 7861, and starts both processes. Run `python3 scripts/up.py --install` to reinstall the Node packages too.

`.env` needs `DEEZER_CLIENT_ID`, `RAGAM_LIVE_VOICE=1`, a `VOICE_SERVICE_TOKEN` of at least 16 characters, `GRADIUM_API_KEY`, `LLM_BASE_URL`, `LLM_API_KEY`, and `LLM_MODEL`. The voice token is not a Gradium or model key. No client secret is required for this PKCE flow.

Sign in to Deezer, pick a track, and click the mic. **End voice** or Esc closes the mic. The track keeps playing at a lower volume during the reply, then returns. If voice fails, playback stays available.

## Layout

| Path | Role |
| --- | --- |
| `backend-deezer/` | Deezer API, catalogue, recommendations, pages on port 3000. Setup details: [backend-deezer/README.md](backend-deezer/README.md). |
| `backend-voice-service/` | Pipecat voice on `127.0.0.1:7861`. |
| `frontend-webapp/` | Pages, including `/ragam/`. |
| `scripts/up.py` | The one start command. |

## Checks

```sh
PYTHONPATH=backend-deezer .venv/bin/python -W error::ResourceWarning -m unittest discover -s backend-deezer/tests -v
npm run test:playground
```

The manual discovery pass is [docs/DISCOVERY_ACCEPTANCE.md](docs/DISCOVERY_ACCEPTANCE.md).
