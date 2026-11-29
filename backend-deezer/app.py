"""Local OAuth + Pipe sample. Run a single process on localhost:3000."""
import base64
import hashlib
import hmac
import json
import logging
import math
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from catalog import Catalog, CatalogError
from cooc import CoocIndex
from learning import ProfileStore, register_learning
from media import fetch_media, valid_media
from blend import blend
from recommend import recommend, themes_from_text
import voice
from flask import Response, Flask, g, jsonify, redirect, request, send_file
from online_eval import enabled as online_eval_enabled, eval_chat_url, submit as submit_online_eval, warn_if_same_model
from telemetry import install as install_telemetry, model_span
from werkzeug.exceptions import BadRequest, RequestEntityTooLarge

ORIGIN = 'http://localhost:3000'
CALLBACK = ORIGIN + '/callback'
TOKEN_URL = 'https://oauth.deezer.com/token'
PIPE_URL = 'https://pipe.deezer.com/api'
VOICE_SIGNAL_PATH = '/api/voice/webrtc'
VOICE_WORKER = 'http://127.0.0.1:7861/internal/webrtc'
COOKIE = 'unaite_sample'
TUNNEL_COOKIE = 'ragam_tunnel'
SESSION_TTL = 12 * 3600
MAX_RESPONSE = 1024 * 1024
MAX_SESSIONS = 1000
MAX_VOICE_BODY = 3 * 1024 * 1024
MAX_CHAT_TURNS = 20
VOICE_MOODS = {'calme': 'calm', 'neutre': 'neutral', 'énergique': 'energetic'}
CHAT_SYSTEM = (
    'You are a music companion listening with the user. The conversation lasts for the whole '
    'signed-in session and may cover several tracks. Each user message names the track playing. '
    'That title, id, and artist are the only track facts. Anything else is your interpretation: '
    'keep the two apart in the reply, and never state an interpretation as a fact. Never quote '
    'lyrics. Talking about a theme is fine. Reply in the user\'s language, in two or three '
    'sentences. Also extract what the listener likes or dislikes across the whole conversation. '
    'Return one JSON object with keys reply, preferences, resonance, and search. preferences has '
    'sentiment (like, dislike, neutral, or mixed), mood (short string or null), artists (array of '
    'names), and notes (one short sentence). resonance has theme (short phrase), aspect (lyrical, '
    'musical, or emotional), scope (lasting or session), and listener_words (a short quote of the '
    'listener, never lyrics). search has themes (one to three short phrases a catalogue can search, '
    'at most 60 characters each, no lyrics) and artists (up to five names to look up).'
)


class UpstreamError(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def upstream_transport(url, payload, headers):
    """Fixed HTTPS destinations, no redirects, bounded reads and a timeout."""
    if url not in (TOKEN_URL, PIPE_URL):
        raise UpstreamError()
    req = Request(url, data=json.dumps(payload).encode(), method='POST',
                  headers={'Content-Type': 'application/json', 'Accept': 'application/json', **headers})
    try:
        with build_opener(NoRedirect()).open(req, timeout=20) as response:
            return response.status, response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        exc.close()
        raise UpstreamError() from None
    except Exception:
        raise UpstreamError() from None


def configured_setting(value):
    value = (value or '').strip()
    if not value or value.startswith('YOUR_'):
        return ''
    return value


def chat_completions_url(base):
    """HTTPS chat-completions URL only. Rejects userinfo, fragments, and odd ports."""
    base = configured_setting(base)
    if not base:
        return ''
    if not base.endswith('/chat/completions'):
        base = base.rstrip('/') + '/chat/completions'
    parts = urlsplit(base)
    if (parts.scheme != 'https' or not parts.hostname or parts.username or parts.password
            or parts.fragment or parts.port not in (None, 443)):
        return ''
    return base


def llm_transport(url, payload, headers):
    """One HTTPS call to the configured chat endpoint. No redirects."""
    if url != chat_completions_url(url):
        raise UpstreamError()
    req = Request(url, data=json.dumps(payload).encode(), method='POST',
                  headers={'Content-Type': 'application/json', 'Accept': 'application/json',
                           'User-Agent': 'ragam-chat/1.1', **headers})
    try:
        with model_span():
            with build_opener(NoRedirect()).open(req, timeout=20) as response:
                return response.status, response.read(MAX_RESPONSE + 1)
    except HTTPError as exc:
        exc.close()
        raise UpstreamError() from None
    except Exception:
        raise UpstreamError() from None


def chat_request(body):
    if not isinstance(body, dict) or set(body) - {'text', 'track', 'voice_mood'}:
        return None
    voice_mood = body.get('voice_mood')
    if voice_mood is not None and voice_mood not in VOICE_MOODS:
        return None
    text, track = body.get('text'), body.get('track')
    if not isinstance(text, str) or not text.strip() or len(text) > 1000:
        return None
    if not isinstance(track, dict) or set(track) - {'id', 'title', 'artist'}:
        return None
    track_id, title, artist = track.get('id'), track.get('title'), track.get('artist', '')
    if not isinstance(track_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', track_id):
        return None
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        return None
    if not isinstance(artist, str) or len(artist) > 200:
        return None
    return text.strip(), {'id': track_id, 'title': title.strip(), 'artist': artist.strip()}, voice_mood


def track_line(track, text, voice_mood=None):
    artist = f", artist {track['artist']}" if track['artist'] else ''
    line = f"Playing id {track['id']}: {track['title']}{artist}."
    if voice_mood:
        # voice_mood is only sent for spoken messages, so it also marks speech-to-text input.
        # A weak acoustic hint (loudness, pitch, pace), never an emotion; the listener's words win.
        line += (f"\nVoice: {VOICE_MOODS[voice_mood]} (acoustic measure, not an emotion; "
                 "if it contradicts the listener's words, the words win; never mention it to the listener)."
                 "\nThe message below was transcribed from speech: artist and title names may be "
                 "misheard phonetically (e.g. 'Crew Angbin' for Khruangbin). Infer the intended name "
                 "from context and spell it correctly in search.artists.")
    return f"{line}\n{text}"


def remember_chat(profile, track_id, sentiment, search):
    """Feed /recommendations: like/dislike scores the current track, search terms become the default query."""
    scores = profile.setdefault('track_scores', {})
    if sentiment in ('like', 'dislike'):
        scores[track_id] = scores.get(track_id, 0) + (1.0 if sentiment == 'like' else -1.0)
    exclude = profile.setdefault('exclude', [])
    if track_id not in exclude:
        exclude.append(track_id)
    profile['themes'] = list(search['themes'])
    profile['artists'] = list(search['artists'])


def name_list(values, limit, item_limit):
    if not isinstance(values, list) or len(values) > limit:
        return None
    names = []
    for value in values:
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > item_limit:
            return None
        names.append(value.strip())
    return names


def interpret_chat(raw):
    """Accept only the agreed reply, preference, and search shape. Drop anything else."""
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_RESPONSE:
        return None
    try:
        content = json.loads(raw)['choices'][0]['message']['content']
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        return None
    if not isinstance(content, str):
        return None
    start, end = content.find('{'), content.rfind('}')
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(content[start:end + 1])
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    reply, prefs = data.get('reply'), data.get('preferences')
    resonance, search = data.get('resonance'), data.get('search')
    if not isinstance(reply, str) or not reply.strip() or len(reply) > 2000 or not isinstance(prefs, dict):
        return None
    sentiment, mood = prefs.get('sentiment'), prefs.get('mood')
    artists, notes = name_list(prefs.get('artists', []), 8, 80), prefs.get('notes', '')
    if sentiment not in ('like', 'dislike', 'neutral', 'mixed') or artists is None:
        return None
    if mood is not None and (not isinstance(mood, str) or len(mood) > 80):
        return None
    if not isinstance(notes, str) or len(notes) > 400 or not isinstance(resonance, dict) or not isinstance(search, dict):
        return None
    theme, aspect, scope = resonance.get('theme'), resonance.get('aspect'), resonance.get('scope')
    listener_words = resonance.get('listener_words', '')
    themes = name_list(search.get('themes'), 3, 60)
    ideas = name_list(search.get('artists', []), 5, 80)
    if (not isinstance(theme, str) or not theme.strip() or len(theme.strip()) > 60
            or aspect not in ('lyrical', 'musical', 'emotional') or scope not in ('lasting', 'session')
            or not isinstance(listener_words, str) or len(listener_words) > 200
            or not themes or ideas is None):
        return None
    return reply.strip(), {
        'sentiment': sentiment,
        'mood': mood.strip() if isinstance(mood, str) and mood.strip() else None,
        'artists': artists,
        'notes': notes.strip(),
    }, {
        'id': secrets.token_urlsafe(8),
        'theme': theme.strip(),
        'aspect': aspect,
        'scope': scope,
        'listener_words': listener_words.strip(),
    }, {'themes': themes, 'artists': ideas}


def load_env(path):
    """Read simple KEY=VALUE lines. Existing process variables take precedence."""
    if not path.is_file():
        return
    for line in path.read_text(encoding='utf-8').splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key, value = key.strip(), value.strip()
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        os.environ.setdefault(key, value)


@dataclass
class Session:
    expires: float
    generation: int = 0
    csrf: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    access: str = ''
    refresh: str = ''
    token_expires: float = 0
    pending: dict | None = None
    chat: list = field(default_factory=list)
    profile: dict = field(default_factory=dict)  # See recommend.py for the contract.
    lock: threading.RLock = field(default_factory=threading.RLock)


def create_app(config=None, *, transport=upstream_transport, media_transport=fetch_media,
               llm_transport=llm_transport, now=time.time, root=None,
               catalog=None, transcribe=voice.gradium_transcribe, speak=voice.gradium_speak, cooc_index=None):
    root = Path(root) if root is not None else Path(__file__).resolve().parents[1]
    # Co-occurrence of the track playing (cooc.py). A real run loads data/cooc/ if it was built;
    # tests pass their own index so they never depend on the data on one machine.
    if cooc_index is None and config is None:
        cooc_index = CoocIndex.open(root / 'data/cooc')
    settings = os.environ if config is None else config
    client_id = configured_setting(settings.get('DEEZER_CLIENT_ID', ''))
    app_id = configured_setting(settings.get('DEEZER_APP_ID', ''))
    llm_url = chat_completions_url(settings.get('LLM_BASE_URL', ''))
    llm_key = configured_setting(settings.get('LLM_API_KEY', ''))
    llm_model = configured_setting(settings.get('LLM_MODEL', ''))
    if not re.fullmatch(r'\S{1,100}', llm_model):
        llm_model = ''
    llm_ready = bool(llm_url and llm_key and llm_model)
    # Local testing only: /chat without a Deezer login. Off unless DEV_NO_AUTH=1 is set.
    dev_no_auth = settings.get('DEV_NO_AUTH', '').strip() == '1'
    voice_service_token = configured_setting(settings.get('VOICE_SERVICE_TOKEN', ''))
    live_voice = (settings.get('RAGAM_LIVE_VOICE', '').strip() == '1'
                  and len(voice_service_token) >= 16)

    def signal_voice(method, sid, body=None):
        owner = hmac.digest(voice_service_token.encode(), sid.encode(), 'sha256').hex()
        outbound = Request(VOICE_WORKER, method=method, data=body, headers={
            'Authorization': 'Bearer ' + voice_service_token,
            'X-Ragam-Owner': owner, 'Content-Type': 'application/json',
        })
        try:
            with build_opener(ProxyHandler({}), NoRedirect()).open(outbound, timeout=5) as response:
                value = json.loads(response.read(65537))
            return jsonify(value)
        except HTTPError as exc:
            exc.close()
            if exc.code == 409:
                return error('voice_busy', 409)
            if exc.code in (400, 404, 413):
                return error('invalid_voice_request', exc.code)
            return error('live_voice_unavailable', 503)
        except (OSError, ValueError):
            return error('live_voice_unavailable', 503)

    # Local testing only: reach the app from a phone through an HTTPS tunnel. Both must be set:
    # PUBLIC_ORIGIN=https://<tunnel host> and TUNNEL_KEY=<16+ random chars>, opened once as /companion?key=<TUNNEL_KEY>.
    public_origin = configured_setting(settings.get('PUBLIC_ORIGIN', '')).rstrip('/')
    tunnel_key = configured_setting(settings.get('TUNNEL_KEY', ''))
    public_parts = urlsplit(public_origin) if public_origin else None
    if (not public_parts or public_parts.scheme != 'https' or not public_parts.hostname or public_parts.path
            or len(tunnel_key) < 16):
        public_origin, tunnel_key = '', ''
    public_host = public_parts.netloc if public_origin else None
    app = Flask(__name__, static_folder=None)
    app.config['MAX_CONTENT_LENGTH'] = 65536
    # Tests pass an explicit config and must not export to a developer endpoint or start a judge.
    install_telemetry(app, '' if config is not None else os.environ.get('OTEL_EXPORTER_OTLP_ENDPOINT', ''))
    online_eval_on = config is None and online_eval_enabled(settings)
    sessions = {}
    guard = threading.RLock()
    sdk = root / 'node_modules/@deezer/sdk-player/build/umd/index.js'
    catalog = catalog or Catalog()
    learning = ProfileStore(root / 'data/profiles.json')  # /feedback + /profile, see learning.py

    def dataset_neighbors(seed):
        """Tracks that share dataset playlists with the track playing, or None if it is not in the index."""
        track = cooc_index.find(seed['title'], seed['artist']['name'])
        if track is None:
            return None
        near, total = cooc_index.neighbors(track, k=40)
        tracks = []
        for neighbor, count in near:
            name = cooc_index.name(neighbor)
            if name and name[0] and name[1]:
                tracks.append({'title': name[0], 'artist': name[1], 'id': None, 'count': count})
        return {'source': 'dataset', 'with': seed['title'], 'total': total, 'tracks': tracks}

    def error(name, status):
        return jsonify(error=name), status

    def new_session():
        sid = secrets.token_urlsafe(32)
        session = Session(expires=now() + SESSION_TTL)
        with guard:
            if len(sessions) >= MAX_SESSIONS:
                return None
            sessions[sid] = session
        g.sid, g.session, g.cookie = sid, session, sid
        return session

    def active(session):
        with guard:
            return sessions.get(g.sid) is session and session.expires > now()

    def call(url, payload, headers=None):
        try:
            status, raw = transport(url, payload, headers or {})
            if not 200 <= status < 300 or len(raw) > MAX_RESPONSE:
                raise UpstreamError()
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise UpstreamError()
            return result
        except Exception:
            raise UpstreamError() from None

    def set_tokens(session, data):
        # OAuth refresh responses may omit a replacement refresh token.
        # Initial code exchange has no prior token, so omission still fails.
        access, refresh, expiry = data.get('access_token'), data.get('refresh_token', session.refresh), data.get('expires_in')
        if (not isinstance(access, str) or not access or not isinstance(refresh, str) or not refresh
                or isinstance(expiry, bool) or not isinstance(expiry, (int, float))
                or not math.isfinite(expiry) or expiry <= 0):
            raise UpstreamError()
        session.access, session.refresh = access, refresh
        session.token_expires = now() + expiry

    def ensure_token(session, force=False):
        if not active(session) or not session.access:
            return error('login_required', 401)
        if force or session.token_expires <= now() + 30:
            generation = session.generation
            try:
                data = call(TOKEN_URL, {'grant_type': 'refresh_token', 'client_id': client_id,
                                        'refresh_token': session.refresh})
                with guard:
                    if not active(session) or session.generation != generation:
                        return error('login_required', 401)
                    set_tokens(session, data)
            except UpstreamError:
                with guard:
                    if not active(session) or session.generation != generation:
                        return error('login_required', 401)
                    session.access = session.refresh = ''
                    session.token_expires = 0
                return error('refresh_failed', 401)
        return None

    @app.before_request
    def protect():
        if request.host != 'localhost:3000':
            if not public_host or request.host != public_host:
                return error('forbidden', 403)
            # Tunnel access needs the key once (?key=...), then an HttpOnly cookie carries it.
            if not secrets.compare_digest(request.cookies.get(TUNNEL_COOKIE, '').encode(), tunnel_key.encode()):
                if request.method != 'GET' or not secrets.compare_digest(request.args.get('key', '').encode(), tunnel_key.encode()):
                    return error('forbidden', 403)
                response = redirect(request.path, code=303)
                response.set_cookie(TUNNEL_COOKIE, tunnel_key, httponly=True, secure=True, samesite='Lax',
                                    path='/', max_age=SESSION_TTL)
                return response
        g.cookie = None
        g.sid = request.cookies.get(COOKIE, '')
        with guard:
            for sid in list(sessions):
                if sessions[sid].expires <= now():
                    del sessions[sid]
            g.session = sessions.get(g.sid)
        if request.method == 'POST' or (request.path == VOICE_SIGNAL_PATH and request.method in ('PATCH', 'DELETE')):
            if request.path == '/voice':
                request.max_content_length = MAX_VOICE_BODY
            allowed_origins = (ORIGIN, public_origin) if public_origin else (ORIGIN,)
            if request.headers.get('Origin') not in allowed_origins or g.session is None:
                return error('forbidden', 403)
            request.get_data()  # Enforce the size cap even for bodyless endpoints.
            csrf = request.headers.get('X-CSRF-Token', '')
            if not csrf and request.mimetype == 'application/x-www-form-urlencoded':
                csrf = request.form.get('csrf', '')
            if not secrets.compare_digest(csrf.encode(), g.session.csrf.encode()):
                return error('forbidden', 403)
            # Cancel in-flight work before waiting for the session's network lock.
            # A new login supersedes both an older exchange and a pending refresh.
            if request.path in ('/login', '/logout'):
                with guard:
                    if not active(g.session):
                        return error('forbidden', 403)
                    g.session.generation += 1
                    g.generation = g.session.generation
                    g.session.pending = None
                    g.session.access = g.session.refresh = ''
                    g.session.token_expires = 0
                    if request.path == '/logout':
                        sessions.pop(g.sid, None)
                if live_voice and request.host == 'localhost:3000':
                    signal_voice('DELETE', g.sid)

    @app.after_request
    def response_headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer' if request.path == '/callback' else 'same-origin'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'DENY'
        response.headers['Content-Security-Policy'] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' https://*.dzcdn.net; connect-src 'self' https://*.deezer.com https://*.dzcdn.net wss://live.deezer.com; "
            "media-src 'self' blob: https://*.deezer.com https://*.dzcdn.net; "
            "worker-src 'self' blob:; form-action 'self' https://oauth.deezer.com https://account.deezer.com; "
            "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
        )
        if getattr(g, 'cookie', None):
            response.set_cookie(COOKIE, g.cookie, httponly=True, samesite='Lax',
                                path='/', max_age=SESSION_TTL)
        return response

    @app.errorhandler(RequestEntityTooLarge)
    def body_too_large(_exc):
        return error('body_too_large', 413)

    @app.errorhandler(BadRequest)
    def bad_request(_exc):
        return error('invalid_request', 400)

    @app.get('/')
    def index():
        return send_file(root / 'frontend-webapp/index.html')

    @app.get('/playground')
    def playground():
        return send_file(root / 'frontend-webapp/playground.html')

    @app.get('/playground.mjs')
    def playground_js():
        return send_file(root / 'frontend-webapp/playground.mjs', mimetype='text/javascript')

    @app.get('/playground.css')
    def playground_css():
        return send_file(root / 'frontend-webapp/playground.css', mimetype='text/css')

    @app.get('/app.js')
    def javascript():
        return send_file(root / 'frontend-webapp/app.js', mimetype='text/javascript')

    @app.get('/styles.css')
    def styles():
        return send_file(root / 'frontend-webapp/styles.css', mimetype='text/css')

    @app.get('/home.css')
    def home_css():
        return send_file(root / 'frontend-webapp/home.css', mimetype='text/css')

    @app.get('/home.js')
    def home_js():
        return send_file(root / 'frontend-webapp/home.js', mimetype='text/javascript')

    @app.get('/companion')
    def companion():
        return send_file(root / 'frontend-webapp/companion.html')

    @app.get('/companion.js')
    def companion_js():
        return send_file(root / 'frontend-webapp/companion.js', mimetype='text/javascript')

    @app.get('/companion.css')
    def companion_css():
        return send_file(root / 'frontend-webapp/companion.css', mimetype='text/css')

    @app.get('/ragam')
    def ragam_redirect():
        return redirect('/ragam/', code=308)

    @app.get('/ragam/')
    def ragam():
        return send_file(root / 'frontend-webapp/ragam/index.html')

    @app.get('/ragam/ragam.js')
    def ragam_js():
        return send_file(root / 'frontend-webapp/ragam/ragam.js', mimetype='text/javascript')

    @app.get('/ragam/ragam-live.js')
    def ragam_live_js():
        return send_file(root / 'frontend-webapp/ragam/ragam-live.js', mimetype='text/javascript')

    @app.get('/ragam/ragam-voice.js')
    def ragam_voice():
        bundle = root / 'dist/ragam-voice.js'
        if not bundle.is_file():
            return error('live_voice_unavailable', 404)
        return send_file(bundle, mimetype='text/javascript')

    @app.get('/ragam/deezer-heart.svg')
    def ragam_heart():
        return send_file(root / 'frontend-webapp/ragam/deezer-heart.svg', mimetype='image/svg+xml')

    @app.get('/ragam/ragam.css')
    def ragam_css():
        return send_file(root / 'frontend-webapp/ragam/ragam.css', mimetype='text/css')

    @app.get('/ragam/fonts/Figtree-Variable.woff2')
    def ragam_font():
        font = root / 'frontend-webapp/ragam/fonts/Figtree-Variable.woff2'
        if not font.is_file():
            return error('not_found', 404)
        return send_file(font, mimetype='font/woff2')

    @app.get('/voice-lab')
    def voice_lab():
        return send_file(root / 'frontend-webapp/voice-lab.html')

    @app.get('/voice-lab.js')
    def voice_lab_js():
        return send_file(root / 'frontend-webapp/voice-lab.js', mimetype='text/javascript')

    @app.get('/wav.js')
    def wav_js():
        return send_file(root / 'frontend-webapp/wav.js', mimetype='text/javascript')

    @app.get('/sdk-player.js')
    def player_sdk():
        if not sdk.is_file():
            return error('sdk_not_installed', 404)
        return send_file(sdk, mimetype='text/javascript')

    @app.get('/api/session')
    def session_info():
        session = g.session or new_session()
        if session is None:
            return error('session_capacity', 503)
        with session.lock:
            return jsonify(authenticated=bool(session.access), csrf=session.csrf, appId=app_id,
                           sdkAvailable=sdk.is_file(), configured=bool(client_id),
                           expiresAt=int(session.token_expires * 1000) if session.access else None,
                           llmReady=llm_ready, voiceReady=bool(os.environ.get('GRADIUM_API_KEY')),
                           chatWithoutLogin=dev_no_auth, goesWith='dataset' if cooc_index else None,
                           liveVoice=live_voice and request.host == 'localhost:3000')

    @app.route(VOICE_SIGNAL_PATH, methods=['POST', 'PATCH', 'DELETE'])
    def voice_signal():
        if not live_voice or request.host != 'localhost:3000':
            return error('live_voice_unavailable', 404)
        if request.method == 'DELETE':
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or not isinstance(body.get('attempt'), str):
                return error('invalid_voice_request', 400)
            return signal_voice('DELETE', g.sid, request.get_data())
        session = g.session
        with session.lock:
            failure = None if dev_no_auth else ensure_token(session)
            if failure is not None:
                return failure
            if not active(session):
                return error('login_required', 401)
            generation = session.generation
        response = signal_voice(request.method, g.sid, request.get_data())
        with session.lock:
            still_active = active(session) and generation == session.generation
        if not still_active:
            signal_voice('DELETE', g.sid)
            return error('login_required', 401)
        return response

    @app.post('/login')
    def login():
        if not client_id:
            return error('not_configured', 400)
        from urllib.parse import urlencode
        session = g.session
        with session.lock:
            if not active(session) or session.generation != g.generation:
                return error('forbidden', 403)
            verifier = secrets.token_urlsafe(64)
            state = secrets.token_urlsafe(32)
            session.pending = {'state': state, 'verifier': verifier, 'expires': now() + 600}
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
            return redirect('https://oauth.deezer.com/authorize?' + urlencode({
                'response_type': 'code', 'client_id': client_id, 'redirect_uri': CALLBACK, 'scope': 'all',
                'state': state, 'code_challenge': challenge, 'code_challenge_method': 'S256'}), code=303)

    @app.get('/callback')
    def callback():
        session = g.session
        if session is None or any(len(request.args.getlist(k)) != 1 or not request.args[k] for k in ('state', 'code')):
            return error('invalid_callback', 400)
        with session.lock:
            pending = session.pending
            if (not active(session) or not pending or pending['expires'] <= now()
                    or not secrets.compare_digest(pending['state'].encode(), request.args['state'].encode())):
                return error('invalid_callback', 400)
            session.pending = None  # Consume before the network call, including on failure.
            generation = session.generation
            try:
                data = call(TOKEN_URL, {'grant_type': 'authorization_code', 'client_id': client_id,
                                       'redirect_uri': CALLBACK, 'code': request.args['code'],
                                       'code_verifier': pending['verifier']})
                replacement = Session(expires=now() + SESSION_TTL)
                set_tokens(replacement, data)
            except UpstreamError:
                return error('upstream_failed', 502)
            with guard:
                if not active(session) or session.generation != generation:
                    return error('invalid_callback', 400)
                sessions.pop(g.sid, None)
                sid = secrets.token_urlsafe(32)
                sessions[sid] = replacement
                g.sid, g.session, g.cookie = sid, replacement, sid
            return redirect('/', code=303)

    @app.post('/api/token')
    @app.post('/api/refresh')
    @app.post('/api/pipe')
    def api():
        session = g.session
        with session.lock:
            failure = ensure_token(session, force=request.path == '/api/refresh')
            if failure is not None:
                return failure
            if request.path == '/api/refresh':
                return jsonify(refreshed=True)
            if request.path == '/api/token':
                return jsonify(access_token=session.access)
            body = request.get_json(silent=True)
            if (not isinstance(body, dict) or set(body) - {'query', 'variables'}
                    or not isinstance(body.get('query'), str) or not body['query'].strip()
                    or ('variables' in body and not isinstance(body['variables'], dict))):
                return error('invalid_request', 400)
            try:
                return jsonify(call(PIPE_URL, body, {'Authorization': 'Bearer ' + session.access}))
            except UpstreamError:
                return error('upstream_failed', 502)

    @app.post('/api/media')
    def media():
        session = g.session
        with session.lock:
            failure = ensure_token(session)
            if failure is not None:
                return failure
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not valid_media(body.get('url'), body.get('range', '')):
            return error('invalid_media', 400)
        try:
            status, data, headers = media_transport(body['url'], body.get('range', ''))
            if not active(session):
                return error('login_required', 401)
            return Response(data, status=status, headers=headers)
        except Exception:
            return error('media_failed', 502)

    @app.post('/voice')
    def voice_in():
        """WAV audio in -> transcript, mood vector and fallback themes."""
        if request.mimetype not in ('audio/wav', 'audio/x-wav', 'audio/wave'):
            return error('unsupported_audio', 415)
        try:
            result = voice.analyse(request.get_data(), request.args.get('lang', 'fr'), transcribe)
        except voice.VoiceError as exc:
            status = 502 if str(exc) in ('stt_failed', 'gradium_not_configured') else 400
            return error(str(exc), status)
        result['themes'] = themes_from_text(result['transcript'])
        with g.session.lock:
            g.session.profile['mood'] = result['mood']['label']
        return jsonify(result)

    @app.post('/speak')
    def speak_out():
        body = request.get_json(silent=True)
        text = body.get('text') if isinstance(body, dict) else None
        if not isinstance(text, str) or not text.strip() or len(text) > voice.MAX_TTS_CHARS:
            return error('invalid_text', 400)
        try:
            return Response(speak(text.strip()), mimetype='audio/wav')
        except voice.VoiceError as exc:
            return error(str(exc), 502)

    @app.get('/catalog/search')
    def catalog_search():
        """Track search on the public Simple API, no Deezer login needed."""
        query = ' '.join(request.args.get('q', '').split())[:120]
        if not query:
            return error('invalid_query', 400)
        try:
            tracks = catalog.search_tracks(query, 8)
        except CatalogError:
            return error('catalog_failed', 502)
        return jsonify(tracks=[{'id': str(t['id']), 'title': t.get('title', ''),
                                'artist': (t.get('artist') or {}).get('name', ''), 'preview': t.get('preview') or None,
                                'artistId': str((t.get('artist') or {}).get('id', '')),
                                'cover': (t.get('album') or {}).get('cover_medium') or None}
                               for t in tracks if isinstance(t, dict) and 'id' in t])

    @app.get('/catalog/track/<int:track_id>')
    def catalogue_facts(track_id):
        try:
            track = catalog.track(track_id)
        except CatalogError:
            return error('catalog_failed', 502)
        artist, album = track.get('artist') or {}, track.get('album') or {}
        facts = {
            'title': track.get('title'), 'artist': artist.get('name'),
            'album': album.get('title'), 'duration_seconds': track.get('duration'),
            'release_date': track.get('release_date'),
        }
        if request.args.get('artist') == '1' and artist.get('id'):
            try:
                info = catalog.artist(artist['id'])
                facts['artist_catalogue'] = {'albums_on_deezer': info.get('nb_album'),
                                             'fans_on_deezer': info.get('nb_fan')}
            except CatalogError:
                pass
        return jsonify({key: value for key, value in facts.items() if value is not None})

    @app.get('/recommendations')
    def recommendations():
        """?themes=a,b (or ?q=free text, else the last /chat search) [&artists=a,b&seed=<track id>
        &mood=calme|neutre|énergique&discover=1&limit=10&from_seed=1]"""
        args = request.args
        profile = {}
        if g.session:
            learning.sync_into(g.session)  # Saved feedback scores survive a re-login or restart.
            with g.session.lock:  # Deep copy: /chat may update the profile meanwhile.
                profile = json.loads(json.dumps(g.session.profile))
        themes = [t for raw in args.getlist('themes') for t in raw.split(',')]
        if not themes and args.get('q'):
            themes = themes_from_text(args['q'])
        if not themes:
            themes = profile.get('themes', [])
        artists = [a for raw in args.getlist('artists') for a in raw.split(',')] or profile.get('artists', [])
        seed = args.get('seed') or None
        if seed is not None and not seed.isdigit():
            return error('invalid_seed', 400)
        try:
            limit = min(20, max(1, int(args.get('limit', 10))))
        except ValueError:
            return error('invalid_limit', 400)
        try:
            result = recommend(catalog, themes, seed_track_id=seed, mood=args.get('mood') or profile.get('mood'),
                               discover=args.get('discover') == '1', profile=profile, limit=limit,
                               artists=artists, neighbors=dataset_neighbors if cooc_index else None,
                               seed_fallback=args.get('from_seed') == '1', moment=args.get('moment'),
                               same_genre=args.get('same_genre') == '1')
            app.logger.info('Recommendations seed=%s tracks=%d neighbor_source=%s warnings=%d', seed,
                            len(result['tracks']), (result['goes_with'] or {}).get('source'),
                            len(result['warnings']))
            if online_eval_on:
                try:
                    eval_url = eval_chat_url(settings.get('RAGAM_EVAL_BASE_URL', ''))
                    eval_model = configured_setting(settings.get('RAGAM_EVAL_MODEL', ''))
                    if not re.fullmatch(r'\S{1,100}', eval_model):
                        eval_model = '' if eval_url else llm_model
                    if not eval_url:
                        warn_if_same_model(llm_model, eval_model, app.logger)
                    mood = args.get('mood') if isinstance(args.get('mood'), str) and args.get('mood') else ''
                    if not mood and isinstance(profile.get('mood'), str):
                        mood = profile['mood']
                    submit_online_eval(g.session, result, mood, {
                        'llm_url': eval_url or llm_url,
                        'llm_key': '' if eval_url else llm_key,
                        'eval_model': eval_model,
                        'phoenix': settings.get('PHOENIX_ENDPOINT') or 'http://127.0.0.1:6006',
                    }, enabled=True, logger=app.logger)
                except Exception as exc:
                    app.logger.warning('online recommendation eval skipped: %s', type(exc).__name__)
            return jsonify(result)
        except ValueError:
            return error('no_themes', 400)
        except CatalogError:
            return error('catalog_failed', 502)

    @app.get('/recommendations/blend')
    def recommendations_blend():
        """Listening together. ?people=[{"name": "Maya", "artists": ["Khruangbin"]}, {"name": null,
        "artists": ["Radiohead"]}] (JSON, 2-3 people) [&limit=6]. Songs between their tastes (blend.py)."""
        try:
            people = json.loads(request.args.get('people', ''))
            limit = min(10, max(1, int(request.args.get('limit', 6))))
        except ValueError:
            return error('invalid_request', 400)
        exclude = []
        if g.session:
            learning.sync_into(g.session)  # never bring back what the listener rejected
            with g.session.lock:
                exclude = list(g.session.profile.get('exclude', []))
        try:
            result = blend(catalog, people, limit=limit, exclude=exclude)
        except ValueError:
            return error('need_two_people', 400)
        except CatalogError:
            return error('catalog_failed', 502)
        app.logger.info('Blend people=%d mode=%s tracks=%d', len(result['people']), result['mode'], len(result['tracks']))
        return jsonify(result)

    @app.post('/chat')
    def chat():
        session = g.session
        with session.lock:
            failure = None if dev_no_auth else ensure_token(session)
            if failure is not None:
                return failure
            if not llm_ready:
                return error('llm_not_configured', 400)
            parsed = chat_request(request.get_json(silent=True))
            if parsed is None:
                return error('invalid_request', 400)
            text, track, voice_mood = parsed
            content = track_line(track, text, voice_mood)
            history = list(session.chat)
            generation = session.generation
        messages = [{'role': 'system', 'content': CHAT_SYSTEM}]
        messages.extend({'role': item['role'], 'content': item['content']} for item in history)
        messages.append({'role': 'user', 'content': content})
        try:
            status, raw = llm_transport(llm_url, {
                'model': llm_model, 'temperature': 0.2,
                'response_format': {'type': 'json_object'}, 'messages': messages,
            }, {'Authorization': 'Bearer ' + llm_key})
            if status != 200:
                raise UpstreamError()
            interpreted = interpret_chat(raw)
            if interpreted is None:
                raise UpstreamError()
        except UpstreamError:
            return error('llm_failed', 502)
        reply, preferences, resonance, search = interpreted
        with session.lock:
            if not active(session) or session.generation != generation:
                return error('login_required', 401)
            session.chat.append({'role': 'user', 'text': text, 'content': content})
            session.chat.append({'role': 'assistant', 'text': reply, 'content': reply})
            while len(session.chat) > MAX_CHAT_TURNS:
                del session.chat[:2]
            remember_chat(session.profile, track['id'], preferences['sentiment'], search)
            turns = [{'role': item['role'], 'text': item['text']} for item in session.chat]
        return jsonify(reply=reply, preferences=preferences, resonance=resonance, search=search, turns=turns)

    @app.post('/logout')
    def logout():
        # protect() has already revoked this session, even if a network call is pending.
        response = jsonify(loggedOut=True)
        response.delete_cookie(COOKIE, path='/', httponly=True, samesite='Lax')
        return response

    register_learning(app, now=now, error=error, store=learning)
    return app


if __name__ == '__main__':
    load_env(Path(__file__).resolve().parents[1] / '.env')
    # Werkzeug access logs include the OAuth callback query; never log it.
    logging.getLogger('werkzeug').disabled = True
    create_app().run(host='127.0.0.1', port=3000, debug=False, use_reloader=False, threaded=True, load_dotenv=False)
