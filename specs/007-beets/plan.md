# Implementation Plan: What beets has and groovedex does not show

**Date**: 2026-12-25 | **Spec**: [spec.md](spec.md) | **Decisions**: [research.md](research.md)

## Summary

Most of it is there already: beets stores the fields, reads the queries, lists the covers and gives the reasons for a match. The work is one place for our fields, a few small modules around beets, and the page.
Nine steps, one for each story. Each ends with passing tests, a README that is right, and a groovedex that can be used; the work can stop after any of them.

## Technical Context

**Language/Version**: Python 3.11+, plain JavaScript | **Storage**: beets database (new fields), two records beside it ([data-model.md](data-model.md)) | **Testing**: pytest, no network
**Dependencies**: none new in steps 1 to 8. In step 9 `beetcamp` (GPL-2.0) and `python3-discogs-client` (BSD): the person said yes on 2026-12-25
**Performance**: a search within 1 s on 10,000 songs; `/api/state` at most 10% slower than today | **Constraints**: one request a second for MusicBrainz; the page only from this computer
**Scale**: 719 songs, 58 albums and 11 artists today; about 40 new things for the person

## Constitution Check

| Principle | Before | After the design |
|---|---|---|
| I. Music is never lost | Pass | Pass. Old covers and extras go to `.replaced`; leftovers only to the trash, after asking; zips are read only; `edited` keeps the earlier value; new records are in the backup, and an older database is read as it is |
| II. beets is the engine | Pass | Pass. Queries, covers, tags, moves and servers go through beets. `keep_extras` and `fields.TYPES` are plugins and code around it. Own code instead of a plugin has its reason in research 6, 10, 16 and 17 |
| III. One behavior | Pass | Pass. Every change is a command. `player` is not set from the page |
| IV. Tests | Pass | Pass. Each step names its tests; `test_same.py` gets each new action |
| V. Simple first | At risk: about 40 things at once | Pass, with the order below: each step is used before the next starts. Dropped in the design: beets-filetote, fanart.tv, singletons, a record of rules, a second server |
| VI. Accuracy first | At risk: Bandcamp, folder names, plays | Pass. Folder facts only order near scores that a person looks at; Bandcamp and Discogs only by the choice of a person; plays only for sure matches; a translation is never written |

No exceptions.

## Structure

```text
src/groovedex/                    (step)
  follow.py       # new: after files moved: verdicts, sums, playlists                    (1)
  fields.py       # new: names and types of our fields, open_library, split of values    (before 1)
  facts.py        # new: credits, links, versions, stats for page and commands           (2)
  query.py        # new: check a search, run it (before 1); rules, broad genres, mix     (4)
  edit.py         # new: edit, take back, set again, marks                               (5)
  covers.py       # new: list and set                                                    (5)
  listens.py      # new: plays                                                           (6)
  care.py         # new: leftovers, sums                                                 (7)
  unpack.py       # new: zips                                                            (8)
  others.py       # new: server, player, AcoustID, collection, setlist.fm, translation   (9)
  playlist.py, matches.py, albums.py, dedupe.py, replaced.py, importer.py, inbox.py, scan.py, check.py, phone.py,
  discover.py, discography.py, backup.py, auto.py, strays.py, config.py, cli.py, records.py, ui.py, page/
src/beetsplug/
  more_tags.py        # country of the artist                                            (2)
  quality_upgrade.py  # hands marks and edits to the better file, also with --force      (5)
  keep_extras.py      # new                                                              (8)
tests/                # one file for each new module, and those that exist
```

**Structure Decision**: as now: flat modules, one for each job, that `cli.py` and `ui.py` call.

## Steps

**Before 1. The base.** `fields.py`, and in `query.py` the check of a search and its songs: stories 2, 4, 5, 6 and 8 stand on them; 1 and 3 do not. Nothing to see yet. Size S.

**1. Playlists follow the songs.** `follow.moved(library, library_db, {old: new})` does what `rematch` does itself today for the verdicts, and changes lines in the playlists; it ends with `playlist.refresh`.
Called by `album rematch`, `album remove`, `dedupe`, `replaced --restore` and the import (upgrade: the path of the superseded song and of the new one). Remove the fault from `BUGS.md`. Size S to M.
Tests: each command with a smart, a Spotify and a foreign playlist; a stop in the middle.

**2. See what groovedex knows.** `more_tags` (country), `importsource` and `store_source` in `make_config` (never `suggest_removal`), `facts.py`, `GET /api/album`, credits, links, tags, marks for kinds of albums, numbers, `search` with CSV, a press on a name as `producers:"..."`. Size M.
Tests: fields without plugins, several names in one field, an album without any fact.

**3. Matches.** `describe` gives `reasons`; words on the page; `--song-list`; order by facts and preferences in `matches.find` after beets has scored. Size M.
Tests: each reason has words; imports give the same scores as before.

**4. Search and rules.** The search field of the page, `search --save`, rule line in `playlist.smart`, `phone_rule`, mix and shuffle, broad genres. Size M.
Tests: the list of research 4, a rule that fits nothing, a rule that is wrong, the time on 10,000 songs.

**5. By hand.** `edit.py` with `follow`; `albums.update_tags` and `rematch` set the edits again, also in `--dry-run`; `quality_upgrade` hands them on, and the record of `.replaced` keeps them for a restore; `covers.py`, with the old cover in `.replaced` and back; `tags --from-files` (`beet update` for songs whose file is there, under the lock, after `need_drive`). Size L.
Tests: an edit after tags, rematch and upgrade; a taken place; a stop between new tags and edits; the old cover in `.replaced`.

**6. Plays.** `listens.py`, fields after each import, three smart playlists, order of artists for the suggestions of `discover.py`. `groovedex auto` reads them once a day, if the person did it once. Size M.
Tests: recorded answers, a stop halfway, another user, a song imported later.

**7. Care.** Two warnings in `check`, `--clean`, damaged folders in `importer` and Inbox. Size M.
Tests: a cut MP3 and FLAC, new lyrics and a cover change no sum, an upgrade is no foreign change.

**8. More to import.** `keep_extras` with `replaced.remove` and `restore`; `unpack.py`; loose songs; `--by-tags`. First try research 18. Size L.
Tests: a disk without reflinks, a zip with `../`, one too large, the source is the same after the import.

**9. Others.** In this order, each a commit: server, player, back covers and pictures, albums you lack, AcoustID, concert, translation, Bandcamp and Discogs, collection. Size L.
Tests: a stand-in for each service, also one that does not answer; no secret in the log, the page or the command line.

## Risks

| Risk | Answer |
|---|---|
| `Item._types` and `fetchart.sources` are internal to beets | beets is pinned; a test for each, which fails with the name of what changed |
| `/api/state` grows | Details only in `/api/album`; measure on 10,000 made-up songs in step 2 |
| A tag, a mark or a play changes which songs fit a rule | `playlist.refresh` at the end of each such command, not only after moves |
| An edit moves files, and a stop comes between | beets moves each song and stores it; `follow` runs in `finally`; the next `edit` or `check` finishes |
| `page.js` has 136 KB already | New pages use the parts that are there. Splitting the file is a change of its own |
| Emby, Jellyfin, Plex, Kodi, setlist.fm, Discogs cannot be tried here | Stand-ins in tests, and "not tried" in the README until someone has |

## Decided by the person on 2026-12-25

- **All five music servers**, though none is used here. So they are tried with stand-ins only, and the README says so.
- **The GPL-2.0 package** (`beetcamp`) is fine. If groovedex is published one day, its license has to fit that, or Bandcamp becomes an extra to install.
- **All nine steps.**
- **No MusicBrainz password.** The collection uses a token that the person makes at MusicBrainz, and only if it is set (research 21). MusicBrainz ends this kind of login in August 2027:
  the collection comes last, and goes if beets has no other login by then.
