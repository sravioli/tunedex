# Research: Setup screen on the page

Read in the code of 0.5.0 on 2026-12-24.

## 1. A page without a library

- **Decision**: the same server and `Site`, with `library = None`, and one check in `Handler` that lets only the
  requests of the setup through.
- **Rationale**: after saving, the page goes on without a restart. One check covers all present and later requests.
- **Alternatives**: a small server of its own, then a restart (the address may change, and the browser loses the page); a
  made-up empty library (groovedex would write records and a database for a folder that nobody chose).

## 2. How the screen saves

- **Decision**: the present `/api/settings`, which runs `groovedex config` and `groovedex auto`.
- **Rationale**: the same checks and the same reasons as in the terminal, all or nothing, comments kept, and keys through
  the standard input. It refuses the automatic import without a source folder before it saves.
- **Alternatives**: a `setup --json` (001 decided that a program uses `config`).

## 3. Checks that exist only inside the questions of `setup`

- **Decision**: `setup.missing_programs()` and `setup.slskd_problem(url, key)`. The questions use them too.
- **Rationale**: the list `HELPERS` and the request to slskd are in `questions()` today. Without this, the page would
  have a copy (Principle III).
- **Alternatives**: a command for each. Nobody asked for one, and starting Python for it takes longer than the check.

## 4. The check of slskd

- **Decision**: a request of its own, `/api/slskd`, only when the person presses "Check". The address goes through
  `config.checked` first. An empty key means the saved one.
- **Rationale**: slskd can take 10 seconds, and the state must not wait for it. Saving does not depend on it.
- **Note**: groovedex sends the key to the address that the person typed, as `groovedex setup` does. Other sites cannot start
  the check: `Handler.allowed` refuses them.

## 5. The queue and the repair after the first save

- **Finding**: `use_settings` continues the queue only if one was kept before (`job.queue_file`), and `run` starts it only
  once, at the start. Without a change, imports would work after the setup, but the queue would not survive a restart.
- **Decision**: `run` does not start it without a library, and `use_settings` starts it when the first library arrives.
- `watch_downloads` reads the database path every round. It passes over the round while there is no library.

## 6. A second start

- **Finding**: `shown_at` returns the library of the page that runs, and `None` for another program. A page without a
  library would look like another program.
- **Decision**: such a page says `"library": ""`, and `run` compares that with its own missing library. The message for
  a port in use tells the two apart.

## 7. Plain `groovedex`

- **Decision**: in a terminal it still offers `groovedex setup`. After "no", Ctrl+D or without a terminal it opens the page.
  Ctrl+C still ends it.
- **Rationale**: 001 says that the page cannot open without a library "until it has a setup screen of its own".
- Two present tests expect code 2 there. They change with this feature: `test_plain_groovedex_offers_it` and
  `test_plain_groovedex_without_a_library`.

## 8. Choosing a folder

- **Decision**: typed paths, as in Settings.
- **Rationale**: a browser gives a page the content of a chosen folder, not its path. A folder browser of our own would
  show the whole disk to the page.
