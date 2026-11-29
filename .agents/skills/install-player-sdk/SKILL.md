---
name: install-player-sdk
description: Install the private Deezer player SDK into node_modules. Use when /sdk-player.js returns 404 or playback needs @deezer/sdk-player.
---

# Install the player SDK

The package is not in `package.json`. `npm ci` will remove `node_modules/@deezer` if it is only present as an extra install. Run this after `npm ci`, and do not run `npm ci` again unless you repeat this step.

`JFROG_TOKEN` must already be in the shell. Do not write it into `.env`, source files, or the README. Do not print the token.

```sh
npm run sdk:install
```

That runs `scripts/install-sdk.mjs`, which installs `@deezer/sdk-player@8.8.6` and `@deezer/sdk-auth@3.0.2` from the Deezer npm registry with a temporary npmrc. If `JFROG_TOKEN` is missing, the script exits 1 with `Set JFROG_TOKEN to the read-only token supplied by staff, then retry.`

Confirm with `test -f node_modules/@deezer/sdk-player/build/umd/index.js`. The Flask route `/sdk-player.js` serves that file. The Ragam page plays 30-second previews without this SDK.
