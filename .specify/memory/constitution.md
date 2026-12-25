# groovedex Constitution

## Core Principles

### I. Music Is Never Lost (NON-NEGOTIABLE)

- A file that an upgrade, `--force`, a dedupe or a removal takes out of a library MUST go to that
  library's `.replaced` folder, and `groovedex replaced --restore` MUST be able to put it back.
- groovedex MUST delete music for good only when the user asks for exactly that and confirms it
  (`--yes` counts as the confirmation). No timer or automatic task may do it.
- An import MUST leave the source files as they were, unless the user chose to move them. Source
  folders deleted from the page MUST go to the trash.
- An interrupted or failed run MUST leave the library usable, and running it again MUST be safe.
- A change to stored data (the beets database, the records next to it, `config.toml`) MUST keep
  existing data readable or migrate it.

Rationale: the library is the user's own collection. A wrong tag can be corrected; a lost file cannot.

### II. beets Is the Engine

- Matching, tagging, file moves, covers, ReplayGain and the library database MUST go through beets.
- Behavior that beets lacks MUST be a plugin in `src/beetsplug/` or code around beets, not a second
  implementation of what beets does. beets itself MUST NOT be forked or patched.
- The beets version MUST stay pinned. An upgrade is a change of its own, with the full test suite run.

Rationale: beets holds years of fixes for messy music files, and groovedex's rules are tuned to it.

### III. One Behavior for the CLI and the Page

- The page MUST make changes to the library through the same commands or functions as the CLI.
  Rules about music MUST NOT exist only in `page.js` or only in `cli.py`.
- A change to a command MUST update every caller in the same change: the page, the systemd timer,
  `qbittorrent-hook.sh`, the README and `docs/`.
- A renamed or removed command MUST print its replacement for at least one released version.
- `groovedex import SOURCE --auto --notify` and `groovedex auto` MUST keep working without a prompt.

Rationale: the page is the main way to use groovedex, and it runs the CLI for its tasks.

### IV. Every Behavior Change Has a Test

- A change in behavior MUST come with a test that fails without it. A bug fix MUST come with a test
  that reproduces the bug.
- Tests MUST NOT use the network, the user's library or the user's configuration.
- `uv run pytest` and `uv run ruff check .` MUST pass before a commit.
- Changes to wording, style or documentation only are exempt from new tests.

Rationale: imports change real files, so mistakes must show up before they reach a library.

### V. Simple First

- A change MUST be the smallest one that fully solves the problem. Options and extension points for
  imagined needs MUST NOT be added.
- Existing code, the standard library or a well-known, maintained package MUST be preferred over new
  code of our own. A new dependency MUST have its reason written in the plan or the commit message, and
  MUST replace more than a few lines.
- Simplicity MUST NOT remove validation of outside input, error handling, accessibility or anything
  that Principle I requires.

Rationale: one person maintains groovedex.

### VI. Accuracy First

- groovedex MUST write or take only what it is sure of by its documented rules: matches, lyrics, covers and
  downloaded songs. Without that proof it MUST leave things as they are and say so.
- A proven result of a lower kind MUST win over a doubtful one of a higher kind. For lyrics: word-synced,
  then line-synced, then plain text, but only lyrics proven to be of that song.
- No option MUST lower the proof that is needed. `--force` means to do the work again, not to check less.
  Only a person who chooses that exact result, such as a release, overrides it.

Rationale: a missing lyric or song is easy to see and to fix. A wrong one stays unnoticed.

## Technical Constraints

- uv manages the Python version, the packages, `uv.lock`, the test runs and the installation. No other
  package tool is used.
- The code is Python, at the versions in `pyproject.toml`. The page is plain HTML, CSS and JavaScript
  without a build step.
- Linux is the supported platform. Support for another one needs a spec of its own.
- The page MUST be reachable from this computer only, and MUST reject requests from other sites.
- Saved keys and tokens MUST NOT appear on the page, in logs or in backups.
- Requests MUST respect the limits of outside services, such as one per second for MusicBrainz.

## Development Workflow

- A new feature, a change to the command line's structure or a change to stored data starts with a
  spec and a plan. The user reviews both before the code is written.
- Bug fixes and small changes go straight to code and tests, without a spec.
- Work is committed straight to `main`, without feature branches and without attribution trailers.
- The README MUST stay a short overview, and `docs/` MUST hold the detail. Both MUST describe the current
  behavior. `UI-LEDGER.md` MUST list where the page differs from its mockups.

## Governance

- This constitution takes precedence over specs, plans and tasks. When one of them conflicts with it,
  either that document changes or the constitution is amended first.
- Every plan MUST check itself against the principles, and MUST give the reason for any exception. The
  user approves exceptions; Principle I has none.
- The user approves every amendment. An amendment changes the version and the date below, and names any
  spec in progress that it affects.
- Versions follow semantic versioning: MAJOR for a principle removed or redefined, MINOR for a new
  principle or section or materially wider rules, PATCH for clarifications.

**Version**: 1.1.1 | **Ratified**: 2026-12-24 | **Last Amended**: 2026-12-25
