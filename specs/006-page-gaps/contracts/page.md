# Contract: the page

Commands and records as in [001](../../001-cli-engine/contracts/records.md). One change there: each entry of `playlists` in `playlist --listenbrainz` also has `found`, as `playlist` has it.

## `GET /api/state`, new in step 1

`results`: by tool, null or absent before the first one.

| Key | Holds |
|---|---|
| `check` | `when`, `checked`, `lyrics`, `warnings` |
| `diff` | `when`, `other` (the folder), `only_first` (this library), `only_second`, `missing`, `better` |
| `listenbrainz` | `when`, `playlists`: `name`, `file`, `missing`, `found`; each missing song also has `search` |

`imports`: also those started on the page, with `here` true and `videos` (a number).

A result is kept if the outcome is `ok` or `problems`; that of an import also if it was stopped or failed after something was added.

## `POST /api/run`

`{"tool": "download", "playlist": true, "songs": […]}` also takes songs of the ListenBrainz result.
