# Quickstart: check that it works

Never with the real settings. All commands run with folders of their own.

## Prepare

```sh
export T=$(mktemp -d)
export XDG_CONFIG_HOME=$T/config XDG_DATA_HOME=$T/data
uv run ruff check . && uv run pytest
mkdir -p $T/in
```

Copy an album to `$T/in`. Leave the automatic import off: its timer belongs to the real user.

## Story 1: the folders

1. `uv run groovedex ui --port 0 </dev/null`: the browser shows the setup screen within 1 second (SC-005), also at
   `#inbox` and `#settings`.
2. Library `$T/lib`, source `$T/gone`, Save: the reason stays on the screen, both paths are still there, and there is no
   `$T/config/groovedex/config.toml`.
3. Source `$T/in`, Save: the Inbox shows the album. Import it. Nothing was restarted.
4. Stop and start again: the normal page opens.
5. Without settings again (`rm -r $T/config`), with the screen open: `uv run groovedex config library=$T/lib` in another
   terminal. The page goes on to the Library within 10 seconds.

## Story 2: the services

Without settings again (`rm -r $T/config`):

1. Type a key and an address where nothing answers, "Check": the reason. Save works all the same.
2. With the real slskd: "Check" says that it answers. The key is not in the page source, nor in the answers of the server.

## Story 3: helper programs and automatic import

1. Start with a `PATH` without `fpcalc`: the screen names it. "Check again" keeps what was typed.
2. Start with a `PATH` without `systemctl`: the switch is off and disabled, with the reason.

The requests are in [contracts/page.md](./contracts/page.md).

## By hand

- The whole screen with the keyboard alone: Tab, Space, Enter.
- At 360 pixels wide, in light and dark: nothing scrolls sideways.
- A new user of the computer, or a friend, does the setup in under 2 minutes (SC-002).
