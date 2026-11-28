# Recommendation evaluation — protocol and runbook

[Version française complète](RECOMMENDATION_EVAL.fr.md) · [Résumé en français](#résumé-en-français)

**Decision to make:** do the dataset's embedding vectors (collaborative and audio) recommend better than what the product does today (theme → public playlists → tracks)? If they do, is it worth building a mapping between Deezer tracks and dataset tracks so the product can use them?

**Who runs it:** anyone with a machine that has enough RAM (see [Resources](#resources)). Send back the generated `results-*.md` file and the decision is made from it.

## Protocol: rebuild hidden playlists

Real playlists from the dataset stand in for listeners. Each method sees part of a playlist, has to propose 50 tracks, and is scored on how many of the **hidden** tracks it finds.

| Scenario | What the method sees | What it stands for in the product |
| --- | --- | --- |
| `title` | the playlist title only | the theme the listener says ("time slipping away") |
| `title+1` | the title + the first track | the theme + the track playing. **This is our exact use case.** |
| `tracks5` | the first 5 tracks, no title | listening history, no conversation |

- **Test playlists:** a seeded random sample of playlists with 10 to 200 tracks and a non-empty title.
- **No leakage from the test set:** every index (popularity, titles, co-occurrence) is built **without** the test playlists.
- **Metrics:** NDCG@50 and Recall@50, and their harmonic mean as the main score. These are the Track 2 metrics.
- **Uncertainty:** each score comes with a 95 % bootstrap interval (1,000 resamples). Two methods whose intervals overlap are not told apart.
- **Control playlists skipped:** `playlists_train-controls-*.parquet` (512 provenance-control playlists) are not real playlists and are never loaded.
- **Vector universe:** only tracks found in at least `--min-count` (default 2) train playlists get vectors, to fit in RAM. This slightly handicaps the vector methods, since rarer tracks can still be found by title or co-occurrence; `--min-count 1` removes it on a big machine.
- **Audio vectors** have 1,024 dimensions. By default they are shrunk to 128 by a fixed random projection, which roughly preserves cosine similarity; `--audio-dims 0` keeps all 1,024 (about 8× the RAM).

## Methods compared

| Method | How it ranks | Needs |
| --- | --- | --- |
| `popular` | the most frequent tracks (floor reference) | nothing |
| `title` | playlists with the same title, or sharing title words, then tracks counted. **Offline twin of the live system.** | a title |
| `cooc` | tracks that share playlists with the given tracks | given tracks |
| `collab` | nearest neighbours of the given tracks in the collaborative embedding (128 dims). With a title only, the anchor is the `title` method's top 20. | vectors |
| `audio` | same with the audio embedding (`--audio`) | vectors |
| `a+b+…` | reciprocal rank fusion of the listed methods | — |
| `live (our API system)` | the real `recommend()` on the Deezer Simple API, with the title as theme. Results are mapped back to the dataset by title + artist (`--live N`). | network, Deezer quota |

## Known biases, and how to check without them

1. **The collaborative vectors were learned from playlists and listening sessions,** probably including our test playlists. Offline, they may look better than they are.
2. **The live system searches Deezer's public playlists.** The dataset playlists may be among them, which would inflate its score. Its results are also mapped back by title + artist; unmapped tracks count as misses, which lowers its score. The run prints the mapping rate.
3. **Unbiased check: the Track 2 leaderboard.** Its 7,000 test playlists have hidden tracks the server keeps. Write the best method's top 50 for `playlists/test-input` as `playlist_id,rank,track_id` and submit it (one submission per hour). That score has none of the biases above.

## How to run

```sh
git switch <branch with eval/>            # eval/evaluate.py
python -m pip install -r requirements.txt pyarrow duckdb
# Dataset: get a download code from https://hackdeezer.unaite.fr/team (valid 3 h), then:
python download-datasets.py --output dataset --include-audio   # 34 files, 9.9 GiB
```

| Run | Command | Use |
| --- | --- | --- |
| Smoke test | `python eval/evaluate.py --playlist-files 1 --sample 60` | checks the setup |
| Laptop | `python eval/evaluate.py --playlist-files 1 --sample 300` | a first reading, 1 of 7 playlist files |
| **Full (the one to decide on)** | `python eval/evaluate.py --playlist-files 0 --sample 2000 --audio` | all playlists, audio included |
| + live system | add `--live 150` | compares with the product; slow because of the Deezer quota |

On Windows, add `-X utf8` after `python` so the console can print the results.

**Outputs:** `eval/results/results-<time>.md` (tables) and `.json` (everything, including the configuration). **Send back the `.md` file.**

### Resources

| Run | Measured / expected | Time | RAM |
| --- | --- | --- | --- |
| Smoke test, 1 playlist file, 60 playlists | 166,063 playlists, 2.8 M distinct tracks, 11 M track slots, 2.0 M with a collaborative vector | **592 s measured** (about 10 s per test playlist, 3 scenarios) on an 8 GB laptop, with the download running | fits in 8 GB |
| Full, 7 playlist files, 1,000–2,000 playlists | 1 M playlists, about 7× the tracks and slots | several hours at that speed; plan for a long run, or use `--sample 1000` | 32 GB recommended |

Most of the time goes to the per-playlist co-occurrence loops and to scanning every track vector for each query. Both are linear in the size of the data.

### First reading (smoke test, not a decision)

60 playlists, 1 of the 7 playlist files, run while the metadata was still downloading (27 % of tracks had no vector yet). The intervals are wide.

| Scenario | Best | `title` (offline twin) | `collab` alone |
| --- | --- | --- | --- |
| `title+1` | `cooc` 0.121 (0.087–0.159); `title+cooc+collab` 0.121 | 0.070 | 0.038 |
| `title` | `title` 0.073 (0.047–0.104) | 0.073 | 0.025 |
| `tracks5` | `cooc` 0.118 | — | 0.045 |

**Provisional reading:**
- **Co-occurrence with the track playing nearly doubles the title-only score.** It is the signal to add first.
- **The collaborative vector alone is weak here,** and adds little on top of `cooc`.
- **To confirm with the full run,** where every track has its vector.

## How to read the results and decide

Look at the `title+1` scenario first, then `title`:

1. **`collab` or `title+collab` above `title`, with intervals that do not overlap → the embeddings help.** Next step: map Deezer tracks to dataset tracks by title + artist, then add an embedding re-ranking to `/recommendations`.
2. **Intervals overlap → no measured gain.** Keep the current system; the mapping work is not worth it at the hackathon.
3. **`audio` or `+audio` above the same method without audio → audio adds something.** Otherwise skip it; it costs RAM.
4. **`live` vs `title`:** similar scores mean the offline twin is a good proxy for the product. If `live` is much higher, suspect bias 2.
5. **Confirm the winner on the Track 2 leaderboard** before building on it.

## Results

| Date | Who | Command | `title+1`: best method (score, CI) | `title`: best method | Decision |
| --- | --- | --- | --- | --- | --- |
| 2026-11-28 | Briand (8 GB laptop, 981 s) | `--playlist-files 1 --sample 300 --audio` (vectors for tracks in ≥ 2 playlists, audio projected to 128 dims) | `title+cooc+collab` 0.110 (0.097–0.124); `title+cooc` 0.107; `cooc` 0.103 | `title` 0.075 (0.062–0.088) | Add track-playing co-occurrence; do not add the embeddings (see below) |

### Reading of the 2026-11-28 run (300 playlists, 1 of 7 playlist files)

`title+1` scenario (theme + track playing), harmonic score with 95 % interval:

| Method | Score | 95 % CI |
| --- | --- | --- |
| title + cooc + collab | 0.110 | 0.097–0.124 |
| title + cooc | 0.107 | 0.095–0.122 |
| cooc | 0.103 | 0.089–0.119 |
| title + cooc + collab + audio | 0.101 | 0.088–0.114 |
| title + collab | 0.074 | 0.062–0.085 |
| **title (offline twin of the live system)** | **0.073** | **0.060–0.087** |
| collab | 0.035 | 0.027–0.043 |
| popular (floor) | 0.012 | 0.009–0.016 |
| audio | 0.006 | 0.004–0.009 |

1. **Using the track playing is the real gain.** Adding its playlist co-occurrence to the theme takes the score from 0.073 to 0.107, a 47 % relative gain. The intervals do not overlap. This is the change to make.
2. **The collaborative vectors add nothing measurable.** `title+cooc+collab` (0.110) vs `title+cooc` (0.107): the intervals overlap widely. Alone they score half of `title`, although they are probably advantaged by having been trained on these playlists.
3. **The audio vectors hurt.** Alone they score below popularity, and adding them lowers the fusion (0.101 vs 0.110). Sounding alike is not what puts tracks in the same playlist. The 128-dimension projection may cost a little, but not enough to explain a score below the floor.
4. **The same picture holds without a title** (`tracks5`): `cooc` 0.120, `cooc+collab` 0.110, `collab` 0.045, `audio` 0.007.

**Decision (provisional until the full run or the leaderboard check):** do not build the Deezer ↔ dataset mapping for the embeddings. Add "tracks that share playlists with the track playing" to `/recommendations`. Open question: with the Deezer API only, where do these co-occurrences come from? Options: the dataset playlists (needs mapping the playing track by title + artist), or a Deezer mix of the track if the GraphQL API offers one (see `SCHEMA_NOTES.md`).

---

## Résumé en français

**La question :** les vecteurs du dataset (collaboratifs et audio) recommandent-ils mieux que notre système actuel (thème → playlists publiques → morceaux) ? Et si oui, vaut-il la peine de relier les morceaux Deezer à ceux du dataset pour les utiliser dans le produit ?

**Le protocole :** on prend des playlists réelles du dataset. Chaque méthode n'en voit qu'une partie (le titre, et/ou le premier morceau), propose 50 morceaux, et on compte combien de morceaux cachés elle retrouve.
- **Métriques :** NDCG@50 et Recall@50, celles de la piste 2, avec un intervalle de confiance à 95 %.
- **Scénario principal :** `title+1`, c'est-à-dire le thème plus le morceau en cours. C'est notre cas d'usage exact.

**Les biais :**
- les vecteurs collaboratifs ont sans doute été appris sur ces mêmes playlists, ce qui les avantage ;
- notre système en ligne passe par les playlists publiques Deezer, qui contiennent peut-être celles du dataset.

La vérification sans biais, c'est le classement de la piste 2, sur 7 000 playlists dont le serveur garde les morceaux cachés.

**Pour lancer :** la commande complète (`--playlist-files 0 --sample 2000 --audio`) demande une machine d'environ 32 Go de RAM. Il suffit de renvoyer le fichier `eval/results/results-*.md`.

**Règle de décision :** si `collab` ou `title+collab` dépasse `title` dans le scénario `title+1`, avec des intervalles qui ne se chevauchent pas, les vecteurs apportent un vrai gain. On construit alors la correspondance Deezer ↔ dataset. Sinon, on garde le système actuel.
