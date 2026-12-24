# Tasks: Discover new music

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md),
[contracts/commands.md](./contracts/commands.md), [contracts/page.md](./contracts/page.md), [quickstart.md](./quickstart.md)

**Tests**: required by Principle IV. In each phase they come first, and must fail before the code is written.

**Format**: `[ID] [P?] [Story] Description`. [P]: can be done at the same time as its neighbors (other files, no
dependency on an open task). [US1] to [US3]: the user stories of the spec.

## Phase 1: Setup

- [X] T001 Commit `specs/003-discover/` and `specs/DECISIONS.md` to `main`, and move the git worktree for this feature, `.claude/worktrees/discover`, to that commit, as the installed `tunedex` runs from the main checkout, and check there that `uv run pytest` and `uv run ruff check .` pass

## Phase 2: Foundation (stops stories 1 and 2)

- [X] T002 Test in `tests/test_discover.py`: `discover.artists` gives name and number of albums by `mb_albumartistids`, by `mb_albumartistid` where that is empty, each artist of an album by two, none for "Various Artists" or without an ID, and nothing for a library without a database; the file of `Known.releases` and `Known.hidden` in `data-model.md` is written whole, two writers at a time lose nothing, one that is not there is empty, and `backup` saves and restores it; a hidden one keeps its kind and name after its release has left, is shown again, and one that nobody knows is refused; `marks` gives the same as before for one artist, and `owned` reads the library and each folder once for several
- [X] T003 Add `src/tunedex/discover.py` with `artists`, reading and changing the file under its lock, and hiding (`Known.hidden` of `data-model.md`); split `marks` in `src/tunedex/discography.py` into `owned` and `marks`, with its two callers, and move the reader that remembers folders from `src/tunedex/inbox.py` to `src/tunedex/strays.py`; split `_remembered` in `src/tunedex/discography.py` into `saved` and `save`, without a change to it; add the file to `RECORDS` in `src/tunedex/backup.py` (needs T002)

**Checkpoint**: the file and the artists are there. Nothing uses them yet.

## Phase 3: User Story 1 - See what is new from my artists (P1)

**Goal**: the list of new and announced releases, by itself once a day, with the download that is there.

**Independent Test**: with a library of two artists, of whom one has a new album, a new single and an announced album, look at the list, hide one release, and
download the other.

### Tests

- [X] T004 [US1] Test the look in `tests/test_discover.py` with made-up answers: 25 artists in one request and 26 in two, more than 100 results, each request a second apart at least; singles, live albums, compilations, dates with only a year and dates before 90 days are left out, a month counts from its first day, announced ones are there; an album of two artists is there once, and stays while one of them is in the library; Ctrl+C keeps what was found and is no whole look; without any answer the look ends at once, after a refusal (`HTTPError`, `RetryError`) it goes on; a failed request keeps what was known about its artists and gives a problem `service`, the others are looked up; a corrected release and one of an artist that left the library go; `Known.last` and `Known.tried` of `data-model.md` and `due` after a day, after an hour when it failed, and before the first look; a new find makes the saved albums of its artist old, and they still answer when MusicBrainz is off (FR-001, FR-002, FR-004, FR-005, SC-001)
- [X] T005 [US1] Test the list and the telling in `tests/test_discover.py`: `Release.mark` and `Release.date` of `data-model.md`, without those in the library whole, in a source or hidden; the order; library and sources are read once for the releases of several artists; looks tell nothing until one was whole, also after a look at an empty library or one that failed for some; later ones tell once, an announced one when it is out, two looks at a time tell once; one notification for several, which names three and counts the others; nothing is downloaded (FR-003, FR-006, FR-007) (same file as T004: after it)
- [X] T006 [US1] Test the commands in `tests/test_discover.py` as in [contracts/commands.md](./contracts/commands.md): `new` with each option, its data and codes; `status` with `new_releases` as a number and as null, without a request; `auto` looks once a day, also with no folder to import, imports although the look failed, with the code of the import, and stays silent when nothing is new (FR-004, FR-008, FR-024)
- [X] T007 [P] [US1] Test the requests in `tests/test_page.py` as in [contracts/page.md](./contracts/page.md): `/api/discover` without the network and within 1 second, also with every service off; `/api/new` while a task runs; `/api/hide-music` for a release; the thread of the page starts a look when it is due, also without an slskd key, not while a task runs, and goes on after a failure (FR-004, FR-007, FR-023, SC-005)
- [X] T008 [P] [US1] Test Discover before a search in `tests/test_accessibility.py`, in Node: the releases with artist, kind and date; an announced one without a download; "Incomplete in library"; without slskd the reason in place of a download; "Look now", "Hide", the hidden ones; each button has a name of its own; a search that loads, fails or asks "Which one?" and an open artist show as before, and Discover in the navigation leads back to the lists; the artist of a release opens although it is not among the recent ones (FR-002, FR-003, FR-007, FR-025)

### Code

- [X] T009 [US1] Add `look`, `due`, `releases` and `new` to `src/tunedex/discover.py`, a request that is not saved and `outdate` to `src/tunedex/discography.py`, and the text to `src/tunedex/notify.py`, as in research 1 and 2 and with `Known.last`, `Known.tried`, `Known.releases`, `Release.date`, `Release.mark` and `Release.announced` of `data-model.md` (needs T003, T004, T005)
- [X] T010 [US1] Add the command `new` to `src/tunedex/cli.py` (in `GROUPS` under "Library") and `src/tunedex/records.py`, the line to `src/tunedex/status.py`, and the look to `src/tunedex/auto.py` (needs T006, T009)
- [X] T011 [US1] Add `GET /api/discover`, `/api/new` and `/api/hide-music` to `src/tunedex/ui.py`, and the daily look to `watch_downloads`, before what it passes over and with an error handling of its own (needs T007, T010)
- [X] T012 [US1] Show the releases on Discover by the rule of the plan under "Page", in `src/tunedex/page/page.js`, with the parts that the page has; load them when Discover is opened and after a task (needs T008, T011)

**Checkpoint**: Story 1 of `quickstart.md`. This alone can be released.

## Phase 4: User Story 2 - Find artists that fit my taste (P1)

**Goal**: suggestions with reasons and previews.

**Independent Test**: with a library of three artists and made-up answers of the service, look at the order and the reasons, listen to a preview, say "Not for me" to
one, and open another.

### Tests

- [X] T013 [US2] Test asking in `tests/test_discover.py`: one artist at a time, both requests saved as `Answers.similar` of `data-model.md` and not repeated within 30 days; only the 50 artists with the most albums; only IDs are sent; after a request without an answer no more of them, after an error the next artist, and saved answers count, both with fresh and with expired ones, and each failure is a problem `service`; an answer that is not what we know counts as a failure (FR-009, FR-011, FR-015, FR-016)
- [X] T014 [US2] Test the ranking in `tests/test_discover.py` with the examples of research 3: no artist of the library, none that is hidden, no more than 20; a library of many rock bands, a rapper and a singer gets something from each; more albums, earlier turns; a famous one does not win by its listeners; an unknown number of listeners, a guest and a side project with the same name are left out, but not Slowdive for an owner of Low; the reason is the one whose turn it was, then up to two others; the same answers give the same order; a new album of a suggested artist takes it off the list at once (FR-009, FR-010, FR-011, SC-004) (same file as T013: after it)
- [X] T015 [US2] Test previews in `tests/test_discover.py`: only by the Deezer link of MusicBrainz, only songs of that ID, up to five, `Preview.url` of `data-model.md`, and an empty list without a link, with an ended link or without a preview; the addresses are not saved (FR-014)
- [X] T016 [US2] Test `tunedex discover` in `tests/test_discover.py` as in [contracts/commands.md](./contracts/commands.md): each option, its data and codes, also for an empty library; hiding works for any artist in a saved answer, and not for others (FR-012, FR-023, FR-024)
- [X] T017 [P] [US2] Test in `tests/test_page.py`: `/api/suggest`, `/api/listen` and `/api/hide-music` for an artist; `asked` before and after; opening Discover sends nothing; the policy allows the previews and nothing else that is new (FR-012, FR-014, FR-015)
- [X] T018 [P] [US2] Test in `tests/test_accessibility.py`, in Node: before the first time the page says what is sent and to whom; the suggestions with their reasons; "Listen" on a suggestion and on an open artist, the next song, stop, no preview; "Not for me" and the hidden ones; a redraw leaves the player alone; the song that plays is said to a screen reader (FR-011, FR-012, FR-013, FR-014, FR-015, FR-025, SC-002)

### Code

- [X] T019 [US2] Add `ask`, `suggestions`, `listen` and `discover` to `src/tunedex/discover.py`, as in research 3 to 6 and with `Answers.similar`, `Suggestion.because` and `Preview.url` of `data-model.md` (needs T009, T013, T014, T015)
- [X] T020 [US2] Add the command `discover` to `src/tunedex/cli.py` (in `GROUPS` under "Library") and `src/tunedex/records.py` (needs T016, T019)
- [X] T021 [US2] Add the suggestions to `/api/discover`, `/api/suggest`, `/api/listen` and the policy to `src/tunedex/ui.py` (needs T017, T020)
- [X] T022 [US2] Add the suggestions, "Listen" and the player to `src/tunedex/page/page.js`, `page.css` and `index.html`; "Show albums" passes the artist on, as in the plan under "Page" (needs T012, T018, T021)

**Checkpoint**: Story 2 of `quickstart.md`.

## Phase 5: User Story 3 - Playlists from what I listen to (P3)

**On hold since 2026-12-25**: ListenBrainz now answers programs without a personal token with a browser check. See decision 1 in [DECISIONS.md](../DECISIONS.md).

**Goal**: playlist files from ListenBrainz, matched by recording.

**Independent Test**: with a made-up answer that has a song of the library under the same recording, one under another recording of the same song, and one that is not
there, make the playlist and look at the file and the list of missing songs.

### Tests

- [ ] T023 [P] [US3] Test in `tests/test_tunedex.py`, beside the playlist tests: the recording counts before the ISRC and the title; without one all is as before, also a `Wanted` that an older version saved; the newest of each kind with an expiry that is not past; the names of the files by kind, also for one with `/`; the separate names of the artists; a file from ListenBrainz is replaced without a question, for others there is one question before anything is written, and after "no", without a terminal or if one playlist cannot be read nothing is; no file without a song, and the missing ones are listed in both files; an unknown name changes nothing (FR-018, FR-019, FR-020, FR-021, SC-006)
- [ ] T024 [P] [US3] Test in `tests/test_config.py` and `tests/test_cli.py`: `Setting.listenbrainz_user` of `data-model.md`, in `config` and in the answer for the page; `playlist --listenbrainz` with its data and codes, and not together with a CSV, `--output` or `--name` (FR-017, FR-024)
- [ ] T025 [P] [US3] Test the tool and the setting in `tests/test_page.py` and `tests/test_accessibility.py`: the task, and without a name the reason and the way to Settings; opening the page makes no playlist (FR-017, FR-022, FR-023)

### Code

- [ ] T026 [US3] Add `Setting.listenbrainz_user` of `data-model.md` to `src/tunedex/config.py` (needs T024)
- [ ] T027 [US3] Add the recording to `Wanted`, `Track` and `match` in `src/tunedex/playlist.py`, move the part of `run` after the reading into `make`, and add the playlists of ListenBrainz, as in research 7 and with `Playlist.file` and `Playlist.missing` of `data-model.md` (needs T023, T026)
- [ ] T028 [US3] Add `--listenbrainz` to `src/tunedex/cli.py` and `src/tunedex/records.py` (needs T024, T027)
- [ ] T029 [US3] Add the tool to `src/tunedex/ui.py`, and the tool and the setting to `src/tunedex/page/page.js` (needs T022, T025, T028)

**Checkpoint**: Story 3 of `quickstart.md`.

## Phase 6: Polish

- [X] T030 [P] Describe the commands, the setting, what is sent to whom, and the page in `README.md`; add the feature to `CHANGELOG.md`, the page to `UI-LEDGER.md`, and the forms to `specs/001-cli-engine/contracts/records.md`
- [X] T031 Go through `quickstart.md` with the real services and a made-up library, at 360 pixels and with the keyboard alone, and measure SC-002, SC-003 and SC-005
- [ ] T032 Run `uv run pytest` and `uv run ruff check .`, commit to `main`, and remove the worktree

## Dependencies

```text
T001 -> T002 -> T003 -> story 1 (T004-T012) -> story 2 (T013-T022) -> story 3 page (T029)
T001 -> story 3 without the page (T023-T028)
all -> T030-T032
```

Story 2 needs of story 1 only the page part (T012) and the module (T009). Story 3 needs neither, but for its tool on the page.

## Parallel work

- Story 1: T007 and T008 beside T004 to T006, which share a file.
- Story 2: T017 and T018 beside T013 to T016, which share a file.
- Story 3: T023, T024 and T025 together. All of it beside story 1 or 2, as only `cli.py`, `records.py`, `ui.py` and `page.js` are shared.

## Strategy

Story 1 alone is worth a release. Story 2 follows, as the person asked for it most. Story 3 last: it does nothing without an account.
