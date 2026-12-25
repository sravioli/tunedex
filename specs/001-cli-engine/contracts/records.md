# Contract: the records of `--json`

Fields and their rules: [data-model.md](../data-model.md).

## Form

- Standard output holds only records: one JSON object per line, each line ending in `\n`. Split at `\n` only.
- Only ASCII characters. A byte of a file name that is not UTF-8 is written as `\udcXX`: `\udce8` is byte `0xE8`.
- Text for people, and the output of beets and ffmpeg, goes to the error output. It is not part of the contract.
- `v` is the version of this contract. It goes up when a field changes its meaning or goes away.
- Readers must pass over record types and fields that they do not know.
- Lines never mix, also when tunedex and beets write at the same time.

## Example

```json
{"v": 1, "type": "progress", "step": "lookup", "path": "/music/in/Album", "done": null, "total": null}
{"v": 1, "type": "problem", "problem": "no cover", "path": "Artist/2003 - Album/01-01 - Song.flac", "text": ""}
{"v": 1, "type": "result", "command": "import", "outcome": "problems", "code": 1, "problems": 1, "error": null, "data": {"added": [], "skipped": [], "videos": [], "dry_run": false}}
```

## Steps

| Command | `step` |
|---|---|
| `import`, per album | `lookup`, `matched`, `gain`, `cover`, `files`; ends with `done`, `found` (a preview), `skip`, `unchanged` or `failed` |
| `import`, whole task (`path` null) | `lyrics`, `check` |
| `check`, `lyrics`, `download`, `phone`, `share` | `song`, with `done` and `total` |
| `dedupe` | `album`, with `done` and `total` |
| `discography --all` | `artist`, with `done` and `total` |

The last step of a folder counts. Only `unchanged` and `failed` do not replace another end step: they come at the end
of a beets run, for all its folders.

Other commands may give no progress.

## Problems

`no track gain`, `no album gain`, `no cover`, `decode errors`, `unreadable`, `missing tags`, `PMEDIA tags left`, `a video, not a song`,
`not in the beets database`, `in the beets database but the file is gone`,
`never copied to the library, import the album again`: from the check.

From the other commands: `not imported` (a folder, with the reason, such as a full disk or an error of beets),
`not removed`, `not downloaded`, `not on the phone`, `service` (a service did not answer; with the folder it
was asked for, if any; such a folder is not in `skipped`) and `step failed` (beets reported an error in a late step, such as the loudness or the lyrics).

The page has a text for each.

## `data` of the result

As long as an old command still runs, it uses the name and the `data` of its new form: `remove` those of
`album remove`, `missing` those of `download --list`.

| Command | `data` |
|---|---|
| `status` | Numbers: `waiting` (folders with the state `new`), `skipped` (those with the state `skipped`), `damaged` (those with the state `damaged`), `missing` (null if nobody has looked yet), `suspect`, `failed_downloads`, `new_releases` (null if nobody has looked yet). `auto`: true or false |
| `import` | `added` (artist, album, folder), `skipped` (folder, reason; if damaged, also songs), `videos` (files left out) |
| `check` | `checked`, `lyrics` (counts by kind), `warnings` (kind, path, text) |
| `check --clean` | `removed` (files) |
| `download --list` | `songs` (ID, artist, album, title, seconds) |
| `download`, `discography --download` | `asked`, `not_found` (IDs of songs or albums) |
| `album matches` | `unanswered` (names of the services that did not answer), `matches` (what the page's match list shows; see below), `song_list` (the text for the track parser of MusicBrainz; `--song-list` gives only this) |
| `album remove`, `inbox --trash`, `inbox --clear` | `removed` (folders) |
| `album rematch` | `album` (artist, album, folder) |
| `dedupe` | `albums` (folder, kept folder, reasons, lost titles, songs), `removed` |
| `inbox` | `folders` (path, state) |
| `discography` | `albums` (ID, title, kind, date, mark); if the name is not clear, `artists` |
| `discography --all` | `albums` that the library lacks, of all its artists (ID, title, kind, date, artist, artist_id). An artist without an answer is a problem |
| `replaced` | `files`, `covers`, `extras` (lists of paths; `extras` had come along with an album), `restored` or `deleted` |
| `hi-res` | `albums` (artist, album, search link) |
| `config` | `settings`, secrets only as true or false |
| `new` | `releases` (ID, title, kind, date, artist, announced, mark) |
| `discover` | `artists` (ID, name, reasons) |
| `new --hidden`, `discover --hidden` | `hidden` (ID, kind, name) |
| `discover --saved` | `saved` (ID, kind, name) |
| `playlist` | `file`, `change` (created, updated or same), `missing`, `found` (as `missing`, with the number of the song in the library, and how it was found: isrc, title or close title) |
| `playlist --smart` | `files` |
| `playlist --mix` | `file` |
| `playlist --listenbrainz` | `playlists` (name, file, missing, found: the last two as for a checked playlist; a song can also be found by its recording) |
| `phone` | `made`, `removed`, `size`, `sent`, `deleted` |
| `backup` | `file` |
| `diff` | `only_first`, `only_second` (name, tracks, quality), `missing` (name, and the titles that the first and the second one lack), `better` (name, the quality of both, and which one is the best) |
| `lyrics` | `word`, `line`, `plain`, `none`, `kept` (counts) |
| `tags` | `songs` (how many have other tags now) |
| `tags --from-files` | `changed` (path, fields: name, from, to) |
| `album edit` | `changed` (song, fields: name, from, to), `folder` (where the album is now) |
| `album cover` | `covers` (number, source, width, height, link) or `cover` (the file) |
| `covers` | `changed`, `not_found` (folders) |
| `mark` | `songs` (files) |
| `listens` | `read` (plays read now), `matched` (songs of the library that were played), `unknown` (songs that were played and that it lacks) |
| `search` | `songs` (number in the library, artist, album, title, seconds, path), `file` (the CSV or the playlist, or null) |
| `search --albums` | `albums` (number, artist, album, year, tracks, quality, genres, folder), `file` |
| `stats` | `songs`, `seconds`, `bytes`, `by`: how many albums of each decade, format, genre and country of the artist; an empty name stands for unknown |
| `album info` | `album` (number, artist, album, folder; credits: by field, each name, with what they played and the titles of their songs, none if all; links; and only if known: original date, barcode, titles of the discs, country of the artist, folders or zips it came from, source of the cover, `extras`: names of the files that came along), `songs` (number, disc, track, title, path, tags: name, value in the file or null if it cannot be read, value in the database, whether they differ; versions: other recordings of the same work in the library) |
| `share` | `sent`: how many songs, or albums for MusicBrainz |
| `server` | `answered`: true or false; with false there is also a problem |
| `auto`, `album better` | As `import`, as `download` |

Each of `matches` has `reasons` (`[{"name", "share"}]`, the largest first: the name in `distance_weights` of beets, and the points that it cost, of the same 100 as `score`),
`song_reasons` (`[{"number", "title", "reasons"}]`, only songs that have some; their points are of 100 for the song itself), and `hint`: the facts that put it before a
release within 2 points, of `barcode`, `catalognum`, `year`, `country`, `prefer_country` and `prefer_original`. `source` is MusicBrainz, Bandcamp or Discogs. `differs` has the names of the reasons without their shares.

The reasons of `skipped` are `no sure match`, `album not in the library`, `downloading` and `damaged`. With `damaged`, `songs` has the
names of the damaged songs in the folder. None of them, nor a video or a warning, is a problem: the exit code stays 0.

A folder in `added`, `skipped`, `inbox`, a progress or a problem of an import can also be a zip or a loose song: then it is the path of that file. A zip that is
refused is the problem `not imported`, with the reason.

The states of `inbox` are `new`, `skipped`, `damaged`, `downloading` and `hidden`.

Among the kinds of `warnings` are `leftover files` (files in the library folder that belong to nothing) and
`sound changed without tunedex` (another program changed or exchanged the song since the first check).

`notes` of any result, only there if there are some: `[{"kind", "text"}]`, what went wrong beside the work that was done. The kinds are
`playlist` (cannot be written), `rule` (no longer right) and `server` (the music server does not answer). The code stays 0.

Every command that has `--dry-run` also gives `dry_run`, true or false. If it is true, nothing was changed, and the other
keys say what would be.

`--hide`, `--show`, `--save`, `--unsave`, `--fine` and `--not-fine` give only `changed`: the folders, IDs or files whose mark is different now.

Every key listed for a form is always there, empty if there is nothing.
