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


if __name__ == '__main__':
    unittest.main()
