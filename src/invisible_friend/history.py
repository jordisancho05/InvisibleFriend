"""Dated archive of every draw that was really sent.

One JSON file per draw, named after the moment it was made down to the second
(``2026-12-20_18-42-07.json``), in the app's data folder. Besides who gives to
whom, a record keeps how each person's email went (address, delivered or not,
when) and the gift details and language it was written with, so a resend can
reproduce the original email. ``prune()`` removes the records older than a
year, except the ones the next draw still has to avoid (see
``previous_draws()``); the command line and the window call it on start-up. Only
files whose name this module would write are ever read, rewritten or deleted.
"""

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

from invisible_friend.exceptions import InvisibleFriendError, ValidationError
from invisible_friend.models import ConfigData, GiftDetails, Person, Wish
from invisible_friend.paths import AppPaths
from invisible_friend.services.secret_santa import draws_to_avoid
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
    # What each person had asked for, as their giver read it; None when nobody was asked.
    wishes: dict[str, Wish] | None = None

    def exchange(self) -> date:
        """The day the gifts of this draw were (or will be) exchanged."""
        return (self.gift or GiftDetails()).next_exchange(self.created.date())

    def with_current_names(self, people: Iterable[Person]) -> dict[str, str]:
        """
        The draw with the names people have now: a renamed person is found by address.

        Somebody who is in the list neither by name nor by address keeps the old name.
        """
        by_address: dict[str, list[str]] = {}
        listed = set()
        for person in people:
            listed.add(person.name)
            if person.name not in self.assignments:
                by_address.setdefault(person.email.casefold(), []).append(person.name)

        def current(name: str) -> str:
            if name in listed or name not in self.deliveries:
                return name
            candidates = by_address.get(self.deliveries[name].email.casefold(), [])
            return candidates[0] if len(candidates) == 1 else name

        return {current(giver): current(taker) for giver, taker in self.assignments.items()}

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


def previous_draws(
    data: ConfigData, paths: AppPaths, clock: Callable[[], datetime] = datetime.now
) -> list[dict[str, str]]:
    """
    The draws the open event's next one must not repeat (giver name -> receiver name).

    They come from its own history and from the events it was copied from. How many
    depends on how many people each player may draw: see `draws_to_avoid`. None at
    all when the event has the rule turned off.
    """
    if not data.event.avoid_past_draws:
        return []
    history = DrawHistory(paths.event_history_dir(data.event.id), clock)
    earlier = [DrawHistory(paths.event_history_dir(id_), clock) for id_ in data.earlier_events()]
    return [
        record.with_current_names(data.event.participants)
        for record in history.previous(draws_to_avoid(data.event.fewest_options()), earlier)
    ]


def prune_all(root: Path, clock: Callable[[], datetime] = datetime.now) -> list[Path]:
    """Prune every event's history folder under `root` (see `DrawHistory.prune`)."""
    removed = DrawHistory(root, clock).prune()
    if root.is_dir():
        for folder in sorted(path for path in root.iterdir() if path.is_dir()):
            removed += DrawHistory(folder, clock).prune()
    return removed


def years_before(moment: datetime, years: int = 1) -> datetime:
    """The same date and time some calendar years earlier (29 February becomes the 28th)."""
    try:
        return moment.replace(year=moment.year - years)
    except ValueError:
        return moment.replace(year=moment.year - years, day=28)


class DrawHistory:
    """Archives the draws that went out and forgets them once they are of no more use."""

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
        wishes: Mapping[str, Wish] | None = None,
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
            wishes: What each person would like, as the emails say it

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
            wishes=None if wishes is None else dict(wishes),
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
        updated = replace(record, sent=sent, failed=len(attempts) - sent, deliveries=deliveries)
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

    def valid_records(self) -> list[DrawRecord]:
        """The records, newest first, without the draws replaced by another for that exchange."""
        found = []
        later: DrawRecord | None = None
        for record in self.records():
            if later is None or later.created.date() > record.exchange():
                found.append(record)
            later = record
        return found

    def previous(self, limit: int, earlier: Iterable["DrawHistory"] = ()) -> list[DrawRecord]:
        """
        The draws a new one must not repeat, the most important one first.

        Args:
            limit: How many past exchanges to look back
            earlier: Histories of the events this one was copied from, the closest
                first; each counts only up to the first draw of the one after it

        Returns:
            The draws of the last `limit` exchanges, newest first, and at the end the
            one already sent for the coming exchange, which the new draw replaces
        """
        today = self._clock().date()
        own = self.valid_records()
        past = [record for record in own if record.exchange() < today]
        replaced = [record for record in own if record.exchange() >= today]
        first = own[-1].created if own else None
        for history in earlier:
            older = [r for r in history.valid_records() if first is None or r.created < first]
            if older:
                past += older
                first = older[-1].created
        return past[:limit] + replaced

    def prune(self) -> list[Path]:
        """
        Delete the records made more than a year ago that the next draw will not need.

        The ones it has to avoid (see `previous`) stay for as many more years as
        exchanges it looks back, so a history nobody uses any more empties itself too.

        Returns:
            The files removed
        """
        now = self._clock()
        cutoff = years_before(now)
        old = [path for created, path in self._dated_files() if created < cutoff]
        if not old:
            return []
        # The records do not say who could draw whom, so this counts as if nothing was
        # forbidden: with restrictions the next draw looks back as far or less.
        people = max((len(r.assignments) for r in self.valid_records()), default=0)
        limit = draws_to_avoid(people - 1)
        oldest = years_before(now, 1 + limit)
        needed = {record.path for record in self.previous(limit) if record.created >= oldest}
        removed = [path for path in old if path not in needed]
        for path in removed:
            path.unlink(missing_ok=True)
        if removed:
            logger.info("Removed %s old draw(s) from the history", len(removed))
        return removed

    def clear(self) -> list[Path]:
        """Delete every record (the event was deleted); the folder goes too once empty.

        Returns the records that could not be deleted.
        """
        left = FileHandler.delete(path for _, path in self._dated_files())
        try:
            if self.directory.is_dir() and not any(self.directory.iterdir()):
                self.directory.rmdir()
        except OSError as e:
            logger.warning("Could not remove the empty folder %s: %s", self.directory, e)
        return left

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
        wishes = {
            name: {"state": wish.state, "texts": list(wish.texts)}
            for name, wish in (record.wishes or {}).items()
        }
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
                **({} if record.wishes is None else {"wishes": wishes}),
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

        wishes = None
        if isinstance(data.get("wishes"), dict):
            wishes = {
                str(name): Wish(
                    str(entry.get("state", "none")),
                    tuple(str(text) for text in entry.get("texts", ())),
                )
                for name, entry in data["wishes"].items()
                if isinstance(entry, dict)
            }

        return DrawRecord(
            path=path,
            created=created,
            assignments=dict(assignments),
            language=str(data.get("language", "")),
            sent=int(data.get("sent", 0)),
            failed=int(data.get("failed", 0)),
            deliveries=deliveries,
            gift=gift,
            wishes=wishes,
        )
