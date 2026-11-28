# Prathmesh: learning from the listener

You own `POST /feedback` and `GET /profile`. The other two parts produce a conversation and recommendations. Your job is to make the app **visibly learn**, so the fifth suggestion is better than the first and you can show *why* on screen. Without that, the demo is just a chatbot with a search box.

**Status:** the endpoints are built in [`learning.py`](../learning.py) and registered in `app.py`. Tests are in [`tests/test_learning.py`](../tests/test_learning.py) (`python -m unittest discover -s tests`).

## Routes

All `POST`s go through the kit's checks: `Origin: http://localhost:3000` plus the `X-CSRF-Token` header from `GET /api/session`.

| Route | What it does |
|---|---|
| `POST /feedback` | Records one event. Returns `{ reward, type, profile }` |
| `GET /profile` | Current profile plus a `summary` (needs a session cookie: call `/api/session` first) |
| `POST /profile/reset` | Wipes the profile (demo helper) |

## Events (`POST /feedback`)

| `type` | Sent by | Required fields | Effect |
|---|---|---|---|
| `resonance` | `/chat` (Jyotish) when it extracts one | `resonance: {id, theme, aspect?, scope?, listener_words?, track_id?}` | Adds or updates a resonance (weight starts at 1.0) |
| `mood` | `/voice` (Briand), or the UI when the listener corrects it | `mood: {energy?, positivity?, corrected?}` (0-1) | Updates current mood and the mood history |
| `accept` / `reject` | Recommendation card buttons | — | Reward +1 / −1 |
| `play` | Player, when a track stops or changes | `listened_ms`, `duration_ms` | 60 % or more = listen (+0.5), so a full 30 s preview counts; otherwise under 30 s = skip (−0.5); otherwise 0 |
| `listen` / `skip` | Optional, if the UI decides itself | — | +0.5 / −0.5 |
| `refine` | Voice corrections ("slower", "wider") | `note` | Logged (reward 0) |
| `forget` | "Forget that" | `resonance_id` or `artist` | Deletes it and its events, rather than down-weighting |
| `session_end` | End of the demo session | — | Drops `session`-scope resonances; `lasting` ones stay |

Optional fields on any event:
- `track_id`, `artist_id`: numeric Deezer ids, as in a `/recommendations` track (`id`, `artist.id`)
- `track_title`, `artist`, `artist_fans`
- `resonance_id`: the resonance the pick came from
- `source`: which retrieval route found it. Today `/recommendations` has two: `playlist` (theme playlists) and `artist` (an LLM-suggested artist, when `reason.suggested_artist` is set). `theme | mix | related | llm` are reserved for the GraphQL routes in `SCHEMA_NOTES.md`.

### Link with `/recommendations` (works today)

Every accept, reject or play also updates the session profile that `recommend.py` reads:
- `track_scores[track_id]` moves by the reward.
- `artist_scores[artist_id]` moves by the reward (capped at ±3).
- `exclude` gets the track, so it isn't recommended again.

These three fields are also saved to `data/profiles.json` and copied back into a new session on its first `/feedback`, `/profile` or `/recommendations` call, so they survive a re-login or restart. Tested: a rejected track disappears from the next `/recommendations`, and an accepted artist ranks higher.

**The frontend must send `track_id` and `artist_id` with accept, reject and play events**, or the recommendations won't change. `source`, `resonance_id` and `artist_fans` feed the profile panel (source bars, resonance weights, exploration dial).

## What the reward updates

```json
{
  "resonances": [{ "id": "r1", "theme": "time slipping away", "aspect": "lyrical",
                   "scope": "lasting", "weight": 1.5, "evidence": ["Epitaph"] }],
  "mood": { "energy": 0.3, "positivity": 0.4, "history": [...] },
  "sources": { "theme": 1.25, "mix": 1.0, "related": 1.0, "llm": 1.0 },
  "exploration": 0.6,
  "artists": { "liked": [...], "rejected": [...] },
  "events": [...],
  "summary": { "counts": {...}, "top_resonances": [...], "best_source": "theme" }
}
```

- **Resonance weight** (0 to 3): `+0.5 × reward` on the resonance the pick came from. Accepted tracks are added to its `evidence`.
- **Source weights** (0.1 to 3): `+0.25 × reward`. If the listener keeps rejecting Deezer-mix picks and accepting theme-search ones, Briand's ranking leans towards theme search. **This is the strongest demo moment**, because the app learns *how* to recommend to this person, not just what.
- **Exploration** (0 to 1): accepting an artist with under 50k fans → +0.1, rejecting one → −0.1. Accepting a mainstream artist (over 1M fans) → −0.05. Briand uses it with `fansCount` for the "deeper / wider" dial.
- **Artists:** accept and reject move an artist between `liked` and `rejected`.

## Who reads `GET /profile`

- **Briand (ranking):** `sources`, `exploration`, `artists.rejected`.
- **Jyotish (`/chat`):** `resonances` and `mood`, for lines like "last time it was the lyrics that got you".
- **UI:** everything, especially `summary`.

## Showing it in the demo (half the job)

- A **profile panel** that updates live: resonances as chips with their weights, a bar for each source, the exploration dial.
- A **"why this pick?"** line on each card, for example "theme you liked ×2 · lesser-known artist".
- The **session recap card**: what you discovered about your taste and how your mood moved (`mood.history`).
- If there's time, a **resonance map**: songs as nodes, themes as labelled links.

## Evidence for the pitch (if time allows)

Deezer's `trackMix` works, so for 3-4 people:
1. Show them our picks and Deezer's mix for the same song, without saying which is which.
2. Ask them to rate each set.

One slide with the result.

## Practical notes

- **Storage:** in memory, mirrored to `data/profiles.json`. It survives a server restart and is gitignored, because it's listener data. There is one profile (`default`), since the team shares one Deezer account.
- **Seed the profile:** the team account has no history, so do a short warm-up conversation before the demo, or prepare a profile.
- **Deezer favourites:** writing favourites was never probed, but the "restricted" labels weren't enforced on anything we tried, so `addTrackToFavorite` on accept might work. Test it once; it's a nice extra.

## Try it

After restarting `python app.py`, run this in the browser console on `localhost:3000`:

```js
const { csrf } = await (await fetch('/api/session')).json();
const send = body => fetch('/feedback', { method: 'POST',
  headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf },
  body: JSON.stringify(body) }).then(r => r.json());
await send({ type: 'resonance', track_id: '116914022',
  resonance: { id: 'r1', theme: 'time slipping away', aspect: 'lyrical', scope: 'lasting' } });
console.log(await send({ type: 'accept', track_title: 'Epitaph', artist: 'King Crimson',
  artist_fans: 400000, resonance_id: 'r1', source: 'theme' }));
```

## Next steps

1. Agree the event fields above with Briand and Jyotish.
2. Build the profile panel and the "why this pick?" line in the UI.
3. Hook the player's progress into `play` events.
