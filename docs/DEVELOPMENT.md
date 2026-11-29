# Development

Human setup and the two terminals are in the README. This file is the command contract.

## Install

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r backend-deezer/requirements.txt
python3 -m venv backend-voice-service/.venv
backend-voice-service/.venv/bin/python -m pip install -r backend-voice-service/requirements.txt
npm ci && npm run build:voice
```

Copy `.env.example` to `.env` at the repository root when a staff `.env` is not already there. The voice process reads that file only when its working directory is the root.

`npm run sdk:install` needs `JFROG_TOKEN` in the environment. The token is not written into the repo.

## Run

Terminal 1: `.venv/bin/python backend-deezer/app.py` then open `http://localhost:3000/ragam/`.

Terminal 2, from the root:

```sh
PYTHONPATH=backend-voice-service/src backend-voice-service/.venv/bin/python -m realtime_voice
```

`Ctrl+C` stops the process in that terminal. Do not background one of them with `&` in the same shell.

## Tests

```sh
PYTHONPATH=backend-deezer .venv/bin/python -W error::ResourceWarning -m unittest discover -s backend-deezer/tests -v
npm run test:playground
```

CI runs those steps on Python 3.10 and Node 22 (`.github/workflows/checks.yml`).

## Agent sandbox

`compose.sandbox.yaml` is a Python container with this directory mounted at `/workspace`. It does not mount the host home directory.

```sh
docker compose -f compose.sandbox.yaml run --rm workspace
```

Use it when a command must stay off the host. Day-to-day servers stay the two Python commands above.
