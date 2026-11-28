# Learning which strategy works for this listener: Thompson sampling

- [English](#english)
- [Français](#français)

---

## English

### What it is

The product finds tracks in four ways (the bandit's **arms**):

| Arm | Strategy |
| --- | --- |
| `playlist` | Deezer playlists that match the theme of the conversation |
| `mix` | goes with the track playing (dataset co-occurrence, or Deezer `trackMix` later) |
| `artist` | artists named in the conversation, verified in the catalogue |
| `discovery` | cross-genre picks (a bonus on top of the source arm) |

Each arm keeps a count of the listener's reactions: kept (accept, or a preview played past 60 %) and dropped (reject, or a skip before 30 s). On each `/recommendations` call, **one value is drawn per arm** from its Beta distribution, and that arm's part of every track's score is multiplied by it. An arm the listener keeps gets bigger draws and takes more of the list; an arm with few reactions still gets random draws, so it keeps a chance (exploration).

### Why strategies and not tracks

A track is shown once or twice per session, so a bandit per track never collects enough reactions to learn. Track and artist scores already exist for that (`learning.py`). Four arms receive every reaction, so a session of 10 to 30 reactions is enough to move them.

### What it gains: measured offline

Simulation with `eval/bandit_sim.py` (branch `briand-experiment-recommandation`). 300 held-out playlists play listeners: theme = playlist title, track playing = its first track. Each round, a policy picks one track; it counts as a listen if it is in the hidden part of the playlist. Priors are estimated on 300 other playlists.

Listens in a session of 30 picks, paired against today's fixed mix (95 % interval):

| Policy | Listens | Gain over fixed |
| --- | --- | --- |
| fixed mix (today, no learning) | 3.72 | – |
| **Thompson, informed prior** | **3.91** | **+0.20 (+0.01 to +0.41)** |
| Thompson, flat prior | 3.63 | −0.08 (−0.27 to +0.11) |
| Thompson with forgetting (×0.9) | 3.52 | −0.19 (−0.37 to −0.01) |
| random arm | 2.80 | −0.91 |
| best arm, known in hindsight (ceiling) | 4.60 | +0.89 |

Over 100 picks: +0.28 (−0.00 to +0.57) out of 7.9.

**Reading it honestly:**
- The gain is about **+5 %** and borderline significant. The bandit captures about a quarter of what per-listener adaptation could give (the ceiling is +24 %).
- Without prior knowledge (flat prior), it gains nothing. With forgetting, it loses: there are too few reactions to throw any away.
- It does **not** catch "theme-led" listeners (a quarter of playlists, where the theme beats the track playing): about 7 % of picks succeed, so 30 picks give 2 successes, not enough to tell the arms apart.
- The simulated "listen" is a proxy (the hidden part of a playlist). Real accept rates are higher, which gives the bandit more signal. That should help it, but this has not been measured.

So it is presented as **adaptation and explanation**, not as a measured accuracy gain.

### How it works in the product

1. **No feedback, no change.** With no reaction recorded, no value is drawn and the ranking is exactly the fixed one. The response has `bandit: null`.
2. **Credit.** Each track carries `reason.arm`, the arm that contributed most to its score. `/companion` and `/ragam/` send it to `/feedback` as `source`, plus `discovery: true` for cross-genre picks. Before this, dataset co-occurrence picks were credited to `playlist` by mistake.
3. **Update.** `/feedback` adds 1 to the arm's kept or dropped count (a neutral play changes nothing), in the persistent profile and the live session.
4. **Prior.** Each arm's prior is centred on the pooled rate of all arms, with a strength of 10 reactions. An arm nobody reacted to stays at about ×1, neither rewarded nor punished. The offline knowledge (co-occurrence first) is already in the fixed weights of `recommend.py`.
5. **Draw.** The multiplier is `theta / pooled rate`, kept between ×0.25 and ×4. The response's `bandit` field gives this request's multipliers.
6. **Display.** `/profile` → `summary.bandit` gives per arm `kept`, `dropped` and `lift` (posterior mean / pooled rate, 1 = average). `/ragam/` shows it under "How you find music", for example "Goes with the track playing · 3 kept · 0 dropped · ×1.4".
7. **Reset.** `/profile/reset` clears it.

Code: `bandit.py` (about 60 lines), `recommend.py` (`parts`, `arm_of`), `learning.py` (`apply_contract`). Tests: `tests/test_bandit.py`.

### Open points

- Measure it for real during the demo: kept/dropped per arm is in `/profile`.
- When `trackMix` arrives, it lands in the same `mix` arm. No change needed.

---

## Français

### Ce que c'est

Le produit trouve des morceaux de quatre façons (les **bras** du bandit) :

| Bras | Stratégie |
| --- | --- |
| `playlist` | playlists Deezer qui correspondent au thème de la conversation |
| `mix` | va avec le morceau en cours (co-occurrence du dataset, ou `trackMix` de Deezer plus tard) |
| `artist` | artistes cités dans la conversation, vérifiés dans le catalogue |
| `discovery` | propositions hors du genre de départ (un bonus en plus du bras d'origine) |

Chaque bras compte les réactions de l'auditeur : gardés (pouce levé, ou extrait écouté au-delà de 60 %) et écartés (pouce baissé, ou zappé avant 30 s). À chaque appel de `/recommendations`, on **tire une valeur par bras** dans sa loi Beta, et la part de ce bras dans le score de chaque morceau est multipliée par cette valeur. Un bras que l'auditeur garde obtient de meilleurs tirages et prend plus de place dans la liste. Un bras qui a peu de réactions continue d'avoir des tirages au hasard, donc garde sa chance (exploration).

### Pourquoi des stratégies et pas des morceaux

Un morceau est montré une ou deux fois par session : un bandit par morceau n'aurait jamais assez de réactions pour apprendre. Les scores par morceau et par artiste existent déjà pour ça (`learning.py`). Quatre bras reçoivent toutes les réactions, donc une session de 10 à 30 réactions suffit à les faire bouger.

### Ce que ça apporte : mesuré hors ligne

Simulation avec `eval/bandit_sim.py` (branche `briand-experiment-recommandation`). 300 playlists mises de côté jouent des auditeurs : thème = titre de la playlist, morceau en cours = son premier morceau. À chaque tour, une politique propose un morceau. C'est une écoute s'il fait partie de la partie cachée de la playlist. Les priors sont estimés sur 300 autres playlists.

Écoutes sur une session de 30 propositions, comparées par paires au mélange fixe actuel (intervalle à 95 %) :

| Politique | Écoutes | Gain par rapport au fixe |
| --- | --- | --- |
| mélange fixe (aujourd'hui, sans apprentissage) | 3,72 | – |
| **Thompson, prior informé** | **3,91** | **+0,20 (+0,01 à +0,41)** |
| Thompson, prior plat | 3,63 | −0,08 (−0,27 à +0,11) |
| Thompson avec oubli (×0,9) | 3,52 | −0,19 (−0,37 à −0,01) |
| bras au hasard | 2,80 | −0,91 |
| meilleur bras connu après coup (plafond) | 4,60 | +0,89 |

Sur 100 propositions : +0,28 (−0,00 à +0,57) sur 7,9.

**Lecture honnête :**
- Le gain est d'environ **+5 %**, à la limite de la significativité. Le bandit récupère environ un quart de ce que l'adaptation à chaque auditeur pourrait apporter (le plafond est à +24 %).
- Sans connaissance préalable (prior plat), il ne gagne rien. Avec l'oubli, il perd : il y a trop peu de réactions pour en jeter.
- Il **ne repère pas** les auditeurs « guidés par le thème » (un quart des playlists, où le thème bat le morceau en cours). Environ 7 % des propositions réussissent, donc 30 propositions donnent 2 succès, pas assez pour départager les bras.
- L'« écoute » simulée est une approximation (la partie cachée d'une playlist). En vrai, les taux d'acceptation sont plus élevés, ce qui donne plus de signal au bandit. Ça devrait l'aider, mais ce n'est pas mesuré.

On le présente donc comme de **l'adaptation et de l'explication**, pas comme un gain de précision mesuré.

### Comment ça marche dans le produit

1. **Sans retour, rien ne change.** Tant qu'aucune réaction n'est enregistrée, on ne tire rien et le classement est exactement le classement fixe. La réponse contient `bandit: null`.
2. **Attribution.** Chaque morceau porte `reason.arm`, le bras qui a le plus contribué à son score. `/companion` et `/ragam/` l'envoient à `/feedback` comme `source`, plus `discovery: true` pour les propositions hors genre. Avant, les propositions de co-occurrence du dataset étaient attribuées par erreur à `playlist`.
3. **Mise à jour.** `/feedback` ajoute 1 au compte « gardé » ou « écarté » du bras (une écoute neutre ne change rien), dans le profil persistant et dans la session.
4. **Prior.** Le prior de chaque bras est centré sur le taux moyen de tous les bras, avec une force de 10 réactions. Un bras qui n'a reçu aucune réaction reste à environ ×1, ni récompensé ni pénalisé. La connaissance hors ligne (co-occurrence d'abord) est déjà dans les poids fixes de `recommend.py`.
5. **Tirage.** Le multiplicateur vaut `theta / taux moyen`, borné entre ×0,25 et ×4. Le champ `bandit` de la réponse donne les multiplicateurs de la requête.
6. **Affichage.** `/profile` → `summary.bandit` donne par bras `kept`, `dropped` et `lift` (moyenne a posteriori / taux moyen, 1 = dans la moyenne). `/ragam/` l'affiche sous « How you find music », par exemple « Goes with the track playing · 3 kept · 0 dropped · ×1.4 ».
7. **Remise à zéro.** `/profile/reset` l'efface.

Code : `bandit.py` (une soixantaine de lignes), `recommend.py` (`parts`, `arm_of`), `learning.py` (`apply_contract`). Tests : `tests/test_bandit.py`.

### Points ouverts

- Le mesurer pour de vrai pendant la démo : les comptes gardés/écartés par bras sont dans `/profile`.
- Quand `trackMix` arrivera, il ira dans le même bras `mix`. Rien à changer.
