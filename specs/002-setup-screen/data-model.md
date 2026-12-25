# Data model: Setup screen on the page

Nothing new is stored. The settings are those of `groovedex config`.

## State: what `/api/state` gives without a library

| Field | Value |
|---|---|
| `State.library` | `""` |
| `State.setup` | Only there without a library. It has the next two |
| `State.setup.programs` | The helper programs that are missing: `{"name", "without"}`, both as `groovedex setup` prints them |
| `State.setup.timer` | `true` or `false`: whether this computer has systemd |
| `State.settings` | As with a library: `path`, `values` and `auto`. Of a key only whether it is set |
| `State.sources`, `State.albums`, `State.waiting` | Empty lists |
| `State.job` | As with a library: nothing runs |

With a library, the state is as before.

## States of the page

```text
no library --(saved on the screen, or in a terminal)--> library
```

- There is no way back: `groovedex config` refuses to remove the library.
- A refused save leaves the page in "no library", with all that was typed.
- If the settings are saved but the automatic import fails, the page is in "library", with the message.
