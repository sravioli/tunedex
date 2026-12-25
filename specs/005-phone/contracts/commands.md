# Contract: commands

Exit codes and records as in [001](../../001-cli-engine/contracts/records.md).

## `groovedex phone`

| Option | Effect |
|---|---|
| `--dry-run`, `-n` | Only say what would be made and removed, and the size. With `--push`: also what would go to the phone as the copy is now |
| `--push` | After the copy: send it to the phone at the USB port, into `Music/tunedex` |
| `--yes`, `-y` | With `--push`: do not ask |
| `--library DIR` | As everywhere |

`data`: `made` (paths of songs), `removed` (paths in the copy), `size` (bytes of the whole copy, with `--dry-run` as expected), `sent`, `deleted` (numbers, for `--push`), `dry_run`.

| Case | Code |
|---|---|
| Done, or nothing to do | 0 |
| A song could not be made (problem `not on the phone`), no room, no phone or no `adb`, drive or folder not there, "no" to the question | 1 |
| No `phone` in the settings, a folder that is refused, the copy of another library (the message says: choose an empty folder), `--push` without `--yes` where nobody can answer. All of these are found before the first song is made | 2 |

## `groovedex playlist --smart`

Makes the smart playlists, and keeps them current from then on. `groovedex playlist CSV` ends with code 2 if the file that it would write is a smart playlist. Not together with a CSV, `--output` or `--name`: code 2. `data`: `files` (names), `dry_run`.
A file of the person under such a name: it stays, a line says so, and the code is 0.

## `groovedex import` and `groovedex auto`

After an import that added something, the smart playlists are made current if there are any. A failure there is a line and does not change the code.

## The page

`POST /api/run` with `{"tool": "phone", "push": true or false, "dry-run": true or false}` and `{"tool": "smart"}`. Settings: `phone`, `phone_quality`. With `push` the page asks first, and runs `--push --yes`.
