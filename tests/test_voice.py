import io
import json
import unittest
import wave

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
        catalog = Catalog(fetch=fetch, now=lambda: 0)
        catalog.search_playlists('temps qui passe', 3); catalog.search_playlists('temps qui passe', 3)
        self.assertEqual(urls, ['https://api.deezer.com/search/playlist?q=temps%20qui%20passe&limit=3'])
        with self.assertRaises(CatalogError):
            catalog.search_tracks('quota')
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


if __name__ == '__main__':
    unittest.main()
