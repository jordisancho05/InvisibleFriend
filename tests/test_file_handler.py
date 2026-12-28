"""Tests for FileHandler: JSON persistence of the assignments."""

import json
import os
import stat
from pathlib import Path
from unittest.mock import patch

import pytest

from invisible_friend.exceptions import InvisibleFriendError
from invisible_friend.utils import file_handler
from invisible_friend.utils.file_handler import REPLACE_ATTEMPTS, FileHandler


def test_save_and_load_preserves_the_data(tmp_path: Path) -> None:
    """Round-trip through disk with no loss."""
    path = tmp_path / "data.json"
    data = {"assignments": {"Alice": "Bob"}, "total_participants": 2}

    FileHandler.save_json(path, data)

    assert FileHandler.load_json(path) == data


def test_save_preserves_accents_and_special_chars(tmp_path: Path) -> None:
    """The JSON is written as readable UTF-8, without escaping non-ASCII."""
    path = tmp_path / "data.json"

    FileHandler.save_json(path, {"assignments": {"Begoña": "Martín"}})

    content = path.read_text(encoding="utf-8")
    assert "Begoña" in content
    assert "Martín" in content
    assert "\\u" not in content


def test_save_creates_intermediate_directories(tmp_path: Path) -> None:
    """No need to create output/ by hand before saving."""
    path = tmp_path / "output" / "nested" / "data.json"

    FileHandler.save_json(path, {"ok": True})

    assert path.exists()


def test_load_missing_file_raises_error(tmp_path: Path) -> None:
    """Reading something that is not there is a project error, not a bare FileNotFoundError."""
    with pytest.raises(InvisibleFriendError, match="not found"):
        FileHandler.load_json(tmp_path / "missing.json")


def test_load_corrupt_json_raises_error(tmp_path: Path) -> None:
    """A malformed JSON is translated into the domain error."""
    path = tmp_path / "broken.json"
    path.write_text("{this is not json", encoding="utf-8")

    with pytest.raises(InvisibleFriendError):
        FileHandler.load_json(path)


def test_save_assignments_wraps_with_the_total(tmp_path: Path) -> None:
    """The assignments file carries the mapping and the participant count."""
    path = tmp_path / "assignments.json"
    assignments = {"Alice": "Bob", "Bob": "Charlie", "Charlie": "Alice"}

    FileHandler.save_assignments(path, assignments)

    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == {"assignments": assignments, "total_participants": 3}


def test_atomic_write_replaces_the_whole_file(tmp_path: Path) -> None:
    """The new text replaces the old one entirely, and no temporary file is left."""
    path = tmp_path / "nested" / "settings.yaml"
    FileHandler.write_text_atomically(path, "old: 1\n")

    FileHandler.write_text_atomically(path, "new: 2\n")

    assert path.read_text(encoding="utf-8") == "new: 2\n"
    assert [p.name for p in path.parent.iterdir()] == ["settings.yaml"]


def test_atomic_write_keeps_unix_line_endings(tmp_path: Path) -> None:
    """The same bytes on every OS, so the file diffs cleanly between machines."""
    path = tmp_path / "file.txt"

    FileHandler.write_text_atomically(path, "a\nb\n")

    assert path.read_bytes() == b"a\nb\n"


@pytest.mark.skipif(os.name == "nt", reason="POSIX file permissions")
def test_whatever_is_written_is_owner_only(tmp_path: Path) -> None:
    """The app password and the draws: no other account of the computer can read them."""
    credentials, draw = tmp_path / ".env", tmp_path / "draw.json"

    FileHandler.write_text_atomically(credentials, "PASSWORD=x\n")
    FileHandler.save_assignments(draw, {"Alice": "Bob", "Bob": "Alice"})

    assert stat.S_IMODE(credentials.stat().st_mode) == 0o600
    assert stat.S_IMODE(draw.stat().st_mode) == 0o600


def test_a_file_held_for_an_instant_is_written_all_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Windows an antivirus reading the file makes the replacement fail for a moment."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    path = tmp_path / "settings.yaml"
    held = [PermissionError(5, "in use")] * (REPLACE_ATTEMPTS - 1)
    real = os.replace

    with patch("os.replace", side_effect=[*held, None]) as replace:
        FileHandler.write_text_atomically(path, "new: 1\n")
    assert replace.call_count == REPLACE_ATTEMPTS

    real(tmp_path / "settings.yaml.tmp", path)
    assert path.read_text(encoding="utf-8") == "new: 1\n"


def test_a_file_held_for_an_instant_is_read_all_the_same(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same antivirus can keep the app from opening its own file."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    path = tmp_path / "draw.json"
    held = [PermissionError(13, "in use")] * (REPLACE_ATTEMPTS - 1)

    with patch.object(Path, "read_text", side_effect=[*held, '{"a": 1}']):
        assert FileHandler.load_json(path) == {"a": 1}

    with (
        patch.object(Path, "read_text", side_effect=PermissionError(13, "in use")),
        pytest.raises(InvisibleFriendError),
    ):
        FileHandler.load_json(path)


def test_a_file_held_for_good_is_an_error_and_keeps_the_old_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It does not insist for ever, and says that nothing was saved."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    path = tmp_path / "settings.yaml"
    path.write_text("old: 1\n", encoding="utf-8")

    with (
        patch("os.replace", side_effect=PermissionError(5, "in use")),
        pytest.raises(InvisibleFriendError),
    ):
        FileHandler.write_text_atomically(path, "new: 1\n")

    assert path.read_text(encoding="utf-8") == "old: 1\n"


def _held(*names: str) -> object:
    """A `Path.unlink` that fails for some files, as when another program has them open."""
    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path.name in names:
            raise PermissionError(13, "in use", str(path))
        unlink(path, missing_ok=missing_ok)

    return patch.object(Path, "unlink", refuse)


def test_a_file_in_use_does_not_save_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Everything that can go goes, and whoever asked is told what is left."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    files = [tmp_path / name for name in ("a.json", "b.json", "c.json")]
    for path in files:
        path.write_text("{}", encoding="utf-8")

    with _held("b.json"):
        left = FileHandler.delete(files)

    assert left == [files[1]]
    assert [path.name for path in tmp_path.iterdir()] == ["b.json"]


def test_a_file_that_is_not_there_counts_as_deleted(tmp_path: Path) -> None:
    """An event that never sent a draw has no draw to delete."""
    assert FileHandler.delete([tmp_path / "missing.json"]) == []


def test_deleting_insists_while_a_file_is_held_for_an_instant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An antivirus having a look is over in no time."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    path = tmp_path / "data.json"
    path.write_text("{}", encoding="utf-8")
    unlink = Path.unlink
    tries: list[Path] = []

    def busy_at_first(path: Path, missing_ok: bool = False) -> None:
        tries.append(path)
        if len(tries) < REPLACE_ATTEMPTS:
            raise PermissionError(13, "in use", str(path))
        unlink(path, missing_ok=missing_ok)

    with patch.object(Path, "unlink", busy_at_first):
        assert FileHandler.delete([path]) == []

    assert not path.exists()
