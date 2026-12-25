# Contract: commands and options

All commands on a library have `--library DIR` (default: `library` in the settings), but not `auto`, `config`, `server` and
`setup`, which work with the settings themselves. All but `ui` and `setup` have `--json`. All have `-h`. `groovedex -V` prints the version. "Old" is version 0.4.0.

A command that needs a library with a groovedex database refuses without one, as now.

The main help shows `album` in one line that names its commands; `groovedex album -h` explains them.

## Old forms

An old form in the first column that differs from the second one prints the new form and ends with code 2.

| Old | New | Notes |
|---|---|---|
| `import SOURCE` | `import SOURCE` | Without `--auto` it needs a terminal |
| `import SOURCE DESTINATION` | `import SOURCE --library DESTINATION` | The library may not exist yet |
| `retry [LIBRARY]` | `import --skipped` | With the options that `retry` has. No SOURCE, no `--auto` |
| `retry --list` | `import --skipped --list` | |
| `check [LIBRARY]` | `check` | |
| `missing [LIBRARY]` | `download --list` | |
| `missing -o FILE` | `download --list -o FILE` | CSV, or M3U by its ending. An old FILE is not deleted. Without `-o` no file is written in the current folder any more |
| `download [CSV] [LIBRARY]` | `download --from CSV` | Without `--from`: looks for what is missing, shows it, asks |
| `download --suspects [LIBRARY]` | `download --suspects` | |
| `discography ARTIST [LIBRARY]` | `discography ARTIST` | |
| `better FOLDER [LIBRARY]` | `album better FOLDER` | |
| `rematch FOLDER [LIBRARY]` | `album rematch FOLDER` | |
| `remove FOLDER [LIBRARY]` | `album remove FOLDER` | |
| `repair [LIBRARY]` | `download --repair` | Silent if there is nothing to do |
| `repair --album ID` | `download --repair --only ID` | |
| `dedupe`, `replaced`, `backup`, `lyrics`, `hi-res` `[LIBRARY]` | The same without LIBRARY | |
| `playlist [CSV] [LIBRARY]` | `playlist [CSV]` | Without CSV it needs a terminal |
| `playlist -n NAME` | `playlist --name NAME` | |
| `diff OTHER` | `diff OTHER` | |
| `diff LIBRARY OTHER` | `diff OTHER --library LIBRARY` | |
| `auto`, `auto --on`, `auto --off` | The same | `--on` and `--off` together are refused, as now |
| `ui [LIBRARY]` | `ui` | `--source`, `--old`, `--port`, `--no-browser` stay |
| `--lyrics-jobs N` | `--jobs N` | At least 1, default 4 |
| `--fing` and other cut-off names | The whole name | |

## Options that stay

| Command | Options |
|---|---|
| `import` | `--auto`, `--notify`, `--also DIR`, `--only FOLDER`, `--release ID` or `--as-is`, `--dry-run`, `--force`, `--fingerprint`, `--partial`, `--damaged`, `--by-tags` (not with `--release`), `--move`, `--no-lyrics`, `--no-check`, `--jobs` |
| `check` | `--fast` |
| `download` | `--only SONG`: a song of the last search, without a new one, or of `--from` or `--suspects`; with `--repair` the ID of an album. `--suspects`; from `missing`: `--live`, `--keep`, `--no-fingerprint`, `--output` |
| `discography` | `--download ID` or `albums`; without ARTIST `--all`, with it `--eps` and `--singles` |
| `album rematch` | `--release ID`, `--jobs` |
| `album remove` | `--yes` |
| `dedupe` | `--dry-run`, `--force`, `--yes`, `--keep`, `--prefer`, `--no-fingerprint` |
| `replaced` | `--restore PATH` or `--delete PATH`, `--yes` |
| `backup` | `--output FILE` or `--restore FILE` |
| `lyrics` | `--force`, `--jobs` |
| `tags` | `FOLDER`; `--from-files` and `--yes` ([007](../../007-beets/contracts/commands.md), as the next four) |
| `album edit` | `--song N`, `--reset NAME`, `--dry-run` |
| `album cover` | `--take N` or `--from FILE-OR-LINK` |
| `covers` | None |
| `mark` | `--rating N`, `--favorite` or `--no-favorite` |
| `hi-res` | `--open`, `--all` |
| `new` | `--hide ID`, `--show ID` or `--hidden`, `--notify` |
| `discover` | `--hide ID`, `--show ID`, `--hidden`, `--save ID`, `--unsave ID` or `--saved` |
| `playlist` | `--output`, `--name`, `--yes`; `--smart`; `--concert LINK`; `--listenbrainz` ([003](../../003-discover/contracts/commands.md)); `--mix MINUTES` with `--rule QUERY` ([007](../../007-beets/contracts/commands.md)) |
| `phone` | `--push`, `--yes` ([005](../../005-phone/contracts/commands.md)) |

Rules between options stay, for example: `--release` only for one album or with `--only`. `--release` with `--dry-run`
shows what that import would do.
New ones: `check --new-audio` not with `--fast`; and of `download` only one of `--list`, `--from`, `--suspects`, `--repair`,
`--hide` and `--show`.

## New options

| Command | Options |
|---|---|
| `check` | `--new-audio`, `--fine FILE`, `--not-fine FILE`, `--clean`, with it `--yes`, `--dry-run` |
| `download` | `--from FILE`, `--list`, `--repair`, `--yes`, `--hide ID`, `--show ID` |
| `hi-res` | `--hide ALBUM`, `--show ALBUM` |
| `album matches` | More than one FOLDER, `--artist`, `--album`, `--release`, `--also NAME`, `--song-list` |
| `album remove`, `album rematch`, `replaced`, `backup --restore`, `lyrics`, `tags`, `playlist`, `phone`, `inbox --trash`, `inbox --clear` | `--dry-run` |
| `dedupe` | `--only FOLDER`: remove only these of the albums found. One with a reason against it still needs `--force` |
| `search` | `--albums`, `--output FILE.csv`, `--save NAME` ([007](../../007-beets/contracts/commands.md)) |
| `stats`, `album info`, `listens`, `server` | None of their own |
| `share` | `--yes` |
| `inbox` | `--hide FOLDER`, `--show FOLDER`, `--trash FOLDER`, `--clear`, `--yes`; `--source DIR` as for `ui`, repeatable (default: `source` in the settings) |
| `config` | `config` shows all, `config NAME` one, `config NAME=VALUE...` sets one or several, all or none. `NAME=` removes a setting. Several sources: `source=` more than once. A secret: `NAME=-` reads it from the prompt or the standard input, one line each; `NAME=VALUE` is refused for it |

## Names

- A song: `ARTIST / ALBUM / TITLE`, as `download --list --json` gives it in `id`. An album to download: the ID of its
  MusicBrainz release group. `download --hide` and `--show` take both.
- `hi-res --hide` and `--show`: `ARTIST - ALBUM`, as `hi-res` lists it.

## Questions

| Command | Asks | The option that answers |
|---|---|---|
| `import` without `--auto`, `--release` or `--as-is` | For the match, also with `--dry-run` | `--auto` |
| `import --skipped` | For the match | None: `--list` shows the folders, `import FOLDER --release ID` imports one |
| `download`, for the missing songs that it found | Before it downloads | `--yes`, or `--list` to stop there |
| `album remove`, `dedupe`, `replaced --delete`, `inbox --trash`, `inbox --clear` | Before it removes | `--yes`, or `--dry-run` |
| `playlist`, if the playlist exists | Before it replaces | `--yes`, or `--dry-run` |
| `playlist` without CSV | For the export | A CSV, `--smart`, `--listenbrainz`, `--concert` or `--mix` |
| `playlist --listenbrainz` and `playlist --mix`, if a playlist of the person has the same name | Before it replaces | `--yes`, or `--dry-run` |
| `share` | Before it sends, after it says how many | `--yes` |
| `phone --push` | Before it changes the phone | `--yes`, or `--dry-run` |
| `setup` | For every setting | None: use `config` |

Without a terminal or with `--json` these end with code 2 before the work starts. `hi-res` then only lists.

## Short flags

`-h` help, `-V` version, `-n` `--dry-run`, `-y` `--yes`, `-f` `--force`, `-o` `--output`, `-l` `--list`,
`-a` `--all`, `-j` `--jobs`, `-p` `--port`. No other short flags.

## Must not change

`import SOURCE --auto --notify` and `auto`: the hook and the timer call them. `auto` runs the repair of the downloads
first, waits until a folder is quiet for half an hour, tries a folder without a match again after a day, and
passes over hidden folders.
