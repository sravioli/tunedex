## Summary

<!-- What changed in groovedex and why. Link related issues: Fixes #123 -->

## Type

- [ ] Bug fix
- [ ] Feature
- [ ] Documentation
- [ ] Other (refactor, CI, chore)

## Details

<!--
Fill in what applies, delete the rest.
- Bug fix: how to reproduce it, and the root cause.
- Feature: new commands, options and settings, including defaults and failure cases.
- Music files: any change to what groovedex moves, replaces or deletes.
-->

## Compatibility

- [ ] Non-breaking
- [ ] Breaking (describe what existing users must do)

## Checklist

- [ ] `uv run pytest` and `uv run ruff check .` pass. A bug fix has a regression test.
- [ ] No music can be lost: files that leave the library go to the `.replaced` folder.
- [ ] The command line and the page behave the same.
- [ ] The README and `docs/` describe the changed commands, settings or behavior.
- [ ] The diff has no keys, tokens, or personal details.
- [ ] Commits follow Conventional Commits.
