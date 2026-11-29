# Delivery

```yaml
host: github
tracker: github-issues
organization: jkcg-learning
project: ragam
board_url: https://github.com/users/jkcg-learning/projects/6
consent: yes
connection: connected
```

`gh auth status` succeeds for the `jkcg-learning` account. This file stores no token.

The agent may update a GitHub issue on `jkcg-learning/ragam`, its status, and the pull-request link. Existing work items for this setup are issues #2 through #7. Do not open a second issue for the same outcome.

Status values are Todo, In Progress, and Done. Done waits until the pull request is on the default branch and its checks are green. A human gate stays an issue for a person.

A pull request that finishes one of these items includes `Refs #N` in the body.

Owner decision, 2026-11-29: `feat/include-voice-service` stays on that branch. Pull request #21 must not be merged to `main`. Do not reopen it to land this work on the default branch.
