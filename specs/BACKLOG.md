# Backlog

Ideas and open questions that are **not** part of a spec in progress. Nothing here is decided or
promised. To start one, run `/speckit-specify` with its text, and remove it from this file.

## Next features

### Merge two editions of an album

Put the standard and the deluxe edition of an album together, with a command (`album merge`) and a
"Merge" button on the page.

- The songs that the larger edition lacks, or has in worse quality, come from the smaller one. The
  smaller one then goes to `.replaced`.
- Only if every song of the smaller edition is on the larger release: same version, length and sound.
  Otherwise both stay, with the reason.
- It changes what counts as a duplicate: today only an album whose songs are all in the other one does.
- Copy first, check, and only then remove, so that a stop halfway loses nothing.
- beets 2.15 moves a file that it imports from its own library, and takes it out of its old album. So the songs need a
  temporary copy, outside the library folder. (Read in its source on 2026-12-24, not tried.)
- Little use so far: of about 200 albums, 3 release groups have more than one album.
- Why not in 001: it changes the music rules, and 001 does not.

### Desktop window

The page in a window of its own, with an entry in the applications menu. First choice: pywebview, as it
keeps everything in Python. Tauri only if other people need installers and updates.

### Windows and macOS

Only if someone will use it there. Needs a replacement for the systemd timer and journal, the file locks,
the stop signals and the notifications, and a way to ship ffmpeg, flac and fpcalc. The constitution names
Linux as the only platform, so it changes first.

## Fixes to make

Problems found on 2026-12-24, with the fix for each.

### In `slsk` (`config/check/check.py`), not in this repository

- **A `.wv` file is always quarantined**: `file` calls WavPack `application/octet-stream`, which `type_ok` refuses.
- **FLAC inside `.mka` is always suspect** (and probably inside `.ogg`): `flac -t` runs on it, and cannot read that container. Fix: only for `.flac`,
  and decode the others with ffmpeg.

## Smaller ideas

- **One queue for the page and the terminal**: a terminal command only waits for the running task today.
- **Faster work on very large libraries**: songs that arrive separately read the whole library again for
  each folder, and the check of thousands of problems is slow. Measure on a real library first.
- **`import --move` to another drive that gets full**: beets leaves a hidden half file (`.NAME.beets`) in the library. The
  song itself stays in the source. A copy, the default, cleans up after itself.
- **A new album while MusicBrainz is off**: the automatic import tries it again only after a day, as one without a match.
- **slskd-api** (a package) instead of our own slskd client: check first that it has the batch downloads we use.
- **A type checker**: try `ty` or mypy once and see what it finds.
- **Before publishing the repository**: a license, no real album covers in `mockups/covers`, no paths of
  this computer in the README, and CI.

## Decided against, for now

- **A rewrite in Rust**: beets is the engine, and it is Python. Little speed to gain.
- **A web framework for the page**: the present server does its job.
- **CI, pre-commit and a coverage limit**: one person and no remote repository. The tests run before each commit.
- **A repository of its own for the download checker**: groovedex and `slsk` share a folder, not code. `slsk` decides
  what is safe to open, inside a container without network. groovedex decides what is good enough for the library, for
  files from any source. Only `cutoff_hz` is in both, about 25 lines. Look at this again if a third program needs
  the checker, or if the copies must change together often.
- **systemd sandboxing**: the import must write to the music drives anyway.
- **Moving data to other XDG folders**: a migration without a use for the person.
