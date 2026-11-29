import json
import tempfile
import unittest
from pathlib import Path

ORIGIN = 'http://localhost:3000'


class LearningTests(unittest.TestCase):
    def setUp(self):
        from app import create_app
        self.now = 1000.0
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / 'frontend-webapp').mkdir()
        self.app = self.make_app()
        self.client = self.app.test_client()
        session = self.client.get('/api/session', base_url=ORIGIN).get_json()
        self.csrf = session['csrf']

    def make_app(self):
        from app import create_app
        return create_app({'DEEZER_CLIENT_ID': 'c'}, transport=lambda *a: (500, b''),
                          now=lambda: self.now, root=self.root)

    def post(self, path, body, csrf=None):
        return self.client.post(path, base_url=ORIGIN, json=body,
                                headers={'Origin': ORIGIN, 'X-CSRF-Token': csrf or self.csrf})

    def profile(self):
        return self.client.get('/profile', base_url=ORIGIN).get_json()

    def add_resonance(self, rid='r1', scope='lasting'):
        return self.post('/feedback', {'type': 'resonance', 'track_id': '116914022', 'resonance': {
            'id': rid, 'theme': 'time slipping away', 'aspect': 'lyrical', 'scope': scope,
            'listener_words': 'disturbing, not just sad'}})

    def test_feedback_requires_csrf_and_valid_event(self):
        self.assertEqual(self.post('/feedback', {'type': 'accept'}, csrf='wrong').status_code, 403)
        for body in [None, {}, {'type': 'nope'}, {'type': 'accept', 'source': 'radio'},
                     {'type': 'play', 'listened_ms': 10}, {'type': 'mood', 'mood': {'energy': 2}},
                     {'type': 'accept', 'artist_fans': -1}, {'type': 'accept', 'note': 'x' * 400}]:
            response = self.post('/feedback', body)
            self.assertEqual(response.status_code, 400, body)
            self.assertEqual(response.get_json()['error'], 'invalid_event')

    def test_profile_requires_a_session(self):
        fresh = self.app.test_client()
        self.assertEqual(fresh.get('/profile', base_url=ORIGIN).status_code, 403)
        self.assertEqual(self.client.get('/profile', base_url=ORIGIN).status_code, 200)

    def test_accept_raises_resonance_source_and_exploration(self):
        self.add_resonance()
        reply = self.post('/feedback', {'type': 'accept', 'track_id': '1', 'track_title': 'Epitaph',
                                        'artist': 'Small Band', 'artist_fans': 527,
                                        'resonance_id': 'r1', 'source': 'theme'}).get_json()
        self.assertEqual(reply['reward'], 1.0)
        profile = reply['profile']
        self.assertEqual(profile['resonances'][0]['weight'], 1.5)
        self.assertEqual(profile['resonances'][0]['evidence'], ['Epitaph'])
        self.assertEqual(profile['sources']['theme'], 1.25)
        self.assertEqual(profile['exploration'], 0.6)
        self.assertEqual(profile['artists']['liked'], ['Small Band'])
        self.assertEqual(profile['summary']['best_source'], 'theme')

    def test_reject_lowers_weights_and_moves_artist(self):
        self.add_resonance()
        self.post('/feedback', {'type': 'accept', 'artist': 'X', 'resonance_id': 'r1', 'source': 'mix'})
        reply = self.post('/feedback', {'type': 'reject', 'artist': 'X', 'resonance_id': 'r1', 'source': 'mix'}).get_json()
        self.assertEqual(reply['reward'], -1.0)
        self.assertEqual(reply['profile']['sources']['mix'], 1.0)
        self.assertEqual(reply['profile']['artists'], {'liked': [], 'rejected': ['X']})

    def test_play_is_classified_as_skip_listen_or_neutral(self):
        cases = [(10_000, 400_000, 'skip', -0.5), (300_000, 400_000, 'listen', 0.5), (100_000, 400_000, 'play', 0.0),
                 (29_900, 30_000, 'listen', 0.5), (8_000, 30_000, 'skip', -0.5)]  # 30 s previews
        for listened, duration, kind, reward in cases:
            reply = self.post('/feedback', {'type': 'play', 'listened_ms': listened, 'duration_ms': duration}).get_json()
            self.assertEqual((reply['type'], reply['reward']), (kind, reward))

    def test_mood_history_and_listener_correction(self):
        self.post('/feedback', {'type': 'mood', 'mood': {'energy': 0.3, 'positivity': 0.4}})
        reply = self.post('/feedback', {'type': 'mood', 'mood': {'energy': 0.7, 'corrected': True}}).get_json()
        mood = reply['profile']['mood']
        self.assertEqual((mood['energy'], mood['positivity']), (0.7, 0.4))
        self.assertEqual([p['corrected'] for p in mood['history']], [False, True])

    def test_comparison_scores_both_artists_without_recording_a_dislike(self):
        response = self.post('/feedback', {
            'type': 'compare', 'track_id': '12', 'other_track_id': '10',
            'artist_id': '102', 'other_artist_id': '100',
            'note': 'I prefer this one because of the drums.',
            'intent': {'themes': ['drums']},
            'resonance': {'id': 'comparison-1', 'theme': 'drums', 'aspect': 'musical', 'scope': 'lasting'},
            'mood': {'energy': 0.55},
        })
        self.assertEqual(response.status_code, 200)
        profile = response.get_json()['profile']
        self.assertEqual(profile['track_scores'], {'12': 0.75, '10': -0.25})
        self.assertEqual(profile['artist_scores'], {'102': 0.75, '100': -0.25})
        self.assertEqual(profile['artists']['rejected'], [])
        self.assertEqual(profile['exclude'], [])
        self.assertEqual(profile['events'][-1]['other_track_id'], '10')
        self.assertEqual(profile['resonances'][0]['track_id'], '12')
        self.assertEqual(profile['mood']['history'][-1]['energy'], 0.55)

    def test_forget_removes_resonance_and_its_events(self):
        self.add_resonance()
        self.post('/feedback', {'type': 'accept', 'resonance_id': 'r1'})
        profile = self.post('/feedback', {'type': 'forget', 'resonance_id': 'r1'}).get_json()['profile']
        self.assertEqual(profile['resonances'], [])
        self.assertFalse(any(e.get('resonance_id') == 'r1' for e in profile['events']))

    def test_forget_artist_removes_it_from_lists_and_events(self):
        self.post('/feedback', {'type': 'reject', 'artist': 'Led Zeppelin', 'source': 'mix'})
        profile = self.post('/feedback', {'type': 'forget', 'artist': 'Led Zeppelin'}).get_json()['profile']
        self.assertEqual(profile['artists'], {'liked': [], 'rejected': []})
        self.assertFalse(any(e.get('artist') == 'Led Zeppelin' for e in profile['events']))
        self.assertNotIn('reject', profile['summary']['counts'])

    def test_session_end_keeps_only_lasting_resonances(self):
        self.add_resonance('keep', 'lasting')
        self.add_resonance('drop', 'session')
        profile = self.post('/feedback', {'type': 'session_end'}).get_json()['profile']
        self.assertEqual([r['id'] for r in profile['resonances']], ['keep'])

    def test_weights_are_clamped(self):
        self.add_resonance()
        for _ in range(10):
            reply = self.post('/feedback', {'type': 'reject', 'resonance_id': 'r1', 'source': 'llm'}).get_json()
        self.assertEqual(reply['profile']['resonances'][0]['weight'], 0.0)
        self.assertEqual(reply['profile']['sources']['llm'], 0.1)

    def test_profile_persists_across_restart_and_reset(self):
        self.add_resonance()
        self.assertTrue((self.root / 'data/profiles.json').is_file())
        restarted = self.make_app().test_client()
        csrf = restarted.get('/api/session', base_url=ORIGIN).get_json()['csrf']
        self.assertEqual(restarted.get('/profile', base_url=ORIGIN).get_json()['resonances'][0]['id'], 'r1')
        reset = restarted.post('/profile/reset', base_url=ORIGIN, headers={'Origin': ORIGIN, 'X-CSRF-Token': csrf})
        self.assertEqual(reset.get_json()['resonances'], [])
        saved = json.loads((self.root / 'data/profiles.json').read_text())
        self.assertEqual(saved['default']['resonances'], [])


class LearningRecommendationTests(unittest.TestCase):
    """Feedback must change what /recommendations returns, also after a restart."""
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        (self.root / 'frontend-webapp').mkdir()
        self.client, self.csrf = self.start()

    def start(self):
        from app import create_app
        from tests.test_voice import FakeCatalog
        client = create_app({'DEEZER_CLIENT_ID': 'c'}, catalog=FakeCatalog(), root=self.root).test_client()
        return client, client.get('/api/session', base_url=ORIGIN).get_json()['csrf']

    def feedback(self, body):
        response = self.client.post('/feedback', base_url=ORIGIN, json=body,
                                    headers={'Origin': ORIGIN, 'X-CSRF-Token': self.csrf})
        self.assertEqual(response.status_code, 200, response.get_json())
        return response.get_json()

    def ids(self, client=None):
        response = (client or self.client).get('/recommendations?themes=temps qui passe', base_url=ORIGIN)
        self.assertEqual(response.status_code, 200, response.get_json())
        return [t['id'] for t in response.get_json()['tracks']]

    def test_reject_excludes_track_and_accept_boosts_artist(self):
        before = self.ids()
        self.assertEqual(before[0], '10')  # in both theme playlists
        self.feedback({'type': 'reject', 'track_id': '10', 'artist_id': '100', 'source': 'playlist'})
        self.feedback({'type': 'accept', 'track_id': '77', 'artist_id': '102', 'source': 'artist'})
        after = self.ids()
        self.assertNotIn('10', after)
        self.assertEqual(after[0], '12')  # artist 102 now scores higher than artist 101

    def test_scores_survive_restart_and_reset_clears_them(self):
        self.feedback({'type': 'reject', 'track_id': '10', 'artist_id': '100'})
        client, csrf = self.start()
        self.assertNotIn('10', self.ids(client))
        client.post('/profile/reset', base_url=ORIGIN, headers={'Origin': ORIGIN, 'X-CSRF-Token': csrf})
        self.assertIn('10', self.ids(client))

    def test_ids_must_be_numeric(self):
        response = self.client.post('/feedback', base_url=ORIGIN, json={'type': 'accept', 'artist_id': '1/x'},
                                    headers={'Origin': ORIGIN, 'X-CSRF-Token': self.csrf})
        self.assertEqual(response.status_code, 400)


if __name__ == '__main__':
    unittest.main()
