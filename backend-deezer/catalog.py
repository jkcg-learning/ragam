"""Read-only client for the Deezer Simple API (api.deezer.com).

Only fixed GET routes on one host, no redirects, bounded reads, a timeout and
a small in-memory cache. Every track ID we show comes from these responses.
"""
import json
import threading
from collections import deque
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
    # Deezer allows about 50 requests per 5 seconds; stay under it.
    RATE_LIMIT, RATE_WINDOW, QUOTA_CODE = 40, 5.0, 4

    def __init__(self, fetch=http_get, now=time.time, clock=time.monotonic, sleep=time.sleep):
        self._fetch, self._now, self._clock, self._sleep = fetch, now, clock, sleep
        self._cache, self._lock = {}, threading.Lock()
        self._sent, self._rate_lock = deque(), threading.Lock()

    def _throttle(self):
        while True:
            with self._rate_lock:
                now = self._clock()
                while self._sent and now - self._sent[0] >= self.RATE_WINDOW:
                    self._sent.popleft()
                if len(self._sent) < self.RATE_LIMIT:
                    self._sent.append(now)
                    return
                wait = self.RATE_WINDOW - (now - self._sent[0])
            self._sleep(max(wait, 0.05))

    def _load(self, url):
        self._throttle()
        try:
            return json.loads(self._fetch(url))
        except CatalogError:
            raise
        except Exception:
            raise CatalogError('invalid_response') from None

    def _get(self, path):
        url = API + path
        with self._lock:
            hit = self._cache.get(url)
            if hit and hit[0] > self._now():
                return hit[1]
        data = self._load(url)
        # The Simple API reports errors (including quota) with HTTP 200.
        if isinstance(data, dict) and (data.get('error') or {}).get('code') == self.QUOTA_CODE:
            self._sleep(self.RATE_WINDOW)
            data = self._load(url)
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

    def artist(self, artist_id):
        return self._get(f'/artist/{self._id(artist_id)}')

    def album_genres(self, album_id):
        genres = self.album(album_id).get('genres', {}).get('data', [])
        return [g['name'] for g in genres if isinstance(g, dict) and isinstance(g.get('name'), str)]

    def search_artists(self, query, limit=5):
        return self._get(f'/search/artist?q={quote(query)}&limit={int(limit)}').get('data', [])

    def artist_top(self, artist_id, limit=5):
        return self._get(f'/artist/{self._id(artist_id)}/top?limit={int(limit)}').get('data', [])

    def related_artists(self, artist_id, limit=10):
        return self._get(f'/artist/{self._id(artist_id)}/related?limit={int(limit)}').get('data', [])
