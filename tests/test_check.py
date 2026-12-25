"""What `groovedex check` says of the sound, and the person's word about it."""

import json
import os

import pytest
from beets.library import Item, Library

from groovedex import check, config, spectrum


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "lib"
    db = config.organizer_library_db(root)
    beets = Library(str(db), directory=str(root))
    for number in range(1, 6):
        path = root / f"Art/Alb/{number}.flac"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        beets.add(Item(title=str(number), album="Alb", artist="Art", path=os.fsencode(path)))
    return root, db


def entries(db):
    path = config.verdicts_path(db)
    return json.loads(path.read_text()) if path.exists() else {}


def test_a_stop_keeps_what_was_analyzed(library, monkeypatch):
    root, db = library
    seen = []

    def analyze(self, path):
        if len(seen) == 3:
            raise KeyboardInterrupt
        seen.append(path)
        self.entries[str(path)] = {"stamp": "s", "notes": ["stops at 16 kHz"] if path.name == "1.flac" else [], "ok": False}
        self.changed.add(str(path))
        return self.entries[str(path)]["notes"]
    monkeypatch.setattr(spectrum.Verdicts, "notes", analyze)
    monkeypatch.setattr(check.os, "cpu_count", lambda: 1)  # One after the other.
    with pytest.raises(KeyboardInterrupt):
        check.analyze_new(root, db)
    assert len(entries(db)) == 3
    seen.clear()
    assert check.analyze_new(root, db) == 0 and len(seen) == 2 and len(entries(db)) == 5  # Only the others.


def test_the_word_of_the_person(library, capsys):
    root, db = library
    path = root / "Art/Alb/1.flac"
    config.verdicts_path(db).write_text(json.dumps({str(path): {"stamp": "s", "notes": ["bad"], "ok": False}}))
    assert check.mark_fine(root, db, [path], True) == 0 and entries(db)[str(path)]["ok"] is True
    assert str(path) in capsys.readouterr().out
    check.mark_fine(root, db, [path], True)
    assert "Nothing to change" in capsys.readouterr().out
    check.mark_fine(root, db, [path.relative_to(root)], False)  # As the check writes it.
    assert entries(db)[str(path)]["ok"] is False
    with pytest.raises(ValueError, match="2.flac"):
        check.mark_fine(root, db, [path, root / "Art/Alb/2.flac"], True)
    assert entries(db)[str(path)]["ok"] is False
