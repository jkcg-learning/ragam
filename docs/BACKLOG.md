# Backlog

Deferred. Do not do these while playback is the active task.

GitHub Issues is not connected: `gh` for `jkcg-learning` has an invalid token. These items stay in this file until that login works.

- [ ] Add `AGENTS.md` with the localhost-only contract, verified commands, and the agent sandbox rule. No new container.
- [ ] Add `.cursor/rules/deezer-local-security.mdc` for the host check, CSRF, PKCE, and the signed MP3 allowlist.
- [ ] Add `.agents/skills/run-local-sample/SKILL.md` for the venv, `python app.py`, and both test commands.
- [ ] Add `.agents/skills/install-player-sdk/SKILL.md` for `npm run sdk:install` with `JFROG_TOKEN` kept out of git.
- [ ] Add `docs/DELIVERY.md` after the tracker and update consent are chosen.
- [ ] Add `docs/RELEASE.md` from `1.1.1`. Do not pick a bump and do not create a tag.
- [ ] Endpoint 5, `POST /chat` and the player panel **5. Réagir pendant l'écoute**. Finish it properly without changing login, search, playback, the media relay, or the GraphQL playground. While a track is playing, typed feedback goes to `POST /chat` and returns a reply plus preferences (sentiment, mood, artists, notes) for the whole signed-in session. **Parler** only calls `POST /voice`, which belongs to someone else. Do not call `POST /feedback`.

Out of scope unless asked: relicensing the published MIT grant, OpenTelemetry, an always-on agent, extra IDE copies of the README, and docstring or lint gates.
