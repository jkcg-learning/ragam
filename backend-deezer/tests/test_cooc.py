import tempfile
import unittest
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from app import create_app
from catalog import CatalogError
from cooc import CoocIndex, build, norm_artist, norm_title
from recommend import recommend

ORIGIN = 'http://localhost:3000'

# Tiny dataset: 'time' (Pink Floyd) sits in 3 playlists with 'money', in 2 with 'brel', in 1 with 'noise'.
PLAYLISTS = [
    ['time', 'money', 'brel'],
    ['time', 'money', 'brel', 'noise'],
    ['time', 'money'],
    ['money', 'other'],
]
NAMES = {'time': ('Time', 'Pink Floyd'), 'money': ('Money', 'Pink Floyd'), 'brel': ('La bohème', 'Charles Aznavour'),
         'noise': ('Noise', 'Unknown Band'), 'other': ('Other', 'Someone')}


def make_dataset(root):
    (root / 'playlists/train').mkdir(parents=True)
    (root / 'tracks').mkdir()
    pq.write_table(pa.table({'playlist_id': [f'p{i}' for i in range(len(PLAYLISTS))], 'title': ['x'] * len(PLAYLISTS),
                             'tracks': PLAYLISTS}), root / 'playlists/train/playlists_train-part-0001.parquet')
    pq.write_table(pa.table({'playlist_id': ['c'], 'title': ['control'], 'tracks': [['noise', 'other']]}),
                   root / 'playlists/train/playlists_train-controls-v1.parquet')
    ids = list(NAMES)
    pq.write_table(pa.table({'song_id': ids, 'song_title': [NAMES[i][0] for i in ids],
                             'artist_name': [NAMES[i][1] for i in ids]}), root / 'tracks/tracks_metadata-part-0001.parquet')


class CatalogStub:
    """Deezer search: finds Money and La bohème; Noise is not in the catalogue."""
    def __init__(self):
        self.searches = []

    def track(self, track_id):
        if str(track_id) == '500':
            return {'id': 500, 'title': 'Time (2011 Remaster)', 'artist': {'id': 860, 'name': 'Pink Floyd'}, 'album': {'id': 1}}
        raise CatalogError('not_found')

    def album_genres(self, album_id):
        return {1: ['Rock'], 2: ['Chanson'], 3: ['Rock']}.get(int(album_id), [])

    def search_tracks(self, query, limit=10):
        self.searches.append(query)
        catalogue = {
            'Pink Floyd Money': [{'id': 31, 'title': 'Money - 2011 Remaster', 'readable': True, 'artist': {'id': 860, 'name': 'Pink Floyd'}, 'album': {'id': 3}}],
            'Charles Aznavour La bohème': [{'id': 41, 'title': 'La Bohème', 'readable': True, 'artist': {'id': 77, 'name': 'Charles Aznavour'}, 'album': {'id': 2}},
                                           {'id': 42, 'title': 'La bohème (live)', 'readable': True, 'artist': {'id': 78, 'name': 'A cover band'}, 'album': {'id': 2}}],
        }
        return catalogue.get(query, [{'id': 99, 'title': 'Something else', 'readable': True, 'artist': {'id': 9, 'name': 'Nobody'}, 'album': {'id': 2}}])

    def search_playlists(self, q, limit=5):
        return [{'id': 7, 'title': 'Le temps passe'}] if q == 'temps' else []

    def playlist_tracks(self, playlist_id, limit=100):
        return [{'id': 41, 'title': 'La Bohème', 'readable': True, 'artist': {'id': 77, 'name': 'Charles Aznavour'}, 'album': {'id': 2}}]


class CoocTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        make_dataset(self.root / 'dataset')
        meta = build(self.root / 'dataset', self.root / 'cooc')
        self.assertEqual((meta['playlists'], meta['tracks']), (4, 5))  # control playlist skipped
        self.index = CoocIndex.open(self.root / 'cooc')
        self.addCleanup(self.index.close)  # runs before the temp dir is removed (cleanups are LIFO)

    def test_names_normalise_versions_and_featurings(self):
        self.assertEqual(norm_title('Time (2011 Remaster)'), 'time')
        self.assertEqual(norm_title('Money - 2011 Remaster'), 'money')
        self.assertEqual(norm_artist('Mark Ronson feat. Bruno Mars'), 'mark ronson')
        self.assertEqual(norm_artist('Charles Aznavour'), norm_artist('CHARLES AZNAVOUR'))

    def test_neighbours_are_counted_from_playlists(self):
        self.assertIsNone(CoocIndex.open(self.root / 'missing'))
        time = self.index.find('Time - Remastered', 'Pink Floyd')
        self.assertIsNotNone(time)
        near, total = self.index.neighbors(time)
        self.assertEqual(total, 3)
        self.assertEqual([(self.index.name(t), c) for t, c in near],
                         [(('Money', 'Pink Floyd'), 3), (('La bohème', 'Charles Aznavour'), 2), (('Noise', 'Unknown Band'), 1)])
        self.assertIsNone(self.index.find('Time', 'Someone Else'))

    def provider(self, seed):
        track = self.index.find(seed['title'], seed['artist']['name'])
        near, total = self.index.neighbors(track)
        return {'source': 'dataset', 'with': seed['title'], 'total': total,
                'tracks': [{'title': self.index.name(t)[0], 'artist': self.index.name(t)[1], 'id': None, 'count': c} for t, c in near]}

    def test_recommend_adds_matched_neighbours_with_a_verifiable_reason(self):
        catalog = CatalogStub()
        out = recommend(catalog, [], seed_track_id='500', neighbors=self.provider, discover=False)
        ids = [t['id'] for t in out['tracks']]
        self.assertEqual(ids, ['31', '41'])  # Noise is not on Deezer: dropped, never shown
        self.assertNotIn('42', ids)  # a same-title cover by another artist is not a match
        money = out['tracks'][0]
        self.assertEqual(money['reason']['goes_with'], {'source': 'dataset', 'with': 'Time (2011 Remaster)', 'count': 3, 'total': 3, 'weight': 1.0})
        self.assertIn('souvent dans les mêmes playlists que « Time (2011 Remaster) » (3 des 3 playlists du dataset', money['reason']['text'])
        self.assertEqual(out['goes_with'], {'source': 'dataset', 'with': 'Time (2011 Remaster)', 'total': 3, 'proposed': 3, 'matched': 2})

    def test_discover_skips_the_seed_artist_before_spending_searches(self):
        catalog = CatalogStub()
        out = recommend(catalog, ['temps'], seed_track_id='500', neighbors=self.provider, discover=True)
        self.assertNotIn('Pink Floyd Money', catalog.searches)
        bohème = next(t for t in out['tracks'] if t['id'] == '41')
        self.assertTrue(bohème['discovery'])
        self.assertIn('Le temps passe', bohème['reason']['text'])  # theme and neighbour reasons combine
        self.assertIsNotNone(bohème['reason']['goes_with'])

    def test_a_broken_or_empty_source_never_breaks_recommendations(self):
        def broken(seed):
            raise RuntimeError('boom')
        out = recommend(CatalogStub(), ['temps'], seed_track_id='500', neighbors=broken)
        self.assertIn('neighbors_failed', out['warnings'])
        self.assertEqual([t['id'] for t in out['tracks']], ['41'])
        out = recommend(CatalogStub(), ['temps'], seed_track_id='500', neighbors=lambda seed: None)
        self.assertIn('neighbors_unavailable', out['warnings'])
        with self.assertRaises(ValueError):
            recommend(CatalogStub(), [], neighbors=self.provider)  # no theme and no seed

    def test_routes_use_the_index_and_report_it(self):
        client = create_app({'DEEZER_CLIENT_ID': 'c'}, catalog=CatalogStub(), cooc_index=self.index,
                            transcribe=lambda s, lang: ('', []), speak=lambda t: b'').test_client()
        self.assertEqual(client.get('/api/session', base_url=ORIGIN).get_json()['goesWith'], 'dataset')
        data = client.get('/recommendations?seed=500&discover=0', base_url=ORIGIN).get_json()
        self.assertEqual([t['id'] for t in data['tracks']], ['31', '41'])
        plain = create_app({'DEEZER_CLIENT_ID': 'c'}, catalog=CatalogStub(),
                           transcribe=lambda s, lang: ('', []), speak=lambda t: b'').test_client()
        self.assertIsNone(plain.get('/api/session', base_url=ORIGIN).get_json()['goesWith'])
        self.assertEqual(plain.get('/recommendations?seed=500', base_url=ORIGIN).status_code, 400)  # nothing to search

    def test_seed_fallback_uses_catalogue_genre_without_index(self):
        catalog = CatalogStub()
        catalog.search_playlists = lambda query, limit: [{'id': 7, 'title': 'Rock playlist'}] if query == 'Rock' else []
        client = create_app({}, catalog=catalog).test_client()
        response = client.get('/recommendations?seed=500&from_seed=1', base_url=ORIGIN)
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data['themes'], ['Rock'])
        self.assertEqual([track['id'] for track in data['tracks']], ['41'])
        self.assertEqual(data['tracks'][0]['reason']['themes'][0]['playlists'][0]['id'], '7')


if __name__ == '__main__':
    unittest.main()
