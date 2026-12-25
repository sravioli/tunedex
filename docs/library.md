# Library

## Fake quality

`groovedex check` warns about lossless songs whose quality is probably fake. The check after an import does the same. It
looks for three kinds:

- songs upsampled from 44.1 or 48 kHz
- songs made from a lossy file
- 24-bit songs with only 16-bit audio in them

groovedex calls such a song suspect. It loses against any other lossless copy, so a genuine 16-bit copy replaces it.

The check looks at 60 seconds of each song, so it can miss some. It also does not detect these:

- 96 kHz audio that was upsampled to 192 kHz
- most files made from MP3 V0 or AAC 256, because their spectrum looks like that of the original

## Sound that changed

The check remembers a sum of the sound of each song. If the sound is another one later, and groovedex did not exchange the
song, it warns that the sound changed without groovedex. Another program may have changed the file, or it is damaged. New
tags, lyrics and covers do not count, and neither do upgrades, a new match and restored files.

The warning comes again until you say that the song is fine, with `groovedex check --fine FILE` or "It's fine" on the page.
`check --fast` does not look at the sound.

## Leftover files

The check lists the files in your library folder that belong to no album, such as old texts and pictures. These are never
leftovers:

- songs, also those that the database lacks, and all that lies in the folders of such songs
- your `source` folders, if they are in the library folder
- the covers of your albums, and their [booklets and logs](import.md#booklets-logs-and-cue-sheets)
- files with the name of a song beside them, such as `Song.lrc`
- playlists, groovedex's own files, hidden files and those of the system

`groovedex check --clean` shows the list, asks, and then moves these files to the trash of your computer. If you want to keep
one of them, move it out of the library folder first. groovedex never does this by itself.

## Vinyl rips

The numbers of a vinyl rip (24/192) say nothing about its sound. A rip therefore loses against any genuine lossless
digital copy, and never replaces one.

groovedex recognizes a rip when it imports it, by the word "vinyl" in the folder name or in the MEDIA tag.

## Where an album came from

An import keeps the path of each source file and the service that the cover came from. `groovedex album info FOLDER` and the
page of the album show them. Albums from before this was kept do not have them.

The country of the artist comes with the tags from MusicBrainz. For the albums that you have already, get it with
`groovedex tags`.

## Duplicate albums

`groovedex dedupe` removes an album when all its songs are in a larger album of the same artist. For example, a deluxe
edition can have all songs of the standard one. It asks first, and the files go to the `.replaced` folder (see
[Undo](#undo)).

It refuses to remove an album in these cases:

- Either album is incomplete.
- The album to remove has copies of better quality.
- A song sounds like a different song from the kept copy with the same title. groovedex compares their audio fingerprints
  on your computer.
- You use `--keep`, and only the album to remove has that version of a song.

[Commands](commands.md#dedupe) lists the options, such as `--force`, which removes the album in spite of these reasons.
Even with `--force`, groovedex never removes all albums that have the same songs.

groovedex finds the version of a song in its title:

- `explicit` is the album version.
- `clean` is a title with "(edited)", "(clean)" or "(censored)".
- `radio` is a title with "(radio edit)".

For a title without such a mark, MusicBrainz's disambiguation of the song decides ("clean", "explicit" or "radio edit").

To set `--keep` and `--prefer` for every run, use `keep` and `prefer` in the [settings](configuration.md).

## Hi-res editions

`groovedex hi-res` lists the albums under 24-bit, with a Qobuz search link for each. Type the numbers of the albums that
Qobuz has only in 16-bit, and groovedex records them in `~/.config/groovedex/no-hires.txt` and does not list them again.

With `--open`, you check the albums one by one. groovedex opens one Qobuz search, waits for your answer, and then opens
the next one:

| Answer | Meaning                                    |
| ------ | ------------------------------------------ |
| `y`    | Qobuz has it in Hi-Res.                    |
| `n`    | 16-bit only. groovedex records it at once. |
| `s`    | Skip this album.                           |
| `q`    | Stop.                                      |

`--all` also lists the recorded albums. To record an album without the list, use `--hide "ARTIST - ALBUM"`. To list a
recorded album again, use `--show "ARTIST - ALBUM"` or delete its line in `no-hires.txt`.

## Correct by hand

`groovedex album edit FOLDER` changes tags of an album or a song. The files, the folder and the playlists follow, and the
phone copy does at its next run. If another file has the new name already, groovedex changes nothing.

Your change stays when you get the tags again, choose another match, import a better copy or use `--force`, and when you
remove the album and put it back. To take it back, use `--reset NAME`: you get the value from before, or a newer one from
MusicBrainz. Stars and favorites (`groovedex mark`) last in the same way.

`groovedex album cover FOLDER` lists other covers, and takes the one that you choose. A better copy of a whole album looks
for its cover again.

## Undo

groovedex does not delete the files that leave your library. They go to the `.replaced` folder of the library,
`~/.local/share/groovedex/beets-*.replaced`. groovedex never empties this folder by itself.

- `groovedex replaced` lists the files, with the covers that you replaced, and the booklets and logs of removed albums.
- `groovedex replaced --restore PATH` puts a file or folder of the list back.
- `groovedex replaced --delete PATH` deletes it for good.

`--restore` swaps the files with the copies that are in your library now, so you can undo it in the same way. A song
that is not in your library joins its album again.

An album that you removed is not imported again from its source folder.

### An album with the wrong match

`groovedex album rematch FOLDER --release ID` tags, names and moves an album again, as another MusicBrainz release. It
works on the files in your library, so it does not need the source. Songs that are not on the new release stay in the
old album.

## Data and backups

Each library has its own beets database and import log in `~/.local/share/groovedex/`. To use beets on the database
directly, run the `beet` command that groovedex prints at the start of an import.

`groovedex backup` saves this data in a zip file. Keep the file on another disk. The backup does not hold:

- the music
- the `.replaced` files
- `config.toml`, because it may hold the Genius token

`groovedex backup --restore FILE` puts the data back. It works only for a library at the same path, and it does not change
the music files.
