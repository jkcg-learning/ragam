"""Listening together: songs that sit between two or three people's tastes.

Each person names artists they like. A person's "side" is those artists plus Deezer's related
artists. We read public Deezer playlists built around the named artists and keep the ones that
already mix two sides: real people put both tastes in the same playlist. Songs from those mixed
playlists, by artists nobody named, are the bridge picks ("in 3 playlists with both Khruangbin and
Radiohead"). When the tastes are too far apart to share playlists, the picks alternate between the
people instead, each saying who it is for. Every artist, track and playlist comes from Deezer.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from catalog import CatalogError
from recommend import _track_view, best_artist

MAX_PEOPLE = 3
MAX_ARTISTS = 3        # per person
RELATED = 25           # related artists read per named artist
PLAYLISTS_PER_QUERY = 8
MAX_PLAYLISTS = 24


def clean_people(people):
    """[{'name': str|None, 'artists': [str]}] with at least one artist each, at most MAX_PEOPLE."""
    out = []
    for person in people if isinstance(people, list) else []:
        if not isinstance(person, dict):
            continue
        name = person.get('name')
        name = ' '.join(name.split())[:40] if isinstance(name, str) and name.strip() else None
        artists = []
        for artist in person.get('artists') if isinstance(person.get('artists'), list) else []:
            if isinstance(artist, str) and artist.strip() and artist.strip().lower() not in {a.lower() for a in artists}:
                artists.append(' '.join(artist.split())[:80])
        if artists:
            out.append({'name': name, 'artists': artists[:MAX_ARTISTS]})
    return out[:MAX_PEOPLE]


def _artist_id(track):
    return str((track.get('artist') or {}).get('id', '')) if isinstance(track, dict) else ''


def blend(catalog, people, *, limit=6, exclude=(), workers=8):
    people = clean_people(people)
    if len(people) < 2:
        raise ValueError('need_two_people')
    excluded = {str(x) for x in exclude}
    warnings = []

    with ThreadPoolExecutor(max_workers=workers) as pool:
        def resolve(name):
            try:
                return name, best_artist(name, catalog.search_artists(name, 5))
            except CatalogError:
                return name, None

        resolved = dict(pool.map(resolve, [name for person in people for name in person['artists']]))
        warnings += [f'artist_not_found:{name}' for name, match in resolved.items() if match is None]
        named = {str(m['id']) for m in resolved.values() if m}
        if len({i for i, p in enumerate(people) if any(resolved.get(n) for n in p['artists'])}) < 2:
            raise ValueError('need_two_people')

        def related(seed):
            try:
                return str(seed['id']), catalog.related_artists(seed['id'], RELATED)
            except CatalogError:
                return str(seed['id']), []

        related_by_seed = dict(pool.map(related, [m for m in resolved.values() if m]))

        # Each person's side: artist id -> (closeness 0..1, which of their named artists it comes from).
        sides = []
        for person in people:
            side = {}
            for name in person['artists']:
                seed = resolved.get(name)
                if not seed:
                    continue
                side[str(seed['id'])] = (1.0, seed['name'])
                for rank, artist in enumerate(related_by_seed.get(str(seed['id']), [])):
                    if isinstance(artist, dict) and 'id' in artist:
                        aid = str(artist['id'])
                        if aid not in side or side[aid][0] < 1 - rank / RELATED:
                            side[aid] = (1 - rank / RELATED, seed['name'])
            sides.append(side)

        # Public playlists around the named artists; keep those that already mix two sides.
        queries = [m['name'] for m in resolved.values() if m]
        first = [next((resolved[n]['name'] for n in p['artists'] if resolved.get(n)), None) for p in people]
        queries.append(' '.join(name for name in first if name))

        def playlists(query):
            try:
                return catalog.search_playlists(query, PLAYLISTS_PER_QUERY)
            except CatalogError:
                return []

        found = {}
        for batch in pool.map(playlists, queries):
            for playlist in batch:
                if isinstance(playlist, dict) and 'id' in playlist and len(found) < MAX_PLAYLISTS:
                    found.setdefault(str(playlist['id']), playlist)

        def tracks_of(pid):
            try:
                return pid, catalog.playlist_tracks(pid, 100)
            except CatalogError:
                return pid, []

        candidates = {}  # track id -> {'track', 'playlists': {id: title}, 'between': {person index: seed name}}
        for pid, tracks in pool.map(tracks_of, list(found)):
            artists = {_artist_id(t) for t in tracks}
            present = {i: next(side[a][1] for a in artists if a in side) for i, side in enumerate(sides)
                       if artists & set(side)}
            if len(present) < 2:
                continue
            for track in tracks:
                aid = _artist_id(track)
                if (not aid or aid in named or 'id' not in track or not track.get('preview')
                        or track.get('readable') is False or str(track['id']) in excluded):
                    continue
                entry = candidates.setdefault(str(track['id']), {'track': track, 'playlists': {}, 'between': {}})
                entry['playlists'][pid] = str(found[pid].get('title', '')).strip()
                entry['between'].update(present)

    def top_track(aid):
        try:
            tracks = catalog.artist_top(aid, 5)
        except CatalogError:
            return None
        return next((t for t in tracks if isinstance(t, dict) and 'id' in t and t.get('preview')
                     and t.get('readable') is not False and str(t['id']) not in excluded), None)

    def closeness(entry):
        aid = _artist_id(entry['track'])
        return max((side[aid][0] for side in sides if aid in side), default=0.0)

    picks, used_artists = [], set()
    overlap = []
    for aid in set().union(*sides) - named:
        reached = [i for i, side in enumerate(sides) if aid in side]
        if len(reached) >= 2:
            overlap.append((sum(sides[i][aid][0] for i in reached), aid, reached))
    overlap.sort(reverse=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        tops = dict(zip([aid for _, aid, _ in overlap[:limit * 2]], pool.map(top_track, [aid for _, aid, _ in overlap[:limit * 2]])))
    for _, aid, reached in overlap[:limit * 2]:
        track = tops.get(aid)
        if not track or len(picks) >= limit:
            continue
        used_artists.add(aid)
        view = _track_view(track)
        view['reason'] = {'themes': [], 'blend': {
            'mode': 'bridge', 'between': list(dict.fromkeys(sides[i][aid][1] for i in reached)),
            'people': [people[i]['name'] for i in reached], 'playlists': [], 'playlist_count': 0}}
        picks.append(view)

    ranked = sorted(candidates.values(), key=lambda e: (len(e['playlists']), closeness(e)), reverse=True)
    for entry in ranked:
        aid = _artist_id(entry['track'])
        if aid in used_artists or len(picks) >= limit:
            continue
        used_artists.add(aid)
        view = _track_view(entry['track'])
        order = sorted(entry['between'])
        view['reason'] = {'themes': [], 'blend': {
            'mode': 'bridge', 'between': [entry['between'][i] for i in order], 'people': [people[i]['name'] for i in order],
            'playlists': [{'title': title} for title in list(dict.fromkeys(entry['playlists'].values()))[:3]],
            'playlist_count': len(entry['playlists'])}}
        picks.append(view)
    mode = 'bridge' if picks else 'each'

    # Fill up after the bridges (or instead of them, when tastes are far apart): alternate between
    # the people, closest related artists first.
    if len(picks) < limit:
        queues = [sorted(((c, aid, seed) for aid, (c, seed) in side.items() if aid not in named and aid not in used_artists),
                         reverse=True) for side in sides]


        while len(picks) < limit and any(queues):
            for i, queue in enumerate(queues):
                while queue and len(picks) < limit:
                    _, aid, seed = queue.pop(0)
                    if aid in used_artists:
                        continue
                    track = top_track(aid)
                    if track:
                        used_artists.add(aid)
                        view = _track_view(track)
                        view['reason'] = {'themes': [], 'blend': {'mode': 'for', 'person': people[i]['name'], 'via': seed}}
                        picks.append(view)
                        break
        if mode == 'bridge' and any(p['reason']['blend']['mode'] == 'for' for p in picks):
            mode = 'mixed'

    for view in picks:
        view.setdefault('genres', [])
        view.setdefault('discovery', False)  # genres are not checked here: no unverified badge
    return {'mode': mode, 'people': people, 'tracks': picks[:limit], 'warnings': warnings,
            'resolved': {name: (m['name'] if m else None) for name, m in resolved.items()}}
