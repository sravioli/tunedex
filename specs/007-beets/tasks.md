# Tasks: What beets has and groovedex does not show

**Input**: [plan.md](./plan.md), [spec.md](./spec.md), [research.md](./research.md), [data-model.md](./data-model.md), [contracts/commands.md](./contracts/commands.md), [contracts/page.md](./contracts/page.md)

**Tests**: come first and fail before the code is there (Principle IV). No network, no real library, no settings of the person.

**[P]**: another file than the tasks beside it, and nothing unfinished that it needs. `cli.py`, `ui.py` and `page.js` are in nearly every story, so those tasks are never [P], and stories that touch them do not run at the same time.

**Commands and page**: a task that names a command means all its options and its `data` in [contracts/commands.md](./contracts/commands.md), and a task for the page means the parts, words and requests of [contracts/page.md](./contracts/page.md).

**Each story ends** with a task for the documents and all tests. That task means: `docs/` (commands, page, and the table of services if one is new; `README.md` stays short; cocogitto writes `CHANGELOG.md` from the commit messages), `UI-LEDGER.md`, the new records in `specs/001-cli-engine/contracts/records.md`, the actions in `tests/test_same.py`, the story's row of `quickstart.md`, `uv run pytest`, `uv run ruff check .`, one commit. Then `main` gets it (fast-forward), as the constitution has no long branches. For FR-001, `tests/test_same.py` compares each new action with its command; for FR-007, `tests/test_accessibility.py` looks at each new button.

## Phase 1: Setup

- [X] T001 Bring this worktree up to `main`, run `uv run pytest` and `uv run ruff check .`, and look whether tasks T007 to T016 of `specs/006-page-gaps/tasks.md` are done: they change `src/groovedex/ui.py` and `src/groovedex/page/page.js` too, so finish or drop them first

## Phase 2: Foundation

- [X] T002 [P] Test in `tests/test_fields.py`: numbers and dates of our fields can be searched in ranges and sorted without a plugin; several names in one field (`\␀`) come apart; a database from before has none of them and is read; the test fails with a clear text if `Item._types` of beets is gone (research 3, FR-006)
- [X] T003 [P] Test in `tests/test_query.py`: the searches of research 4; an unknown field gives an error and the nearest name; `Re:Stacks` is a plain word; an open quotation mark, a wrong expression and `year:abc` are errors with words; a search over our own fields gives songs and their albums
- [X] T004 Add `src/groovedex/fields.py`: `TYPES` with `Song.rating`, `Song.favorite`, `Song.edited`, `Song.plays`, `Song.last_played`, `Song.artist_country`, `Song.source_path`, `Album.art_source` and `Album.extras` of `data-model.md`, `open_library`, `names`; `src/beetsplug/more_tags.py` takes its types from there (needs T002)
- [X] T005 Add `src/groovedex/query.py`: `check(text)` and `songs(library, text)`, with the exception for a wrong search (needs T003, T004)

## Phase 3: User Story 1 - Playlists follow the songs (P1)

**Goal**: no command leaves a playlist behind. **Independent test**: row 1 of `quickstart.md`.

- [X] T006 [US1] Test in `tests/test_follow.py`: a smart playlist, one from Spotify and one of the person, before and after `album rematch`, `album remove`, `dedupe` and `replaced --restore`; an upgrade from MP3 to FLAC; lines that stay byte for byte, `#EXTINF` lines too; a removed song keeps its line in the ones that are not smart; a playlist that cannot be written is a note, and the code stays 0; a stop in the middle (SC-001)
- [X] T007 [US1] Add `src/groovedex/follow.py`: `moved(library, library_db, {old: new})` for the verdicts and the playlists, then `playlist.refresh`; lines are changed in `src/groovedex/playlist.py` with `write_whole`; `notes` of `contracts/commands.md` in `src/groovedex/records.py` (needs T006)
- [X] T008 [US1] In `src/groovedex/albums.py`: use it in `rematch`, in place of its verdicts code, in `remove_albums`, which `dedupe` uses too, and in the restore; `playlist.refresh` after `update_tags`, as genres change (needs T007)
- [X] T009 [US1] Use it at the end of an import in `src/groovedex/importer.py`: the old path of each superseded song from the record of `src/groovedex/replaced.py`, the new one by `Tracks.now` (needs T007)
- [X] T010 [US1] Look through `src/groovedex/cli.py` for every other command that changes the library, and add those that T008 and T009 leave out, with a test for each in `tests/test_follow.py` (needs T008, T009)
- [X] T011 [US1] Remove the fault from `specs/BUGS.md`; documents (those named at the top), all tests, commit (needs T010)

## Phase 4: User Story 2 - See what groovedex knows (P1)

**Goal**: credits, facts, links, tags and numbers. **Independent test**: row 2 of `quickstart.md`.

- [X] T012 [P] [US2] Test in `tests/test_more_tags.py`: the country of the first album artist, and an answer without one
- [X] T013 [P] [US2] Test in `tests/test_facts.py`: credits of a whole album and of single songs; links only for known IDs, only `https`; other versions by work; tags of the file beside the database, with the differences; numbers of the library and of a search; an album without any of it
- [X] T014 [P] [US2] Test in `tests/test_config.py`: `importsource` without `suggest_removal`, `store_source`, and neither in a preview
- [X] T015 [US2] `Song.artist_country` of `data-model.md` in `src/beetsplug/more_tags.py` (needs T004, T012)
- [X] T016 [US2] `Song.source_path` and `Album.art_source` of `data-model.md`: the plugins and `store_source` in `make_config` of `src/groovedex/config.py` (needs T014)
- [X] T017 [US2] Add `src/groovedex/facts.py`: `credits`, `links`, `versions`, `tags`, `stats` (needs T004, T005, T013)
- [X] T018 [US2] Commands `search` (`--albums`, `--output` as CSV), `stats` and `album info` in `src/groovedex/cli.py` and `src/groovedex/records.py`, with tests in `tests/test_cli.py` and `tests/test_json.py` (needs T005, T017)
- [X] T019 [US2] `GET /api/album`, `/api/search`, `/api/stats`, and `types` and `country` in `/api/state` of `src/groovedex/ui.py`; tests in `tests/test_page.py`, one with 10,000 made-up songs: `/api/state` at most 10% slower than measured before this task, a search within 1 s (SC-002) (needs T018)
- [X] T020 [US2] `src/groovedex/page/page.js`: "Credits" with names that open their songs, facts, links, "Show all tags", other versions, marks and filter for kinds of albums, "Numbers", "Save the list", grouping by country; tests in `tests/test_accessibility.py` (needs T019)
- [X] T021 [US2] Documents (those named at the top), all tests, commit (needs T015, T016, T020)

## Phase 5: User Story 3 - Understand and settle a match (P1)

**Goal**: a score that explains itself, and a way on when MusicBrainz lacks the album. **Independent test**: row 3 of `quickstart.md`.

- [X] T022 [US3] Test in `tests/test_matches.py`: reasons with their shares, the largest first, and those of songs; facts of a folder name and of text files (number, barcode, country, year), a huge or binary text file; order changes only within 2 points, the score never; the song list for MusicBrainz; the settings for an import are the same as before (FR-005)
- [X] T023 [US3] `Setting.prefer_country` and `Setting.prefer_original` of `data-model.md` in `src/groovedex/config.py`, with tests in `tests/test_config.py`
- [X] T024 [US3] `reasons`, `song_reasons`, `hint` and the order in `src/groovedex/matches.py` (needs T022, T023)
- [X] T025 [US3] `--song-list` in `src/groovedex/cli.py`, and the new fields of `matches` in `src/groovedex/records.py`; `differs` stays (needs T024)
- [X] T026 [US3] `src/groovedex/page/page.js` and `src/groovedex/ui.py`: words for each name in `distance_weights` of beets, tested in `tests/test_accessibility.py` against that list; "Copy the song list" and the link; "Preferred editions" in Settings (needs T025)
- [X] T027 [US3] Documents (those named at the top), all tests, commit (needs T026)

## Phase 6: User Story 4 - Find by any field, and keep the search (P2)

**Goal**: rules as playlists. **Independent test**: row 4 of `quickstart.md`.

- [X] T028 [P] [US4] Test in `tests/test_rules.py`: a rule is made, kept current, empty but there, wrong but untouched with a note, gone with its file; a name that is taken; the order of the rule; the three fixed kinds as before; it reaches the phone without our lines
- [X] T029 [P] [US4] Test in `tests/test_query.py`: broad genres, one that the tree lacks, a song with two genres of one broad genre, a broad genre with only one exact genre; a mix within its minutes, each artist in it
- [X] T030 [P] [US4] Test in `tests/test_phone.py`: a phone rule; a wrong one, and one that fits no song, stop before anything is removed; and none again
- [X] T031 [US4] `broad` and `mix` in `src/groovedex/query.py`, from `genres-tree.yaml` and `random_objs` of beets (needs T029)
- [X] T032 [US4] `Smart.rule` of `data-model.md` in `smart` and `refresh` of `src/groovedex/playlist.py`, and "All ..." for broad genres (needs T005, T028, T031)
- [X] T033 [US4] `Setting.phone_rule` of `data-model.md` in `src/groovedex/config.py` and `songs_of` of `src/groovedex/phone.py` (needs T005, T030)
- [X] T034 [US4] `search --save`, `playlist --mix`, `--rule`, and broad genres in `stats`, in `src/groovedex/cli.py` and `src/groovedex/records.py` (needs T032, T031)
- [X] T035 [US4] `src/groovedex/ui.py` and `src/groovedex/page/page.js`: fields in the search with help and "Did you mean", "Save as playlist", "Shuffle", "A mix", `broad` in `/api/state`, grouping by it, a row for each rule, the phone rule in Settings; tests in `tests/test_page.py` and `tests/test_accessibility.py` (needs T033, T034)
- [X] T036 [US4] Documents (those named at the top), all tests, commit (needs T035)

## Phase 7: User Story 5 - Correct by hand (P2)

**Goal**: changes that stay. **Independent test**: row 5 of `quickstart.md`.

- [X] T037 [P] [US5] Test in `tests/test_edit.py`: each field, for a song and an album; files, folder, verdicts, playlists and phone copy follow; the change, stars and heart after `tags`, a rematch, an upgrade, `--force`, and a removal with a restore, also when a stop came between new tags and edits; "Take back"; a place that is taken; a wrong value; an import that runs: it waits; `--dry-run`; tags that another program changed: listed, taken over only with `--yes`, also in a field changed by hand, and a song whose file is away stays (FR-004, SC-003)
- [X] T038 [P] [US5] Test in `tests/test_covers.py` with made-up sources: the list, one that fails, a file, a link, a file that is no picture, one that is too large; the old cover in `.replaced`, in the list of `replaced`, and back; all albums without one; the server fetches only what it listed
- [X] T039 [P] [US5] Test in `tests/test_groovedex.py`, beside `test_quality_upgrade_moves_replaced_files`: the better file gets the marks and edits, also with `--force`
- [X] T040 [US5] Add `src/groovedex/edit.py`: `change`, `take_back`, `set_again`, with `Song.edited` of `data-model.md`, and `mark` with `Song.rating` and `Song.favorite` of `data-model.md`; both under `lock_library`, with `playlist.refresh` at the end (needs T004, T007, T037)
- [X] T041 [US5] `set_again` after `mbsync` (also in the copy of `--dry-run`) and after a rematch in `src/groovedex/albums.py`; `--from-files` with `lock_library`, `need_drive` and only songs whose file is there (needs T040)
- [X] T042 [US5] Hand `Song.rating`, `Song.favorite`, `Song.edited`, `Song.plays` and `Song.last_played` of `data-model.md` to the better file in `src/beetsplug/quality_upgrade.py`, also with `keep_all`, and set the edits again at the end of `src/groovedex/importer.py` (needs T039, T040)
- [X] T043 [US5] `marks` in the record of `src/groovedex/replaced.py`: `keep` writes `Song.rating`, `Song.favorite` and `Song.edited` of `data-model.md`, `restore` sets them and the edits again (needs T040)
- [X] T044 [US5] Add `src/groovedex/covers.py`: `candidates`, `take`, which also sets `Album.art_source` of `data-model.md`, `missing` (needs T004, T038)
- [X] T045 [US5] Covers in `keep`, `files` and `restore` of `src/groovedex/replaced.py`, and `take` uses them; also the cover that `remove` deletes today (needs T043, T044)
- [X] T046 [US5] Commands `album edit`, `album cover`, `covers`, `mark` and `tags --from-files` in `src/groovedex/cli.py` and `src/groovedex/records.py`; `src/groovedex/check.py` names `groovedex covers` in place of the `beet` commands (needs T041, T043, T045)
- [X] T047 [US5] `POST /api/covers` and `GET /cover?candidate=` in `src/groovedex/ui.py`; `src/groovedex/page/page.js`: "Edit" with marked fields and "Take back", "Change cover", stars and heart (`rating` and `favorite` in `/api/state`), sorting by stars, covers under "Replaced files", "Find covers", "Tags changed elsewhere"; tests in `tests/test_page.py` and `tests/test_accessibility.py` (needs T042, T046)
- [X] T048 [US5] Documents (those named at the top), all tests, commit (needs T047)

## Phase 8: User Story 6 - What I play (P2)

**Goal**: plays from ListenBrainz, only sure ones. **Independent test**: row 6 of `quickstart.md`.

- [X] T049 [US6] Test in `tests/test_listens.py` with recorded answers: more than 1000 listens; a stop halfway and on again gives the same sums, and until then no song has 0 plays; another user; the same song in another edition; a title that is only close does not count; a song imported later has its earlier plays; no answer, an unknown name; no plays yet says nothing
- [X] T050 [US6] Add `src/groovedex/listens.py` with `Listens.user`, `Listens.until`, `Listens.from` and `Listens.songs` of `data-model.md`, and write `Song.plays` and `Song.last_played` of `data-model.md`; the record in `RECORDS` of `src/groovedex/backup.py` (needs T004, T049)
- [X] T051 [US6] The command `listens` in `src/groovedex/cli.py` and `src/groovedex/records.py`; plays after each import in `src/groovedex/importer.py`; once a day in `src/groovedex/auto.py`, if the record is there; `playlist.refresh` after each (needs T050)
- [X] T052 [US6] "Most played", "Never played" and "Not heard for a year" in `src/groovedex/playlist.py`; the order of artists in `src/groovedex/discover.py`; tests in `tests/test_rules.py` and `tests/test_discover.py` (needs T032, T050)
- [X] T053 [US6] `src/groovedex/ui.py` and `src/groovedex/page/page.js`: "Update plays", plays of songs and albums (`plays` in `/api/state`), sorting by them; tests in `tests/test_page.py` (needs T051, T052)
- [X] T054 [US6] Documents (those named at the top), all tests, commit (needs T053)

## Phase 9: User Story 7 - Look after the files (P2)

**Goal**: leftovers, foreign changes and damage are named. **Independent test**: row 7 of `quickstart.md`.

- [X] T055 [P] [US7] Test in `tests/test_care.py`: leftovers without covers, playlists, extras and songs; `--clean` to the trash only; sums of FLAC and MP3, the same after new tags, lyrics and cover; an upgrade, a rematch and a restore are no foreign change; the drive is away
- [X] T056 [P] [US7] Test in `tests/test_inbox.py`: a cut FLAC and MP3 in a folder; `--auto` leaves it with the reason `damaged` and the name of the song; `--damaged` imports it; the other folders are imported
- [X] T057 [US7] Add `src/groovedex/care.py` with `Sums.sum` and `Sums.added` of `data-model.md`; the record in `src/groovedex/backup.py`; its paths in `src/groovedex/follow.py`, and a restored file gets a new sum (needs T007, T055)
- [X] T058 [US7] Both warnings, and `--clean` under `lock_library` and after `need_drive`, in `src/groovedex/check.py`, `src/groovedex/cli.py` and `src/groovedex/records.py` (needs T057)
- [X] T059 [US7] Decode before the import in `src/groovedex/importer.py`, the reason in `src/groovedex/inbox.py`, `--damaged` in `src/groovedex/cli.py` (needs T056)
- [X] T060 [US7] `src/groovedex/ui.py` and `src/groovedex/page/page.js`: the warnings, "Leftover files", "Damaged" with "Import anyway"; tests in `tests/test_page.py` and `tests/test_accessibility.py` (needs T058, T059)
- [X] T061 [US7] Documents (those named at the top), all tests, commit (needs T060)

## Phase 10: User Story 8 - Import more kinds of things (P3)

**Goal**: booklets, zips, loose songs, mixed folders. **Independent test**: row 8 of `quickstart.md`.

- [X] T062 [US8] Try research 18 on a made-up library: import one loose file, then rematch, upgrade and remove it; write the result into `specs/007-beets/research.md`, and choose the folder of links there if it fails
- [X] T063 [P] [US8] Test in `tests/test_extras.py`: the kinds that come along; a disk without reflinks; two logs with one name; rematch, edit, remove and restore; the source is the same after the import
- [X] T064 [P] [US8] Test in `tests/test_unpack.py`: a good zip; `../`, a link, an absolute name, encrypted, too many files, too large (also when the zip lies about it), no room; the zip stays, and "Delete the files" moves it to the trash; the unpacked folder goes, also after a stop; a zip that was imported is not offered again, and its songs name the zip as their source
- [X] T065 [P] [US8] Test in `tests/test_inbox.py`: a loose song beside folders, one that belongs to an album of the library, hide and trash; a folder with songs of three albums and `--by-tags` (needs T062)
- [X] T066 [US8] Add `src/beetsplug/keep_extras.py` with `Album.extras` of `data-model.md`, and load it in `src/groovedex/config.py` (needs T004, T063)
- [X] T067 [US8] Extras in `remove` and `restore` of `src/groovedex/replaced.py`, and in `src/beetsplug/keep_extras.py` when beets moves the songs (not in `src/groovedex/follow.py`: research 16) (needs T066)
- [X] T068 [US8] Add `src/groovedex/unpack.py` (needs T064)
- [X] T069 [US8] Zips and loose songs in `src/groovedex/scan.py`, `src/groovedex/strays.py`, `src/groovedex/inbox.py` and `src/groovedex/importer.py`; `--by-tags` in `src/groovedex/cli.py`; `Song.source_path` of `data-model.md` is the zip, and the record of imported folders has it too (needs T065, T068)
- [X] T070 [US8] `src/groovedex/ui.py` and `src/groovedex/page/page.js`: rows for both, "Files that came along", "Import by the album tags"; tests in `tests/test_page.py` and `tests/test_accessibility.py` (needs T067, T069)
- [X] T071 [US8] Documents (those named at the top), all tests, commit (needs T070)

## Phase 11: User Story 9 - Work with others (P3)

**Goal**: other programs and services, each only if set or asked. **Independent test**: row 9 of `quickstart.md`. Each task from T074 on has its own command, page part ("Music server", "Open in player", "Show back cover and booklet", "Albums you lack", "Share", "From a concert", "Other services"), documents and commit.

- [X] T072 [US9] Test in `tests/test_others.py` with a stand-in for each service: what is sent, an answer, an error, no answer (for a music server a note, and the code stays 0); no key on the page, in a log, in a backup or in a command line; nothing is sent without a setting or a press (FR-002, FR-003, SC-004)
- [X] T073 [US9] In `src/groovedex/config.py`: `Setting.server`, `Setting.server_url`, `Setting.server_user`, `Setting.server_key`, `Setting.player`, `Setting.acoustid_key`, `Setting.setlist_key`, `Setting.translator_key`, `Setting.translate_to`, `Setting.discogs_token`, `Setting.musicbrainz_user` and `Setting.musicbrainz_token` of `data-model.md`; tests in `tests/test_config.py`, also that the page cannot set `player`
- [X] T074 [US9] The five music servers: `src/groovedex/others.py`, once at the end of each command that changed the library, from `src/groovedex/cli.py`, `groovedex server`, "Music server" in Settings of `src/groovedex/page/page.js` (needs T072, T073)
- [X] T075 [US9] "Open in player": `POST /api/open` in `src/groovedex/ui.py`, which takes the number of an album only; tests in `tests/test_page.py` (needs T073)
- [X] T076 [US9] Back covers and booklet pages after a press, and artists' pictures in the library only with `Setting.artist_pictures` of `data-model.md`, one request a second, in `src/groovedex/config.py`, `src/groovedex/discography.py` and `src/groovedex/page/page.js`; tests in `tests/test_page.py`, also that nothing is asked for without them (needs T073)
- [X] T077 [US9] "Albums you lack": `discography --all` in `src/groovedex/discography.py` and `src/groovedex/cli.py`, a tab in Discover of `src/groovedex/page/page.js`; tests in `tests/test_downloads.py`, with artists that MusicBrainz does not answer for
- [X] T078 [US9] `share acoustid` in `src/groovedex/others.py` and `src/groovedex/cli.py`: songs with a recording ID only, no tag written, asks first (needs T072, T073)
- [X] T079 [US9] `playlist --concert` in `src/groovedex/others.py`, `src/groovedex/playlist.py` and `src/groovedex/cli.py` (needs T072, T073)
- [X] T080 [US9] Translation in the player: `POST /api/translate` in `src/groovedex/ui.py`, `src/groovedex/others.py`; never in a file (needs T072, T073)
- [X] T081 [US9] Bandcamp and Discogs: the two packages in `pyproject.toml` with the reason in the commit, `--also` in `src/groovedex/matches.py`, never in `make_config` for `--auto`; the import of a chosen one, `--release` with its link, in `src/groovedex/cli.py` and `src/groovedex/importer.py`; what such an album cannot do, on the page; tests in `tests/test_matches.py` (needs T024, T073)
- [X] T082 [US9] `share musicbrainz` with the token in `src/groovedex/others.py`: first look whether beets has another login by now, as this one ends in August 2027 (needs T072, T073)

## Phase 12: Polish

- [X] T083 Go through all of `specs/007-beets/quickstart.md` with a made-up library, and write what nobody could try (servers, AcoustID, player of the phone) into `specs/DECISIONS.md`
- [X] T084 [P] Remove what is done from `specs/BEETS.md`; keep its section "Not" with the reasons

## Dependencies

```text
T001 -> US1 -> US5, US7, US8
     -> US3 -> US9 (Bandcamp and Discogs only)
     -> foundation (T002 to T005) -> US2 -> US4 -> US6
                                  -> US5, US8
```

- US5, US7 and US8 need `follow.py` of US1. US5 and US8 need the foundation too. US6 needs the rules of US4.
- US1, US3 and the rest of US9 need nothing of the foundation.
- The order of the phases fits all of these.

## At the same time

- Foundation: T002 with T003.
- US2: T012, T013 and T014. US4: T028, T029 and T030. US5: T037, T038 and T039. US7: T055 and T056. US8: T063 and T064, and T065 once T062 is done.
- US1, US3 and US6: one after the other.
- Not two stories at once in one worktree: they meet in `cli.py`, `ui.py` and `page.js`.

## Strategy

**First release**: T001 and US1. It ends a fault, and needs nothing new on the page; the foundation can wait until US2. **Then** US2 and US3: all of it is known to beets already. Use them for some days before US4.
Every story after that is a release of its own; stop where the next one is not missed.
