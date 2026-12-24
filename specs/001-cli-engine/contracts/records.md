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
{"v": 1, "type": "result", "command": "import", "outcome": "problems", "code": 1, "problems": 1, "error": null, "data": {"added": [], "skipped": []}}
```

## Steps

| Command | `step` |
|---|---|
| `import`, per album | `lookup`, `matched`, `gain`, `cover`, `files`; ends with `done`, `found` (a preview), `skip`, `unchanged` or `failed` |
| `import`, whole task (`path` null) | `lyrics`, `check` |
| `check`, `lyrics`, `download` | `song`, with `done` and `total` |
| `dedupe` | `album`, with `done` and `total` |

Other commands may give no progress.

## Problems

`no track gain`, `no album gain`, `no cover`, `decode errors`, `unreadable`, `missing tags`, `PMEDIA tags left`, `a video, not a song`,
`not in the beets database`, `in the beets database but the file is gone`,
`never copied to the library, import the album again`: from the check. `not removed`, `not downloaded` and
`service`: from the other commands. The page has a text for each.

## `data` of the result

| Command | `data` |
|---|---|
| `status` | `waiting`, `skipped`, `missing`, `suspect`, `failed_downloads`, `auto` |
| `import` | `added` (artist, album, folder), `skipped` (folders) |
| `check` | `checked`, `lyrics` (counts by kind) |
| `download --list` | `songs` (artist, album, title, seconds) |
| `download` | `asked`, `not_found` (song IDs) |
| `album matches` | `matches` (what the page's match list shows today) |
| `album remove`, `inbox --trash` | `removed` (folders) |
| `album rematch` | `album` (artist, album, folder) |
| `dedupe` | `albums` (folder, kept folder, reasons, lost titles, songs), `removed` |
| `inbox` | `folders` (path, state) |
| `discography` | `albums` (ID, title, kind, date, mark); if the name is not clear, `artists` |
| `replaced` | `files`, `restored` or `deleted` |
| `hi-res` | `albums` (artist, album, search link) |
| `config` | `settings`, secrets only as true or false |
| `playlist` | `file`, `missing` |
| `backup` | `file` |
| `diff` | `only_first`, `only_second`, `missing`, `better` |
| `lyrics` | `word`, `line`, `plain`, `none`, `kept` (counts) |
| `auto`, `album better` | As `import`, as `download` |

Every listed key is always there, empty if there is nothing.
