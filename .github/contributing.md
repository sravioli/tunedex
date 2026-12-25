# Contributing to tunedex

Thank you for helping to improve tunedex. This guide tells you which contributions
we accept, how to set up a checkout, and how we merge a change.

We accept these contributions:

- Code: bug fixes and new features.
- Documentation: improvements to the README, `docs/`, or the issue forms.
- Bug reports: bugs that you can reproduce, reported with the
  [bug report form](https://github.com/sravioli/tunedex/issues/new?template=bug_report.yml).

## Ground rules

Read the [code of conduct](code_of_conduct.md) before you contribute.

Report security vulnerabilities in private, never in a public issue. The
[security policy](SECURITY.md) tells you how.

Do not use issues to share, request, or link to copyrighted files.

## Share ideas

1. Search the [issues](https://github.com/sravioli/tunedex/issues) to make sure
   that nobody suggested your idea before.
2. Open a
   [feature request](https://github.com/sravioli/tunedex/issues/new?template=feature_request.yml).
3. Wait for feedback from the maintainer before you start work.

## Environment setup

You need Linux, Git, a C compiler, [uv](https://docs.astral.sh/uv/), FFmpeg, `flac` and Node.js 21 or newer. uv installs Python
and the packages. pytest skips the tests that need a missing program.

1. Fork the repository on GitHub, then clone your fork:

   ```sh
   git clone https://github.com/<your-username>/tunedex.git
   cd tunedex
   ```

2. Run the checks. The tests use folders of their own and no network:

   ```sh
   uv run --with pytest-xdist pytest -n auto
   uv run ruff check .
   ```

3. To try a change for real, run `./install.sh`. It installs the commands from your checkout, so they follow your edits.
   Use a copy of your music with `--library DIR`, not your real library.

CI also checks the text files and the commit messages. These are the most common checks.
[`files.yaml`](workflows/files.yaml) has the others, for TOML, shell scripts, EditorConfig and the workflows:

```sh
npx prettier --check "**/*.{md,json,jsonc,yml,yaml}"
npx markdownlint-cli2 "**/*.md"
yamllint --strict .
cog check main..HEAD
```

## Where things are

| Path                                          | Contents                                                                                                   |
| --------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| `src/tunedex/cli.py`                          | Command line: parses the commands and calls the modules below.                                             |
| `src/tunedex/moved.py`                        | The commands of version 0.4.0 that have another form now.                                                  |
| `src/tunedex/config.py`                       | Paths, the `config` command and `config.toml`, and the beets config that tunedex writes.                   |
| `src/tunedex/setup.py`                        | The `setup` command, and the checks for helper programs and slskd, also for the page.                      |
| `src/tunedex/records.py`, `ask.py`            | What `--json` writes, and the questions to the person.                                                     |
| `src/tunedex/status.py`                       | The `status` command.                                                                                      |
| `src/tunedex/scan.py`                         | Finds the album folders in a source.                                                                       |
| `src/tunedex/importer.py`                     | Runs beets imports and previews, and their summaries.                                                      |
| `src/tunedex/strays.py`                       | Finds the folders that fill holes in an album, and folders with new songs.                                 |
| `src/tunedex/facts.py`                        | The `search`, `stats` and `album info` commands: credits, links, tags, numbers.                            |
| `src/tunedex/soulseek.py`                     | The `download` command: finds a copy on Soulseek with slskd.                                               |
| `src/tunedex/missing.py`                      | How `download` finds the missing songs.                                                                    |
| `src/tunedex/discography.py`                  | The `discography` command: an artist's albums, and their download.                                         |
| `src/tunedex/discover.py`                     | The `new` and `discover` commands: new releases, artists that fit, previews.                               |
| `src/tunedex/phone.py`                        | The `phone` command: the copy, and `adb`.                                                                  |
| `src/tunedex/spectrum.py`                     | Detects fake quality from the spectrum.                                                                    |
| `src/tunedex/ui.py`, `page/`                  | The `ui` command: a local server and its page. It starts the other commands and reads their records.       |
| `src/tunedex/auto.py`                         | The `auto` command and its systemd timer.                                                                  |
| `src/tunedex/matches.py`, `inbox.py`          | The `album matches` and `inbox` commands.                                                                  |
| `src/tunedex/albums.py`, `replaced.py`        | The `album remove`, `album rematch`, `tags` and `replaced` commands, and the files taken out of a library. |
| `src/tunedex/backup.py`, `notify.py`          | The `backup` command, and desktop notifications.                                                           |
| `src/tunedex/lyrics/`                         | Lyrics: the servers, which results are sure (`proof.py`), TTML/QRC to LRC, lyrics tags.                    |
| `src/tunedex/check.py`, `hires.py`, `diff.py` | The `check`, `hi-res` and `diff` commands.                                                                 |
| `src/tunedex/care.py`                         | Leftover files, and sound that another program changed.                                                    |
| `src/beetsplug/`                              | beets plugins, such as `quality_upgrade`, `title_retry` and `more_tags`.                                   |

## Best practices

- Put one change in each commit.
- Never lose music. Files that leave a library go to its `.replaced` folder, and an import leaves its source as it is.
- Make a change to the library through a command. The page runs the commands, and has no rules of its own.
- Let beets do what it can do. What it lacks is a plugin in `src/beetsplug/`.
- Give each bug fix a regression test.
- Do not run `ruff format`. We format the code by hand.
- When you change the page, follow the [guidelines for the page](../UI-GUIDELINES.md).
- When you change a command, update `docs/` too. A test checks that the texts name only commands and options that exist.

The [constitution](../.specify/memory/constitution.md) has all principles. A new feature starts with a spec in `specs/`.

## Commit messages

Each commit message must follow
[Conventional Commits](https://www.conventionalcommits.org/).
[Cocogitto](https://docs.cocogitto.io/) checks every message in CI. Use this
format:

```text
<type>[(scope)]: <description>
```

The types are `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `ci`,
`build`, `revert`, `chore`, and `hotfix`.

Examples:

```text
fix(lyrics): keep the lyrics that are in the file
feat(playlist): add an option for the name
docs: explain how to add a Genius token
```

## Pull requests

1. Create a branch from `main` and start its name with the commit type, for
   example `fix/port-restart`.
2. Push it to your fork and open a pull request against `main`.
3. Link related issues (`Fixes #123`).
4. Make sure that the checks from [Environment setup](#environment-setup) pass.
5. If you get no feedback after a reasonable time, add a comment to ask for a
   review.

## Releases

The maintainer runs `cog bump --auto`. Cocogitto takes the next version from the commit messages, writes it to
`pyproject.toml` and `uv.lock`, adds the commits to `CHANGELOG.md`, and pushes a tag. A workflow then publishes the
GitHub release. Do not edit `CHANGELOG.md` by hand.

## Licensing

The [GNU General Public License v2](../LICENSE) covers code contributions.
[Creative Commons Attribution-NonCommercial 4.0 International](../LICENSE-DOCS) covers documentation contributions.

We based this guide on the
[Contributing Guide template](https://thegooddocsproject.dev/) from The Good
Docs Project.
