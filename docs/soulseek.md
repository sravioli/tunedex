# Soulseek

groovedex downloads music from Soulseek through [slskd](https://github.com/slskd/slskd), which must be running.

## Connect slskd

1. Give slskd an API key of 16 to 255 characters: `SLSKD_API_KEY=role=ReadWrite;KEY`.
2. Put the same key in the [settings](configuration.md) of groovedex:

   ```toml
   slskd_key = "KEY"
   slskd_url = "http://127.0.0.1:5030"   # the default
   ```

3. Make the folder where slskd puts its downloads a `source` in the settings. Each download gets a folder of its own
   there. If your own checks release the downloads into another folder, make that one a `source`.

## Missing songs

`groovedex download` asks slskd for each song that your albums lack. On the page, use "Needs attention" in Library.

groovedex takes only a FLAC file with the same title, version and length. It prefers a digital copy from the same album,
then a 24-bit one. If nobody shares such a file, it downloads nothing.

groovedex keeps the list of missing songs with the library, so the page and `groovedex status` show the same one. These
options change what it downloads or lists:

- `--only "ARTIST / ALBUM / TITLE"` downloads one song of the list, without a new search.
- `--from FILE` downloads the songs of a CSV instead.
- `--hide ID` takes a failed song or album off the list on the page, and groovedex no longer looks for it. `--show ID`
  undoes this.

## Whole albums

`groovedex discography ARTIST`, or Discover on the page, downloads whole albums. It looks for one person who has the
complete album in FLAC, in any of its editions. If the best copy lacks one or two songs, groovedex looks for those one by
one. If every copy lacks more, it downloads nothing.

`groovedex import --auto` and the page import a downloaded album once all its songs are in the source folders. They import
it as the release that groovedex matched it to before the download, so it needs no sure match.

## Better copies

`groovedex download --suspects`, or "Get another copy" on the page, looks for another copy of the songs whose quality is
[suspect](library.md#fake-quality). It prefers a copy in another format than the suspect one, because many people often
share the same fake. The import replaces the song only if the new copy is genuine.

`groovedex album better FOLDER`, or "Get a better copy" on an album, looks for a complete copy in better quality.

## Failed downloads

Sometimes a song of an album fails, or a check between slskd and the source folder holds it back. groovedex then downloads
another copy of that song only. It does the same for a song that waited more than a day in another person's queue.

`groovedex auto` and the open page do this by themselves:

- They try 3 times per album, once an hour, and then once a day.
- Once a day, they also look for the songs and albums that nobody shared. The Inbox of the page lists these under "Not
  found yet".

`groovedex download --repair` does it now. With `--only ID`, or "Try another copy" on the page, the limits do not apply.

## Clear the imported downloads

An import copies the files, so the downloads stay in the source folder. To clear them, run `groovedex inbox --clear`, or
use "Clear imported downloads" on the page, in Library under Maintenance. `--dry-run` only lists them.

If all songs of a download are in the library, groovedex moves it to the trash of the computer, and takes it off slskd's
list. After that, nobody can get the files from there. A download with a song that the library lacks stays, and so do
files that did not come from slskd, such as torrents.

To clear the downloads after each import, run `groovedex config clear_downloads=yes`. This includes those of earlier
imports.

## Searches

Soulseek finds nothing for the names of some artists, so groovedex searches with wildcards (`*eftones`).

groovedex keeps the answers of MusicBrainz for 30 days in `~/.local/share/groovedex/musicbrainz.db`.
