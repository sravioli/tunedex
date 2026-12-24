# Implementation Plan: Discover new music

**Branch**: none, lands on `main` | **Date**: 2026-12-24 | **Spec**: [spec.md](./spec.md)

## Summary

One new module, `discover.py`, knows the new releases and the suggested artists of a library. The commands `tunedex new` and `tunedex discover`
show them, and the page shows the same on Discover before a search. `tunedex playlist --listenbrainz` makes playlists with the
matching that the Spotify playlists use. MusicBrainz, ListenBrainz and Deezer answer the first two without a key. The playlists are on hold: see spec.md, story 3.

## Technical Context

**Language/Version**: Python as in `pyproject.toml` (>= 3.11.5), managed by uv; plain JavaScript without a build step

**Primary Dependencies**: those of 0.5.0. No new one: `requests` and beets' MusicBrainz client are there

**Storage**: one new file beside the database, `<library>.discover.json`; answers of the services in `musicbrainz.db`, as now; one new
setting, `listenbrainz_user`

**Testing**: pytest with made-up answers; `page.js` in Node for its output; ruff

**Target Platform**: Linux desktop, one user

**Project Type**: command-line tool with a local web page

**Performance Goals**: Discover within 1 second without the network (SC-005); first suggestions within 60 seconds for 11 artists, later ones within 2 (SC-003)

**Constraints**: one request per second to MusicBrainz; nothing is sent to ListenBrainz before the person asks (FR-015); page on 127.0.0.1 only

**Scale/Scope**: about 450 changed lines without tests

## Constitution Check

*Checked against version 1.1.0, before the research and again after the design.*

| Principle | Result | How the plan keeps it |
|---|---|---|
| I. Music Is Never Lost | Pass | No music file is touched. A playlist that tunedex did not make from ListenBrainz is not replaced without asking. The new file is in the backup |
| II. beets Is the Engine | Pass | Requests to MusicBrainz go through beets' client. beets has nothing for the rest |
| III. One Behavior for the CLI and the Page | Pass | The page runs `new`, `discover` and `playlist --listenbrainz`. The ranking is in `discover.py` only |
| IV. Every Behavior Change Has a Test | Pass | Tests come first in each story, with made-up answers |
| V. Simple First | Pass | One module. The marks, the saved answers, the downloads, the matching and the parts of the page are reused |
| VI. Accuracy First | Pass | Previews only by a link of MusicBrainz, never by name. Playlists match by recording first, then by today's rules |

Technical constraints: the page plays previews from Deezer's servers, so `media-src` of its policy gets that one host. Spec and plan
exist before the code; the person approved the plan and asked to go on to the end without a second review (`specs/DECISIONS.md`).

No exceptions.

## Project Structure

### Documentation (this feature)

```text
specs/003-discover/
├── spec.md
├── plan.md              # This file
├── research.md          # Decisions, with what was measured
├── data-model.md        # What is stored, and what the commands and the page get
├── quickstart.md        # How to check that it works
├── contracts/
│   ├── commands.md      # The commands and their records
│   └── page.md          # The requests of the page
└── tasks.md             # From /speckit-tasks
```

### Source Code (repository root)

```text
src/tunedex/
├── discover.py          # New: artists of the library, new releases, suggestions, hidden ones, previews
├── discography.py       # A request that is not saved; saved answers by themselves; an outdated list of albums; `owned` and `marks`
├── playlist.py          # Matching by recording; playlists from ListenBrainz
├── strays.py            # The reader that remembers folders, from inbox.py
├── inbox.py             # Uses it there
├── auto.py              # The daily look at new releases
├── notify.py            # The text about new releases
├── status.py            # The number of new releases
├── config.py            # The setting listenbrainz_user
├── records.py           # The data of the new commands
├── backup.py            # The new file is part of it
├── cli.py               # `new`, `discover`, `playlist --listenbrainz`
├── ui.py                # The requests, the daily look, the policy for previews
└── page/
    ├── page.js          # Discover before a search, "Listen", the tool for playlists, the setting
    ├── page.css         # The cards of the suggestions
    └── index.html       # The player for previews
tests/
├── test_discover.py     # New: the look, the ranking, the hidden ones, previews, the commands
├── test_tunedex.py      # Playlists by recording (its playlist tests are there)
├── test_page.py         # The requests of the page
└── test_accessibility.py  # The new parts of the page in Node
README.md, CHANGELOG.md, UI-LEDGER.md, specs/001-cli-engine/contracts/records.md
```

**Structure Decision**: the present flat package stays, with one new module. `discography.py` has 977 lines and is about one artist and its
downloads; what this feature adds is about the whole library.

## Design

**What the library has.** `discography.marks` handles one artist, and reads the whole library and all source folders for it. It is split: `owned()` reads them once, and `marks(groups,
artist, owned)` compares. The folders come from the reader that remembers what it read. It moves from `inbox.py` to `strays.py`, because `inbox` imports `auto`, and `auto` will import `discover`.

**Artists of the library.** `discover.artists(library, library_db)` gives `{ID: Artist(name, albums)}` from `mb_albumartistids` of the albums, or from
`mb_albumartistid` where that is empty, without "Various Artists".

**New releases.** `look()` asks MusicBrainz' search for the albums, EPs and singles of up to 25 artists in one request, by artist ID and first
release date (research 1). After each request it merges what came into the file, under a lock, so a stop loses nothing. What a failed request was about stays as it was. If MusicBrainz
does not answer at all, the look ends there, as beets' client has waited half a minute already. That is `ConnectionError` and `Timeout` of `requests`. After a refusal (`HTTPError`, or `RetryError` for one that lasted) it goes on. `look()` returns the names of the artists that got no answer. Only the command `new` makes a problem of them. Then
`releases()` gives the list from the file alone, with the marks of `discography.marks`. When a release is found for the first time, the saved
list of that artist's albums is marked as old, so that opening the artist or downloading asks MusicBrainz again.

**Once a day.** `due()` is true a day after the last whole look, and an hour after one that failed. `auto.run` looks before it imports, and
never fails because of it. The page's thread `watch_downloads` starts `tunedex new --notify` when it is due and no task runs, before it looks at the
downloads, which it often passes over. The button does not wait for a task, as the match search does not. A release is told once: `told` is set under the lock, also when two looks run at the same time.

**Suggestions.** `ask()` gets, for each artist of the library, the similar artists with their number of listeners, and saves both as one answer for 30 days.
`suggestions()` ranks what is saved, without the network (research 3), and leaves out what is in the library or hidden. So a change of the library counts at
once. Only `ask()` sends something, and only the command and the button call it. ListenBrainz and Deezer are asked with plain `requests.get` and 20 seconds of patience, not with beets' session,
which tries six times. `ask()` does not use `_remembered`, which hides a failure behind an old answer: `_remembered` is split into `saved()` and `save()`, and `ask()` uses these. So it notices
each failure, also when all saved answers have expired, and after the first request without an answer it sends no more.

**Previews.** `listen()` takes the Deezer link of the artist from MusicBrainz' saved answer, and asks Deezer for the songs of that ID. The addresses expire, so they are
not saved. The page plays them in one `<audio>` of `index.html`, which a redraw does not touch. 004 uses the same player.

**Playlists.** `Wanted` and `Track` get the recording. `match()` looks at it first. The part of `playlist.run` after the reading becomes `make()`, which both sources
use. The order for ListenBrainz: get all playlists, match them, ask once about all files of the same names that are not from there, and only then write. After a "no", nothing is
written. `playlist.py` sends its requests itself, as `discography.py` imports it. A playlist from ListenBrainz has a comment line that says so; only such a file is replaced without a question.

**Page.** `GET /api/discover` gives all that is known, without the network. Discover shows it when the address names no artist, unless a search by name is loading, has failed or asks
"Which one?". Opening Discover from the navigation or by "Back to Discover" ends such a search. An open artist stays at the address with its ID. The buttons run commands
through `call`, not through the job, so they work while an import runs. A suggestion and the artist of a release are passed to `loadDiscography` as `{id, name, details}`, so that they need not be
among the recent ones.

## Complexity Tracking

No violations.
