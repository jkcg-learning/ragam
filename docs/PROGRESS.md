# Progress report

Voice-driven music companion — Unaite × Deezer hackathon, Track 1 (listening personalisation with generative AI). Demo on Sunday 29 Nov 2026, in the afternoon.

[Version française](PROGRESS.fr.md)

**State of `main` at `d45a1bf` (Sat 28 Nov, 16:18).** CI is green (`test` job), and all 50 Python tests and 4 Node tests pass.

## Summary

The full loop is on `main`: the listener speaks → transcription and voice mood → LLM conversation about the track → recommendations, each with a reason checked against Deezer data → spoken reply.

Each piece works on its own against the real Gradium and Deezer APIs. **The whole loop has not been run end to end with a real LLM yet**: the LLM keys still have to be added to the shared setup. The main page also still needs the Deezer player SDK before the chat activates.

## Milestones

| Milestone | Target | Status |
| --- | --- | --- |
| Access unblocked | Sat afternoon | **Mostly done.** OAuth, Simple API and Gradium work. LLM keys and the player SDK are not set up on every machine. |
| Full loop working | Sat evening | **Built, not yet verified end to end** with a real LLM. |
| Feature freeze | Sun noon | Not started |
| Jury demo | Sun afternoon | Not started |

## What is on `main`

| Area | What it does | PR | Owner |
| --- | --- | --- | --- |
| Base kit | OAuth PKCE login, server-side sessions, Pipe GraphQL proxy, signed-media relay, GraphQL playground | upstream | Paul Cailly (kit) |
| Resources | Inventory of what Track 1 gives us and what it is for (EN + FR), `RESOURCES.md` | #1 | Briand |
| Chat | `POST /chat`: an LLM conversation about the playing track over the whole session (OpenAI-compatible API, Groq in practice). Validated JSON: reply, preferences, resonance (theme, aspect, lasting or session), search themes and artists. The prompt separates facts from interpretation and never quotes lyrics. | #9, #11 | Jyothish |
| Voice input | `POST /voice`: WAV → Gradium speech-to-text (French) + a mood vector computed from the audio | #10 | Briand |
| Voice output | `POST /speak`: Gradium text-to-speech, French voice Célestin by default | #10 | Briand |
| Recommendations | `GET /recommendations`: themes → public Deezer playlists → tracks ranked by playlist coverage, with a reason naming the playlists and cross-genre "discovery" against the playing track | #10 | Briand |
| Integration | Mic sends WAV; voice mood goes to `/chat` as a weak hint; like/dislike and search terms go to `session.profile`; artists the LLM names are kept only if the catalogue confirms them; section 6 "Recommandations" on the main page | #12 | Briand |
| Robustness | Misheard artist names fixed against the catalogue (Jack Brel → Jacques Brel); music paused while recording; Deezer quota throttling | #12 | Briand |
| Test tools | `/voice-lab` runs the whole loop without the Deezer player; `DEV_NO_AUTH=1` allows `/chat` without login (off by default) | #12 | Briand |
| Notes | `docs/VOICE_NOTES.md` (EN + FR): measurements, decisions and traps | #12 | Briand |
| Backlog | `docs/BACKLOG.md`, which points to the GitHub Project | #9 | Jyothish |

## API surface

| Route | Purpose | Needs |
| --- | --- | --- |
| `POST /voice?lang=fr` | WAV → `transcript`, `segments`, `mood`, fallback `themes` | Session + CSRF, `GRADIUM_API_KEY` |
| `POST /speak` | Text → WAV | Session + CSRF, `GRADIUM_API_KEY` |
| `POST /chat` | `{text, track, voice_mood?}` → reply, preferences, resonance, search | Deezer login (unless `DEV_NO_AUTH=1`), `LLM_*` keys |
| `GET /recommendations` | `themes`, `artists`, `seed`, `discover`, `mood`, `limit` → ranked tracks with reasons; defaults to the last `/chat` search | Nothing (public Simple API) |
| `GET /catalog/search?q=` | Track search without login | Nothing |
| `GET /voice-lab` | Test page for the whole loop | — |

These come on top of the kit's routes: `/login`, `/callback`, `/api/pipe`, `/api/media`, `/api/token`, `/api/refresh` and `/playground`.

## Verified vs. not verified

**Verified against the real APIs**
- **STT:** exact French transcript of clean speech in 2.3–3.3 s for about 5 s of audio. The browser recording path, run outside the browser, gives the same result.
- **TTS:** 2–3 s per sentence.
- **Recommendations:** 2.9 s for 3 themes and 3 artists. From Pink Floyd's "Time", the themes "le temps qui passe" / "passage of time" / "mortalité" give Jacques Brel, Ludovico Einaudi, Leonard Cohen and Charles Aznavour, all outside rock, each with its reason.
- **Misheard names:** 4 out of 5 real cases are fixed (Jack Brel, Stromay, Gran Perez, Billy Eilish). An invented artist is rejected.
- **CI:** the GitHub Actions `test` job passes on `main`.

**Not verified yet**
- The full loop with a real LLM: voice → `/chat` → recommendations → spoken reply.
- The LLM hints (voice mood, misheard names) with a real model.
- The main page in a browser with the Deezer player SDK installed.
- Mic quality in the room, in demo conditions.

## Known issues and risks

| Issue | Impact | Mitigation |
| --- | --- | --- |
| The main page selects a track only once the player SDK is ready | Without the SDK, the chat stays disabled | Install the SDK (JFrog token from staff), or let chat work on 30 s previews |
| LLM keys not on every machine | `/chat` returns `llm_not_configured` | Share `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` out of band, never in the repo |
| `DEV_NO_AUTH=1` left in a `.env` | `/chat` open without login on that machine | Remove it before the demo |
| Deezer quota (about 50 requests per 5 s) | Two recommendations less than 5 s apart can take 13 s | Throttling and a retry are in place; keep demo turns spaced |
| Broad themes drift ("nostalgie" → throwback hits, "les années qui filent" → 1980s playlists) | Off-topic recommendations | Prompt for themes about meaning, not eras |
| Album-level genres are rough (Brel filed as "Pop") | "Discovery" is approximate | Accept for the demo |
| Mood measures arousal, not emotion | A soft request said fast reads as "énergique" | Weak hint only; the listener's words win |
| Artist names the catalogue cannot find ("Crew Angbin") | Name lost | The LLM is told to fix spellings; choose the track through search |
| No `/feedback` yet | Listening time and skips do not change the ranking | Next step (see below) |
| Lyrics usage rights unknown | Lyrics cannot be used | Not used; the prompt forbids quoting lyrics |

## Next steps, in order for the demo

1. **Run the full loop with a real LLM**, on `/voice-lab` and then on the main page. Fix whatever breaks.
2. **Unblock the main page:** install the player SDK, or let chat work on previews without it.
3. **`POST /feedback`:** listening time and quick skips → `session.profile.track_scores`, so the next list visibly changes.
4. **Prompt tuning with Jyothish:** themes about meaning, not eras.
5. **Demo script:** one song explored, one preference uncovered, one cross-genre discovery with its reason, one skip that changes the list. Also record a fallback video.
6. **Clean up before the demo:** remove `DEV_NO_AUTH`, check `.env` on the demo machine, and rehearse with the room's mic.

Later: streaming STT/TTS to cut latency, and a mood measured relative to the session's first sentence.

## Open backlog on GitHub

From `docs/BACKLOG.md` and the [GitHub Project](https://github.com/users/jkcg-learning/projects/6), all open:

- #2 AGENTS.md engineering contract
- #3 Cursor rule for local Deezer security
- #4 Skill to run the local sample
- #5 Skill to install the player SDK
- #6 Delivery record
- #7 Release record
- #8 Finish endpoint 5 (`/chat` and panel 5) properly

## History

| PR | Merged | Author | Content |
| --- | --- | --- | --- |
| #1 | Sat 14:45 | Briand | Resource inventory |
| #9 | Sat 15:31 | Jyothish | Listening chat (section 5) and backlog |
| #11 | Sat 15:43 | Jyothish | Chat lock released during the LLM call; searchable themes |
| #10 | Sat 15:47 | Briand | Voice input, mood vector, TTS, theme-based recommendations |
| #12 | Sat 16:18 | Briand | Integration: voice → chat → verified recommendations, name fixes, test loop, notes |

## Where to read more

- `RESOURCES.md`: what we have, what it is for, what is missing.
- `docs/VOICE_NOTES.md`: measurements, the mood formula, the name fixing, the Deezer quota, and the `session.profile` contract.
- `README.md`: setup, routes, and the security limits of the kit.
