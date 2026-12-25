# Data model: Phone copy and smart playlists

## Settings

- `Setting.phone`: a folder, saved as an absolute path. Not inside the library, a source or the old library, nor around them: checked when one of them changes, and at each run. It has to be there when it is set, and at each run. The others can change while its disk is away.
- `Setting.phone_quality`: `opus-96`, `opus-128`, `opus-160`, `opus-192`, `opus-256`, `mp3-320`, `flac-16` or `original`. Empty: `opus-160`.

## Record: `.tunedex-phone.json` in the phone folder, and on the phone

| Field | Meaning |
|---|---|
| `Copy.library` | The path of the library. Another one: refused |
| `Copy.songs` | By the path of the song in the library, relative: `{"file", "stamp", "made", "size", "old"}`. `file` is relative to the phone folder. `stamp` is time and size of the song when it was read. `made` is the quality, or `copy` for a file that was copied. `size` is that of the file in the copy. `old`: a file of this song under another name that is still to be removed, else empty |
| `Copy.playlists` | By name of the file: the checksum of its text |

- Every path in it is relative, without `..`. A record that breaks this is refused: it decides what is deleted.
- A song is **current** if its stamp and `made` are those of now, and its file is there with this size. So a lossy song stays current in another quality.
- A song or a playlist is written into the record with an empty stamp or checksum before its file appears: "ours, but not finished". `old` is written at the same time, and emptied once that file is gone. A stop in
  between never makes a file of ours look like one of the person. If a song cannot be made, its entry is again what it was. `--push` passes over what is not finished, and leaves the older file on the phone.
- Names are compared without upper and lower case. A song keeps the name that it has in the record.

## `phone-mount.json` in the data folder of groovedex

`Mount.folder` and `Mount.at`: the phone folder, and the mount that it was on when the setting was saved (or at the first run, if the settings file was written by hand).
If `Mount.at` is no longer a mount, the disk is not connected: code 1.

## Smart playlist: `NAME.m3u8` in the library folder

`Smart.marker`: the line `#TUNEDEX:smart` after `#EXTM3U`. Only files with it are replaced or removed. `groovedex playlist CSV` does not write over a file with it. As long as one is there, the smart playlists are kept current.

| Name | Songs |
|---|---|
| `Added in the last 30 days` | By `added`, the newest album first, each album in its order |
| `24-bit` | `bitdepth` of 24 or more, by artist, year, album, number |
| `Genre - NAME` | Those that have this genre among theirs, in the same order. `< > : " / \ | ? *` in a name become `-` |
