"""Playlist co-occurrence of the track playing, from the challenge dataset playlists.

"Listeners who put this track in a playlist also put…": take the playlists that contain the
track playing, count the other tracks in them, keep the most frequent. Offline evaluation
(docs/RECOMMENDATION_EVAL.md) found it the strongest signal: theme + co-occurrence scored
0.107 vs 0.073 for the theme alone (+47 %), with non-overlapping 95 % intervals.

The index is built once from the dataset (`python cooc.py build`) into data/cooc/ (gitignored)
and memory-mapped at run time, so the server does not load the playlists into RAM.
Dataset tracks are anonymous ids: the track playing is matched by normalised title + artist,
and the neighbours are matched back to Deezer tracks by search in recommend.py.
"""
import argparse
import glob
import hashlib
import json
import re
import sys
import time
import unicodedata
from pathlib import Path

import numpy as np

FILES = ('playlist_offsets.npy', 'playlist_items.npy', 'track_ptr.npy', 'track_playlists.npy',
         'key_hash.npy', 'key_ids.npy', 'name_ids.npy', 'names.arrow', 'meta.json')


def norm_title(title):
    """'Time (2011 Remaster)' and 'Time - Remastered' both become 'time'."""
    title = re.sub(r'[\(\[].*?[\)\]]', ' ', str(title or ''))
    title = title.split(' - ')[0]
    return _norm(title)


def norm_artist(artist):
    artist = re.split(r',|&| feat\.? | ft\.? | x ', str(artist or '').casefold())[0]
    return _norm(artist)


def _norm(text):
    text = unicodedata.normalize('NFKD', text.casefold())
    text = ''.join(ch for ch in text if not unicodedata.combining(ch))
    return ' '.join(re.findall(r'\w+', text))


def track_key(title, artist):
    digest = hashlib.blake2b(f'{norm_title(title)}\x1f{norm_artist(artist)}'.encode(), digest_size=8).digest()
    return int.from_bytes(digest, 'little')


class CoocIndex:
    """Read-only, memory-mapped co-occurrence index. `CoocIndex.open(dir)` returns None if absent."""

    @classmethod
    def open(cls, directory):
        directory = Path(directory)
        if not all((directory / name).is_file() for name in FILES):
            return None
        return cls(directory)

    def __init__(self, directory):
        import pyarrow as pa
        load = lambda name: np.load(directory / name, mmap_mode='r')
        self.offsets, self.items = load('playlist_offsets.npy'), load('playlist_items.npy')
        self.ptr, self.track_playlists = load('track_ptr.npy'), load('track_playlists.npy')
        self.key_hash, self.key_ids = load('key_hash.npy'), load('key_ids.npy')
        self.name_ids = load('name_ids.npy')
        self._names_map = pa.memory_map(str(directory / 'names.arrow'))
        self.names = pa.ipc.open_file(self._names_map).read_all()
        self.meta = json.loads((directory / 'meta.json').read_text(encoding='utf-8'))

    def close(self):
        """Release the memory-mapped files (Windows cannot delete or rebuild them while mapped)."""
        import gc
        for name in ('offsets', 'items', 'ptr', 'track_playlists', 'key_hash', 'key_ids', 'name_ids', 'names'):
            setattr(self, name, None)
        self._names_map.close()
        gc.collect()

    def playlists_of(self, track):
        return int(self.ptr[track + 1] - self.ptr[track])

    def find(self, title, artist):
        """Dataset track id for a title + artist, or None. Ties go to the track in most playlists."""
        key = np.uint64(track_key(title, artist))
        lo = int(np.searchsorted(self.key_hash, key, side='left'))
        hi = int(np.searchsorted(self.key_hash, key, side='right'))
        if lo == hi:
            return None
        return max((int(t) for t in self.key_ids[lo:hi]), key=self.playlists_of)

    def name(self, track):
        i = int(np.searchsorted(self.name_ids, track))
        if i >= len(self.name_ids) or int(self.name_ids[i]) != track:
            return None
        return self.names['title'][i].as_py(), self.names['artist'][i].as_py()

    def neighbors(self, track, k=40, cap=3000):
        """[(track, count)], most frequent first, and the number of playlists holding `track`."""
        playlists = self.track_playlists[self.ptr[track]:self.ptr[track + 1]]
        total = len(playlists)
        if not total:
            return [], 0
        if total > cap:  # Evenly spaced sample keeps very popular tracks fast and deterministic.
            playlists = playlists[np.linspace(0, total - 1, cap).astype(np.int64)]
        slots = np.concatenate([self.items[self.offsets[p]:self.offsets[p + 1]] for p in playlists])
        ids, counts = np.unique(slots, return_counts=True)
        keep = ids != track
        ids, counts = ids[keep], counts[keep]
        top = np.argsort(-counts, kind='stable')[:k]
        scale = total / len(playlists)  # Counts are reported on the full set of playlists.
        return [(int(ids[i]), int(round(counts[i] * scale))) for i in top], total


# ---------- offline build ----------

def build(data, out, max_files=0):
    import pyarrow as pa
    import pyarrow.compute as pc
    import pyarrow.parquet as pq
    started = time.time()
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    files = [f for f in glob.glob(str(Path(data) / 'playlists/train/*.parquet')) if 'controls' not in Path(f).name]
    files.sort(key=lambda f: -pq.ParquetFile(f).metadata.num_rows)  # largest first
    if max_files:
        files = files[:max_files]
    if not files:
        sys.exit(f'No playlist files under {data}/playlists/train')

    # Pass 1: per-file dictionary encoding, then one global vocabulary of song ids.
    local = []
    for f in files:
        tracks = pq.read_table(f, columns=['tracks']).column('tracks').combine_chunks()
        encoded = pc.dictionary_encode(tracks.flatten())
        local.append((np.asarray(tracks.offsets, dtype=np.int64), np.asarray(encoded.indices, dtype=np.int32),
                      encoded.dictionary))
        print(f'  read {Path(f).name}: {len(tracks):,} playlists', flush=True)
    vocab = pc.unique(pa.chunked_array([d for _, _, d in local]))
    offsets, items, base = [np.zeros(1, dtype=np.int64)], [], 0
    for off, idx, dictionary in local:
        mapping = np.asarray(pc.index_in(dictionary, value_set=vocab), dtype=np.int32)
        items.append(mapping[idx])
        offsets.append(off[1:] + base)
        base += int(off[-1])
    del local
    offsets, items = np.concatenate(offsets), np.concatenate(items)
    n_playlists, n_tracks = len(offsets) - 1, len(vocab)
    print(f'  {n_playlists:,} playlists, {n_tracks:,} tracks, {len(items):,} slots', flush=True)

    # Inverted index: track -> playlists (CSR).
    playlist_of_slot = np.repeat(np.arange(n_playlists, dtype=np.int32), np.diff(offsets))
    order = np.argsort(items, kind='stable')
    track_playlists = playlist_of_slot[order]
    del order, playlist_of_slot
    ptr = np.concatenate([[0], np.cumsum(np.bincount(items, minlength=n_tracks))]).astype(np.int64)

    # Names and title + artist keys, for the tracks of these playlists only.
    name_ids, titles, artists, key_hash, key_ids = [], [], [], [], []
    for f in sorted(glob.glob(str(Path(data) / 'tracks/*.parquet'))):
        for batch in pq.ParquetFile(f).iter_batches(batch_size=250_000, columns=['song_id', 'song_title', 'artist_name']):
            pos = pc.index_in(batch.column('song_id'), value_set=vocab)
            keep = pc.is_valid(pos)
            if not pc.any(keep).as_py():
                continue
            batch = batch.filter(keep)
            ids = np.asarray(pc.drop_null(pos), dtype=np.int64)
            title_col, artist_col = batch.column('song_title'), batch.column('artist_name')
            t, a = title_col.to_pylist(), artist_col.to_pylist()  # per batch only, for the keys
            name_ids.append(ids); titles.append(title_col); artists.append(artist_col)
            key_hash.append(np.fromiter((track_key(x, y) for x, y in zip(t, a)), dtype=np.uint64, count=len(t)))
            key_ids.append(ids)
    name_ids, key_hash, key_ids = np.concatenate(name_ids), np.concatenate(key_hash), np.concatenate(key_ids)
    by_id = np.argsort(name_ids, kind='stable')
    names = pa.table({'title': pa.concat_arrays(titles).take(pa.array(by_id)),
                      'artist': pa.concat_arrays(artists).take(pa.array(by_id))})
    by_key = np.argsort(key_hash, kind='stable')

    np.save(out / 'playlist_offsets.npy', offsets)
    np.save(out / 'playlist_items.npy', items)
    np.save(out / 'track_ptr.npy', ptr)
    np.save(out / 'track_playlists.npy', track_playlists)
    np.save(out / 'key_hash.npy', key_hash[by_key])
    np.save(out / 'key_ids.npy', key_ids[by_key])
    np.save(out / 'name_ids.npy', name_ids[by_id])
    with pa.OSFile(str(out / 'names.arrow'), 'wb') as sink, pa.ipc.new_file(sink, names.schema) as writer:
        writer.write_table(names)
    meta = {'playlist_files': [Path(f).name for f in files], 'playlists': n_playlists, 'tracks': n_tracks,
            'named_tracks': int(len(name_ids)), 'built_at': time.strftime('%Y-%m-%d %H:%M'), 'seconds': round(time.time() - started)}
    (out / 'meta.json').write_text(json.dumps(meta, indent=1), encoding='utf-8')
    print(f'  saved to {out} in {meta["seconds"]} s: {json.dumps(meta)}', flush=True)
    return meta


def main():
    ap = argparse.ArgumentParser(description='Build the playlist co-occurrence index from the challenge dataset.')
    ap.add_argument('command', choices=['build'])
    ap.add_argument('--data', default='dataset')
    ap.add_argument('--out', default='data/cooc')
    ap.add_argument('--playlist-files', type=int, default=0, help='largest playlist files to use (0 = all 7)')
    args = ap.parse_args()
    build(args.data, args.out, args.playlist_files)


if __name__ == '__main__':
    main()
