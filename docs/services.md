# Other programs and services

groovedex works without all of these. It asks a service only if you set it in the [settings](configuration.md) or start the
command or button yourself. groovedex never shows a saved key or puts it in a log or backup. The addresses are https only,
except for that of your own music server.

| Service                          | What it gets                                                                   | When                                                                                                            |
| -------------------------------- | ------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------- |
| Music server                     | Your name and key there, and the request to look for new files                 | After each change of the library, if `server` is set                                                            |
| MusicBrainz, Wikidata, Wikimedia | The IDs of your artists, one after another. Your browser gets the pictures     | Only if `artist_pictures` is `yes`, once in 30 days for each artist                                             |
| Cover Art Archive                | The ID of one release. Your browser gets the pictures                          | Only with "Show back cover and booklet"                                                                         |
| AcoustID                         | Your key, and the fingerprint, the length and the MusicBrainz ID of your songs | Only with `groovedex share acoustid` or its button                                                              |
| setlist.fm                       | Your key, and the ID of one concert                                            | Only with `groovedex playlist --concert` or its button                                                          |
| Microsoft Translator             | Your key, and the lyrics of one song                                           | Only with "Translate" in the player                                                                             |
| Bandcamp, Discogs                | The artist and the name of one album, or its link; Discogs also your token     | Only with `groovedex album matches --also`, "Ask Bandcamp too", "Ask Discogs too", or if you import such a link |
| MusicBrainz, with your account   | Your name and token, and the IDs of your albums                                | Only with `groovedex share musicbrainz` or its button                                                           |

[Discover](discover.md#what-these-features-send) lists what the features there send.

## Music server

If a music server reads your library folder, groovedex can tell it to look for new files after each command that changes
the library:

```sh
groovedex config server=subsonic server_url=http://127.0.0.1:4533 server_user=NAME server_key=-
groovedex server # asks it now, and says whether it answers
```

| `server`   | For                           | `server_url`                            | `server_key`                                   |
| ---------- | ----------------------------- | --------------------------------------- | ---------------------------------------------- |
| `subsonic` | Subsonic, Navidrome, Airsonic | `http://` or `https://`                 | Your password, with your name in `server_user` |
| `emby`     | Jellyfin and Emby             | `http://` or `https://`                 | An API key from the settings of the server     |
| `plex`     | Plex                          | `http://` or `https://`                 | Your token                                     |
| `kodi`     | Kodi                          | `http://` only                          | Your password, with your name in `server_user` |
| `mpd`      | MPD                           | A name with a port, as `localhost:6600` | The password, if there is one                  |

If the server is off, your change is done all the same, and the exit code stays 0. groovedex only tells you. On the page,
the server is in Settings, under "Music server".

With `http://`, others in your network can read the key.

## Your own player

"Open in player", in the "More" menu of an album on the page, opens the songs of the album in the player that your
computer has for playlists. To use another one, name its command:

```sh
groovedex config player=vlc
```

You can only set it here, not on the page. groovedex adds the name of a playlist file to the command, and uses no shell.

## Pictures

"Show back cover and booklet", in the same menu, shows what the Cover Art Archive has for the release. groovedex does not
save these pictures.

With `artist_pictures=yes`, Library shows a picture beside the name of each artist. groovedex asks for one artist after
another, so the first time takes about a second or two for each.

## AcoustID

AcoustID recognizes songs by their sound. `groovedex share acoustid`, or "Share" in Maintenance, gives it the fingerprints
of your songs, so that others can recognize theirs. groovedex sends only songs whose MusicBrainz recording is known, and
each one only once. It says how many first, and asks. Your files stay as they are.

Get your key at <https://acoustid.org/api-key>, then:

```sh
groovedex config acoustid_key=-
groovedex share acoustid
```

## Translated lyrics

With a key of Microsoft Translator, the lyrics in the player have the button "Translate". It shows a translation under each
line. groovedex never writes it to a file.

Make a Translator resource in Azure with the region "Global", because keys of other regions do not work here. Then:

```sh
groovedex config translate_to=en translator_key=-
```

## Bandcamp and Discogs

If MusicBrainz does not have an album, Bandcamp or Discogs may have it. Press "Ask Bandcamp too" or "Ask Discogs too" where
you choose a match, or:

```sh
groovedex album matches FOLDER --also bandcamp --also discogs
groovedex import FOLDER --release LINK # the link of the release that fits
```

Discogs needs a token, from <https://www.discogs.com/settings/developers>: `groovedex config discogs_token=-`. From Bandcamp,
groovedex reads only pages at `bandcamp.com`, not those of artists with an address of their own.

Automatic imports use MusicBrainz only. For an album from Bandcamp or Discogs, groovedex cannot find missing songs, get the
tags again, show the booklet or share fingerprints. If MusicBrainz gets the album later, use "Wrong match?" to change it.

## Your collection at MusicBrainz

`groovedex share musicbrainz`, or "Share" in Maintenance, adds the albums of your library to your collection at MusicBrainz:
the first one that you have there for releases. It never takes albums out. Your collection may be public, which you choose
there.

Make a token at <https://musicbrainz.org/account/applications>, then:

```sh
groovedex config musicbrainz_user=NAME musicbrainz_token=-
groovedex share musicbrainz
```

MusicBrainz ends this kind of login in August 2027. Until beets knows the new one, this will stop then.
