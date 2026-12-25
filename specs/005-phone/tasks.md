# Tasks: Phone copy and smart playlists

**Input**: [plan.md](./plan.md), [spec.md](./spec.md), [data-model.md](./data-model.md), [contracts/commands.md](./contracts/commands.md). Tests come first (Principle IV).

## Phase 1: Foundation

- [x] T001 Test the settings in `tests/test_config.py`: `Setting.phone` and `Setting.phone_quality` of `data-model.md`, folders that are refused, also when only the library changes
- [x] T002 Add `Setting.phone` and `Setting.phone_quality` of `data-model.md` to `src/groovedex/config.py` (needs T001)

## Phase 2: User Story 1 - The copy (P1)

- [x] T003 [US1] Test in `tests/test_phone.py` with real files: each quality; tags, lyrics newer than in the database, loudness, a small cover; lossy and small FLAC files as they are; the same folders; two songs with one name, also by upper and lower case; the library unchanged (FR-001 to FR-004, FR-008)
- [x] T004 [US1] Test in `tests/test_phone.py`: nothing to do, new, changed, removed, another quality, a file that is gone; files of the person stay, also under a name that a song needs; a record with `..`; another library; a song that is in the database without its file, or on the disk without its entry; the old file after another format; a file that was cut (FR-005, FR-006, SC-001, SC-004)
- [x] T005 [US1] Test in `tests/test_phone.py`: a stop during `convert`, between a file and its record, and before the old file is gone; a song that fails keeps its older copy, and a change back to the old quality works; what a killed run left in `.tunedex-new`; a song that cannot be read; no room; no drive, no songs, no folder, another mount, no `ffmpeg`; two runs at once; `--dry-run` and the size; codes and data (FR-007, FR-009, FR-015, SC-002, SC-003)
- [x] T006 [US1] Add `src/groovedex/phone.py` with `Copy.library`, `Copy.songs`, `Mount.folder` and `Mount.at` of `data-model.md`, and the settings for `convert` (needs T002 to T005)
- [x] T007 [US1] Add the command `phone` to `src/groovedex/cli.py` and `src/groovedex/records.py`, and to the contracts of 001 (needs T006)

## Phase 3: User Story 2 - Smart playlists (P2)

- [x] T008 [US2] Test in `tests/test_groovedex.py`, beside the playlist tests: the three kinds and their order; several genres; a name with `/`; a list without songs goes, but for the one of the last 30 days; a file of the person stays; a CSV of the same name is refused; current after an import, and none without a first time (FR-010, FR-011)
- [x] T009 [US2] Test in `tests/test_phone.py`: the playlists in the copy, their paths, songs that are not there, a playlist that is gone, one of the person, a name with `?` (FR-012)
- [x] T010 [US2] Add the smart playlists with `Smart.marker` of `data-model.md` to `src/groovedex/playlist.py`, `--smart` to `src/groovedex/cli.py` and `records.py`, the call at the end of an import to `src/groovedex/importer.py`, and `Copy.playlists` of `data-model.md` to `src/groovedex/phone.py` (needs T006, T008, T009)

## Phase 4: User Story 3 - `--push` (P3)

- [x] T011 [US3] Test in `tests/test_phone.py` with a stand-in for `adb`: the first time, a change, nothing to do; names with spaces, quotes and `$`; other files stay, also under a name that a song needs; an error of `adb` while it lists; no phone, two, not allowed; a cut in the middle and between a file and the record; the question, and nobody who can answer (FR-006, FR-007, FR-013, FR-015)
- [x] T012 [US3] Add `push` to `src/groovedex/phone.py`, with `Copy.library`, `Copy.songs` and `Copy.playlists` of `data-model.md` as the record on the phone (needs T006, T011)

## Phase 5: The page

- [x] T013 Test the tools and settings in `tests/test_page.py`, `tests/test_accessibility.py` and `tests/test_same.py` (FR-014)
- [x] T014 Add them to `src/groovedex/ui.py` and `src/groovedex/page/page.js` (needs T007, T010, T012, T013)

## Phase 6: Polish

- [x] T015 `README.md`, `CHANGELOG.md`, `UI-LEDGER.md`
- [x] T016 `quickstart.md`, without step 6 if no phone is there; say so in `specs/DECISIONS.md`
- [x] T017 All tests and `ruff`; commit

T001 -> T002 -> T003 to T005 -> T006 -> T007, T010, T012 -> T014 -> T015 to T017. Story 1 alone can be released.
