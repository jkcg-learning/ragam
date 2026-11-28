# Rapport d'avancement

Compagnon musical piloté par la voix — hackathon Unaite × Deezer, piste 1 (personnalisation de l'écoute par l'IA générative). Démo le dimanche 29 novembre 2026, l'après-midi.

[English version](PROGRESS.md)

**État de `main` au commit `d45a1bf` (samedi 28 novembre, 16 h 18).** La CI est verte (job `test`), et les 50 tests Python et les 4 tests Node passent.

## En bref

La boucle complète est sur `main` : l'auditeur parle → transcription et humeur de la voix → conversation avec le LLM sur le morceau → recommandations, chacune avec une raison vérifiée dans les données Deezer → réponse lue à voix haute.

Chaque morceau marche séparément avec les vrais Gradium et Deezer. **La boucle entière n'a pas encore tourné de bout en bout avec un vrai LLM** : les clés LLM restent à ajouter à la configuration commune. La page principale a aussi toujours besoin du SDK du lecteur Deezer pour activer le chat.

## Jalons

| Jalon | Prévu | État |
| --- | --- | --- |
| Accès débloqués | Sam. après-midi | **Presque fait.** OAuth, Simple API et Gradium marchent. Les clés LLM et le SDK du lecteur ne sont pas installés sur toutes les machines. |
| Boucle complète | Sam. soir | **Construite, pas encore vérifiée de bout en bout** avec un vrai LLM. |
| Gel des fonctionnalités | Dim. midi | Pas commencé |
| Démo devant le jury | Dim. après-midi | Pas commencée |

## Ce qui est sur `main`

| Domaine | Ce que ça fait | PR | Responsable |
| --- | --- | --- | --- |
| Kit de base | Connexion OAuth PKCE, sessions côté serveur, relais GraphQL Pipe, relais des médias signés, playground GraphQL | amont | Paul Cailly (kit) |
| Ressources | Inventaire de ce que la piste 1 nous donne et à quoi ça sert (EN + FR), `RESOURCES.md` | #1 | Briand |
| Chat | `POST /chat` : conversation avec un LLM sur le morceau en cours, sur toute la session (API compatible OpenAI, Groq en pratique). JSON validé : réponse, préférences, résonance (thème, aspect, durable ou du moment), thèmes et artistes à chercher. Le prompt sépare les faits de l'interprétation et ne cite jamais de paroles. | #9, #11 | Jyothish |
| Entrée vocale | `POST /voice` : WAV → transcription Gradium (français) + vecteur d'humeur calculé sur l'audio | #10 | Briand |
| Sortie vocale | `POST /speak` : synthèse vocale Gradium, voix française Célestin par défaut | #10 | Briand |
| Recommandations | `GET /recommendations` : thèmes → playlists Deezer publiques → morceaux classés selon les playlists qui les contiennent, avec une raison qui cite ces playlists, et une mention « découverte » quand le genre diffère du morceau en cours | #10 | Briand |
| Intégration | Le micro envoie du WAV ; l'humeur de la voix part à `/chat` comme indice faible ; « j'aime / je n'aime pas » et les termes de recherche vont dans `session.profile` ; les artistes cités par le LLM ne sont gardés que si le catalogue les confirme ; section 6 « Recommandations » sur la page principale | #12 | Briand |
| Robustesse | Noms d'artistes mal transcrits corrigés par le catalogue (Jack Brel → Jacques Brel) ; musique coupée pendant l'enregistrement ; limitation du débit pour le quota Deezer | #12 | Briand |
| Outils de test | `/voice-lab` fait toute la boucle sans le lecteur Deezer ; `DEV_NO_AUTH=1` permet `/chat` sans connexion (désactivé par défaut) | #12 | Briand |
| Notes | `docs/VOICE_NOTES.md` (EN + FR) : mesures, décisions et pièges | #12 | Briand |
| Backlog | `docs/BACKLOG.md`, qui renvoie au projet GitHub | #9 | Jyothish |

## Les routes

| Route | Rôle | Il faut |
| --- | --- | --- |
| `POST /voice?lang=fr` | WAV → `transcript`, `segments`, `mood`, `themes` de repli | Session + CSRF, `GRADIUM_API_KEY` |
| `POST /speak` | Texte → WAV | Session + CSRF, `GRADIUM_API_KEY` |
| `POST /chat` | `{text, track, voice_mood?}` → réponse, préférences, résonance, recherche | Connexion Deezer (sauf avec `DEV_NO_AUTH=1`), clés `LLM_*` |
| `GET /recommendations` | `themes`, `artists`, `seed`, `discover`, `mood`, `limit` → morceaux classés avec leurs raisons ; à défaut, reprend la dernière recherche de `/chat` | Rien (Simple API publique) |
| `GET /catalog/search?q=` | Recherche de titres sans connexion | Rien |
| `GET /voice-lab` | Page de test de toute la boucle | — |

Elles s'ajoutent aux routes du kit : `/login`, `/callback`, `/api/pipe`, `/api/media`, `/api/token`, `/api/refresh` et `/playground`.

## Vérifié / pas encore vérifié

**Vérifié avec les vraies API**
- **Transcription :** texte français exact sur une parole claire, en 2,3 à 3,3 s pour environ 5 s d'audio. Le chemin d'enregistrement du navigateur, rejoué hors navigateur, donne le même résultat.
- **Synthèse vocale :** 2 à 3 s par phrase.
- **Recommandations :** 2,9 s pour 3 thèmes et 3 artistes. À partir de « Time » de Pink Floyd, les thèmes « le temps qui passe », « passage of time » et « mortalité » donnent Jacques Brel, Ludovico Einaudi, Leonard Cohen et Charles Aznavour, tous hors du rock, chacun avec sa raison.
- **Noms mal transcrits :** 4 cas réels sur 5 corrigés (Jack Brel, Stromay, Gran Perez, Billy Eilish). Un artiste inventé est écarté.
- **CI :** le job GitHub Actions `test` passe sur `main`.

**Pas encore vérifié**
- La boucle complète avec un vrai LLM : voix → `/chat` → recommandations → réponse vocale.
- Les indices donnés au LLM (humeur de la voix, noms mal entendus) avec un vrai modèle.
- La page principale dans un navigateur, avec le SDK du lecteur installé.
- La qualité du micro dans la salle, en conditions de démo.

## Problèmes connus et risques

| Problème | Conséquence | Contournement |
| --- | --- | --- |
| La page principale ne choisit un titre qu'une fois le SDK du lecteur prêt | Sans SDK, le chat reste grisé | Installer le SDK (jeton JFrog du staff), ou faire marcher le chat avec les extraits de 30 s |
| Clés LLM absentes sur certaines machines | `/chat` répond `llm_not_configured` | Partager `LLM_BASE_URL`, `LLM_API_KEY` et `LLM_MODEL` hors du dépôt, jamais dans le code |
| `DEV_NO_AUTH=1` oublié dans un `.env` | `/chat` accessible sans connexion sur cette machine | Le retirer avant la démo |
| Quota Deezer (environ 50 requêtes par 5 s) | Deux recommandations à moins de 5 s d'écart peuvent prendre 13 s | Limitation du débit et nouvelle tentative en place ; espacer les échanges pendant la démo |
| Les thèmes trop larges dérivent (« nostalgie » → tubes rétro, « les années qui filent » → playlists années 80) | Recommandations hors sujet | Demander au LLM des thèmes de sens, pas des époques |
| Genres approximatifs, au niveau de l'album (Brel classé « Pop ») | La mention « découverte » est approximative | Acceptable pour la démo |
| L'humeur mesure l'énergie de la voix, pas une émotion | Une demande douce dite vite sort « énergique » | Simple indice ; les mots de l'auditeur priment |
| Noms d'artistes introuvables dans le catalogue (« Crew Angbin ») | Nom perdu | Le LLM est prié de corriger l'orthographe ; choisir le titre par la recherche |
| Pas encore de `/feedback` | Le temps d'écoute et les skips ne changent pas le classement | Prochaine étape (voir plus bas) |
| Droits d'usage des paroles inconnus | Impossible d'utiliser les paroles | Pas utilisées ; le prompt interdit de les citer |

## Prochaines étapes, dans l'ordre pour la démo

1. **Faire tourner la boucle complète avec un vrai LLM**, sur `/voice-lab` puis sur la page principale. Corriger ce qui casse.
2. **Débloquer la page principale :** installer le SDK du lecteur, ou faire marcher le chat sans lui, avec les extraits.
3. **`POST /feedback` :** temps d'écoute et skips rapides → `session.profile.track_scores`, pour que la liste suivante change visiblement.
4. **Réglage du prompt avec Jyothish :** des thèmes de sens, pas des époques.
5. **Scénario de démo :** un morceau exploré, une préférence qui émerge, une découverte hors du genre avec sa raison, un skip qui change la liste. Enregistrer aussi une vidéo de secours.
6. **Nettoyer avant la démo :** retirer `DEV_NO_AUTH`, vérifier le `.env` de la machine de démo, et répéter avec le micro de la salle.

Plus tard : transcription et synthèse en streaming pour réduire la latence, et une humeur mesurée par rapport à la première phrase de la session.

## Backlog ouvert sur GitHub

D'après `docs/BACKLOG.md` et le [projet GitHub](https://github.com/users/jkcg-learning/projects/6), tout est encore ouvert :

- #2 Contrat d'ingénierie AGENTS.md
- #3 Règle Cursor pour la sécurité Deezer en local
- #4 Skill pour lancer l'exemple en local
- #5 Skill pour installer le SDK du lecteur
- #6 Registre de livraison
- #7 Registre de version
- #8 Finir proprement l'endpoint 5 (`/chat` et le panneau 5)

## Historique

| PR | Fusionnée | Auteur | Contenu |
| --- | --- | --- | --- |
| #1 | Sam. 14 h 45 | Briand | Inventaire des ressources |
| #9 | Sam. 15 h 31 | Jyothish | Chat pendant l'écoute (section 5) et backlog |
| #11 | Sam. 15 h 43 | Jyothish | Verrou du chat libéré pendant l'appel au LLM ; thèmes cherchables |
| #10 | Sam. 15 h 47 | Briand | Entrée vocale, vecteur d'humeur, synthèse vocale, recommandations par thèmes |
| #12 | Sam. 16 h 18 | Briand | Intégration : voix → chat → recommandations vérifiées, correction des noms, boucle de test, notes |

## Pour aller plus loin

- `RESOURCES.md` : ce que nous avons, à quoi ça sert, ce qui manque.
- `docs/VOICE_NOTES.md` : mesures, formule de l'humeur, correction des noms, quota Deezer et contrat de `session.profile`.
- `README.md` : installation, routes et limites de sécurité du kit.
