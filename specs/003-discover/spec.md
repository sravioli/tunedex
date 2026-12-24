# Feature Specification: Discover new music

**Feature Branch**: none (work goes straight to `main`)

**Created**: 2026-12-24

**Status**: Draft

**Input**: User description: "New releases from the artists in the library, new artists that fit my musical taste, with reasons,
top albums and previews, and ListenBrainz playlists matched by MusicBrainz recording."

## Background

Discover lists the albums of an artist whom the person names. It does not say that an artist of the library has
a new album, and it does not name artists that the person does not know yet. Playlists come only from Spotify, by a file that the person
exports by hand, and are matched by title.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See what is new from my artists (Priority: P1)

A person has albums of some artists. Without a search, tunedex shows the albums, EPs and singles that those artists brought out
lately and that are not in the library, and the ones that are announced. They download one with the button that Discover has already.

**Why this priority**: It needs no account and no new kind of data, and it is certain: these are artists that the person chose.

**Independent Test**: With a library of two artists, of whom one has a new album, a new single and an announced album, look
at the list, hide one release, and download the other.

**Acceptance Scenarios**:

1. **Given** an artist of the library with an album of last month that is not in the library, **When** the daily look is done,
   **Then** the album is in the list, with artist, kind and date.
2. **Given** a new release that is in the library or waits in the Inbox, **When** the list is shown, **Then** it is not offered for download.
3. **Given** an album that comes out in two weeks, **When** the list is shown, **Then** it is there as announced, with its date, and without a download.
4. **Given** a release that the person hides, **When** later looks are done, **Then** it does not come back until they show it again.
5. **Given** the automatic import is on, **When** the daily look finds a release for the first time, **Then** one notification names it, and
   later looks do not name it again.
6. **Given** MusicBrainz does not answer for some artists, **When** the look goes on, **Then** the others are looked up, what was known of those artists
   stays, and they are asked again within the next hours.

---

### User Story 2 - Find artists that fit my taste (Priority: P1)

The person opens Discover and asks for new artists. tunedex suggests artists that are not in the library, says which of the person's
artists they are similar to. The person listens to short previews, opens an
artist to download an album, or says "Not for me".

**Why this priority**: The person asked for this most. It turns the library into a source of new music.

**Independent Test**: With a library of three artists and made-up answers of the service, look at the order and the reasons, listen to a
preview, say "Not for me" to one, and open another.

**Acceptance Scenarios**:

1. **Given** a library with artists, **When** the person asks for new artists, **Then** they get up to 20, none of which is in the library, each
   with the artists of the library that it is similar to.
2. **Given** a library of eight rock bands, one rapper and one pop singer, **When** the list is shown, **Then** the rapper and the singer have led to
   suggestions too, and it is not a list of the most famous artists.
3. **Given** a suggestion, **When** the person presses "Listen", **Then** a preview of a popular song by exactly that artist plays, and they can go to the next one
   or stop.
4. **Given** a suggestion, **When** the person says "Not for me", **Then** it is gone, another one takes its place if there is one, and it does not come
   back until they show it again.
5. **Given** a suggestion, **When** the person opens it, **Then** the albums of that artist are shown as after a search, with the same downloads.
6. **Given** the service of similar artists is off, **When** the person asks, **Then** earlier suggestions stay, or a message says why there are none, and
   everything else in Discover works.

---

### User Story 3 - Playlists from what I listen to (Priority: P3)

**On hold since 2026-12-25**: ListenBrainz now answers programs without a personal token with a browser check. See decision 1 in [DECISIONS.md](../DECISIONS.md). FR-017 to FR-022 and SC-006 wait with it.

The person sends what they listen to to ListenBrainz and has set their name there. tunedex makes playlists of the library from those that
ListenBrainz makes for them each day and week, and lists the songs that are not in the library, to download them.

**Why this priority**: It needs an account and weeks of listening before it gives anything.

**Independent Test**: With a made-up answer that has a song of the library under the same recording, one under another recording of the same song, and one
that is not there, make the playlist and look at the file and the list of missing songs.

**Acceptance Scenarios**:

1. **Given** a name in the settings, **When** the person makes the playlists, **Then** there is one file for each present playlist, with the songs
   that the library has, in their order.
2. **Given** a song that the library has under the same MusicBrainz recording but another title, **When** the playlist is made, **Then** it is in it.
3. **Given** a newer version of a playlist, **When** it is made again, **Then** it replaces the file that tunedex made before, without a question. A file of that name
   that did not come from ListenBrainz is not replaced without asking.
4. **Given** a playlist of which the library has no song, **When** it is made, **Then** no file is written, and the missing songs are listed all the same.
5. **Given** an unknown name, **When** the person makes the playlists, **Then** the reason is said and no file changes.

### Edge Cases

- **A release with only a year as its date**: not in the list, as nobody knows whether it is new. One with a year and a month counts from the first of that month.
- **"Various Artists" and albums without a MusicBrainz artist**: they give no releases and no suggestions.
- **A guest on one song**: only the artists of albums count, not all names on songs.
- **An album by two artists together**: each of them counts. The album is in the list once, and stays as long as one of them is in the library.
- **An empty library**: Discover says that suggestions come with the first album. The search works as before.
- **A very large library**: the look at new releases asks once per second at most and can be stopped with Ctrl+C. What it found until then stays. Suggestions use the 50 artists
  with the most albums.
- **An artist that is imported after it was suggested**: it is no longer suggested.
- **An album that came out again as a new edition**: the first date of the album counts, so it is not new.
- **No preview for an artist**: the button says so. No song of another artist with the same name is played.
- **A task runs, such as an import**: the lists can be seen, and downloads wait in the queue as before.
- **Two terminals, or a terminal and the page, look at the same time**: neither spoils the list of the other.
- **The computer was off for weeks**: the next look finds all that came out in the last 90 days.

## Requirements *(mandatory)*

### Functional Requirements

**New releases**

- **FR-001**: tunedex MUST list the albums, EPs and singles whose first release was in the last 90 days, of all artists that have an album in the library and a
  MusicBrainz ID. Live albums, compilations and other kinds MUST be left out, and singles whose songs are all in the library, by title and artist.
- **FR-002**: It MUST list announced ones too, marked as such, with their date and without a download.
- **FR-003**: Releases that are in the library whole or wait in the source folders MUST be left out. One that is there in part MUST be marked so.
- **FR-004**: The look MUST happen once a day by itself (FR-005 says when sooner): from the automatic import if that is on, and from the open page. A command and
  a button MUST do it at once. It MUST respect the limit of one request per second.
- **FR-005**: If the service fails for some artists, the look MUST go on with the others, keep what was known, and say so. A look that was not whole
  MUST be repeated by itself after an hour at the earliest.
- **FR-006**: The automatic look MUST name each new release in one notification only, and MUST NOT download anything. Until a look got an answer for every artist of a library, looks MUST NOT notify: all of it would be new.
- **FR-007**: A person MUST be able to hide a release and to show it again.
- **FR-008**: `tunedex status` MUST say how many new releases that are out are known, without asking a service.

**New artists**

- **FR-009**: On request, tunedex MUST suggest up to 20 artists that have no album in the library and that the person has not hidden.
- **FR-010**: The artists of the library MUST take turns to name the next suggestion, those with more albums earlier and more often, so that each taste gets its share. The
  number of listeners of an artist MUST NOT be an advantage. Guests on the same albums and side projects under the same name SHOULD be left out. The same answers MUST give the same order.
- **FR-011**: Each suggestion MUST name the artist of the library that led to it, up to two others that it is much like. (Its most played albums were planned too. ListenBrainz gives them only with a personal token since December 2026.)
- **FR-012**: "Not for me" MUST hide an artist for good, and a person MUST be able to see the hidden ones and show them again.
- **FR-013**: The person MUST be able to open the albums of a suggested artist, as after a search.
- **FR-014**: The page MUST play previews of up to five popular songs of a suggested artist, and of any artist that is open in Discover. They MUST be of exactly that artist by a link that
  MusicBrainz has. Without such a link, it MUST say that there is no preview.
- **FR-015**: Nothing about the library MUST be sent to the service of similar artists before the person asks for suggestions. Then only
  artist IDs MUST be sent, without an account. The page MUST say so next to the button, before the first time.
- **FR-016**: If the service does not answer, earlier answers MUST be used, else the reason MUST be said. Nothing else MUST depend on it.

**Playlists from ListenBrainz**

- **FR-017**: A setting MUST hold the person's ListenBrainz name. It is no secret. Without it, the command MUST name the setting.
- **FR-018**: tunedex MUST make one playlist file for each daily or weekly playlist that ListenBrainz made for that name and that has not expired. If there are several of a kind, the newest counts.
- **FR-019**: A song MUST be matched by its MusicBrainz recording first, and then by the rules for Spotify playlists.
- **FR-020**: The missing songs MUST be listed and be available for download as those of a Spotify playlist are.
- **FR-021**: A file that tunedex made from ListenBrainz MUST be replaced without a question. Another file of that name MUST NOT, unless the person agrees.
- **FR-022**: The playlists MUST be made by a command and by a button on the page, not by themselves.

**All**

- **FR-023**: Each button of the page MUST have a command that does the same, except listening to a preview.
- **FR-024**: All commands MUST have `--json` with the fields that the contract names, and the exit codes of the others.
- **FR-025**: The new parts of the page MUST be usable with the keyboard alone and with a screen reader, and at a width of 360 pixels without scrolling sideways.

### Key Entities

- **New release**: album, EP or single, its artist, first date, whether it is announced, whether the library has a part of it, whether it was notified.
- **Suggestion**: an artist, the artists of the library it is similar to, how similar.
- **Hidden**: releases and artists that the person does not want to see, with their names.
- **Recommended playlist**: a name, a date, an expiry, and songs with their MusicBrainz recording.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: An album by an artist of the library is in the list at most one day after MusicBrainz has it, if the automatic import is on or the page is open.
- **SC-002**: From opening Discover to hearing a song of an artist that the person does not have takes at most three presses.
- **SC-003**: For a library of 11 artists, the first suggestions are there within 60 seconds, and later ones within 2 seconds.
- **SC-004**: No suggestion is an artist of the library, and none has no reason.
- **SC-005**: With every outside service off, Discover opens within 1 second and shows what was known.
- **SC-006**: All songs of a recommended playlist that the library has under the same recording are in the file.

## Assumptions

- Singles count too, as the person decided on 2026-12-25 (see `specs/DECISIONS.md`).
- 90 days is long enough for a computer that was off, and short enough for "new".
- MusicBrainz' data is right about dates and links. tunedex does not check them against a second source, because nothing is written to a file from them.
- The service of similar artists is an experiment of ListenBrainz. It may change or end.
- Downloads need slskd, as before. Without it the lists work, and the page says why there is no download, as it does today.

## Out of Scope

- Sending what the person listens to to ListenBrainz: the player does that.
- Downloading new releases by itself.
- Suggestions from Last.fm, Spotify or others.
- Playing songs of the library on the page: that is 004.
- Keeping up with artists that are not in the library.
