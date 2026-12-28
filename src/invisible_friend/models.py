"""Data models for Invisible Friend."""

import calendar
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from itertools import combinations

from invisible_friend.exceptions import ValidationError
from invisible_friend.i18n import DEFAULT_LANGUAGE, Catalog

# One local part, one @, one dotted domain with an alphabetic TLD. Deliberately
# conservative rather than RFC-complete: it only has to catch typos and the
# shapes that would be dangerous downstream.
_EMAIL_PATTERN = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")


def is_valid_email(address: str) -> bool:
    """Check the shape of an email address (participants and the sender alike)."""
    return _EMAIL_PATTERN.fullmatch(address) is not None


# eq=False: the dunders below are hand-written because identity is the name
# alone, not the (name, email) pair the dataclass would generate.
@dataclass(eq=False)
class Person:
    """A participant in the Secret Santa draw."""

    name: str
    email: str  # Email is REQUIRED
    # False keeps the person (email, restrictions) but leaves them out of this
    # draw and its emails: "this year Pablo does not play".
    active: bool = True

    def __post_init__(self) -> None:
        """Validate the data right after initialization."""
        if not self.name or not isinstance(self.name, str):
            raise ValidationError("Name must be a non-empty string")
        if not self.email or not isinstance(self.email, str):
            raise ValidationError("Email is required")
        if "\n" in self.email or "\r" in self.email:
            # A line break in an address is how SMTP headers get injected. Fail
            # here, not later when the stdlib refuses to fold the header.
            raise ValidationError("Email cannot contain a line break")
        if not self._is_valid_email(self.email):
            raise ValidationError(f"Invalid email: {self.email}")

    @staticmethod
    def _is_valid_email(email: str) -> bool:
        """Check the shape of an email address."""
        return is_valid_email(email)

    def __repr__(self) -> str:
        return f"Person(name='{self.name}', email='{self.email}')"

    def __hash__(self) -> int:
        return hash(self.name)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Person):
            return self.name == other.name
        return False


@dataclass
class Assignment:
    """A Secret Santa assignment: who gives to whom."""

    giver: Person
    receiver: Person

    def __post_init__(self) -> None:
        """Reject a person assigned to themselves."""
        if self.giver == self.receiver:
            raise ValidationError("A person cannot be their own secret friend")

    def __repr__(self) -> str:
        return f"{self.giver.name} → {self.receiver.name}"


# No year is configured, so the exchange day is checked against a leap year:
# 29 February is accepted.
_LEAP_YEAR = 2024


@dataclass(frozen=True)
class GiftDetails:
    """When the gifts are exchanged and what they should cost, in whole euros.

    The defaults are what the email said before these became configurable.
    `max_budget=None` means there is only a minimum.
    """

    exchange_day: int = 24
    exchange_month: int = 12
    min_budget: int = 30
    max_budget: int | None = None

    def __post_init__(self) -> None:
        """Reject a date that does not exist and a budget range upside down."""
        if not 1 <= self.exchange_month <= 12:
            raise ValidationError(
                f"The exchange month must be between 1 and 12, got {self.exchange_month}"
            )
        last_day = calendar.monthrange(_LEAP_YEAR, self.exchange_month)[1]
        if not 1 <= self.exchange_day <= last_day:
            raise ValidationError(f"Month {self.exchange_month} has no day {self.exchange_day}")
        if self.min_budget < 1:
            raise ValidationError(f"The minimum budget must be at least 1, got {self.min_budget}")
        if self.max_budget is not None and self.max_budget < self.min_budget:
            raise ValidationError(
                f"The maximum budget ({self.max_budget}) cannot be lower than "
                f"the minimum ({self.min_budget})"
            )

    def _exchange_in(self, year: int) -> date:
        """The exchange day of a given year (29 February becomes the 28th when needed)."""
        last_day = calendar.monthrange(year, self.exchange_month)[1]
        return date(year, self.exchange_month, min(self.exchange_day, last_day))

    def next_exchange(self, today: date) -> date:
        """The coming exchange: today itself, if this is the day."""
        this_year = self._exchange_in(today.year)
        return this_year if this_year >= today else self._exchange_in(today.year + 1)

    def last_exchange(self, today: date) -> date:
        """The latest exchange before today: a draw made after it is for the next one."""
        this_year = self._exchange_in(today.year)
        return this_year if this_year < today else self._exchange_in(today.year - 1)


@dataclass(frozen=True)
class Wish:
    """What somebody would like to get, as the person who gives to them will read it."""

    state: str  # "ideas", "unsure" (they do not know what to ask for) or "none" (no answer)
    texts: tuple[str, ...] = ()  # in their own words, in the order they wrote them


# An event id names a folder (its history), so it is kept to a safe slug.
EVENT_ID_PATTERN = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def slugify(text: str) -> str:
    """An ASCII id for a name: 'Navidad 2026' -> 'navidad-2026', 'Año Nuevo' -> 'ano-nuevo'."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-") or "event"


def unique_id(name: str, taken: Iterable[str]) -> str:
    """A slug for `name` that is not in `taken` ('reyes', then 'reyes-2'...)."""
    used = set(taken)
    base = slugify(name)
    candidate, suffix = base, 2
    while candidate in used:
        candidate, suffix = f"{base}-{suffix}", suffix + 1
    return candidate


@dataclass
class Group:
    """People who must not draw each other (a family...), by name: `Familia Gil`."""

    name: str
    members: list[str] = field(default_factory=list)


@dataclass
class EventData:
    """One event (Christmas, Epiphany...): its people, forbidden pairs and gift details."""

    id: str
    name: str
    participants: list[Person] = field(default_factory=list)
    restrictions: list[list[str]] = field(default_factory=list)
    gift: GiftDetails = field(default_factory=GiftDetails)
    # Id of the event this one was copied from: "Christmas 2027" carries on from
    # "Christmas 2026", so its draws avoid the pairs of that one's.
    continues: str | None = None
    # Whether a new draw avoids the pairs of the earlier ones, besides the restrictions.
    avoid_past_draws: bool = True
    # Whether people are asked by email what they would like before the draw.
    ask_wishes: bool = False
    # Each one stands for a restriction between every two of its members.
    groups: list[Group] = field(default_factory=list)

    @property
    def players(self) -> list[Person]:
        """The participants taking part this time: the draw and its emails use only these."""
        return [person for person in self.participants if person.active]

    def shared_addresses(self) -> list[list[str]]:
        """The players who get their email at one same address, one list of names per address.

        Whoever reads that inbox learns what each of them got: right for a family
        with one mailbox, a leak when the address was mistyped or pasted twice.
        """
        by_address: dict[str, list[str]] = {}
        for person in self.players:
            by_address.setdefault(person.email.casefold(), []).append(person.name)
        return [names for names in by_address.values() if len(names) > 1]

    def forbidden_pairs(self) -> list[list[str]]:
        """The restrictions plus every pair of people who share a group."""
        shared = (combinations(group.members, 2) for group in self.groups)
        return [*self.restrictions, *(list(pair) for pairs in shared for pair in pairs)]

    def fewest_options(self) -> int:
        """
        How many other players the most restricted one may be paired with.

        This, and not how many people play, is what tells whether a draw has room to
        avoid the earlier ones and still be a surprise.
        """
        forbidden = {frozenset(pair) for pair in self.forbidden_pairs()}
        names = [person.name for person in self.players]
        return min(
            (
                sum(frozenset((name, other)) not in forbidden for other in names if other != name)
                for name in names
            ),
            default=0,
        )

    def playing_members(self, group: Group) -> list[str]:
        """The members of a group who take part this time."""
        return [person.name for person in self.players if person.name in group.members]

    def oversized_group(self) -> Group | None:
        """
        The group that makes the draw impossible on its own, if there is one.

        In the cycle every two members need somebody from outside between them, so
        a group can hold at most half of the players.
        """
        largest = max(self.groups, key=lambda g: len(self.playing_members(g)), default=None)
        size = len(self.playing_members(largest)) if largest else 0
        return largest if size > 1 and 2 * size > len(self.players) else None


@dataclass
class ConfigData:
    """Container for the parsed configuration: shared settings plus one or more events.

    `participants`, `restrictions` and `gift` read and write the open event
    (`active_event`), so code that works on "the" draw keeps working unchanged.
    """

    events: list[EventData] = field(default_factory=list)
    active_event: str = ""
    max_attempts: int = 100
    smtp_server: str = "smtp.gmail.com"
    smtp_port: int = 465
    language: str = DEFAULT_LANGUAGE

    def __post_init__(self) -> None:
        """Start with one event, named in the configured language, when none is given."""
        if not self.events:
            name = Catalog(self.language).text("events.default_name")
            self.events = [EventData(slugify(name), name)]
        if self.active_event not in {event.id for event in self.events}:
            self.active_event = self.events[0].id

    @property
    def event(self) -> EventData:
        """The open event."""
        return next((e for e in self.events if e.id == self.active_event), self.events[0])

    def earlier_events(self) -> list[str]:
        """Ids of the events the open one carries on from, the closest first."""
        continues = {event.id: event.continues for event in self.events}
        found: list[str] = []
        previous = self.event.continues
        while previous in continues and previous not in (self.event.id, *found):
            found.append(previous)
            previous = continues[previous]
        return found

    @property
    def participants(self) -> list[Person]:
        """Everyone in the open event, taking part or not."""
        return self.event.participants

    @participants.setter
    def participants(self, value: list[Person]) -> None:
        self.event.participants = value

    @property
    def restrictions(self) -> list[list[str]]:
        """The open event's forbidden pairs."""
        return self.event.restrictions

    @restrictions.setter
    def restrictions(self, value: list[list[str]]) -> None:
        self.event.restrictions = value

    @property
    def gift(self) -> GiftDetails:
        """The open event's exchange date and budget."""
        return self.event.gift

    @gift.setter
    def gift(self, value: GiftDetails) -> None:
        self.event.gift = value
