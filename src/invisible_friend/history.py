"""Dated archive of every draw that was really sent.

One JSON file per draw, named after the moment it was made down to the second
(``2026-12-20_18-42-07.json``), in the app's data folder. Besides who gives to
whom, a record keeps how each person's email went (address, delivered or not,
when) and the gift details and language it was written with, so a resend can
reproduce the original email. ``prune()`` removes the records older than a
year; the command line and the window call it on start-up. Only files whose
name this module would write are ever read, rewritten or deleted.
"""

import re
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from invisible_friend.exceptions import InvisibleFriendError, ValidationError
from invisible_friend.models import GiftDetails
from invisible_friend.utils.file_handler import FileHandler
from invisible_friend.utils.logger import get_logger

logger = get_logger(__name__)

TIMESTAMP_FORMAT = "%Y-%m-%d_%H-%M-%S"
# The timestamp, plus a "-2", "-3"... suffix for draws archived in the same second.
_RECORD_NAME = re.compile(r"(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})(?:-\d+)?\.json")


@dataclass(frozen=True)
class Delivery:
    """How one participant's email went."""

    email: str
    delivered: bool
    when: datetime


@dataclass(frozen=True)
class DrawRecord:
    """One archived draw."""

    path: Path
    created: datetime
    assignments: dict[str, str]
    language: str
    sent: int
    failed: int
    deliveries: dict[str, Delivery] = field(default_factory=dict)
    gift: GiftDetails | None = None

    def undelivered(self) -> list[str]:
        """The givers whose email is not known to have gone out, alphabetically."""
        return sorted(
            (
                name
                for name in self.assignments
                if name not in self.deliveries or not self.deliveries[name].delivered
            ),
            key=str.casefold,
        )


def prune_all(root: Path, clock: Callable[[], datetime] = datetime.now) -> list[Path]:
    """Forget the draws older than a year in every event's history folder under `root`."""
    removed = DrawHistory(root, clock).prune()
    if root.is_dir():
        for folder in sorted(path for path in root.iterdir() if path.is_dir()):
            removed += DrawHistory(folder, clock).prune()
    return removed


def one_year_before(moment: datetime) -> datetime:
    """The same date and time one calendar year earlier (29 February becomes the 28th)."""
    try:
        return moment.replace(year=moment.year - 1)
    except ValueError:
        return moment.replace(year=moment.year - 1, day=28)


class DrawHistory:
    """Archives the draws that went out and forgets them after a year."""

    def __init__(self, directory: Path, clock: Callable[[], datetime] = datetime.now) -> None:
        """
        Initialize the history.

        Args:
            directory: Folder holding the records (created on the first archive)
            clock: Returns the current local time; replaceable in tests
        """
        self.directory = directory
        self._clock = clock

    def archive(
        self,
        assignments: Mapping[str, str],
        *,
        language: str,
        sent: int = 0,
        failed: int = 0,
        deliveries: Mapping[str, Delivery] | None = None,
        gift: GiftDetails | None = None,
    ) -> DrawRecord:
        """
        Record a draw that is being sent.

        A delivery archives its draw before the first email and then reports each
        person through `update_deliveries`, so whatever interrupts it, the emails
        that did go out are never left without a record of their draw.

        Args:
            assignments: Giver name -> receiver name
            sent: Emails the server accepted so far
            failed: Emails that could not be sent so far
            language: Language the emails were written in
            deliveries: How each giver's email went
            gift: The gift details the emails carried

        Returns:
            The record; an earlier one is never overwritten
        """
        moment = self._clock().replace(microsecond=0)
        stem = moment.strftime(TIMESTAMP_FORMAT)
        path = self.directory / f"{stem}.json"
        suffix = 2
        while path.exists():
            path = self.directory / f"{stem}-{suffix}.json"
            suffix += 1

        record = DrawRecord(
            path=path,
            created=moment,
            assignments=dict(assignments),
            language=language,
            sent=sent,
            failed=failed,
            deliveries=dict(deliveries or {}),
            gift=gift,
        )
        self._write(record)
        return record

    def update_deliveries(self, record: DrawRecord, updates: Mapping[str, Delivery]) -> DrawRecord:
        """
        Record how some emails went (sent now or again) and recount the totals.

        Args:
            record: The draw whose emails went out
            updates: Giver name -> how the attempt went

        Returns:
            The record as now saved
        """
        deliveries = {**record.deliveries, **updates}
        # Someone with no attempt on record counts as neither sent nor failed.
        attempts = [deliveries[name] for name in record.assignments if name in deliveries]
        sent = sum(1 for attempt in attempts if attempt.delivered)
        updated = DrawRecord(
            path=record.path,
            created=record.created,
            assignments=record.assignments,
            language=record.language,
            sent=sent,
            failed=len(attempts) - sent,
            deliveries=deliveries,
            gift=record.gift,
        )
        self._write(updated)
        return updated

    def records(self) -> list[DrawRecord]:
        """Every readable record, newest first. A damaged file is skipped with a warning."""
        found: list[DrawRecord] = []
        for created, path in self._dated_files():
            try:
                found.append(self._read(path, created))
            except (InvisibleFriendError, KeyError, TypeError, ValueError):
                logger.warning("Skipping unreadable history record %s", path.name)
        return found

    def current(self, gift: GiftDetails) -> DrawRecord | None:
        """The last draw sent for the coming exchange, if any: last year's does not count."""
        since = gift.last_exchange(self._clock().date())
        return next((record for record in self.records() if record.created.date() > since), None)

    def prune(self) -> list[Path]:
        """
        Delete the records made more than a year ago.

        Returns:
            The files removed
        """
        cutoff = one_year_before(self._clock())
        removed = []
        for created, path in self._dated_files():
            if created < cutoff:
                path.unlink(missing_ok=True)
                removed.append(path)
        if removed:
            logger.info("Removed %s draw(s) older than a year from the history", len(removed))
        return removed

    def clear(self) -> None:
        """Delete every record (the event was deleted); the folder goes too once empty."""
        for _, path in self._dated_files():
            path.unlink(missing_ok=True)
        if self.directory.is_dir() and not any(self.directory.iterdir()):
            self.directory.rmdir()

    def _dated_files(self) -> list[tuple[datetime, Path]]:
        """The record files with the moment their name encodes, newest first."""
        if not self.directory.is_dir():
            return []
        found = []
        for path in self.directory.iterdir():
            match = _RECORD_NAME.fullmatch(path.name)
            if not match or not path.is_file():
                continue
            try:
                found.append((datetime.strptime(match.group(1), TIMESTAMP_FORMAT), path))
            except ValueError:
                continue
        return sorted(found, key=lambda item: (item[0], item[1].name), reverse=True)

    @staticmethod
    def _write(record: DrawRecord) -> None:
        FileHandler.save_json(
            record.path,
            {
                "created": record.created.isoformat(),
                "language": record.language,
                "sent": record.sent,
                "failed": record.failed,
                "assignments": record.assignments,
                "deliveries": {
                    name: {
                        "email": delivery.email,
                        "delivered": delivery.delivered,
                        "when": delivery.when.isoformat(),
                    }
                    for name, delivery in record.deliveries.items()
                },
                "gift": asdict(record.gift) if record.gift is not None else None,
            },
        )

    @staticmethod
    def _read(path: Path, created: datetime) -> DrawRecord:
        """Parse one record, rejecting a file whose content has the wrong shape."""
        data: dict[str, Any] = FileHandler.load_json(path)
        assignments = data["assignments"]
        if not isinstance(assignments, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in assignments.items()
        ):
            raise ValueError("assignments must map names to names")

        deliveries: dict[str, Delivery] = {}
        for name, entry in (data.get("deliveries") or {}).items():
            deliveries[str(name)] = Delivery(
                email=str(entry["email"]),
                delivered=bool(entry["delivered"]),
                when=datetime.fromisoformat(str(entry["when"])),
            )

        gift = None
        if isinstance(data.get("gift"), dict):
            try:
                gift = GiftDetails(**data["gift"])
            except (TypeError, ValidationError):
                gift = None  # unreadable details: a resend falls back to the current ones

        return DrawRecord(
            path=path,
            created=created,
            assignments=dict(assignments),
            language=str(data.get("language", "")),
            sent=int(data.get("sent", 0)),
            failed=int(data.get("failed", 0)),
            deliveries=deliveries,
            gift=gift,
        )
