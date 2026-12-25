# tunedex

Import music folders into a clean library with [beets](https://beets.io):
MusicBrainz tags, full-size covers, ReplayGain and word-synced lyrics.

## Start

```sh
./install.sh
tunedex setup                       # asks for your folders, slskd and Genius, and can turn on the automatic import
tunedex import ~/Downloads/music    # or `tunedex` for the page
```

The script installs the `tunedex` and `beet` commands with uv, from this checkout in editable mode. Run it again after
every update: a `git pull` brings the new code, but not the packages that it needs. Then start the page again.
[CHANGELOG.md](CHANGELOG.md) says what is new.

`tunedex setup` shows what is set already: Enter keeps it, `-` removes it. It saves only at the end, so
Ctrl+C changes nothing. It also names the helper programs that are missing, which you install yourself:
without ffmpeg nothing can be imported; flac, fpcalc (Chromaprint) and ImageMagick are optional.

You can do the same in the browser: while no library is set, `tunedex ui` opens the page with a setup screen. It saves
everything at once, and the page goes on to the Inbox. "Check slskd" tries the address and the key before you save.

## Configuration

The settings are in `~/.config/tunedex/config.toml`. The commands work on its `library`. `tunedex config` shows
all settings and changes them, with the same checks as Settings on the page:

```sh
tunedex config library=~/Music/flac source=~/slsk/verified source=/mnt/usb/music   # all of them, or none
tunedex config keep=            # removes it
tunedex config genius_token=-   # asks for the key: other programs can read what is typed in a command
```

To also look up lyrics on Genius, add your own token (create a free API client at
https://genius.com/api-clients and copy its "client access token"):

```toml
genius_token = "..."
```

Genius is then the last source that is asked.

To choose what `tunedex dedupe` keeps without typing its flags each time:

```toml
keep = "explicit"   # or "clean", "radio": the --keep default
prefer = "deluxe"   # or "standard": the --prefer default
```

The flags still override these settings.

### Lyrics

tunedex writes only lyrics that are sure to be those of the song: a second, independent source must
have the same text, and one of them must name that recording (title, artist, version and length). If only one
source has the song, it must name the recording. Of the sure ones it takes those with the best
timing: for each word, for each line, or plain text. A better timing that no source confirms
is dropped, and censored lyrics ("f***") are never written.

The sources are Deezer and KuGou (through lrcmux), LRCLIB, Apple Music (through several servers), QQ Music,
lyrics.ovh and, last, Genius. Lyrics that are in the file already count as one source. They are replaced by
another text only if two sources agree that they are wrong. `--force` searches again for songs that have
lyrics, but never takes less sure ones.

## Commands

```sh
tunedex COMMAND [OPTIONS] [ARGUMENTS]
```

`tunedex` alone opens the page, or the one that runs already. Without a library it offers the setup in a terminal; otherwise, or after a no, the page has it. `tunedex -h` lists the commands, `tunedex COMMAND -h` the options of
one. The commands work on the `library` of the settings; `--library DIR` names another one (not for `auto`, `config` and `setup`).

**Everyday**

| Command | Effect |
|---|---|
| `tunedex setup` | Set up tunedex: the folders, slskd, Genius and the automatic import. Needs a terminal; a script uses `tunedex config`. |
| `tunedex status` | What needs attention, and the command for it: folders to import, albums without a sure match, missing and suspect songs, failed downloads, new releases, the automatic import. Asks no service. |
| `tunedex import SOURCE` | Import SOURCE into the library. `tunedex import --skipped` asks about each album that earlier imports skipped, and with `--list` only lists them. |
| `tunedex check` | Decode every track and check tags, ReplayGain, cover, lyrics, missing tracks, albums that share tracks (a deluxe edition next to the standard one), tracks an album holds twice, live tracks, audio that is probably fake (see below) and the database. Changes nothing. `--fast` skips the decoding: seconds instead of minutes. `--new-audio` only looks for fake quality in the tracks that were not analyzed yet. `--fine FILE` says that a suspect track is genuine, `--not-fine FILE` takes that back. |
| `tunedex download` | Find, from MusicBrainz, the songs that your albums lack, show them, ask, and download them from Soulseek with slskd (see below). `--list` stops after the list. `--output FILE.csv` also writes it to a file with Exportify's columns, `--output FILE.m3u8` as an M3U of MusicBrainz links. Leaves out the songs you have under another album (the same MusicBrainz recording, the same audio by AcoustID fingerprint, or the same title, version and length) and live songs; with `--keep VERSION` (or `keep` in the settings), also the other versions of a song you have in that version. `--live` keeps live songs, `--no-fingerprint` matches by title and length only. |
| `tunedex auto` | Import what arrives in `source` by itself: `--on` and `--off` (see below). |
| `tunedex ui` | The page, also without a library: it then sets one up. Options: `--source DIR`, `--old DIR`, `--port N`, `--no-browser`. |

**One album**, by its folder

| Command | Effect |
|---|---|
| `tunedex album better FOLDER` | Download a better copy of a library album from Soulseek, if there is one. |
| `tunedex album matches FOLDER...` | List the MusicBrainz releases that fit an album folder, and the songs that each one lacks or has more. `--artist`, `--album` and `--release` search for something else than the tags say. |
| `tunedex album rematch FOLDER --release ID` | Tag, name and move the album in FOLDER again, as another MusicBrainz release. |
| `tunedex album remove FOLDER` | Remove the album in FOLDER, after asking. Its files go to the `.replaced` folder. |

**Library**

| Command | Effect |
|---|---|
| `tunedex inbox` | List the album folders of `source` that wait: ready, without a sure match, still downloading, or hidden. `--hide FOLDER` and `--show FOLDER` change what is offered, `--trash FOLDER` moves a folder to the trash of the computer. `--clear` does that for the downloads of slskd that are imported (see "Missing songs from Soulseek"). |
| `tunedex discography ARTIST` | List an artist's albums, EPs and singles and which you have. `--download ID` gets one from Soulseek, `--download albums` all studio albums you lack. |
| `tunedex new` | List what your artists brought out in the last 90 days, or have announced, and you lack. `--hide ID` takes a release off the list, `--show ID` puts it back, `--hidden` lists those. |
| `tunedex discover` | Suggest up to 20 artists that fit yours, each with the reason. `--hide ID`: never this one again. `--save ID` saves one for later, `--saved` lists those, `--unsave ID` takes one off. |
| `tunedex hi-res` | List the albums under 24-bit, with a Qobuz search link for each. `--hide "ARTIST - ALBUM"` says that there is no better version, `--show` takes that back. |
| `tunedex dedupe` | Remove the albums whose tracks are all in a larger album of the same artist (a standard edition next to its deluxe edition), after asking. Refuses when either album is incomplete or the album to remove has better-quality copies, unless `--force`. `--prefer standard` removes the deluxe edition instead, with its bonus tracks (default: `deluxe`, which never loses a track). `--keep explicit`, `clean` or `radio` also refuses when the album to remove has that version of a song and the other album does not: explicit is the album version, clean is "(edited)", "(clean)" or "(censored)", radio is "(radio edit)"; for a title without such a mark, MusicBrainz's disambiguation of the track ("clean", "explicit", "radio edit") decides. `--dry-run` only lists them. The files go to the `.replaced` folder. It also refuses when a track sounds like another song than the kept copy of its title (fingerprints compared locally); `--no-fingerprint` skips that. `--only FOLDER` removes only that one of the albums found. |
| `tunedex replaced` | List the files that upgrades, `--force` and removals took out. `--restore PATH` puts them back, `--delete PATH` deletes them for good. |
| `tunedex lyrics` | Look for better lyrics for every track (for example, after an interrupted import). `--force`: also check the tracks that have a time for each word. |
| `tunedex tags [FOLDER]` | Get the tags of the library, or of one album, from MusicBrainz again (see [Tags](#tags)). |
| `tunedex diff OTHER` | Compare the library with another folder: missing albums, missing tracks, better quality. Changes nothing. |
| `tunedex playlist [CSV]` | Make an M3U8 playlist of library tracks from a Spotify playlist exported with Exportify. `--smart`: playlists that keep themselves up to date (see "Smart playlists"). `--listenbrainz`: those that ListenBrainz makes for you (see "Playlists from ListenBrainz"). |
| `tunedex phone` | Keep a smaller copy of the library in a folder, and with `--push` on the phone (see "The copy for the phone"). |
| `tunedex backup` | Save the database, the import history and your marks in a zip file. `--restore FILE` puts them back. |
| `tunedex config [NAME[=VALUE]...]` | Show or change the settings (see above). |

`--dry-run` shows what `import`, `dedupe`, `album remove`, `album rematch`, `replaced --restore` and `--delete`, `backup --restore`,
`lyrics`, `playlist`, `phone` and `inbox --trash` would do, and changes nothing.

The short options mean the same everywhere: `-n` `--dry-run`, `-y` `--yes`, `-f` `--force`, `-o` `--output`, `-l` `--list`, `-a` `--all`,
`-j` `--jobs`, `-p` `--port`.

A command of version 0.4.0 that has changed does nothing but print its new form, with what you typed.

### In scripts

A command that has a question asks it only in a terminal. Elsewhere it stops before it does anything,
and names the option to use instead, such as `--yes` or `--auto`.

| Exit code | Meaning |
|---|---|
| 0 | It worked. Albums that an import skipped, because no match was sure or they still download, are no failure. |
| 1 | It failed, found problems, or you said no. |
| 2 | Wrong use, such as an unknown option or a folder that is not there. Nothing was done. |
| 130 | It was stopped: Ctrl+C, `kill`, or a shutdown. The next run does the rest. |

With `--json`, every command but `ui` writes one JSON object per line to the standard output: `progress`,
`problem` and, as the last line, `result`. The text for people goes to the error output. After code 2 there is no
result. The page uses the same lines. [All fields](specs/001-cli-engine/contracts/records.md).

A command that changes the library waits while another one, or a task of the page, does so, and says it. If the
reader of its text goes away (`tunedex import ... | head`), it still finishes its work. If MusicBrainz does not answer during
an import, the code is 1 and the album is not counted as one without a match.

A script that imports a folder and tells what is left to do:

```sh
result=$(tunedex import ~/Downloads/new --auto --json 2>>import.log | tail -n 1)
echo "$result" | jq -r '.data.skipped[] | "\(.reason): \(.folder)"'
[ "$(echo "$result" | jq -r .outcome)" = ok ] || echo "See import.log"  # Also without a result: it was killed, or wrong use.
```

The songs with problems, one per line:

```sh
tunedex check --fast --json 2>/dev/null | jq -r 'select(.type == "problem") | "\(.problem): \(.path)"'
```

## Import

SOURCE is a folder of artist folders (`Artist/Album/track.flac`), one artist
folder or one album folder. tunedex copies the files and leaves the source as it
was, so torrents keep seeding.

| Option | Effect |
|---|---|
| `--auto` | Apply strong matches without prompts and skip uncertain albums. |
| `--dry-run` | Show the matches and output paths. Change nothing. |
| `--fingerprint` | Also match by audio fingerprint (AcoustID). Slower. |
| `--force` | Re-import albums already in the library and get lyrics, genres and ReplayGain again. The old files go to the `.replaced` folder, as with upgrades. |
| `--move` | Move the files instead of copying them. |
| `--partial` | The folders hold only some tracks of each album, for example songs downloaded from a playlist. The tracks of the album that are not there do not count against the match. At the end, tunedex lists the tracks missing from each album it added. |
| `--only FOLDER` | Import only this album folder of SOURCE. Repeat it for more folders. |
| `--also DIR` | Another source folder, imported together with SOURCE: a song in one can complete an album in the other (repeatable). |
| `--release ID` | Import the folder as this MusicBrainz release, without asking. Use `--only` when SOURCE has more albums. With `--dry-run`, shows what that would do. |
| `--as-is` | Keep the tags of the files, without a MusicBrainz match. |
| `--no-lyrics` | Do not fetch lyrics. |
| `--no-check` | Do not check the new tracks after the import (the check decodes each one). |
| `--jobs N` | Look up the lyrics of N songs at the same time (default: 4). |

`tunedex import --skipped` takes the same options, except `--auto`, `--notify`, `--also`, `--only`, `--release` and `--as-is`. Albums imported since they were skipped are left out.

tunedex skips album folders that are still downloading (`.!qB`, `.part`,
`.crdownload` files). Re-runs change nothing, with one exception: when a new copy
of a track has better quality (bit depth, sample rate, then bitrate), it replaces
the old track. The old file goes to `~/.local/share/tunedex/beets-*.replaced`.

At the end of a run, tunedex lists the albums it skipped and checks the new tracks.

### Tags

Besides the usual tags, an import writes the credits that MusicBrainz has for the song itself: composers (or the writers, if no composer
is named), lyricists, arrangers, remixers, producers, engineers, mixers, conductors and performers, with what each one plays. It also
writes the IDs of the release at Discogs, Bandcamp, Spotify, Deezer and Tidal. Many songs lack some of these at MusicBrainz.
BPM, key and mood are not written: the free sources only estimate them, and are often wrong.

`tunedex tags` gets the tags of the albums that you have from MusicBrainz again, `tunedex tags FOLDER` those of one album. On the page:
"Get tags" in Library, under Maintenance, and "Get tags again" in the "More" menu of an album. It replaces tags that you changed by hand,
and a song that is tagged as another edition than its album gets the tags of the album's edition. Lyrics, covers and folders stay.
`--dry-run` says what would change.

### Songs that arrive separately

When some songs of an album are in another folder (`Deftones (2003)/07 - Battle-Axe.flac`
next to `(2003) Deftones/`), tunedex imports the largest folder as the album, and then adds
the others to it, matched against the same MusicBrainz release. This also works later: a
folder with songs that an album of the library lacks goes into that album. The folders are
recognized by their artist and album tags. Another copy of a song that the album has (same title,
version and length) needs no choice, whatever edition its tags name. When the album itself is not in the library yet,
the songs wait, and `tunedex import --skipped` offers them again.

A song downloaded alone often carries the name of its single instead of the album. When an
album of the same artist has holes, tunedex asks MusicBrainz for their titles: a song with
the same title, version and length goes into the album. A single with a B-side stays a
release of its own.

Two albums with the same artist and name (Weezer has several) stay apart: MusicBrainz's
release group tells them, or, for files without it, other songs at the same track numbers.

A folder that gets more songs after its import is imported again, for the new songs only.
Folders imported by a tunedex older than this feature are recorded as they are now.

### Missing songs from Soulseek

`tunedex download`, or Library, Needs attention on the page, asks a running
[slskd](https://github.com/slskd/slskd) for each missing song. The list of missing songs is kept with the library: the
page and `tunedex status` show the same one, and `--only "ARTIST / ALBUM / TITLE"` takes a song of it without a new search.
`--from FILE` downloads the songs of a CSV instead. `--hide ID` takes a failed song or album off the page's list and no longer looks
for it, `--show ID` takes that back. It takes only a FLAC file
with the same title, version and length, and prefers a digital copy from the same album, then
24-bit. Without such a file it takes none. The song lands in a folder of its own where slskd puts
its downloads; make that folder, or the one where your checks release it, a `source`.

`tunedex download --suspects`, or “Get another copy” on the page, does the same for the tracks whose quality is
suspect. It prefers a copy in another format than the suspect one, as the same fake is often shared by many.
The import replaces the track only if the new copy is genuine.

`tunedex discography ARTIST`, or Discover on the page, does the same for whole albums: it takes an album
from one person, complete and in FLAC, in any of its editions. If the best copy lacks one or two
songs, it looks for those one by one; if every copy lacks more, it takes none.

If a song of the album then fails, or a check between slskd and the source folder holds it back,
tunedex downloads another copy of that song only. `tunedex auto` and the open page do this by
themselves, 3 times per album, once an hour, and then once a day, also for a song that waited more than a day in
another person's queue. They also look once a day for the songs and albums that nobody shared (“Not found yet” in the
Inbox of the page); `tunedex download --repair` does it now, and
with `--only ID` (“Try another copy” on the page) without these limits.

A downloaded album is imported as the release it was chosen by, once all its songs are in the
source folders: it needs no sure match (`--auto` and the page).

`tunedex album better FOLDER`, or the button on an album, looks for a complete copy in a better quality.

An import copies the files, so the downloads stay in the source folder. `tunedex inbox --clear` (“Clear imported downloads” in Library, under
Maintenance, on the page) moves those whose songs are all in the library to the trash of the computer, and takes them off slskd's list.
`--dry-run` only lists them. Nobody can get the files from there any more. Files that did not come from slskd, such as torrents, stay, and so does a
download with a song that the library lacks. `tunedex config clear_downloads=yes` does it after each import, also for the downloads of earlier ones.

Soulseek gives nothing at all for the names of some artists. tunedex then searches with
wildcards (`*eftones`).

What MusicBrainz answers is kept for 30 days in `~/.local/share/tunedex/musicbrainz.db`.

Both commands need an API key of slskd (`SLSKD_API_KEY=role=ReadWrite;KEY`, 16 to 255 characters):

```toml
slskd_key = "KEY"
slskd_url = "http://127.0.0.1:5030"   # the default
```

### New releases and new artists

`tunedex new`, or Discover on the page before a search, lists the albums, EPs and singles that the artists of your library brought out in the
last 90 days, and announced ones, if you lack them. Live albums and compilations are not in it, nor singles whose songs you have already. `tunedex auto` and the open
page look once a day, and a desktop notification tells what is new. Nothing is downloaded by itself.

`tunedex discover`, or "Find artists" on the page, asks ListenBrainz which artists people hear together with yours. Your artists take
turns, those with the most albums first, so that each side of your taste gets its share. The answers are kept for 30 days.
"Listen" plays up to five previews of 30 seconds.

| Service | What it gets | When |
|---|---|---|
| MusicBrainz | The IDs of your artists | Once a day, and with "Look now" |
| ListenBrainz | The IDs of up to 50 of your artists, and of those that people hear with them | Only with `tunedex discover` or the button |
| ListenBrainz | Your name there | Only with `tunedex playlist --listenbrainz` or its button |
| Deezer | The ID of one artist; your browser gets the preview from there | Only with "Listen" |

### The copy for the phone

```sh
tunedex config phone=~/phone-music phone_quality=opus-160
tunedex phone --dry-run    # how many songs, and about how large
tunedex phone              # again after an import: only new and changed songs are made
tunedex phone --push       # and send it to the phone by USB
```

| `phone_quality` | An hour of music | |
|---|---|---|
| `opus-96`, `opus-128`, `opus-160` (the default), `opus-192`, `opus-256` | 43 to 115 MB | Small, and very good from 128 on |
| `mp3-320` | 144 MB | For players that do not know Opus |
| `flac-16` | about 400 MB | CD quality; 24-bit songs get 16 bits and at most 48 kHz |
| `original` | as in the library | The files as they are |

The songs keep their folders, tags, lyrics and loudness values; the covers get at most 1000 pixels. Lossy songs are copied as they are, never encoded twice. The playlists of the
library folder come along, with the names that the songs have there. Songs that left the library leave the copy too. Files that tunedex did not put there stay, and it takes no file's place that is not its own.

The folder must be there already: so an unplugged disk is not mistaken for an empty one. Syncthing or an SD card can take it to the phone. `--push` does it by USB, into `Music/tunedex`: it needs `adb`
(package `android-tools` or `adb`) and "USB debugging" in the developer options of the phone. It says what it would change and asks first.

### Smart playlists

`tunedex playlist --smart` makes "Added in the last 30 days", "24-bit" and one playlist for each genre in the library folder. Each import and each phone copy brings them up to date. To end that, delete them all.
A playlist of yours with one of these names stays as it is.

### Playlists from ListenBrainz

[ListenBrainz](https://listenbrainz.org) makes playlists for you ("Daily Jams", "Weekly Jams", "Weekly Exploration") if your player sends it what you listen to. It needs some weeks of that first, and does not make each kind every week.

```sh
tunedex config listenbrainz_user=NAME # your name there; tunedex needs no token
tunedex playlist --listenbrainz # or "Playlists from ListenBrainz" in Playlists
```

This makes a playlist in the library folder of the songs that you have, matched by their MusicBrainz ID, then as those from Spotify. Run it again when there are new ones: it replaces its own files,
and asks before it replaces a playlist of yours that has the same name. The songs that you lack are in `NAME - missing.csv`, under "Files made here" on the page; `tunedex download --from FILE` gets them.

These playlists are public at ListenBrainz: everyone who knows your name there can see them, and what you listen to.

### Fake quality

`tunedex check` (also after an import) warns about lossless tracks that are probably
upsampled from 44.1/48 kHz, made from a lossy file, or 24-bit with only 16-bit audio in them.
It looks at 60 seconds of each track, so it can miss some, and it does not see 96 kHz audio
upsampled to 192, nor most files made from MP3 V0 or AAC 256: their spectrum is that of the original. Such a track loses against any other lossless copy: a real 16-bit one
replaces it.

### Vinyl rips

The numbers of a vinyl rip (24/192) say nothing about its sound, so it loses against any
genuine lossless digital copy, and never replaces one. tunedex knows a rip by the word
"vinyl" in the folder name or the MEDIA tag, when it imports it.

### Undo

Files that leave the library go to `~/.local/share/tunedex/beets-*.replaced`, never away.
`tunedex replaced --restore` swaps them with the copies that are in the library now, so it
can be undone in the same way. A song that is not in the library joins its album again.
The folder is never emptied by itself.

`tunedex album rematch` works on the files in the library, so it does not need the source.
Songs that are not on the new release stay in the old album. An album that you removed is
not imported again from its source folder.

### Import by itself

`tunedex auto --on` (or the switch in Settings) starts a systemd user timer. Every 5
minutes it imports, like `import --auto`, the folders of `source` that got no new file for
half an hour into `library`. A folder without a sure match is tried again when a new file
arrives, or after a day. A source that is not there (an unplugged drive) is left out. The log: `journalctl --user -u tunedex-auto`.
A desktop notification tells what was added, what needs a match and whether there were problems.
The Inbox of the page says when each folder is imported; “Past imports” there lists the last 50
imports with their logs, as long as systemd keeps those.

## The page

`tunedex ui` runs the commands above from the browser: each button is a command that you can also type. Without a library it shows only the setup. It has five sections, and a player to check songs by ear: the
space bar plays and pauses, and "Lyrics" shows the words as they are sung, so you hear at once if they are wrong or late. Press a line to go there.

- **Library**: the albums, with search, filters and groups. "Needs attention" lists the suspect songs
  (with their spectrum), the missing songs, the albums under 24-bit, and what you hid there. Press a
  cover for the album's songs and edition, to hear them, get a better copy, correct a wrong match or remove it.
  "Maintenance" checks the library, finds missing songs and duplicate albums (you choose which ones to remove), gets lyrics, makes backups and the copy for the phone,
  and compares the library with another folder. The backups are there too, to restore or download them.
- **Inbox**: the folders to import, with "Play" to hear them first, how far each album of an import is, the queue of imports and downloads (imports go first, and it goes on
  after a restart of the page; what cannot start then stays there with the reason), and the replaced files, where "Compare" lets you hear the old and the present file in turn. "Remove from the list" hides a folder for good, also from
  the automatic import; "Delete the files" moves it to the trash. "Import options" has the options of `tunedex import`; they count for the next import only.
  "Other folders" imports any folder by its path, and imports a folder of your sources again. Downloads that you took off the list are at the end, with "Show again".
  "Stop" lets a task finish the file that it writes. If that takes too long, press "Stop at once".
- **Discover**: what is new from your artists, and artists you may like, with previews. "Save for later" keeps an artist in a list of its own. After a search: the albums, EPs, singles and live albums of an artist, to download the ones you lack.
- **Playlists**: checks a playlist from Spotify, makes the ones from ListenBrainz and the smart playlists, and holds the files that this makes.
- **Settings**: changes `config.toml` (its comments stay; a change in the terminal reaches the open page), checks slskd, and names the helper programs that are not installed.

Two more settings:

```toml
source = ["~/slsk/verified", "/mnt/usb/music"]   # where the album folders to import are; one or more
old = "~/Music/flac"         # the library that the new one replaces
```

"Import" works like `tunedex import --auto`: it takes sure matches only. For the others,
"Choose a match" shows the MusicBrainz releases with their songs. It replaces `tunedex import --skipped`, and also
lists the albums that imports from other folders skipped. "It's fine" on a suspect song means that
tunedex treats it as genuine. The page is reachable from this computer only, and never shows the saved keys.
`UI-LEDGER.md` lists where the page differs from its mockups.

The page has no build step. Its look comes from [Basecoat](https://github.com/hunvreus/basecoat), with
[Lucide](https://lucide.dev) icons and the [Geist](https://github.com/vercel/geist-font) font; they are in
`src/tunedex/page/vendor`, with their licenses.

## Hi-res editions

`tunedex hi-res` lists the albums under 24-bit, with a Qobuz search link for
each. Then type the numbers of the albums that Qobuz has only in 16-bit: they
are recorded in `~/.config/tunedex/no-hires.txt` and not listed again. With
`--open`, tunedex checks the albums one by one: it opens one Qobuz search, you
answer `y` (Hi-Res), `n` (16-bit only, recorded at once), `s` (skip) or `q`
(stop), and then it opens the next one. Delete a line in `no-hires.txt` to list
that album again, or use `--show`. `--all` also lists the recorded albums.

## Playlists from Spotify

Run `tunedex playlist`. It opens [exportify.net](https://exportify.net) in your
browser: sign in with Spotify and export the playlist (not "Export All").
tunedex waits for the CSV in your downloads folder and goes on when the download
has finished. To use a CSV you exported before, run
`tunedex playlist ~/Downloads/My_Playlist.csv`.

tunedex writes `My Playlist.m3u8` in the library folder, with paths relative
to that folder, so the playlist works wherever the library is copied. Namida
(v6.0.1 or later) imports it. Tracks are matched by ISRC code, then by title
and artist. tunedex lists the tracks matched by a similar title, so you can
check them, and warns about the tracks that are not in the library.

The Spotify links of the missing tracks go to `My Playlist - missing.txt`, next
to the CSV. To get those tracks, copy all the links and paste them into an empty
playlist in the Spotify desktop app. The same tracks also go to
`My Playlist - missing.csv`, with Exportify's columns, and to
`My Playlist - missing.m3u8`, one Spotify link per track. The files are removed
when nothing is missing.

Run the same command again after the Spotify playlist changes: tunedex shows the
tracks it adds and removes and asks before it updates the playlist (`--yes`
updates without asking, `--dry-run` only checks: it lists the songs that you lack and those with a similar title, and writes nothing). When nothing changed, the file is left as it is. A
second download of the same playlist (`Jam (1).csv`) updates the same playlist. Use
`--output FILE` or `--name NAME` to change where the playlist goes or its name.

On the page, "Check a playlist from Spotify" in Playlists does the same: choose the CSV, and it shows the songs that you lack, those with a
similar title, and those that you have, with "Play" to check them by ear. From there you can download the others, or make the playlist. The last
playlist stays there, and is checked again each time you open it.

## Import when a torrent finishes (qBittorrent)

Go to Tools → Options → Downloads, select "Run external program on torrent
finished" and type:

```sh
/home/srv/source/tunedex/qbittorrent-hook.sh "%L" "%F"
```

The hook imports each finished torrent of the `music` category with `--auto` and
ignores the others. To use another category, set `TUNEDEX_CATEGORY`. The output
goes to `~/.local/share/tunedex/hook.log`, and a desktop notification sums it up. Albums with no strong match are
skipped: run `tunedex import --skipped` to choose their matches. When two torrents finish
together, the second import waits for the first.

A torrent of a single file (not a folder) is not imported: the hook writes a line
about it to the log.

To make sure tunedex never imports a half-downloaded album, also select
"Append .!qB extension to incomplete files" in the same tab.

## Data

Each library has its own beets database and import log in
`~/.local/share/tunedex/`. To use beets on it directly, run the `beet` command
that tunedex prints at the start of an import.

`tunedex backup` saves this data, without the music, the `.replaced` files and `config.toml`
(it may hold the Genius token). Keep the zip file on another disk. It fits a library at the
same path only, and restoring it does not change the music files.

## Code layout

| Path | Contents |
|---|---|
| `src/tunedex/cli.py` | Command line: parses the commands and calls the modules below. |
| `src/tunedex/moved.py` | The commands of version 0.4.0 that have another form now. |
| `src/tunedex/config.py` | Paths, the `config` command and `config.toml`, and the beets config that tunedex writes. |
| `src/tunedex/setup.py` | The `setup` command, and the checks for helper programs and slskd, also for the page. |
| `src/tunedex/records.py`, `ask.py` | What `--json` writes; the questions to the person. |
| `src/tunedex/status.py` | The `status` command. |
| `src/tunedex/scan.py` | Finds the album folders in a source. |
| `src/tunedex/importer.py` | Runs beets imports and previews, and their summaries. |
| `src/tunedex/strays.py` | Finds the folders that fill holes in an album, and folders with new songs. |
| `src/tunedex/soulseek.py` | The `download` command: finds a copy on Soulseek with slskd. |
| `src/tunedex/missing.py` | Its search for the missing songs. |
| `src/tunedex/discography.py` | The `discography` command: an artist's albums, and their download. |
| `src/tunedex/discover.py` | The `new` and `discover` commands: new releases, artists that fit, previews. |
| `src/tunedex/phone.py` | The `phone` command: the copy, and `adb`. |
| `src/tunedex/spectrum.py` | Detects fake quality from the spectrum. |
| `src/tunedex/ui.py`, `page/` | The `ui` command: a local server and its page. It starts the other commands and reads their records. |
| `src/tunedex/auto.py` | The `auto` command and its systemd timer. |
| `src/tunedex/matches.py`, `inbox.py` | The `album matches` and `inbox` commands. |
| `src/tunedex/albums.py`, `replaced.py` | The `album remove`, `album rematch`, `tags` and `replaced` commands, and the files taken out of a library. |
| `src/tunedex/backup.py`, `notify.py` | The `backup` command; desktop notifications. |
| `src/tunedex/lyrics/` | Lyrics: the servers, which results are sure (`proof.py`), TTML/QRC to LRC, lyrics tags. |
| `src/tunedex/check.py`, `hires.py`, `diff.py` | The `check`, `hi-res` and `diff` commands. |
| `src/beetsplug/` | beets plugins, such as `quality_upgrade`, `title_retry` and `more_tags`. |

## Tests

```sh
uv run pytest
```
