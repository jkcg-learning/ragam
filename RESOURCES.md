# Resources / Ressources

Voice-driven music companion — Unaite × Deezer hackathon, Track 1 (28–29 Nov 2026).

- [English](#english)
- [Français](#français)

---

## English

**Assumption:** Track 1 gives access to the Deezer APIs only, not to the Track 2 dataset (embeddings, lyrics extracts). This is not confirmed yet: ask the staff.

### What we have

| Resource | What it is for | Impact on the project | Status |
| --- | --- | --- | --- |
| Python sample kit (this repo) | OAuth PKCE login, server-side sessions, proxy to the Pipe GraphQL API, audio relay, GraphQL playground | The backend foundation is done: we add our own REST endpoints (`/voice`, `/chat`, `/recommendations`, `/feedback`) on top | Working |
| OAuth user token (PKCE, scope `all`) | Calls on behalf of the signed-in listener: GraphQL, playback | Needed for everything user-specific and for playback | Working |
| Client credentials | Simple API calls from the server, without a user session | Catalogue lookups in the background (search, metadata) | In `.env`, server only |
| Pipe GraphQL API | Catalogue search, track media for the player | Track IDs shown in the app come from here, never from the LLM | Search confirmed; history, favourites and lyrics to check in the playground |
| GraphQL playground (`localhost:3000/playground`) | Explore the schema with the signed-in session | Tells us which fields really exist (lyrics, history…) | Available after sign-in |
| Player SDK (`@deezer/sdk-player`, private) | Full-track playback, play/pause/volume, queue | We always know the current track and can time listening and skips (implicit feedback) | Needs JFrog access from the staff |
| 30 s previews (`preview` field) | Fallback playback without the SDK | Enough for the demo and for measuring skips | Verified |
| Public Simple API: tracks and albums | Title, artist, album, duration, ISRC, gain, popularity, preview; genres at album level | Facts the companion can state, and the genre we move away from for cross-genre discovery | Verified; BPM is often 0 |
| Public Simple API: playlist search | Public playlists by title (`/search/playlist?q=mélancolie` returns 300) | Replaces the dataset: playlist titles become the "intent space" ("chill", "passage of time"…), in any language | Verified |
| Public Simple API: related artists and artist radio | Similar artists and tracks (`/artist/{id}/related`, `/artist/{id}/radio`) | Candidate tracks and a "familiar" baseline to compare our discoveries against | Verified |
| Gradium STT | Real-time speech-to-text over WebSocket, French supported, semantic end-of-turn detection | The listener talks naturally; we know when they have finished | Documented; latency not published, to measure |
| Gradium TTS | Streaming voice responses | The companion answers out loud | Documented; French voice to confirm |

### What we don't have

| Missing | Impact | Workaround |
| --- | --- | --- |
| Hackathon API reference (password-protected) | SDK events, history, favourites and lyrics are not verified | Get the event password, then run introspection in the playground |
| Voice emotion or prosody (not in Gradium) | No "mood vector" out of the box | Compute energy, pitch and speaking rate from the raw audio; optional for the demo |
| Audio features (energy, valence, mood) | No musical description of tracks | Rely on what the listener says, and on playlist titles |
| Lyrics, and the right to use them | Can't analyse metaphors from the text | Look for a lyrics field in Pipe and ask the staff about usage; until then, discuss the listener's own interpretation |
| Sources for artist context and influences | Facts about intent or influences would come from LLM memory | Label clearly: facts come from the APIs, interpretations are presented as such |
| Current track in the Deezer app | We can't see what the phone is playing | Play tracks in our own player |
| LLM | Needed for dialogue, theme extraction and explanations | To choose as a team |

### How the pieces fit

1. The listener speaks → Gradium STT → transcription.
2. The LLM talks about the current track and extracts **themes** and **preferences** (stable tastes vs. current mood) as JSON.
3. Themes become **playlist searches** in several languages → candidate tracks returned by the API.
4. Tracks are ranked by how many thematic playlists contain them, away from the starting genre.
5. Each recommendation shows a **verifiable reason** ("in 4 playlists about the passage of time, in French and English").
6. Listening time, skips and accept/reject buttons update the ranking.
7. The answer is spoken back through Gradium TTS.

---

## Français

**Hypothèse :** la piste 1 donne accès aux API Deezer uniquement, pas au dataset de la piste 2 (embeddings, extraits de paroles). Ce n'est pas encore confirmé : à demander au staff.

### Ce que nous avons

| Ressource | À quoi ça sert | Impact sur le projet | Statut |
| --- | --- | --- | --- |
| Kit Python (ce dépôt) | Connexion OAuth PKCE, sessions côté serveur, relais vers l'API GraphQL Pipe, relais audio, playground GraphQL | La base du backend est faite : on ajoute nos propres routes REST (`/voice`, `/chat`, `/recommendations`, `/feedback`) | Fonctionne |
| Jeton utilisateur OAuth (PKCE, scope `all`) | Appels au nom de l'auditeur connecté : GraphQL, lecture | Nécessaire pour tout ce qui est personnel et pour la lecture | Fonctionne |
| Client credentials | Appels à la Simple API depuis le serveur, sans session utilisateur | Recherches dans le catalogue en arrière-plan (recherche, métadonnées) | Dans `.env`, serveur uniquement |
| API GraphQL Pipe | Recherche dans le catalogue, média des morceaux pour le lecteur | Les identifiants de morceaux affichés viennent d'ici, jamais du LLM | Recherche confirmée ; historique, favoris et paroles à vérifier dans le playground |
| Playground GraphQL (`localhost:3000/playground`) | Explorer le schéma avec la session connectée | Dit quels champs existent vraiment (paroles, historique…) | Disponible après connexion |
| Player SDK (`@deezer/sdk-player`, privé) | Lecture des titres complets, lecture/pause/volume, file d'attente | On connaît toujours le morceau en cours et on peut mesurer l'écoute et les skips (retour implicite) | Accès JFrog à demander au staff |
| Extraits de 30 s (champ `preview`) | Lecture de secours sans le SDK | Suffisant pour la démo et pour mesurer les skips | Vérifié |
| Simple API publique : morceaux et albums | Titre, artiste, album, durée, ISRC, gain, popularité, extrait ; genres au niveau de l'album | Les faits que le compagnon peut énoncer, et le genre dont on s'éloigne pour les découvertes | Vérifié ; BPM souvent à 0 |
| Simple API publique : recherche de playlists | Playlists publiques par titre (`/search/playlist?q=mélancolie` en renvoie 300) | Remplace le dataset : les titres de playlists deviennent l'« espace d'intentions » (« chill », « le temps qui passe »…), dans toutes les langues | Vérifié |
| Simple API publique : artistes proches et radio d'artiste | Artistes et morceaux similaires (`/artist/{id}/related`, `/artist/{id}/radio`) | Morceaux candidats, et une base « familière » à comparer avec nos découvertes | Vérifié |
| Gradium STT | Transcription en temps réel par WebSocket, français pris en charge, détection sémantique de fin de tour | L'auditeur parle naturellement ; on sait quand il a fini | Documenté ; latence non publiée, à mesurer |
| Gradium TTS | Réponses vocales en streaming | Le compagnon répond à voix haute | Documenté ; voix française à confirmer |

### Ce que nous n'avons pas

| Manque | Impact | Contournement |
| --- | --- | --- |
| Référence de l'API du hackathon (protégée par mot de passe) | Événements du SDK, historique, favoris et paroles non vérifiés | Obtenir le mot de passe de l'événement, puis lancer l'introspection dans le playground |
| Émotion ou prosodie de la voix (absentes de Gradium) | Pas de « vecteur d'humeur » tout fait | Calculer l'énergie, la hauteur et le débit à partir de l'audio brut ; optionnel pour la démo |
| Caractéristiques audio (énergie, valence, humeur) | Pas de description musicale des morceaux | S'appuyer sur ce que dit l'auditeur et sur les titres de playlists |
| Paroles, et le droit de les utiliser | Impossible d'analyser les métaphores à partir du texte | Chercher un champ paroles dans le Pipe et demander les règles au staff ; en attendant, discuter de l'interprétation de l'auditeur |
| Sources sur le contexte et les influences des artistes | Ces faits viendraient de la mémoire du LLM | Distinguer clairement : les faits viennent des API, les interprétations sont présentées comme telles |
| Morceau en cours dans l'app Deezer | On ne voit pas ce que joue le téléphone | Lire les morceaux dans notre propre lecteur |
| LLM | Nécessaire pour le dialogue, l'extraction des thèmes et les explications | À choisir en équipe |

### Comment les pièces s'assemblent

1. L'auditeur parle → STT Gradium → transcription.
2. Le LLM discute du morceau en cours et extrait des **thèmes** et des **préférences** (goûts durables / envie du moment) en JSON.
3. Les thèmes deviennent des **recherches de playlists** dans plusieurs langues → morceaux candidats renvoyés par l'API.
4. Les morceaux sont classés selon le nombre de playlists thématiques qui les contiennent, en s'éloignant du genre de départ.
5. Chaque recommandation affiche une **raison vérifiable** (« présent dans 4 playlists sur le temps qui passe, en français et en anglais »).
6. Le temps d'écoute, les skips et les boutons accepter / refuser modifient le classement.
7. La réponse est lue à voix haute par le TTS Gradium.
