# Quickstart: check that it works

Never with the real settings: all commands run with folders of their own.

## Prepare

```sh
export T=$(mktemp -d)
export XDG_CONFIG_HOME=$T/config XDG_DATA_HOME=$T/data
uv run ruff check . && uv run pytest
```

Import two albums of different, well-known artists into `$T/lib`, or copy a small library and its database.

## Story 1: new releases

1. `uv run groovedex new --library $T/lib`: a list, or "nothing new". Compare one artist with its page on musicbrainz.org.
2. `--hide` one ID, look again: it is gone. `--hidden` shows it, `--show` brings it back.
3. `uv run groovedex status --library $T/lib`: the number of those that are out already.
4. Without the network: `new` ends with 1, says that MusicBrainz does not answer, and still lists what it knew.

## Story 2: new artists

1. `uv run groovedex ui --library $T/lib --port 0`, Discover: the page says what will be sent, and to whom. Nothing was sent yet.
2. "Find new artists": suggestions within 60 seconds, each with its reason. Reload: they are there at once.
3. "Listen": a song plays; next, stop. While it plays, press other buttons: it goes on.
4. "Not for me": gone, another one comes. Show it again from the hidden ones.
5. "Show albums": the albums of that artist. Back to Discover: the suggestions.
6. All of it with the keyboard alone, and at a width of 360 pixels.

## Story 3: playlists

1. `uv run groovedex playlist --listenbrainz --library $T/lib`: names the setting.
2. `uv run groovedex config listenbrainz_user=NAME`, then again with `--dry-run`, then without.
3. Again: no question. Put a file of your own under the name of a playlist: now it asks.

The commands are in [contracts/commands.md](./contracts/commands.md), the requests in [contracts/page.md](./contracts/page.md).
