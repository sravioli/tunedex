# Contract: the requests of the setup screen

All requests keep the rules of the page: only from this computer and this page, changes with `X-Groovedex: 1`.

## Without a library

| Request | Answer |
|---|---|
| `GET` a file of the page (`/`, `/page.js`, ...) | The file |
| `GET /api/state` | The state in [data-model.md](../data-model.md) |
| `POST /api/settings` | As below |
| `POST /api/slskd` | As below |
| Anything else | 409 `{"error": "Set the library folder first."}`, and nothing happens |

## `POST /api/settings`

Unchanged. The screen sends `library`, `source` (one folder per line), `slskd_url`, `auto`, and `slskd_key` and
`genius_token` only if something was typed there.

| Case | Answer | Settings |
|---|---|---|
| All is right | 200 `{"ok": true}` | Saved |
| `config` refuses a value | 400 `{"error": reason of config}` | Unchanged |
| `auto` without a source folder | 400 `{"error": "automatic import needs a source folder"}` | Unchanged |
| The timer cannot be switched | 400 `{"error": "the settings are saved, but not the automatic import: ..."}` | Saved |

## `POST /api/slskd` (new, with and without a library)

`{"url": "...", "key": "..."}`. An empty `url` means the usual address, an empty `key` the saved one.

| Case | Answer |
|---|---|
| slskd answers and takes the key | 200 `{"problem": ""}` |
| It does not answer, refuses the key, or there is no key | 200 `{"problem": reason}` |
| The address is not one | 400 `{"error": reason of config}` |

It saves nothing. No answer has the key in it.

## Commands

| Command, without a library in the settings | Before | Now |
|---|---|---|
| `groovedex` without a terminal | Error, code 2 | Opens the page |
| `groovedex` in a terminal | Offers `setup`; after "no" an error | Offers `setup`; after "no" opens the page |
| `groovedex ui` | Error, code 2 | Opens the page |
| `groovedex ui --source DIR` or `--old DIR` | Error, code 2 | The same |
