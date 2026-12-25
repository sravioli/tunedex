# Contract: commands

Exit codes and records as in [001](../../001-cli-engine/contracts/records.md), whose table gets the forms below.

## `groovedex new`

Asks MusicBrainz now, and lists the albums, EPs and singles of the last 90 days, and announced ones, that the library lacks.

| Option | Effect |
|---|---|
| `--hide ID` | Take a release off the list (repeatable). Asks nobody |
| `--show ID` | Put it on the list again (repeatable). Asks nobody |
| `--hidden` | List only the hidden releases. Asks nobody |
| `--notify` | Also tell what is new for the first time in a desktop notification |
| `--library DIR` | As everywhere |

`data`: `releases`. With `--hide` or `--show`: `changed`. With `--hidden`: `hidden`.

| Case | Code |
|---|---|
| All artists answered | 0 |
| MusicBrainz did not answer for some or all: the list is what is known, with a problem `service` | 1 |
| `--hide` with an ID that is not on the list, or `--show` with one that is not hidden | 2 |

## `groovedex discover`

Asks ListenBrainz about the artists of the library, and suggests up to 20 others.

| Option | Effect |
|---|---|
| `--hide ID` | "Not for me": never suggest this artist (repeatable). Asks nobody |
| `--show ID` | Take that back (repeatable). Asks nobody |
| `--hidden` | List only the hidden artists. Asks nobody |
| `--library DIR` | As everywhere |

`data`: `artists`. With `--hide` or `--show`: `changed`. With `--hidden`: `hidden`.

| Case | Code |
|---|---|
| There are suggestions, new or saved | 0 |
| ListenBrainz did not answer for some: suggestions from the others and from saved answers, with a problem `service` | 1 |
| Nothing is known at all, and ListenBrainz does not answer | 1, with the reason |
| `--hide` with an ID that is in no saved answer about the artists of the library, or `--show` with one that is not hidden | 2 |
| The library has no artist with a MusicBrainz ID | 0, with an empty list and a text that says so |

## `groovedex playlist --listenbrainz`

Makes one playlist file in the library folder for each present playlist that ListenBrainz made for `listenbrainz_user`.

- Not together with a CSV, `--output` or `--name`: code 2.
- Without the setting: code 2, and the text names `groovedex config listenbrainz_user=NAME`.
- An unknown name, or no answer: code 1 with the reason, and no file changes.
- `--dry-run` and `--yes` as for Spotify. `--yes` is needed in a script only if a file that is not from ListenBrainz has a name of theirs:
  without it, code 2, or after a "no" code 1. In both cases no playlist is written.
- The missing songs go to `NAME - missing.csv` and `.m3u8` in the folder of the files that groovedex makes, for `groovedex download --from`.

`data`: `playlists`, `dry_run`.

## `groovedex status`

One more line, `New releases: N` with `groovedex new`, or that nobody has looked yet. `data` gets `new_releases`: a number, or null if nobody has looked (`Known.tried` is missing). It counts those that are out, are
neither whole in the library nor in a source, and are not hidden.

## `groovedex auto`

Looks for new releases once a day before it imports, and tells new ones. A failure is a line in its log, and does not change its code or its import. `data` stays.
