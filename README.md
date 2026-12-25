# groovedex

[![Tests](https://img.shields.io/github/actions/workflow/status/sravioli/groovedex/tests.yaml?style=flat&label=Tests&logo=githubactions)](https://github.com/sravioli/groovedex/actions/workflows/tests.yaml)
[![Lint](https://img.shields.io/github/actions/workflow/status/sravioli/groovedex/lint.yaml?style=flat&label=Lint&logo=githubactions)](https://github.com/sravioli/groovedex/actions/workflows/lint.yaml)
[![Code license](https://img.shields.io/badge/Code-GPL--2.0-blue?style=flat&logo=gnu)](LICENSE)
[![Docs license](https://img.shields.io/badge/Docs-CC_BY--NC_4.0-blue?style=flat&logo=creativecommons)](LICENSE-DOCS)

groovedex imports music folders into a clean library, then finds what is broken or missing. It uses
[beets](https://beets.io) and [MusicBrainz](https://musicbrainz.org), and runs in the terminal or on a page in your
browser.

<picture>
  <source media="(prefers-color-scheme: light)" srcset=".github/assets/library/light.png">
  <img src=".github/assets/library/dark.png" alt="The Library section of the page: a grid of album covers" width="1920">
</picture>

groovedex can:

- Import music with tags from MusicBrainz, full-size covers, synced lyrics, and ReplayGain values that even out the
  loudness. The source files stay as they are.
- Find broken files, missing songs, duplicate albums, and lossless files that are probably fake.
- Download missing songs and albums from Soulseek.
- Show new releases from your artists, and artists that you may like.
- Make playlists from Spotify and ListenBrainz, and a smaller copy of the library for your phone.

Files that leave the library go to a separate folder, and [you can put them back](docs/library.md#undo).

[Install](#install) · [First import](#first-import) · [The page](#the-page) · [Documentation](#documentation) · [Contributing](#contributing) · [License](#license)

## Install

You need Linux, Git, FFmpeg, a C compiler such as `gcc`, and
[uv](https://docs.astral.sh/uv/getting-started/installation/). These programs are optional:

| Program                | Without it                                         |
| ---------------------- | -------------------------------------------------- |
| `flac`                 | `groovedex check` finds less damage in FLAC files  |
| `fpcalc` (Chromaprint) | groovedex cannot compare songs by their sound      |
| ImageMagick            | Nothing is lost: Pillow makes large covers smaller |
| `slskd`                | groovedex cannot download from Soulseek            |

```sh
git clone https://github.com/sravioli/groovedex.git
cd groovedex
./install.sh
```

The script installs the commands `groovedex` and `beet` from this checkout in editable mode, so keep the folder. To
update, run `git pull`, then `./install.sh` again, because a new version can need new packages. Then start the page
again. [CHANGELOG.md](CHANGELOG.md) lists the changes.

Up to version 0.5 the name was tunedex. Stop tunedex before you update: `./install.sh` moves your settings and records to
the new name, and the automatic import stays on.

## First import

```sh
groovedex setup                              # asks for your folders and services
groovedex import ~/Downloads/music --dry-run # shows the matches, changes nothing
groovedex import ~/Downloads/music
```

`groovedex` alone opens the page. If you have no library yet, it first offers the setup in the terminal. If you say no,
the page shows a setup screen.

## The page

Each button on the page runs a command that you can also type. Only your computer can open the page.

<table>
  <tr>
    <td>
      <picture>
        <source media="(prefers-color-scheme: light)" srcset=".github/assets/album/light.png">
        <img src=".github/assets/album/dark.png" alt="An album with its songs, its edition and the player">
      </picture>
    </td>
    <td>
      <picture>
        <source media="(prefers-color-scheme: light)" srcset=".github/assets/lyrics/light.png">
        <img src=".github/assets/lyrics/dark.png" alt="Lyrics that follow the song, with the current line highlighted">
      </picture>
    </td>
  </tr>
</table>

[docs/page.md](docs/page.md) describes each section.

## Documentation

| Document                               | Contents                                                                |
| -------------------------------------- | ----------------------------------------------------------------------- |
| [Configuration](docs/configuration.md) | The settings, and how to change them                                    |
| [Commands](docs/commands.md)           | All commands, exit codes, and JSON output for scripts                   |
| [Import](docs/import.md)               | Import options, tags, lyrics, and the automatic import                  |
| [Library](docs/library.md)             | Fake quality, duplicates, undo, and backups                             |
| [Soulseek](docs/soulseek.md)           | Downloads of missing songs and whole albums with slskd                  |
| [Discover](docs/discover.md)           | New releases, new artists, and what these features send to each service |
| [Playlists](docs/playlists.md)         | Playlists from Spotify and ListenBrainz, and smart playlists            |
| [Phone](docs/phone.md)                 | A smaller copy of the library for your phone                            |
| [Other services](docs/services.md)     | Music servers and other programs, and what groovedex sends to them      |
| [The page](docs/page.md)               | The sections of the page                                                |

## Contributing

Read the [contributing guide](.github/contributing.md). Report bugs with the
[bug report form](https://github.com/sravioli/groovedex/issues/new?template=bug_report.yml). For vulnerabilities, follow
the [security policy](.github/SECURITY.md).

## License

Code: [GNU GPL v2](LICENSE). Documentation: [CC BY-NC 4.0](LICENSE-DOCS). The files in
`src/groovedex/page/vendor` have [their own licenses](src/groovedex/page/vendor/LICENSES.txt).

The albums in the pictures are invented.
