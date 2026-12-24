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
- To find out first: how beets imports files that are in the library already. A temporary copy may be needed.
- Why not in 001: it changes the music rules, and 001 does not.

### Setup screen on the page

The first start in the browser: library, source folders, slskd, keys, helper programs and automatic
import. Uses the checks of `tunedex setup` and `tunedex config` from 001.

### Desktop window

The page in a window of its own, with an entry in the applications menu. First choice: pywebview, as it
keeps everything in Python. Tauri only if other people need installers and updates.

### Windows and macOS

Only if someone will use it there. Needs a replacement for the systemd timer and journal, the file locks,
the stop signals and the notifications, and a way to ship ffmpeg, flac and fpcalc. The constitution names
Linux as the only platform, so it changes first.

## Fixes to make

Problems found on 2026-12-24, with the fix for each. Nothing here is fixed yet.

### In `slsk` (`config/check/check.py`), not in this repository

- **A video renamed to `.m4a` or `.mka` ends up in `verified`** (confirmed with a sample file). `EXTRA_MIME` lets
  `video/mp4` and `video/x-matroska` through for these two, and nothing looks for a video track after that.
  Fix: read all streams with ffprobe, and quarantine an audio file with a video track. An embedded cover is
  one too, but has `attached_pic` set: that one is fine.
- **An MP3 renamed to `.flac` passes as clean** (confirmed with a sample file). `type_ok` accepts any `audio/*`
  type for any audio extension. The codec is then `mp3`, so the FLAC test and the search for fake lossless
  audio are both left out.
  Fix: quarantine a file whose codec does not fit its extension: `flac` has flac; `mp3` has mp3; `m4a` has aac or
  alac; `aac` has aac; `ogg` has vorbis, opus or flac; `opus` has opus; `ape` has ape; `wv` has wavpack; `wav`, `aif`
  and `aiff` have pcm. `mka` may hold any of them. Try the list on real files first, to refuse no good ones.
- **Fewer fakes are found than in tunedex**: both have the same `cutoff_hz`, but tunedex looks for a drop of 25 dB up
  to 48 kHz, and `slsk` still for 35 dB. Fix: the same limits as `LIMIT` in `src/tunedex/spectrum.py`.
- With these: both sample files as tests in `test.sh`, and the two known limits out of its README.

### In tunedex

- **A video renamed to `.m4a` counts as a song** (confirmed with a sample file, but not with a full import). It is read as
  AAC, and the decoding test of `check` finds nothing. The same must be expected of `.mp4` and `.m4b`, which are in
  `AUDIO_EXTENSIONS`.
  Fix: look for a video track with ffprobe, but not for an embedded cover. The import leaves such a file out and
  says so, and `check` reports the ones in the library.
- **An MP3 renamed to `.flac` needs no fix**: beets cannot read it. To do: a test that holds this, with a full import.
- **Paxsenix, an Apple lyrics server, gives nothing**: its lyrics are in the field `content` now, which
  `response_ttml` does not read. Fix: read it. Part of the lyrics work in stage 0 of 001.
- **LyricsPlus costs time for nothing**: four of its five servers failed (two are switched off, one has a wrong
  certificate, one an error), and the fifth did not answer in 12 seconds. Fix: take the four out, and stop asking any
  server that keeps failing during a run. Part of the lyrics work in stage 0 of 001.

## Smaller ideas

- **One queue for the page and the terminal**: a terminal command only waits for the running task today.
- **Faster work on very large libraries**: songs that arrive separately read the whole library again for
  each folder, and the check of thousands of problems is slow. Measure on a real library first.
- **slskd-api** (a package) instead of our own slskd client: check first that it has the batch downloads we use.
- **A type checker**: try `ty` or mypy once and see what it finds.
- **Before publishing the repository**: a license, no real album covers in `mockups/covers`, no paths of
  this computer in the README, and CI.

## Decided against, for now

- **A rewrite in Rust**: beets is the engine, and it is Python. Little speed to gain.
- **A web framework for the page**: the present server does its job.
- **CI, pre-commit and a coverage limit**: one person and no remote repository. The tests run before each commit.
- **A repository of its own for the download checker**: tunedex and `slsk` share a folder, not code. `slsk` decides
  what is safe to open, inside a container without network. tunedex decides what is good enough for the library, for
  files from any source. Only `cutoff_hz` is in both, about 25 lines. Look at this again if a third program needs
  the checker, or if the copies must change together often.
- **systemd sandboxing**: the import must write to the music drives anyway.
- **Moving data to other XDG folders**: a migration without a use for the person.
