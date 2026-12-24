# Implementation Plan: CLI as a standalone tool and the engine of the page

**Branch**: none, stages land on `main` | **Date**: 2026-12-24 | **Spec**: [spec.md](./spec.md)

## Summary

The CLI gets one clear command structure and a machine-readable mode (`--json`). The page then runs every
changing action and long task through it, and its own copies of those actions go. beets stays the engine.
Well-known packages replace hand-written code: Typer, tomlkit, Send2Trash and platformdirs.

The work comes in stages, and tunedex works after each one. Stage 0 fixes what a full audit found wrong
today. It is bug fixing, which needs no spec, so `tasks.md` starts at stage 1.

## Technical Context

**Language/Version**: Python as in `pyproject.toml` (>= 3.11.5), managed by uv

**Primary Dependencies**: beets 2.15.0 (pinned), mutagen, numpy, pillow, requests; new: Typer, tomlkit,
Send2Trash, platformdirs (reasons in [research.md](./research.md))

**Storage**: beets' SQLite database per library, JSON records next to it, `config.toml`. No change of format,
only new optional fields

**Testing**: pytest with one shared fixture for settings and data folders; ruff

**Target Platform**: Linux desktop, one user

**Project Type**: command-line tool with a local web page

**Performance Goals**: `status` under 2 s with 1,000 albums; a reported step on the page within 2 s

**Constraints**: the hook and the timer keep working; no question without a terminal; no key in any output;
the page on 127.0.0.1 only, without a build step

**Scale/Scope**: libraries of 1,000 to 5,000 albums; 19 present commands, about 7,600 lines of Python

## Constitution Check

*Checked against version 1.1.0, before the research and again after the design.*

| Principle | Result | How the plan keeps it |
|---|---|---|
| I. Music Is Never Lost | Pass | Stage 0 closes the ways around `.replaced` before anything else changes. Removal goes through `.replaced`, source folders through the trash |
| II. beets Is the Engine | Pass | No matching or tagging of our own. Plugins stay plugins |
| III. One Behavior for the CLI and the Page | Pass | This is the goal. Old names print the new command for one version |
| IV. Every Behavior Change Has a Test | Pass | Present behavior is pinned first. Contracts have tests |
| V. Simple First | Pass | Four packages, each replacing own code or giving what the spec asks for. Existing modules stay |
| VI. Accuracy First | Pass | No option lowers the proof. Stage 0 applies it to lyrics and downloads |

No exceptions.

## Project Structure

### Documentation (this feature)

```text
specs/001-cli-engine/
├── spec.md
├── plan.md              # This file
├── research.md          # Decisions and what was tried
├── data-model.md        # Records and other data
├── quickstart.md        # How to check that it works
├── contracts/
│   ├── commands.md      # Every old command and option, with its new form
│   └── records.md       # The output of --json
└── tasks.md             # From /speckit-tasks
```

### Source Code (repository root)

```text
src/tunedex/
├── cli.py               # Typer commands, old forms, exit codes. No rules about music
├── records.py           # New, takes over from progress.py: writes and reads records
├── ask.py               # New: the only place that asks questions
├── inbox.py             # New: folders that wait; hide, show, trash (from ui.py)
├── status.py            # New: what needs attention
├── setup.py             # New: guided setup and the check of helper programs
├── config.py            # Settings with tomlkit, folders with platformdirs
├── check.py             # Also --new-audio, --fine, --not-fine (from ui.py)
├── dedupe.py            # Also the rows that the page shows (from ui.py)
├── matches.py           # Becomes `album matches`
├── missing.py, soulseek.py, discography.py   # Behind `download`
├── ui.py                # Server, queue and reading. Starts commands, reads records
└── page/
src/beetsplug/
├── album_progress.py    # Writes records
└── clean_stop.py        # Also for a stop by the system
tests/
├── conftest.py          # From stage 0: folders of its own for every test
├── test_tunedex.py      # Stays
└── test_cli.py          # New: commands, records, exit codes, as real processes
```

**Structure Decision**: the present flat package stays. A new module exists only where an action moves out of
`ui.py` or is new.

## Stages

**Stage 0 - Fix what is wrong today** (before `tasks.md`, as separate commits)
Music safety, lyrics, downloads, videos named like a song, exit codes, tests that read the real settings.
Since then the lyrics are not looked up during the import by beets, but after it by tunedex, for all songs at once.

**Stage 1 - Packages and records** (FR-010 to FR-016, FR-019)
Pin the present behavior. Move the commands to Typer with their present names. Then tomlkit, Send2Trash and
platformdirs. Then `--json`, results, exit codes and `ask.py`. The page reads records, `progress.py` goes.

**Stage 2 - The same actions in both** (FR-008, FR-009, FR-013, FR-021, FR-022, FR-026)
`album matches`, `inbox`, `config`, the new options of `check`, `hi-res` and `download`, and one list of
missing songs. The page calls them and loses its copies. Also here: the page's protection, speed and queue.

**Stage 3 - New structure** (FR-001 to FR-003, FR-006, FR-007, FR-017, FR-018, FR-023, FR-025)
The commands and options of [contracts/commands.md](./contracts/commands.md). All callers change in one commit.

**Stage 4 - Start and setup** (FR-004, FR-005, FR-020)
`status`, `setup`, plain `tunedex`.

**Stage 5 - Small page fixes and release** (FR-024, SC-001 to SC-009)
Accessibility, small bugs, README, `CHANGELOG.md`, version 0.5.0, a full run on a copy of a small library.

Each stage is made in a git worktree, as the installed `tunedex` runs from the main checkout. It lands on `main`
when its tests pass. Then `./install.sh` runs and the page restarts.

**Way back**: tag `v0.4.0` and the backup made before stage 0. No stage changes a stored format in a way that
0.4.0 cannot read.

## Where the page and the CLI differ today

| Difference | What stays |
|---|---|
| The page leaves incomplete duplicates out; `dedupe` lists them as refused | `dedupe`'s way. The page shows them with the reason, not ticked |
| The page keeps one copy of each set of duplicates; `dedupe` does not look | The page's rule, in `dedupe` (stage 0) |
| Two lists of missing songs | One, in the data folder |
| `download` of chosen songs shows hidden ones again only on the page | In `download` |

## Complexity Tracking

No violations.
