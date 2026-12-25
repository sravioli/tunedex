# Contract: `/audio`

`GET /audio?id=NUMBER`: a song of the library. `GET /audio?replaced=NAME`: a replaced file, by `path` of `state.replaced[].files[]`.
`GET /audio?folder=FOLDER&file=NAME`: a song of a folder that waits for the import, as `/api/songs` names it.
The rules of the page count: this computer, this page, 409 without a library.

| Case | Answer |
|---|---|
| No `Range`, or one that is not a single range of bytes | 200, the whole file |
| `Range: bytes=A-B`, `bytes=A-`, `bytes=-N` | 206, `Content-Range: bytes A-B/SIZE` |
| B after the end, or N larger than the file | 206, up to the end, or all of it |
| A after B | 200, the whole file |
| A range that begins at or after the end, or `bytes=-0` | 416, `Content-Range: bytes */SIZE` |
| Not a song of the library, not a replaced file, outside the library, or not there | 404 |

All: `Accept-Ranges: bytes`, `Content-Type` by the ending of the file, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`.

## The state

- `albums[].songs[].id`, `suspects[].item`: the number of the song in the library.
- `replaced[].files[].now_id`: that of the song that took its place, or null.

## Policy

`media-src 'self' https://*.dzcdn.net`.

# Contract: `/api/songs`

`POST {"folders": [FOLDER, …]}` with folders of the Inbox gives `{"songs": [{"title", "artist", "quality", "folder", "file"}, …]}`, by folder, disc and number.
A file that cannot be read is left out. Another folder: 400.

# Contract: `/api/lyrics`

`GET` with the query of `/audio` gives `{"lines": [{"at": SECONDS or null, "parts": [[SECONDS or null, TEXT], …]}, …]}`, from the tags of the file. No lyrics, or tags that cannot be read: no lines.
A line without parts is a pause. What `/audio` refuses is 404 here too.

# Contract: `/api/playlist`

`POST {"filename", "content"}` with a CSV of Exportify gives the `data` of `groovedex playlist CSV --dry-run --json`, with `name`, and with `search`, a link to a shop, for each missing song. Makes no playlist.
`POST {}` checks the last good one again; `{"name": ""}` if there is none. A file that is not from Exportify: 400, and the last one stays.
`run` with `{"tool": "playlist", "checked": true}` makes that playlist. `{"tool": "download", "playlist": true, "songs": [ID, …]}` gets songs of it, and keeps them, so that the download can be tried again when another playlist is checked.
