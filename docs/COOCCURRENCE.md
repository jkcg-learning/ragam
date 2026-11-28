# "Goes with the track playing": playlist co-occurrence

- [English](#english)
- [Français](#français)

---

## English

### What it is

"Listeners who put this track in a playlist also put…" Take the track playing, find every dataset playlist that contains it, and count the other tracks in those playlists. The most frequent ones are recommended.

Example, with 1 of the 7 playlist files indexed:
- **"Time" (Pink Floyd):** 155 playlists → Another Brick in the Wall (66), Comfortably Numb (64), Stairway to Heaven (58), Money (58)…
- **"Ne me quitte pas" (Brel):** 203 playlists → La bohème (Aznavour, 77), Mistral gagnant (Renaud, 67), France Gall…

### Why it improves recommendations (+47 %)

Measured offline (`docs/RECOMMENDATION_EVAL.md`, 300 real playlists). The scenario is theme + track playing; each method proposes 50 tracks and we count how many hidden tracks of the playlist it finds.

| Method | Score | 95 % interval | Recall@50 | NDCG@50 |
| --- | --- | --- | --- | --- |
| theme only (what the product did) | 0.073 | 0.060–0.087 | 0.064 | 0.084 |
| **theme + co-occurrence** | **0.107** | 0.095–0.122 | 0.095 | 0.122 |

The score goes from 0.073 to 0.107: +47 % relative, with intervals that do not overlap. In practice, out of 40 hidden tracks, about 3.8 are found instead of 2.6, and they are ranked higher.

Why it works:
1. **A playlist title says little.** Many titles are generic ("chill"), personal ("nanar") or ambiguous, so searching by theme words brings back very different playlists.
2. **One track says a lot:** genre, era, language, audience.
3. **Playlists are homogeneous,** so the hidden tracks are by construction "what goes with" the visible one.
4. **Theme and track make different mistakes.** Combining them corrects part of each.

The embedding vectors were also tested: collaborative vectors added nothing measurable, and audio vectors made results worse. So they are not used.

**Limits.** It rebuilds playlists, it does not surprise. It pulls towards the same genre and favours popular tracks. That is why it is added **on top of** the theme, and why discovery mode still keeps cross-genre picks.

### How it works in the product

1. **`/recommendations?seed=<Deezer track id>`** takes the seed's title and artist and looks it up in the index. Names are normalised: versions such as "(2011 Remaster)" or "- Remastered" and featurings are ignored.
2. The index returns up to 40 neighbours with their counts. With `discover=1`, the seed artist's tracks are skipped first, so no Deezer call is spent on them.
3. **The top 8 neighbours are matched back to Deezer** by search (`artist title`). Both title and artist must match after normalisation, so a cover by another artist is not a match. Unmatched tracks are dropped, never shown.
4. **Scoring:** a neighbour adds `count / top count` (0–1) to the theme score. A track found both by the theme and as a neighbour ranks highest.
5. **Reason**, verifiable: "souvent dans les mêmes playlists que « Time » (58 des 155 playlists du dataset qui le contiennent)". It also comes as data in `reason.goes_with` (`source`, `with`, `count`, `total`). The response's top-level `goes_with` reports how many neighbours were proposed and matched.
6. **Nothing breaks without it.** With no index, or a seed not in the index, the recommendations are exactly as before. `warnings` then says `neighbors_unavailable`, or `neighbors_failed` if the source raised an error.

`/api/session` returns `goesWith: "dataset"` when the index is loaded, `null` otherwise. `/companion` shows it as a status pill, a blue "Often with “Time” · 58 playlists" chip on cards, and the English sentence under "Why this pick?". Thumbs on such cards are sent to `/feedback` with `source: playlist`.

Measured live: 2.1 s for a recommendation with a theme and a seed (5 s for the first, cold request). 8 of 8 neighbours matched on Deezer for "Time".

### Set it up (each machine)

The index is built from the challenge dataset and **never committed**: it is 274 MB for one playlist file, it lives in `data/` (gitignored), and the repository is public.

```sh
# 1. Dataset (code from https://hackdeezer.unaite.fr/team, valid 3 h)
python download-datasets.py --output dataset            # audio not needed here
# 2. Index
python cooc.py build --playlist-files 1                  # 8 GB laptop: 166 k playlists, 152 s, 274 MB
python cooc.py build                                     # all 7 files (1 M playlists): more coverage, more RAM and disk
# 3. Restart the server: it loads data/cooc/ at start-up
python app.py
```

More playlist files mean more seeds found and better counts. One file already covers 2.8 M tracks.

### Open points

- **Online source: Deezer `trackMix`.** It is Deezer's own "what goes with this track" mix, real time and Track 1 compliant (see `SCHEMA_NOTES.md`). It needs a signed-in user (GraphQL token) and has a high query cost. `recommend(…, neighbors=…)` already accepts any source in the same format (`source: "trackmix"`, tracks with a Deezer `id`, which skips the search step). The exact query shape still has to be confirmed in the playground.
- **Dataset use in Track 1:** to confirm with the staff. If it is not allowed, do not build the index; `trackMix` takes over.

---

## Français

### Ce que c'est

« Les gens qui ont mis ce morceau dans une playlist y ont aussi mis… » On prend le morceau en cours, on cherche toutes les playlists du dataset qui le contiennent, et on compte les autres morceaux de ces playlists. Les plus fréquents sont recommandés.

Exemple, avec 1 fichier de playlists sur 7 indexé :
- **« Time » (Pink Floyd) :** 155 playlists → Another Brick in the Wall (66), Comfortably Numb (64), Stairway to Heaven (58), Money (58)…
- **« Ne me quitte pas » (Brel) :** 203 playlists → La bohème (Aznavour, 77), Mistral gagnant (Renaud, 67), France Gall…

### Pourquoi ça améliore les recommandations (+47 %)

Mesuré hors ligne (`docs/RECOMMENDATION_EVAL.md`, 300 vraies playlists). Le scénario est thème + morceau en cours ; chaque méthode propose 50 morceaux et on compte combien de morceaux cachés de la playlist elle retrouve.

| Méthode | Score | Intervalle 95 % | Recall@50 | NDCG@50 |
| --- | --- | --- | --- | --- |
| thème seul (ce que faisait le produit) | 0,073 | 0,060–0,087 | 0,064 | 0,084 |
| **thème + co-occurrence** | **0,107** | 0,095–0,122 | 0,095 | 0,122 |

Le score passe de 0,073 à 0,107, soit +47 % en relatif, avec des intervalles qui ne se chevauchent pas. Concrètement, sur 40 morceaux cachés, on en retrouve environ 3,8 au lieu de 2,6, et mieux classés.

Pourquoi ça marche :
1. **Un titre de playlist dit peu de chose.** Beaucoup sont génériques (« chill »), personnels (« nanar ») ou ambigus : chercher par les mots du thème ramène des playlists très variées.
2. **Un morceau dit beaucoup :** genre, époque, langue, type d'auditeur.
3. **Les playlists sont homogènes :** les morceaux cachés sont, par construction, « ce qui va avec » le morceau visible.
4. **Le thème et le morceau se trompent différemment.** Les combiner corrige une partie des erreurs de chacun.

Les vecteurs du dataset ont aussi été testés : les collaboratifs n'apportent rien de mesurable, et l'audio dégrade les résultats. Ils ne sont donc pas utilisés.

**Limites.** La co-occurrence reconstruit des playlists, elle ne surprend pas. Elle tire vers le même genre et favorise les morceaux populaires. C'est pourquoi elle est ajoutée **en plus** du thème, et le mode découverte garde des propositions hors du genre.

### Comment ça marche dans le produit

1. **`/recommendations?seed=<id Deezer>`** prend le titre et l'artiste du morceau en cours et les cherche dans l'index. Les noms sont normalisés : les versions comme « (2011 Remaster) » ou « - Remastered » et les featurings sont ignorés.
2. L'index renvoie jusqu'à 40 voisins avec leurs comptes. En mode découverte, les morceaux du même artiste sont écartés d'abord, pour ne pas dépenser d'appels Deezer dessus.
3. **Les 8 premiers voisins sont retrouvés sur Deezer** par recherche (« artiste titre »). Le titre et l'artiste doivent correspondre après normalisation : une reprise par un autre artiste n'est pas retenue. Les morceaux introuvables sont écartés, jamais affichés.
4. **Score :** un voisin ajoute `compte / compte du premier` (de 0 à 1) au score du thème. Un morceau trouvé à la fois par le thème et comme voisin arrive en tête.
5. **Raison vérifiable :** « souvent dans les mêmes playlists que « Time » (58 des 155 playlists du dataset qui le contiennent) ». Elle est aussi fournie en données dans `reason.goes_with` (`source`, `with`, `count`, `total`). Le champ `goes_with` de la réponse indique combien de voisins ont été proposés et retrouvés.
6. **Rien ne casse sans index.** Sans index, ou si le morceau n'y est pas, les recommandations sont exactement les mêmes qu'avant. `warnings` contient alors `neighbors_unavailable`, ou `neighbors_failed` si la source a planté.

`/api/session` renvoie `goesWith: "dataset"` quand l'index est chargé, `null` sinon. `/companion` l'affiche en pastille d'état, ajoute une étiquette bleue « Often with “Time” · 58 playlists » sur les cartes, et la phrase complète sous « Why this pick? ». Les pouces sur ces cartes partent à `/feedback` avec `source: playlist`.

Mesuré en conditions réelles : 2,1 s pour une recommandation avec thème et morceau en cours (5 s pour la première, à froid). 8 voisins sur 8 retrouvés sur Deezer pour « Time ».

### Mise en place (sur chaque machine)

L'index se construit à partir du dataset du challenge et **n'est jamais commité** : il pèse 274 Mo pour un fichier de playlists, il est rangé dans `data/` (ignoré par git), et le dépôt est public.

```sh
# 1. Dataset (code depuis https://hackdeezer.unaite.fr/team, valable 3 h)
python download-datasets.py --output dataset            # l'audio n'est pas nécessaire ici
# 2. Index
python cooc.py build --playlist-files 1                  # portable 8 Go : 166 000 playlists, 152 s, 274 Mo
python cooc.py build                                     # les 7 fichiers (1 M de playlists) : meilleure couverture, plus de RAM et de disque
# 3. Redémarrer le serveur : il charge data/cooc/ au démarrage
python app.py
```

Plus il y a de fichiers de playlists, plus on retrouve de morceaux en cours et plus les comptes sont fiables. Un seul fichier couvre déjà 2,8 millions de morceaux.

### Points ouverts

- **Source en ligne : `trackMix` de Deezer.** C'est le mix « ce qui va avec ce morceau » calculé par Deezer lui-même, en temps réel et conforme à la piste 1 (voir `SCHEMA_NOTES.md`). Il demande un utilisateur connecté (jeton GraphQL), et son coût en quota est élevé. `recommend(…, neighbors=…)` accepte déjà n'importe quelle source au même format (`source: "trackmix"`, morceaux avec un `id` Deezer, ce qui évite l'étape de recherche). Il reste à confirmer la forme exacte de la requête dans le playground.
- **Usage du dataset en piste 1 :** à confirmer avec le staff. S'il n'est pas autorisé, il suffit de ne pas construire l'index : `trackMix` prend le relais.
