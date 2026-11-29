# Release

```yaml
current: 1.1.1
source: package.json
voice_package: 0.1.0
source_voice: backend-voice-service/pyproject.toml
next: unset
tag: none
```

`package.json` already says `1.1.1`. The voice package already says `0.1.0`. The owner chose not to cut a release from this pass. No tag was created.

The next change reads this file and asks which bump the release is before any tag. Patch is a fix only, minor is new behavior an existing install can take, and major is a break. The agent does not choose the number.

A release waits for an accepted release issue, green CI on the default branch, and no open Do now issue the owner included in that version. The published MIT license stays in force for this version. A license-text change blocks a release until that review is accepted.
