import random
import tempfile
import unittest
from pathlib import Path

import bandit
from cooc import CoocIndex, build
from recommend import recommend
from test_cooc import CatalogStub, make_dataset

ORIGIN = 'http://localhost:3000'


class BanditTests(unittest.TestCase):
    def test_no_feedback_means_no_sampling(self):
        self.assertEqual(bandit.multipliers({}), {a: 1.0 for a in bandit.ARMS})
        self.assertFalse(bandit.active({'mix': [0, 0]}))
        self.assertEqual({a: v['lift'] for a, v in bandit.view({}).items()}, {a: 1.0 for a in bandit.ARMS})

    def test_reactions_move_the_draws_and_an_untried_arm_stays_near_one(self):
        state = {}
        for _ in range(8):
            bandit.update(state, 'mix', True)
            bandit.update(state, 'playlist', False)
        bandit.update(state, 'radio', True)  # unknown arm: ignored
        self.assertEqual(state, {'mix': [8, 0], 'playlist': [0, 8]})
        rng = random.Random(0)
        draws = [bandit.multipliers(state, rng) for _ in range(400)]
        mean = {a: sum(d[a] for d in draws) / len(draws) for a in bandit.ARMS}
        self.assertGreater(mean['mix'], 1.3)
        self.assertLess(mean['playlist'], 0.7)
        self.assertAlmostEqual(mean['artist'], 1.0, delta=0.15)  # no reaction: neither rewarded nor punished
        self.assertTrue(all(bandit.MIN_MULT <= d[a] <= bandit.MAX_MULT for d in draws for a in d))
        view = bandit.view(state)
        self.assertEqual((view['mix']['kept'], view['playlist']['dropped']), (8, 8))
        self.assertGreater(view['mix']['lift'], 1 > view['playlist']['lift'])


class BanditRecommendTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        make_dataset(root / 'dataset')
        build(root / 'dataset', root / 'cooc')
        self.index = CoocIndex.open(root / 'cooc')
        self.addCleanup(self.index.close)

    def provider(self, seed):
        near, total = self.index.neighbors(self.index.find(seed['title'], seed['artist']['name']))
        return {'source': 'dataset', 'with': seed['title'], 'total': total,
                'tracks': [{'title': self.index.name(t)[0], 'artist': self.index.name(t)[1], 'id': None, 'count': c}
                           for t, c in near]}

    def run_with(self, state):
        return recommend(CatalogStub(), ['temps'], seed_track_id='500', neighbors=self.provider, discover=False,
                         profile={'bandit': state}, rng=random.Random(1))

    def test_each_pick_is_credited_and_reactions_reorder_the_strategies(self):
        today = self.run_with({})
        # 41 is in a theme playlist (1.0) and a neighbour (0.67); 31 is only a neighbour (1.0).
        self.assertEqual([t['id'] for t in today['tracks']], ['41', '31'])
        self.assertEqual([t['reason']['arm'] for t in today['tracks']], ['playlist', 'mix'])
        self.assertIsNone(today['bandit'])
        # The listener keeps the "goes with" picks and drops the theme ones: co-occurrence moves first.
        learned = self.run_with({'mix': [30, 0], 'playlist': [0, 30]})
        self.assertEqual([t['id'] for t in learned['tracks']], ['31', '41'])
        self.assertGreater(learned['bandit']['mix'], 1 > learned['bandit']['playlist'])


class BanditFeedbackTests(unittest.TestCase):
    def setUp(self):
        from app import create_app
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        (root / 'public').mkdir()
        self.app = create_app({'DEEZER_CLIENT_ID': 'c'}, transport=lambda *a: (500, b''), now=lambda: 1000.0, root=root,
                              catalog=CatalogStub())
        self.client = self.app.test_client()
        self.csrf = self.client.get('/api/session', base_url=ORIGIN).get_json()['csrf']

    def post(self, body):
        return self.client.post('/feedback', base_url=ORIGIN, json=body, headers={'Origin': ORIGIN, 'X-CSRF-Token': self.csrf})

    def test_feedback_credits_the_strategy_and_discovery(self):
        self.assertEqual(self.post({'type': 'accept', 'source': 'mix', 'discovery': 'yes'}).status_code, 400)
        self.post({'type': 'accept', 'track_id': '1', 'source': 'mix', 'discovery': True})
        self.post({'type': 'play', 'track_id': '2', 'source': 'playlist', 'listened_ms': 5000, 'duration_ms': 30000})
        self.post({'type': 'play', 'track_id': '3', 'source': 'playlist', 'listened_ms': 40000, 'duration_ms': 200000})  # neutral
        reply = self.post({'type': 'reject', 'track_id': '4', 'source': 'artist', 'discovery': False}).get_json()
        arms = reply['profile']['summary']['bandit']
        self.assertEqual({a: (v['kept'], v['dropped']) for a, v in arms.items()},
                         {'playlist': (0, 1), 'mix': (1, 0), 'artist': (0, 1), 'discovery': (1, 0)})
        self.assertGreater(arms['mix']['lift'], 1)
        # The live session got the same state: /recommendations now samples the strategies.
        self.assertIsNotNone(self.client.get('/recommendations?q=temps', base_url=ORIGIN).get_json()['bandit'])
        reset = self.client.post('/profile/reset', base_url=ORIGIN, headers={'Origin': ORIGIN, 'X-CSRF-Token': self.csrf})
        self.assertEqual(reset.get_json()['summary']['bandit']['mix']['kept'], 0)
        self.assertIsNone(self.client.get('/recommendations?q=temps', base_url=ORIGIN).get_json()['bandit'])


if __name__ == '__main__':
    unittest.main()
