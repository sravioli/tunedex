# Implementation Plan: Phone copy and smart playlists

**Feature Directory**: `specs/005-phone` | **Date**: 2026-12-25 | **Spec**: [spec.md](./spec.md)

## Summary

`groovedex phone` compares the library with the record in the phone folder, lets beets' `convert` plugin make what is missing, and moves each finished file to its name. `--push` does the
same comparison with the record on the phone, through `adb`. `groovedex playlist --smart` writes playlists with the writer that the Spotify playlists use.

## Technical Context

**Language/Version**: Python 3.11+ | **Dependencies**: none new; `ffmpeg` is needed already, `adb` only for `--push` | **Storage**: one record in the phone folder
**Testing**: pytest with `ffmpeg`, and a stand-in for `adb` | **Constraints**: 62 GB, 24 bit up to 192 kHz; exFAT or a USB disk for the folder: no links, coarse times

## Constitution Check

| Principle | Status | Reason |
|---|---|---|
| I. Music Is Never Lost | Pass | The library is read only. In the copy, only files of the record are removed, and only if their song left both the database and the disk. groovedex keeps the replaced files of the library, so the copy is never the last one by its doing |
| II. beets Is the Engine | Pass | `convert` encodes and writes the tags. Copying a file needs no engine |
| III. One Behavior for the CLI and the Page | Pass | The page runs the commands |
| IV. Tests | Pass | Tests first; a made-up library, no phone |
| V. Simple First | Pass | One new module. No daemon, no profile for each device |
| VI. Accuracy First | Pass | Nothing is upscaled or encoded twice |

## Research

1. **How `convert` is used.** *Decision*: groovedex decides for each song whether it is copied or encoded. It copies files itself. For the others: `beet convert --force` for up to 50 songs at a time, chosen by
   ID, into `.tunedex-new` in the phone folder, which is emptied before each time, with `$id` as the name of the file. Then groovedex moves each one to its name. *Why*: `convert` alone writes straight to the final
   name, passes over a file that is there, whatever its quality, compares only the names of formats (24 bit FLAC would stay as it is for `flac-16`), ends with code 0 after a failure, and removes nothing.
   With the ID as the name, it is clear which file is which. Same folder, so moving is one step. *Else*: calling `ffmpeg` alone: then the tags of each format are ours to write.
2. **Quality.** `opus-N`: `libopus -b:a Nk`. `mp3-320`: `libmp3lame -b:a 320k`. `flac-16`: 16 bit with dither, 44.1 kHz for multiples of 11025 Hz, else 48 kHz, and never more than the song has; songs within that
   already are copied. `original`: all are copied. Lossy songs are always copied. Tested with a 24 bit, 192 kHz song: 233.7 MB became 8.2 MB in Opus 160, with the same lyrics and loudness values.
   `convert` writes the tags of the database. Lyrics may be newer in the file, so groovedex takes them from there.
3. **Covers.** *Decision*: groovedex puts them in after `convert`: at most 1000 pixels, JPEG, with Pillow as for the page. *Why*: the covers of a library may be only inside the FLAC files, and `convert` takes only cover files. They are up to
   3000 pixels and 8 MB, and a song in Opus 96 has 3 MB.
4. **What has changed.** *Decision*: time and size of the library's file. *Known limit*: new lyrics alone make the song again. It costs a second, and the audio does not get worse, as it comes from the FLAC.
5. **Smart playlists.** *Decision*: our own writer, with beets' queries, not the `smartplaylist` plugin. *Why*: a song has several genres, and the plugin makes one playlist per value only of fields with one. We have
   a writer for M3U8, and the rule "only files with our line are replaced". The plan of 2026-12-24 named the plugin; the result is the same.
6. **On and off.** *Decision*: no setting. They are kept current as long as one is there. Deleting them turns it off.
7. **`adb`.** *Decision*: `Music/tunedex` in the shared storage; the record goes there too. The files there are listed first: only then is it known that there is no record, or that a name is taken. `push` to a name with `.part`, then `mv`. Names are quoted for the shell of the phone. *Known limit*: tried without a phone only.

## Structure

```text
src/groovedex/phone.py         # The copy and `--push`
src/groovedex/playlist.py      # Smart playlists; the entries of a playlist for the phone
src/groovedex/config.py        # Two settings, the beets settings for `convert`
src/groovedex/cli.py, records.py, importer.py, ui.py, page/page.js
tests/test_phone.py, test_groovedex.py, test_page.py, test_accessibility.py, test_same.py, test_cli.py
```

## Design

**`phone.run(library, library_db, sources, dry_run, push, yes)`**
1. Check: the folder is set and allowed (`config`'s rules, with the library of this run), it is there, and `Mount.at` is still a mount, the drive of the library is there (`check.need_drive`), the library has songs,
   `ffmpeg` is there; with `--push` also `adb`, one phone, and someone who can answer. Take the lock `<library>.phone.lock`.
2. `plan()`: the songs of the library (ID, path, format, bits, rate, seconds) against the record. Songs outside the library folder are left out. Gives what to make, what to remove, and the size. A name that is taken by a file which is not in the record: that song
   is a problem, and the file stays.
3. Not enough room: end. `--dry-run`: say it and end.
4. Remove what left, so that there is room, and the folders that are empty then. Write the record.
5. 50 at a time: write their names into the record with an empty stamp, and the present file as `old` if its name differs. Copy, or `beet convert`. For each file that came: check that it can be read and is as long as the song (within 2 seconds), cover and lyrics if it was encoded, `fsync`,
   `os.replace`, then its stamp into the record. Then remove `old`. A song without a file is a problem, and its entry is again the one from before.
   `N of M songs` goes to the output as in the other long tasks, so the page shows a bar.
6. Smart playlists current, then all playlists of the library folder with the paths of the copy. A playlist of the person there under such a name stays.
7. `finally`: remove `.tunedex-new`.

**`playlist.smart(library, library_db)`**, `refresh_smart()` if one is there, called at the end of an import that added something, and by `phone`.

**`phone.push()`**: `adb devices` must give one device in the state `device`; list the files there, and read the record if there is one; an error of `adb` ends it. What is new or changed goes, what is not in ours is deleted, if the
record there names it; a name that is taken by a file which is not in it is a problem. Ask; delete; for each 50 files write their names into the record there, push them, and write the record again.

**Page.** Settings: "Phone folder" and "Phone quality" with the names in words. Library, under Maintenance: "Copy for the phone" with "Preview" and "Send to the phone". Playlists: "Smart playlists".
