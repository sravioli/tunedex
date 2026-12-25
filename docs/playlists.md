# Playlists

## Playlists from Spotify

1. Run `groovedex playlist`. It opens [exportify.net](https://exportify.net) in your browser.
2. Sign in with Spotify and export the playlist (not "Export All").
3. groovedex waits for the CSV in your downloads folder, and continues when the download is complete.

If you exported the CSV before, run `groovedex playlist ~/Downloads/My_Playlist.csv`.

The result is `My Playlist.m3u8` in the library folder. Its paths are relative to that folder, so the playlist works
wherever you copy the library. Namida (v6.0.1 or later) imports it. To change the name or the place of the playlist, use
`--name NAME` or `--output FILE`.

groovedex matches the songs by ISRC code, then by title and artist. It lists those that it matched by a similar title, so
that you can check them. It also warns about those that are not in the library.

### Missing tracks

groovedex writes three files next to the CSV, and deletes them when nothing is missing:

- `My Playlist - missing.txt` has the Spotify links of the missing songs. To get those songs, copy all the links and
  paste them into an empty playlist in the Spotify desktop app.
- `My Playlist - missing.csv` has the same songs with Exportify's columns.
- `My Playlist - missing.m3u8` has one Spotify link per song.

### Update a playlist

When the Spotify playlist changes, run the same command again. groovedex shows the songs that it adds and removes, and
asks before it updates the playlist. If nothing changed, it leaves the file as it is. A second download of the same
playlist (`Jam (1).csv`) updates the same playlist.

- `--yes` updates without asking.
- `--dry-run` only checks. It lists the songs that you lack and those with a similar title, and writes nothing.

### When songs move

After an import, a rematch, a removal, a dedupe or a restore, groovedex changes the paths in every `.m3u8` and `.m3u` file
in the library folder, also in those that you made with another program. Everything else in the file stays. A song that
leaves the library keeps its line, because `groovedex replaced --restore` can put it back there.

### On the page

"Check a playlist from Spotify" in Playlists does the same. Choose the CSV, and the page shows three groups of songs:
those that you lack, those with a similar title, and those that you have. "Play" lets you check them by ear. You can
then download the songs that you lack, or make the playlist.

The page keeps the last playlist, and checks it again each time you open it.

## Smart playlists

`groovedex playlist --smart` makes these playlists in the library folder:

- "Added in the last 30 days"
- "24-bit"
- one playlist for each genre, such as "Genre - Nu Metal"
- one for each broad genre with at least two genres in it, such as "All Metal"
- "Most played" (100 songs), "Never played" and "Not heard for a year", once groovedex knows [your plays](#your-plays)

Each change of the library and each phone copy updates them, until you delete them all. If a playlist of yours has one
of these names, it stays as it is.

### Playlists that follow a search

```sh
groovedex search "year:1990..1999 rating:4.." --save "Best of the nineties"
```

This playlist has the songs that fit the [search](commands.md#search), in its order. New songs that fit join it by
themselves. Delete the file to end that. On the page, search in Library and use "Save as playlist".

If a later version of groovedex no longer understands a search, the playlist stays as it is, and groovedex says so.

## Your plays

```sh
groovedex config listenbrainz_user=NAME
groovedex listens # or "Update plays" in Playlists
```

groovedex reads from [ListenBrainz](https://listenbrainz.org) how often and when you played each song, if your player sends
that. ListenBrainz gets your name there and nothing else. The first time takes some minutes, and if it stops, the next
time goes on from there. After that, `groovedex auto` does so once a day.

A play counts for a song with the same MusicBrainz ID, or with the same artist and title, also from another edition. If
only the name is close, it does not count. Use the numbers in a [search](commands.md#search): `plays:10..`,
`last_played:..-1y`. The suggestions in [Discover](discover.md) start with the artists that you play most.

## A mix

`groovedex playlist --mix 60` makes a playlist of 60 minutes in random order. Each artist has the same chance, however
many songs you have of them. `--rule "genres:jazz"` takes only songs that fit a search, and `--name NAME` gives it another
name. A new mix takes the place of the last one with its name. On the page, use "A mix" in Playlists, or "Shuffle" in
Library to play what is shown in random order.

## Playlists from ListenBrainz

[ListenBrainz](https://listenbrainz.org) makes playlists for you ("Daily Jams", "Weekly Jams", "Weekly Exploration") if
your player sends it what you listen to. It needs some weeks of that first, and does not make each kind every week.

```sh
groovedex config listenbrainz_user=NAME # your name there; groovedex needs no token
groovedex playlist --listenbrainz # or "Playlists from ListenBrainz" in Playlists
```

The playlists contain the songs that you have. groovedex matches them by their MusicBrainz ID, then in the same way as the
songs from Spotify. The songs that you lack are in `NAME - missing.csv`, under "Files made here" on the page. To get
them, run `groovedex download --from FILE` (see [Soulseek](soulseek.md#missing-songs)).

Run the command again when there are new playlists. It replaces its own files, and asks before it replaces a playlist of
yours that has the same name.

These playlists are public at ListenBrainz. Everyone who knows your name there can see them, and what you listen to.

## Playlists of concerts

[setlist.fm](https://www.setlist.fm) knows what was played at many concerts. Get a free key at
<https://www.setlist.fm/settings/api>, then:

```sh
groovedex config setlist_key=-
groovedex playlist --concert LINK # the address of the concert's page there
```

"From a concert" in Playlists does the same. The playlist has the songs that are in your library, in the order of the
concert. A cover can be the version of the first artist. The songs that you lack are in a list, as for ListenBrainz.
