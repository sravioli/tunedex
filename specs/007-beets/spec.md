# Feature Specification: What beets has and groovedex does not show

**Feature Directory**: `specs/007-beets`

**Created**: 2026-12-25

**Status**: Draft, waits for the review of the person

**Input**: "add the fault to a bugs.md file, then /speckit-plan all the features. everything that you said except the 'not worth it'"

The list with the reasons is [BEETS.md](../BEETS.md). In: "Worth doing" and "Nice to have", and the fault in [BUGS.md](../BUGS.md). Out: "Not" and "Only for another library".

Nine stories, in the order of the work. Each one is complete without those after it, so the work can end after any of them.

## User Scenarios & Testing

### Story 1 - Playlists follow the songs (P1)

**Independent Test**: a library with a smart playlist and one from Spotify; rematch, remove, dedupe, restore, and upgrade an MP3 to FLAC.

1. **Given** smart playlists, **When** a command changes the library (songs, places, tags, marks or plays), **Then** they are current when it ends.
2. **Given** any playlist in the library folder, **When** a song in it gets another path, **Then** its line has the new path, and all else in the file stays.
3. **Given** a playlist that is not smart, **When** a song of it leaves the library, **Then** its line stays: `replaced --restore` puts the song back at that path.

### Story 2 - See what groovedex knows (P1)

**Independent Test**: a made-up library with credits; open an album, press a name, download the list.

1. **Given** an album with credits, **Then** its page names who wrote, produced, mixed and played, and for a person who did only some of the songs, which ones. A name shows all songs of that person.
2. **Then** it shows the original date, barcode, disc titles, the country of the artist, links to the services whose IDs are known, and where the album and its cover came from, each only if known.
3. **Given** a song, **Then** "Show all tags" lists the tags of the file beside the values of the database, with the differences marked, and the other versions of the same work in the library.
4. **Given** live albums, EPs or compilations, **Then** they have a mark and a filter. Without any, there is no filter.
5. **Then** "Numbers" gives songs, hours, size, and albums by decade, format, genre and country; and the list of albums can be saved as CSV.

### Story 3 - Understand and settle a match (P1)

**Independent Test**: a folder whose best match is of another year and medium, and a folder that MusicBrainz does not know.

1. **Given** releases for a folder, **Then** each says in words what cost it points, the largest first.
2. **Given** two releases with nearly the same score, **Then** facts in the name and text files of the folder (catalogue number, barcode, country, year) and the preference of the person decide which is first, and the page says so. The score stays the same, and automatic imports do not use this.
3. **Given** no release that fits, **Then** the person can copy the song list in the form that MusicBrainz reads, and open the page to add it.

### Story 4 - Find by any field, and keep the search as a playlist (P2)

**Independent Test**: `year:1990..1999 bitdepth:24` on the page and in the terminal; save it; import a song that fits.

1. **Given** plain words, **Then** the search works as today.
2. **Given** a field with a value, **Then** songs and albums that fit are listed. A field that does not exist, or a value that cannot be, is said with the name that was perhaps meant, and never as "nothing fits".
3. **Given** a search, **When** it is saved with a name, **Then** it is a smart playlist: current after each change, on the phone too, and gone when its file is deleted.
4. **Then** the person can play what is shown in mixed order, and make a playlist of N minutes, with the same chance for each artist.
5. **Then** genres can be grouped by their broad genre (Nu Metal under Metal), on the page and as playlists. Tags stay as they are.
6. **Given** a rule for the phone, **Then** the copy holds only the songs that fit.

### Story 5 - Correct by hand (P2)

**Independent Test**: change a title and a genre, get the tags again, rematch, upgrade the song: the change is still there. Take it back.

1. **Given** a song or an album, **When** the person changes a field, **Then** database, file, folder and playlists follow, and the phone copy at its next run.
2. **Given** a field changed by hand, **Then** "Get tags again", a rematch, an upgrade, an import with `--force`, and a removal with a restore leave it, the page marks it, and "Take back" gives the earlier value.
3. **Given** an album, **When** the person asks for covers, **Then** they see what each source has, with its size, and choose one or give a file. The old cover goes to `.replaced`, and can be put back like a song.
4. **Given** albums without a cover or with a small one, **Then** one button looks for all of them.
5. **Given** tags that another program changed, **Then** groovedex lists them and takes them over on request.
6. **Then** songs and albums can be favorites and have 1 to 5 stars, which the search knows, and which last as long as changes by hand (2).

### Story 6 - What I play (P2)

**Independent Test**: recorded answers of ListenBrainz; plays of a song under another edition, and of a song that is not in the library.

1. **Given** a ListenBrainz name, **When** the person asks, **Then** songs have a number of plays and the last time. Only sure matches count.
2. **Then** "Most played", "Never played" and "Not heard for a year" are smart playlists, and `plays` and `last_played` can be searched and sorted by.
3. **Given** plays, **Then** the suggestions of Discover start with the artists that the person hears most.
4. **Given** that not all plays are read yet, **Then** nothing says "never played".

### Story 7 - Look after the files (P2)

**Independent Test**: a leftover file, a damaged download, and a song exchanged by another program.

1. **When** the library is checked, **Then** files that belong to nothing are listed, and can go to the trash on request. A song is never one of them: the check names songs that the database lacks by themselves, as now.
2. **Then** songs whose sound changed without groovedex are named.
3. **Given** a damaged song in a folder to import, **Then** the album is not imported by itself, and the Inbox names the song. The person can import it anyway.

### Story 8 - Import more kinds of things (P3)

**Independent Test**: a folder with a booklet and a log, a zip, a loose song, and a folder with songs of three albums.

1. **Given** booklets, logs and cue sheets beside the songs, **Then** they come along, follow the album when it moves, and go to `.replaced` and back with it.
2. **Given** a zip with songs in a source, **Then** it is in the Inbox like a folder. The zip stays as it is.
3. **Given** a loose song in a source, **Then** it is in the Inbox and can be imported as the release it belongs to.
4. **Given** a folder with songs of several albums, **Then** the person can import it by the album tags.

### Story 9 - Work with others (P3)

**Independent Test**: stand-ins for each service.

1. **Given** a music server in the settings, **When** the library changes, **Then** the server looks for new music. If it does not answer, the task has still worked.
2. **Then** an album opens in a player of this computer.
3. **When** the person asks, and only then, fingerprints go to AcoustID, and the list of releases to their MusicBrainz collection.
4. **Given** a concert at setlist.fm, **Then** it becomes a playlist of the songs that are here, with the missing ones listed.
5. **When** the person asks, **Then** an album shows the back cover and booklet pages of the Cover Art Archive. **Given** the setting for it, which is off at first, **Then** the library shows pictures of the artists.
6. **Given** a translation key, **Then** the page shows a translation under each line. It is never written to a file.
7. **Then** the albums that the library lacks are listed for all its artists together.
8. **Given** a folder that MusicBrainz does not know, **Then** Bandcamp and Discogs can be asked, and a person can choose their release. The page says what such an album cannot do.

## Edge Cases

- A rule that fits nothing now: its playlist stays, empty.
- A search with a colon in a plain title ("Re:Stacks"): `re` is no field, so it is a plain word.
- A phone rule that fits no song, or is wrong: the phone copy stays as it is, and it says why.
- A hand-made change of the album or artist moves files; the place is taken: nothing is changed, and it says why.
- Two edits at once, or an edit while an import runs: the second waits, as every change does.
- ListenBrainz stops in the middle: what is whole counts, the next time goes on from there.
- A zip that is a bomb, has paths outside its folder, or is encrypted: refused with the reason.
- The library drive is away: nothing is called changed or gone.

## Requirements

- **FR-001**: All that changes something or gives a list on the page MUST be a command too (principle III). Only playing, "Open in player", pictures and the translation beside the player are the page's own.
- **FR-002**: Nothing about the library MAY leave this computer without a button or a setting for that service. The README table MUST name each one.
- **FR-003**: Passwords and keys MUST be `SECRETS`: never on the page, in a log, in a backup or in a command line.
- **FR-004**: What a person set by hand (changed tags, stars, favorites) MUST survive new tags, a rematch, an upgrade, `--force`, and a removal with a restore.
- **FR-005**: No new option MAY lower the proof that an automatic import needs (principle VI).
- **FR-006**: Every new value in the database MUST have one name and one type, in one place.
- **FR-007**: Every new button MUST have a name of its own for a screen reader.

## Out of scope

Merging two editions (`BACKLOG.md`), a second format beside zip, editing of credits, sending plays to ListenBrainz, more than one music server.

## Success Criteria

- **SC-001**: After every command that changes the library, no line of a smart playlist names a file that is not there.
- **SC-002**: A search by field answers within one second on 10,000 songs.
- **SC-003**: A field changed by hand is the same after each of the five ways of FR-004.
- **SC-004**: Without any new setting, groovedex sends nothing to anybody new.
