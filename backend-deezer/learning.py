"""Learning from the listener: feedback events -> reward -> profile.

Routes (registered on the kit's Flask app, so the kit's origin and CSRF checks apply):
  POST /feedback        record one event, returns {reward, profile}
  GET  /profile         current profile (for ranking, /chat and the UI)
  POST /profile/reset   wipe the profile (demo helper)

The profile is kept in memory and mirrored to data/profiles.json (gitignored: it is
listener data) so it survives a server restart during the demo. The team shares one
Deezer account, so there is a single profile under the key "default".

Link with /recommendations (recommend.py): every scored event also updates the session
profile contract that recommend() reads - track_scores, artist_scores (by Deezer artist
id) and exclude. The same three fields are kept in the persistent profile, and
sync_session() copies them back into a fresh session after a re-login or restart.
"""
import copy
import json
import math
import threading

from flask import g, jsonify, request

# playlist: theme playlists (recommend.py today); artist: LLM-suggested artists verified
# in the catalogue (recommend.py today); theme / mix / related / llm: GraphQL routes
# from SCHEMA_NOTES.md (tracksByLyrics, trackMix, relatedArtist, other LLM ideas).
SOURCES = ('playlist', 'artist', 'theme', 'mix', 'related', 'llm')
SCORED_TYPES = ('accept', 'reject', 'play', 'listen', 'skip')
ASPECTS = ('lyrical', 'musical', 'emotional')
SCOPES = ('lasting', 'session')
EVENT_TYPES = ('accept', 'reject', 'play', 'listen', 'skip', 'refine', 'forget',
               'resonance', 'mood', 'compare', 'session_end')

COMPARISON_SCORES = (0.75, -0.25)

REWARD = {'accept': 1.0, 'listen': 0.5, 'skip': -0.5, 'reject': -1.0}
SKIP_MS = 30_000          # stopped before 30 s -> skip
LISTEN_RATIO = 0.6        # played more than 60 % -> listen
RESONANCE_RATE = 0.5      # how fast a resonance weight moves per unit of reward
SOURCE_RATE = 0.25        # how fast a retrieval source weight moves
LESSER_KNOWN_FANS = 50_000
MAINSTREAM_FANS = 1_000_000
MAX_EVENTS = 200
MAX_TEXT = 300


class InvalidEvent(ValueError):
    pass


def empty_profile():
    return {
        'resonances': [],
        'mood': {'energy': None, 'positivity': None, 'history': []},
        'sources': {name: 1.0 for name in SOURCES},
        'exploration': 0.5,
        'artists': {'liked': [], 'rejected': []},
        'track_scores': {},
        'artist_scores': {},
        'exclude': [],
        'events': [],
        'updated_at': None,
    }


def upgrade(profile):
    """Fill fields added after a profile was first saved."""
    for key, value in empty_profile().items():
        profile.setdefault(key, value)
    for name in SOURCES:
        profile['sources'].setdefault(name, 1.0)
    return profile


def clamp(value, low, high):
    return max(low, min(high, value))


def _text(body, key, required=False):
    value = body.get(key)
    if value is None:
        if required:
            raise InvalidEvent(key)
        return None
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise InvalidEvent(key)
    return value.strip()


def _number(body, key, low=0.0, high=None):
    value = body.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise InvalidEvent(key)
    if value < low or (high is not None and value > high):
        raise InvalidEvent(key)
    return float(value)


def _choice(body, key, allowed):
    value = body.get(key)
    if value is None:
        return None
    if value not in allowed:
        raise InvalidEvent(key)
    return value


def parse_event(body):
    """Validate an incoming feedback body into a clean event dict."""
    if not isinstance(body, dict):
        raise InvalidEvent('body')
    event = {'type': _choice(body, 'type', EVENT_TYPES)}
    if event['type'] is None:
        raise InvalidEvent('type')
    event['track_id'] = _text(body, 'track_id')
    event['track_title'] = _text(body, 'track_title')
    event['artist'] = _text(body, 'artist')
    event['artist_id'] = _text(body, 'artist_id')
    for key in ('track_id', 'artist_id'):
        if key in event and event[key] is not None and not event[key].isdigit():
            raise InvalidEvent(key)
    event['artist_fans'] = _number(body, 'artist_fans')
    event['resonance_id'] = _text(body, 'resonance_id')
    event['source'] = _choice(body, 'source', SOURCES)
    event['listened_ms'] = _number(body, 'listened_ms')
    event['duration_ms'] = _number(body, 'duration_ms')
    event['note'] = _text(body, 'note')
    if event['type'] == 'compare':
        other = _text(body, 'other_track_id', required=True)
        if not event['track_id'] or not other.isdigit() or other == event['track_id']:
            raise InvalidEvent('other_track_id')
        event['other_track_id'] = other
        other_artist = _text(body, 'other_artist_id')
        if other_artist and not other_artist.isdigit():
            raise InvalidEvent('other_artist_id')
        event['other_artist_id'] = other_artist

    if 'intent' in body:
        intent = body['intent']
        if event['type'] not in ('accept', 'reject', 'resonance', 'compare', 'mood', 'refine') or not isinstance(intent, dict):
            raise InvalidEvent('intent')
        event['intent'] = {}
        for name in ('themes', 'artists'):
            values = intent.get(name, [])
            if (not isinstance(values, list) or len(values) > 5
                    or any(not isinstance(v, str) or not v.strip() or len(v) > 80 for v in values)):
                raise InvalidEvent('intent')
            event['intent'][name] = [v.strip() for v in values]

    resonance = body.get('resonance')
    if resonance is not None:
        if not isinstance(resonance, dict):
            raise InvalidEvent('resonance')
        event['resonance'] = {
            'id': _text(resonance, 'id', required=True),
            'theme': _text(resonance, 'theme', required=True),
            'aspect': _choice(resonance, 'aspect', ASPECTS) or 'emotional',
            'scope': _choice(resonance, 'scope', SCOPES) or 'session',
            'listener_words': _text(resonance, 'listener_words'),
            'track_id': _text(resonance, 'track_id') or event['track_id'],
        }
        event['resonance_id'] = event['resonance']['id']

    mood = body.get('mood')
    if mood is not None:
        if not isinstance(mood, dict):
            raise InvalidEvent('mood')
        event['mood'] = {'energy': _number(mood, 'energy', 0.0, 1.0),
                         'positivity': _number(mood, 'positivity', 0.0, 1.0),
                         'corrected': mood.get('corrected') is True}
        if event['mood']['energy'] is None and event['mood']['positivity'] is None:
            raise InvalidEvent('mood')

    if event['type'] == 'resonance' and 'resonance' not in event:
        raise InvalidEvent('resonance')
    if event['type'] == 'mood' and 'mood' not in event:
        raise InvalidEvent('mood')
    if event['type'] == 'play' and (event['listened_ms'] is None or event['duration_ms'] is None):
        raise InvalidEvent('listened_ms')
    if event['type'] == 'forget' and not (event['resonance_id'] or event['artist']):
        raise InvalidEvent('resonance_id')
    return {key: value for key, value in event.items() if value is not None}


def reward_for(event):
    """Reward for one event. A 'play' is classified as listen, skip or neutral."""
    kind = event['type']
    if kind == 'play':
        listened, duration = event['listened_ms'], event['duration_ms']
        # Ratio first: a full 30 s preview is a listen, not a skip.
        if duration > 0 and listened / duration >= LISTEN_RATIO:
            return REWARD['listen'], 'listen'
        if listened < SKIP_MS:
            return REWARD['skip'], 'skip'
        return 0.0, 'play'
    if kind == 'compare':
        return COMPARISON_SCORES[0], kind
    return REWARD.get(kind, 0.0), kind


def _find_resonance(profile, resonance_id):
    return next((r for r in profile['resonances'] if r['id'] == resonance_id), None)


def _upsert_resonance(profile, data, at):
    existing = _find_resonance(profile, data['id'])
    if existing:
        existing.update({k: v for k, v in data.items() if k != 'id'})
        return existing
    resonance = {**data, 'weight': 1.0, 'evidence': [], 'created_at': at}
    profile['resonances'].append(resonance)
    return resonance


def _remember_artist(profile, name, bucket):
    other = 'rejected' if bucket == 'liked' else 'liked'
    if name in profile['artists'][other]:
        profile['artists'][other].remove(name)
    if name not in profile['artists'][bucket]:
        profile['artists'][bucket].append(name)


def apply_contract(target, event, reward):
    """Update the recommend.py contract (track_scores, artist_scores, exclude) in target.

    Used on both the persistent profile and the live session profile. Scored events move
    the track and artist scores by the reward; any accept, reject or play also excludes
    the track from further recommendations. forget clears the artist score.
    """
    kind = event['type']
    if kind == 'forget':
        if 'artist_id' in event:
            target.setdefault('artist_scores', {}).pop(event['artist_id'], None)
        return
    if kind == 'compare':
        scores = target.setdefault('track_scores', {})
        for track, change in zip((event['track_id'], event['other_track_id']), COMPARISON_SCORES):
            scores[track] = round(scores.get(track, 0.0) + change, 3)
        artists = event.get('artist_id'), event.get('other_artist_id')
        if artists[0] and artists[1] and artists[0] != artists[1]:
            scores = target.setdefault('artist_scores', {})
            for artist, change in zip(artists, COMPARISON_SCORES):
                scores[artist] = round(clamp(scores.get(artist, 0.0) + change, -3.0, 3.0), 3)
        return
    if kind not in SCORED_TYPES:
        return
    track_id, artist_id = event.get('track_id'), event.get('artist_id')
    if track_id:
        scores = target.setdefault('track_scores', {})
        if reward:
            scores[track_id] = round(scores.get(track_id, 0.0) + reward, 3)
        exclude = target.setdefault('exclude', [])
        if track_id not in exclude:
            exclude.append(track_id)
    if artist_id and reward:
        scores = target.setdefault('artist_scores', {})
        scores[artist_id] = round(clamp(scores.get(artist_id, 0.0) + reward, -3.0, 3.0), 3)


def sync_session(session_profile, profile):
    """Copy persistent scores into a session profile that does not have them yet."""
    for key in ('track_scores', 'artist_scores'):
        target = session_profile.setdefault(key, {})
        for item, score in profile[key].items():
            target.setdefault(item, score)
    exclude = session_profile.setdefault('exclude', [])
    exclude.extend(t for t in profile['exclude'] if t not in exclude)


def apply_event(profile, event, at):
    """Mutate profile with one event. Returns (reward, effective_type)."""
    upgrade(profile)
    if 'resonance' in event:
        _upsert_resonance(profile, event['resonance'], at)

    if 'mood' in event:
        mood = event['mood']
        for key in ('energy', 'positivity'):
            if key in mood and mood[key] is not None:
                profile['mood'][key] = mood[key]
        profile['mood']['history'].append({
            'energy': mood.get('energy'), 'positivity': mood.get('positivity'),
            'corrected': mood.get('corrected', False), 'at': at})
        profile['mood']['history'] = profile['mood']['history'][-50:]

    kind = event['type']
    if kind == 'forget':
        if 'resonance_id' in event:
            profile['resonances'] = [r for r in profile['resonances'] if r['id'] != event['resonance_id']]
            profile['events'] = [e for e in profile['events'] if e.get('resonance_id') != event['resonance_id']]
        if 'artist' in event:
            for bucket in profile['artists'].values():
                if event['artist'] in bucket:
                    bucket.remove(event['artist'])
            profile['events'] = [e for e in profile['events'] if e.get('artist') != event['artist']]
        if 'artist_id' in event:
            profile['events'] = [e for e in profile['events'] if e.get('artist_id') != event['artist_id']]
        apply_contract(profile, event, 0.0)
        return 0.0, kind

    if kind == 'session_end':
        profile['resonances'] = [r for r in profile['resonances'] if r['scope'] == 'lasting']
        return 0.0, kind

    reward, effective = reward_for(event)
    apply_contract(profile, event, reward)
    if reward:
        resonance = _find_resonance(profile, event.get('resonance_id', ''))
        if resonance:
            resonance['weight'] = round(clamp(resonance['weight'] + RESONANCE_RATE * reward, 0.0, 3.0), 3)
            label = event.get('track_title') or event.get('track_id')
            if reward > 0 and label and label not in resonance['evidence']:
                resonance['evidence'].append(label)
        source = event.get('source')
        if source:
            profile['sources'][source] = round(clamp(profile['sources'][source] + SOURCE_RATE * reward, 0.1, 3.0), 3)
        fans = event.get('artist_fans')
        if fans is not None:
            if fans < LESSER_KNOWN_FANS:
                shift = 0.1 if reward > 0 else -0.1
            elif fans > MAINSTREAM_FANS:
                shift = -0.05 if reward > 0 else 0.05
            else:
                shift = 0.0
            profile['exploration'] = round(clamp(profile['exploration'] + shift, 0.0, 1.0), 3)
        if event.get('artist') and kind in ('accept', 'reject'):
            _remember_artist(profile, event['artist'], 'liked' if reward > 0 else 'rejected')

    logged = {k: event[k] for k in ('track_id', 'other_track_id', 'other_artist_id', 'track_title',
                                   'artist', 'artist_id', 'resonance_id', 'source', 'note')
              if k in event}
    profile['events'].append({'type': effective, 'reward': reward, 'at': at, **logged})
    profile['events'] = profile['events'][-MAX_EVENTS:]
    return reward, effective


def summary(profile):
    """Small derived view for the UI and the recap card."""
    counts = {}
    for event in profile['events']:
        counts[event['type']] = counts.get(event['type'], 0) + 1
    top = sorted(profile['resonances'], key=lambda r: r['weight'], reverse=True)[:3]
    best_source = max(profile['sources'], key=profile['sources'].get)
    return {'counts': counts,
            'top_resonances': [{'id': r['id'], 'theme': r['theme'], 'weight': r['weight']} for r in top],
            'best_source': best_source,
            'mood_points': len(profile['mood']['history'])}


class ProfileStore:
    def __init__(self, path=None):
        self.path = path
        self.lock = threading.RLock()
        self.profiles = {}
        if path is not None and path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    self.profiles = loaded
            except (OSError, ValueError):
                self.profiles = {}

    def get(self, key='default'):
        with self.lock:
            return upgrade(self.profiles.setdefault(key, empty_profile()))

    def contract_snapshot(self):
        with self.lock:
            profile = self.get()
            return copy.deepcopy({k: profile[k] for k in ('track_scores', 'artist_scores', 'exclude')})

    def sync_into(self, session):
        """Copy persistent scores into a live session profile. Takes the two locks in turn, never nested."""
        if session is None or not hasattr(session, 'profile'):
            return
        snapshot = self.contract_snapshot()
        with session.lock:
            sync_session(session.profile, snapshot)

    def save(self):
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.tmp')
        temp.write_text(json.dumps(self.profiles, ensure_ascii=False), encoding='utf-8')
        temp.replace(self.path)


def register_learning(app, *, now, error, store):
    def view(profile):
        snapshot = copy.deepcopy(profile)
        snapshot['summary'] = summary(profile)
        return snapshot

    @app.post('/feedback')
    def feedback():
        try:
            event = parse_event(request.get_json(silent=True))
        except InvalidEvent as exc:
            return jsonify(error='invalid_event', field=str(exc)), 400
        store.sync_into(g.session)
        with store.lock:
            profile = store.get()
            at = int(now() * 1000)
            reward, effective = apply_event(profile, event, at)
            profile['updated_at'] = at
            store.save()
            snapshot = view(profile)
        if hasattr(g.session, 'profile'):
            with g.session.lock:  # What /recommendations reads on its next call.
                apply_contract(g.session.profile, event, reward)
                if 'intent' in event:
                    g.session.profile.update({name: values for name, values in event['intent'].items() if values})
                if 'mood' in event and event['mood'].get('energy') is not None:
                    energy = event['mood']['energy']
                    g.session.profile['mood'] = 'calme' if energy < .38 else 'énergique' if energy > .62 else 'neutre'
        if 'intent' in event:
            app.logger.info('Discovery feedback type=%s track=%s compared=%s energy=%s',
                            effective, event.get('track_id'), event.get('other_track_id'),
                            event.get('mood', {}).get('energy') is not None)
        return jsonify(reward=reward, type=effective, profile=snapshot)

    @app.get('/profile')
    def get_profile():
        if g.session is None:
            return error('forbidden', 403)
        store.sync_into(g.session)
        with store.lock:
            return jsonify(view(store.get()))

    @app.post('/profile/reset')
    def reset_profile():
        with store.lock:
            store.profiles['default'] = empty_profile()
            store.save()
            snapshot = view(store.get())
        if hasattr(g.session, 'profile'):
            with g.session.lock:
                for key in ('track_scores', 'artist_scores', 'exclude', 'themes', 'artists', 'mood'):
                    g.session.profile.pop(key, None)
        return jsonify(snapshot)

    return store
