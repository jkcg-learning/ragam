import io
import json
import unittest
import wave
from pathlib import Path

import numpy as np

import voice
from app import create_app
from catalog import Catalog, CatalogError
from recommend import recommend, themes_from_text

ORIGIN = 'http://localhost:3000'


def wav_bytes(samples, rate=48000, channels=1):
    pcm = (np.clip(samples, -1, 1) * 32767).astype('<i2')
    if channels == 2:
        pcm = np.repeat(pcm, 2)
    out = io.BytesIO()
    with wave.open(out, 'wb') as w:
        w.setnchannels(channels); w.setsampwidth(2); w.setframerate(rate); w.writeframes(pcm.tobytes())
    return out.getvalue()


def speech_like(rate, seconds=3.0, f0=150.0, vibrato=0.0, loud=0.3):
    t = np.arange(int(rate * seconds)) / rate
    pitch = f0 * (1 + vibrato * np.sin(2 * np.pi * 0.7 * t))
    tone = np.sin(2 * np.pi * np.cumsum(pitch) / rate) + 0.4 * np.sin(4 * np.pi * np.cumsum(pitch) / rate)
    gate = (np.sin(2 * np.pi * 2.0 * t) > -0.3).astype(float)  # syllable-like bursts with short pauses
    return (loud * tone * gate).astype(np.float32)


class FakeCatalog:
    """In-memory stand-in for the Simple API, recording calls."""
    def __init__(self):
        self.calls = []
        t = lambda i, artist, album: {'id': i, 'title': f'T{i}', 'readable': True, 'preview': f'https://cdnt-preview.dzcdn.net/{i}.mp3',
                                      'artist': {'id': artist, 'name': f'A{artist}'}, 'album': {'id': album, 'title': f'Al{album}'}}
        self.playlists = {'temps qui passe': [{'id': 1, 'title': 'Le temps passe'}, {'id': 2, 'title': 'Time'}],
                          'mortalité': [{'id': 3, 'title': 'Mortalité'}], 'calme': [{'id': 4, 'title': 'Calme'}]}
        self.tracks = {1: [t(10, 100, 1000), t(11, 101, 1001), t(99, 199, 1999)],
                       2: [t(10, 100, 1000), t(12, 102, 1002)],
                       3: [t(10, 100, 1000), t(11, 101, 1001)],
                       4: [t(13, 103, 1003)]}
        self.genres = {1000: ['Chanson française'], 1001: ['Rock'], 1002: ['Jazz'], 1003: ['Pop'], 1999: ['Rock']}
        self.tracks[1][2]['readable'] = False

    def search_playlists(self, q, limit=5):
        self.calls.append(('search', q))
        return self.playlists.get(q, [])

    def playlist_tracks(self, pid, limit=100):
        return self.tracks[pid]

    def album_genres(self, album_id):
        return self.genres[int(album_id)]

    def search_artists(self, q, limit=5):
        self.calls.append(('artists', q))
        brel = [{'id': 776, 'name': 'Baptiste Trotignon', 'nb_fan': 900}, {'id': 777, 'name': 'Jacques Brel', 'nb_fan': 800521}]
        return brel if q in ('Jacques Brel', 'Jack Brel') else []

    def artist_top(self, artist_id, limit=5):
        assert str(artist_id) == '777'
        return [{'id': 77, 'title': 'Ne me quitte pas', 'readable': True,
                 'artist': {'id': 777, 'name': 'Jacques Brel'}, 'album': {'id': 1000}}]

    def track(self, tid):
        if str(tid) == '500':
            return {'id': 500, 'title': 'Time', 'artist': {'id': 860, 'name': 'Pink Floyd'}, 'album': {'id': 1001}}
        raise CatalogError('not_found')


class VoiceAnalysisTests(unittest.TestCase):
    def test_decode_resamples_stereo_and_rejects_bad_input(self):
        samples, rate = voice.decode_wav(wav_bytes(speech_like(48000, 1.0), 48000, channels=2))
        self.assertEqual(rate, 48000)
        self.assertEqual(voice.resample(samples, rate).size, 24000)
        for bad, code in [(b'not a wav', 'invalid_audio'), (wav_bytes(np.zeros(100), 16000), 'audio_too_short'),
                          (wav_bytes(np.zeros(16000 * 61), 16000), 'audio_too_long')]:
            with self.assertRaises(voice.VoiceError) as ctx:
                voice.decode_wav(bad)
            self.assertEqual(str(ctx.exception), code)

    def test_mood_tracks_energy_and_pitch(self):
        calm = voice.mood_features(speech_like(24000, loud=0.03), 24000, word_count=4)
        lively = voice.mood_features(speech_like(24000, vibrato=0.3, loud=0.6), 24000, word_count=14)
        self.assertAlmostEqual(calm['features']['pitch_hz'], 150, delta=15)
        self.assertGreater(lively['arousal'], calm['arousal'])
        self.assertEqual(calm['label'], 'calme')
        self.assertEqual(lively['label'], 'énergique')
        self.assertEqual(len(calm['vector']), len(calm['vector_labels']))
        self.assertEqual(voice.mood_features(np.zeros(24000, np.float32), 24000)['label'], 'silence')

    def test_analyse_passes_24k_audio_to_stt(self):
        seen = {}
        def transcribe(samples, language):
            seen.update(size=samples.size, language=language)
            return 'un morceau calme sur le temps', []
        result = voice.analyse(wav_bytes(speech_like(16000, 2.0), 16000), 'fr', transcribe)
        self.assertEqual(seen, {'size': 48000, 'language': 'fr'})
        self.assertEqual(result['transcript'], 'un morceau calme sur le temps')
        with self.assertRaises(voice.VoiceError):
            voice.analyse(b'', 'klingon', transcribe)


class RecommendTests(unittest.TestCase):
    def test_requested_artist_can_supply_another_track_after_a_like(self):
        class ArtistCatalog(FakeCatalog):
            def track(self, tid):
                return self.artist_top(777)[0]

            def artist_top(self, artist_id, limit=5):
                return [dict(super().artist_top(artist_id)[0], id=tid,
                             preview=f'https://preview/{tid}.mp3') for tid in (77, 78)]

        result = recommend(ArtistCatalog(), [], artists=['Jacques Brel'], seed_track_id='77',
                           discover=True, profile={'exclude': ['77']})
        self.assertEqual([track['id'] for track in result['tracks']], ['78'])

    def test_ranks_by_theme_coverage_and_explains_with_real_playlists(self):
        result = recommend(FakeCatalog(), ['temps qui passe', 'mortalité'])
        ids = [t['id'] for t in result['tracks']]
        self.assertEqual(ids[0], '10')  # in 3 playlists across both themes
        self.assertNotIn('99', ids)  # not readable
        reason = result['tracks'][0]['reason']
        self.assertIn('présent dans 2 playlists (« Le temps passe », « Time »)', reason['text'])
        self.assertEqual({p['id'] for t in reason['themes'] for p in t['playlists']}, {'1', '2', '3'})

    def test_seed_discovery_mood_and_profile(self):
        catalog = FakeCatalog()
        profile = {'exclude': ['12'], 'track_scores': {'13': 5.0}}
        result = recommend(catalog, ['temps qui passe'], seed_track_id='500', mood='calme', discover=True, profile=profile)
        self.assertIn(('search', 'calme'), catalog.calls)
        ids = [t['id'] for t in result['tracks']]
        self.assertEqual(ids[0], '13')  # boosted by feedback
        self.assertNotIn('12', ids)
        by_id = {t['id']: t for t in result['tracks']}
        self.assertTrue(by_id['10']['discovery'])  # Chanson française vs. seed's Rock
        self.assertFalse(by_id['11']['discovery'])
        self.assertIn('différent de Rock', by_id['10']['reason']['text'])

    def test_keyword_fallback_and_limits(self):
        self.assertEqual(themes_from_text("J'aimerais écouter quelque chose de calme sur le temps qui passe")[0],
                         'calme temps passe')
        self.assertEqual(themes_from_text('le la les'), [])
        with self.assertRaises(ValueError):
            recommend(FakeCatalog(), [])


class CatalogTests(unittest.TestCase):
    def test_fixed_routes_cache_and_errors(self):
        urls = []
        def fetch(url):
            urls.append(url)
            return b'{"error": {"code": 4}}' if 'quota' in url else b'{"data": [{"id": 1}]}'
        slept = []
        catalog = Catalog(fetch=fetch, now=lambda: 0, clock=lambda: 0, sleep=slept.append)
        catalog.search_playlists('temps qui passe', 3); catalog.search_playlists('temps qui passe', 3)
        self.assertEqual(urls, ['https://api.deezer.com/search/playlist?q=temps%20qui%20passe&limit=3'])
        with self.assertRaises(CatalogError):
            catalog.search_tracks('quota')
        self.assertEqual(slept, [5.0])  # one wait, then one retry
        self.assertEqual(urls.count('https://api.deezer.com/search/track?q=quota&limit=10'), 2)

    def test_throttle_keeps_under_the_deezer_quota(self):
        clock, slept = [0.0], []
        def sleep(seconds):
            slept.append(seconds); clock[0] += seconds
        catalog = Catalog(fetch=lambda url: b'{"data": []}', now=lambda: 0, clock=lambda: clock[0], sleep=sleep)
        for i in range(Catalog.RATE_LIMIT + 5):
            catalog.track(i)
        self.assertEqual(len(slept), 1)
        self.assertAlmostEqual(slept[0], Catalog.RATE_WINDOW)
        with self.assertRaises(CatalogError):
            catalog.track('1/../../x')


class VoiceRouteTests(unittest.TestCase):
    def setUp(self):
        self.spoken = []
        def speak(text):
            self.spoken.append(text)
            return b'RIFF-fake'
        self.app = create_app({'DEEZER_CLIENT_ID': 'c'}, catalog=FakeCatalog(),
                              transcribe=lambda s, lang: ('quelque chose sur le temps qui passe', []), speak=speak)
        self.client = self.app.test_client()
        self.csrf = self.client.get('/api/session', base_url=ORIGIN).get_json()['csrf']

    def post(self, path, **kwargs):
        headers = {'Origin': ORIGIN, 'X-CSRF-Token': self.csrf, **kwargs.pop('headers', {})}
        return self.client.post(path, base_url=ORIGIN, headers=headers, **kwargs)

    def test_voice_accepts_large_wav_with_csrf_only(self):
        body = wav_bytes(speech_like(48000, 3.0), 48000)
        self.assertGreater(len(body), 65536)
        response = self.post('/voice', data=body, content_type='audio/wav')
        self.assertEqual(response.status_code, 200, response.get_json())
        data = response.get_json()
        self.assertEqual(data['themes'][0], 'temps passe')
        self.assertIn(data['mood']['label'], {'calme', 'neutre', 'énergique'})
        self.assertEqual(self.post('/voice', data=body, content_type='audio/wav', headers={'X-CSRF-Token': 'x'}).status_code, 403)
        self.assertEqual(self.post('/voice', data=b'{}', content_type='application/json').status_code, 415)
        self.assertEqual(self.post('/api/pipe', data=b'x' * 70000, content_type='application/json').status_code, 413)

    def test_recommendations_use_session_mood_and_validate_input(self):
        from recommend import MOOD_QUERIES
        self.client.get('/recommendations?themes=x', base_url=ORIGIN)  # no session mood yet
        label = self.post('/voice', data=wav_bytes(speech_like(24000, 2.0, loud=0.03), 24000),
                          content_type='audio/wav').get_json()['mood']['label']
        response = self.client.get('/recommendations?themes=temps qui passe,mortalité', base_url=ORIGIN)
        self.assertEqual(response.status_code, 200)
        expected = ['temps qui passe', 'mortalité'] + ([MOOD_QUERIES[label]] if label in MOOD_QUERIES else [])
        self.assertEqual(response.get_json()['themes'], expected)
        forced = self.client.get('/recommendations?themes=temps qui passe&mood=calme', base_url=ORIGIN).get_json()
        self.assertEqual(forced['themes'], ['temps qui passe', 'calme'])
        self.assertEqual(self.client.get('/recommendations?q=temps qui passe', base_url=ORIGIN).status_code, 200)
        self.assertEqual(self.client.get('/recommendations', base_url=ORIGIN).status_code, 400)
        self.assertEqual(self.client.get('/recommendations?themes=x&seed=abc', base_url=ORIGIN).status_code, 400)

    def test_speak_returns_wav_and_bounds_text(self):
        response = self.post('/speak', json={'text': 'Bonjour'})
        self.assertEqual((response.status_code, response.mimetype, self.spoken), (200, 'audio/wav', ['Bonjour']))
        self.assertEqual(self.post('/speak', json={'text': 'x' * 1001}).status_code, 400)


class ArtistSuggestionTests(unittest.TestCase):
    def test_llm_artists_are_used_only_when_the_catalogue_confirms_them(self):
        catalog = FakeCatalog()
        result = recommend(catalog, ['temps qui passe'], artists=['Jack Brel', 'Invented Band'], seed_track_id='500')
        self.assertEqual(result['artists'], [{'name': 'Jack Brel', 'resolved': 'Jacques Brel', 'track_id': '77'},
                                             {'name': 'Invented Band', 'resolved': None, 'track_id': None}])
        self.assertIn('artist_not_found:Invented Band', result['warnings'])
        brel = next(t for t in result['tracks'] if t['id'] == '77')
        self.assertEqual(brel['reason']['suggested_artist'], 'Jacques Brel')
        self.assertIn('artiste évoqué dans la conversation (« Jack Brel », retrouvé comme Jacques Brel', brel['reason']['text'])
        only_artists = recommend(catalog, [], artists=['Jacques Brel'])
        self.assertEqual([t['id'] for t in only_artists['tracks']], ['77'])

    def test_misheard_names_resolve_by_spelling_then_popularity(self):
        from recommend import best_artist
        # Real /search/artist results for names a speech recogniser produced.
        stromae = [{'id': 1, 'name': 'Stromay', 'nb_fan': 3}, {'id': 2, 'name': 'Stromae', 'nb_fan': 3510737}, {'id': 3, 'name': 'Stroma', 'nb_fan': 217}]
        billie = [{'id': 4, 'name': 'Billie Eilish', 'nb_fan': 9324599}, {'id': 5, 'name': 'Billy Eilish', 'nb_fan': 2}]
        grent = [{'id': 6, 'name': 'Grentperez', 'nb_fan': 7158}, {'id': 7, 'name': 'Franky Perez', 'nb_fan': 1228}]
        self.assertEqual(best_artist('Stromay', stromae)['name'], 'Stromae')
        self.assertEqual(best_artist('Billy Eilish', billie)['name'], 'Billie Eilish')
        self.assertEqual(best_artist('Gran Perez', grent)['name'], 'Grentperez')
        self.assertEqual(best_artist('Léonard Cohen', [{'id': 8, 'name': 'Leonard Cohen', 'nb_fan': 743538}])['id'], 8)
        self.assertIsNone(best_artist('Ange elle', [{'id': 9, 'name': 'Medz', 'nb_fan': 548}]))

    def test_unknown_seed_is_a_warning_not_a_failure(self):
        result = recommend(FakeCatalog(), ['temps qui passe'], seed_track_id='404')
        self.assertIsNone(result['seed'])
        self.assertIn('seed_unavailable', result['warnings'])
        self.assertTrue(result['tracks'])


class ChatIntegrationTests(unittest.TestCase):
    """/chat feeds /recommendations through session.profile, and carries the voice mood hint."""
    def setUp(self):
        self.seen = []
        def transport(url, payload, headers):
            return 200, json.dumps({'access_token': 'a', 'refresh_token': 'r', 'expires_in': 3600}).encode()
        def llm(url, payload, headers):
            self.seen.append(payload)
            body = {'reply': 'Le temps file.', 'preferences': {'sentiment': self.sentiment, 'mood': None, 'artists': [], 'notes': ''},
                    'resonance': {'theme': 'temps', 'aspect': 'lyrical', 'scope': 'lasting', 'listener_words': 'les années passent'},
                    'search': {'themes': ['temps qui passe', 'mortalité'], 'artists': ['Jacques Brel']}}
            return 200, json.dumps({'choices': [{'message': {'content': json.dumps(body)}}]}).encode()
        self.sentiment = 'like'
        self.catalog = FakeCatalog()
        app = create_app({'DEEZER_CLIENT_ID': 'c', 'LLM_BASE_URL': 'https://llm.example/v1', 'LLM_API_KEY': 'k', 'LLM_MODEL': 'm'},
                         transport=transport, llm_transport=llm, catalog=self.catalog,
                         transcribe=lambda s, lang: ('', []), speak=lambda t: b'')
        self.client = app.test_client()
        csrf = self.client.get('/api/session', base_url=ORIGIN).get_json()['csrf']
        location = self.client.post('/login', base_url=ORIGIN, headers={'Origin': ORIGIN, 'X-CSRF-Token': csrf}).location
        state = location.split('state=')[1].split('&')[0]
        self.client.get(f'/callback?state={state}&code=x', base_url=ORIGIN)
        self.csrf = self.client.get('/api/session', base_url=ORIGIN).get_json()['csrf']

    def chat(self, body):
        return self.client.post('/chat', base_url=ORIGIN, json=body, headers={'Origin': ORIGIN, 'X-CSRF-Token': self.csrf})

    def test_voice_mood_hint_and_profile_feed_recommendations(self):
        track = {'id': '10', 'title': 'Time', 'artist': 'Pink Floyd'}
        self.assertEqual(self.chat({'text': 'ça me trouble', 'track': track, 'voice_mood': 'calme'}).status_code, 200)
        content = self.seen[-1]['messages'][-1]['content']
        self.assertIn('Voice: calm (acoustic measure, not an emotion', content)
        self.assertIn('transcribed from speech', content)
        self.assertEqual(self.chat({'text': 'x', 'track': track, 'voice_mood': 'triste'}).status_code, 400)
        self.sentiment = 'dislike'
        self.chat({'text': 'non', 'track': {'id': '13', 'title': 'Other'}})
        self.assertNotIn('Voice:', self.seen[-1]['messages'][-1]['content'])

        data = self.client.get('/recommendations', base_url=ORIGIN).get_json()  # no params: last /chat search
        self.assertEqual(data['themes'], ['temps qui passe', 'mortalité'])
        self.assertIn(('artists', 'Jacques Brel'), self.catalog.calls)
        ids = [t['id'] for t in data['tracks']]
        self.assertNotIn('10', ids)  # discussed tracks are excluded
        self.assertNotIn('13', ids)
        self.assertIn('77', ids)

    def test_dev_no_auth_allows_chat_without_login_only_when_set(self):
        track = {'id': '10', 'title': 'Time'}
        def app_with(flag):
            config = {'DEEZER_CLIENT_ID': 'c', 'LLM_BASE_URL': 'https://llm.example/v1', 'LLM_API_KEY': 'k', 'LLM_MODEL': 'm'}
            if flag:
                config['DEV_NO_AUTH'] = '1'
            client = create_app(config, llm_transport=lambda *a: self.llm_reply(), catalog=FakeCatalog()).test_client()
            csrf = client.get('/api/session', base_url=ORIGIN).get_json()['csrf']
            return client.post('/chat', base_url=ORIGIN, json={'text': 'oui', 'track': track},
                               headers={'Origin': ORIGIN, 'X-CSRF-Token': csrf}).status_code
        self.assertEqual(app_with(False), 401)
        self.assertEqual(app_with(True), 200)

    def llm_reply(self):
        body = {'reply': 'ok', 'preferences': {'sentiment': 'like', 'mood': None, 'artists': [], 'notes': ''},
                'resonance': {'theme': 't', 'aspect': 'musical', 'scope': 'session', 'listener_words': ''},
                'search': {'themes': ['temps qui passe'], 'artists': []}}
        return 200, json.dumps({'choices': [{'message': {'content': json.dumps(body)}}]}).encode()

    def test_catalog_search_needs_no_login(self):
        self.catalog.search_tracks = lambda q, limit=10: [{'id': 5, 'title': 'Time', 'artist': {'id': 860, 'name': 'Pink Floyd'},
                                                            'album': {'cover_medium': 'https://e-cdns-images.dzcdn.net/c.jpg'}}]
        data = self.client.get('/catalog/search?q=time', base_url=ORIGIN).get_json()
        self.assertEqual(data['tracks'], [{'id': '5', 'title': 'Time', 'artist': 'Pink Floyd', 'preview': None,
                                           'artistId': '860', 'cover': 'https://e-cdns-images.dzcdn.net/c.jpg'}])
        self.assertEqual(self.client.get('/catalog/search?q=', base_url=ORIGIN).status_code, 400)

    def test_companion_page_and_service_flags(self):
        for path, kind in (('/companion', 'text/html'), ('/companion.js', 'text/javascript'), ('/companion.css', 'text/css')):
            response = self.client.get(path, base_url=ORIGIN)
            self.assertEqual((response.status_code, response.mimetype), (200, kind), path)
            response.close()
        flags = self.client.get('/api/session', base_url=ORIGIN).get_json()
        self.assertEqual((flags['llmReady'], flags['chatWithoutLogin']), (True, False))
        self.assertIn('voiceReady', flags)

    def test_shared_recorder_is_served(self):
        response = self.client.get('/wav.js', base_url=ORIGIN)
        self.assertEqual((response.status_code, response.mimetype), (200, 'text/javascript'))
        response.close()


class FeedbackLoopTests(unittest.TestCase):
    """The companion's thumbs go to /feedback (learning.py), and the next /recommendations reflects them."""
    def test_reject_then_accept_change_the_next_list(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        client = create_app({'DEEZER_CLIENT_ID': 'c'}, root=tmp.name, catalog=FakeCatalog(),
                            transcribe=lambda s, lang: ('', []), speak=lambda t: b'').test_client()
        csrf = client.get('/api/session', base_url=ORIGIN).get_json()['csrf']
        post = lambda body: client.post('/feedback', base_url=ORIGIN, json=body, headers={'Origin': ORIGIN, 'X-CSRF-Token': csrf})
        ids = lambda: [t['id'] for t in client.get('/recommendations?themes=temps qui passe', base_url=ORIGIN).get_json()['tracks']]
        self.assertEqual(ids()[0], '10')
        # Exactly what companion.js sends for a thumbs-down and a thumbs-up.
        rejected = post({'type': 'reject', 'track_id': '10', 'artist_id': '100', 'track_title': 'T10', 'artist': 'A100', 'source': 'playlist'})
        self.assertEqual(rejected.status_code, 200, rejected.get_json())
        self.assertEqual(rejected.get_json()['reward'], -1.0)
        self.assertEqual(post({'type': 'accept', 'track_id': '13', 'artist_id': '103', 'source': 'playlist'}).status_code, 200)
        self.assertNotIn('10', ids())
        # A preview stopped after 5 s is a skip; the page reports it the same way.
        skip = post({'type': 'play', 'track_id': '11', 'artist_id': '101', 'listened_ms': 5000, 'duration_ms': 30000})
        self.assertEqual(skip.get_json()['type'], 'skip')
        self.assertTrue((Path(tmp.name) / 'data/profiles.json').is_file())


class TunnelTests(unittest.TestCase):
    """Phone testing through an HTTPS tunnel: off by default, then key-gated and origin-checked."""
    PUBLIC = 'https://abc123.lhr.life'
    KEY = 'k' * 24

    def make(self, **extra):
        config = {'DEEZER_CLIENT_ID': 'c', **extra}
        return create_app(config, catalog=FakeCatalog(), transcribe=lambda s, lang: ('', []), speak=lambda t: b'RIFF').test_client()

    def test_tunnel_is_off_unless_configured(self):
        client = self.make()
        self.assertEqual(client.get('/companion', base_url=self.PUBLIC).status_code, 403)
        weak = self.make(PUBLIC_ORIGIN=self.PUBLIC, TUNNEL_KEY='short')
        self.assertEqual(weak.get('/companion?key=short', base_url=self.PUBLIC).status_code, 403)
        plain = self.make(PUBLIC_ORIGIN='http://abc123.lhr.life', TUNNEL_KEY=self.KEY)
        self.assertEqual(plain.get('/companion?key=' + self.KEY, base_url='http://abc123.lhr.life').status_code, 403)

    def test_key_grants_a_cookie_then_posts_need_the_public_origin_and_csrf(self):
        client = self.make(PUBLIC_ORIGIN=self.PUBLIC, TUNNEL_KEY=self.KEY)
        self.assertEqual(client.get('/companion', base_url=self.PUBLIC).status_code, 403)
        self.assertEqual(client.get('/companion?key=wrong' + 'x' * 20, base_url=self.PUBLIC).status_code, 403)
        granted = client.get('/companion?key=' + self.KEY, base_url=self.PUBLIC)
        self.assertEqual((granted.status_code, granted.location), (303, '/companion'))
        cookie = client.get_cookie('ragam_tunnel', domain='abc123.lhr.life')
        self.assertTrue(cookie.secure and cookie.http_only)
        self.assertEqual(client.get('/companion', base_url=self.PUBLIC).status_code, 200)
        csrf = client.get('/api/session', base_url=self.PUBLIC).get_json()['csrf']
        ok = client.post('/speak', base_url=self.PUBLIC, json={'text': 'hi'}, headers={'Origin': self.PUBLIC, 'X-CSRF-Token': csrf})
        self.assertEqual(ok.status_code, 200)
        other = client.post('/speak', base_url=self.PUBLIC, json={'text': 'hi'}, headers={'Origin': 'https://evil.test', 'X-CSRF-Token': csrf})
        self.assertEqual(other.status_code, 403)
        self.assertEqual(client.get('/companion', base_url='https://other.lhr.life').status_code, 403)
        self.assertEqual(self.make(PUBLIC_ORIGIN=self.PUBLIC, TUNNEL_KEY=self.KEY).get('/companion', base_url=ORIGIN).status_code, 200)


if __name__ == '__main__':
    unittest.main()
