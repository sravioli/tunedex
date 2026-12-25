# Feature Specification: CLI as a standalone tool and the engine of the page

**Feature Branch**: none (work goes straight to `main`)

**Created**: 2026-12-24

**Status**: Draft

**Input**: User description: "complete rework of the cli to work both as standalone and as the underlying engine of the ui."

## Background

The page (`groovedex ui`) is now the main way to use groovedex. It runs most of its tasks as CLI commands, but
the two have grown apart:

- **The page does things that the CLI cannot do**: analyze only the new audio, show the possible
  matches of a folder, hide a folder or a download, move a source folder to the trash, mark a suspect song
  as fine, and change the settings.
- **The page does some things in its own way**: it finds duplicate albums with its own steps around the
  shared rules, so the page and `groovedex dedupe` can give different results.
- **The page learns little from the CLI**: it gets text for people, plus a separate progress file that only
  the import and the check of songs use. It cannot tell in general what a command did.
- **The CLI is hard to learn**: 19 commands in one flat list, a library argument whose place differs, and
  related steps (`missing`, `download`, `repair`) under separate names.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Look after the library from the terminal alone (Priority: P1)

A person uses groovedex without the page, for example over SSH. The help shows where to start. They see what
needs attention, import what waits, choose matches, get missing songs, and correct or remove an album.

**Why this priority**: "Standalone" means that nothing needs the page. The new command structure is also
what the page will build on.

**Independent Test**: With a test library and test sources, do every task of the page from the terminal,
without starting the page.

**Acceptance Scenarios**:

1. **Given** a new user, **When** they run `groovedex --help`, **Then** the everyday commands come first and
   the others follow in named groups, each with one line of explanation.
2. **Given** folders that wait, skipped albums, missing songs and suspect songs, **When** the user runs
   `groovedex status`, **Then** they see the number of each and the command that deals with it.
3. **Given** an album without a sure match, **When** the user asks for its matches, **Then** they see the
   possible releases with their IDs, and can import the folder as one of them.
4. **Given** a library with missing songs, **When** the user runs `groovedex download`, **Then** groovedex finds
   the missing songs, shows them, asks, and downloads them, without a file passed from one command to another.
5. **Given** any command that works on a library, **When** the user adds `--library DIR`, **Then** it uses
   that library. Without it, the command uses the configured one.

---

### User Story 2 - The page runs on the CLI (Priority: P1)

A person clicks a button on the page. The page runs the same command that they could type, shows how far it
is, and shows the result by album and song instead of only a log.

**Why this priority**: This is the other half of the request. It makes sure that a fix or a rule counts in
both places.

**Independent Test**: For each action of the page, compare its effect and result with those of the matching
command on an identical copy of a test library.

**Acceptance Scenarios**:

1. **Given** a library with duplicate albums, **When** the user looks for them on the page and in the
   terminal with the same options, **Then** both list the same albums for the same reasons.
2. **Given** an import that runs from the page, **When** an album moves to its next step, **Then** the page
   shows that step for that album.
3. **Given** a task that ends with problems, **When** the page shows the result, **Then** it names each
   album or song concerned and the problem, without reading them from the log text.
4. **Given** a running task, **When** the user presses Stop, **Then** the command stops as with Ctrl+C, the
   library stays usable, and the page shows "Stopped", not a failure.
5. **Given** a finished or running task, **When** the user opens its log, **Then** they can still read the
   text that the command gives in a terminal.

---

### User Story 3 - Use groovedex in scripts and timers (Priority: P2)

A person runs groovedex from the qBittorrent hook, the automatic import or a script. It never waits for an
answer that nobody can give, and the script can tell what happened.

**Why this priority**: The page needs the same guarantees. The hook and the timer already work, so the
first duty is not to break them.

**Independent Test**: Run every command without a terminal and with `--json`, and check that it ends by
itself, that its output can be read by a program, and that its exit code is right.

**Acceptance Scenarios**:

1. **Given** the present qBittorrent hook and automatic import timer, **When** groovedex is updated,
   **Then** both keep working without a change to them, once `./install.sh` has run.
2. **Given** a command that removes something, **When** it runs without a terminal and without `--yes`,
   **Then** it changes nothing, says that `--yes` is needed, and reports wrong use.
3. **Given** `--json`, **When** a command runs, **Then** its standard output holds only machine-readable
   records and ends with one that gives the result.

---

### User Story 4 - Set up groovedex in one go (Priority: P2)

A new user runs `groovedex setup`. It asks for the library and source folders, offers the optional services,
says which helper programs are missing, and can turn on the automatic import.

**Why this priority**: Setup is spread over an install script, a settings file and the README. Current
users have already done it, so it comes after the core.

**Independent Test**: Start without a settings file, run `groovedex setup`, then import an album without
opening a settings file.

**Acceptance Scenarios**:

1. **Given** no settings, **When** the user completes `groovedex setup`, **Then** `groovedex import SOURCE`
   works without further settings.
2. **Given** existing settings, **When** the user runs `groovedex setup` and accepts every present value,
   **Then** the settings file does not change, comments included.
3. **Given** a missing helper program, **When** setup checks for it, **Then** it names the program and what
   does not work without it.
4. **Given** a user who cancels halfway, **When** setup ends, **Then** the earlier settings are unchanged.

---

### User Story 5 - Move over from the old commands (Priority: P3)

A person types a command from before the rework. groovedex tells them the new one.

**Why this priority**: It saves confusion, but only for a short time.

**Independent Test**: Run each command form of version 0.4.0 that no longer exists and check the answer.

**Acceptance Scenarios**:

1. **Given** a command that was renamed or merged, **When** the user runs it, **Then** groovedex prints the
   full new command, does nothing else, and reports wrong use.
2. **Given** a library folder given in its old place, **When** the command runs, **Then** groovedex does not
   take it for something else, and says to use `--library`.

### Edge Cases

- **No library is set**: a command that needs one says so and names `groovedex setup`. Plain `groovedex` in a
  terminal offers to start the setup. Without a terminal it ends like any other command: the page cannot
  open without a library until it has a setup screen of its own, which is the next feature.
- **The page already runs**: plain `groovedex` opens the running page instead of failing on the busy port. If
  another program, or a page of another library, has the port, it says so and opens nothing.
- **The settings file has an error**: `config` and `setup` still work as far as the file can be read, so that they
  can correct a wrong value. If it cannot be read at all, they name the line and change nothing.
- **Another task changes the library**: the command says that it waits, and goes on when the other one ends.
  This also counts between the page and a terminal.
- **The source or library drive is not connected**: the command says so and changes nothing. No song is
  recorded as lost because of it.
- **File names with line breaks, emoji or invalid characters**: machine-readable output stays valid and
  still identifies the file.
- **The reader of the output goes away** (`groovedex check | head`): no error trace, and no half-written file.
- **The process is killed**: the last record is missing, so the page or script treats the task as failed,
  not as successful.
- **An album changes between being listed and being acted on**: the action refuses and asks to list again.
- **A trash request for a folder that still downloads, waits in the queue or holds other albums**: refused,
  as now.

## Requirements *(mandatory)*

### Command structure

| Group | Command | Replaces |
|---|---|---|
| Everyday | `groovedex` | Opens the page, like `groovedex ui` |
| | `setup` | New |
| | `status` | New: what waits or needs attention |
| | `import SOURCE` | Same; `import --skipped` replaces `retry` |
| | `check` | Same; can also analyze only the new audio (`--new-audio`), and mark a suspect song as fine or not (`--fine`, `--not-fine`) |
| | `download` | `missing` (as `--list`), `download` (a CSV with `--from FILE`), and `repair` (as `--repair`); can also hide a download or show it again (`--hide`, `--show`) |
| | `auto` | Same |
| | `ui` | Same |
| One album | `album better FOLDER` | `better` |
| | `album matches FOLDER` | New: possible releases, for a source folder or a library album |
| | `album rematch FOLDER` | `rematch` |
| | `album remove FOLDER` | `remove` |
| Library | `inbox` | New: list, hide, show again or trash the folders that wait (`--hide`, `--show`, `--trash`) |
| | `discography ARTIST` | Same |
| | `hi-res` | Same; can also hide an album or show it again (`--hide`, `--show`) |
| | `dedupe`, `replaced`, `lyrics`, `diff OTHER`, `playlist [CSV]`, `backup` | Same |
| | `config` | New: show or change the settings |

### Functional Requirements

**Structure and use**

- **FR-001**: The CLI MUST offer the commands in the table above, and the help MUST show them in those groups.
- **FR-002**: Every command that works on a library MUST accept `--library DIR` and otherwise use the
  configured library. No command takes the library as a positional argument. `auto`, `config` and `setup` have
  no `--library`: they work with the settings themselves.
- **FR-003**: An option with the same meaning MUST have the same name in every command, and a short flag
  MUST have one meaning everywhere: `-h` help, `-V` version, `-n` dry run, `-y` yes, `-f` force, `-o` output,
  `-l` list, `-a` all, `-j` jobs, `-p` port. Other options have a long name only. Option names cannot be cut off.
- **FR-004**: `groovedex` without a command MUST open the page, or the page that already runs, also when it is
  started without a terminal, such as from a menu.
- **FR-005**: `groovedex status` MUST show the folders that wait, skipped albums, missing songs, suspect
  songs, failed downloads and the state of the automatic import, from what groovedex already knows. It MUST
  NOT use the network, nor ask slskd. Failed downloads are the songs and albums that nobody shared, and the
  albums that did not arrive whole, had to be asked for again and are still not complete. What the person
  has hidden, and missing songs that have come since, do not count. Without a list of missing songs it says that
  nobody has looked yet.
- **FR-006**: `groovedex download` MUST find the missing songs, show them and ask before it downloads.
  `--list` MUST stop after the list, and MUST still be able to write it as CSV or M3U. `--from FILE` MUST
  download the songs of any CSV with Exportify's columns instead. It asks only for missing songs that it found
  itself. What the person names (`--from`, `--only`, `--suspects`, `--repair`, `discography --download`) needs no
  question. `--only` takes songs from the last search, without a new one.
- **FR-026**: groovedex MUST keep one list of missing songs per library, which the page, `status` and
  `download` share. A file written with `--output` is a copy of it.
- **FR-007**: Everything else that the commands of version 0.4.0 can do MUST remain possible.

**Engine of the page**

- **FR-008**: Every action of the page that changes the library, the source folders, the settings or
  groovedex's records MUST be available as a CLI command.
- **FR-009**: The page MUST start all such actions, and all long tasks, through those commands. It MUST NOT
  have a second implementation of what a command does.
- **FR-010**: Every command except `ui` and `setup` MUST accept `--json`, which gives records that a program
  can read. Text for people MUST then go to the error output only.
- **FR-011**: With `--json`, a long task MUST report its progress as it happens: the album or song, its step
  or problem, and how much is done of the total where that is known.
- **FR-012**: With `--json`, every command that starts its work MUST end with one result record: whether it
  succeeded, had problems, was stopped or failed; what changed; and how many problems there were. Each
  problem has a record of its own before it, with the album or song.
- **FR-013**: The page MUST take progress, results and problems from these records, never from text for people.
- **FR-014**: The records MUST be documented in the repository, and tests MUST hold them to that.

**Scripts and safety**

- **FR-015**: A command MUST NOT ask questions without a terminal or with `--json`. If it needs an answer,
  it MUST change nothing and name the option that gives the answer. This is wrong use and ends the command
  before its work starts, so also before a long search.
- **FR-016**: Exit codes MUST be the same for all commands: 0 for success, 1 for a failure, problems found
  or a "no" to the question, 2 for wrong use, 130 for an interruption (Ctrl+C or a stop by the system).
  `--help` MUST explain them. Albums that `--auto` skips for lack of a sure match are not a problem: they are
  in the result, and the code stays 0. A service that does not answer is a failure, not wrong use.
- **FR-017**: A command that removes albums, deletes files or moves source folders to the trash MUST show
  what it will do and ask first, unless `--yes` is given. `import`, `album better`, `album rematch`,
  `download --suspects`, `replaced --restore` and `backup --restore` do not ask about what they replace, as
  now: it can be put back. All commands that remove or replace files or data, `playlist` too, MUST offer
  `--dry-run`. The exceptions are `config` and `setup`, which show the present values; `auto`, where
  `import --dry-run` shows the same; and `album better`, `download` and `discography --download`, which only
  ask for a download: the import after it has `--dry-run`.
- **FR-018**: `groovedex import SOURCE --auto --notify` and `groovedex auto` MUST keep their present behavior,
  including for the installed hook and timer.
- **FR-019**: Ctrl+C, and Stop on the page, MUST let the file being written finish and leave the library
  usable. Running the command again MUST be safe.

**Setup and settings**

- **FR-020**: `groovedex setup` MUST ask for the library, the source folders and the optional services, check
  for the helper programs, and offer the automatic import. It MUST save only at the end.
- **FR-021**: `groovedex config` MUST show and change every setting that the page can change, with the same
  checks, and MUST keep the comments of the settings file. Several settings given at once are checked together
  and saved all or none. The automatic import is turned on and off with `groovedex auto`.
- **FR-022**: Saved keys MUST NOT appear in any output. A key MUST be entered at a prompt or on the standard
  input, not as an argument, which would stay in the shell history.

**Moving over**

- **FR-023**: For at least one released version, each old command form that no longer exists MUST print its
  replacement and do nothing else.
- **FR-024**: Existing libraries, databases, records, backups and settings MUST work without a conversion
  by the user.
- **FR-025**: The README MUST describe the new commands in the same change.

### Key Entities

- **Command**: one task with its options. The same for a person, a script and the page.
- **Progress record**: one step of a running command, about one album or song.
- **Problem record**: what is wrong, with which album or song.
- **Result record**: the last record of a command: its outcome, what changed and the number of problems.
- **Waiting folder**: an album folder in a source: new, skipped, hidden or still downloading.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% of the actions of the page that change something can be done from the terminal.
- **SC-002**: For every such action, the page and the terminal give the same result on identical copies of a
  test library.
- **SC-003**: The first screen of the help shows at most 8 everyday commands, and the whole command list
  fits in 50 lines (40 until [007](../007-beets/spec.md) added its commands).
- **SC-004**: A new user gets from no settings to a first import with 2 commands, without editing a file.
- **SC-005**: `groovedex status` answers in under 2 seconds for a library of 1,000 albums.
- **SC-006**: No command waits for input when it runs without a terminal.
- **SC-007**: The installed hook and timer work with no change to them, once `./install.sh` has run after
  the update.
- **SC-008**: A step that a command reports shows on the page within 2 seconds.
- **SC-009**: 100% of the command forms of version 0.4.0 either still work or name their replacement.

## Assumptions

- **Users**: one person on one Linux computer. Sharing a library between people is out of scope.
- **Reading stays direct**: the page may read the library, covers and spectrograms with shared functions,
  without starting a command for each view. "Engine" covers changes and long tasks. Opening an artist counts as
  reading, though the page remembers the artist, with the function that `discography ARTIST` uses.
- **The queue stays with the page**, and so does Stop, which is Ctrl+C in a terminal: a command in a
  terminal waits for a running task, but does not join the page's queue.
- **Released together**: the page and the CLI always have the same version, so the records may change between
  versions as long as the documentation and the page change with them. Scripts can rely on the version number
  in each record.
- **Old commands do not run**: they only name the new command. Running them as before would keep two
  command structures alive.
- **Matching, tagging and audio rules do not change in this feature.** The fixes that come before it (stage 0
  of the plan) do change some: which lyrics and which shared songs are sure enough. Where the page and the
  CLI differ today, the plan names the difference and which behavior stays.

## Out of Scope

- Merging two editions of an album, and everything else in `specs/BACKLOG.md`.
- A setup screen on the page. It is the next feature, and can use `setup`'s checks and `config`.
- A desktop window, installers, and support for Windows or macOS.
- A new look or new sections for the page.
- A full-screen terminal interface, and shell completion.
