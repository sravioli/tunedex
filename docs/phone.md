# The copy for the phone

`groovedex phone` keeps a smaller copy of the library in a folder, and can send it to the phone.

## Make the copy

Create the folder first. groovedex does not create it, so that it does not mistake an unplugged disk for an empty one.

```sh
groovedex config phone=~/phone-music phone_quality=opus-160
groovedex phone --dry-run    # how many songs, and about how large
groovedex phone              # again after an import: makes only new or changed songs
```

## Choose the quality

| `phone_quality`                                                         | An hour of music  | Notes                                                   |
| ----------------------------------------------------------------------- | ----------------- | ------------------------------------------------------- |
| `opus-96`, `opus-128`, `opus-160` (the default), `opus-192`, `opus-256` | 43 to 115 MB      | Small, and very good from 128 on                        |
| `mp3-320`                                                               | 144 MB            | For players that do not know Opus                       |
| `flac-16`                                                               | about 400 MB      | CD quality. 24-bit songs get 16 bits and at most 48 kHz |
| `original`                                                              | as in the library | The files as they are                                   |

## What the copy contains

- The songs keep their folders, tags, lyrics and loudness values. The covers get at most 1000 pixels.
- groovedex copies lossy songs as they are, and never encodes them twice.
- The playlists of the library folder are in the copy too, with the names that the songs have there.
- Songs that left the library leave the copy too.
- With `phone_rule`, only songs that fit that [search](commands.md#search) are in the copy, for example
  `groovedex config phone_rule=rating:3..`. If the search is wrong or no song fits, the copy stays as it is.
- Files that groovedex did not put there stay, and groovedex never replaces them.

## Send it to the phone

Syncthing or an SD card can take the copy to the phone. To send it by USB, into `Music/tunedex`, run:

```sh
groovedex phone --push
```

This needs `adb` (package `android-tools` or `adb`), and "USB debugging" in the developer options of the phone. groovedex
says what it would change, and asks first.
