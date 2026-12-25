# Import

```sh
groovedex import SOURCE
```

SOURCE is one of these:

- a folder of artist folders (`Artist/Album/track.flac`)
- one artist folder
- one album folder
- one song, or [a zip](#zips)

groovedex copies the files and does not change the source, so torrents keep seeding. It skips the album folders that are
still downloading (with `.!qB`, `.part` or `.crdownload` files).

At the end of a run, groovedex lists the albums that it skipped and checks the new songs.

A second run changes nothing, unless a new copy of a song has better quality. That copy then replaces the old one.
groovedex compares the bit depth, then the sample rate, then the bitrate. The old file goes to
the `.replaced` folder of the library, and [you can put it back](library.md#undo).

## Options

| Option          | Effect                                                                                                                                            |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--auto`        | Apply sure matches without prompts, and skip the other albums (see below).                                                                        |
| `--dry-run`     | Show the matches and the output paths. Change nothing.                                                                                            |
| `--fingerprint` | Also match by audio fingerprint (AcoustID). This is slower.                                                                                       |
| `--force`       | Import albums again that are already in your library (see below).                                                                                 |
| `--damaged`     | Also import folders with damaged songs (see below).                                                                                               |
| `--by-tags`     | Sort the songs of a folder by the album in their tags (see below).                                                                                |
| `--move`        | Move the files instead of copying them.                                                                                                           |
| `--partial`     | Accept folders that hold only some songs of each album (see below).                                                                               |
| `--only FOLDER` | Import only this album folder of SOURCE. Repeat the option for more folders.                                                                      |
| `--also DIR`    | Import another source folder together with SOURCE. Repeat the option for more.                                                                    |
| `--release ID`  | Import the folder as this MusicBrainz release, without asking (see below). Also a link of [Bandcamp or Discogs](services.md#bandcamp-and-discogs) |
| `--as-is`       | Keep the tags of the files, without a MusicBrainz match.                                                                                          |
| `--no-lyrics`   | Do not get lyrics.                                                                                                                                |
| `--no-check`    | Do not check the new songs after the import. The check decodes each one.                                                                          |
| `--notify`      | Show the result as a desktop notification.                                                                                                        |
| `--jobs N`      | Look up the lyrics of N songs at the same time (default: 4).                                                                                      |

Some options do more than the table says:

- `--force` also gets the lyrics, genres and ReplayGain again. The old files go to the `.replaced` folder, as with
  upgrades.
- `--partial` is for songs that you downloaded from a playlist, for example. The songs that are not there do not count
  against the match. At the end, groovedex lists the songs that are missing from each album it added.
- `--also` lets a song in one source folder complete an album in the other.
- `--release` needs `--only` when SOURCE has more than one album. With `--dry-run`, it shows what the import would do.

### Skipped albums

A match is sure if beets rates it as strong: the folder fits one MusicBrainz release closely. With `--auto`, groovedex
skips the albums without a sure match.

`groovedex import --skipped` asks about each album that earlier imports skipped. It leaves out those that you imported
since then. With `--list`, it only lists the albums.

It takes the same options, except `--auto`, `--notify`, `--also`, `--only`, `--release` and `--as-is`.

### Damaged songs

Before an import, groovedex decodes the songs of the folders that it will import. If a song is damaged, for example cut off,
the whole folder stays out, and groovedex names the song. The Inbox lists the folder under "Damaged". The other folders are
imported.

Put a good copy of the song in the folder, and the next import takes it. To import the folder as it is, use `--damaged`, or
"Import anyway" on the page. groovedex remembers the result, so it does not decode the same files again.

### Songs of several albums in one folder

With `--by-tags`, groovedex sorts the songs of a folder by the artist and album in their tags, and looks for the match of
each album. The Inbox offers "Import by the album tags" for such folders. If the folder has only some songs of each album,
use `--partial` too: without it, missing songs make a match unsure. Albums without a sure match keep the folder in the
Inbox. Logs and booklets stay in the source, because nobody knows whose they are. You cannot use it with `--release`.

### Zips

A zip with songs in a source folder is in the Inbox like a folder. groovedex unpacks it into its own data folder for the time
of the import. The zip stays as it is, also with `--move`, and is not offered again.

groovedex unpacks only songs, pictures and texts. It refuses the whole zip, and says why, in these cases:

- A file in it would go to another folder, or is a link.
- It is encrypted or broken.
- It has more than 2000 files, or more than 10 GB.
- It does not fit on the disk.

## Booklets, logs and cue sheets

An import also copies these files, without a change:

- `.pdf`, `.log`, `.cue` and `.txt` files beside the songs
- those, pictures and `.m3u` files in a folder named Scans, Artwork or Booklet

They follow the album when its folder gets another name. When you remove the album, they go to the `.replaced` folder, and
[come back](library.md#undo) with it. Files of an album that you have already come along only with `--force`, or with a
better copy.

## Tags

Besides the usual tags, an import writes the credits that MusicBrainz has for the song itself:

- composers, or the writers if no composer is named
- lyricists and arrangers
- remixers, producers, engineers and mixers
- conductors
- performers, with what each one plays

It also writes the IDs of the release at Discogs, Bandcamp, Spotify, Deezer and Tidal. For many songs, MusicBrainz lacks
some of these.

groovedex does not write the BPM, key and mood, because the free sources only estimate them and are often wrong.

### Get the tags again

`groovedex tags` gets the tags of all your albums from MusicBrainz again. `groovedex tags FOLDER` does so for one album, and
`--dry-run` says what would change.

On the page, use "Get tags" in Library, under Maintenance. For one album, use "Get tags again" in its "More" menu.

What you [changed with groovedex](library.md#correct-by-hand) stays, and so do lyrics, covers and folders. Changes that you made with
another program are replaced, unless groovedex took them over (`groovedex tags --from-files --yes`). A song that is
tagged as another edition than its album gets the tags of the album's edition.

## Lyrics

groovedex writes lyrics only if they are sure to be those of the song. They are sure in one of these cases:

- Two independent sources have the same text, and one of them names that recording (title, artist, version and length).
- Only one source has the song, and it names the recording.

Of the sure lyrics, groovedex takes those with the best timing: for each word, then for each line, then plain text. It
drops a better timing that no source confirms. It never writes censored lyrics ("f\*\*\*").

groovedex asks these sources:

- Deezer and KuGou, through lrcmux
- LRCLIB
- Apple Music, through several servers
- QQ Music
- lyrics.ovh
- Genius, as the last one, if you [set a token](configuration.md#genius-token)

Lyrics that are already in the file count as one source. Another text replaces them only if two sources agree that they
are wrong. `--force` searches again for songs that have lyrics, but never takes less sure ones.

## Songs that arrive separately

### Songs of one album in several folders

Some songs of an album can be in another folder, such as `Deftones (2003)/07 - Battle-Axe.flac` next to
`(2003) Deftones/`. groovedex then imports the largest folder as the album. After that, it matches the other folders
against the same MusicBrainz release and adds their songs. It recognizes the folders by their artist and album tags.

This also works later: a folder with songs that an album of your library lacks goes into that album. If the album itself
is not in your library yet, the songs wait, and `groovedex import --skipped` offers them again.

The folder can hold another copy of a song that the album has (same title, version and length). groovedex then does not
ask you to choose, whatever edition the tags name.

### Loose songs

A song beside album folders is in the Inbox by itself. If its tags name an album that is there too, or one of your library
that lacks it, it goes into that album. If not, groovedex imports it as the release that it belongs to, such as its single.

### Songs tagged as a single

A song that was downloaded alone often carries the name of its single instead of the album. When an album of the same
artist lacks songs, groovedex asks MusicBrainz for their titles. A song with the same title, version and length goes into
the album. A single with a B-side stays a release of its own.

### Albums with the same name

Two albums with the same artist and name stay apart (Weezer has several). groovedex tells them apart by MusicBrainz's
release group. For files without one, other songs at the same track numbers mean another album.

### Folders that get more songs

When a folder gets more songs after its import, groovedex imports it again, for the new songs only. For a folder
that a version without this feature imported, groovedex records the songs that are in it now.

## Automatic import

`groovedex auto --on`, or the switch in Settings, starts a systemd user timer. `groovedex auto --off` stops it.

Every 5 minutes, the timer imports folders from `source` into `library`, like `import --auto`. Both are
[settings](configuration.md).

The timer takes the folders that got no new file for half an hour. It leaves out a source that is not there, such as an
unplugged drive. If a folder has no sure match, it tries again when a new file arrives, or after a day.

A desktop notification tells you what was added, what needs a match and whether there were problems.

The Inbox of [the page](page.md) says when each folder will be imported. "Past imports" there lists the last 50
imports with their logs, as long as systemd keeps those. To read the log in a terminal:

```sh
journalctl --user -u groovedex-auto
```

## qBittorrent

qBittorrent can start an import when a torrent finishes:

1. Go to Tools → Options → Downloads.
2. Select "Run external program on torrent finished".
3. Type this command, where `/path/to/groovedex` is your checkout of groovedex:

   ```sh
   /path/to/groovedex/qbittorrent-hook.sh "%L" "%F"
   ```

4. In the same tab, select "Append .!qB extension to incomplete files", so that groovedex never imports a half-downloaded
   album.

The hook imports each finished torrent of the `music` category with `--auto`, and ignores the others. To use another
category, set `GROOVEDEX_CATEGORY`.

The output goes to `~/.local/share/groovedex/hook.log`, and a desktop notification sums it up. If the hook
skips albums without a sure match, run `groovedex import --skipped` to choose their matches.

When two torrents finish together, the second import waits for the first. The hook does not import a torrent of a single
file (not a folder), but writes a line about it to the log.
