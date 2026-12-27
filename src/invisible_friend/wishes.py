"""What people would like to get: who was asked by email and what they answered.

One JSON file per event in the app's data folder, apart from the settings, because it
holds people's own words. It is about the coming exchange only: the ideas of an earlier
one never reach a new draw, and asking again starts afresh.

Every message is kept, in order, and whoever gives to that person reads them as they
were written: a change of mind ("not the scarf after all") needs nobody to interpret
it. The organiser may put it in better words, and that is read instead.

A file that cannot be read is never taken for "nobody was asked": the next change would
write over everybody's ideas, and the draw would go out without them.
"""

import secrets
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from invisible_friend.exceptions import (
    InvisibleFriendError,
    WishesDamagedError,
    WishesUnreadableError,
)
from invisible_friend.history import Delivery, years_before
from invisible_friend.models import ConfigData, GiftDetails, Wish
from invisible_friend.paths import AppPaths
from invisible_friend.replies import CODE_LENGTH, CODE_LETTERS, Reply, classify, reference
from invisible_friend.utils.file_handler import FileHandler
from invisible_friend.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass(frozen=True)
class Correction:
    """The organiser's own wording of what somebody asked for."""

    text: str
    covers: int  # how many of their messages it stands for: later ones are added to it


@dataclass(frozen=True)
class Answers:
    """One person of a request: how the emails to them went and what they answered."""

    number: int  # theirs in the subject of the emails
    asked: Delivery | None = None
    reminded: Delivery | None = None
    messages: tuple[Reply, ...] = ()
    correction: Correction | None = None

    def last_email(self, address: str) -> Delivery | None:
        """The last request or reminder sent to that address: one to an old one proves nothing."""
        sent = [d for d in (self.asked, self.reminded) if d is not None and d.email == address]
        return max(sent, key=lambda delivery: delivery.when, default=None)

    def texts(self) -> list[str]:
        """What stands for this person, in order: their messages or the correction."""
        if self.correction is None:
            texts = [message.text for message in self.messages]
        else:
            later = self.messages[self.correction.covers :]
            texts = [self.correction.text, *(message.text for message in later)]
        return [text for text in texts if text.strip()]

    def wish(self, name: str) -> Wish:
        """What the person who gives to them will read."""
        kinds = [(text, classify(text, name)) for text in self.texts()]
        # Even when they do not know, their words go along: nothing is lost if the app
        # took for a doubt what was an idea, and "no, not that" changes what came before.
        # Only an "ok, thanks" is left out.
        texts = tuple(text for text, kind in kinds if kind != "nothing")
        if any(kind == "ideas" for _, kind in kinds):
            return Wish("ideas", texts)
        return Wish("unsure" if texts else "none", texts)


@dataclass(frozen=True)
class WishRound:
    """The request for the ideas of one exchange."""

    code: str
    started: datetime
    issued: int = 0  # the last number given: never reused, so no answer changes owner
    people: dict[str, Answers] = field(default_factory=dict)
    read: datetime | None = None  # when the replies were last read

    def reference(self, name: str) -> str:
        """The code in the subject of somebody's emails."""
        return reference(self.code, self.people[name].number)

    def wish(self, name: str) -> Wish:
        """What somebody asked for; "none" for whoever was never asked."""
        answers = self.people.get(name)
        return answers.wish(name) if answers else Wish("none")


class WishStore:
    """
    Keeps the ideas of one event.

    With a file that cannot be read every method raises WishesUnreadableError and writes
    nothing. If it is damaged for good (WishesDamagedError), asking again starts afresh.
    """

    def __init__(self, path: Path, clock: Callable[[], datetime] = datetime.now) -> None:
        """
        Initialize the store.

        Args:
            path: The event's file (created with the first request)
            clock: Returns the current local time; replaceable in tests
        """
        self.path = path
        self._clock = clock

    def current(self, gift: GiftDetails) -> WishRound | None:
        """The request for the coming exchange, if there is one: last year's does not count."""
        found = self._load()
        since = gift.last_exchange(self._clock().date())
        return found if found is not None and found.started.date() > since else None

    def ensure(self, gift: GiftDetails, names: Iterable[str]) -> WishRound:
        """
        The current request with a number for each of those people, starting one if needed.

        It is what asking for ideas does, so it is also the way out of a damaged file: that
        one is kept aside.
        """
        try:
            found = self.current(gift)
        except WishesDamagedError:
            self._set_aside()
            found = None
        return self._save(self._including(found, names))

    def _including(self, found: WishRound | None, names: Iterable[str]) -> WishRound:
        if found is None:
            code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
            found = WishRound(code, self._now())
        people = dict(found.people)
        issued = found.issued
        for name in names:
            if name not in people:
                issued += 1
                people[name] = Answers(issued)
        return replace(found, people=people, issued=issued)

    def note_sent(
        self, gift: GiftDetails, outcomes: Mapping[str, Delivery], reminder: bool = False
    ) -> None:
        """Record how the request, or the reminder, went for each person."""
        found = self._including(self.current(gift), outcomes)
        people = {
            name: self._sent(answers, outcomes[name], reminder) if name in outcomes else answers
            for name, answers in found.people.items()
        }
        self._save(replace(found, people=people))

    @staticmethod
    def _sent(answers: Answers, outcome: Delivery, reminder: bool) -> Answers:
        return replace(answers, reminded=outcome) if reminder else replace(answers, asked=outcome)

    def add_replies(self, gift: GiftDetails, replies: Iterable[tuple[int, Reply]]) -> list[str]:
        """
        Keep the replies that were not there yet.

        Args:
            gift: The open event's, to know which request is the current one
            replies: The number in the subject and the reply, in the order they arrived

        Returns:
            Whose they are, one name per new reply
        """
        found = self.current(gift)
        if found is None:
            return []
        people = dict(found.people)
        by_number = {answers.number: name for name, answers in people.items()}
        added = []
        for number, reply in replies:
            name = by_number.get(number)
            # Nobody's: that person was taken off the list.
            if name is None or any(reply.id == known.id for known in people[name].messages):
                continue
            answers = people[name]
            people[name] = replace(answers, messages=(*answers.messages, reply))
            added.append(name)
        self._save(replace(found, people=people, read=self._now()))
        return added

    def correct(self, gift: GiftDetails, name: str, text: str | None) -> None:
        """Put the organiser's wording in place of the messages; None goes back to them."""
        found = self._including(self.current(gift), [name])
        answers = found.people[name]
        correction = None if text is None else Correction(text.strip(), len(answers.messages))
        people = {**found.people, name: replace(answers, correction=correction)}
        self._save(replace(found, people=people))

    def rename(self, old: str, new: str) -> WishRound | None:
        """Somebody's name changed: what they asked for is still theirs.

        Returns what there was, for `put_back()`, or None when nothing had to change.
        """
        found = self._load_unless_damaged()
        if found is None or old not in found.people:
            return None
        people = {new if name == old else name: a for name, a in found.people.items()}
        self._save(replace(found, people=people))
        return found

    def remove(self, name: str) -> WishRound | None:
        """Forget somebody who is no longer in the list; returns the same as `rename()`."""
        found = self._load_unless_damaged()
        if found is None or name not in found.people:
            return None
        people = {other: a for other, a in found.people.items() if other != name}
        self._save(replace(found, people=people))
        return found

    def put_back(self, before: WishRound) -> None:
        """Undo a `rename()` or a `remove()`: the list of people could not be saved."""
        self._save(before)

    def delete(self) -> list[Path]:
        """Forget everything, damaged files too: the event was deleted.

        Returns the files that could not be deleted.
        """
        broken = self.path.parent.glob(f"{self.path.stem}.broken-*.json")
        return FileHandler.delete([self.path, *broken])

    def _now(self) -> datetime:
        return self._clock().replace(microsecond=0)

    # -- the file ------------------------------------------------------------

    def _load(self) -> WishRound | None:
        """
        What the file says, or None when there is none.

        Raises:
            WishesDamagedError: If it was read but it makes no sense
            WishesUnreadableError: If it cannot be read, which may be just for now
        """
        name = self.path.name
        try:
            self.path.stat()
        except FileNotFoundError:
            return None
        except OSError as e:
            raise WishesUnreadableError(f"The ideas in {name} cannot be read: {e}") from e
        damaged = (
            f"The ideas in {name} are damaged and cannot be read. Ask for them again in the "
            "window (the Gift step), or turn them off there to go on without them"
        )
        try:
            data = FileHandler.load_json(self.path)
        except InvisibleFriendError as e:
            if isinstance(e.__cause__, ValueError):
                raise WishesDamagedError(damaged) from e
            raise WishesUnreadableError(f"The ideas in {name} cannot be read: {e}") from e
        try:
            return _round_from(data)
        except (AttributeError, KeyError, TypeError, ValueError) as e:
            raise WishesDamagedError(damaged) from e

    def _load_unless_damaged(self) -> WishRound | None:
        """The file, when there is something in it to put up to date."""
        try:
            return self._load()
        except WishesDamagedError:
            logger.warning("The ideas in %s are damaged: left as they are", self.path.name)
            return None

    def _set_aside(self) -> None:
        """Keep a damaged file with another name: somebody may still get something out of it."""
        broken = self.path.with_name(
            f"{self.path.stem}.broken-{self._now():%Y-%m-%d_%H-%M-%S}.json"
        )
        try:
            self.path.replace(broken)
        except OSError as e:
            raise WishesUnreadableError(f"Could not set aside {self.path.name}: {e}") from e
        logger.warning("Damaged ideas kept as %s", broken.name)

    def _save(self, found: WishRound) -> WishRound:
        FileHandler.save_json(self.path, _round_document(found))
        return found


def wishes_for_draw(
    data: ConfigData, paths: AppPaths, clock: Callable[[], datetime] = datetime.now
) -> dict[str, Wish] | None:
    """
    What each player of the open event would like, for the emails of its draw.

    Returns:
        Name -> wish, or None when the event does not ask for ideas or nobody was asked:
        the emails then say nothing about them

    Raises:
        WishesUnreadableError: If there are ideas but they cannot be read. No draw goes
            out as if nobody had asked for anything
    """
    event = data.event
    if not event.ask_wishes:
        return None
    found = WishStore(paths.wishes_file(event.id), clock).current(event.gift)
    return None if found is None else {p.name: found.wish(p.name) for p in event.players}


def tally(wishes: Iterable[Wish]) -> dict[str, int]:
    """How many people gave ideas, do not know, or said nothing: all that may be told aloud."""
    counts = {"ideas": 0, "unsure": 0, "none": 0}
    for wish in wishes:
        counts[wish.state] += 1
    return counts


def prune_wishes(paths: AppPaths, clock: Callable[[], datetime] = datetime.now) -> None:
    """Delete the ideas asked for more than a year ago, like the draws of the history."""
    folder = paths.wishes_file("any").parent
    if not folder.is_dir():
        return
    cutoff = years_before(clock())
    for path in list(folder.glob("*.json")):
        try:
            if _started(path, clock) < cutoff:
                path.unlink(missing_ok=True)
                logger.info("Removed the old ideas in %s", path.name)
        except (OSError, WishesUnreadableError) as e:
            logger.warning("Could not check how old %s is: %s", path.name, e)


def _started(path: Path, clock: Callable[[], datetime]) -> datetime:
    """When some ideas were asked for; of a damaged file only its last change is known."""
    try:
        found = WishStore(path, clock)._load()
    except WishesDamagedError:
        found = None
    return found.started if found else datetime.fromtimestamp(path.stat().st_mtime)


def _round_document(found: WishRound) -> dict[str, Any]:
    return {
        "code": found.code,
        "started": found.started.isoformat(),
        "read": found.read.isoformat() if found.read else None,
        "issued": found.issued,
        "people": {
            name: {
                "number": answers.number,
                "asked": _delivery_document(answers.asked),
                "reminded": _delivery_document(answers.reminded),
                "messages": [
                    {
                        "id": message.id,
                        "when": message.when.isoformat(),
                        "text": message.text,
                        "files": message.files,
                    }
                    for message in answers.messages
                ],
                "correction": None
                if answers.correction is None
                else {"text": answers.correction.text, "covers": answers.correction.covers},
            }
            for name, answers in found.people.items()
        },
    }


def _delivery_document(delivery: Delivery | None) -> dict[str, Any] | None:
    if delivery is None:
        return None
    return {
        "email": delivery.email,
        "delivered": delivery.delivered,
        "when": delivery.when.isoformat(),
    }


def _round_from(data: dict[str, Any]) -> WishRound:
    """Parse the file; whatever has the wrong shape raises."""
    people = {
        str(name): Answers(
            number=int(entry["number"]),
            asked=_delivery_from(entry["asked"]),
            reminded=_delivery_from(entry["reminded"]),
            messages=tuple(
                Reply(
                    str(message["id"]),
                    datetime.fromisoformat(message["when"]),
                    str(message["text"]),
                    bool(message["files"]),
                )
                for message in entry["messages"]
            ),
            correction=None
            if entry["correction"] is None
            else Correction(str(entry["correction"]["text"]), int(entry["correction"]["covers"])),
        )
        for name, entry in data["people"].items()
    }
    return WishRound(
        code=str(data["code"]),
        started=datetime.fromisoformat(data["started"]),
        issued=int(data["issued"]),
        people=people,
        read=datetime.fromisoformat(data["read"]) if data["read"] else None,
    )


def _delivery_from(entry: dict[str, Any] | None) -> Delivery | None:
    if entry is None:
        return None
    return Delivery(
        str(entry["email"]), bool(entry["delivered"]), datetime.fromisoformat(entry["when"])
    )
