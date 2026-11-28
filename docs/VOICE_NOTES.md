# Voice, mood and recommendations — working notes / notes de travail

What we measured, what we decided and why, and the traps we hit. Measured on 2026-11-28 with the real Gradium and Deezer APIs.

- [English](#english)
- [Français](#français)

---

## English

### Pipeline

1. **Mic → WAV**: `public/wav.js` records 24 kHz mono 16-bit WAV. It is used by the main page and by `/voice-lab`.
2. **`POST /voice`**: Gradium STT → `transcript`, plus a mood vector computed from the audio.
3. **`POST /chat`**: the LLM receives the transcript and the mood label. It returns `search.themes` and `search.artists`, and fills `session.profile`.
4. **`GET /recommendations`**: themes → public playlists → ranked tracks; LLM artist names are checked against the catalogue.
5. **`POST /speak`**: Gradium TTS reads the reply aloud.

### Measured latencies

| Step | Time | Notes |
| --- | --- | --- |
| `/voice` (STT, buffered) | 2.3–3.3 s for 5–6 s of speech | Exact French transcript on clean audio |
| `/speak` (TTS, buffered) | 2.0–3.0 s per sentence | Default voice: Célestin `HvE1EoQDBLHnT7wd` |
| `/recommendations`, 3 themes + 3 artists | 2.9 s | |
| Same, sent less than 5 s after another one | 13 s or more | Deezer quota; see below |

Gradium publishes no latency figures, so these are our own measurements. Streaming STT/TTS would cut them; not done yet.

### Gradium

- **Languages:** STT takes `fr`, `en`, `de`, `es`, `pt`, `any`. The catalogue has more than 200 French voices; list them with `voices.get(client, include_catalog=True)`.
- **No emotion output:** Gradium returns text only. There is no emotion, prosody or voice embedding.
- **Streamed WAV header:** Gradium's TTS WAV puts a placeholder frame count (2,147,483,647) in the header. `voice.decode_wav` checks the duration on the frames actually read.
- **Keyword boost is useless:** `json_config.keywords` changed nothing ("Khruangbin" is still "Crew Angbin"). Not used.

### Mic capture

- **WAV only:** `/voice` accepts WAV only. MediaRecorder `audio/webm` gets a 415, and Gradium does not read webm.
- **Music leaks into the mic** and garbles the transcript. `wav.js` pauses every `<audio>`/`<video>` on the page, and the main page pauses the Deezer player.
- **Last word cut:** `wav.js` keeps recording 400 ms after the click.
- **Bluetooth headsets** drop to 8/16 kHz in mic mode, which degrades the transcript a lot. Use the built-in mic.
- **Diagnosis:** `/voice-lab` plays back exactly what was sent and warns when the level is below −38 dB.

When a transcript looks wrong, play back what was sent first. If it sounds bad, the mic is the problem, not the code. Our code is not the cause: a phrase sent through the exact browser path is transcribed word for word.

### Mood vector

It is computed from the audio, not from Gradium. It measures **arousal** (calm ↔ energetic), **not valence** (happy ↔ sad). Thresholds are our own choices, not calibrated.

| Component | Measure | 0 → 1 |
| --- | --- | --- |
| `energy` | Mean loudness of speech frames | −40 dB → −15 dB (depends on mic and distance) |
| `pitch_variation` | Pitch spread, in semitones | 1 → 5 semitones (flat → expressive) |
| `speech_rate` | Words per second of actual speech | 1.5 → 4 words/s |
| `flow` | 1 − share of pauses | 60 % pauses → none |
| `arousal` | 0.35 energy + 0.25 pitch + 0.25 rate + 0.15 flow | Label: `calme` < 0.38 < `neutre` < 0.62 < `énergique` |

- **Used for:** the label adds a "calme" or "énergie" playlist search (weight 0.5) and goes to `/chat` as `voice_mood`.
- **In the prompt:** a weak hint ("acoustic measure, not an emotion; if it contradicts the listener's words, the words win"). We never send the raw numbers.
- **Known limit:** form can contradict content. "Something soft", said fast, comes out `énergique`.
- **Idea, not done:** measure against the listener's first sentence of the session ("calmer than before"), which fixes mic and personal differences.

### Artist and title names

Speech recognition gets names wrong, and this product talks about names all the time.

- **Catalogue resolution:** `/search/artist` tolerates misspellings, then `recommend.best_artist` picks a result. The score is 75 % spelling similarity and 25 % popularity (fans). A name below 60 % similarity is dropped, never guessed. Real cases:

  | Transcribed | Resolved |
  | --- | --- |
  | Jack Brel | Jacques Brel |
  | Stromay | Stromae (not the 3-fan "Stromay") |
  | Gran Perez | Grentperez |
  | Billy Eilish | Billie Eilish |
  | Crew Angbin | not found: Deezer returns nothing |

- **LLM hint:** for spoken messages, `/chat` tells the LLM that names may be misheard and asks for the right spelling in `search.artists`. It is the only fix when Deezer finds nothing. Not checked yet with a real LLM.
- **Visible correction:** the reason text shows it ("« Jack Brel », retrouvé comme Jacques Brel dans le catalogue Deezer").
- **Transcript unchanged:** the shown transcript keeps the mistakes. The correction only applies to recommendations.

### Deezer catalogue (Simple API)

- **Do not use `artist:"…"` search:** it returned a cover by Baptiste Trotignon for "Jacques Brel". We use `/search/artist`, then `/artist/{id}/top`.
- **Quota:** about 50 requests per 5 s. One recommendation used to need close to 50 requests. `Catalog` now throttles to 40 per 5 s and retries once after Deezer's quota error (code 4). We also send fewer calls per request: 4 playlists per theme, and genres for 2× the track limit.
- **Errors come with HTTP 200:** Deezer reports errors, quota included, in the JSON body (`{"error": …}`) with a 200 status.
- **Genres are album-level and rough:** Deezer files Brel's album as "Pop", so "discovery" (genre differs from the seed) is approximate.
- **Every track ID and reason comes from API responses.** An artist the LLM proposes is shown only if the catalogue confirms it.

### Recommendation quality

- **Specific multilingual themes work:** "le temps qui passe", "passage of time" and "mortalité" from Pink Floyd's "Time" give Brel, Einaudi, Cohen and Aznavour, all outside rock.
- **Broad themes drift:** "nostalgie" returns throwback hits. "les années qui filent" lands on "années 80" playlists. The LLM prompt must ask for themes about meaning, not eras.

### `session.profile` contract

Read by `/recommendations`. Written by `/chat` now, and by `/feedback` later.

```
track_scores  {track id: float}    like +1, dislike −1 (later: long listen +, quick skip −)
artist_scores {artist id: float}
exclude       [track id]           already discussed or played
themes        [str]                last /chat search.themes, default query
artists       [str]                last /chat search.artists
mood          str                  last /voice label
```

### First real LLM run (Sat 28 Nov, about 17:00)

The server reads `.env` only at start-up: after adding the `LLM_*` keys, restart it, or `/api/session` keeps `llmReady: false`.

**Input:** "This track unsettles me, it's not just sad. It's time slipping away without you noticing. A bit like Jack Brel songs." The track was Pink Floyd's "Time", with `voice_mood: calme`.

**Result:** answered in 2.2 s.
- The misheard name was fixed by the LLM itself ("Jacques Brel" in `search.artists`).
- The themes are about meaning ("time passing", "unsettling melancholy").

**Prompt problems to fix (Jyothish's prompt):**
- **Wrong sentiment:** `sentiment: dislike` for "unsettles me". Being moved is not disliking, and this lowers the track's score.
- **Voice hint read out:** the reply said "The calm voice… can feel unsettling". The voice hint must stay silent, never be described to the listener.
- **Artist in the themes:** "Jacques Brel style" appeared as a theme. Themes must be about meaning; names belong in `search.artists`.

### Demo page `/companion`

- **One screen:** track being discussed (cover, 30 s preview), mic and conversation, a "Ce que j'ai compris" panel (resonance theme, the listener's words, lyrics/music/emotion, lasting taste vs. current mood, voice energy, the terms searched, corrected names) and recommendation cards.
- **No player SDK needed:** it plays the catalogue's 30 s previews.
- **Short reasons on cards:** reasons show as short chips ("Cité dans la conversation", "« theme » · 2 playlists"). The full sourced sentence stays under "Pourquoi ce choix ?", because the long generated sentences were unreadable in a demo.
- **Every signal goes to Prathmesh's `POST /feedback`** (`learning.py`), which saves it to the long-term profile and updates `session.profile`:
  - thumbs up / down send `accept` / `reject` (±1 on the track and its artist; the track is excluded);
  - every preview sends `play` with the time listened: stopped before 30 s is a skip (−0.5), most of it is a listen (+0.5);
  - after each turn, the page sends the LLM's `resonance` and, for spoken turns, `mood` with the voice energy.
  An early `/reaction` route did the same for thumbs only; it was removed so there is one learning path. Checked in headless Edge before the switch: a thumbs-down on a Brel track removed it, the other Brel track moved down, and a new track came in.
- **Service status:** `/api/session` now returns `llmReady`, `voiceReady` and `chatWithoutLogin`. The page shows them as status pills and a banner.

### Local testing

- **`DEV_NO_AUTH=1` in `.env`:** `/chat` works without a Deezer login. Off by default. **Remove it before the demo.**
- **`/voice-lab`:** runs the whole loop without the Deezer player. It needs `GRADIUM_API_KEY` and, for `/chat`, `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`.
- **Main page:** a track is only "selected" once the Deezer player SDK is ready, so without the SDK the chat stays disabled.
- **Testing on a phone:** the mic needs HTTPS, so use a tunnel.
  - Start `cloudflared tunnel --url http://127.0.0.1:3000` (install it with `winget install Cloudflare.cloudflared`).
  - Start the server with `PUBLIC_ORIGIN=<tunnel URL>` and `TUNNEL_KEY=<16+ random chars>` as environment variables, not in `.env`.
  - Open `<tunnel URL>/companion?key=<TUNNEL_KEY>` once on the phone; an HttpOnly cookie keeps access for 12 h.
  - Without both settings the server rejects any host other than `localhost:3000`.
  - Point the tunnel at `127.0.0.1`, not `localhost`: on Windows `localhost` can resolve to IPv6 and miss the server.
  - Avoid localhost.run: its free domain rotated after a few minutes.
  - Deezer sign-in does not work through a tunnel (its redirect is fixed to `localhost:3000`); use `DEV_NO_AUTH=1` for the test.

### Open items

- [ ] Check the names hint and the mood hint with the real LLM.
- [ ] Streaming STT/TTS to cut latency.
- [ ] Mood relative to the first sentence of the session.
- [ ] Prompt: themes about meaning, not eras.
- [ ] Main page: allow chat without the SDK (30 s previews).
- [ ] `/feedback`: listening time and skips → `track_scores`.

---

## Français

### Chaîne de traitement

1. **Micro → WAV** : `public/wav.js` enregistre du WAV 24 kHz mono 16 bits. Il sert à la page principale et à `/voice-lab`.
2. **`POST /voice`** : STT Gradium → `transcript`, plus un vecteur d'humeur calculé sur l'audio.
3. **`POST /chat`** : le LLM reçoit la transcription et le label d'humeur. Il renvoie `search.themes` et `search.artists`, et remplit `session.profile`.
4. **`GET /recommendations`** : thèmes → playlists publiques → morceaux classés ; les artistes cités par le LLM sont vérifiés dans le catalogue.
5. **`POST /speak`** : la TTS Gradium lit la réponse à voix haute.

### Latences mesurées

| Étape | Temps | Remarques |
| --- | --- | --- |
| `/voice` (STT, non streaming) | 2,3 à 3,3 s pour 5 à 6 s de parole | Transcription française exacte sur un son propre |
| `/speak` (TTS, non streaming) | 2,0 à 3,0 s par phrase | Voix par défaut : Célestin `HvE1EoQDBLHnT7wd` |
| `/recommendations`, 3 thèmes + 3 artistes | 2,9 s | |
| La même, moins de 5 s après une autre | 13 s ou plus | Quota Deezer, voir plus bas |

Gradium ne publie aucun chiffre de latence : ce sont nos propres mesures. Le streaming STT/TTS les réduirait ; pas encore fait.

### Gradium

- **Langues :** la STT accepte `fr`, `en`, `de`, `es`, `pt`, `any`. Le catalogue compte plus de 200 voix françaises ; pour les lister : `voices.get(client, include_catalog=True)`.
- **Pas d'émotion :** Gradium ne renvoie que du texte. Ni émotion, ni prosodie, ni embedding de la voix.
- **En-tête WAV en streaming :** le WAV de la TTS Gradium annonce un faux nombre de trames (2 147 483 647). `voice.decode_wav` vérifie la durée sur les trames réellement lues.
- **Le boost de mots-clés ne sert à rien :** `json_config.keywords` ne change rien (« Khruangbin » reste « Crew Angbin »). Non utilisé.

### Capture micro

- **WAV uniquement :** `/voice` n'accepte que du WAV. Le `audio/webm` de MediaRecorder reçoit une 415, et Gradium ne lit pas le webm.
- **La musique passe dans le micro** et brouille la transcription. `wav.js` met en pause tous les `<audio>`/`<video>` de la page, et la page principale met aussi en pause le lecteur Deezer.
- **Dernier mot coupé :** `wav.js` continue d'enregistrer 400 ms après le clic.
- **Casques Bluetooth :** ils passent à 8/16 kHz en mode micro, ce qui dégrade beaucoup la transcription. Utiliser le micro intégré.
- **Diagnostic :** `/voice-lab` fait réécouter exactement ce qui a été envoyé, et prévient si le niveau est sous −38 dB.

Quand une transcription semble fausse, réécouter d'abord ce qui a été envoyé. Si le son est mauvais, c'est le micro, pas le code. Notre code n'est pas en cause : une phrase envoyée par exactement le même chemin que le navigateur est transcrite mot pour mot.

### Vecteur d'humeur

Il est calculé sur l'audio, pas par Gradium. Il mesure l'**activation** (calme ↔ énergique), **pas la valence** (joyeux ↔ triste). Les seuils sont nos propres choix, non calibrés.

| Composante | Mesure | De 0 à 1 |
| --- | --- | --- |
| `energy` | Volume moyen des tranches où l'on parle | −40 dB → −15 dB (dépend du micro et de la distance) |
| `pitch_variation` | Écart de hauteur de la voix, en demi-tons | 1 → 5 demi-tons (monotone → expressive) |
| `speech_rate` | Mots par seconde de parole effective | 1,5 → 4 mots/s |
| `flow` | 1 − part de pauses | 60 % de pauses → aucune |
| `arousal` | 0,35 energy + 0,25 pitch + 0,25 rate + 0,15 flow | Label : `calme` < 0,38 < `neutre` < 0,62 < `énergique` |

- **Utilisation :** le label ajoute une recherche de playlists « calme » ou « énergie » (poids 0,5), et part à `/chat` sous le nom `voice_mood`.
- **Dans le prompt :** c'est un indice faible (« mesure acoustique, pas une émotion ; si elle contredit les mots de l'auditeur, les mots priment »). On n'envoie jamais les nombres bruts.
- **Limite connue :** la forme peut contredire le fond. « Quelque chose de doux », dit vite, sort `énergique`.
- **Idée, non faite :** mesurer par rapport à la première phrase de l'auditeur dans la session (« plus calme que tout à l'heure »). Cela corrige les écarts de micro et entre personnes.

### Noms d'artistes et de titres

La transcription se trompe sur les noms, et ce produit en parle sans arrêt.

- **Correction par le catalogue :** `/search/artist` tolère les fautes, puis `recommend.best_artist` choisit un résultat. Le score vaut 75 % ressemblance de l'orthographe et 25 % popularité (fans). Un nom sous 60 % de ressemblance est écarté, jamais deviné. Cas réels :

  | Transcrit | Corrigé en |
  | --- | --- |
  | Jack Brel | Jacques Brel |
  | Stromay | Stromae (et non le « Stromay » à 3 fans) |
  | Gran Perez | Grentperez |
  | Billy Eilish | Billie Eilish |
  | Crew Angbin | introuvable : Deezer ne renvoie rien |

- **Consigne au LLM :** pour un message dicté, `/chat` prévient le LLM que les noms peuvent être mal entendus, et lui demande la bonne orthographe dans `search.artists`. C'est le seul recours quand Deezer ne trouve rien. Pas encore vérifié avec un vrai LLM.
- **Correction visible :** la raison l'affiche (« « Jack Brel », retrouvé comme Jacques Brel dans le catalogue Deezer »).
- **Transcription inchangée :** elle garde les fautes. La correction ne s'applique qu'aux recommandations.

### Catalogue Deezer (Simple API)

- **Ne pas utiliser la recherche `artist:"…"` :** pour « Jacques Brel », elle a renvoyé une reprise par Baptiste Trotignon. On passe par `/search/artist`, puis `/artist/{id}/top`.
- **Quota :** environ 50 requêtes par 5 s. Une recommandation en demandait près de 50. `Catalog` se limite maintenant à 40 par 5 s et retente une fois après l'erreur de quota de Deezer (code 4). On envoie aussi moins d'appels par requête : 4 playlists par thème, et les genres pour 2× la limite de morceaux.
- **Erreurs avec un statut HTTP 200 :** Deezer signale ses erreurs, quota compris, dans le JSON (`{"error": …}`), avec un statut 200.
- **Genres au niveau de l'album, et grossiers :** Deezer classe l'album de Brel en « Pop ». La mention « découverte » (genre différent du morceau de départ) est donc approximative.
- **Chaque identifiant de morceau et chaque raison viennent des réponses des API.** Un artiste proposé par le LLM n'est affiché que si le catalogue le confirme.

### Qualité des recommandations

- **Les thèmes précis et multilingues marchent :** « le temps qui passe », « passage of time » et « mortalité », à partir de « Time » de Pink Floyd, donnent Brel, Einaudi, Cohen et Aznavour, tous hors du rock.
- **Les thèmes larges dérivent :** « nostalgie » renvoie des tubes rétro, et « les années qui filent » tombe sur des playlists « années 80 ». Le prompt du LLM doit demander des thèmes de sens, pas des époques.

### Contrat de `session.profile`

Lu par `/recommendations`. Écrit par `/chat` aujourd'hui, et par `/feedback` plus tard.

```
track_scores  {id morceau: float}   j'aime +1, je n'aime pas −1 (plus tard : longue écoute +, skip rapide −)
artist_scores {id artiste: float}
exclude       [id morceau]          déjà discuté ou écouté
themes        [str]                 derniers search.themes de /chat, requête par défaut
artists       [str]                 derniers search.artists de /chat
mood          str                   dernier label de /voice
```

### Premier vrai test du LLM (samedi 28 novembre, vers 17 h)

Le serveur ne lit `.env` qu'au démarrage : après avoir ajouté les clés `LLM_*`, il faut le redémarrer, sinon `/api/session` garde `llmReady: false`.

**Entrée :** « This track unsettles me, it's not just sad. It's time slipping away without you noticing. A bit like Jack Brel songs. » Le morceau était « Time » de Pink Floyd, avec `voice_mood: calme`.

**Résultat :** réponse en 2,2 s.
- Le nom mal transcrit a été corrigé par le LLM lui-même (« Jacques Brel » dans `search.artists`).
- Les thèmes portent sur le sens (« time passing », « unsettling melancholy »).

**Défauts du prompt à corriger (prompt de Jyothish) :**
- **Mauvais sentiment :** `sentiment: dislike` pour « ça me trouble ». Être touché n'est pas ne pas aimer, et ça baisse le score du morceau.
- **Indice de voix énoncé :** la réponse disait « The calm voice… can feel unsettling ». L'indice de voix doit rester discret, jamais décrit à l'auditeur.
- **Artiste dans les thèmes :** « Jacques Brel style » est apparu comme thème. Les thèmes doivent porter sur le sens ; les noms vont dans `search.artists`.

### Page de démo `/companion`

- **Un seul écran :** le morceau dont on parle (pochette, extrait de 30 s), le micro et la conversation, un panneau « Ce que j'ai compris » (thème qui résonne, mots de l'auditeur, paroles / musique / émotion, goût durable ou envie du moment, énergie de la voix, termes cherchés, noms corrigés) et les cartes de recommandations.
- **Pas besoin du SDK du lecteur :** elle joue les extraits de 30 s du catalogue.
- **Raisons courtes sur les cartes :** elles s'affichent en étiquettes courtes (« Cité dans la conversation », « « thème » · 2 playlists »). La phrase complète et sourcée reste sous « Pourquoi ce choix ? », car les longues phrases générées étaient illisibles en démo.
- **Chaque signal part vers `POST /feedback` de Prathmesh** (`learning.py`), qui l'enregistre dans le profil durable et met à jour `session.profile` :
  - les pouces envoient `accept` / `reject` (±1 sur le morceau et son artiste ; le morceau est exclu) ;
  - chaque extrait envoie `play` avec la durée écoutée : arrêté avant 30 s, c'est un skip (−0,5) ; écouté presque en entier, c'est une écoute (+0,5) ;
  - après chaque échange, la page envoie la `resonance` trouvée par le LLM et, pour un message dicté, `mood` avec l'énergie de la voix.
  Une première route `/reaction` faisait la même chose pour les pouces seulement ; elle a été retirée pour garder un seul chemin d'apprentissage. Vérifié dans Edge sans interface avant le changement : un pouce baissé sur un titre de Brel l'a retiré, l'autre titre de Brel a reculé, et un nouveau titre est arrivé.
- **État des services :** `/api/session` renvoie maintenant `llmReady`, `voiceReady` et `chatWithoutLogin`. La page les affiche en pastilles et dans un bandeau.

### Tests en local

- **`DEV_NO_AUTH=1` dans `.env` :** `/chat` marche sans connexion Deezer. Désactivé par défaut. **À retirer avant la démo.**
- **`/voice-lab` :** fait toute la boucle sans le lecteur Deezer. Il faut `GRADIUM_API_KEY` et, pour `/chat`, `LLM_BASE_URL`, `LLM_API_KEY` et `LLM_MODEL`.
- **Page principale :** un titre n'est « choisi » qu'une fois le SDK du lecteur Deezer prêt. Sans SDK, le chat reste grisé.
- **Tester sur téléphone :** le micro exige du HTTPS, il faut donc un tunnel.
  - Lancer `cloudflared tunnel --url http://127.0.0.1:3000` (installation : `winget install Cloudflare.cloudflared`).
  - Lancer le serveur avec `PUBLIC_ORIGIN=<adresse du tunnel>` et `TUNNEL_KEY=<16+ caractères aléatoires>` en variables d'environnement, pas dans `.env`.
  - Ouvrir une fois `<adresse du tunnel>/companion?key=<TUNNEL_KEY>` sur le téléphone ; un cookie HttpOnly garde l'accès 12 h.
  - Sans ces deux réglages, le serveur refuse toute adresse autre que `localhost:3000`.
  - Faire pointer le tunnel vers `127.0.0.1`, pas `localhost` : sous Windows, `localhost` peut viser l'IPv6 et rater le serveur.
  - Éviter localhost.run : son adresse gratuite a changé au bout de quelques minutes.
  - La connexion Deezer ne marche pas par un tunnel (son retour est fixé à `localhost:3000`) ; utiliser `DEV_NO_AUTH=1` pour le test.

### À faire

- [ ] Vérifier la consigne sur les noms et l'indice d'humeur avec le vrai LLM.
- [ ] STT/TTS en streaming pour réduire la latence.
- [ ] Humeur relative à la première phrase de la session.
- [ ] Prompt : des thèmes de sens, pas des époques.
- [ ] Page principale : permettre le chat sans SDK (extraits de 30 s).
- [ ] `/feedback` : temps d'écoute et skips → `track_scores`.
