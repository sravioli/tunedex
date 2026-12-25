# Implementation Plan: What the command line can do and the page cannot

**Date**: 2026-12-25 | **Spec**: [spec.md](spec.md)

## Summary

The page already runs each command with `--json`, but drops the `data` of most results. It keeps them now, and draws them with the parts that it has.
The missing actions are existing options that no button passes on.

## Technical Context

Python and plain JavaScript as before. No new dependency. No change to stored data. The record of `playlist --listenbrainz` gets one more field.

## Constitution Check

| Principle | Result |
|---|---|
| I. Music is never lost | Step 1 only reads. In step 2, importing again uses `--force`, which puts replaced files in `.replaced`; deleting source folders uses the trash, as today |
| II. beets is the engine | No change |
| III. One behavior | Every action is a command. `tests/test_same.py` compares both |
| IV. Tests | Each step has its own |
| V. Simple first | Results use `section` and `item`, the list of imports is the one of the automatic import, and the ListenBrainz page is that of the checked playlist |
| VI. Accuracy | A result of a failed or stopped task is not shown as a complete one |

No exceptions.

## Structure

- `ui.py`: `run_commands(found=)` hands over the whole result record, so that each caller decides by its outcome. `Site.results` holds the last ones.
- `playlist.py`, `records.py`: `found` for each ListenBrainz playlist.
- `page.js`: `#library/checked`, `#library/compared`, `#playlists/listenbrainz`; the tab "Automatic imports" becomes "Past imports".

## Order

One commit for each step: the results, the actions, the small fixes. Decisions are in [research.md](research.md), requests and state in [contracts/page.md](contracts/page.md).
