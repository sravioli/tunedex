# Tasks: Listen on the page

**Input**: [plan.md](./plan.md), [spec.md](./spec.md), [contracts/page.md](./contracts/page.md). Tests come first (Principle IV).

## Phase 1: The file (needed by both stories)

- [x] T001 Test `/audio` in `tests/test_page.py` by the contract: whole, each form of a range, after the end, several ranges; the limits of the contract; the same bytes as the file; a song by its number and a replaced file by its name; 404 for a number that is not there or is too large, a song of the database outside the library, a file that is gone, `..`, a path, and a file of the folder of replaced files that is no song; 403 from another website; 409 without a library; the library and the records are unchanged; a file that fails in the middle ends the connection; a large file is sent in blocks: a file of 200 MB without 20 MB more memory (FR-005, FR-006, FR-009, SC-002, SC-004)
- [x] T002 Test the numbers in the state in `tests/test_page.py`: songs, suspects, and replaced files with and without a song in the library (FR-001, FR-002, FR-008)
- [x] T003 Add `Site.audio_file`, `Handler.audio`, the policy and the numbers in the state to `src/groovedex/ui.py` (needs T001, T002)

## Phase 2: User Story 1 - Hear a song of the library (P1)

- [x] T004 [US1] Test the player in `tests/test_accessibility.py`, in Node: an album from the start and from a song; the next one, the last one; "Stop" on the song that plays, not on the one before; a late preview after a song that was started meanwhile; a preview after a song and the other way round; a file that cannot be played is named and nothing follows; what the screen reader hears; the focus after "Close" and "Next song"; another library closes it; a groovedex that is not running is not blamed on the song; a redraw leaves it alone; the test of the player from 003 changes with it; every button has a name of its own on the album, in "Needs attention" and in the replaced files (FR-001 to FR-004, FR-007)
- [x] T005 [US1] Make the player of `src/groovedex/page/page.js` play a list, and add "Play" to the album, its songs, the suspect songs and the replaced files; icons and quality in `index.html`, `page.css` (needs T003, T004)

## Phase 3: User Story 2 - Compare (P2)

- [x] T006 [US2] Test in `tests/test_accessibility.py`: "Compare" only with a song in the library; "Switch" keeps the position and the pause, also after two quick presses; a shorter file begins at its start; the name and the quality of the one that plays; the player stays after the end (FR-008, SC-003)
- [x] T007 [US2] Add "Compare" and "Switch" to `src/groovedex/page/page.js` and `index.html` (needs T005, T006)

## Phase 4: Polish

- [x] T008 `README.md`, `CHANGELOG.md`, `UI-LEDGER.md`
- [x] T009 `quickstart.md` in Chromium and Firefox, at 360 pixels and with the keyboard, and measure SC-001 and SC-003
- [x] T010 All tests and `ruff`; commit

## Phase 5: The bar, lyrics and the Inbox

- [x] T011 Test and write `timed_lines` in `src/groovedex/lyrics/formats.py`, `/api/lyrics`, `/api/songs` and the folders that wait in `src/groovedex/ui.py` (FR-010, FR-012)
- [x] T012 Test and write the bar, the lyrics, "Play" in the Inbox and at the number of a song, and the space bar in `src/groovedex/page/` (FR-010 to FR-013)
- [x] T013 Chromium at 1280 and 360 pixels, light and dark, with a pointer and the keyboard; all tests; the documents

T001, T002 -> T003 -> T005 -> T007 -> T008 to T010. Story 1 alone can be released.
