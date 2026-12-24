# Quickstart: check that it works

Never against the real library. All commands run with folders of their own.

## Prepare

```sh
export T=$(mktemp -d)
export XDG_CONFIG_HOME=$T/config XDG_DATA_HOME=$T/data
uv run ruff check . && uv run pytest
mkdir -p $T/in $T/lib $T/config/tunedex
printf 'library = "%s"\nsource = "%s"\n' $T/lib $T/in > $T/config/tunedex/config.toml
```

Copy two or three albums to `$T/in`. Use copies: `--move` and the trash take files away.

## Stage 1: records

```sh
uv run tunedex import $T/in $T/lib --auto --json 2>$T/log | tee $T/records
```

- Every line of `$T/records` is a JSON object, and only the last one is a `result`
  ([contracts/records.md](./contracts/records.md)).
- `$T/log` has the text for people.
- `uv run tunedex import $T/in $T/lib --json </dev/null` ends at once with code 2 and names `--auto`.
- Press Ctrl+C during an import, then do it again with `kill`: code 130, outcome `stopped`, and the next run
  finishes the work.

## Stage 2: the page

Start `uv run tunedex ui --port 0`. For each action of the page, do the same in the terminal on a second copy of `$T`.
Both libraries, databases and records must be the same afterwards.

## Stage 3: structure and start

- `uv run tunedex --help` shows the groups in at most 40 lines.
- Each old form in [contracts/commands.md](./contracts/commands.md) prints its new form, with code 2.
- `uv run tunedex import $T/in --library $T/lib --auto --notify` works.
- `uv run tunedex status` answers in under 2 seconds with 1,000 made-up albums (a test makes them).
- `uv run tunedex` twice: the second one opens the page that runs. Stop your own page first: it has the same port, and
  tunedex would name it as the page of another library.

## Stage 4: setup

- With an empty `XDG_CONFIG_HOME`: `uv run tunedex setup`, then `uv run tunedex import $T/in --auto`. No file edited. Answer no to the
  automatic import: its timer would be one of your own.

## Safety, after every stage

Before stage 3 `album remove` is called `remove`, and before stage 2 there is no `config`: look in the log and on the
page for a key instead.

- Rename `$T/lib` and make an empty folder in its place. `album remove`, `dedupe` and `import` refuse, and the
  database keeps its albums.
- A removed album is in `.replaced`, and `replaced --restore` brings it back.
- `uv run tunedex config` shows secrets only as "set".
