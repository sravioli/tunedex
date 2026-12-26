# The page

`groovedex ui` opens the page in your browser. Each button runs a [command](commands.md) that you can also type. Only your
computer can open the page, and the page never shows the saved keys.

The page is light or dark, as your computer is set. The button with the sun or the moon switches to the other theme, and
your browser remembers it. Press the button again to follow the computer.

While you have no library, the page shows only a setup screen. It saves everything at once and then opens the Inbox.

## Library

<picture>
  <source media="(prefers-color-scheme: light)" srcset="../.github/assets/library/light.png">
  <img src="../.github/assets/library/dark.png" alt="The Library section: a grid of album covers, with a search field, filters and a menu for groups" width="1920">
</picture>

Your albums are here, with search, filters and groups. Point at a cover to play the album from there. Live albums, EPs, compilations and other kinds have a mark, and
their own filter if you have any.

The search also takes a field with a value, such as `year:1990..1999`, as [`groovedex search`](commands.md#search) does. It
then lists the songs too.

"?" beside the search shows examples. "Save as playlist" makes a
[playlist that follows the search](playlists.md#playlists-that-follow-a-search), and "Shuffle" plays what is shown in
random order.

"Numbers" counts your songs, hours and albums. After a search with a field, it counts only what fits. "Save the list of
albums" there makes a CSV file of the same albums.

### An album

<picture>
  <source media="(prefers-color-scheme: light)" srcset="../.github/assets/album/light.png">
  <img src="../.github/assets/album/dark.png" alt="An album: its cover, its songs with their quality and length, its edition, and the player at the bottom" width="1920">
</picture>

Press a cover to see the songs and the edition of the album. There you can play the songs, get a better copy, correct a
wrong match, or remove the album.

Beside the songs are facts about the edition, the [files that came along](import.md#booklets-logs-and-cue-sheets), links to
other services, and the credits. Press a name to see all songs of that person. "Show all tags" in the "More" menu lists the tags of each song, in the file and in the database, marks the
differences, and names the other versions of the song in your library. In the same menu, "Open in player" starts
[your own player](services.md#your-own-player), and "Show back cover and booklet" shows the
[other pictures](services.md#pictures) of the release.

### Needs attention

This filter lists the suspect songs with their spectrum, the missing songs, the albums under 24-bit, and what you hid
there. The search field works here too. A long list begins with 200 rows, and "Show all" adds the rest.

"It's fine" on a suspect song tells groovedex to treat the song as genuine. [Fake quality](library.md#fake-quality)
explains why a song is suspect.

### Maintenance

Here you can:

- check your library
- find missing songs
- find [duplicate albums](library.md#duplicate-albums), and choose which ones to remove
- get lyrics and [tags](import.md#tags)
- move the [leftover files](library.md#leftover-files) of your library to the trash
- make [backups](library.md#data-and-backups), restore them or download them
- make [the copy for the phone](phone.md)
- compare your library with another folder
- [clear the imported downloads](soulseek.md#clear-the-imported-downloads)
- find covers for the albums that lack one
- see the tags that another program changed in your files, and take them over

The page of an album lets you [correct it by hand](library.md#correct-by-hand). In its "More" menu, "Edit" changes its
tags or those of a song, and "Change cover" shows other covers. The menu with the stars, at the title and at each song,
also has the heart. "Most stars first" sorts the albums.

## Inbox

<picture>
  <source media="(prefers-color-scheme: light)" srcset="../.github/assets/inbox/light.png">
  <img src="../.github/assets/inbox/dark.png" alt="The Inbox section: three albums that are ready to import, each with the buttons Play, Choose a match and Import" width="1920">
</picture>

The Inbox lists the folders, [zips](import.md#zips) and [loose songs](import.md#loose-songs) to import. "Play" lets you hear
a folder or a song first.

- "Import" works like `groovedex import --auto`: it takes sure matches only.
- "Choose a match" is for the other albums. It shows the MusicBrainz releases with their songs. It is the page's form of
  `groovedex import --skipped`, and also lists the albums that imports from other folders skipped. Each release says what
  cost it points, and why it is higher in the list than one with [nearly the same score](commands.md#album-matches). If
  MusicBrainz lacks the album, "Copy the song list" and "Add it to MusicBrainz" help you to add it.
- "Import anyway" takes a folder with [damaged songs](import.md#damaged-songs) as it is.
- "Import by the album tags" is for a folder with [songs of several albums](import.md#songs-of-several-albums-in-one-folder).
- "Import options" has the options of [`groovedex import`](import.md). They count for the next import only.
- "Remove from the list" hides a folder for good, also from the [automatic import](import.md#automatic-import).
- "Delete the files" moves a folder to the trash.
- "Other folders" imports any folder, zip or song by its path, and imports a folder of your sources again.
- "Show again" brings back the downloads that you took off the list. They are at the end of the Inbox.

### The queue

The Inbox shows the queue of imports and downloads, and how far each album of an import is. Imports go first. After a
restart of the page, the queue goes on, and what cannot start then stays there with the reason.

"Stop" lets a task finish the file that it writes. If that takes too long, press "Stop at once".

### Replaced files

The Inbox also holds the [files that left your library](library.md#undo). "Compare" plays the old and the current file
in turn.

## Discover

Before a search, this section shows what is new from your artists, and artists that you may like, with previews. "Save
for later" keeps an artist in a separate list. The tab "Albums you lack" lists what your library lacks [of all its
artists](discover.md#albums-you-lack).

After a search, it shows the albums, EPs, singles and live albums of an artist. You can download the ones that you lack.

[Discover](discover.md) describes where the suggestions come from.

## Playlists

Check a [playlist from Spotify](playlists.md#playlists-from-spotify) here, or make the
[playlists from ListenBrainz](playlists.md#playlists-from-listenbrainz) and the
[smart playlists](playlists.md#smart-playlists). The files that groovedex made are here too.

## Settings

"Save" and "Discard" show once you change something, and count for all three tabs.
Your changes go to `config.toml`. [Configuration](configuration.md) lists the settings. This section also checks slskd, and
names the helper programs that are not installed. "Ask it now" asks your [music server](services.md#music-server) to look for new
files.

## Player

<picture>
  <source media="(prefers-color-scheme: light)" srcset="../.github/assets/lyrics/light.png">
  <img src="../.github/assets/lyrics/dark.png" alt="The lyrics of a song in large type, with the current line highlighted, above the player" width="1920">
</picture>

With the player you can check songs by ear. The space bar plays and pauses.

"Lyrics" shows the words as they are sung, so you hear at once if they are wrong or late. Press a line to go there.
"Translate" shows [a translation](services.md#translated-lyrics) under each line, if you have set a key for it.

## How the page is made

The page has no build step. Its look comes from [Basecoat](https://github.com/hunvreus/basecoat), with
[Lucide](https://lucide.dev) icons and the [Geist](https://github.com/vercel/geist-font) font. The icons are in
`src/groovedex/page/index.html`. The other files are in `src/groovedex/page/vendor`, with the licenses of all three.
