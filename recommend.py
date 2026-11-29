"""Theme-driven recommendations grounded in Deezer catalogue data.

Themes (from the conversation, or a keyword fallback) become public playlist
searches. A track scores higher when it appears in more playlists for more
themes. Every reason we return points at the playlists that produced it.

Session profile contract (filled by /feedback and /chat):
    profile = {
        'track_scores': {'<track id>': float},   # e.g. +1 long listen, -1 quick skip
        'artist_scores': {'<artist id>': float},
        'exclude': ['<track id>', ...],          # already played or rejected
    }
"""
import math
import re
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

from catalog import CatalogError
from cooc import norm_artist as _norm_artist, norm_title as _norm_title

MOOD_QUERIES = {'calme': 'calme', 'énergique': 'énergie'}
# The listener's local time of day, as a soft extra playlist search (never replaces their themes).
MOMENT_QUERIES = {'morning': 'morning', 'afternoon': 'afternoon', 'evening': 'evening', 'late_night': 'late night'}
MOMENT_WEIGHT = 0.4
SIMILAR_ARTISTS = 8       # "same vibe": the playing artist's closest similar artists on Deezer
SAME_GENRE_WEIGHT = 0.4   # the playing song's genre as a soft extra search in "same vibe" mode
SOUNDS_LIKE_WEIGHT = 1.2  # a top similar artist weighs about like a strong theme match
MAX_THEMES = 5
MAX_THEME_LEN = 60
STOPWORDS = set('''
a à ai au aux avec ce ces cette comme dans de des du elle en est et être eu il ils je j la le les leur lui ma mais me
mes moi mon ne nous on ou où par pas pour qu que qui sa se ses son sur ta te tes toi ton tu un une vos votre vous y
ça c d l m n s t quelque quelques chose choses envie veux voudrais aimerais écouter écoute musique morceau morceaux
chanson chansons truc bien très plus moins peu fait faire mettre mets met peux peut alors donc aussi
i me my you your the a an and or of to in on for with is are be it this that some something want would like listen
music song songs track tracks play please just really
'''.split())


def _norm(name):
    name = unicodedata.normalize('NFKD', str(name).casefold())
    return ''.join(ch for ch in name if ch.isalnum())


def best_artist(name, results, min_similarity=0.6):
    """Pick the catalogue artist a (possibly misheard) name most likely means.

    Similarity of the spelling counts most; popularity breaks near-ties, so
    'Stromay' resolves to Stromae (3.5 M fans) rather than a 3-fan 'Stromay'.
    """
    target, best, best_score = _norm(name), None, 0.0
    for artist in results:
        if not isinstance(artist, dict) or 'id' not in artist or not artist.get('name'):
            continue
        similarity = SequenceMatcher(None, target, _norm(artist['name'])).ratio()
        if similarity < min_similarity:
            continue
        fans = artist.get('nb_fan') if isinstance(artist.get('nb_fan'), int) else 0
        score = 0.75 * similarity + 0.25 * min(1.0, math.log10(fans + 1) / 7)
        if score > best_score:
            best, best_score = artist, score
    return best


def clean_themes(themes):
    seen, out = set(), []
    for theme in themes or []:
        if not isinstance(theme, str):
            continue
        theme = ' '.join(theme.split())[:MAX_THEME_LEN]
        if theme and theme.lower() not in seen:
            seen.add(theme.lower())
            out.append(theme)
    return out[:MAX_THEMES]


def broader_queries(theme):
    """Shorter playlist searches for a theme that found nothing: playlist titles are short and
    generic ("Nostalgia", "Slow songs"), the listener's phrase usually is not."""
    words = [w for w in re.findall(r"[\wÀ-ÿ'-]+", theme.lower()) if len(w) > 2 and w not in STOPWORDS]
    out = []
    for query in (' '.join(words[:2]), ' '.join(words[-2:]), words[0] if words else ''):
        if query and query != theme.lower() and query not in out:
            out.append(query)
    return out[:2]


def themes_from_text(text):
    """Keyword fallback until /chat extracts real themes with the LLM."""
    # Apostrophes split French elisions (j'aimerais -> j, aimerais).
    words = [w for w in re.findall(r"[\wÀ-ÿ-]+", (text or '').lower())
             if len(w) > 2 and w.strip('-') not in STOPWORDS]
    words = list(dict.fromkeys(words))
    if not words:
        return []
    return clean_themes([' '.join(words[:3])] + words[:2])


def _track_view(track):
    artist, album = track.get('artist') or {}, track.get('album') or {}
    return {
        'id': str(track['id']), 'title': track.get('title', ''), 'duration': track.get('duration'),
        'preview': track.get('preview') or None, 'link': track.get('link'),
        'artist': {'id': str(artist.get('id', '')), 'name': artist.get('name', '')},
        'album': {'id': str(album.get('id', '')), 'title': album.get('title', ''),
                  'cover': album.get('cover_medium') or album.get('cover')},
    }


def _neighbor_text(near):
    if near['source'] == 'dataset':
        return (f'souvent dans les mêmes playlists que « {near["with"]} » '
                f'({near["count"]} des {near["total"]} playlists du dataset qui le contiennent)')
    return f'dans le mix Deezer de « {near["with"]} »'


def _reason_text(view, hits, discovery, seed_genres, suggested=None, near=None):
    parts = [_neighbor_text(near)] if near else []
    if suggested:
        said = '' if _norm(suggested['said']) == _norm(suggested['name']) else f'« {suggested["said"]} », '
        parts.append(f'artiste évoqué dans la conversation ({said}retrouvé comme {suggested["name"]} dans le catalogue Deezer)')
    for theme, playlists in hits.items():
        names = list(dict.fromkeys(p['title'].strip() for p in playlists))
        titles = ', '.join(f'« {n} »' for n in names[:3]) + (f' et {len(names) - 3} autre(s)' if len(names) > 3 else '')
        count = f'{len(playlists)} playlists' if len(playlists) > 1 else '1 playlist'
        parts.append(f'thème « {theme} » : présent dans {count} ({titles})')
    text = 'Choisi car ' + ' ; '.join(parts)
    if discovery and view['genres']:
        text += f'. Genre {", ".join(view["genres"])}, différent de {", ".join(seed_genres)}'
    return text + '.'


NEIGHBOR_WEIGHT = 1.0   # a top neighbour weighs like a track found in every playlist of one theme
MAX_NEIGHBORS = 8       # neighbours matched to Deezer per request (each costs one search call)


def recommend(catalog, themes, *, seed_track_id=None, mood=None, discover=False, profile=None,
              limit=10, playlists_per_theme=4, workers=8, artists=None, neighbors=None, seed_fallback=False,
              moment=None, same_genre=False):
    """artists: names proposed by the LLM. Only those the catalogue returns are used.

    neighbors: optional callable(seed_view) -> {'source': 'dataset' | 'trackmix', 'with': seed title,
    'total': playlists holding the seed or None, 'tracks': [{'title', 'artist', 'id' (Deezer id or None),
    'count' or None}]}, most related first. It adds "tracks that go with the track playing", the signal
    that scored best offline (docs/RECOMMENDATION_EVAL.md). Tracks without a Deezer id are matched by
    search on title + artist; unmatched ones are dropped, never shown."""
    themes = clean_themes(themes)
    artists = [a.replace('"', '') for a in clean_themes(artists)]
    profile = profile or {}
    weights = {t: 1.0 for t in themes}
    if mood in MOOD_QUERIES and MOOD_QUERIES[mood].lower() not in {t.lower() for t in themes}:
        weights[MOOD_QUERIES[mood]] = 0.5
    if not weights and not artists and not (seed_track_id is not None and (neighbors or seed_fallback)):
        raise ValueError('no_themes')

    warnings, seed, seed_genres = [], None, []
    excluded = {str(x) for x in profile.get('exclude', [])}
    if seed_track_id is not None:
        excluded.add(str(seed_track_id))
        try:
            seed = _track_view(catalog.track(seed_track_id))
        except CatalogError:
            warnings.append('seed_unavailable')
        if seed:
            try:
                seed_genres = catalog.album_genres(seed['album']['id']) if seed['album']['id'] else []
            except CatalogError:
                warnings.append('seed_genre_unavailable')
            seed['genres'] = seed_genres

    if seed_fallback and not weights and not artists and seed:
        # A first listen has no conversation themes yet. Use the catalogue's
        # genre (or artist) as the playlist query and keep the normal ranking.
        weights.update(dict.fromkeys(clean_themes(seed_genres[:2] or [seed['artist']['name']]), 1.0))
    # "Same vibe / same genre": search the playing song's own genres, keep its artist, no discovery push.
    soft_themes = set()
    if same_genre and seed_genres:
        # A soft signal only: genre labels are coarse (Coldplay and AC/DC are both "Rock"); the playing
        # artist's similar artists ("sounds like") lead, see below.
        for genre in clean_themes(seed_genres[:2]):
            if genre not in weights:
                weights[genre] = SAME_GENRE_WEIGHT
                soft_themes.add(genre)
        discover = False
    moment_theme = None
    # An explicit "same vibe" request overrides the time of day.
    if (moment in MOMENT_QUERIES and weights and not same_genre
            and MOMENT_QUERIES[moment] not in {t.lower() for t in weights}):
        moment_theme = MOMENT_QUERIES[moment]
        weights[moment_theme] = MOMENT_WEIGHT
    # Picks found only through the time of day stay a minority: the listener's themes come first.
    moment_cap = 1 if same_genre else max(1, limit // 3)  # "same vibe": at most one genre-only pick

    if moment_theme:
        soft_themes.add(moment_theme)

    def moment_only(hits, suggested=None, near=None, sounds_like=None):
        """Found only through a soft signal (time of day, or the genre in "same vibe" mode): capped."""
        return bool(hits) and set(hits) <= soft_themes and not suggested and not near and not sounds_like

    with ThreadPoolExecutor(max_workers=workers) as pool:
        def playlists_for(theme):
            try:
                return theme, catalog.search_playlists(theme, playlists_per_theme)
            except CatalogError:
                warnings.append(f'search_failed:{theme}')
                return theme, []

        found = dict(pool.map(playlists_for, weights))
        # A theme with no playlist gets broader searches, kept under the listener's theme so the
        # reason stays honest (it shows the playlist titles that matched).
        broader = {q: theme for theme, playlists in found.items() if not playlists
                   for q in broader_queries(theme) if q not in {t.lower() for t in found}}
        for query, playlists in pool.map(playlists_for, list(broader)):
            if playlists:
                found[broader[query]] = found[broader[query]] + playlists
        # Still nothing at all: fall back to the playing song's genre (or artist), like a first listen.
        if seed_fallback and seed and not any(found.values()) and not artists:
            for theme, playlists in pool.map(playlists_for, clean_themes(seed_genres[:2] or [seed['artist']['name']])):
                found[theme] = playlists
                weights.setdefault(theme, 1.0)

        def tracks_for(item):
            theme, playlist = item
            try:
                return theme, playlist, catalog.playlist_tracks(playlist['id'])
            except CatalogError:
                return theme, playlist, []

        jobs = [(t, p) for t, ps in found.items() for p in ps if isinstance(p, dict) and 'id' in p]
        candidates = {}
        for theme, playlist, tracks in pool.map(tracks_for, jobs):
            ref = {'id': str(playlist['id']), 'title': str(playlist.get('title', ''))}
            for track in tracks:
                if not isinstance(track, dict) or 'id' not in track or track.get('readable') is False:
                    continue
                tid = str(track['id'])
                if tid in excluded:
                    continue
                entry = candidates.setdefault(tid, {'track': track, 'hits': {}})
                hits = entry['hits'].setdefault(theme, [])
                if ref['id'] not in {h['id'] for h in hits}:
                    hits.append(ref)

        def verify_artist(name):
            """Closest catalogue artist, then its first readable track not already excluded."""
            try:
                match = best_artist(name, catalog.search_artists(name, 5))
                tracks = catalog.artist_top(match['id'], 5) if match else []
            except CatalogError:
                return name, None, None
            track = next((t for t in tracks if isinstance(t, dict) and 'id' in t
                          and t.get('readable') is not False and str(t['id']) not in excluded), None)
            return name, match, track

        verified, suggested_by_artist = {}, {}
        for name, match, track in pool.map(verify_artist, artists):
            verified[name] = {'name': name, 'resolved': match['name'] if match else None,
                              'track_id': str(track['id']) if track else None}
            if track is None:
                warnings.append(f'artist_not_found:{name}')
                continue
            suggested_by_artist[str(match['id'])] = {'said': name, 'name': match['name']}
            if str(track['id']) not in excluded:
                candidates.setdefault(str(track['id']), {'track': track, 'hits': {}})
        for entry in candidates.values():
            artist_id = str((entry['track'].get('artist') or {}).get('id', ''))
            if artist_id in suggested_by_artist:
                entry['suggested'] = suggested_by_artist[artist_id]

        # Same vibe: the playing artist's closest similar artists on Deezer ("sounds like Coldplay").
        # Genre labels alone are too coarse (Coldplay and AC/DC are both "Rock").
        if same_genre and seed and seed['artist']['id']:
            try:
                similar = catalog.related_artists(seed['artist']['id'], SIMILAR_ARTISTS)
            except CatalogError:
                similar = []
                warnings.append('similar_artists_unavailable')
            similar = [a for a in similar if isinstance(a, dict) and 'id' in a][:SIMILAR_ARTISTS]

            def similar_top(item):
                rank, artist = item
                try:
                    tracks = catalog.artist_top(artist['id'], 3)
                except CatalogError:
                    return rank, artist, None
                return rank, artist, next((t for t in tracks if isinstance(t, dict) and 'id' in t and t.get('preview')
                                           and t.get('readable') is not False and str(t['id']) not in excluded), None)

            for rank, artist, track in pool.map(similar_top, list(enumerate(similar))):
                if track:
                    entry = candidates.setdefault(str(track['id']), {'track': track, 'hits': {}})
                    entry['sounds_like'] = {'artist': seed['artist']['name'], 'rank': rank,
                                            'weight': round(1 - rank / max(1, len(similar)), 3)}

        near_info = None
        if neighbors and seed:
            try:
                near = neighbors(seed)
            except Exception:  # A broken source must never break the recommendations.
                near = None
                warnings.append('neighbors_failed')
            if near is None:
                warnings.append('neighbors_unavailable')
            else:
                seed_artist = _norm_artist(seed['artist']['name'])
                proposed = [t for t in near['tracks'] if not (discover and _norm_artist(t['artist']) == seed_artist)]
                proposed = proposed[:MAX_NEIGHBORS]

                def to_deezer(item):
                    if item.get('id'):
                        return item, {'id': item['id'], 'title': item['title'], 'artist': {'name': item['artist']}}
                    try:
                        found = catalog.search_tracks(f'{item["artist"]} {item["title"]}', 5)
                    except CatalogError:
                        return item, None
                    want_t, want_a = _norm_title(item['title']), _norm_artist(item['artist'])
                    return item, next((t for t in found if isinstance(t, dict) and 'id' in t and t.get('readable') is not False
                                       and _norm_artist((t.get('artist') or {}).get('name')) == want_a
                                       and _norm_title(t.get('title')) == want_t), None)

                counts = [t.get('count') or 0 for t in proposed]
                top = max(counts) if any(counts) else 0
                resolved = 0
                for rank_, (item, track) in enumerate(pool.map(to_deezer, proposed)):
                    if track is None or str(track['id']) in excluded:
                        continue
                    resolved += 1
                    weight = (item['count'] / top) if top and item.get('count') else 1 - rank_ / max(1, len(proposed))
                    entry = candidates.setdefault(str(track['id']), {'track': track, 'hits': {}})
                    entry['near'] = {'source': near['source'], 'with': near['with'], 'count': item.get('count'),
                                     'total': near.get('total'), 'weight': round(weight, 3)}
                near_info = {'source': near['source'], 'with': near['with'], 'total': near.get('total'),
                             'proposed': len(proposed), 'matched': resolved}

        track_scores = profile.get('track_scores', {})
        artist_scores = profile.get('artist_scores', {})

        def base_score(entry):
            hits = entry['hits']
            score = sum(weights[t] * len(ps) / max(1, len(found[t])) for t, ps in hits.items())
            score += 0.25 * max(0, len([t for t in hits if weights[t] == 1.0]) - 1)
            artist_id = str((entry['track'].get('artist') or {}).get('id', ''))
            score += float(track_scores.get(str(entry['track']['id']), 0))
            score += 0.5 * float(artist_scores.get(artist_id, 0))
            score += NEIGHBOR_WEIGHT * (entry['near']['weight'] if entry.get('near') else 0)
            score += SOUNDS_LIKE_WEIGHT * (entry['sounds_like']['weight'] if entry.get('sounds_like') else 0)
            return score + (0.6 if entry.get('suggested') else 0)

        ranked, extra_moment = [], 0
        for entry in sorted(candidates.values(), key=base_score, reverse=True):
            if moment_only(entry['hits'], entry.get('suggested'), entry.get('near'), entry.get('sounds_like')):
                if extra_moment > moment_cap:  # keep a few spares in case the listener's themes run short
                    continue
                extra_moment += 1
            ranked.append(entry)
            if len(ranked) >= limit * 2:
                break

        def with_genres(entry):
            view = _track_view(entry['track'])
            try:
                view['genres'] = catalog.album_genres(view['album']['id']) if view['album']['id'] else []
            except CatalogError:
                view['genres'] = []
            return entry, view

        enriched = list(pool.map(with_genres, ranked))

    results, per_artist = [], {}
    for entry, view in enriched:
        discovery = bool(seed_genres and view['genres'] and not set(view['genres']) & set(seed_genres))
        if discover and seed and view['artist']['id'] == seed['artist']['id'] and not entry.get('suggested'):
            continue
        score = base_score(entry) + (0.3 if discover and discovery else 0)
        if same_genre and seed_genres and view['genres']:
            score += 0.5 if set(view['genres']) & set(seed_genres) else -1.0
        view.update(discovery=discovery, score=round(score, 3), reason={
            'text': _reason_text(view, entry['hits'], discovery, seed_genres, entry.get('suggested'), entry.get('near')),
            'themes': [{'theme': t, 'playlists': ps} for t, ps in entry['hits'].items()],
            'suggested_artist': (entry.get('suggested') or {}).get('name'),
            'suggested_as_heard': (entry.get('suggested') or {}).get('said'),
            'goes_with': entry.get('near'),
            'sounds_like': (entry.get('sounds_like') or {}).get('artist')})
        results.append(view)
    results.sort(key=lambda v: v['score'], reverse=True)

    picked, held, moment_picks = [], [], 0
    for view in results:
        artist = view['artist']['id']
        if per_artist.get(artist, 0) >= 2:
            continue
        only_moment = moment_only([t['theme'] for t in view['reason']['themes']],
                                  view['reason']['suggested_artist'], view['reason']['goes_with'],
                                  view['reason'].get('sounds_like'))
        if only_moment and moment_picks >= moment_cap:
            held.append(view)
            continue
        moment_picks += only_moment
        per_artist[artist] = per_artist.get(artist, 0) + 1
        picked.append(view)
        if len(picked) >= limit:
            break
    for view in held:  # the listener's themes ran short: fill up rather than return fewer picks
        if len(picked) >= limit:
            break
        artist = view['artist']['id']
        if per_artist.get(artist, 0) < 2:
            per_artist[artist] = per_artist.get(artist, 0) + 1
            picked.append(view)
    return {'themes': list(weights), 'seed': seed, 'tracks': picked, 'warnings': warnings,
            'artists': list(verified.values()), 'goes_with': near_info}
