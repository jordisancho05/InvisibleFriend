"""File handler for saving and loading data."""

import json
import os
import time
from collections.abc import Callable, Iterable
from functools import partial
from pathlib import Path
from typing import Any, TypeVar

from invisible_friend.exceptions import InvisibleFriendError
from invisible_friend.paths import restrict_to_owner
from invisible_friend.utils.logger import get_logger

logger = get_logger(__name__)

Result = TypeVar("Result")

# On Windows a file that another program has open (an antivirus, a backup) cannot be
# replaced, nor sometimes read. It lasts an instant, so it is worth a few more tries.
REPLACE_ATTEMPTS = 5
REPLACE_WAIT = 0.05  # seconds between tries


class FileHandler:
    """Handles reading and writing data to files."""

    @staticmethod
    def save_json(path: Path, data: dict[str, Any]) -> None:
        """
        Save data as JSON, in one step: a crash never leaves half a record.

        Args:
            path: File path
            data: Data to save

        Raises:
            InvisibleFriendError: If saving fails
        """
        try:
            text = json.dumps(data, indent=2, ensure_ascii=False)
            FileHandler.write_text_atomically(path, text + "\n")
            logger.info("Data saved to %s", path)
        except Exception as e:
            logger.error("Error saving file %s: %s", path, e)
            raise InvisibleFriendError(f"Error saving JSON: {e}") from e

    @staticmethod
    def load_json(path: Path) -> dict[str, Any]:
        """
        Load data from JSON.

        Args:
            path: File path

        Returns:
            Loaded data

        Raises:
            InvisibleFriendError: If loading fails; its cause is a ValueError when the
                file was read but what it holds is not JSON
        """
        try:
            text = FileHandler._insist(lambda: path.read_text(encoding="utf-8"))
            data: dict[str, Any] = json.loads(text)
            logger.info("Data loaded from %s", path)
            return data
        except json.JSONDecodeError as e:
            logger.error("Error parsing JSON %s: %s", path, e)
            raise InvisibleFriendError(f"Error loading JSON: {e}") from e
        except FileNotFoundError as e:
            logger.error("File not found: %s", path)
            raise InvisibleFriendError(f"File not found: {path}") from e
        except Exception as e:
            logger.error("Error loading file %s: %s", path, e)
            raise InvisibleFriendError(f"Error loading file: {e}") from e

    @staticmethod
    def write_text_atomically(path: Path, text: str) -> None:
        """
        Write text so that a crash never leaves the file half-written.

        The text goes to a sibling temporary file, which then replaces the target in
        one step: the settings and the credentials are either the old version or the
        new one, never a truncated mix.

        Only its owner can read the file: everything the app writes is personal
        (addresses, the app password, who gives to whom).

        Args:
            path: File path
            text: Full new content (UTF-8, LF line endings)

        Raises:
            InvisibleFriendError: If the file cannot be written
        """
        temporary = path.with_name(f"{path.name}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with open(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            # O_CREAT's mode does not apply to a leftover temporary file.
            restrict_to_owner(temporary)
            FileHandler._insist(lambda: os.replace(temporary, path))
        except OSError as e:
            logger.error("Error writing file %s: %s", path, e)
            raise InvisibleFriendError(f"Error writing {path.name}: {e}") from e

    @staticmethod
    def delete(paths: Iterable[Path]) -> list[Path]:
        """
        Delete files one by one: one that cannot go does not save the rest.

        Args:
            paths: The files; one that is not there any more counts as deleted

        Returns:
            Those that are still there, because another program is using them
        """
        left = []
        for path in paths:
            try:
                FileHandler._insist(partial(path.unlink, missing_ok=True))
            except OSError as e:
                logger.warning("Could not delete %s: %s", path, e)
                left.append(path)
        return left

    @staticmethod
    def _insist(action: Callable[[], Result]) -> Result:
        """Do something with a file, trying again while another program holds it."""
        for _ in range(REPLACE_ATTEMPTS - 1):
            try:
                return action()
            except PermissionError:
                time.sleep(REPLACE_WAIT)
        return action()

    @staticmethod
    def save_assignments(path: Path, assignments: dict[str, str]) -> None:
        """
        Save assignments as human-readable JSON.

        Args:
            path: File path
            assignments: Assignments dict {giver: receiver}
        """
        data = {"assignments": assignments, "total_participants": len(assignments)}
        FileHandler.save_json(path, data)
