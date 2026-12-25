"""`groovedex setup`: ask for what groovedex needs, check it, and save it once, at the end."""

from __future__ import annotations

import shutil
from pathlib import Path

from . import ask, auto, config, soulseek
from .config import CHOICES, SETTINGS, Failed

# Programs of which one is enough, their name, and what does not work without them.
HELPERS = (
    (("ffmpeg",), "ffmpeg", "groovedex cannot import (it measures the loudness), nor find fake quality"),
    (("flac",), "flac", "`groovedex check` reads FLAC files with ffmpeg, which finds less damage"),
    (("fpcalc",), "fpcalc (Chromaprint)", "songs are not compared by their sound"),
    (("magick", "convert"), "ImageMagick", "nothing is lost, large covers are made smaller with Pillow, which groovedex has"),
)
PATIENCE = 10  # Seconds that slskd has to answer.


def missing_programs() -> list[tuple[str, str]]:
    """The helper programs that are not installed, each with what does not work without it."""
    return [(name, without) for programs, name, without in HELPERS if not any(map(shutil.which, programs))]


def slskd_problem(url: str, key: str) -> str:
    """Why slskd does not work with these. "" if it does."""
    try:
        soulseek.connect(url, key).transfers(timeout=PATIENCE)
    except soulseek.SlskdError as exc:
        return str(exc)
    except (AttributeError, KeyError, TypeError):  # Another program, that also speaks JSON.
        return f"what answers at {url} is not slskd"
    return ""


def questions() -> tuple[dict, bool]:
    """The settings to change, and whether the automatic import must be on."""
    now, given = config.read_settings(), {}

    def known(name: str) -> str:
        return now[name] if isinstance(now.get(name), str) else ""

    def fits(**values) -> bool:
        """Whether `groovedex config` takes them too. If not, the question comes again."""
        try:
            config.checked(given | values, now)
        except Failed:
            raise
        except ValueError as exc:
            print(f"  {exc}")
            return False
        return True

    print("Enter keeps what is in [brackets], - removes it. Ctrl+C ends this, and changes nothing.\n")
    # Without the sources of now: they may change too.
    while not fits(library=(library := ask.text("Library folder", known("library"))), source=[]):
        pass
    if library != known("library"):
        given["library"] = library
        if not Path(library).expanduser().exists():
            print("  It is not there yet: the first import makes it.")

    before = [folder for folder in config.listed(now.get("source")) if isinstance(folder, str) and folder]
    shown = ", ".join(before)
    while True:
        first = ask.text("Source folder, where new music arrives", shown)
        sources = before if first == shown else [first] if first else []
        if fits(source=sources):
            break
    while sources and sources is not before and (more := ask.text("Another source folder (Enter: no more)")):
        if fits(source=[*sources, more]):
            sources.append(more)
    if sources != before:
        given["source"] = sources

    key, url = known("slskd_key"), known("slskd_url") or soulseek.DEFAULT_URL
    while key := ask.text("slskd API key, to download from Soulseek", key, secret=True):
        while not fits(slskd_url=(typed := ask.text("slskd address", url) or soulseek.DEFAULT_URL)):
            pass
        url = typed
        problem = slskd_problem(url, key)
        print(f"  {problem or 'slskd answers.'}")
        if not problem or not ask.yes("Try again?", default=True):
            break
    if key != known("slskd_key"):
        given["slskd_key"] = key
    if key and url != (known("slskd_url") or soulseek.DEFAULT_URL):
        given["slskd_url"] = url
    if (token := ask.text("Genius access token, one more source of lyrics", known("genius_token"), secret=True)) != known("genius_token"):
        given["genius_token"] = token

    for name, choices in CHOICES.items():  # Only if it stops the other commands.
        if now.get(name) and now[name] not in choices:
            while not fits(**{name: (value := ask.text(f"`{name}` cannot be {now[name]!r}, but {', '.join(choices)} or nothing"))}):
                pass
            given[name] = value
    for name in SETTINGS:
        if name not in given and not config.readable(name, now.get(name)):
            print(f"`{name}` had a value that groovedex cannot use.")
            given[name] = before if name == "source" else ""

    print()
    for name, without in missing_programs():
        print(f"{name} is not installed: {without}.")
    if not sources:
        return given, False
    if not shutil.which("systemctl"):
        print("The automatic import needs systemd, which is not here.")
        return given, False
    return given, ask.yes("Import by itself what arrives in the source folders?", default=auto.is_on())


def run() -> int:
    ask.need("use `groovedex config NAME=VALUE`")
    try:
        given, automatic = questions()
    except EOFError:
        raise ask.Declined("\nNothing was changed.") from None
    except KeyboardInterrupt:
        print("\nNothing was changed.")
        raise
    if given:
        config.change_settings(given)
    print(f"\nSaved in {config.CONFIG_PATH}." if given else "\nThe settings stay as they are.")
    if automatic != auto.is_on():
        try:
            auto.switch(automatic)
        except (OSError, ValueError) as exc:
            raise Failed(f"the settings are saved, but not the automatic import: {exc}") from exc
        print(f"Automatic import is {'on' if automatic else 'off'}.")
    print("Next: `groovedex import FOLDER`, or `groovedex` for the page.")
    return 0
