# Contract: `/audio`

`GET /audio?id=NUMBER`: a song of the library. `GET /audio?replaced=NAME`: a replaced file, by `path` of `state.replaced[].files[]`.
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
