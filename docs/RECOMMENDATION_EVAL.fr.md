# Évaluation des recommandations — protocole et résultats

[English version](RECOMMENDATION_EVAL.md)

**La question :** les vecteurs du dataset (collaboratifs et audio) recommandent-ils mieux que ce que fait le produit aujourd'hui (thème → playlists publiques → morceaux) ? Et si oui, vaut-il la peine de relier les morceaux Deezer à ceux du dataset pour que le produit s'en serve ?

**La réponse (provisoire) :** non pour les vecteurs. En revanche, tenir compte du **morceau en cours** améliore nettement les recommandations : +47 %.

## Résultats du 28 novembre 2026

Machine de 8 Go, 300 vraies playlists, 1 fichier de playlists sur 7, 981 s. Commande : `--playlist-files 1 --sample 300 --audio`.

**Scénario « thème + morceau en cours »**, notre cas d'usage. Le score est la moyenne harmonique de NDCG@50 et Recall@50, les métriques de la piste 2.

| Méthode | Score | Intervalle 95 % |
| --- | --- | --- |
| thème + co-occurrence + vecteurs collaboratifs | 0,110 | 0,097–0,124 |
| **thème + co-occurrence du morceau en cours** | **0,107** | 0,095–0,122 |
| co-occurrence seule | 0,103 | 0,089–0,119 |
| thème + co-occurrence + collaboratifs + audio | 0,101 | 0,088–0,114 |
| thème + vecteurs collaboratifs | 0,074 | 0,062–0,085 |
| **thème seul (version hors ligne de notre système actuel)** | **0,073** | 0,060–0,087 |
| vecteurs collaboratifs seuls | 0,035 | 0,027–0,043 |
| popularité seule (plancher) | 0,012 | 0,009–0,016 |
| vecteurs audio seuls | 0,006 | 0,004–0,009 |

**Les deux autres scénarios :**
- **thème seul :** le titre arrive en tête (0,075). Les vecteurs collaboratifs le font baisser (0,062).
- **5 morceaux, sans titre :** la co-occurrence est la meilleure méthode (0,120), devant co-occurrence + vecteurs (0,110), les vecteurs seuls (0,045) et l'audio seul (0,007).

## Ce que ça veut dire

1. **Le vrai gain vient du morceau en cours.** Ajouter « les morceaux qui apparaissent dans les mêmes playlists que lui » fait passer le score de 0,073 à 0,107. Les intervalles ne se chevauchent pas : le gain est réel, pas du bruit.
2. **Les vecteurs collaboratifs n'apportent rien de mesurable.** 0,110 contre 0,107, avec des intervalles qui se chevauchent largement. Seuls, ils font deux fois moins bien que le thème, alors qu'ils sont probablement avantagés : ils ont sans doute été appris sur ces mêmes playlists.
3. **Les vecteurs audio dégradent les résultats.** Seuls, ils font moins bien que la popularité, et les ajouter fait baisser le mélange (0,101 contre 0,110). Deux morceaux qui se ressemblent par le son ne sont pas forcément dans les mêmes playlists. La réduction de 1 024 à 128 dimensions coûte peut-être un peu, mais ne peut pas expliquer un score sous le plancher.

## Décision

- **Ne pas construire la correspondance Deezer ↔ dataset pour les vecteurs.** Le gain est nul, et le temps manque au hackathon.
- **Ajouter à `/recommendations` la co-occurrence du morceau en cours.**

**Question ouverte : d'où viennent ces co-occurrences en production ?**
- **Les playlists du dataset :** il faut relier le morceau en cours par titre et artiste. C'est faisable, à condition que le dataset soit autorisé en piste 1 (à confirmer avec le staff).
- **Un « mix » Deezer du morceau,** si l'API GraphQL en propose un : les notes de Prathmesh (`SCHEMA_NOTES.md`) mentionnent `trackMix`. On pourrait le comparer avec le même protocole.

## Limites, pour ne pas sur-interpréter

- **Échantillon partiel :** 1 fichier de playlists sur 7, et 300 playlists de test. Les intervalles le prennent en compte.
- **Vecteurs limités :** seuls les morceaux présents dans au moins 2 playlists d'entraînement ont été chargés, pour tenir dans 8 Go. C'est un léger handicap pour les méthodes à vecteurs.
- **Audio réduit** de 1 024 à 128 dimensions par projection aléatoire.
- **Biais en faveur des vecteurs :** ils ont probablement été appris sur ces playlists. Ils ont perdu malgré cet avantage, donc la conclusion tient.
- **Pas encore de vérification sans biais :** le classement officiel de la piste 2.

## Le protocole

On reconstruit des playlists cachées. De vraies playlists du dataset jouent le rôle des auditeurs. Chaque méthode n'en voit qu'une partie, propose 50 morceaux, et on compte combien de morceaux cachés elle retrouve.

| Scénario | Ce que la méthode voit | Ce que ça représente dans le produit |
| --- | --- | --- |
| `title` | le titre de la playlist | le thème dit par l'auditeur |
| `title+1` | le titre + le premier morceau | le thème + le morceau en cours. **C'est notre cas d'usage exact.** |
| `tracks5` | les 5 premiers morceaux, sans titre | un historique d'écoute, sans conversation |

- **Playlists de test :** tirées au hasard avec une graine fixe, parmi les playlists de 10 à 200 morceaux qui ont un titre.
- **Pas de fuite :** tous les index (popularité, titres, co-occurrences) sont construits **sans** les playlists de test.
- **Playlists de contrôle exclues :** les 512 playlists de contrôle de provenance du challenge ne sont jamais chargées.
- **Incertitude :** chaque score est accompagné d'un intervalle à 95 % (bootstrap, 1 000 tirages). Deux méthodes dont les intervalles se chevauchent ne sont pas départagées.

| Méthode | Comment elle classe |
| --- | --- |
| `popular` | les morceaux les plus fréquents (plancher) |
| `title` | les playlists au même titre ou aux mots communs, puis on compte leurs morceaux. **Version hors ligne de notre système.** |
| `cooc` | les morceaux qui partagent des playlists avec les morceaux connus |
| `collab` | les plus proches voisins dans le vecteur collaboratif (128 dimensions) |
| `audio` | pareil avec le vecteur audio |
| `a+b+…` | fusion des classements par rangs réciproques (RRF) |
| `live` | le vrai `recommend()` sur l'API Deezer, relié au dataset par titre + artiste (option `--live N`) |

## Refaire ou compléter l'analyse

```sh
git switch briand-experiment-recommandation
python -m pip install -r requirements.txt pyarrow duckdb
# dataset : code depuis https://hackdeezer.unaite.fr/team (valable 3 h)
python download-datasets.py --output dataset --include-audio
python -X utf8 eval/evaluate.py --playlist-files 1 --sample 300 --audio      # ce qui a été fait (8 Go, 16 min)
python -X utf8 eval/evaluate.py --playlist-files 0 --sample 2000 --audio --min-count 1 --audio-dims 0   # complet (~32 Go, plusieurs heures)
```

Les résultats arrivent dans `eval/results/results-<heure>.md`. C'est ce fichier qu'il faut renvoyer.
