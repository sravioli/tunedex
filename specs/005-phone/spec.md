# Feature Specification: Phone copy and smart playlists

**Feature Directory**: `specs/005-phone`

**Created**: 2026-12-25

**Status**: Approved in the plan of 2026-12-24

**Input**: "a phone copy of the library with configurable quality, and playlists that make themselves"

## User Scenarios & Testing

### User Story 1 - A smaller copy of the library for the phone (Priority: P1)

The library is 62 GB of FLAC. The person wants all of it on the phone, in a quality they choose, with tags, lyrics and covers. When the library changes, only what changed is made again.

**Independent Test**: with a library of three songs, make the copy, change one song, remove one, add one, and make it again.

**Acceptance Scenarios**:

1. **Given** a phone folder in the settings, **When** the person makes the copy, **Then** each song of the library is there in the chosen quality, in the same folders, with its tags, lyrics, loudness values and cover.
2. **Given** a copy, **When** it is made again, **Then** only new and changed songs are made, and the songs that left the library leave the copy.
3. **Given** another quality in the settings, **When** the copy is made, **Then** all songs that it concerns are made again.
4. **Given** a song in a lossy format, **When** the copy is made, **Then** it is copied and never encoded a second time.
5. **Given** a copy that is stopped, **When** it is made again, **Then** it goes on, and no half song was ever in the folder under its name.
6. **Given** `--dry-run`, **When** the person looks, **Then** they see how many songs would be made and removed, and about how large the copy becomes. Nothing changes.
7. **Given** files of the person in the phone folder, **When** the copy is made, **Then** they stay as they are.

---

### User Story 2 - Playlists that make themselves (Priority: P2)

The person wants lists of what came lately, of the 24-bit songs and of each genre, and wants them current without doing anything.

**Independent Test**: make them, import an album, and look at the files.

**Acceptance Scenarios**:

1. **Given** a library, **When** the person makes the smart playlists, **Then** there is one of the songs added in the last 30 days (newest album first), one of the 24-bit songs, and one for each genre.
2. **Given** smart playlists, **When** an import ends or the phone copy is made, **Then** they are current. A list that has no song any more is gone.
3. **Given** a playlist of the person under one of these names, **When** the smart playlists are made, **Then** it stays, and the person is told.
4. **Given** playlists in the library folder, smart ones and others, **When** the phone copy is made, **Then** they are in it too, with the names that the files have there.

---

### User Story 3 - Send the copy to the phone (Priority: P3)

The phone is connected by USB. One command brings it up to date.

**Independent Test**: with a stand-in for `adb`, send a copy, change it, and send it again.

**Acceptance Scenarios**:

1. **Given** a connected phone, **When** the person sends the copy, **Then** they see how many files go and how many are deleted, and are asked. Then the new and changed files go, and those that left the copy are deleted.
2. **Given** music on the phone that groovedex did not put there, **When** the copy is sent, **Then** it stays.
3. **Given** no phone, two phones or one that does not allow it yet, **When** the person sends the copy, **Then** they are told which, and nothing changes.
4. **Given** a cable that is pulled out, **When** the copy is sent again, **Then** it goes on, and no half song is there under its name.

### Edge Cases

- **The drive of the library is not there, or the library has no songs**: nothing is removed from the copy; the command says why it stops.
- **The disk of the phone folder is not there**: the command says so, and does not fill the empty folder in its place, also if the folder of its mount is still there.
- **A part of the library is not there, or its database is new**: a copy goes only if its song is neither in the database nor on the disk. A song of the database without its file is named, and its copy stays.
- **Not enough room**: said before the first song is made.
- **The phone folder is inside the library or a source, or the other way round**: refused.
- **The phone folder holds the copy of another library**: refused.
- **A song that cannot be read**: it is named, the others are made, an older copy of it stays, and the command ends with code 1.
- **Two runs at once**: the second one waits.
- **A song changes while the copy is made**: the next run makes it again.
- **Two songs that would get the same name** (`a.flac` and `a.mp3` in one folder, or names that differ only in upper and lower case): the second one gets a number.
- **A disk that knows fewer characters than Linux** (exFAT, the storage of a phone): the names of songs are fine already; those of playlists are changed for the copy.
- **The disk is pulled out during a run**: a file that is shorter than recorded is made again.

## Requirements

### Functional Requirements

- **FR-001**: groovedex MUST make a copy of the library in the folder `phone` of the settings, only when asked.
- **FR-002**: The quality MUST be one of: Opus at 96, 128, 160 (the default), 192 or 256 kbit/s; MP3 at 320 kbit/s; FLAC with 16 bit and at most 48 kHz; the original files.
- **FR-003**: A lossy file MUST be copied as it is. A FLAC that is 16 bit and at most 48 kHz already MUST be copied as it is for the FLAC quality.
- **FR-004**: The copy MUST have the tags, lyrics, loudness values and cover of the song. The cover of a song that is encoded is made smaller. A file that is copied stays as it is to the last byte.
- **FR-005**: A run MUST make only the songs that are new, have changed, or had another quality, and remove those that left the library.
- **FR-006**: groovedex MUST remove or replace only files that it put there itself, in the folder and on the phone. A song whose name is taken by another file is named, and that file stays.
- **FR-007**: A file MUST appear under its name only when it is complete.
- **FR-008**: The library MUST NOT change by the copy.
- **FR-009**: `--dry-run` MUST tell the number of songs to make and to remove, and the size to expect.
- **FR-010**: groovedex MUST make a playlist of the songs added in the last 30 days, one of the 24-bit songs, and one for each genre of the library, when asked for the first time.
- **FR-011**: After that they MUST be made current after each import and before each phone copy, until the person deletes them all. The one of the last 30 days stays also when it is empty, so that updating goes on.
- **FR-012**: The playlists in the library folder MUST be in the copy, with the names of the files there. Songs that are not in the copy are left out.
- **FR-013**: Sending to the phone MUST ask first, or be told `--yes`.
- **FR-014**: The page MUST have the two settings, and buttons for the copy, for sending, and for the smart playlists.
- **FR-015**: A program that is missing (`ffmpeg`, `adb`) MUST be named with what it is needed for.

### Key Entities

- **Copy**: a folder, its quality, its library, and for each song which file it made from which state of the song.
- **Smart playlist**: a name and the rule for its songs.

## Success Criteria

- **SC-001**: A second run without changes ends within 5 seconds for 1000 songs, and makes nothing.
- **SC-002**: At Opus 160, 47 hours of music take less than 4 GB.
- **SC-003**: A stop at any moment leaves only whole songs in the folder, and the next run ends with the same files as an undisturbed one.
- **SC-004**: No test and no run deletes a file that the record of the copy does not name.

## Assumptions

- The phone's player reads Opus, embedded lyrics and M3U8. Namida does by its description. Tried only when a phone is connected: see [DECISIONS.md](../DECISIONS.md).
- The person moves the folder to the phone with `--push`, Syncthing, or an SD card.
- Ratings, play counts and changes made on the phone do not come back.
