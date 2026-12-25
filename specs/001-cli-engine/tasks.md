# Tasks: CLI as a standalone tool and the engine of the page

**Input**: [spec.md](./spec.md), [plan.md](./plan.md), [research.md](./research.md), [data-model.md](./data-model.md),
[contracts/commands.md](./contracts/commands.md), [contracts/records.md](./contracts/records.md), [quickstart.md](./quickstart.md)

**Tests**: included. The spec (FR-014) and the constitution (IV) ask for them. A test comes first and fails
before the code is written. A task that names a test and code in one line also starts with the test.

**Order**: by user story, in the order of the plan's stages. Two stories are not in the order of their priority:

- US2 (P1) comes before US1 (P1): the page's actions become commands first, then all commands get their final names.
- US5 (P3) comes right after US1: a renamed command must name its replacement from the first day (constitution III).

| Phase | Stage in the plan | Lands on `main` |
|---|---|---|
| 1 and 2 | 1: packages and records | together |
| 3 (US2) | 2: the same actions in both | by itself |
| 4 (US1) and 5 (US5) | 3: new structure | together |
| 6 (US3) | 3: the guarantees for scripts | by itself |
| 7 (US4) | 4: setup | by itself |
| 8 | 5: small page fixes and release | by itself |

## Format: `[ID] [P?] [Story] Description`

- **[P]**: can run at the same time as the other [P] tasks next to it: other files, no waiting for an open task
- **[US1]** to **[US5]**: the user story in spec.md

## Rules for every task

- Work in a git worktree, never in the main checkout: the installed `groovedex` runs from there.
- `uv run pytest` and `uv run ruff check .` pass before each commit. Commits have no attribution lines.
- Never use the real library, settings or network in a test. `tests/conftest.py` gives each test its own folders.

---

## Phase 1: Setup

**Purpose**: the new packages, and an installation with the tested versions

- [X] T001 Add Typer (below its next minor version), tomlkit, Send2Trash and platformdirs with `uv add` to `pyproject.toml` and `uv.lock`, with the reason for each in the commit message
- [X] T002 [P] Give the versions of `uv.lock` to `uv tool install` as constraints in `install.sh` (`uv export`), and do not remove the working command before the new one is installed. Test in `tests/test_install.py`, with a made-up `uv` and a home folder of its own, that the constraints are passed on and that a failed installation leaves the working command. Try the whole way once with the real `uv`
- [X] T003 [P] Create `tests/test_cli.py` with a helper that runs a command as a real process without a terminal and returns exit code, standard output and error output. In `tests/conftest.py`, keep every test, also those with real processes, away from the person's own computer: a made-up `systemctl`, `notify-send` and browser, a trash inside the test's folders, and never port 8765

---

## Phase 2: Foundational

**Purpose**: Typer, and records, questions and exit codes that every command shares. Command names stay as in 0.4.0.

**⚠️ No user story can start before this phase is done**

### Pin the present behavior

- [X] T004 Write a table of all 19 commands of 0.4.0 with every option and the place of the library in `tests/test_cli.py`, and test that each form is accepted. It must pass before T007 starts
- [X] T005 [P] Test `import SOURCE --auto --notify` as `qbittorrent-hook.sh` calls it, and `auto` as the timer calls it, in `tests/test_hook.py`: the repair first, quiet folders only, a folder without a match again after a day, hidden folders passed over
- [X] T006 [P] Test the paths of settings, data and systemd unit folders with and without `XDG_CONFIG_HOME` and `XDG_DATA_HOME` in `tests/test_config.py`, as they are today

### Packages

- [X] T007 Move the commands from argparse to Typer in `src/groovedex/cli.py` with their present names, options and rules between options: `-h`, no completion options, no decorated traces, no cut-off option names, names of music only as `rich.text.Text`. Replace the parsed `import` arguments that `auto` gets with plain values in `src/groovedex/auto.py` and `src/groovedex/importer.py`
- [X] T008 Save settings with tomlkit in `src/groovedex/config.py`, and drop `value_end`. Test in `tests/test_config.py` that comments at the end of a line and inside lists stay, that the file keeps mode 0600 and that a link is followed
- [X] T009 Take the settings, data and downloads folders from platformdirs in `src/groovedex/config.py`, `src/groovedex/auto.py` and `src/groovedex/playlist.py`. T006 still passes
- [X] T010 Add one shared function for safe writing to `src/groovedex/config.py` and use it instead of the copies in `src/groovedex/strays.py`, `src/groovedex/spectrum.py`, `src/groovedex/discography.py`, `src/groovedex/auto.py`, `src/groovedex/playlist.py` and `src/groovedex/ui.py`
- [X] T011 Move folders to the trash with Send2Trash instead of `gio` in `src/groovedex/ui.py`. Test in `tests/test_results.py` that a trash that fails is reported and deletes nothing

### Records

- [X] T012 Write contract tests in `tests/test_records.py` for the form in `contracts/records.md`: one object per line, only ASCII, names with line breaks, emoji and bytes that are not UTF-8, unknown types and fields passed over, lines of two processes that never mix, a closed pipe
- [X] T013 Create `src/groovedex/records.py` to write and read records, with the rules of `data-model.md` for `ProgressRecord.v`, `ProgressRecord.type`, `ProgressRecord.step`, `ProgressRecord.path`, `ProgressRecord.done`, `ProgressRecord.total`, for `ProblemRecord.v`, `ProblemRecord.type`, `ProblemRecord.problem`, `ProblemRecord.path`, `ProblemRecord.text`, and for `ResultRecord.v`, `ResultRecord.type`, `ResultRecord.command`, `ResultRecord.outcome`, `ResultRecord.code`, `ResultRecord.problems`, `ResultRecord.error`, `ResultRecord.data`
- [X] T014 Add `--json` to every command but `ui` in `src/groovedex/cli.py`: standard output for records only (`os.dup2`), exactly one result at the end (`data-model.md` `ResultRecord.outcome` and `ResultRecord.code`), also for errors and stops, none for wrong use
- [X] T015 Hand the record channel and its lock file to beets in `run_beets` in `src/groovedex/config.py` (`pass_fds`, environment variable), and write the steps of an album through it in `src/beetsplug/album_progress.py`
- [X] T016 Create `src/groovedex/ask.py`, the only place that asks: without a terminal or with `--json` a command that will need an answer ends with code 2 before its work starts, so also before a long search, and names the option that answers; a "no" ends with code 1 and outcome `declined`. Use it for the questions in `src/groovedex/albums.py`, `src/groovedex/dedupe.py`, `src/groovedex/playlist.py` and `src/groovedex/hires.py`, for `import` without `--auto` and for `playlist` without a CSV. Tests in `tests/test_cli.py`

### Every command reports

- [X] T017 Write progress, problems and `data` of `import` and `auto` in `src/groovedex/importer.py`, `src/groovedex/notify.py` and `src/groovedex/auto.py`. Albums that `--auto` skips, with the reason, and videos that were left out are in `data` and leave the code at 0. A folder that could not be imported is the problem `not imported`, an error of beets in a late step `step failed`. Test all in `tests/test_results.py`
- [X] T018 [P] Write progress, problems and `data` of `check` and `lyrics` in `src/groovedex/check.py` and `src/groovedex/lyrics/__init__.py`, with the counts `word`, `line`, `plain`, `none` and `kept`. The warnings of `check` are in `data`, not problems
- [X] T019 [P] Write progress, problems (`not downloaded`, `service`) and `data` of `missing`, `download`, `repair`, `better` and `discography` in `src/groovedex/missing.py`, `src/groovedex/soulseek.py` and `src/groovedex/discography.py`
- [X] T020 [P] Write progress, problems (`not removed`, and `step failed` for `rematch` and `replaced --restore`) and `data` of `dedupe`, `remove`, `rematch` and `replaced` in `src/groovedex/dedupe.py` and `src/groovedex/albums.py`
- [X] T021 [P] Write `data` of `backup`, `playlist`, `diff` and `hi-res` in `src/groovedex/backup.py`, `src/groovedex/playlist.py`, `src/groovedex/diff.py` and `src/groovedex/hires.py`. A playlist that cannot be written is a failure with code 1, not 2
- [X] T022 Test in `tests/test_records.py` that each command that exists by now gives every `data` key, step and problem name that `contracts/records.md` lists for it, and no other, also when there is nothing to report, and that `dry_run` is true for a preview that changed nothing. An old command uses the name and the `data` of its new form
- [X] T023 Test Ctrl+C, SIGTERM and SIGHUP for each long command in `tests/test_stop.py`: code 130, outcome `stopped`, a library that stays usable, and a second run that finishes. Correct `src/groovedex/cli.py` where one fails

### The page reads the records

- [X] T024 Run commands with `--json` in `Site.run_commands` in `src/groovedex/ui.py`: read records and log at the same time, ask for no colors, count a missing result as failed, and delete `src/groovedex/progress.py`. Test in `tests/test_page.py`: a command that ends without a result counts as failed, one that was stopped does not, and one that ends with code 2 shows its message as the reason
- [X] T025 Take steps, problems, `Stopped` and failure from the job's records in `src/groovedex/page/page.js`, with a text for each problem name of `contracts/records.md`. Test in `tests/test_page.py` that a step is in the page's state within 2 seconds (SC-008)
- [X] T026 Describe `--json` and the exit codes in `README.md`, do "Stage 1" and "Safety" of `quickstart.md`, land on `main`, run `./install.sh` and restart the page (the restart is left to the person whose page it is)

**Checkpoint**: groovedex works as before, and each command can be read by a program

---

## Phase 3: User Story 2 - The page runs on the CLI (Priority: P1) 🎯 MVP

**Goal**: each button of the page runs a command that a person can type, and the page has no copy of what it does.

**Independent Test**: do each action of the page and its command on two identical copies of a test library. Both
give the same files, database, records and result.

### Tests for User Story 2

- [X] T027 [US2] Write a comparison test in `tests/test_same.py` with a table of all actions of the page (each `/api/` request that changes something or starts a task) and the command for each. An action without a command fails the test (SC-001, SC-002), except those that `spec.md` leaves to the page: its queue, Stop, and remembering the artist that was opened

### New commands, with `--library` from the start

- [X] T028 [P] [US2] Turn `src/groovedex/matches.py` into `album matches FOLDER...` with `--artist`, `--album` and `--release`, for source folders and library albums. "MusicBrainz did not answer" is a failure, not an empty list. Test in `tests/test_matches.py`
- [X] T029 [P] [US2] Create `src/groovedex/inbox.py` from `waiting`, `hidden_folders`, `hide_folders` and `trash` of `src/groovedex/ui.py`: list with `data-model.md` `WaitingFolder.path` and `WaitingFolder.state`, `--hide`, `--show`, `--trash` with `--yes` and `--dry-run`, and `--source`, which the page passes on when it was started with other sources. The trash refuses folders that download, hold other albums or are in the page's saved queue, and hides the downloads of what it took, as now, or they would come again. Test in `tests/test_inbox.py`
- [X] T030 [US2] Add the command `config` to `src/groovedex/config.py` with the checks of `save_settings` in `src/groovedex/ui.py` and the rules of `data-model.md` for `Setting.library`, `Setting.source`, `Setting.old`, `Setting.keep`, `Setting.prefer`, `Setting.slskd_url`, `Setting.slskd_key` and `Setting.genius_token`: show, and set one or several with `NAME=VALUE`, checked together and saved all or none; secrets only with `NAME=-`. Test in `tests/test_config.py` that a wrong value saves none of them, that library and sources can move at once, that a wrong value in the file can be corrected with `config`, that a file that cannot be read is named and not changed, that two saves at the same time lose nothing, and that no output shows a key
- [X] T031 [P] [US2] Add `--new-audio`, `--fine FILE` and `--not-fine FILE` to `check` in `src/groovedex/check.py`, from `start_analysis` and `set_ok` of `src/groovedex/ui.py`. Test in `tests/test_check.py`, with a stop halfway that keeps what was analyzed
- [X] T032 [P] [US2] Add `--hide ALBUM` and `--show ALBUM` to `hi-res` in `src/groovedex/hires.py`, from `set_no_hires` of `src/groovedex/ui.py`, with a file lock in place of the page's own. Test in `tests/test_results.py`, also two at the same time
- [X] T033 [US2] Add `--hide ID` and `--show ID` to `download` in `src/groovedex/discography.py`, and show a hidden song or album again when it is downloaded, which only the page does now. `--hide` also ends the daily search for it ("Stop looking"), and `discography ARTIST` remembers the artist as the page does. Test in `tests/test_downloads.py`
- [X] T034 [US2] Give `dedupe` in `src/groovedex/dedupe.py` the rows that the page shows (kept folder, reasons, lost titles, songs), incomplete albums with their reason, and `--only FOLDER`. It refuses an album that is no longer among those found, and one with a reason against it unless `--force` is given. Test in `tests/test_safety.py`
- [X] T035 [US2] Keep one list of missing songs per library, `missing.csv` in the output folder, with the rules of `data-model.md` `MissingList`, in `src/groovedex/missing.py`. Each search that finishes writes it, whatever its options, and `--output` writes a copy. A search that fails or is stopped leaves the earlier list. Without `--output` or a CSV, `missing` and `download` use this list and no longer `missing.csv` in the current folder. The page, the download and the daily search in `src/groovedex/discography.py` read it. Test in `tests/test_downloads.py`
- [X] T036 [US2] Connect the new commands and options in `src/groovedex/cli.py`, and add their records and `data` to the tests in `tests/test_records.py`

### The page uses them

- [X] T037 [US2] Start `album matches`, `inbox`, `config`, `check --new-audio`, `--fine`, `--not-fine`, `hi-res --hide` and `download --hide` from `src/groovedex/ui.py`, and delete its own versions. A saved form is one `config` call with all its values, then `auto --on` or `--off` if that changed; if only the second one fails, the page says that the settings are saved. Hiding, marking as fine and the search for matches answer at once, also while a long task runs: they are not part of the queue and do not wait for the library's lock. A new search for matches ends the one before. Test that in `tests/test_page.py`. Keys go through the standard input, and names that start with `-` are safe
- [X] T038 [US2] Run `dedupe --dry-run` for "find" and `dedupe --only FOLDER --yes` for "remove" in `src/groovedex/ui.py`, the second with the options of the first, and with `--force` if the person ticked an album with a reason against it, and delete `find_duplicates`, `remove_duplicates` and the page's own missing list
- [X] T039 [US2] Show incomplete duplicates with their reason and not ticked, drop "Also incomplete albums", and take from the server which folders are ready and that an album is asked for once, in `src/groovedex/ui.py` and `src/groovedex/page/page.js`. Test in `tests/test_page.py` what the page's state says of ready folders and of duplicates that cannot be removed
- [X] T040 [US2] Let settings changed in the terminal reach the open page, and do not switch the library when a page that was started with another one saves a setting, in `src/groovedex/ui.py`. Test in `tests/test_page.py`
- [X] T041 [US2] Start queue entries saved by 0.4.0, and keep and show one that cannot start with its reason, by the rules of `data-model.md` `QueueEntry`, in `src/groovedex/ui.py` and `src/groovedex/page/page.js`. Test in `tests/test_page.py`
- [X] T042 [US2] Send a Content-Security-Policy and refuse requests from other sites by `Sec-Fetch-Site`, also for reading, in `src/groovedex/ui.py`. A request without that header, as from a script on this computer, stays allowed. The style attributes that `page.js` writes keep working. Move the script inside `src/groovedex/page/index.html` to a file, and allow the picture sites that the page uses. Test in `tests/test_page.py`
- [X] T043 [US2] Show the first view in under 2 seconds with 1,000 made-up albums and under 5 seconds with 5,000: read the songs once, remember the old library, keep the log short, in `src/groovedex/ui.py`. Test the time with 1,000 made-up albums in `tests/test_page.py`. Measure both sizes before and after, and write both numbers in the commit message
- [X] T044 [US2] Do "Stage 2" and "Safety" of `quickstart.md`, bring the new commands into `README.md` and the changes of the page into `UI-LEDGER.md`, land on `main`, run `./install.sh` and restart the page (the restart is left to the person whose page it is)

**Checkpoint**: the comparison test passes for every action of the page

---

## Phase 4: User Story 1 - Look after the library from the terminal alone (Priority: P1)

**Goal**: the final commands, a help that shows where to start, `status`, and plain `groovedex`.

**Independent Test**: with a test library and test sources, do every task of the page from the terminal,
without starting the page.

**Lands together with Phase 5.** T048 to T050 only add something and are commits of their own. T051 to T058 are one
commit, with the tests of T045: all callers change with the names.

### Tests for User Story 1

- [X] T045 [US1] Test the final structure in `tests/test_cli.py` against `contracts/commands.md`: each command and option, the rules between options, `--library` everywhere but in `auto` and `config`, and never positional, each short flag with one meaning, groups in the help, at most 8 everyday commands and 40 lines (SC-003). `setup` joins this test in T067
- [X] T046 [P] [US1] Test `status` in `tests/test_status.py`: the six parts, a command named for each, no network and no slskd, no list of missing songs yet, hidden downloads and songs that have come since left out, nothing set up, a drive that is not connected, under 2 seconds with 1,000 made-up albums (SC-005)
- [X] T047 [P] [US1] Test plain `groovedex` in `tests/test_page.py`: it opens the page, or the running one, also without a terminal; without a library it ends with code 2, and another program or another library's page on the port is named

### Implementation for User Story 1

- [X] T048 [US1] Add `--dry-run` to `remove`, `rematch`, `replaced`, `backup --restore`, `lyrics` and `playlist` in `src/groovedex/albums.py`, `src/groovedex/backup.py`, `src/groovedex/lyrics/__init__.py` and `src/groovedex/playlist.py`. Test in `tests/test_safety.py` that files, database and records stay the same, and in `tests/test_records.py` that the result has `dry_run` true
- [X] T049 [US1] Create `src/groovedex/status.py` from the saved records alone, with failed downloads as FR-005 defines them and `missing` as null without a list. Connect it in `src/groovedex/cli.py`, name the final commands, and add its `data` to `tests/test_records.py`
- [X] T050 [US1] Open the page with plain `groovedex`, or the one that runs, in `src/groovedex/cli.py` and `src/groovedex/ui.py`
- [X] T051 [US1] Give the commands their final names, groups, `--library` and short flags in `src/groovedex/cli.py`, with `-V` and the exit codes explained in the help
- [X] T052 [US1] Make `download` find, show, ask and download in `src/groovedex/missing.py` and `src/groovedex/soulseek.py`, with `--list`, `--from FILE`, `--suspects`, `--repair`, and `--only` for songs of the last search, without a new one, or for the albums of `--repair`. It asks only for the missing songs that it found itself (FR-006). `--repair` stays silent when there is nothing to do. Test in `tests/test_downloads.py`: the songs shown and a yes, a no, `--yes`, `--list` with and without `--output`, `--from`, `--only` without a search, and no terminal, which ends before the search
- [X] T053 [US1] Make `import --skipped` replace `retry` in `src/groovedex/cli.py`, with `--list` and the options of `retry`. Test in `tests/test_cli.py`: skipped folders offered, none left, a folder that is gone, and a SOURCE or `--auto` with it refused
- [X] T054 [US1] Use the new forms in `src/groovedex/ui.py` (all missing songs: `download --from` with the kept list, as the page shows it already), `src/groovedex/auto.py` and `qbittorrent-hook.sh`. The calls `import SOURCE --auto --notify` and `auto` stay as they are, and T005 still passes
- [X] T055 [US1] Name the new commands in all messages of `src/groovedex/`, in `src/beetsplug/` and in `src/groovedex/page/page.js`. Test in `tests/test_cli.py` that no message names a command that does not exist
- [X] T056 [US1] Describe the new commands in `README.md` (FR-025)

**Checkpoint**: every task of the page can be done from the terminal

---

## Phase 5: User Story 5 - Move over from the old commands (Priority: P3)

**Goal**: an old command names the new one and does nothing.

**Independent Test**: run each form of the table from T004 that no longer exists, and check the answer.

- [X] T057 [US5] Change the table of T004 in `tests/test_cli.py`: each form either works as before or prints its replacement with code 2 and changes nothing, also with a library in its old place, `retry --list`, `import SOURCE DESTINATION`, `playlist -n` and cut-off names (SC-009)
- [X] T058 [US5] Print the full new command for each old form of `contracts/commands.md` in `src/groovedex/cli.py`, with the values that the person typed, quoted for the shell
- [X] T059 [US5] Do "Stage 3" and "Safety" of `quickstart.md`. Land Phases 4 and 5 on `main`, run `./install.sh`, restart the page, and check that the installed timer still runs

**Checkpoint**: old habits lead to the new commands

---

## Phase 6: User Story 3 - Use groovedex in scripts and timers (Priority: P2)

**Goal**: no command waits for an answer that nobody can give, and a script can tell what happened.

**Independent Test**: run every command without a terminal and with `--json`. Each ends by itself, with valid
records and the right exit code.

The parts are made in Phase 2. Here the final commands are held to them, and what fails is corrected.

- [X] T060 [US3] Test every final command in `tests/test_cli.py` without a terminal, with and without `--json`: it ends by itself, asks nothing, gives valid records with one result at the end, and has the right exit code (SC-006)
- [X] T061 [P] [US3] Test in `tests/test_safety.py` a killed process, a full disk, a source or library drive that is not connected, an album that changed since it was listed, and a reader of the text that goes away (`groovedex check | head`): nothing is lost, nothing counts as success, no error trace and no half-written file
- [X] T062 [P] [US3] Test in `tests/test_config.py` that no command, error, record, log or backup shows `slskd_key` or `genius_token`, also when a service answers with an error
- [X] T063 [P] [US3] Test in `tests/test_hook.py` that a command says it waits while another one or the page changes the library, and then goes on, and that the hook and the timer unit of 0.4.0 work unchanged (SC-007)
- [X] T064 [US3] Correct what T060 to T063 find in `src/groovedex/`, add an example for scripts to `README.md`, do "Safety" of `quickstart.md`, land on `main`, run `./install.sh` and restart the page (the restart is left to the person whose page it is)

**Checkpoint**: groovedex can be used by a program without surprises

---

## Phase 7: User Story 4 - Set up groovedex in one go (Priority: P2)

**Goal**: from no settings to a first import with 2 commands.

**Independent Test**: start without a settings file, run `groovedex setup`, then import an album without opening
a settings file.

- [X] T065 [US4] Test `setup` in `tests/test_setup.py`: from nothing to an import, all present values accepted with an unchanged file, a cancel halfway that changes nothing, a missing helper program, a wrong folder, a settings file with a wrong value or that cannot be read, and no terminal, which ends with code 2
- [X] T066 [US4] Create `src/groovedex/setup.py`: library, sources, slskd and Genius with the checks of `config`, helper programs with what does not work without each (ffmpeg, flac, fpcalc, ImageMagick), whether slskd answers, and the automatic import. It saves once, at the end, in a private file
- [X] T067 [US4] Connect `setup` in `src/groovedex/cli.py` and add it to the test of the structure in `tests/test_cli.py`, let commands without a library name it, and let plain `groovedex` in a terminal offer it when there are no settings
- [X] T068 [US4] Begin `README.md` with `setup`, do "Stage 4" and "Safety" of `quickstart.md`, land on `main` and run `./install.sh`

**Checkpoint**: a new user needs no settings file

---

## Phase 8: Polish and release

- [X] T069 [P] Correct the page for keyboard and screen reader in `src/groovedex/page/page.js` and `src/groovedex/page/page.css`: contrast of small counts, messages in Discover, buttons that say which album, focus behind the bottom bar. Test the contrast and the names of the buttons in `tests/test_accessibility.py`; try keyboard and screen reader by hand, and write what was tried in the commit message. (Tried with the names that Chromium gives to a screen reader; a real screen reader was not at hand)
- [X] T070 Let Stop work a second time if a task hangs, draw the spectrum of songs under 30 seconds, and let "Preview only" work with a chosen release (`--release` with `--dry-run`, also in `contracts/commands.md`), in `src/groovedex/ui.py`, `src/groovedex/importer.py` and `src/groovedex/cli.py`. Test in `tests/test_page.py` and `tests/test_cli.py`
- [X] T071 Write `CHANGELOG.md` with the renamed commands, bring the changes of this phase into `UI-LEDGER.md`, and say in `README.md` that `./install.sh` runs after every update
- [X] T072 [P] Open settings, database, records and a backup made by 0.4.0 with the new version, in `tests/test_safety.py` (FR-024)
- [X] T073 Do all of `quickstart.md` on a copy of a small library with folders of its own, and check SC-001 to SC-009 one by one
- [X] T074 Set version 0.5.0 in `pyproject.toml` and `uv.lock`, land on `main`, tag `v0.5.0`, run `./install.sh` and restart the page (the restart is left to the person whose page it is)

---

## Dependencies

```text
Phase 1 -> Phase 2 -> Phase 3 (US2) -> Phases 4 + 5 (US1, US5) -> Phase 6 (US3) -> Phase 8
                                                              \-> Phase 7 (US4) -/
```

- **Phase 2** stops everything else. In it: T004 before T007; T008 before T009 and T010; T012 before T013; T013
  before T014 to T016; T014 to T016 before T017 to T021; T017 to T021 before T022 and T023; T024 before T025.
- **US2** needs the records. In it: T028 to T035 before T036; T036 before T037 and T038; T030 before T040.
- **US1** needs the new commands of US2, as they get their place in the structure. T045 to T047 come first.
- **US5** is one commit with T051 to T056 of US1.
- **US3 and US4** need the final names, but not each other.

## At the same time

- **Phase 1**: T002 and T003, after T001.
- **Phase 2**: T005 and T006 next to T004. T018 to T021 are four groups of files.
- **US2**: T028, T029, T031 and T032 are different modules.
- **US1**: T046 and T047, while T045 is written.
- **US5**: none, as both tasks are in one commit with T051.
- **US3**: T061 to T063 are three test files.
- **US4**: none, but the phase can run next to US3.
- **Phase 8**: T069 next to T072. T071 comes after T069 and T070, as it describes them.

Several tasks change `src/groovedex/cli.py` or `src/groovedex/ui.py`. Those never run at the same time.

## How to go about it

1. **First goal (MVP)**: Phases 1 to 3. The page then runs on the CLI, and nothing has a new name yet. Use it for some
   days before going on.
2. **The new structure**: Phases 4 and 5 in one step. This is the change that a person notices.
3. **Scripts, then setup**: Phases 6 and 7, each by itself.
4. **Release**: Phase 8.

Stop at each checkpoint: tests pass, `quickstart.md` is done for that stage, and groovedex works from `main`. To go
back, use the tag `v0.4.0` and the backup made before stage 0.
