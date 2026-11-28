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
import re
from concurrent.futures import ThreadPoolExecutor

from catalog import CatalogError

MOOD_QUERIES = {'calme': 'calme', 'énergique': 'énergie'}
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


def _reason_text(view, hits, discovery, seed_genres, suggested=None):
    parts = [f'artiste évoqué dans la conversation ({suggested}), retrouvé dans le catalogue Deezer'] if suggested else []
    for theme, playlists in hits.items():
        names = list(dict.fromkeys(p['title'].strip() for p in playlists))
        titles = ', '.join(f'« {n} »' for n in names[:3]) + (f' et {len(names) - 3} autre(s)' if len(names) > 3 else '')
        count = f'{len(playlists)} playlists' if len(playlists) > 1 else '1 playlist'
        parts.append(f'thème « {theme} » : présent dans {count} ({titles})')
    text = 'Choisi car ' + ' ; '.join(parts)
    if discovery and view['genres']:
        text += f'. Genre {", ".join(view["genres"])}, différent de {", ".join(seed_genres)}'
    return text + '.'


def recommend(catalog, themes, *, seed_track_id=None, mood=None, discover=False, profile=None,
              limit=10, playlists_per_theme=4, workers=8, artists=None):
    """artists: names proposed by the LLM. Only those the catalogue returns are used."""
    themes = clean_themes(themes)
    artists = [a.replace('"', '') for a in clean_themes(artists)]
    profile = profile or {}
    weights = {t: 1.0 for t in themes}
    if mood in MOOD_QUERIES and MOOD_QUERIES[mood].lower() not in {t.lower() for t in themes}:
        weights[MOOD_QUERIES[mood]] = 0.5
    if not weights and not artists:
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

    with ThreadPoolExecutor(max_workers=workers) as pool:
        def playlists_for(theme):
            try:
                return theme, catalog.search_playlists(theme, playlists_per_theme)
            except CatalogError:
                warnings.append(f'search_failed:{theme}')
                return theme, []

        found = dict(pool.map(playlists_for, weights))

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
            """Exact artist name in the catalogue, then that artist's most played readable track."""
            try:
                match = next((a for a in catalog.search_artists(name, 5)
                              if isinstance(a, dict) and 'id' in a and str(a.get('name', '')).casefold() == name.casefold()), None)
                tracks = catalog.artist_top(match['id'], 5) if match else []
            except CatalogError:
                return name, None
            for track in tracks:
                if isinstance(track, dict) and 'id' in track and track.get('readable') is not False:
                    return name, track
            return name, None

        verified = {}
        for name, track in pool.map(verify_artist, artists):
            verified[name] = str(track['id']) if track else None
            if track is None:
                warnings.append(f'artist_not_found:{name}')
            elif str(track['id']) not in excluded:
                candidates.setdefault(str(track['id']), {'track': track, 'hits': {}})
        names = {n.casefold(): n for n, tid in verified.items() if tid}
        for entry in candidates.values():
            artist_name = (entry['track'].get('artist') or {}).get('name', '').casefold()
            if artist_name in names:
                entry['suggested'] = (entry['track'].get('artist') or {}).get('name')

        track_scores = profile.get('track_scores', {})
        artist_scores = profile.get('artist_scores', {})

        def base_score(entry):
            hits = entry['hits']
            score = sum(weights[t] * len(ps) / max(1, len(found[t])) for t, ps in hits.items())
            score += 0.25 * max(0, len([t for t in hits if weights[t] == 1.0]) - 1)
            artist_id = str((entry['track'].get('artist') or {}).get('id', ''))
            score += float(track_scores.get(str(entry['track']['id']), 0))
            score += 0.5 * float(artist_scores.get(artist_id, 0))
            return score + (0.6 if entry.get('suggested') else 0)

        ranked = sorted(candidates.values(), key=base_score, reverse=True)[:limit * 2]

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
        if discover and seed and view['artist']['id'] == seed['artist']['id']:
            continue
        score = base_score(entry) + (0.3 if discover and discovery else 0)
        view.update(discovery=discovery, score=round(score, 3), reason={
            'text': _reason_text(view, entry['hits'], discovery, seed_genres, entry.get('suggested')),
            'themes': [{'theme': t, 'playlists': ps} for t, ps in entry['hits'].items()],
            'suggested_artist': entry.get('suggested')})
        results.append(view)
    results.sort(key=lambda v: v['score'], reverse=True)

    picked = []
    for view in results:
        artist = view['artist']['id']
        if per_artist.get(artist, 0) >= 2:
            continue
        per_artist[artist] = per_artist.get(artist, 0) + 1
        picked.append(view)
        if len(picked) >= limit:
            break
    return {'themes': list(weights), 'seed': seed, 'tracks': picked, 'warnings': warnings,
            'artists': [{'name': n, 'track_id': tid} for n, tid in verified.items()]}
