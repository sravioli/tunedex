# Data Model

Only what this feature adds or relies on. The full rules of the records are in
[contracts/records.md](./contracts/records.md).

## ProgressRecord

| Field | Type | Rule |
|---|---|---|
| `v` | integer | Required. `1` |
| `type` | string | Required. `progress` |
| `step` | string | Required. A step name of the contract |
| `path` | string or null | Required. The album folder or song; null for a step of the whole task |
| `done`, `total` | integer or null | Required. 0 or more, and `done` <= `total`; null if unknown |

## ProblemRecord

| Field | Type | Rule |
|---|---|---|
| `v` | integer | Required. `1` |
| `type` | string | Required. `problem` |
| `problem` | string | Required. A problem name of the contract |
| `path` | string or null | Required. The album folder or song; null if it is about neither |
| `text` | string | Required, may be empty. For people. Never a key |

## ResultRecord

| Field | Type | Rule |
|---|---|---|
| `v` | integer | Required. `1` |
| `type` | string | Required. `result` |
| `command` | string | Required. The final name, for example `import` or `album remove`, also while an old name still runs |
| `outcome` | string | Required. `ok`, `problems`, `declined`, `failed` or `stopped` |
| `code` | integer | Required. The exit code: 0 for `ok`; 1 for `problems`, `declined` and `failed`; 130 for `stopped` |
| `problems` | integer | Required. How many problem records came before |
| `error` | string or null | Required. Why it failed. Never a key |
| `data` | object | Required. What changed or was found, by command |
| `notes` | list | Only if there are any: `{"kind", "text"}` for what went wrong beside the work, such as a playlist that cannot be written. Changes neither `outcome` nor `code` |

There is exactly one, and it is the last record. Without it the task was killed and counts as failed. Wrong use
(exit code 2) ends before the work starts and gives no record. A question that nobody can answer is wrong use.

## MissingList

`missing.csv` in the output folder of the library, as the page has it today, with Exportify's columns. Written
only by a search of `download` (of `missing`, as long as that exists) that finished, whole or not at all. The last
search counts, with the options that it had, such as `--live`. An empty list is a file with only its header.
No file: never looked for.

## Setting

A key of `config.toml` that `config.SETTINGS` knows.

| Name | Rule |
|---|---|
| `library` | A folder. Not inside a source, and no source inside it. Cannot change while a task runs |
| `source` | One folder or a list, none inside another |
| `old` | An existing folder |
| `keep` | `explicit`, `clean` or `radio` |
| `prefer` | `deluxe` or `standard` |
| `slskd_url` | An address |
| `slskd_key`, `genius_token` | Secret: shown only as "set" or "not set" |

Other keys, comments and tables in the file stay as they are.

## WaitingFolder

An album folder in a source.

| Field | Type | Rule |
|---|---|---|
| `path` | string | Required. The folder |
| `state` | string | Required. `new`, `skipped` (no sure match, or its album is not in the library), `downloading` or `hidden` |

- `new` to `skipped`: an import with `--auto` found no sure match, or the album that its songs belong to is not in
  the library.
- `new` or `skipped` to `hidden`, and back: `inbox --hide` and `--show`.
- Any but `downloading` to gone: imported, or `inbox --trash`. Refused if it is in the page's queue or holds
  other albums.

## QueueEntry

A request that the page keeps in `<library>.queue.json`. The format of 0.4.0 stays readable. An entry that cannot
start is kept and shown with its reason, until the person removes it.
