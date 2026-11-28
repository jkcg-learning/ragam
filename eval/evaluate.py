"""Offline evaluation of recommendation methods on the Unaite x Deezer challenge dataset.

Protocol (see docs/RECOMMENDATION_EVAL.md): sample real playlists, show each method part of
them (the title = the theme a listener says out loud, and/or the first track = the track
playing), hide the rest, ask for 50 tracks, and measure how many hidden tracks come back
(Recall@50, NDCG@50 and their harmonic mean, as in Track 2), with bootstrap 95 % intervals.

Small run (8 GB laptop):  python eval/evaluate.py --playlist-files 1 --sample 300
Full run (32 GB+):        python eval/evaluate.py --playlist-files 0 --sample 2000 --audio
"""
import argparse
import glob
import json
import math
import re
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

K = 50
SCENARIOS = {
    'title': 'title only (the theme from the conversation)',
    'title+1': 'title + first track (theme + the track playing)',
    'tracks5': 'first 5 tracks, no title',
}


# ---------- data ----------

def norm_text(text):
    text = unicodedata.normalize('NFKD', str(text or '').casefold())
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    return ' '.join(re.findall(r'[\w]+', text))


def load_playlists(data, max_files):
    files = sorted(glob.glob(str(Path(data) / 'playlists/train/*.parquet')))
    if not files:
        sys.exit(f'No playlist files under {data}/playlists/train')
    # Provenance-control playlists (playlists_train-controls-*.parquet) are not real playlists: skip them.
    files = [f for f in files if 'controls' not in Path(f).name]
    files.sort(key=lambda f: -pq.ParquetFile(f).metadata.num_rows)
    if max_files:
        files = files[:max_files]
    tables = [pq.read_table(f, columns=['playlist_id', 'title', 'tracks']) for f in files]
    table = pa.concat_tables(tables)
    tracks = table.column('tracks').combine_chunks()
    offsets = np.asarray(tracks.offsets, dtype=np.int64)
    encoded = pc.dictionary_encode(tracks.flatten())
    items = np.asarray(encoded.indices, dtype=np.int32)
    vocab = encoded.dictionary  # song_id strings; position = our int id
    titles = table.column('title').to_pylist()
    print(f'  {len(files)} playlist file(s), {len(titles):,} playlists, {len(vocab):,} distinct tracks, '
          f'{len(items):,} track slots', flush=True)
    return titles, offsets, items, vocab


class Vectors:
    """Dequantised, L2-normalised vectors for a universe of tracks (row r = track universe[r])."""
    def __init__(self, universe, matrix, label):
        self.universe, self.matrix, self.label = universe, matrix, label
        self.row_of = None

    def rows(self, tracks):
        return [int(self.row_of[t]) for t in tracks if self.row_of[t] >= 0 and self.matrix[self.row_of[t]].any()]


def load_vectors(data, folder, column, vocab, universe, n_tracks, project_dim=0, seed=0):
    """Only tracks in `universe` are loaded, to fit in RAM. project_dim > 0 shrinks wide vectors
    with a fixed Gaussian random projection, which roughly preserves cosine similarity."""
    files = sorted(glob.glob(str(Path(data) / folder / '*.parquet')))
    if not files:
        return None
    subset = vocab.take(pa.array(universe))
    matrix, dim, proj, found = None, None, None, 0
    for f in files:
        pf = pq.ParquetFile(f)
        for batch in pf.iter_batches(batch_size=100_000, columns=['song_id', column, column + '_scale']):
            pos = pc.index_in(batch.column('song_id'), value_set=subset)
            keep = pc.is_valid(pos)
            if not pc.any(keep).as_py():
                continue
            batch = batch.filter(keep)
            pos = np.asarray(pc.drop_null(pos), dtype=np.int64)
            vec_col = batch.column(column)
            # Missing vectors come as null *or* as an empty list: keep only full-length ones.
            lengths = np.asarray(pc.fill_null(pc.list_value_length(vec_col), 0))
            if dim is None:
                if not lengths.any():
                    continue
                dim = int(lengths.max())
                out_dim = project_dim if 0 < project_dim < dim else dim
                if out_dim != dim:
                    proj = np.random.default_rng(seed).standard_normal((dim, out_dim)).astype(np.float32)
                matrix = np.zeros((len(universe), out_dim), dtype=np.float16)
            valid = lengths == dim
            if not valid.any():
                continue
            vecs = vec_col.filter(pa.array(valid))
            flat = np.asarray(vecs.flatten(), dtype=np.float32).reshape(-1, dim)
            scale = np.asarray(batch.column(column + '_scale').filter(pa.array(valid)), dtype=np.float32)
            flat *= scale[:, None]
            if proj is not None:
                flat = flat @ proj
            norms = np.linalg.norm(flat, axis=1, keepdims=True)
            flat /= np.where(norms > 0, norms, 1)
            matrix[pos[valid]] = flat.astype(np.float16)
            found += int(valid.sum())
    if matrix is None:
        return None
    vectors = Vectors(universe, matrix, f'{column} ({dim} dims' + (f' → {matrix.shape[1]} by projection' if proj is not None else '') + ')')
    vectors.row_of = np.full(n_tracks, -1, dtype=np.int32)
    vectors.row_of[universe] = np.arange(len(universe), dtype=np.int32)
    print(f'  {folder}: {found:,}/{len(universe):,} universe tracks have a {vectors.label}', flush=True)
    return vectors


def load_names(data, vocab):
    """song title + artist for tracks in vocab, to map live (Deezer API) results back."""
    names = {}
    for f in sorted(glob.glob(str(Path(data) / 'tracks/*.parquet'))):
        for batch in pq.ParquetFile(f).iter_batches(batch_size=500_000, columns=['song_id', 'song_title', 'artist_name']):
            pos = pc.index_in(batch.column('song_id'), value_set=vocab)
            keep = pc.is_valid(pos)
            batch, pos = batch.filter(keep), pc.drop_null(pos).to_pylist()
            for p, title, artist in zip(pos, batch.column('song_title').to_pylist(), batch.column('artist_name').to_pylist()):
                names[p] = (title or '', artist or '')
    return names


# ---------- split ----------

def sample_queries(titles, offsets, items, n, seed):
    rng = np.random.default_rng(seed)
    lengths = np.diff(offsets)
    ok = [i for i in range(len(titles)) if 10 <= lengths[i] <= 200 and len(norm_text(titles[i])) >= 2]
    picked = rng.choice(ok, size=min(n, len(ok)), replace=False)
    queries = []
    for i in picked:
        tracks = list(dict.fromkeys(items[offsets[i]:offsets[i + 1]].tolist()))
        queries.append({'playlist': int(i), 'title': titles[i], 'tracks': tracks})
    return queries


def scenario_input(query, scenario):
    tracks = query['tracks']
    if scenario == 'title':
        return query['title'], [], tracks
    if scenario == 'title+1':
        return query['title'], tracks[:1], tracks[1:]
    return None, tracks[:5], tracks[5:]


# ---------- indexes built without the test playlists ----------

class Index:
    def __init__(self, titles, offsets, items, n_tracks, held_out):
        held = np.zeros(len(titles), dtype=bool)
        held[list(held_out)] = True
        playlist_of_slot = np.repeat(np.arange(len(titles), dtype=np.int32), np.diff(offsets))
        train_slots = ~held[playlist_of_slot]
        self.popularity = np.bincount(items[train_slots], minlength=n_tracks).astype(np.float32)
        self.popular = np.argsort(-self.popularity)[:2000]
        # track -> train playlists (CSR), for co-occurrence
        t_items, t_pl = items[train_slots], playlist_of_slot[train_slots]
        order = np.argsort(t_items, kind='stable')
        self.cooc_pl = t_pl[order]
        self.cooc_ptr = np.concatenate([[0], np.cumsum(np.bincount(t_items, minlength=n_tracks))])
        self.offsets, self.items = offsets, items
        # title -> playlists, token -> playlists
        self.by_title, self.by_token = defaultdict(list), defaultdict(list)
        for i, title in enumerate(titles):
            if held[i]:
                continue
            t = norm_text(title)
            if t:
                self.by_title[t].append(i)
                for tok in set(t.split()):
                    if len(tok) >= 3:
                        self.by_token[tok].append(i)

    def tracks_of(self, playlist):
        return self.items[self.offsets[playlist]:self.offsets[playlist + 1]]


# ---------- methods: each returns a ranked list of track ids (best first) ----------

def rank(scores, exclude, k):
    for t in exclude:
        scores.pop(t, None)
    return [t for t, _ in sorted(scores.items(), key=lambda kv: -kv[1])[:k]]


def m_popular(idx, title, seeds, k):
    seen = set(seeds)
    return [int(t) for t in idx.popular if t not in seen][:k]


def m_title(idx, title, seeds, k, depth=300):
    """Offline twin of our live system: playlists whose title matches the theme, tracks counted."""
    if not title:
        return []
    t = norm_text(title)
    weights = {p: 1.0 for p in idx.by_title.get(t, [])[:depth]}
    if len(weights) < 20:
        toks = [tok for tok in set(t.split()) if len(tok) >= 3]
        overlap = Counter()
        for tok in toks:
            postings = idx.by_token.get(tok, [])
            if len(postings) <= 50_000:
                overlap.update(postings)
        for p, shared in overlap.most_common(depth):
            weights.setdefault(p, 0.5 * shared / max(1, len(toks)))
    scores = defaultdict(float)
    for p, w in weights.items():
        for tr in set(idx.tracks_of(p).tolist()):
            scores[tr] += w
    for tr in scores:  # tiny popularity tie-break
        scores[tr] += 1e-6 * idx.popularity[tr]
    return rank(scores, seeds, k)


def m_cooc(idx, title, seeds, k, cap=2000):
    """Tracks that share playlists with the seed tracks (item-to-item co-occurrence)."""
    if not seeds:
        return []
    scores = defaultdict(float)
    for s in seeds:
        pls = idx.cooc_pl[idx.cooc_ptr[s]:idx.cooc_ptr[s + 1]][:cap]
        for p in pls:
            for tr in set(idx.tracks_of(p).tolist()):
                scores[tr] += 1.0 / len(seeds)
    for tr in scores:
        scores[tr] += 1e-6 * idx.popularity[tr]
    return rank(scores, seeds, k)


def m_vector(matrix, idx, title, seeds, k, fallback=None, chunk=200_000):
    """Nearest neighbours of the seeds' centroid. Title only: centroid of the title method's top 20."""
    if matrix is None:
        return []
    vectors = matrix
    anchor = vectors.rows(list(seeds) or (fallback or [])[:20])
    if not anchor:
        return []
    m = vectors.matrix
    q = m[anchor].astype(np.float32).mean(axis=0)
    q /= np.linalg.norm(q) or 1
    best_s, best_i = [], []
    want = k + len(seeds) + 50
    for start in range(0, m.shape[0], chunk):
        s = m[start:start + chunk].astype(np.float32) @ q
        top = np.argpartition(-s, min(want, len(s) - 1))[:want]
        best_s.append(s[top]); best_i.append(top + start)
    s, i = np.concatenate(best_s), np.concatenate(best_i)
    seen = set(seeds)
    tracks = vectors.universe[i[np.argsort(-s)]]
    return [int(t) for t in tracks if t not in seen][:k]


def rrf(lists, k, c=60):
    """Reciprocal rank fusion: robust, parameter-light way to combine rankings."""
    scores = defaultdict(float)
    for ranked in lists:
        for r, t in enumerate(ranked):
            scores[t] += 1.0 / (c + r + 1)
    return [t for t, _ in sorted(scores.items(), key=lambda kv: -kv[1])[:k]]


# ---------- metrics ----------

def ndcg_recall(ranked, hidden, k=K):
    hidden = set(hidden)
    if not hidden:
        return None
    hits = [1 if t in hidden else 0 for t in ranked[:k]]
    dcg = sum(h / math.log2(i + 2) for i, h in enumerate(hits))
    idcg = sum(1 / math.log2(i + 2) for i in range(min(k, len(hidden))))
    return dcg / idcg, sum(hits) / len(hidden)


def summarise(rows, rng, boots=1000):
    nd = np.array([r[0] for r in rows]); rc = np.array([r[1] for r in rows])
    def h(a, b):
        return 0.0 if a + b == 0 else 2 * a * b / (a + b)
    point = h(nd.mean(), rc.mean())
    sims = []
    for _ in range(boots):
        j = rng.integers(0, len(rows), len(rows))
        sims.append(h(nd[j].mean(), rc[j].mean()))
    lo, hi = np.percentile(sims, [2.5, 97.5])
    return {'n': len(rows), 'ndcg': round(float(nd.mean()), 4), 'recall': round(float(rc.mean()), 4),
            'score': round(float(point), 4), 'ci95': [round(float(lo), 4), round(float(hi), 4)]}


# ---------- live system (Deezer Simple API), optional ----------

def live_ranker(names, sample):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from catalog import Catalog, CatalogError
    from recommend import recommend
    catalog = Catalog()
    lookup = {}
    for tid, (title, artist) in names.items():
        lookup.setdefault((norm_text(title), norm_text(artist)), tid)
    stats = {'returned': 0, 'mapped': 0, 'errors': 0}

    def run(title, seeds, k):
        if sample['left'] <= 0 or not title:
            return None
        sample['left'] -= 1
        seed_id = None
        if seeds and seeds[0] in names:
            t, a = names[seeds[0]]
            try:
                found = catalog.search_tracks(f'{a} {t}', 3)
                seed_id = str(found[0]['id']) if found else None
            except CatalogError:
                pass
        try:
            out = recommend(catalog, [title], seed_track_id=seed_id, limit=k)
        except (CatalogError, ValueError):
            stats['errors'] += 1
            return []
        ranked = []
        for tr in out['tracks']:
            stats['returned'] += 1
            tid = lookup.get((norm_text(tr['title']), norm_text(tr['artist']['name'])))
            if tid is not None:
                stats['mapped'] += 1
                ranked.append(tid)
        return ranked
    return run, stats


# ---------- main ----------

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', default='dataset')
    ap.add_argument('--playlist-files', type=int, default=1, help='how many playlist shards to load (0 = all 7)')
    ap.add_argument('--sample', type=int, default=300, help='test playlists')
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--audio', action='store_true', help='also load audio embeddings (1024 dims, more RAM)')
    ap.add_argument('--audio-dims', type=int, default=128, help='random-project audio vectors to this size (0 = keep 1024)')
    ap.add_argument('--min-count', type=int, default=2, help='load vectors only for tracks in at least this many train playlists')
    ap.add_argument('--live', type=int, default=0, help='also run our live Deezer-API system on N test playlists')
    ap.add_argument('--out', default='eval/results')
    args = ap.parse_args()
    started = time.time()
    rng = np.random.default_rng(args.seed)

    print('Loading playlists…', flush=True)
    titles, offsets, items, vocab = load_playlists(args.data, args.playlist_files)
    queries = sample_queries(titles, offsets, items, args.sample, args.seed)
    print(f'  {len(queries)} test playlists (10–200 tracks, with a title), held out of every index', flush=True)
    if not queries:
        sys.exit('No usable test playlist in the loaded files: load more with --playlist-files.')
    print('Building indexes…', flush=True)
    idx = Index(titles, offsets, items, len(vocab), {q['playlist'] for q in queries})
    print('Loading vectors…', flush=True)
    # Only tracks in >= --min-count train playlists get vectors, to fit in RAM. This slightly handicaps
    # the vector methods (rarer tracks can still be found by title or co-occurrence); --min-count 1 removes it.
    universe = np.flatnonzero(idx.popularity >= args.min_count).astype(np.int64)
    print(f'  vector universe: {len(universe):,} tracks in >= {args.min_count} train playlists', flush=True)
    collab = load_vectors(args.data, 'tracks', 'collaborative_embedding', vocab, universe, len(vocab))
    audio = (load_vectors(args.data, 'embeddings-audio', 'audio_embedding', vocab, universe, len(vocab),
                          project_dim=args.audio_dims, seed=args.seed) if args.audio else None)
    live, live_stats = (None, None)
    if args.live:
        print('Loading names for the live system…', flush=True)
        live, live_stats = live_ranker(load_names(args.data, vocab), {'left': args.live})

    results = {s: defaultdict(list) for s in SCENARIOS}
    for n, q in enumerate(queries, 1):
        for scenario in SCENARIOS:
            title, seeds, hidden = scenario_input(q, scenario)
            if not hidden:
                continue
            # Only methods that can run on this input; a method that runs but finds nothing scores 0.
            runs = {'popular': m_popular(idx, title, seeds, K)}
            base = {}
            if title:
                base['title'] = runs['title'] = m_title(idx, title, seeds, K * 4)
            if seeds:
                base['cooc'] = runs['cooc'] = m_cooc(idx, title, seeds, K * 4)
            if collab is not None:
                base['collab'] = runs['collab'] = m_vector(collab, idx, title, seeds, K * 4, fallback=base.get('title'))
            if audio is not None:
                base['audio'] = runs['audio'] = m_vector(audio, idx, title, seeds, K * 4, fallback=base.get('title'))
            for combo in (('title', 'collab'), ('title', 'cooc'), ('cooc', 'collab'), ('title', 'cooc', 'collab'),
                          ('title', 'cooc', 'collab', 'audio')):
                if all(m in base for m in combo):
                    runs['+'.join(combo)] = rrf([base[m] for m in combo], K)
            if live is not None and title:
                ranked = live(title, seeds, K)
                if ranked is not None:
                    runs['live (our API system)'] = ranked
            for method, ranked in runs.items():
                m = ndcg_recall(ranked, hidden)
                if m:
                    results[scenario][method].append(m)
        if n % 50 == 0:
            print(f'  {n}/{len(queries)} playlists evaluated ({time.time() - started:.0f} s)', flush=True)

    report = {'config': vars(args), 'seconds': round(time.time() - started), 'tracks': len(vocab),
              'scenarios': {s: {m: summarise(r, rng) for m, r in res.items()} for s, res in results.items()}}
    if live_stats:
        report['live_mapping'] = live_stats
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y%m%d-%H%M%S')
    (out / f'results-{stamp}.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    lines = [f'# Results {stamp}', '', f"Config: `{json.dumps(vars(args))}` · {len(vocab):,} tracks · {report['seconds']} s", '']
    for s, label in SCENARIOS.items():
        lines += [f'## {s}: {label}', '', '| Method | Score (harmonic) | 95 % CI | NDCG@50 | Recall@50 | n |', '| --- | --- | --- | --- | --- | --- |']
        for m, r in sorted(report['scenarios'][s].items(), key=lambda kv: -kv[1]['score']):
            lines.append(f"| {m} | {r['score']} | {r['ci95'][0]}–{r['ci95'][1]} | {r['ndcg']} | {r['recall']} | {r['n']} |")
        lines.append('')
    if live_stats:
        lines.append(f"Live system: {live_stats['mapped']}/{live_stats['returned']} returned tracks mapped back to the dataset "
                     f"by title + artist; {live_stats['errors']} errors. Unmapped tracks count as misses.")
    (out / f'results-{stamp}.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print('\n'.join(lines))
    print(f'Saved {out}/results-{stamp}.md and .json')


if __name__ == '__main__':
    main()
