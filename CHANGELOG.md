# Changelog

## Unreleased

- More tags from MusicBrainz: producers, engineers, mixers, conductors and performers (with what they play), the writer as composer
  if no composer is named, and the IDs of the release at Discogs, Bandcamp, Spotify, Deezer and Tidal. Imports write them by themselves.
- `tunedex tags`: get the tags of the albums that you have from MusicBrainz again, all or one. The page has it in Library, under
  Maintenance, and in the "More" menu of an album.
- `tunedex new`: the albums, EPs and singles that your artists brought out in the last 90 days, or have announced, and that you lack. A single whose song you have already is not in it.
  `tunedex auto` and the page look once a day, and a notification tells what is new. `tunedex status` counts them.
- `tunedex discover`: artists that people hear together with yours, from ListenBrainz, each with the reason. Nothing is sent before
  you ask for it.
- Page: Discover begins with both lists. "Listen" plays previews from Deezer, "Not for me" and "Hide" take one off for good.
- "Save for later" on an artist that Discover suggests, or `tunedex discover --save ID`: the artist moves to a list of its own, until you remove it.
- `tunedex inbox --clear`, or "Clear imported downloads" in Library, under Maintenance: moves the downloads of slskd whose songs are all in the library to the trash,
  and takes them off slskd's list. The new setting `clear_downloads = "yes"` does it after each import.
- `tunedex phone`: a smaller copy of the library in a folder, in the quality of the new setting `phone_quality` (Opus 96 to 256, MP3 320, 16-bit
  FLAC or the original files). Later runs make only what is new or has changed. `--push` sends it to an Android phone by USB. The page has it in Library, under Maintenance.
- `tunedex playlist --listenbrainz`: the playlists that ListenBrainz makes for you, from the songs of your library, with a list of those that you lack.
The new setting `listenbrainz_user` is your name there. The page has it in Playlists.
- `tunedex playlist --smart`: playlists of the last 30 days, of the 24-bit songs and of each genre, which each import brings up to date.
- Page: "Check a playlist from Spotify" in Playlists, in place of "Playlist from Spotify": which songs of a playlist you have, have under a similar title, or lack,
  with "Play" and "Download". It makes the playlist only when you press "Make playlist". `tunedex playlist --json` has the new keys `found` and `change`.
- Page: "Play" for each album, song, suspect song and replaced file, and for the folders in the Inbox, before you import them. The player is a bar with the
  cover, the song before and after, the position and the volume, and it stays while you use the page. The space bar plays and pauses. "Lyrics" shows the words as they are sung. "Compare" switches between a
  replaced file and the present one at the same position, before you delete the old one for good. The files are played as they are:
  a format that your browser does not know, such as ALAC in many of them, is not converted.
- Page: the check of the library, "Compare with another folder" and the playlists from ListenBrainz show their result as lists, no longer only in the log. The songs that a
  ListenBrainz playlist lacks have "Download". "Past imports" in the Inbox, before "Automatic imports", also lists what the imports did that you started on the page.
- Page: "Other folders" in the Inbox imports a folder by its path, and imports a folder again or deletes it after its import. The Inbox lists the downloads that you took off the list, with "Show again".
  Maintenance restores a backup from any path, and "Get lyrics" can only say what would change. A checked playlist can get another name. "Import options" has
  a notification at the end and the number of songs whose lyrics are looked up at the same time.
- Page: the links to the shops stay beside the downloads from Soulseek. The page says when the library folder is not there and when nobody has looked for missing songs yet.
  Settings checks slskd, and shows the helper programs that are not installed and the version. The Inbox shows where each folder is.
- Fix: "Left to rebuild" said that everything is rebuilt if tunedex has no records of the old library.
- Page: Settings holds only the settings. Its tools for the library are in Library, under "Maintenance", with the backups. "Playlists" is a section of its own.
- An album with songs in two qualities shows both, that of most songs first, such as "16/44.1, 24/96". Before, the higher one was first, and the Library said only "Mixed quality".
- Page: a setup screen for the first start, with the folders, slskd, Genius, the helper programs that are missing and the
  automatic import. It shows while no library is set.
- `tunedex` and `tunedex ui` open the page without a library too. Before, they ended with code 2. In a terminal, `tunedex`
  still offers the setup there first.
- `tunedex setup` says so if another program than slskd answers at the address.

## 0.5.0 (2026-12-24)

Run `./install.sh` after this update: there are new packages, and a `git pull` alone does not install them. Then start
the page again. Your settings, library, records and backups of 0.4.0 stay as they are, and so do the qBittorrent hook
and the automatic import.

### Renamed commands

The library is no longer typed after the command, but with `--library DIR`. Without it a command works on `library` of the
settings, as before. A command in its old form changes nothing: it prints the new form, and ends with code 2.

| Before | Now |
|---|---|
| `import SOURCE DESTINATION` | `import SOURCE --library DESTINATION` |
| `retry`, `retry --list` | `import --skipped`, `import --skipped --list` |
| `missing`, `missing -o FILE` | `download --list`, `download --list -o FILE` |
| `download CSV` | `download --from CSV` |
| `repair`, `repair --album ID` | `download --repair`, `download --repair --only ID` |
| `better FOLDER` | `album better FOLDER` |
| `rematch FOLDER` | `album rematch FOLDER` |
| `remove FOLDER` | `album remove FOLDER` |
| `playlist -n NAME` | `playlist --name NAME`; `-n` is `--dry-run` everywhere |
| `diff LIBRARY OTHER` | `diff OTHER --library LIBRARY` |
| `--lyrics-jobs N` | `--jobs N` |
| Cut-off options, such as `--fing` | The whole name |

What does something else now, under the same name:

- `download` looks for what is missing, shows it, asks, and downloads. It does not read `missing.csv` in the current folder.
- `download --list` writes a file only with `-o`.
- A command that would ask ends with code 2 where nobody can answer, and names the option that answers.
- Exit codes: 0 done, 1 failed or finished with problems, 2 wrong use, 130 stopped. Albums without a sure match are no
  failure of an import.

### New

- `tunedex` alone opens the page, or the one that runs already.
- `tunedex setup` asks for the folders and the services.
- `tunedex status` says what needs attention.
- `inbox`, `config` and `album matches`; `check --new-audio`, `--fine` and `--not-fine`; `hi-res` and `download` with `--hide`
  and `--show`; `dedupe --only`. Every button of the page is a command now.
- `--json` for programs, with all commands but `ui` and `setup`.
- `--dry-run` for all commands that change files, also for `import --release`. On the page, "Preview only" works with a chosen release.
- Short options: `-n`, `-y`, `-f`, `-o`, `-l`, `-a`, `-j`, `-p`, `-h`, `-V`.
- Page: "Find missing songs" on the album page and in "Needs attention".
- Page: "Stop at once", if a task does not end after "Stop".
- Page: buttons say which album they are for, Discover says what it found, and small counts are easier to read. On a phone the
  bar at the bottom no longer covers what has the focus.

### Corrected

- Lyrics are written only if they are proven to be right. `--force` never replaces lyrics with less certain ones.
- No music is lost when a drive is not there, a disk is full, a plugin fails or the computer shuts down.
- A stopped import never changes the source, and the next one completes it.
- Only sure songs are downloaded, and none is forgotten.
- Videos with the name of a song are left out.
- An album that is still being downloaded cannot be imported.
- The spectrum of songs under 30 seconds is drawn, and shows the part that was checked.
- The page opens faster: 0.2 instead of 4 seconds for 1,000 albums.
