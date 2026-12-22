"""File handler for saving and loading data."""

import json
import os
from pathlib import Path
from typing import Any

from invisible_friend.exceptions import InvisibleFriendError
from invisible_friend.paths import restrict_to_owner
from invisible_friend.utils.logger import get_logger

logger = get_logger(__name__)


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
            InvisibleFriendError: If loading fails
        """
        try:
            if not path.exists():
                raise InvisibleFriendError(f"File not found: {path}")

            with open(path, encoding="utf-8") as f:
                data: dict[str, Any] = json.load(f)
            logger.info("Data loaded from %s", path)
            return data
        except json.JSONDecodeError as e:
            logger.error("Error parsing JSON %s: %s", path, e)
            raise InvisibleFriendError(f"Error loading JSON: {e}") from e
        except Exception as e:
            logger.error("Error loading file %s: %s", path, e)
            raise InvisibleFriendError(f"Error loading file: {e}") from e

    @staticmethod
    def write_text_atomically(path: Path, text: str, private: bool = False) -> None:
        """
        Write text so that a crash never leaves the file half-written.

        The text goes to a sibling temporary file, which then replaces the target in
        one step: the settings and the credentials are either the old version or the
        new one, never a truncated mix.

        Args:
            path: File path
            text: Full new content (UTF-8, LF line endings)
            private: Restrict the file to its owner (used for the .env)

        Raises:
            InvisibleFriendError: If the file cannot be written
        """
        temporary = path.with_name(f"{path.name}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            mode = 0o600 if private else 0o644
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
            with open(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            if private:
                # O_CREAT's mode does not apply to a leftover temporary file.
                restrict_to_owner(temporary)
            os.replace(temporary, path)
        except OSError as e:
            logger.error("Error writing file %s: %s", path, e)
            raise InvisibleFriendError(f"Error writing {path.name}: {e}") from e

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
