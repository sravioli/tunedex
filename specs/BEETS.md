# What beets has and groovedex does not show

Read on 2026-12-25: beets 2.15.0 (core and all its plugins, in the source) and the list of third-party plugins in its documentation.
What was worth doing is in groovedex since [007](007-beets/spec.md). Below is what was left out, and why.

Merging two editions (`BACKLOG.md`): neither "Merge all" of the importer nor `duplicates --merge` checks version, length and sound, so they do not solve it.

## Only for another library

`import.languages`, `mbpseudo`, beets-romanize (names in other scripts: this library has none) and `parentwork` (classical music; a request for each song).

## Not

- **Service closed or dead**: `lastgenre` and `lastimport` (Last.fm refuses the key of beets), `acousticbrainz`, `absubmit`, `beatport`, `bpsync`, `spotify`.
- **Guesses, against principle VI**: `autobpm`, `keyfinder`, `bpm`, `fromfilename`; third party: xtractor, bpmanalyser, autogenre, aisauce, goingrunning.
- **Can delete or lose music, against principle I**: `replace`, `duplicates --delete`, `remove -d`, `hardlink` and `link` (tags would change the source).
- **Changes the names of MusicBrainz or moves everything**: `ftintitle`, `titlecase`, `the`, `rewrite`, `advancedrewrite`, `substitute`, `bucket`, `asciify_paths`, own path formats, `artist_credit`.
- **groovedex has it, or uses it**: `musicbrainz`, `mbsync`, `scrub`, `zero`, `inline`, `replaygain`, `convert`, `missing`, `smartplaylist`, `importfeeds`, `ihate`, `filefilter`,
  `--from-logfile`, `write`; third party: alternatives, follow, drop2beets, noimport, copyartifacts, fdup, yearfixer, importreplace, autofix, describe, getlrc, more.
- **A second server or player**: `web`, `aura`, `bpd`, `mpdstats`; third party: plexsync, beetstream, webm3u, webrouter, ibroadcast, mpd-utils, cmus, BeetNik, beetFs.
- **No MusicBrainz IDs**: `deezer`, `tidal`. The covers of Deezer are in use already.
- **Lossy sources**: ydl, ytimport, youtube, jiosaavn.
- **Other purposes**: `fish`, `completion`, `bench`, `limit`, `loadext`, `types`, `hook`, `permissions`, `ipfs`, `metasync`, `sonosupdate`, `subsonicplaylist`,
  `thumbnails`, `freedesktop`, `bareasc`, `fuzzy`, `config`, `fields`; third party: audible, barcode, amazon, pysacd, mosaic, fillmissing, usertag, id3extract, whatlastgenre, dsedivec.
- **`importadded`**: it breaks "Added in the last 30 days".

beets 2.15.0 is the newest release. Nothing in the changes after it is needed here.
