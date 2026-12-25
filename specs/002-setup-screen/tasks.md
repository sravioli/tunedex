# Tasks: Setup screen on the page

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md),
[contracts/page.md](./contracts/page.md), [quickstart.md](./quickstart.md)

**Tests**: required by Principle IV. In each phase they come first, and must fail before the code is written.

**Format**: `[ID] [P?] [Story] Description`. [P]: can be done at the same time as its neighbors (other files, no
dependency on an open task). [US1] to [US3]: the user stories of the spec.

## Phase 1: Setup

- [X] T001 Make a git worktree from `main` for this feature under `.claude/worktrees/`, as the installed `groovedex` runs from the main checkout, and check there that `uv run pytest` and `uv run ruff check .` pass

## Phase 2: Foundation (stops all stories)

- [X] T002 Test a page without a library in `tests/test_page.py`: `/api/state` gives `State.library`, `State.setup`, `State.settings` and the other fields of `data-model.md`, with no key in them and within 1 second (of `State.setup.programs` and `State.setup.timer` only that they are there: T018 tests their values); each request of the page other than those that [contracts/page.md](./contracts/page.md) allows gets 409 and changes nothing (take the paths from the source of `ui.py`, so that a new one is tested too); a request from another site gets 403; with a library there is no `setup` in the state (FR-002, FR-003, FR-005, FR-015, FR-016, SC-005)
- [X] T003 Let `Site` in `src/groovedex/ui.py` work with `library: Path | None`: `use` without a library, `state` with `State.library`, `State.setup`, `State.settings`, `State.sources`, `State.albums`, `State.waiting` and `State.job` as in `data-model.md` (until T019 `State.setup.programs` is empty and `State.setup.timer` false), one check in `Handler` before the requests are told apart, and `watch_downloads` passes over its round (needs T002)

**Checkpoint**: a `Site` without a library answers and refuses. Nothing starts it yet.

## Phase 3: User Story 1 - Set the folders on the first start (P1)

**Goal**: from no settings to the first import in the browser.

**Independent Test**: start the page without settings, enter a library and a source folder that holds an album, save, and
import that album, without a terminal and without a restart.

### Tests

- [X] T004 [P] [US1] Test the start in `tests/test_page.py` and `tests/test_setup.py`: `groovedex` without a terminal, and `groovedex` in a terminal after "no" and Ctrl+D, open the page; Ctrl+C ends with 130; `groovedex ui` opens it; `ui --source DIR` and `ui --old DIR` end with 2 and name `--library`; a second start opens the page that runs; another program at the port, and a page with another library, are told apart from it; a settings file that cannot be read, or has a number as library, ends with its name; `ui --library DIR` without settings opens the normal page. Change `test_plain_groovedex_offers_it` and `test_plain_groovedex_without_a_library` to this (FR-001, FR-002)
- [X] T005 [US1] Test saving in `tests/test_page.py`: a refused save leaves the settings file as it was, byte for byte, and gives the same reason as `groovedex config`, with those wrong values of `test_config_sets_all_or_none` in `tests/test_config.py` that the screen can send (folders and the slskd address, not errors in the words of a command) as one shared list; a right one keeps comments and other settings, and the state then has a library and no `setup`; a library that `groovedex config` sets meanwhile does the same; the queue is kept from then on, and `watch_downloads` works; a library folder that does not exist yet is allowed; of two saves the last one counts; after the save, the same server imports an album of the source folder, as `test_from_nothing_to_an_import` in `tests/test_setup.py` does in a terminal (FR-009, FR-012, FR-013, SC-001, SC-003, SC-004) (same file as T004: after it)
- [X] T006 [P] [US1] Test the screen in `tests/test_accessibility.py`, in Node: it shows at `#library`, `#inbox` and `#settings`, the navigation is empty, the present values are filled in, each field has a label, and each button a name of its own; what was typed survives a new state and a refused save; `look` loads the state while the screen shows, and not `/api/job`; when `setup` goes, the address becomes `#inbox` with source folders and `#library` without (FR-001, FR-004, FR-005, FR-010, FR-013)

### Code

- [X] T007 [US1] Start without a library in `src/groovedex/cli.py` (`ui_command`, `alone`) and `src/groovedex/ui.py` (`run`, `shown_at`), as in research 6 and 7; the terminal then says that the library is to be set on the page (needs T003, T004)
- [X] T008 [US1] Let `use_settings` in `src/groovedex/ui.py` take the first library, from the screen or a terminal, and start the queue then, as in research 5 (needs T005, T007)
- [X] T009 [US1] Move `part` and `secret` out of `general()` in `src/groovedex/page/page.js`, without a change to Settings (needs T006)
- [X] T010 [US1] Add the setup screen to `src/groovedex/page/page.js`: `draw` shows it while there is `State.setup` of `data-model.md`, with the library, the source folders and Save; it fills in only the fields it shows, so that `old`, `keep` and `prefer` are not sent; the form is `settings`, so that `saveSettings` works; it says that a library folder which does not exist yet is made by the first import; while it shows, `look` loads the state and asks neither for downloads nor for `/api/job`; `load` changes the address when `setup` goes (needs T008, T009)

**Checkpoint**: Story 1 of `quickstart.md`. This alone can be released.

## Phase 4: User Story 2 - Connect the optional services (P2)

**Goal**: slskd and Genius on the same screen, with a check of slskd.

**Independent Test**: with a stand-in for slskd, check a right key, a wrong key and an address where nothing answers,
and save in each case.

### Tests

- [X] T011 [P] [US2] Test `setup.slskd_problem` in `tests/test_setup.py` with the stand-in there: a right and a wrong key, nothing at the address, a slskd that says nothing (with a short limit), no key; the key is in no text. The present tests of the questions stay as they are (FR-007, FR-015)
- [X] T012 [P] [US2] Test `/api/slskd` in `tests/test_page.py` as in [contracts/page.md](./contracts/page.md), with and without a library: the typed key, the saved key for an empty one, the usual address for an empty one also if another is saved, an address that is none, no change to the settings file, no key in the answer; saving works when slskd does not answer, and with no key (FR-007, FR-011, FR-015)
- [X] T013 [P] [US2] Test in `tests/test_accessibility.py` that the screen has the address, the key and the token, says of a saved key only that it is set, and shows what the check said, also to a screen reader (FR-004, FR-005)

### Code

- [X] T014 [US2] Move the request to slskd out of `questions` in `src/groovedex/setup.py` into `slskd_problem(url, key)`, which the questions then use (needs T011)
- [X] T015 [US2] Add `POST /api/slskd` to `src/groovedex/ui.py`, with `config.checked` for the address; an empty one becomes `soulseek.DEFAULT_URL`, as `connect` would take the saved one (needs T012, T014)
- [X] T016 [US2] Add the services and "Check" to the setup screen in `src/groovedex/page/page.js` (needs T010, T013, T015)

**Checkpoint**: Story 2 of `quickstart.md`.

## Phase 5: User Story 3 - See what is missing, and import automatically (P3)

**Goal**: the missing helper programs, and the switch of the automatic import.

**Independent Test**: open the screen with one helper program missing, install it, check again. Save with the automatic
import on, and look at its state.

### Tests

- [X] T017 [P] [US3] Test in `tests/test_setup.py` that `setup.missing_programs` gives the names and texts that the questions print, and that one of `magick` and `convert` is enough (FR-006)
- [X] T018 [P] [US3] Test in `tests/test_page.py`: `State.setup.programs` and `State.setup.timer` of `data-model.md`, with a program or `systemctl` away and back again; saving works with a program missing; the automatic import without a source folder saves nothing; one that cannot start leaves the settings saved, the library set and an error that says both. In `tests/test_accessibility.py`: the list, "Check again" with the typed values kept, and the switch disabled with its reason without systemd (FR-006, FR-008, FR-011, FR-014)

### Code

- [X] T019 [US3] Move the look for helper programs out of `questions` in `src/groovedex/setup.py` into `missing_programs()`, which the questions then use, and give `State.setup.programs` and `State.setup.timer` of `data-model.md` their values in `src/groovedex/ui.py` (needs T017, T018)
- [X] T020 [US3] Add the list, "Check again" and the switch to the setup screen in `src/groovedex/page/page.js`; let `saveSettings` load the state after an error too, so that the page goes on if only the automatic import failed (needs T016, T019)

**Checkpoint**: Story 3 of `quickstart.md`.

## Phase 6: Finish

- [X] T021 [P] Describe the first start in the browser in `README.md`, also in its rows for `groovedex`, `ui` and `setup.py`; add the change to `CHANGELOG.md`; add the setup screen to `UI-LEDGER.md` as in the page without a mockup
- [X] T022 Do all of `quickstart.md` in Chromium, with folders of its own: the keyboard alone, 360 pixels wide, light and dark, and the time that a setup takes (SC-001, SC-002, SC-005, SC-006). Correct what it shows in `src/groovedex/page/page.js` and `src/groovedex/page/page.css` (needs T020)
- [X] T023 Run `uv run pytest` and `uv run ruff check .`, land on `main`, run `./install.sh`, and check that the page of the present settings opens as before (FR-002) (needs T021, T022)

---

## Dependencies

```text
Phase 1 -> Phase 2 -> Phase 3 (US1) -> Phase 4 (US2) -> Phase 5 (US3) -> Phase 6
```

- **US1** needs the foundation. **US2 and US3** need the screen of US1 (T010). Their server parts (T011, T012, T014, T015 and
  T017 to T019) do not need each other, but T014 and T019 both change `questions`, and T015 and T019 `ui.py`: not at the same time.
- T016 comes before T020, as both change the same screen.

## At the same time

- **US1**: T004 and T006. T005 follows T004 in the same file.
- **US2**: T011, T012 and T013.
- **US3**: T017 and T018.
- **Finish**: T021 next to T022.

## How to go about it

1. **First goal (MVP)**: phases 1 to 3. The first start works in the browser; keys go in Settings, as today.
2. **Then** US2 and US3, each by itself. Tests pass after each phase.
3. **Release** with phase 6.
