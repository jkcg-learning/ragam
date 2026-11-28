# Jyotish: your part of the build (conversation, frontend, pitch)

## The idea in one line

A voice companion for the song you're playing. You tell it why a track hits you, it works out what resonates (lyrics, sound or emotion) and how you're feeling, then recommends other tracks that share that resonance, with the reason for each.

Pitch contrast: *Deezer's mix gives you songs that sound like the track; we give you songs that feel like what it meant to you.*

## Who does what

| Who | Blocks | Routes |
|---|---|---|
| Briand | Voice (mic → Gradium speech-to-text, mood estimate, text-to-speech), catalogue search | `POST /voice`, `GET /recommendations` |
| **Jyotish** | **LLM conversation about the song, extracting what the listener cares about, frontend, pitch** | **`POST /chat` + the UI** |
| Prathmesh | Learning from the user: logging listens and skips, updating the profile | `POST /feedback`, `GET /profile` |

## What already works

- The repo is the Deezer **Python** starter kit (Flask, `app.py`). Deezer login, the GraphQL relay and a full-track player all work on `localhost:3000` with the team Premium account.
- We tested the Deezer API, and every field we need works. Details are in [`SCHEMA_NOTES.md`](../SCHEMA_NOTES.md).
- Facts you can use in conversation:
  - artist bio (source: "Music Story")
  - songwriters (for example, *Time* was written by Gilmour, Waters, Mason and Wright)
  - release date
  - artist fan count, which lets you say "lesser-known"
- Lyrics are also available from the API. **Rule: lyrics can go to the LLM as background so it understands the song's themes, but they're never shown, quoted, stored or logged.**

## Your LLM: Groq (free)

1. Sign up at console.groq.com → API Keys → Create. It's free and needs no card.
2. Add these lines to `.env` in the repo root. `.env` is gitignored, so never commit it and never paste the key in chat.

   ```
   LLM_BASE_URL=https://api.groq.com/openai/v1
   LLM_API_KEY=your-key
   LLM_MODEL=llama-3.3-70b-versatile
   ```

3. Groq uses the same API format as OpenAI, so use the `openai` Python package with `base_url` set to the Groq URL. If Groq's limits become a problem, we can switch provider by changing `.env` only.
4. The free tier limits requests per minute, so keep prompts short and don't call it in loops.

## What `POST /chat` does

1. **Holds the conversation about the current song.** It asks short follow-ups ("is it the words or the sound?"), handles interruptions ("wait, what's that about?") and keeps replies to one or two sentences, because they'll be spoken aloud.
2. **Reads back the mood and lets the listener correct it.** Briand's `/voice` sends a mood estimate (energy, positivity), and you turn it into something like "you sound a bit drained, is that right?". If the listener corrects it, their answer wins.
3. **Extracts the "resonance"**, the core object of the app. Ask Groq for JSON output so it's reliable:

   ```json
   {
     "track_id": "116914022",
     "aspect": "lyrical | musical | emotional",
     "theme": "time slipping away without direction",
     "listener_words": "it feels disturbing, not just sad",
     "scope": "lasting | session"
   }
   ```

   `scope` separates lasting taste from passing mood: not every remark is a permanent preference.

4. **Turns the resonance into search inputs for Briand:** 2-3 short lyric-theme phrases (for example "running out of time"), plus a few artist ideas (for example Jacques Brel). Briand checks every idea against Deezer search, so the LLM never invents a track ID.
5. **Explains the picks.** When Briand returns 2-3 tracks, the LLM writes one reason for each, keeping **facts** (taken from Deezer data) separate from **interpretation** (labelled as such).

## Proposed contract (agree it with Briand and Prathmesh before writing code)

```
POST /chat
in:  { message, track_id, mood: {energy, positivity}, history: [...], profile?: {...} }
out: { reply, resonance: {...} | null, mood_readback?: "...",
       search: { phrases: [...], artists: [...] } | null }
```

`/chat` reads Prathmesh's `GET /profile`, so it can say things like "last time it was the lyrics that got you…".

## Frontend

Extend the kit's page in `public/` (`index.html`, `app.js`, `styles.css`), or replace it. It needs:

- a now-playing card and the player (already exists)
- a mic button and conversation bubbles
- a mood chip that the listener can correct
- recommendation cards: track, reason, and facts and interpretation tagged separately, with accept and reject buttons (these feed Prathmesh's `/feedback`)
- a session recap card at the end

Show the playback state clearly: the music pauses while the companion speaks.

## Pitch (6 minutes, cut to 4 if needed)

1. Hook: "In an age of infinite music, we want to make listening meaningful again."
2. The problem: recommendations feed consumption, not appreciation.
3. Live demo, about 3 minutes:
   - play *Time*
   - say it feels heavy
   - name what hits you
   - get a cross-genre pick with its reason
   - interrupt it, and say "too slow, I need to focus"
   - end on the recap card
4. How it works: resonance plus mood, grounded in Deezer data, facts kept separate from interpretation.
5. Evidence: our picks vs Deezer's own track mix for the same song.
6. Value for listeners, artists and Deezer.

**Record a backup video of the demo on Sunday morning** in case live voice fails in the hall.

## Timeline

- **Today by about 18:00:** `/chat` returns a reply and a resonance for a hardcoded track. You can test it with typed text before the voice side is ready.
- **Evening:** connected to Briand's routes, the UI showing recommendation cards.
- **Sunday 11:00:** freeze the code and record the backup video.
- **Sunday 12:00:** submission deadline (link plus a short description in the Discord submissions channel). Late submissions aren't evaluated.

## Rules

- Never commit `.env`, tokens or keys, and keep them out of screenshots.
- Don't quote lyrics anywhere.
- Don't publish Deezer data.
