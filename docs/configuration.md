# Configuration

The settings are in `~/.config/tunedex/config.toml`. You can change them in three ways:

- `tunedex setup` asks for the folders and the services, and names the helper programs that are missing. Enter keeps a
  value, and `-` removes it. Setup saves only at the end, so Ctrl+C changes nothing.
- `tunedex config` shows all settings, or changes them.
- Settings on the page does the same, with the same checks. The comments in the file stay, and the open page shows a
  change that you make in the terminal.

```sh
tunedex config library=~/Music/flac source=~/slsk/verified source=/mnt/usb/music # saves all, or none
tunedex config keep=          # removes the setting
tunedex config genius_token=- # asks for the key: other programs can read what you type in a command
```

tunedex downloads from [Soulseek](soulseek.md) through a separate program, slskd. On the page's setup screen, "Check
slskd" tries its address and key before you save.

## Settings

| Setting             | Contents                                                                                                                                                                   |
| ------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `library`           | The folder of your library. The commands work on it, unless `--library DIR` names another one.                                                                             |
| `source`            | One or more folders with the albums to import.                                                                                                                             |
| `old`               | An old library that `library` replaces. The page shows which of its albums `library` lacks.                                                                                |
| `keep`              | The version of a song to keep, `explicit`, `clean` or `radio`: the default of `--keep` for [`download`](commands.md#download) and [`dedupe`](library.md#duplicate-albums). |
| `prefer`            | The edition of an album to keep, `deluxe` or `standard`: the default of `--prefer` for `dedupe`.                                                                           |
| `phone`             | The folder for [the copy for the phone](phone.md).                                                                                                                         |
| `phone_quality`     | The quality of that copy.                                                                                                                                                  |
| `phone_rule`        | Only songs that fit this [search](commands.md#search) are in that copy, such as `rating:3..`.                                                                              |
| `listenbrainz_user` | Your name at ListenBrainz, for [its playlists](playlists.md#playlists-from-listenbrainz).                                                                                  |
| `slskd_url`         | The address of slskd. The default is `http://127.0.0.1:5030`.                                                                                                              |
| `slskd_key`         | The API key of slskd (see [Soulseek](soulseek.md#connect-slskd)).                                                                                                          |
| `clear_downloads`   | `yes`: after each import, clear the imported downloads (see [Soulseek](soulseek.md#clear-the-imported-downloads)).                                                         |
| `prefer_country`    | Countries whose releases you prefer in [`album matches`](commands.md#album-matches), as codes, the best first, such as `GB,XE`. `XE` is Europe.                            |
| `prefer_original`   | `yes`: there, prefer the first edition of an album.                                                                                                                        |
| `genius_token`      | Your token for Genius, the last source of [lyrics](import.md#lyrics).                                                                                                      |

Options that you type override the settings.

An example:

```toml
library = "~/Music/flac"
source = ["~/slsk/verified", "/mnt/usb/music"]
keep = "explicit"
prefer = "deluxe"
```

## Genius token

Create a free API client at <https://genius.com/api-clients>, and copy its "client access token":

```sh
tunedex config genius_token=-
```
