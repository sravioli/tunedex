"""The commands of version 0.4.0 that have another form now (specs/001-cli-engine/contracts/commands.md)."""

from __future__ import annotations

from pathlib import Path

# The options that each command had. "=": it takes a value.
_IMPORT = "dry-run force fingerprint partial move no-lyrics no-check lyrics-jobs="
OPTIONS = {
    "import": f"{_IMPORT} auto notify as-is also= only= release=", "retry": f"{_IMPORT} list", "check": "fast",
    "missing": "live no-fingerprint keep= output=", "download": "suspects only=", "discography": "download=", "better": "",
    "repair": "album=", "dedupe": "dry-run force yes no-fingerprint keep= prefer=", "remove": "yes", "rematch": "release= lyrics-jobs=",
    "replaced": "yes restore= delete=", "backup": "output= restore=", "lyrics": "force lyrics-jobs=", "hi-res": "open all",
    "playlist": "yes output= name=", "diff": "", "ui": "no-browser source= old= port=",
}
NAMES = {"retry": ["import", "--skipped"], "missing": ["download", "--list"], "repair": ["download", "--repair"],
         "better": ["album", "better"], "remove": ["album", "remove"], "rematch": ["album", "rematch"]}
RENAMED = {"--lyrics-jobs": "--jobs", "--album": "--only"}
# What comes before the library: an album, a source and so on.
BEFORE = {"import": 1, "discography": 1, "better": 1, "remove": 1, "rematch": 1, "playlist": 1, "download": 1}


def new_form(words: list[str], known: dict[str, dict[str, bool]]) -> list[str] | None:
    """The present form of an old command, with the values that the person typed. None if it is not an old one.
    `known`: the options of each present command, and whether they take a value."""
    name, *rest = words or [""]
    if name not in OPTIONS:
        return None
    old = {f"--{option.rstrip('=')}": option.endswith("=") for option in OPTIONS[name].split()}
    now = known.get(name, {})
    changed, options, places = name in NAMES, [], []
    while rest:
        word = rest.pop(0)
        if word == "--":
            places += rest
            break
        if not word.startswith("-") or word == "-":
            places.append(word)
            continue
        if word.startswith("--"):
            option, _, value = word.partition("=")
            given = "=" in word
            if option not in now and option not in old:
                whole = [one for one in old if one.startswith(option)]  # Names could be cut off.
                if len(whole) == 1:
                    option, changed = whole[0], True
                elif name in known:
                    return None
            takes = now.get(option, old.get(option, False))
            changed |= option in RENAMED
            option = RENAMED.get(option, option)
        elif name == "playlist" and word.startswith("-n") and not set(word[1:]) <= {"n", "y"} or word == "-n" and name == "playlist" and _is_name(rest):
            option, value, given, takes, changed = "--name", word[2:], len(word) > 2, True, True
        else:  # Several may be in one word; the rest of it, or the next one, is the value of the last.
            at = next((i for i, letter in enumerate(word) if i and (letter == "o" or now.get(f"-{letter}"))), 0)
            option, value, given, takes = (word[:at + 1], word[at + 1:], at + 1 < len(word), True) if at else (word, "", False, False)
        if takes and not given and rest:
            value, given = rest.pop(0), True
        options.append((option, value if takes and given else None))
    library = None
    if name == "diff" and len(places) == 2:
        library = places.pop(0)
    elif len(places) > BEFORE.get(name, name == "diff"):
        library = places.pop(BEFORE.get(name, 0))
    elif name in ("playlist", "download") and places and (Path(places[0]).expanduser().is_dir() or ("--suspects", None) in options):
        library = places.pop()
    if name == "download" and places:
        if ("--suspects", None) not in options:
            options.insert(0, ("--from", places[0]))
        places, changed = [], True
    if not changed and library is None:
        return None
    if library is not None:
        options.append(("--library", library))
    typed = [part for option, value in options for part in (
        [option] if value is None else [f"{option}={value}"] if value.startswith("-") and option.startswith("--") else [option, value])]
    first = [] if any(place.startswith("-") for place in places) else places
    return [*NAMES.get(name, [name]), *first, *typed, *(["--", *places] if places and not first else [])]


def _is_name(rest: list[str]) -> bool:
    """`playlist -n` had a name after it. Now it is --dry-run, and what follows can be the CSV."""
    return bool(rest) and not rest[0].startswith("-") and not rest[0].lower().endswith(".csv") and not Path(rest[0]).expanduser().is_file()
