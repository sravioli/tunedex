# Research: CLI as a standalone tool and the engine of the page

"Tried" means run on this computer on 2026-12-24.

## Command-line package

- **Decision**: Typer, with `add_completion=False`, `pretty_exceptions_enable=False` and `-h` as a help name.
- **Rationale**: grouped help, command groups and a test runner without own code. Tried: an unknown extra
  argument and a cut-off option name are refused with exit code 2; file names that are not UTF-8 pass through.
- **Limits**: about 80 ms to start a minimal program, against 11 ms for `argparse`. Plain confirmation takes a
  piped "y", so questions go through `ask.py`. Pin it below the next minor version: it changed much in 2026.
- **Alternatives**: `argparse` has no grouped commands in the help; Click needs own code for the groups.

## Text of names in tables

- **Decision**: names reach Rich only as `rich.text.Text`.
- **Rationale**: tried: `Album [deluxe] [bold] :cd:` lost its brackets and got an emoji as a plain cell.

## Settings file

- **Decision**: tomlkit for the text. The present safe writing stays: mode 0600 with secrets, links followed,
  written next to the file and then put in place.
- **Rationale**: today a save loses comments at the end of a line and inside lists (tried).

## Trash and folders

- **Decision**: Send2Trash, and platformdirs for the settings, data and downloads folders.
- **Rationale**: no `gio` program needed. A failure is shown, and nothing is deleted instead. platformdirs is
  installed already, for beets. A test holds the folders to the present paths.
- **Not moved**: logs and records to `XDG_STATE_HOME`. It would need a migration without a use.

## Output for programs

- **Decision**: one JSON object per line (JSON Lines) on the standard output. Everything else goes to the error
  output, by moving file descriptor 1 (`os.dup2`), so that it also counts for beets and ffmpeg.
- **How processes share it**: the kept descriptor is handed to beets (`pass_fds`), with its number and the path
  of a lock file in an environment variable. Every process opens the lock file itself: an inherited lock would not
  keep two processes apart. Each record is one write under that lock.
- **Encoding**: `json.dumps` as it is, which writes only ASCII. A byte of a file name that is not UTF-8 becomes
  `\udcXX`, as Python does. Pydantic's writer failed on such names (tried).
- **Closed pipe**: the writer stops writing records, the work goes on.
- **Alternatives**: a file for the page alone, as today: scripts could not use it.

## Stop

- **Decision**: SIGTERM and SIGHUP work like Ctrl+C in every command, and in beets through `clean_stop`. Exit 130.
- **Rationale**: systemd stops a service with SIGTERM to all its processes. Today only the page's server
  handles it.

## Exit codes

- **Decision**: 0, 1, 2 and 130, as in FR-016.
- **Alternatives**: a code of its own for "some items failed" (restic has 3): the result record says it already.
  `sysexits.h`: few programs use it.

## Short flags

- **Decision**: `-h -V -n -y -f -o -l -a -j -p`, each with one meaning.
- **Rationale**: those that make, rsync, apt, curl, git and cargo share. `-l` is the weakest, so only where a command
  lists. `-q`, `-v` and `--no-color` are left out: nothing needs them, and Rich obeys `NO_COLOR`.

## Installation

- **Decision**: `install.sh` exports `uv.lock` and gives it to `uv tool install` as constraints.
- **Rationale**: `uv tool install` does not read `uv.lock`, so the installed packages can differ from the tested ones.
- **Still to try**: the whole way, on a clean folder.

## Page protection

- **Decision**: a Content-Security-Policy, and `Sec-Fetch-Site` checked on every request but the page itself.
  The Host check and the header on changing requests stay.
- **Alternatives**: a login token: one user on one computer does not need it.

## Left out on purpose

A web framework, CI, pre-commit, a coverage limit, systemd sandboxing and filelock (it uses the same `fcntl`
lock on Linux). Reasons in `specs/BACKLOG.md` or above.

## Sources

- <https://clig.dev/>, <https://jsonlines.org/>, <https://no-color.org/>
- <https://typer.tiangolo.com/release-notes/>, <https://rich.readthedocs.io/en/stable/markup.html>
- <https://docs.python.org/3/library/signal.html#note-on-sigpipe>
- <https://manpages.debian.org/trixie/systemd/systemd.kill.5.en.html>
- <https://restic.readthedocs.io/en/stable/075_scripting.html>
- <https://github.com/astral-sh/uv/issues/5815>
- <https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/CSP>
