"""What people would like to get: who was asked by email and what they answered.

One JSON file per event in the app's data folder, apart from the settings, because it
holds people's own words. It is about the coming exchange only: the ideas of an earlier
one never reach a new draw, and asking again starts afresh.

Every message is kept, in order, and whoever gives to that person reads them as they
were written: a change of mind ("not the scarf after all") needs nobody to interpret
it. The organiser may put it in better words, and that is read instead.
"""

import secrets
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from invisible_friend.exceptions import InvisibleFriendError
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
        # Even when they do not know, their words go along: nothing is lost if the
        # app took for a doubt what was an idea. Only an "ok, thanks" is left out.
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
    """Keeps the ideas of one event."""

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
        """The current request with a number for each of those people, starting one if needed."""
        found = self.current(gift)
        if found is None:
            code = "".join(secrets.choice(CODE_LETTERS) for _ in range(CODE_LENGTH))
            found = WishRound(code, self._now())
        people = dict(found.people)
        issued = found.issued
        for name in names:
            if name not in people:
                issued += 1
                people[name] = Answers(issued)
        return self._save(replace(found, people=people, issued=issued))

    def note_sent(
        self, gift: GiftDetails, outcomes: Mapping[str, Delivery], reminder: bool = False
    ) -> None:
        """Record how the request, or the reminder, went for each person."""
        found = self.ensure(gift, outcomes)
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
        found = self.ensure(gift, [name])
        answers = found.people[name]
        correction = None if text is None else Correction(text.strip(), len(answers.messages))
        people = {**found.people, name: replace(answers, correction=correction)}
        self._save(replace(found, people=people))

    def rename(self, old: str, new: str) -> None:
        """Somebody's name changed: what they asked for is still theirs."""
        found = self._load()
        if found is not None and old in found.people:
            people = {new if name == old else name: a for name, a in found.people.items()}
            self._save(replace(found, people=people))

    def remove(self, name: str) -> None:
        """Forget somebody who is no longer in the list."""
        found = self._load()
        if found is not None and name in found.people:
            people = {other: a for other, a in found.people.items() if other != name}
            self._save(replace(found, people=people))

    def delete(self) -> None:
        """Forget everything: the event was deleted."""
        self.path.unlink(missing_ok=True)

    def _now(self) -> datetime:
        return self._clock().replace(microsecond=0)

    # -- the file ------------------------------------------------------------

    def _load(self) -> WishRound | None:
        """What the file says, or None when there is none or it cannot be read."""
        if not self.path.is_file():
            return None
        try:
            return _round_from(FileHandler.load_json(self.path))
        except (InvisibleFriendError, AttributeError, KeyError, TypeError, ValueError):
            logger.warning("Ignoring the unreadable ideas in %s", self.path.name)
            return None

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
    for path in folder.glob("*.json"):
        found = WishStore(path, clock)._load()
        if found is not None and found.started < cutoff:
            path.unlink(missing_ok=True)
            logger.info("Removed the old ideas in %s", path.name)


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
