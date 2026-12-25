# Feature Specification: Listen on the page

**Feature Directory**: `specs/004-listen`

**Created**: 2026-12-25

**Status**: Approved in the plan of 2026-12-24

**Input**: "a play button on the page: for songs of the library, suspect songs and replaced files; one small player at the bottom; compare a replaced file with the present one at the same position"

## User Scenarios & Testing

### User Story 1 - Hear a song of the library (Priority: P1)

The person looks at an album and wants to hear a song, or the whole album, without another program. Also a song that groovedex calls suspect: the spectrum says
where the sound stops, the ear says whether that matters.

**Why this priority**: the page asks "Is this song fine?" and gives no way to hear it.

**Independent Test**: open an album with two songs, play it, jump to the middle of the first song, wait for the second one, and go to another section meanwhile.

**Acceptance Scenarios**:

1. **Given** an album, **When** the person presses "Play" on it, **Then** its first song plays, and the others follow in their order.
2. **Given** a song in the list of an album, **When** the person presses its "Play", **Then** that song plays, and then those after it.
3. **Given** a song that plays, **When** the person goes to another section or a task changes the page, **Then** it goes on, and the player stays.
4. **Given** a song that plays, **When** the person moves the player to another position, **Then** it plays from there, also in a file of some hundred megabytes.
5. **Given** a suspect song, in "Needs attention" or on its album, **When** the person presses "Play", **Then** exactly that file plays.
6. **Given** a file in a format that the browser cannot play, or one that is gone, **When** the person presses "Play", **Then** the page says so.

---

### User Story 2 - Compare a replaced file with the present one (Priority: P2)

A better copy has replaced a song. Before the person deletes the old file for good, they want to hear both.

**Why this priority**: deleting for good cannot be undone. Story 1 must be there first.

**Independent Test**: with a replaced file whose song is in the library, press "Compare", switch in the middle, and see that the position stays.

**Acceptance Scenarios**:

1. **Given** a replaced file whose song is in the library, **When** the person presses "Compare", **Then** the old file plays, and the player says which one it is and its quality.
2. **Given** a comparison, **When** the person presses "Switch", **Then** the other file plays from the same position, or stays paused there.
3. **Given** a replaced file whose song is no longer in the library, **When** the person looks at it, **Then** it has "Play" but no "Compare".

### Edge Cases

- **The file is replaced or moved while it plays**: what plays goes on or ends with a message. The next press plays the file that is there then.
- **The drive is not connected**: the page says that the song cannot be played.
- **Two pages at once**: each has its own player.
- **A preview plays, and the person plays a song, or the other way round**: there is one player, and the last press counts.
- **The other file is shorter than the position**: it plays from its beginning.
- **A dialog is open** (the spectrum, a question): what plays goes on, and the player can be used again once the dialog is closed.
- **The library is changed in Settings while a song plays**: the player closes.
- **"Play" is pressed twice, or another song while the first one still loads**: the last press counts.
- **A song of the database whose file is outside the library** (an import that was cut off): it is not given out.
- **A task runs**: listening does not wait for it, and it does not wait for listening.

## Requirements

### Functional Requirements

- **FR-001**: The page MUST play the songs of the library, one song or an album in its order from a chosen song on.
- **FR-002**: The page MUST play each suspect song, also those that the person called fine, and each replaced file, where it lists them.
- **FR-003**: The page MUST have one player for songs and previews. It MUST stay, and go on, while the person uses the page or the page is redrawn.
- **FR-004**: The person MUST be able to pause, to go to any position, to go to the next song and to close the player, also with the keyboard alone, whose focus MUST NOT get lost by it. A screen reader MUST hear which song plays.
- **FR-005**: The page MUST play the file as it is, without converting it and without changing it.
- **FR-006**: groovedex MUST give out only songs of the library, files in its folder of replaced files and songs of the folders that wait (FR-010), only to this page, and only on this computer. A name that points elsewhere MUST be refused.
- **FR-007**: If a file cannot be played, the page MUST say which one, and MUST NOT go on to the next one in silence.
- **FR-008**: "Compare" MUST be there for each replaced file whose song is in the library, MUST name which of the two plays and its quality, and MUST switch at the same position.
- **FR-009**: Listening MUST NOT write anything: no count of plays, no history.

- **FR-010**: The page MUST play the songs of a folder that waits for the import, in their order, without importing or changing it. Of the sources it MUST give out only songs inside such a folder.
- **FR-011**: The player MUST show the cover, the song, the artist and the album, with a link to the album if it is in the library, and MUST have the song before and after, the position and the volume.
- **FR-012**: The page MUST show the lyrics that are in the file. If they have times, it MUST mark the line and the words that are sung, and go to a line that the person presses. It MUST say so if there are none.
- **FR-013**: While something is in the player, the space bar MUST play and pause, whatever has the focus, except where a space is written or ticks a box.

### Key Entities

- **Song that can be played**: a title, an artist, a quality, and where the page gets it: the number of the song in the library, the name of a replaced file, or a folder that waits and the name of a file in it.
- **What plays**: a list of such songs and which one of them; or two files to compare.

## Success Criteria

- **SC-001**: A song of 250 MB begins within 1 second of the press, and within 1 second after a jump to its middle.
- **SC-002**: groovedex needs less than 20 MB of memory more while such a song plays.
- **SC-003**: After "Switch", the position differs by less than half a second.
- **SC-004**: Every request for a file that is neither a song of the library nor a replaced file is refused.

## Assumptions

- The browser plays FLAC, MP3, Opus, Vorbis, WAV and AAC. Not all play ALAC, AIFF, APE, WavPack and WMA. groovedex does not convert them for this.
- The two files of a comparison may differ in loudness or begin a little earlier. groovedex evens out neither.
- Songs in the Inbox are not part of this: they belong to no album yet.
