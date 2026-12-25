# Commands

```sh
groovedex COMMAND [OPTIONS] [ARGUMENTS]
```

`groovedex -h` lists the commands, and `groovedex COMMAND -h` lists the options of one command.

| Command                                                         | Effect                                                    |
| --------------------------------------------------------------- | --------------------------------------------------------- |
| [`groovedex`](#without-a-command)                               | Open the page                                             |
| [`groovedex setup`](#setup)                                     | Set up the folders and the services                       |
| [`groovedex status`](#status)                                   | Show what needs attention                                 |
| [`groovedex import SOURCE`](#import)                            | Import SOURCE into your library                           |
| [`groovedex check`](#check)                                     | Look for problems in your library                         |
| [`groovedex download`](#download)                               | Get the missing songs from Soulseek                       |
| [`groovedex auto`](#auto)                                       | Import new folders without you                            |
| [`groovedex ui`](#ui)                                           | Open the page, with options                               |
| [`groovedex album better FOLDER`](#album-better)                | Get a better copy of an album from Soulseek               |
| [`groovedex album info FOLDER`](#album-info)                    | Show the credits, facts and tags of an album              |
| [`groovedex album matches FOLDER...`](#album-matches)           | List the MusicBrainz releases that fit an album           |
| [`groovedex album rematch FOLDER --release ID`](#album-rematch) | Tag an album again, as another release                    |
| [`groovedex album edit FOLDER NAME=VALUE...`](#album-edit)      | Change tags by hand                                       |
| [`groovedex album cover FOLDER`](#album-cover)                  | List covers for an album, and take one                    |
| [`groovedex album remove FOLDER`](#album-remove)                | Remove an album                                           |
| [`groovedex inbox`](#inbox)                                     | List the folders that wait for an import                  |
| [`groovedex discography ARTIST`](#discography)                  | List or download the albums of an artist, or all you lack |
| [`groovedex new`](#new)                                         | List the new releases of your artists                     |
| [`groovedex discover`](#discover)                               | Suggest artists that fit yours                            |
| [`groovedex hi-res`](#hi-res)                                   | List the albums under 24-bit                              |
| [`groovedex dedupe`](#dedupe)                                   | Remove duplicate albums                                   |
| [`groovedex replaced`](#replaced)                               | List, restore or delete the files that left your library  |
| [`groovedex lyrics`](#lyrics)                                   | Look for better lyrics                                    |
| [`groovedex tags [FOLDER]`](#tags)                              | Get the tags from MusicBrainz again                       |
| [`groovedex covers`](#covers)                                   | Look for the covers that albums lack                      |
| [`groovedex mark PATH...`](#mark)                               | Give songs or albums stars or a heart                     |
| [`groovedex diff OTHER`](#diff)                                 | Compare your library with another folder                  |
| [`groovedex playlist [CSV]`](#playlist)                         | Make a playlist                                           |
| [`groovedex phone`](#phone)                                     | Keep a smaller copy of your library for the phone         |
| [`groovedex backup`](#backup)                                   | Save or restore the data about your library               |
| [`groovedex config [NAME[=VALUE]...]`](#config)                 | Show or change the settings                               |
| [`groovedex search QUERY`](#search)                             | Find songs or albums by any field                         |
| [`groovedex stats [QUERY]`](#stats)                             | Count songs, hours and albums                             |
| [`groovedex listens`](#listens)                                 | Read how often you played each song                       |
| [`groovedex share acoustid`](#share)                            | Give AcoustID the fingerprints of your songs              |
| [`groovedex share musicbrainz`](#share)                         | Add your albums to your collection at MusicBrainz         |
| [`groovedex server`](#server)                                   | Tell your music server to look for new files              |

## Common options

The commands work on the `library` of the settings, or on the one that you name with `--library DIR`. `auto`, `config`,
`server` and `setup` do not have this option.

`--dry-run` shows what a command would do, and changes nothing. These commands have it:

- `import`, `dedupe`, `lyrics`, `tags`, `playlist` and `phone`
- `album remove` and `album rematch`
- `replaced --restore` and `replaced --delete`
- `backup --restore`
- `inbox --trash` and `inbox --clear`
- `check --clean`

A short option means the same in each command that has it:

| Short | Long        |
| ----- | ----------- |
| `-n`  | `--dry-run` |
| `-y`  | `--yes`     |
| `-f`  | `--force`   |
| `-o`  | `--output`  |
| `-l`  | `--list`    |
| `-a`  | `--all`     |
| `-j`  | `--jobs`    |
| `-p`  | `--port`    |

If you type a command that has changed since version 0.4.0, groovedex only prints the new form of what you typed.

## Everyday commands

### Without a command

`groovedex` alone opens the page, or the one that runs already.

If you have no library yet, `groovedex` offers the setup in a terminal. Elsewhere, or if you say no, the page has the
setup.

### setup

Asks for the folders, slskd, Genius and the automatic import. It needs a terminal. In a script, use
[`groovedex config`](#config).

### status

Shows what needs attention, with the command for it, and asks no service. It covers:

- folders to import, and albums without a [sure match](import.md#skipped-albums) or with
  [damaged songs](import.md#damaged-songs)
- missing songs, and [suspect songs](library.md#fake-quality)
- failed downloads
- new releases
- the automatic import

### import

Imports SOURCE into your library. [Import](import.md) describes the options.

`groovedex import --skipped` asks about each album that earlier imports skipped. With `--list`, it only lists them.

### check

Decodes every song, and changes nothing. It checks:

- tags, ReplayGain, covers and lyrics
- missing songs, live songs, and songs that an album holds twice
- albums that share songs, such as a deluxe edition next to the standard one
- audio that is [probably fake](library.md#fake-quality)
- songs whose sound [another program changed](library.md#sound-that-changed)
- [leftover files](library.md#leftover-files)
- the database

| Option            | Effect                                                              |
| ----------------- | ------------------------------------------------------------------- |
| `--fast`          | Do not decode the songs. This takes seconds instead of minutes.     |
| `--new-audio`     | Only look for fake quality in the songs that were not analyzed yet. |
| `--fine FILE`     | Say that the sound of a suspect or changed song is fine.            |
| `--not-fine FILE` | Say again that a song is suspect.                                   |
| `--clean`         | Ask, then move the leftover files to the trash. Checks nothing.     |

### download

Looks up on MusicBrainz which songs your albums lack, and shows them. If you say yes, it downloads them from Soulseek
with slskd. [Soulseek](soulseek.md) describes how it chooses a copy, and the options for suspect songs and failed
downloads.

It leaves out live songs, and the songs that you have under another album. A song counts as the same if one of these
matches:

- the MusicBrainz recording
- the audio, by AcoustID fingerprint
- the title, version and length

| Option               | Effect                                                                                                        |
| -------------------- | ------------------------------------------------------------------------------------------------------------- |
| `--list`             | Stop after the list.                                                                                          |
| `--output FILE.csv`  | Also write the list to a file with the columns of [Exportify](playlists.md#playlists-from-spotify).           |
| `--output FILE.m3u8` | Also write the list as an M3U of MusicBrainz links.                                                           |
| `--keep VERSION`     | If you have a song in this version, also leave out its other versions. The default is `keep` in the settings. |
| `--live`             | Keep live songs in the list.                                                                                  |
| `--no-fingerprint`   | Match by title and length only.                                                                               |

### auto

Imports what arrives in `source`. `--on` turns the [automatic import](import.md#automatic-import) on, and `--off` turns
it off.

### ui

Opens [the page](page.md). Without a library, the page sets one up. The options are `--source DIR`, `--old DIR`,
`--port N` and `--no-browser`.

## Commands for one album

These commands take the folder of the album.

### album better

Downloads a better copy of a library album [from Soulseek](soulseek.md), if there is one.

### album info

Shows what groovedex knows about the album in FOLDER, and changes nothing:

- who wrote, produced, mixed and played, and for a person who did only some of the songs, which ones
- the original date, the barcode, the titles of the discs and the country of the artist
- the files that came along with it, such as booklets
- the folder or zip that it was imported from, and the source of its cover
- its pages at MusicBrainz, Discogs, Bandcamp, Spotify, Deezer and Tidal, if their IDs are known
- the tags of each song in the database, and the value in the file where it differs
- the other versions of each song in your library, such as a live one

### album matches

Lists the MusicBrainz releases that fit an album folder. For each one, it shows which songs of the folder it lacks, and
which songs only the release has. To search by something other than the tags, use `--artist`, `--album` or `--release`.

It also says what cost a release points, the most first.

When releases are within 2 points of each other, facts about the folder decide which one is higher in the list: a
barcode, catalogue number, year or country in its name or in small text files beside the songs. Then your
[preferred editions](configuration.md#settings) decide. The scores stay the same, and imports do not use this.

If MusicBrainz lacks the release, `--song-list` prints the songs in the form that the track parser of its
[page for a new release](https://musicbrainz.org/release/add) reads. An empty line separates the discs, as the parser
takes one disc at a time.

`--also bandcamp` and `--also discogs` look [there too](services.md#bandcamp-and-discogs).

### album rematch

Tags, names and moves the album in FOLDER again, as the MusicBrainz release that `--release ID` names. See
[An album with the wrong match](library.md#an-album-with-the-wrong-match).

### album edit

Changes tags of the album in FOLDER by hand, for example `groovedex album edit FOLDER year=1999 "genres=Rock; Metal"`. See
[Correct by hand](library.md#correct-by-hand).

| Option         | Effect                                                                                  |
| -------------- | --------------------------------------------------------------------------------------- |
| `--song N`     | Change only song N, or `2-5` for song 5 of disc 2. `title`, `track` and `disc` need it. |
| `--reset NAME` | Take the change of this tag back. You can repeat it.                                    |

The names are `title`, `artist`, `albumartist`, `album`, `year`, `genres`, `track` and `disc`.

### album cover

Lists the covers that the Cover Art Archive, iTunes, Amazon, AlbumArt.org and Deezer have for the album in FOLDER.

| Option                | Effect                                                   |
| --------------------- | -------------------------------------------------------- |
| `--take N`            | Take cover N of the last list.                           |
| `--from FILE-OR-LINK` | Take your own: a file, or a link that starts with https. |

The new cover goes into the songs too. The old one goes to the `.replaced` folder.

### album remove

Asks first, then removes the album in FOLDER. Its files go to the `.replaced` folder, and
[you can put them back](library.md#undo).

## Commands for the library

### inbox

Lists the album folders of `source` that wait: ready, without a sure match, with damaged songs, still downloading, or
hidden.

| Option           | Effect                                                                                         |
| ---------------- | ---------------------------------------------------------------------------------------------- |
| `--hide FOLDER`  | Do not offer this folder for import.                                                           |
| `--show FOLDER`  | Offer it again.                                                                                |
| `--trash FOLDER` | Move this folder to the trash of the computer.                                                 |
| `--clear`        | Move the [imported downloads](soulseek.md#clear-the-imported-downloads) of slskd to the trash. |

### discography

Lists the albums, EPs and singles of an artist, and shows which ones you have.

| Option              | Effect                                          |
| ------------------- | ----------------------------------------------- |
| `--download ID`     | Download this one [from Soulseek](soulseek.md). |
| `--download albums` | Download all studio albums that you lack.       |

`groovedex discography --all`, without an artist, lists the studio albums that you lack of all artists in your library. See
[Albums you lack](discover.md#albums-you-lack). `--eps` and `--singles` list those too.

### new

Lists the releases of your artists that you lack: those of the last 90 days, and announced ones. See
[Discover](discover.md).

| Option      | Effect                       |
| ----------- | ---------------------------- |
| `--hide ID` | Take a release off the list. |
| `--show ID` | Put it back.                 |
| `--hidden`  | List the hidden releases.    |

### discover

Suggests up to 20 artists that fit yours, each with the reason. See [Discover](discover.md).

| Option        | Effect                           |
| ------------- | -------------------------------- |
| `--hide ID`   | Never suggest this artist again. |
| `--save ID`   | Save this artist for later.      |
| `--saved`     | List the saved artists.          |
| `--unsave ID` | Take an artist off that list.    |

### hi-res

Lists the albums under 24-bit, with a Qobuz search link for each. See [Hi-res editions](library.md#hi-res-editions).

| Option                    | Effect                                             |
| ------------------------- | -------------------------------------------------- |
| `--hide "ARTIST - ALBUM"` | Say that there is no better version of this album. |
| `--show "ARTIST - ALBUM"` | Take `--hide` back.                                |

### dedupe

Removes an album, such as a standard edition, if a larger album of the same artist has all its songs. It asks first, and
the files go to the `.replaced` folder. [Duplicate albums](library.md#duplicate-albums) lists the cases in which it
refuses.

| Option              | Effect                                                                                              |
| ------------------- | --------------------------------------------------------------------------------------------------- |
| `--dry-run`         | Only list the albums.                                                                               |
| `--prefer deluxe`   | Remove the smaller album, so that no song is lost. This is the default.                             |
| `--prefer standard` | Remove the deluxe edition, with its bonus songs.                                                    |
| `--keep VERSION`    | Also refuse if only the album to remove has this version of a song: `explicit`, `clean` or `radio`. |
| `--only FOLDER`     | Remove only this one of the albums found. Repeat the option for more.                               |
| `--no-fingerprint`  | Do not compare the sound of the two copies.                                                         |
| `--force`           | Also remove an album that it would refuse to remove.                                                |

### replaced

Lists the files that upgrades, `--force` and removals took out of your library. See [Undo](library.md#undo).

| Option           | Effect                     |
| ---------------- | -------------------------- |
| `--restore PATH` | Put the files back.        |
| `--delete PATH`  | Delete the files for good. |

### lyrics

Looks for better [lyrics](import.md#lyrics) for every song, for example after an interrupted import. `--force` also
checks the songs that have a time for each word.

### tags

Gets the [tags](import.md#tags) of your library from MusicBrainz again, or with FOLDER those of one album.

`--from-files` does the opposite: it lists the tags that another program changed in the files. With `--yes`, groovedex
takes them over.

### covers

Looks for a cover for each album without one, or with one under 1000 pixels.

### mark

Gives songs, or all songs in a folder, stars or a heart. groovedex keeps them; the files stay as they are.

| Option                        | Effect                                 |
| ----------------------------- | -------------------------------------- |
| `--rating N`                  | 1 to 5 stars. 0 takes them away.       |
| `--favorite`, `--no-favorite` | Make it a favorite, or take that back. |

### diff

Compares your library with another folder, and changes nothing. It lists missing albums, missing songs and better
quality.

### playlist

Makes an M3U8 playlist of library songs from a [Spotify playlist](playlists.md#playlists-from-spotify) that you exported
with Exportify.

| Option           | Effect                                                                                        |
| ---------------- | --------------------------------------------------------------------------------------------- |
| `--smart`        | Make [playlists that stay up to date](playlists.md#smart-playlists) without you.              |
| `--listenbrainz` | Make the playlists that [ListenBrainz](playlists.md#playlists-from-listenbrainz) has for you. |
| `--mix MINUTES`  | Make [a mix](playlists.md#a-mix) of that length.                                              |
| `--rule QUERY`   | For `--mix`: only songs that fit this [search](#search).                                      |
| `--concert LINK` | Make a playlist of the songs of [a concert](playlists.md#playlists-of-concerts).              |

### phone

Keeps a [smaller copy of your library](phone.md) in a folder. With `--push`, it also sends the copy to the phone.

### backup

Saves the database, the import history and your marks in a zip file. `--restore FILE` puts them back. See
[Data and backups](library.md#data-and-backups).

### config

Shows or changes the [settings](configuration.md).

### listens

Reads [how often you played each song](playlists.md#your-plays) from ListenBrainz.

### search

Lists the songs that fit QUERY. Plain words look in the names of the song, the artist and the album. A field with a value
is more exact:

```sh
groovedex search "year:1990..1999 bitdepth:24"
groovedex search 'producers:"Butch Vig"'
groovedex search "genres:rock" --albums --output rock.csv
```

`year` is the year in which the album first came out, as in the names of the folders, not that of your edition.

`groovedex album info` shows the names of the fields. The
[beets documentation](https://beets.readthedocs.io/en/stable/reference/query.html) describes the whole search language.
If a field does not exist, groovedex says so, and names the one that you perhaps meant. Before a search that begins with
`-`, write `--`.

| Option              | Effect                                                                                  |
| ------------------- | --------------------------------------------------------------------------------------- |
| `--albums`          | List the albums of the songs that fit.                                                  |
| `--output FILE.csv` | Also write the list to a file.                                                          |
| `--save NAME`       | Make a [playlist that follows the search](playlists.md#playlists-that-follow-a-search). |

`groovedex search "" --albums --output albums.csv` saves the list of all your albums.

### stats

Counts the songs, hours and size of your library, and its albums by decade, format, genre and country of the artist. With
QUERY, it counts only the songs that fit, as for [`search`](#search).

### server

Tells your [music server](services.md#music-server) to look for new files, and says whether it answers. groovedex does this by
itself after each change of the library.

### share

`groovedex share acoustid` sends the [fingerprints of your songs](services.md#acoustid) to AcoustID. `groovedex share musicbrainz`
adds your albums to [your collection](services.md#your-collection-at-musicbrainz). Both say how many first, and ask.

## In scripts

Commands ask questions only in a terminal. Elsewhere, a command that has a question stops before it does anything, and
names the option to use instead, such as `--yes` or `--auto`.

### Exit codes

| Exit code | Meaning                                                                               |
| --------- | ------------------------------------------------------------------------------------- |
| 0         | It worked.                                                                            |
| 1         | It failed, found problems, or you said no.                                            |
| 2         | Wrong use, such as an unknown option or a folder that is not there. Nothing was done. |
| 130       | It was stopped: Ctrl+C, `kill`, or a shutdown. The next run does the rest.            |

If an import skips albums because no match was sure, because songs are damaged, or because they still download, the code
is still 0. If MusicBrainz does not answer during an import, the code is 1, and the album does not count as one without
a match.

### JSON output

With `--json`, every command except `ui` and `setup` writes one JSON object per line to the standard output. The types
are `progress`, `problem` and `result`. The text for people goes to the error output.

`result` is the last line, except after code 2, when there is none. The page reads the same lines, and
[records.md](../specs/001-cli-engine/contracts/records.md) describes all fields.

### Commands that run at the same time

Only one command or task of the page changes your library at a time. If you start another command that changes it, it
says so and waits. A command that changes your library finishes its work even if the reader of its text goes away, as in
`groovedex import ... | head`.

### Examples

This script imports a folder and tells what is left to do:

```sh
result=$(groovedex import ~/Downloads/new --auto --json 2>>import.log | tail -n 1)
echo "$result" | jq -r '.data.skipped[] | "\(.reason): \(.folder)"'
[ "$(echo "$result" | jq -r .outcome)" = ok ] || echo "See import.log"  # Also without a result: it was killed, or wrong use.
```

This command prints the songs with problems, one per line:

```sh
groovedex check --fast --json 2>/dev/null | jq -r 'select(.type == "problem") | "\(.problem): \(.path)"'
```
