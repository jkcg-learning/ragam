# Deezer process

Flask on `127.0.0.1:3000`. It owns OAuth, the catalogue, recommendations, listener profiles, and the pages in `frontend-webapp/`. The browser never calls Pipecat or the model host. Live voice is a separate process; start both from the repository root with `python3 scripts/up.py`.

This file is the Deezer setup: sessions, the optional player, voice HTTP routes, scoring, and the catalogue playground.

## OAuth

Team credentials come from [Mes accès équipe](https://unaite.deezer.events/redeem). `DEEZER_CLIENT_ID` goes in the root `.env`. This PKCE flow does not use a client secret. `DEEZER_APP_ID` is only for the optional player SDK.

The redirect registered with Deezer is exactly:

```text
http://localhost:3000/callback
```

Open [http://localhost:3000](http://localhost:3000), sign in, and search. Catalogue rights follow the signed-in account and the grants given to the app. GraphQL for the sample player lives in `frontend-webapp/app.js`.

The server accepts only `Host: localhost:3000`, plus a configured tunnel. Do not run another app on port 3000.

## Run this process alone

From the repository root, after `python3 scripts/up.py` has created `.venv` once:

```sh
.venv/bin/python backend-deezer/app.py
```

Ragam itself also needs the voice process. Use `python3 scripts/up.py` for that.

## Optional player SDK

Sign-in and Pipe work without the SDK. `@deezer/sdk-player` is private. With `JFROG_TOKEN` in the shell, from the repository root:

```sh
npm run sdk:install
```

Do not write the token into the repo, the README, or `.env`. The server exposes only the installed UMD file at `/sdk-player.js`.

## Requests

The browser posts `{ "query": "…", "variables": {} }` to `POST /api/pipe`. The server forwards that only to `https://pipe.deezer.com/api` with the session token. GraphQL errors on a successful HTTP response are kept. Transport failures become a fixed error id.

Every POST, including login and logout, checks the origin `http://localhost:3000` and the CSRF token from `GET /api/session`. The browser sends it as `X-CSRF-Token`. The login form also sends `csrf`.

## Sessions and limits

Tokens stay in server memory. The session cookie is HttpOnly and SameSite=Lax. After login, the session id and CSRF token change. OAuth state is single-use and lasts ten minutes. A session lasts at most twelve hours and disappears when the server restarts. The cap is 1,000 sessions; past that, creating one returns HTTP 503.

A protected call refreshes the token thirty seconds before it expires. Refreshes for one session are serialized. A failed refresh asks the listener to sign in again. `/api/token` gives the access token to the browser for the player SDK, and the page keeps it in memory only. The refresh token is never sent to the browser.

Incoming bodies are limited to 64 KiB. Deezer JSON responses are limited to 1 MiB. Outbound calls time out at twenty seconds and refuse redirects. Access logs are off so the OAuth callback query is not written.

The development server listens on the local interface and is one process. A public host needs HTTPS, cookie and origin changes, shared session storage, and a production HTTP server. Do not publish `.env`, `.npmrc`, `node_modules`, or tokens.

## TLS on macOS

If Python raises `CERTIFICATE_VERIFY_FAILED`, install the certificates for that Python. The python.org macOS installer ships `Install Certificates.command` in `/Applications/Python 3.x/`. Run it and start the server again. Leave TLS verification on.

## Tests

From the repository root:

```sh
PYTHONPATH=backend-deezer .venv/bin/python -W error::ResourceWarning -m unittest discover -s backend-deezer/tests -v
```

The tests need no Deezer account and do not use the network. They cover PKCE, OAuth state and replay, session expiry and rotation, CSRF, origin, host, user isolation, concurrent refresh, GraphQL errors, and size limits. A real OAuth pass and real playback still need the team credentials. Flask is pinned to [3.1.3](https://pypi.org/project/Flask/3.1.3/).

## Local audio relay

The relay requires a signed-in session and the CSRF token. It accepts only signed HTTPS MP3 URLs under `cdnt-stream.dzcdn.net/media/`, keeps `Range`, refuses redirects, and sends no cookie or OAuth token to the CDN. Each response is capped at 32 MiB. The network timeout is 30 seconds. Signed URLs stay in memory. Do not log them.

## Voice routes and recommendations

`GRADIUM_API_KEY` in the root `.env` enables the HTTP voice routes. `GRADIUM_VOICE_ID` is optional and defaults to the French voice Célestin. The lab page is [localhost:3000/voice-lab](http://localhost:3000/voice-lab). Live conversation on `/ragam/` uses the Pipecat process, not these routes.

| Route | Input | Output |
| --- | --- | --- |
| `POST /voice?lang=fr` | WAV PCM 16-bit, mono or stereo, 8 to 48 kHz, 60 seconds maximum (`Content-Type: audio/wav`) | `transcript`, `segments`, `mood` (`label` calm / neutral / energetic, `vector`, `features`), `themes` (keyword fallback) |
| `POST /speak` | `{"text": "…"}`, 1,000 characters maximum | WAV audio (Gradium TTS) |
| `GET /recommendations` | `themes=a,b` or `q=free text`, and optionally `seed=<track id>`, `mood`, `discover=1`, `limit` (20 maximum) | ranked `tracks`, each with `reason.text` and the Deezer playlists behind it, plus `discovery` and `genres` |

POSTs need the same origin and CSRF token as the other routes. Mood comes from the audio (level, pitch, rate, pauses). It estimates voice energy, not an emotion. The last mood stays on the session and adds a lower-weighted "calm" or "energy" search. `/feedback` and `/chat` can fill `session.profile` (`track_scores`, `artist_scores`, `exclude`), which `/recommendations` reads. The contract is in `recommend.py`. Tracks and reasons come from the Deezer Simple API (`api.deezer.com`).

### Online scores

Optional. Ragam answers with this turned off. On Python 3.11 or newer, the Deezer requirements include DeepEval and Phoenix. From the repository root, before judging:

```sh
PHOENIX_HOST=127.0.0.1 PHOENIX_TELEMETRY_ENABLED=false .venv/bin/phoenix serve
```

Set `RAGAM_ONLINE_EVAL=1` in the root `.env` and start the Deezer process again. The judge is local Ollama (`ollama serve`, `RAGAM_EVAL_MODEL`, default `llama3.2`). Each successful `/recommendations` call is scored in the background for task adherence, task coherence, and two code checks. Cases show in Phoenix at [http://127.0.0.1:6006](http://127.0.0.1:6006), project `ragam-recommendations`. Those words are not written on the request traces. `/feedback` stays the behavioral score.

## Co-occurrence

`/recommendations?seed=<Deezer track id>` adds tracks that share the most playlists with the one playing. Measured offline, that is +47% over theme alone. The index is built from the challenge dataset into `data/cooc/` and is never committed. From the repository root:

```sh
.venv/bin/python backend-deezer/cooc.py build --playlist-files 1
```

Restart the server after the build. With no index, recommendations are unchanged. Numbers and the method are in [docs/COOCCURRENCE.md](../docs/COOCCURRENCE.md).

## GraphQL playground

After signing in on the sample page, open [localhost:3000/playground](http://localhost:3000/playground). The editor uses the same OAuth session and the local relay. There is no token to copy. Pick an example (profile, artists, permissions, or introspection), edit the query and its JSON variables, and run it. The full response includes GraphQL errors and the HTTP status. One operation per request. Introspection can be refused by the API.

Nothing is stored. Mutations can change the signed-in account. The public code has no team credentials. Editor tests: `npm run test:playground` (Node 22.18+).
