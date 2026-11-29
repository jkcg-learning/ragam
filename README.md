# Unaite × Deezer — starter Python

Une application locale pour démarrer votre prototype : connexion Deezer avec OAuth et PKCE, requêtes GraphQL via Pipe et lecteur audio facultatif. Python 3.10 ou plus récent suffit pour le serveur. Node.js 22.18 ou plus récent et npm servent à construire le client vocal et à installer le Player SDK facultatif.

## Démarrer

Récupérez vos identifiants dans [Mes accès équipe](https://unaite.deezer.events/redeem) avec le code privé remis par le staff. Vous pouvez télécharger un `.env` prêt à placer à la racine du kit ; dans ce cas, ignorez la commande `cp` ci-dessous pour ne pas l’écraser.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend-deezer/requirements.txt
cp .env.example .env
```

Sous Windows, activez l'environnement avec `.venv\Scripts\activate`.

Renseignez `DEEZER_CLIENT_ID` dans `.env` avec l'identifiant OAuth remis à votre équipe. Si vous utilisez le lecteur, renseignez également `DEEZER_APP_ID` avec l'identifiant d'application fourni. Aucun secret client n'est nécessaire pour ce flux PKCE.

La redirection OAuth à enregistrer auprès de Deezer est exactement :

```text
http://localhost:3000/callback
```

```sh
python backend-deezer/app.py
```

Ouvrez [http://localhost:3000](http://localhost:3000). Le nom `localhost` et le port `3000` sont obligatoires. Ne lancez pas le starter TypeScript sur le même port en même temps.

Cliquez sur la connexion Deezer, autorisez votre application, puis lancez une recherche dans l'interface. Pour adapter les requêtes GraphQL, modifiez `frontend-webapp/app.js`. Les droits du compte et les autorisations accordées à l'application déterminent les données et la lecture disponibles.

### Voix en direct dans Ragam

Pour [Ragam](http://localhost:3000/ragam/), installez le client WebRTC et construisez le module navigateur avec `npm ci && npm run build:voice` avant d'installer le SDK Deezer facultatif. Activez `RAGAM_LIVE_VOICE=1` et définissez un `VOICE_SERVICE_TOKEN` dédié (16 caractères minimum) dans le `.env` à la racine. Le même fichier sert au backend Deezer et au service vocal. Les identifiants Gradium et LLM de cette conversation appartiennent au service Pipecat.

Lancez les deux processus depuis la racine du dépôt, chacun dans son terminal. `Ctrl+C` arrête alors le processus de ce terminal. Une seule ligne avec `&` ne le fait pas : elle laisse le backend Deezer en arrière-plan.

Une fois, pour le service vocal :

```sh
python3 -m venv backend-voice-service/.venv
backend-voice-service/.venv/bin/python -m pip install -r backend-voice-service/requirements.txt
```

Terminal 1, API Deezer et pages sur le port 3000 :

```sh
.venv/bin/python backend-deezer/app.py
```

Terminal 2, voix sur `127.0.0.1:7861`. Le répertoire courant doit rester la racine, pour que le service lise le `.env` partagé :

```sh
PYTHONPATH=backend-voice-service/src backend-voice-service/.venv/bin/python -m realtime_voice
```

Connectez-vous à Deezer, choisissez un morceau et cliquez sur le micro. Le micro reste ouvert pendant les changements de morceau. Cliquez sur **End voice** ou appuyez sur Échap pour le fermer. Le morceau reste en lecture à volume réduit pendant la conversation, puis retrouve son volume après la réponse. En cas de panne du service vocal, la lecture reste disponible. Les anciens parcours de test vocal sont accessibles séparément.

Pour vérifier le parcours de découverte, suivez le [test d'acceptation manuel](docs/DISCOVERY_ACCEPTANCE.md).

## Lecteur audio facultatif

La connexion et les requêtes Pipe fonctionnent sans le SDK. Le paquet privé `@deezer/sdk-player` doit être installé séparément depuis le registre officiel Deezer, avec les accès JFrog fournis pendant l'événement. Exportez votre jeton dans la variable d'environnement `JFROG_TOKEN` de votre terminal, puis lancez :

```sh
npm run sdk:install
```

Renseignez les identifiants Deezer dans `.env` et gardez le jeton JFrog dans l'environnement du terminal. Ne copiez jamais ce jeton dans le code, le README ou un dépôt. Le serveur expose uniquement le fichier UMD installé du lecteur à `/sdk-player.js`. Le paquet privé n'est pas redistribué dans ce dépôt ou ses archives.

## Adapter le prototype

- `app.py` : session, OAuth, renouvellement des jetons et proxy Pipe.
- `frontend-webapp/app.js` : interactions de l'interface et lecteur.
- `frontend-webapp/index.html` et `frontend-webapp/styles.css` : présentation.
- `backend-deezer/` : API Deezer sur le port 3000.
- `backend-voice-service/` : service vocal Pipecat sur le port 7861.
- `frontend-webapp/` : pages servies par le backend Deezer, dont Ragam sur `/ragam/`.
- `tests/test_app.py` : tests d'intégration avec réponses Deezer simulées.

Le navigateur appelle `POST /api/pipe` avec un objet `{ "query": "…", "variables": {} }`. Le serveur transmet la requête uniquement à `https://pipe.deezer.com/api`, avec le jeton de la session. Les erreurs GraphQL d'une réponse HTTP réussie sont conservées pour aider au développement ; les erreurs de transport sont remplacées par un identifiant fixe.

Tous les POST, y compris la connexion et la déconnexion, vérifient l'origine `http://localhost:3000` et le jeton CSRF reçu via `GET /api/session`. Le navigateur transmet ce jeton dans `X-CSRF-Token` ; le formulaire de connexion utilise aussi le champ `csrf`.

## Sessions et limites

Les jetons sont conservés dans la mémoire du serveur, avec un cookie de session HttpOnly/SameSite=Lax. Après la connexion, l'identifiant de session et le jeton CSRF changent. L'état OAuth est utilisable une seule fois pendant dix minutes. Une session dure au maximum douze heures et disparaît au redémarrage du serveur. Le serveur accepte jusqu'à 1 000 sessions simultanées ; au-delà, la création d'une session renvoie HTTP 503 jusqu'à ce qu'une place soit libérée.

Le serveur renouvelle le jeton trente secondes avant son expiration lors d'un appel protégé, et sérialise les renouvellements par session. Un échec de renouvellement demande une nouvelle connexion. Pour le Player SDK, `/api/token` remet le jeton d'accès au navigateur : l'interface le garde uniquement en mémoire. Aucun jeton de renouvellement n'est envoyé au navigateur.

Les corps entrants sont limités à 64 Kio et les réponses JSON Deezer à 1 Mio. Les appels sortants ont un délai de vingt secondes et refusent les redirections HTTP. Les journaux d'accès sont désactivés pour éviter d'écrire le code OAuth de la callback.

Ce serveur de développement écoute uniquement sur l'interface locale et utilise un seul processus. Pour un hébergement public, il faut adapter HTTPS, les cookies, la configuration des origines/redirections, la persistance partagée des sessions et le serveur HTTP. Ne publiez pas `.env`, `.npmrc`, `node_modules` ou des jetons.

## Erreur TLS sur macOS

Si Python renvoie `CERTIFICATE_VERIFY_FAILED`, vérifiez les certificats de votre installation Python. Avec l’installateur officiel python.org pour macOS, lancez `Install Certificates.command` dans le dossier `/Applications/Python 3.x/` correspondant à votre version, puis redémarrez le serveur. Conservez la vérification TLS active.

## Vérifier

```sh
python -m unittest discover -s tests -v
```

Les tests ne nécessitent ni compte ni identifiants Deezer et ne contactent pas le réseau. Ils couvrent notamment PKCE, état OAuth et rejeu, expiration et rotation des sessions, CSRF/origine/hôte, isolation des utilisateurs, renouvellement simultané, erreurs GraphQL et limites de taille. Un vrai parcours OAuth et une vraie lecture doivent être vérifiés avec les identifiants et droits de votre équipe.

Flask est fixé à la version [3.1.3](https://pypi.org/project/Flask/3.1.3/).

### Relais audio local

Le relais audio exige une session connectée et le jeton CSRF. Il accepte uniquement les URL HTTPS signées de fichiers MP3 sous `cdnt-stream.dzcdn.net/media/`, conserve les plages `Range`, refuse les redirections et ne transmet aucun cookie ni jeton OAuth au CDN. Chaque réponse est limitée à 32 Mio et le délai réseau à 30 secondes. Les URL signées restent en mémoire ; ne les journalisez pas.

## Voix et recommandations

Ajoutez `GRADIUM_API_KEY` dans `.env`. `GRADIUM_VOICE_ID` est facultatif : par défaut, la voix française Célestin. Page de test : [localhost:3000/voice-lab](http://localhost:3000/voice-lab).

| Route | Entrée | Sortie |
| --- | --- | --- |
| `POST /voice?lang=fr` | WAV PCM 16 bits, mono ou stéréo, 8 à 48 kHz, 60 s maximum (`Content-Type: audio/wav`) | `transcript`, `segments`, `mood` (`label` calme / neutre / énergique, `vector`, `features`), `themes` (repli par mots-clés) |
| `POST /speak` | `{"text": "…"}`, 1 000 caractères maximum | Audio WAV (Gradium TTS) |
| `GET /recommendations` | `themes=a,b` ou `q=texte libre`, et facultativement `seed=<id du morceau>`, `mood`, `discover=1`, `limit` (20 maximum) | `tracks` classés, chacun avec `reason.text` et les playlists Deezer qui le justifient, plus `discovery` et `genres` |

Les POST exigent l'origine et le jeton CSRF, comme les autres routes. L'humeur vient de l'audio (volume, hauteur, débit, pauses) : elle estime l'énergie de la voix, pas une émotion. La dernière humeur est gardée dans la session et ajoute une recherche « calme » ou « énergie », avec un poids réduit. `/feedback` et `/chat` peuvent remplir `session.profile` (`track_scores`, `artist_scores`, `exclude`), lu par `/recommendations` ; le contrat est décrit dans `recommend.py`. Les morceaux et les raisons viennent uniquement de la Simple API Deezer (`api.deezer.com`).

### Évaluation en ligne

Avec Python 3.11 ou plus récent, les dépendances Deezer incluent DeepEval et Phoenix. Dans un troisième terminal, depuis la racine :

```sh
PHOENIX_HOST=127.0.0.1 PHOENIX_TELEMETRY_ENABLED=false .venv/bin/phoenix serve
```

Mettez `RAGAM_ONLINE_EVAL=1` dans `.env`. Le juge est Ollama en local (`ollama serve`, modèle `RAGAM_EVAL_MODEL`, par défaut `llama3.2`). Relancez ensuite le backend Deezer. Chaque `/recommendations` réussi est noté en arrière-plan (respect de la tâche, cohérence, plus deux contrôles de code). Les cas apparaissent dans Phoenix sur [http://127.0.0.1:6006](http://127.0.0.1:6006), projet `ragam-recommendations`. Ces textes ne vont pas dans les traces de requête. `/feedback` reste le score de comportement.

## « Va avec le morceau en cours » (co-occurrence)

`/recommendations?seed=<id Deezer>` ajoute les morceaux qui partagent le plus de playlists avec le morceau en cours. Mesuré hors ligne : +47 % par rapport au thème seul. Il faut un index construit à partir du dataset du challenge, rangé dans `data/cooc/` et jamais commité : `python cooc.py build --playlist-files 1`, puis redémarrer le serveur. Sans index, rien ne change. Détails et chiffres : [docs/COOCCURRENCE.md](docs/COOCCURRENCE.md).

## GraphQL Playground

Après la connexion dans la sample app, ouvrez [localhost:3000/playground](http://localhost:3000/playground). L’éditeur utilise la même session OAuth et le relais local : aucun jeton à copier. Choisissez un exemple (profil, artistes, permissions ou introspection), modifiez la requête et ses variables JSON, puis cliquez sur **Exécuter**. La réponse complète affiche aussi les erreurs GraphQL et le statut HTTP. Une seule opération est prise en charge par requête. L’introspection peut être refusée selon les droits de l’API.

Aucun historique ni résultat n’est enregistré. Les mutations peuvent modifier le compte connecté. Le code public ne contient aucun accès d’équipe. Tests de l’éditeur : `npm run test:playground` (Node 22.18+).
