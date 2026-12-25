# Contract: commands

Exit codes, `--json`, `--yes` and `--dry-run` as in [001](../../001-cli-engine/contracts/records.md). `data` is what the result holds.

| Command | Does | `data` |
|---|---|---|
| `search QUERY` | Songs that fit. `--albums`; `--output FILE.csv`; `--save NAME` makes the smart playlist | `songs` or `albums`; `file` |
| `stats [QUERY]` | Numbers | `songs`, `seconds`, `bytes`, `by` (decade, format, genre, country; from story 4 also broad genre) |
| `album info FOLDER` | Credits, facts, and all tags of each song, file beside database | `album` (with `extras`: names of the files that came along), `songs` |
| `album edit FOLDER NAME=VALUE...` | `--song N` (or `DISC-N`); `--reset NAME`; `--dry-run` | `changed`, `folder` |
| `album cover FOLDER` | Lists what there is; `--take N`, `--from FILE-OR-LINK` | `covers` (source, width, height, link); `cover` |
| `covers` | Looks for a cover for each album without one, or with one under 1000 pixels | `changed`, `not_found` |
| `mark PATH...` | `--rating 0..5` (0 removes), `--favorite`, `--no-favorite` | `songs` |
| `listens` | Reads the new plays | `read`, `matched`, `unknown` |
| `playlist --mix MINUTES` | `--rule QUERY`, `--name NAME` | `file` |
| `playlist --concert LINK` | From setlist.fm | as `playlist` |
| `tags --from-files` | Lists what other programs changed; `--yes` takes it over | `changed` |
| `check` | Also `leftover files` and `sound changed without groovedex`. `--clean` does only this: it moves leftovers to the trash, after asking (`--yes`, `--dry-run`). `--fine` also accepts a changed sound | `warnings`; with `--clean`: `removed` |
| `import` | New: `--damaged` (import them too), `--by-tags` (not with `--release`). A SOURCE may be a zip or one song. A zip that is refused is the problem `not imported`, with the reason. `skipped` can have the reason `damaged`, then with `songs`. `inbox` has the state `damaged`, and `status` counts it. From story 9, `--release` also takes the link of a release at Bandcamp or Discogs | as now |
| `album matches` | New: `--also bandcamp`, `--also discogs`; `--song-list` prints the list for MusicBrainz | `matches`: new `reasons` (`[{"name", "share"}]`, largest first, in points of the score), `song_reasons` (`[{"number", "title", "reasons"}]`), `hint` (names of the facts that put it before a near one), `source`; `song_list`, also without `--song-list` |
| `discography --all` | What the library lacks of all its artists; albums only, `--eps`, `--singles` | `albums` |
| `server` | Tells the server to look; says if it does not answer | `answered` |
| `share acoustid`, `share musicbrainz` | Says how many first, and asks | `sent` |
| `phone` | Follows `phone_rule`. Without a song that fits it ends with code 1 before it changes anything | as now |
| `replaced` | Also lists covers, and `--restore` puts them back | `covers`, a list beside `files`. `extras`, a list of what had come along with an album. `--restore` of a folder brings them back too, after its songs |

No new problems, as a command with problems never ends with 0 (001). `leftover files` and `sound changed without groovedex` are warnings of `check`, `damaged` is a reason in `skipped`. What went wrong beside work that was done is in `notes` of any result: `[{"kind", "text"}]`, with the kinds `playlist` (cannot be written), `rule` (no longer right) and `server` (does not answer). It changes neither outcome nor code. The page has a text for each.

`differs` in `matches` stays.
