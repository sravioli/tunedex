# Implementation Plan: Setup screen on the page

**Branch**: none, lands on `main` | **Date**: 2026-12-24 | **Spec**: [spec.md](./spec.md)

## Summary

The page can run without a library. It then serves one screen, and refuses everything else. The screen saves through
`groovedex config` and `groovedex auto`, as Settings does. The list of helper programs and the check of slskd move out of
the questions of `setup.py` into two functions that the terminal and the page share.

## Technical Context

**Language/Version**: Python as in `pyproject.toml` (>= 3.11.5), managed by uv; plain JavaScript without a build step

**Primary Dependencies**: those of 0.5.0. No new one

**Storage**: `config.toml`, no new setting and no change of format

**Testing**: pytest with the folders and made-up programs of `tests/conftest.py`; `page.js` in Node for its output; ruff

**Target Platform**: Linux desktop, one user

**Project Type**: command-line tool with a local web page

**Performance Goals**: the setup screen within 1 second of opening the page (SC-005)

**Constraints**: page on 127.0.0.1 only; keys never leave the server nor appear among arguments; the check of slskd gives up
after 10 seconds of silence

**Scale/Scope**: one screen, one new request, about 150 changed lines without tests

## Constitution Check

*Checked against version 1.1.0, before the research and again after the design.*

| Principle | Result | How the plan keeps it |
|---|---|---|
| I. Music Is Never Lost | Pass | Only settings change. Without a library, every request that touches music is refused |
| II. beets Is the Engine | Pass | Not concerned |
| III. One Behavior for the CLI and the Page | Pass | Saving runs `config` and `auto`. Both checks are functions of `setup.py`, used by the terminal and the page |
| IV. Every Behavior Change Has a Test | Pass | Tests come first in each story |
| V. Simple First | Pass | Reuses the fields, saving and messages of Settings. One new request, no new module |
| VI. Accuracy First | Pass | Not concerned |

No exceptions.

## Project Structure

### Documentation (this feature)

```text
specs/002-setup-screen/
├── spec.md
├── plan.md              # This file
├── research.md          # Decisions
├── data-model.md        # What the page gets
├── quickstart.md        # How to check that it works
├── contracts/
│   └── page.md          # The requests of the screen
└── tasks.md             # From /speckit-tasks
```

### Source Code (repository root)

```text
src/groovedex/
├── cli.py               # `ui` and plain `groovedex` open the page without a library
├── setup.py             # missing_programs() and slskd_problem(), used by the questions and the page
├── ui.py                # A Site without a library: its state, what it refuses, how it gets one
└── page/
    ├── page.js          # The setup screen; the fields it shares with Settings
    └── page.css         # Only if the fields of Settings do not fit
tests/
├── test_setup.py        # The two shared functions; plain `groovedex` after "no"
├── test_config.py       # Its wrong values become a list that test_page.py uses too
├── test_page.py         # Start, state, refusals, saving, the check of slskd
└── test_accessibility.py  # The names of the buttons, the screen in Node
README.md, CHANGELOG.md, UI-LEDGER.md
```

**Structure Decision**: the present flat package stays, without a new module.

## Design

**Start.** `ui_command` passes no library on if none is named or set, and neither `--source` nor `--old` was given.
`ui.run` and `ui.Site` take `library: Path | None`. If a page without a library runs already, `shown_at` finds an
empty library, and groovedex opens that page.

**Without a library.** `Site.library` and what follows from it are `None`. `Handler` lets only the files of the page,
`/api/state`, `/api/settings` and `/api/slskd` through ([contracts/page.md](./contracts/page.md)). This is one check
before the requests are told apart, so a new request cannot forget it. `watch_downloads` waits until there is a library.

**Getting one.** `save_settings` and `follow_settings` both end in `use_settings`, which sets the library. It also starts
the queue if there was no library before. So a library set in a terminal works the same.

**The screen.** `draw()` shows it whenever `state.setup` is there, whatever the address, with an empty navigation. It
uses `field`, the `set-` names of Settings, and `part` and `secret`, which move out of `general()`. So `saveSettings` and
the reading of the form stay the same. When `state.setup` goes, `load()` sets the address to the Inbox or the Library.
While the screen shows, `look()` loads the state every 5 seconds instead of asking for the running task, so a library set
in a terminal is noticed. "Check again" is `load()`: what was typed is in `form` and stays.

**If only the automatic import fails**, the server has saved the settings and answers with an error that says both. The
page then loads the state too, and goes on to the normal view with that message open.

## Complexity Tracking

No violations.
