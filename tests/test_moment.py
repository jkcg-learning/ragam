import unittest

from recommend import recommend
from tests.test_voice import FakeCatalog


class MomentTests(unittest.TestCase):
    """The listener's time of day nudges the picks without replacing what they asked for."""

    def setUp(self):
        self.catalog = FakeCatalog()
        self.catalog.playlists['late night'] = [{'id': 4, 'title': 'Late Night Drive'}]

    def themes_of(self, result):
        return {theme['theme'] for track in result['tracks'] for theme in track['reason']['themes']}

    def test_late_night_adds_a_soft_extra_search(self):
        result = recommend(self.catalog, ['temps qui passe'], moment='late_night', limit=10)
        self.assertIn(('search', 'late night'), self.catalog.calls)
        self.assertIn('late night', self.themes_of(result))
        # The listener's own theme still ranks first.
        self.assertIn('temps qui passe', {t['theme'] for t in result['tracks'][0]['reason']['themes']})

    def test_unknown_or_missing_moment_changes_nothing(self):
        for moment in (None, 'teatime', ''):
            self.catalog.calls.clear()
            recommend(self.catalog, ['temps qui passe'], moment=moment, limit=10)
            self.assertNotIn(('search', 'late night'), self.catalog.calls, moment)

    def test_moment_alone_never_counts_as_a_request(self):
        with self.assertRaises(ValueError):
            recommend(self.catalog, [], moment='late_night')



class MomentCapTests(unittest.TestCase):
    def test_moment_only_picks_stay_a_minority(self):
        catalog = FakeCatalog()
        t = lambda i, artist: {'id': i, 'title': f'N{i}', 'readable': True, 'preview': f'https://x/{i}.mp3',
                               'artist': {'id': artist, 'name': f'A{artist}'}, 'album': {'id': 1003}}
        catalog.playlists['late night'] = [{'id': 50, 'title': 'Late Night'}, {'id': 51, 'title': 'After Midnight'}]
        catalog.tracks[50] = [t(500 + i, 500 + i) for i in range(6)]
        catalog.tracks[51] = [t(500 + i, 500 + i) for i in range(6)]  # in 2 playlists: would outrank weak themes
        catalog.tracks[4] = [t(400 + i, 400 + i) for i in range(6)]  # the listener's theme has enough songs
        result = recommend(catalog, ['calme'], moment='late_night', limit=6)
        only_moment = [x for x in result['tracks'] if {h['theme'] for h in x['reason']['themes']} == {'late night'}]
        self.assertEqual(len(result['tracks']), 6)
        self.assertLessEqual(len(only_moment), 2)

    def test_short_themes_are_filled_up_not_cut(self):
        catalog = FakeCatalog()  # 'calme' has a single song
        t = lambda i: {'id': i, 'title': f'N{i}', 'readable': True, 'preview': f'https://x/{i}.mp3',
                       'artist': {'id': i, 'name': f'A{i}'}, 'album': {'id': 1003}}
        catalog.playlists['late night'] = [{'id': 50, 'title': 'Late Night'}]
        catalog.tracks[50] = [t(500 + i) for i in range(6)]
        result = recommend(catalog, ['calme'], moment='late_night', limit=6)
        self.assertGreater(len(result['tracks']), 3)  # more than the 1 theme song + 2 moment picks



class SameGenreTests(unittest.TestCase):
    """"Same vibe / same genre": stay in the playing song's genre instead of pushing discovery."""

    def test_same_genre_ranks_the_seed_genre_first(self):
        # Seed: Pink Floyd "Time" (Rock). Theme tracks: T10 Chanson, T11 Rock, T12 Jazz. Similar artist: Floyd-ish (Rock).
        class Catalog(FakeCatalog):
            def related_artists(self, artist_id, limit=10):
                return [{'id': 870, 'name': 'Floyd-ish'}]

            def artist_top(self, artist_id, limit=5):
                if str(artist_id) == '870':
                    return [{'id': 87, 'title': 'Echoes-ish', 'readable': True, 'preview': 'https://x/87.mp3',
                             'artist': {'id': 870, 'name': 'Floyd-ish'}, 'album': {'id': 1001}}]
                return super().artist_top(artist_id, limit)

        normal = recommend(Catalog(), ['temps qui passe'], seed_track_id='500', discover=True, limit=3)
        same = recommend(Catalog(), ['temps qui passe'], seed_track_id='500', discover=True, same_genre=True, limit=3)
        self.assertNotEqual(normal['tracks'][0]['genres'], ['Rock'])  # discovery prefers a different genre
        self.assertTrue(all(t['genres'] == ['Rock'] for t in same['tracks'][:2]), same['tracks'])
        self.assertIn('Rock', same['themes'])  # the seed's genre is searched too
        sounds = [t for t in same['tracks'] if t['reason'].get('sounds_like')]
        self.assertEqual([(t['artist']['name'], t['reason']['sounds_like']) for t in sounds], [('Floyd-ish', 'Pink Floyd')])


if __name__ == '__main__':
    unittest.main()
