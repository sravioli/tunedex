# Data model: 007

Tasks name a value as `Song.rating`, `Album.extras`, `Listens.songs`, `Sums.sum`, `Smart.rule` and `Setting.server`: the tables below, in this order.

## `Song`: fields in the beets database, `fields.TYPES`

New ones; those of `more_tags` move to this place too. None goes into a file, except `edited` values, which are ordinary tags.

| Field | Type | Meaning |
|---|---|---|
| `rating` | whole number, 1 to 5 | Stars. An album has the value of all its songs, if they agree |
| `favorite` | yes or absent | |
| `edited` | JSON: `{field: {"to", "was"}}` | Changed by hand. Fields: `title`, `artist`, `albumartist`, `album`, `year`, `genres`, `track`, `disc`. `was` is the value before the first change, or the one that MusicBrainz gave since: "Take back" gives that. Tags that say the same (`artists`, `original_year`) are in it too |
| `plays` | whole number | From the record of plays. Absent: not known. 0: known, never played |
| `last_played` | date | |
| `artist_country` | two letters | From MusicBrainz |
| `source_path` | path | The file it was imported from, or the zip that held it |

`Album`: `art_source` (name of the source), `extras` (JSON: names of files in its folder that came along).

Rules: `quality_upgrade` hands `rating`, `favorite`, `edited`, `plays`, `last_played` to the better file, also with `--force`. The record of `.replaced` (`<library>.replaced.json`) gets `marks` with the first three for each file, and `restore` sets them again; a record without `marks` is read as now. `tags --from-files --yes` takes a value from the file as the new `to` of a field in `edited`: the person asked for it. A cover in `.replaced` has an entry with `cover: true`, and goes back to its album. `year` sets `original_year` too, as the folder has that one. `plays` and `last_played` are written again from the record after each import. `plays` is 0 only once all listens are read (`Listens.from` is not set).

## Records beside the database

All are written whole and count as empty when absent. The first two are in `backup.RECORDS`.

| File | Holds |
|---|---|
| `Listens`: `<library>.listens.json` | `user`, `until` (the newest listen read), `from` (set while older ones still lack), `songs`: by recording ID, or artist and title: `{"plays", "last", "artist", "title"}`. Another user name starts anew |
| `Sums`: `<library>.sums.json` | By path: `{"sum", "added"}`. A song that goes to `.replaced` loses its entry, so the next check takes a new sum of what comes in its place, also after a restore |
| `Damage`: `<library>.damaged.json` | What the test before an import found in the folders that still wait. By folder and song: `{"stamp", "error"}`; `stamp` is the size and time of the file, and with another one it is tested again |

`<library>.unpacked/`: the content of zips during their import only. Each run has a folder in it, and a lock on that; the next run removes what a killed one left.

The record of `.replaced` has `extra` for a file that had come along: its name in the folder of the album, and `album` as for a cover. In `Damage`, a zip or a loose song is its own folder; the song in a loose one is `.`, and the `stamp` of those in a zip is that of the zip.

## `Smart.rule`: a smart playlist with a rule

```text
#EXTM3U
#TUNEDEX:smart
#PLAYLIST:Nineties
#TUNEDEX:rule year:1990..1999 year+
```

`refresh` reads the rule from the file. A rule that is no longer right keeps the file as it is and is a note in the result ([commands.md](contracts/commands.md)). Without a rule line: one of the fixed kinds, as now. The fixed kinds are only made by `playlist --smart`, and get the three of story 6 when there are plays.

`refresh` ran only if a smart playlist was there; that stays.

A mix has the line `#TUNEDEX:mix`: the next mix of that name takes its place without a question. The copy for the phone has none of our lines.

Broad genres: "All Metal", beside "Genre - Metal", and only if the library has at least two exact genres below it. With `--smart`, as the other fixed kinds.

## `Setting`

| Name | Values | Secret |
|---|---|---|
| `prefer_country` | codes, such as `GB,XE` | |
| `prefer_original` | `yes`, `no` | |
| `phone_rule` | a search | |
| `server` | `subsonic`, `emby`, `plex`, `kodi`, `mpd` | |
| `server_url` | `http://` or `https://`; for `mpd` a name with a port, such as `localhost:6600` | |
| `server_user` | a name | |
| `server_key` | password or token | yes |
| `player` | a command, default `xdg-open`. Only in `config.toml` and `groovedex config`, never from the page, which must not start any program | |
| `acoustid_key`, `setlist_key`, `translator_key`, `discogs_token` | | yes |
| `translate_to` | a language code | |
| `artist_pictures` | `yes`, `no` (the default): each artist is asked for once at MusicBrainz and Wikidata, and the browser gets the picture from Wikimedia | |
| `musicbrainz_user` | a name | |
| `musicbrainz_token` | from the Applications page of the account, never its password | yes |

An older groovedex passes over names that it does not know, and keeps them.
