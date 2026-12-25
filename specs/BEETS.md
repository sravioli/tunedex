# What beets has and tunedex does not show

Read on 2026-12-25: beets 2.15.0 (core and all its plugins, in the source) and the list of third-party plugins in its documentation.
The list that [007](007-beets/spec.md) is made from: that plan has "Worth doing" and "Nice to have". What was tried since is in its `research.md`.

Size: S is hours, M is a spec of its own, L is several. "Filled" is the share of the 719 songs of the present library (11 artists, 58 albums).

A fault found on the way, playlists that are not updated when songs move, is in `BUGS.md`.

## Worth doing, in this order

| # | What the person sees | From beets | Today | Size |
|---|---|---|---|---|
| 1 | **Credits and edition facts**: "Written by, produced by, played by"; press a name for all their songs. Barcode, original date, disc titles, ISRC, loudness | Fields of the database and `more_tags`. Filled: composers 93%, producers 85%, mixers and engineers 77%, performers 69%, works 96%, ISRC 98% | tunedex gets and stores them, and the page shows none (`ui.py`, `Site.albums`) | S |
| 2 | **Why a match is not sure**: "88%: other year, other medium, two titles differ" | `Distance.items()` and `distance.tracks` | `matches.py` sends the names of the penalties, the page ignores them | S |
| 3 | **Search by field**: `year:1990..1999`, `bitdepth:24`, `added:-7d..`, `producers:"Terry Date"`, OR with a comma, sorting with `year-` | The query language of beets | The page looks for a piece of text in names, songs and genres | M |
| 4 | **Smart playlists by your own rule**: save a search of 3; it stays current and goes to the phone | The same queries, with the writer of tunedex | Three fixed kinds (`playlist.smart_lists`) | M |
| 5 | **What you play**: "Most played", "Never played", "Not heard lately", as sorting and playlists; Discover can start from what you really hear | `listenbrainz` (`lbimport`), as an idea | Only the playlists of ListenBrainz are read | M |
| 6 | **Edit tags** of a song or album by hand, and keep them | `modify`, with `edit` as the example | Not possible; "Get tags again" undoes changes made elsewhere | M to L |
| 7 | **Change the cover**: choose from the sources, or your own file | `fetchart`, `embedart -f` and `-u` | Automatic only; `check` prints two `beet` commands to type. 5 of 58 albums have no cover | M; a "Fix covers" button alone is S |

What to watch:

- **1**: several names in one field are joined with `\␀`. The page opens the database without plugins, so it must split them itself.
- **3**: a field that does not exist finds nothing, without an error: say so. Album queries do not see `producers` and the like: ask for songs, and show their albums.
- **5**: do not run `lbimport` itself. It falls back to a part of the title, and gives the count to every song that fits (principle VI). Take the listens
  through the matcher of `playlist.py`. Needs only `listenbrainz_user`, and a player that sends what you hear.
- **6**: tunedex must remember which fields a person changed, and `tags` must leave those alone. A new album name also moves files, and verdicts and the phone record go by path.
- **7**: beets writes over the old cover. Keep it in `.replaced`.

## Nice to have

| What the person sees | From | Size | Note |
|---|---|---|---|
| Numbers of the library: hours, size, by decade, format, genre | `stats`, beet-summarize | S | |
| "Download the album list" as CSV | `export --library` | S | For insurance or a spreadsheet |
| Shuffle, or "an hour of music", fair to each artist | `random` | S | Its function can be imported. The player was made without shuffle on purpose |
| "MusicBrainz lacks this album": copy the song list for its form, and the link | `mbsubmit` | S | Today "Choose a match" ends there |
| "Show all tags" of a song: file next to database | `info` | S | |
| Leftover files in the library folder | `unimported` | S | List only; to the trash, never deleted |
| "Open in player" | `play` | S | For formats that a browser cannot play. The command only from `config.toml` |
| "Open in Discogs, Spotify, Tidal..." on an album | `external_ids`, stored already | S | 41 albums have a Discogs ID |
| Marks for live albums, EPs, compilations, and a filter | `albumtypes`, stored already | S | All 58 albums are plain albums now, so little to see |
| "Other versions that you have" of a song | `mb_workid`, stored already | S | 6 works in the library |
| Tell Navidrome, Jellyfin, Plex, Kodi or MPD about new music | `subsonicupdate`, `embyupdate`, `plexupdate`, `kodiupdate`, `mpdupdate` | S each | Only for a server that you use. Their keys belong in `SECRETS` |
| Tags changed in another program: show them, then take them over | `update -p` | S | It also drops songs whose files are away: only with `lock_library` |
| Where a cover came from | `fetchart: store_source` | S | |
| Where an album came from | `importsource` | S | Never `suggest_removal`: it deletes source files for good |
| Country of the artist, to group by | beets-artistcountry (idea) | S | |
| Prefer an edition of one country, or the original year | `match.preferred` | S | It moves scores near the limit of 90%: measure first |
| Favorites and ratings of your own | Flexible fields | S to M | In the database only, so only `backup` keeps them |
| "Albums you lack" for all artists at once | `missing -a` (idea) | S to M | On top of `discography.py` |
| Broad genres beside the exact ones | Genre tree of `lastgenre`, beets-genrecanon (idea) | S to M | The tree is a local file; Last.fm itself is closed |
| Only some genres or playlists on the phone | `convert`, queries | M | Easy after 3 |
| Damaged songs named in the Inbox, before the import | `badfiles: check_on_import` (idea) | M | Use `check.decode_error`. Each album is then decoded once more |
| Checksums: "3 files changed, and not by tunedex" | beets-check (idea) | M | Of the sound only: tunedex writes lyrics without beets |
| Booklets, rip logs and cue sheets come along | beets-filetote (idea) | M | The plugin itself ends the import on a disk without reflinks (tried). Clearing downloads puts them in the trash today. The first source folder has none now |
| A zip from Bandcamp in the Inbox | Archives in the importer | M | Unpack it in tunedex, with a size limit. beets has none |
| Loose songs without an album | `import -s` | M | Much code expects an album |
| A folder with songs of many albums | `import -g` | S to M | `strays.py` does part of it |
| Give fingerprints to AcoustID | `chroma` (`submit`) | M | Publishes: only when asked. Needs a key |
| Your library as a collection at MusicBrainz | `mbcollection` | S to M | Needs a token from your account there |
| Bandcamp or Discogs in "Choose a match" | beetcamp, `discogs` | M to L | Never in automatic imports. Those albums have no MusicBrainz ID, so missing songs, new releases and `tags` skip them |
| Facts from the folder name to rank the editions | beets-originquery (idea) | S to M | To rank only, never to be sure |
| A playlist of a concert | beets-setlister (idea) | S to M | Needs a key of setlist.fm |
| Back covers, and pictures of artists in the library | beets-moreart (idea) | S | No key: the Cover Art Archive has the first, `discography.picture` finds the second |
| Translated lyrics, on the page only | `lyrics: translate` | M | Needs a key of Azure. Never in the tags |

Merging two editions (`BACKLOG.md`): neither "Merge all" of the importer nor `duplicates --merge` checks version, length and sound, so they do not solve it.

## Only for another library

`import.languages`, `mbpseudo`, beets-romanize (names in other scripts: this library has none) and `parentwork` (classical music; a request for each song).

## Not

- **Service closed or dead**: `lastgenre` and `lastimport` (Last.fm refuses the key of beets), `acousticbrainz`, `absubmit`, `beatport`, `bpsync`, `spotify`.
- **Guesses, against principle VI**: `autobpm`, `keyfinder`, `bpm`, `fromfilename`; third party: xtractor, bpmanalyser, autogenre, aisauce, goingrunning.
- **Can delete or lose music, against principle I**: `replace`, `duplicates --delete`, `remove -d`, `hardlink` and `link` (tags would change the source).
- **Changes the names of MusicBrainz or moves everything**: `ftintitle`, `titlecase`, `the`, `rewrite`, `advancedrewrite`, `substitute`, `bucket`, `asciify_paths`, own path formats, `artist_credit`.
- **tunedex has it, or uses it**: `musicbrainz`, `mbsync`, `scrub`, `zero`, `inline`, `replaygain`, `convert`, `missing`, `smartplaylist`, `importfeeds`, `ihate`, `filefilter`,
  `--from-logfile`, `write`; third party: alternatives, follow, drop2beets, noimport, copyartifacts, fdup, yearfixer, importreplace, autofix, describe, getlrc, more.
- **A second server or player**: `web`, `aura`, `bpd`, `mpdstats`; third party: plexsync, beetstream, webm3u, webrouter, ibroadcast, mpd-utils, cmus, BeetNik, beetFs.
- **No MusicBrainz IDs**: `deezer`, `tidal`. The covers of Deezer are in use already.
- **Lossy sources**: ydl, ytimport, youtube, jiosaavn.
- **Other purposes**: `fish`, `completion`, `bench`, `limit`, `loadext`, `types`, `hook`, `permissions`, `ipfs`, `metasync`, `sonosupdate`, `subsonicplaylist`,
  `thumbnails`, `freedesktop`, `bareasc`, `fuzzy`, `config`, `fields`; third party: audible, barcode, amazon, pysacd, mosaic, fillmissing, usertag, id3extract, whatlastgenre, dsedivec.
- **`importadded`**: it breaks "Added in the last 30 days".

beets 2.15.0 is the newest release. Nothing in the changes after it is needed here.
