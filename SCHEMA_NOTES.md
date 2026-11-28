# Deezer GraphQL (Pipe): schema notes for the companion

Source: introspection of `https://pipe.deezer.com/api` through the kit relay, 28 Nov 2026.
The raw dump (`schema.json`) stays local and is gitignored.

**Read this first.** Most fields in the schema carry one of three access labels:

| Label in schema | Meaning for us |
|---|---|
| *(no label)* or scope `public` / `access-playback-sdk` | Expected to work with our OAuth token |
| `favorite-*-read` scope | Might work: depends on whether our `all` scope includes it |
| "restricted to applications granted with specific access" | Probably refused for our app. **Verify with the probe below before planning on it** |

**Probe result (28 Nov, team account): the "restricted" labels are NOT enforced for our app.** Every probed field returned data with zero errors, including `bpm`, `lyrics`, `relatedTracks` and `userFavorites`. Treat the "Restricted" statuses below as "probably works, test before relying on it". Findings from the probe:

- `Track.bpm` returns `0` for *Time*: the field is reachable but looks unpopulated. Don't rely on BPM.
- `Track.lyrics { id }` returns an id, so lyrics text is likely readable. **Rule for us: lyrics may be used server-side as LLM context to understand themes, but never displayed, quoted, stored or logged.**
- `Track.relatedTracks` works but returned three remasters of the same song. It needs de-duplication by title and artist, and is weak for discovery.
- `Artist.relatedArtist` works well (Roger Waters, David Gilmour, The Doors…), with fan counts.
- `Artist.bio.source` = "Music Story": we can cite it.
- `me.userFavorites` works; the team account has 0 favourites, so no history-based personalisation without seeding it.
- `tracksByLyrics` works. With the query "Pink Floyd Time" it returned *Time* variants, so theme-word queries still need testing.

## Section 5 questions: answers

| Question | Field(s) | Status |
|---|---|---|
| Track search | `search(query) { results { tracks / artists / albums / playlists } }`, `topResult` | Open |
| **Search tracks by lyric words** | `search(query) { results { tracksByLyrics } }` | **Open.** Key for theme-based retrieval (search "time passing", "mortality") without us reading or quoting lyrics |
| Current playing track | No "now playing" query in GraphQL. Our app chooses the track and plays it with the Player SDK, so it already knows the track | Handle in app |
| Track metadata | `track(trackId)` / `tracksByIds`: `title`, `duration`, `popularity`, `releaseDate`, `ISRC`, `isExplicit`, `album`, `contributors` | Open |
| Lyrics | `Track.lyrics`, `lyrics(lyricsId)` (`text`, `synchronizedLines`) | Restricted. Plan the "no lyrics" fallback |
| Audio features | `Track.bpm`, `Track.gain` (no key, energy or valence anywhere) | Restricted. Tempo/energy for the mood dial must come from the LLM or elsewhere |
| Related tracks / radio | `Track.relatedTracks`, `Track.recommendedTracks`, `trackMix`, `rawInfiniteTrackMix`, `artistMix`, `me.flow` | All restricted |
| **Related artists** | `Artist.relatedArtist(first)` | **Open.** Main catalogue-retrieval route |
| Artist context | `Artist.bio { full source }`, `fansCount`, `topTracks`, `albums`, `social`, `picture` | Open. `bio.source` lets us label facts by source |
| Lesser-known discovery | `Artist.fansCount`, `Album.fansCount`, `Track.popularity` | Open |
| Release dates, contributors | `Track.releaseDate`, `Album.releaseDate`, `Track.contributors(roles: [MAIN, FEATURED, COMPOSER, AUTHOR...])` | Open |
| User profile | `me { user { id name } }` | Open |
| Favourites | `me { userFavorites { tracks, artists, albums, playlists } }` | Needs `favorite-*-read` scope. Test |
| Listening history | `me.listeningHistoryRawTracks`, `me.recentlyPlayed`, `me.charts` | Restricted |
| Playlists (read) | `Playlist.tracks` is open, but `Playlist.id/title` and `playlist(id)` are restricted | Mostly restricted |
| Playlists (write), add favourites | `createPlaylist`, `addTracksToPlaylist`, `addTrackToFavorite`... | Restricted. Plan without writes (keep "self-naming playlists" off the ship list) |
| Playback | `Track.media` (token, rights), `tokens`, `permissions` | Open (`access-playback-sdk`). The Player SDK handles this |

## What this means for the MVP

- **Retrieval loop that should work with open fields:**
  1. Resolve the seed track with `search` → `track`, then read its main artist.
  2. Theme candidates: `tracksByLyrics` with 2-4 theme words the LLM pulls from the resonance (for example "years passing", "running out of time").
  3. Sound/scene candidates: `Artist.relatedArtist` → `topTracks`, plus `search` on the LLM's suggested artists, always resolved to a real Deezer ID.
  4. Rank with resonance + mood. Use `fansCount` / `popularity` for the "go deeper / go wider" dial.
  5. Explain using only retrieved fields (bio, release date, contributors). Label everything else "interpretation".
- **The LLM never invents track IDs.** It can suggest artist or track names, but those must come back through `search` before we show or play them.
- **Mood → energy/tempo:** no BPM available. Use the LLM's genre knowledge, and treat tempo claims as interpretation.
- **No lyric quotes**, even if a lyrics field turns out to work. `tracksByLyrics` only returns tracks, which is fine.

## Probe to run (confirms the restricted labels)

Paste into the playground. GraphQL returns partial data plus errors, so a single run shows which fields we actually get.

```graphql
query Probe {
  me { user { id name } userFavorites { estimatedTracksCount } }
  search(query: "Pink Floyd Time") {
    results {
      tracks(first: 1) { edges { node {
        id title popularity releaseDate bpm
        lyrics { id }
        relatedTracks(first: 3) { edges { node { title } } }
        contributors(first: 2) { edges { roles node { ... on Artist {
          id name fansCount bio { source }
          relatedArtist(first: 5) { edges { node { name fansCount } } }
        } } } }
      } } }
      tracksByLyrics(first: 5) { edges { node { title contributors(first: 1) { edges { node { ... on Artist { name } } } } } } }
    }
  }
}
```

Record here which paths came back in `errors`:

- [x] `me.userFavorites`: OK (0 tracks on team account)
- [x] `Track.bpm`: reachable, value 0
- [x] `Track.lyrics`: OK (id returned; text untested)
- [x] `Track.relatedTracks`: OK, but returns remasters of the same song
- [x] `Artist.relatedArtist`: OK
- [x] `tracksByLyrics`: OK

### Probe 2 (theme search, mixes, lyrics metadata)

- **`tracksByLyrics` with theme words** ("running out of time years go by"): works but **leans heavily on titles**. 6 of 8 results were songs *titled* "Running out of time" (Paramore, Tyler, The Creator, Lil Yachty, plus artists with 1 and 527 fans). Only *Non-Stop* (Hamilton) and a *Creep* cover look like real lyric matches. Use short, distinctive phrases, run 2-3 variants, and let the LLM re-rank. Good source of very low-fan artists for the "go wider" dial.
- **`lyrics`**: available for *Time* (33 synchronized lines, `writers`, `copyright`). Text not fetched on purpose. `writers` is a citable fact ("written by Gilmour, Waters, Mason, Wright").
- **`trackMix(trackIds, limit, startWithInputTrack)`**: works. Seeded with *Time*, it returned ~40 tracks (it ignored `limit: 8`), all classic rock: Pink Floyd, Led Zeppelin, King Crimson *Epitaph*, Blue Öyster Cult, Bowie, The Doors… This is Deezer's **sound/genre-similarity baseline**: use it as candidates *and* as the "history-only" comparison in the mini evaluation.
- **`artistMix(artistIds, limit)`**: works (respects `limit`).
- **`me.flow`**: works, but it returns French rap for the team account (no listening history), so it's useless for personalisation.
- **Cost**: `queryCost` was 15,209 for this probe (310 for probe 1), mostly from `trackMix`'s 40 tracks with contributors. We don't know the budget, so keep mix queries lean (ids + titles, then `tracksByIds` for the few we show).

## Retrieval plan (updated)

Candidate pool for each turn, all resolved to real Deezer track IDs:

1. **Sound-similar:** `trackMix([seed])`, or `artistMix([artist])` when the listener talks about the artist.
2. **Theme:** `tracksByLyrics` with 2-3 short phrases the LLM extracts from the resonance.
3. **Scene:** `relatedArtist` → `topTracks`.
4. **LLM ideas:** artist and track names the LLM suggests (e.g. Jacques Brel), resolved through `search`. Drop anything that doesn't resolve.

Then the LLM re-ranks the pool against the resonance and mood. It can read the candidates' lyrics server-side to check theme fit, without quoting them. It picks 2-3 tracks and explains each link, separating facts (writers, year, bio from Music Story, fan count) from interpretation. A "cross-genre" pick should come from sources 2 or 4, because the mix (source 1) stays in-genre by design.
