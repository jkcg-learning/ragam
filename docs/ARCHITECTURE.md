# Architecture

Three processes, one repository. The browser never calls Pipecat or the model host directly.

```text
browser  -- http://localhost:3000 -->  backend-deezer (Flask)
                                              |  Bearer VOICE_SERVICE_TOKEN
                                              v
                                       backend-voice-service :7861
                                              |
                                              +--> Gradium (speech)
                                              +--> chat completions (HTTPS)
backend-deezer also calls chat completions for /chat
backend-deezer calls Deezer OAuth, Pipe, and the public catalogue
```

`backend-deezer/app.py` keeps the session in memory, the PKCE exchange, and the Pipe proxy. `recommend.py` turns themes into Deezer playlist searches. `learning.py` stores listener feedback in `data/profiles.json`. `cooc.py` reads `data/cooc/` when that index exists.

`frontend-webapp/ragam/` is the Ragam page. `scripts/ragam-voice.mjs` builds `dist/ragam-voice.js`, which the page loads for SmallWebRTC. Signaling is `POST/PATCH/DELETE /api/voice/webrtc` on the Flask process. That process forwards the body to `http://127.0.0.1:7861/internal/webrtc`.

`backend-voice-service/src/realtime_voice/` owns the Pipecat pipeline. It does not import Flask.

Trace export, when `OTEL_EXPORTER_OTLP_ENDPOINT` is set, covers Flask requests and the Flask `llm.chat` span. The voice process and the browser are not exporters. No store is selected in this repository.

Online recommendation scores are separate. With `RAGAM_ONLINE_EVAL=1`, `backend-deezer/online_eval.py` sends the listener words, the task, the tracks, and DeepEval scores to Phoenix at `http://127.0.0.1:6006` after `/recommendations` returns. That path does not write those words onto the request spans.
