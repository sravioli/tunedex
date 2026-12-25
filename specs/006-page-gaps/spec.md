# Feature Specification: What the command line can do and the page cannot

**Feature Directory**: `specs/006-page-gaps`

**Created**: 2026-12-25

**Status**: Approved in the plan of 2026-12-25

**Input**: "scour the whole codebase for all the cli functionalities that are not present on the ui"

## User Scenarios & Testing

### User Story 1 - Read a result on the page, not in the log (Priority: P1)

Some tasks give a result that the page only shows as lines of a log, which the next task replaces. The person wants it as a list.

**Independent Test**: on a small library, run each of the four tasks from the page and compare the list with the text of the command.

**Acceptance Scenarios**:

1. **Given** a library and another folder, **When** the person compares them, **Then** they see the albums only here, those only there, the songs that one side lacks, and which side has the better quality.
2. **Given** a library, **When** the check ends, also if it found problems, **Then** its warnings are listed by kind and album: small covers, no synced lyrics, no match, repeated songs, live songs, albums that share songs.
3. **Given** an import that was started on the page, **When** it ends or is stopped, **Then** the list of imports says what was added, how many folders need a choice, and how many videos were left out.
4. **Given** playlists made from ListenBrainz, **When** the person opens the result, **Then** each playlist lists the songs that the library lacks, with "Download", and those found by a similar title.
5. **Given** a task that failed or was stopped before it had a result, **When** the person opens its list, **Then** the older result is still there, with its time. An incomplete one is never shown as complete.

---

### User Story 2 - Do on the page what needs the terminal today (Priority: P2)

**Independent Test**: each action on the page and its command do the same to the same library (`tests/test_same.py`).

**Acceptance Scenarios**:

1. **Given** a folder outside the source folders, **When** the person enters its path, **Then** its albums are imported.
2. **Given** a source folder that was imported before, **When** the person chooses it, **Then** it is imported again, or goes to the trash. What an import replaces goes to `.replaced`.
3. **Given** downloads that were taken off the list, **When** the person opens the Inbox, **Then** they are listed under "Hidden by you", with "Show again".
4. **Given** a backup on another disk, **When** the person enters its path, **Then** the page asks, says to use only backups of their own, and restores it.
5. **Given** the lyrics tool, **When** the person chooses "Only say what would change", **Then** nothing is written.
6. **Given** a checked playlist, **When** the person makes it, **Then** they can give it another name.
7. **Given** the import options, **Then** they have the number of songs whose lyrics are looked up at the same time, and a desktop notification at the end, which is off by default.

---

### User Story 3 - Say what the command line says (Priority: P3)

**Acceptance Scenarios**:

1. **Given** an slskd key, **When** an album is under 24-bit or a song is suspect, **Then** the links to the shops are there beside the download.
2. **Given** a library folder that is not there, **Then** the page says so.
3. **Given** that nobody has looked for missing songs, **Then** "Needs attention" says so, and does not say that nothing is missing.
4. **Given** a library, **Then** Settings can check slskd, and names the helper programs that are missing.
5. **Given** an old library without a groovedex database, **Then** "Left to rebuild" says that, and not "Everything is rebuilt".
6. The Inbox can copy the path of a folder, and Settings shows the version.

## Requirements

- **FR-001**: Each action MUST run the command that a person would type (constitution, principle III).
- **FR-002**: Lists MUST come from the records of the command, never from its text.
- **FR-003**: A result MUST name its time, and be replaced only by a complete newer one.
- **FR-004**: Results stay until groovedex stops, as the duplicate albums do. They are not saved.
- **FR-005**: Every button MUST have a name of its own for a screen reader.

## Out of scope

- `--dry-run` for remove, rematch, replaced, trash, backup, and smart or ListenBrainz playlists; `hi-res --open`; `playlist --output`; waiting for the Exportify download; one `auto` round now.
- "as Tracks" and "Group albums" of beets, and matching by sound in "Choose a match": they need options of the command line first.

## Success Criteria

- **SC-001**: After any of the four tasks of story 1, the person does not need the log to know the result.
- **SC-002**: Everything in stories 1 to 3 works without a terminal.
