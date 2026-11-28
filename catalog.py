"""Read-only client for the Deezer Simple API (api.deezer.com).

Only fixed GET routes on one host, no redirects, bounded reads, a timeout and
a small in-memory cache. Every track ID we show comes from these responses.
"""
import json
import threading
import time
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

API = 'https://api.deezer.com'
MAX_BYTES = 2 * 1024 * 1024
CACHE_TTL = 600


class CatalogError(Exception):
    pass


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def http_get(url):
    if not url.startswith(API + '/'):
        raise CatalogError('forbidden_host')
    req = Request(url, headers={'Accept': 'application/json'})
    try:
        with build_opener(_NoRedirect()).open(req, timeout=10) as response:
            raw = response.read(MAX_BYTES + 1)
    except Exception:
        raise CatalogError('upstream_failed') from None
    if len(raw) > MAX_BYTES:
        raise CatalogError('response_too_large')
    return raw


class Catalog:
    def __init__(self, fetch=http_get, now=time.time):
        self._fetch, self._now = fetch, now
        self._cache, self._lock = {}, threading.Lock()

    def _get(self, path):
        url = API + path
        with self._lock:
            hit = self._cache.get(url)
            if hit and hit[0] > self._now():
                return hit[1]
        try:
            data = json.loads(self._fetch(url))
        except CatalogError:
            raise
        except Exception:
            raise CatalogError('invalid_response') from None
        # The Simple API reports errors (including quota) with HTTP 200.
        if not isinstance(data, dict) or 'error' in data:
            raise CatalogError('upstream_error')
        with self._lock:
            if len(self._cache) > 5000:
                self._cache.clear()
            self._cache[url] = (self._now() + CACHE_TTL, data)
        return data

    @staticmethod
    def _id(value):
        if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).isdigit():
            raise CatalogError('invalid_id')
        return str(int(value))

    def search_tracks(self, query, limit=10):
        return self._get(f'/search/track?q={quote(query)}&limit={int(limit)}').get('data', [])

    def search_playlists(self, query, limit=5):
        return self._get(f'/search/playlist?q={quote(query)}&limit={int(limit)}').get('data', [])

    def playlist_tracks(self, playlist_id, limit=100):
        return self._get(f'/playlist/{self._id(playlist_id)}/tracks?limit={int(limit)}').get('data', [])

    def track(self, track_id):
        return self._get(f'/track/{self._id(track_id)}')

    def album(self, album_id):
        return self._get(f'/album/{self._id(album_id)}')

    def album_genres(self, album_id):
        genres = self.album(album_id).get('genres', {}).get('data', [])
        return [g['name'] for g in genres if isinstance(g, dict) and isinstance(g.get('name'), str)]

    def related_artists(self, artist_id, limit=10):
        return self._get(f'/artist/{self._id(artist_id)}/related?limit={int(limit)}').get('data', [])
