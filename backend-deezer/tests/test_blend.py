import unittest

from blend import blend, clean_people


class FakeCatalog:
    """Playlist 1 mixes Khruangbin's side (Kh One) and Radiohead's side (Rh One) and also has Bridge Band.
    Playlist 2 has only Khruangbin's side. Abba shares no playlist with anyone."""
    ARTISTS = {'Khruangbin': 1, 'Radiohead': 2, 'Abba': 3}
    RELATED = {1: [10, 11], 2: [20, 21], 3: [30, 31]}
    NAMES = {1: 'Khruangbin', 2: 'Radiohead', 3: 'Abba', 10: 'Kh One', 11: 'Kh Two', 20: 'Rh One', 21: 'Rh Two',
             30: 'Ab One', 31: 'Ab Two', 99: 'Bridge Band', 77: 'Only Kh Fans'}
    PLAYLISTS = {'Khruangbin': [{'id': 1, 'title': 'Late Grooves'}, {'id': 2, 'title': 'Khruangbin & co'}],
                 'Radiohead': [{'id': 1, 'title': 'Late Grooves'}]}
    PLAYLIST_TRACKS = {1: [10, 20, 99, 1], 2: [10, 11, 77]}

    def track(self, aid):
        return {'id': aid * 100, 'title': f'Song of {self.NAMES[aid]}', 'preview': f'https://x/{aid}.mp3', 'readable': True,
                'artist': {'id': aid, 'name': self.NAMES[aid]}, 'album': {'id': 1, 'cover_medium': None}}

    def search_artists(self, q, limit=5):
        aid = self.ARTISTS.get(q)
        return [{'id': aid, 'name': q, 'nb_fan': 1000}] if aid else []

    def related_artists(self, artist_id, limit=10):
        return [{'id': a, 'name': self.NAMES[a]} for a in self.RELATED[int(artist_id)]]

    def artist_top(self, artist_id, limit=5):
        return [self.track(int(artist_id))]

    def search_playlists(self, q, limit=5):
        return self.PLAYLISTS.get(q, [])

    def playlist_tracks(self, pid, limit=100):
        return [self.track(a) for a in self.PLAYLIST_TRACKS[int(pid)]]


class BlendTests(unittest.TestCase):
    def test_playlist_that_mixes_both_sides_gives_the_bridge(self):
        result = blend(FakeCatalog(), [{'name': 'Maya', 'artists': ['Khruangbin']}, {'name': None, 'artists': ['Radiohead']}])
        bridges = [t for t in result['tracks'] if t['reason']['blend']['mode'] == 'bridge']
        self.assertIn('Bridge Band', [t['artist']['name'] for t in bridges])
        bridge = next(t for t in bridges if t['artist']['name'] == 'Bridge Band')['reason']['blend']
        self.assertEqual(bridge['between'], ['Khruangbin', 'Radiohead'])
        self.assertEqual(bridge['playlists'], [{'title': 'Late Grooves'}])
        # A playlist with only one side never makes a bridge.
        self.assertNotIn('Only Kh Fans', [t['artist']['name'] for t in bridges])

    def test_named_artists_are_never_picked(self):
        result = blend(FakeCatalog(), [{'artists': ['Khruangbin']}, {'artists': ['Radiohead']}])
        self.assertFalse({t['artist']['name'] for t in result['tracks']} & {'Khruangbin', 'Radiohead'})

    def test_far_apart_tastes_alternate_between_people(self):
        result = blend(FakeCatalog(), [{'name': 'Maya', 'artists': ['Khruangbin']}, {'name': 'Sam', 'artists': ['Abba']}], limit=4)
        self.assertEqual(result['mode'], 'each')
        self.assertEqual([t['reason']['blend']['person'] for t in result['tracks']], ['Maya', 'Sam', 'Maya', 'Sam'])

    def test_one_person_is_not_a_blend(self):
        with self.assertRaises(ValueError):
            blend(FakeCatalog(), [{'name': 'Maya', 'artists': ['Khruangbin']}])
        with self.assertRaises(ValueError):
            blend(FakeCatalog(), [{'name': 'Maya', 'artists': ['Khruangbin']}, {'name': 'Sam', 'artists': ['Unknown Band']}])

    def test_excluded_tracks_are_skipped(self):
        result = blend(FakeCatalog(), [{'artists': ['Khruangbin']}, {'artists': ['Radiohead']}], exclude=['9900'])
        self.assertNotIn('9900', {t['id'] for t in result['tracks']})

    def test_clean_people(self):
        self.assertEqual(clean_people([{'name': '  Maya ', 'artists': ['A', 'a', ' B ']}, 'x', {'artists': []}]),
                         [{'name': 'Maya', 'artists': ['A', 'B']}])



class SharedTasteTests(unittest.TestCase):
    def test_a_shared_favourite_is_common_ground(self):
        result = blend(FakeCatalog(), [{'name': 'Maya', 'artists': ['Radiohead']}, {'name': None, 'artists': ['Radiohead']}])
        self.assertEqual(result['mode'], 'bridge')
        first = result['tracks'][0]['reason']['blend']
        self.assertEqual((first['mode'], first['between'], first['playlist_count']), ('bridge', ['Radiohead'], 0))
        self.assertNotIn('Radiohead', {t['artist']['name'] for t in result['tracks']})


if __name__ == '__main__':
    unittest.main()
