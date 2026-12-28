"""What the window does, without the window.

Every change the window makes and every question it asks goes through
`GuiController`: it keeps the settings in memory, validates each edit, saves the
settings after every change, runs the test draw and the real delivery, and reads
the history. It never touches Tk, so the suite tests it without a display; the
views only turn clicks into these calls and results into text.
"""

import calendar
import copy
import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv

from invisible_friend.__main__ import InvisibleFriendApp
from invisible_friend.config import Config, save_settings, write_credentials
from invisible_friend.exceptions import (
    AssignmentError,
    ConfigError,
    ImpossibleDrawError,
    InvisibleFriendError,
    WishesDamagedError,
    WishesUnreadableError,
)
from invisible_friend.history import (
    Delivery,
    DrawHistory,
    DrawRecord,
    previous_draws,
    prune_all,
)
from invisible_friend.i18n import Catalog, available_languages
from invisible_friend.models import (
    ConfigData,
    EventData,
    GiftDetails,
    Group,
    Person,
    is_valid_email,
    unique_id,
)
from invisible_friend.paths import AppPaths
from invisible_friend.people_list import PeopleList, read_people
from invisible_friend.services.email_service import EmailService
from invisible_friend.services.secret_santa import GUESSABLE_OPTIONS, Overlap
from invisible_friend.templates.email_template import EmailTemplate
from invisible_friend.utils.file_handler import FileHandler
from invisible_friend.utils.logger import get_logger
from invisible_friend.wishes import (
    WishRound,
    WishStore,
    prune_wishes,
    tally,
    wishes_for_draw,
)

logger = get_logger(__name__)

# Any year works for the day check: a leap one, so 29 February is accepted like
# GiftDetails accepts it.
_LEAP_YEAR = 2024

# Window-only state (has the tutorial been seen? how did the test emails go?), kept
# apart from settings.yaml, which the command line shares.
WINDOW_STATE = "window.json"

# What the test draw's step says, by how much it had to repeat the earlier draws.
_TEST_DRAW_TEXTS = {
    Overlap.NONE: "gui.step_test_draw_done",
    Overlap.SWAPPED: "gui.step_test_draw_swapped",
    Overlap.REPEATED: "gui.step_test_draw_repeated",
}

# A test email proves that an address works for this time, not for ever.
CHECK_DAYS = 90


class InputError(InvisibleFriendError):
    """A user mistake, carried as a catalogue key the window shows in the user's language."""

    def __init__(self, key: str, **values: object) -> None:
        super().__init__(key)
        self.key = key
        self.values = values


@dataclass(frozen=True)
class SendResult:
    """What a real delivery achieved."""

    sent: int
    failed: int
    record: Path
    overlap: Overlap = Overlap.NONE


@dataclass(frozen=True)
class BatchResult:
    """What a batch of test emails or resends achieved."""

    sent: int
    failed: list[str]
    missing: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AddressCheck:
    """How the last test email to an address went."""

    delivered: bool
    when: datetime


@dataclass(frozen=True)
class GiftDraft:
    """What is written in Gift and cannot be saved, kept as it was typed until it is put right."""

    day: str
    month: int
    min_budget: str
    max_budget: str | None  # None with "no maximum"
    problem: InputError


@dataclass(frozen=True)
class Step:
    """One step on the way to the draw: where it stands, and the catalogue text that says so."""

    id: str  # "people", "gift", "wishes", "sender", "draw", "test_draw" or "test_email"
    state: str  # "done", "todo" (nothing wrong, just not done) or "missing" (needs fixing)
    key: str
    values: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class EventSummary:
    """One event as the list of events shows it."""

    id: str
    name: str
    taking_part: int
    people: int
    gift: GiftDetails
    draws: int
    current: bool


@dataclass(frozen=True)
class Recipient:
    """One person of an archived draw as the history lists them: never their receiver."""

    name: str
    email: str
    status: str  # "sent", "failed" or "unknown"


def ideas_problem(error: WishesUnreadableError) -> str:
    """The catalogue key that says why the ideas cannot be read, and what to do."""
    damaged = isinstance(error, WishesDamagedError)
    return "wishes.error_damaged" if damaged else "wishes.error_unreadable"


def mask_email(address: str) -> str:
    """Show an address without giving it away: ``p***@gmail.com``."""
    local, _, domain = address.partition("@")
    return f"{local[:1]}***@{domain}" if domain else "***"


class GuiController:
    """The window's state and actions."""

    def __init__(self, paths: AppPaths, clock: Callable[[], datetime] = datetime.now) -> None:
        """
        Load the settings and forget the draws that are too old to matter.

        Args:
            paths: The app folders
            clock: Returns the current local time; replaceable in tests
        """
        self.paths = paths
        self._clock = clock
        # (error, backup) when the settings on disk could not be read.
        self.load_problem: tuple[str, Path] | None = None
        self.data = self._load()
        # What the file says: an edit that cannot be saved goes back to it.
        self._saved = copy.deepcopy(self.data)
        # By event id. Only until the window closes: the file never holds a wrong value.
        self._gift_drafts: dict[str, GiftDraft] = {}
        # The last test draw: shown to the organiser, never the one that is sent.
        self.test_draw: dict[str, str] | None = None
        # How much that test draw had to repeat the earlier ones.
        self.test_overlap = Overlap.NONE
        prune_all(paths.history_dir, clock)
        prune_wishes(paths, clock)

    @property
    def history(self) -> DrawHistory:
        """The open event's history: each event keeps its own."""
        return DrawHistory(self.paths.event_history_dir(self.data.event.id), self._clock)

    @property
    def wish_store(self) -> WishStore:
        """What the open event's people would like: each event keeps its own too."""
        return WishStore(self.paths.wishes_file(self.data.event.id), self._clock)

    # -- persistence ---------------------------------------------------------

    def _load(self) -> ConfigData:
        """The saved settings, or empty ones on a first run or an unreadable file."""
        if self.paths.env_file.is_file():
            load_dotenv(self.paths.env_file)
        settings = self.paths.settings_file
        if not settings.exists():
            return ConfigData()
        try:
            return Config(settings, self.paths.env_file).data
        except ConfigError as e:
            # Keep the broken file: the first save would otherwise overwrite it.
            stamp = self._clock().strftime("%Y-%m-%d_%H-%M-%S")
            backup = settings.with_name(f"settings.broken-{stamp}.yaml")
            shutil.copy2(settings, backup)
            logger.warning("Unreadable settings kept as %s: %s", backup, e)
            self.load_problem = (str(e), backup)
            return ConfigData()

    def _changed(self) -> None:
        """Save after every edit, so closing the window never loses work.

        An edit that cannot be saved is undone: the window never shows as done something
        that the next start, or the next draw, would know nothing about.
        """
        try:
            save_settings(self.data, self.paths.settings_file)
        except InvisibleFriendError as e:
            self.data = copy.deepcopy(self._saved)
            raise InputError("errors.save_failed", error=e) from e
        self._saved = copy.deepcopy(self.data)

    def _draw_changed(self) -> None:
        """Save an edit to who can draw whom: a test draw made before it no longer counts."""
        self._changed()
        self.test_draw = None

    def _draw_changed_with(self, ideas: WishRound | None) -> None:
        """The same for an edit that already reached the ideas, which are put back if it fails."""
        try:
            self._draw_changed()
        except InputError:
            if ideas is not None:
                try:
                    self.wish_store.put_back(ideas)
                except InvisibleFriendError as e:
                    logger.warning("Could not put the ideas back as they were: %s", e)
            raise

    # -- participants --------------------------------------------------------

    def add_person(self, name: str, email: str, active: bool = True) -> Person:
        """Add a participant; the name must be new and the email well-formed."""
        person = self._make_person(name, email, replacing=None, active=active)
        self.data.participants.append(person)
        self._draw_changed()
        return person

    def add_people(self, text: str) -> PeopleList:
        """Add everyone a pasted text gets right, saving once; the rest comes back with why."""
        participants = self.data.participants
        pasted = read_people(text, [person.name for person in participants])
        if not pasted.people and not pasted.wrong:
            raise InputError("paste.empty")
        if pasted.people:
            participants.extend(pasted.people)
            self._draw_changed()
        return pasted

    def update_person(
        self, old_name: str, name: str, email: str, active: bool | None = None
    ) -> Person:
        """Edit a participant; a rename is carried into their restrictions and groups.

        `active=None` keeps whether they take part.
        """
        index = self._index_of(old_name)
        old = self.data.participants[index]
        person = self._make_person(
            name, email, replacing=old_name, active=old.active if active is None else active
        )
        ideas = None
        if person.name != old_name:
            # First of all: if the ideas cannot follow the new name, nothing changes.
            ideas = self.wish_store.rename(old_name, person.name)
        self.data.participants[index] = person
        if person.name != old_name:
            self.data.restrictions = [
                [person.name if member == old_name else member for member in pair]
                for pair in self.data.restrictions
            ]
            for group in self.data.event.groups:
                group.members = [person.name if m == old_name else m for m in group.members]
        if (person.name, person.active) == (old.name, old.active):
            self._changed()  # just the address: the test draw still holds
        else:
            self._draw_changed_with(ideas)
        self._forget_unlisted_addresses()
        return person

    def remove_person(self, name: str) -> None:
        """Remove a participant together with the restrictions that name them.

        They leave their groups too; a group left with one person goes with them.
        """
        index = self._index_of(name)
        ideas = self.wish_store.remove(name)  # first: if it cannot be done, nothing changes
        del self.data.participants[index]
        self.data.restrictions = [pair for pair in self.data.restrictions if name not in pair]
        event = self.data.event
        for group in event.groups:
            group.members = [member for member in group.members if member != name]
        event.groups = [group for group in event.groups if len(group.members) >= 2]
        self._draw_changed_with(ideas)
        self._forget_unlisted_addresses()

    def set_active(self, name: str, active: bool) -> None:
        """Put someone in this event's draw or leave them out, keeping their details."""
        index = self._index_of(name)
        person = self.data.participants[index]
        self.data.participants[index] = Person(person.name, person.email, active)
        self._draw_changed()

    def toggle_active(self, name: str) -> bool:
        """Flip whether someone takes part; returns the new state."""
        active = not self.data.participants[self._index_of(name)].active
        self.set_active(name, active)
        return active

    def shares_address_with(self, name: str) -> list[str]:
        """Who else taking part gets their email at this person's address."""
        for group in self.data.event.shared_addresses():
            if name in group:
                return [other for other in group if other != name]
        return []

    def _index_of(self, name: str) -> int:
        for index, person in enumerate(self.data.participants):
            if person.name == name:
                return index
        raise InputError("errors.unknown_person", name=name)

    def _make_person(
        self, name: str, email: str, replacing: str | None, active: bool = True
    ) -> Person:
        name = " ".join(name.split())
        email = email.strip()
        if not name:
            raise InputError("errors.name_required")
        # Case-insensitive on purpose: "ana" and "Ana" would be two people to the
        # code and one person to everybody reading the emails.
        taken = {p.name.casefold() for p in self.data.participants if p.name != replacing}
        if name.casefold() in taken:
            raise InputError("errors.name_taken", name=name)
        if not is_valid_email(email):
            raise InputError("errors.email_invalid", email=email)
        return Person(name, email, active)

    # -- restrictions --------------------------------------------------------

    def add_restriction(self, first: str, second: str) -> None:
        """Forbid two participants from drawing each other (both ways)."""
        self._check_pair(first, second, self.data.restrictions)
        self.data.restrictions.append([first, second])
        self._draw_changed()

    def update_restriction(self, old: tuple[str, str], first: str, second: str) -> None:
        """Change who is in a restriction, which keeps its place in the list."""
        index = [set(pair) for pair in self.data.restrictions].index(set(old))
        others = [pair for pair in self.data.restrictions if set(pair) != set(old)]
        self._check_pair(first, second, others)
        self.data.restrictions = [*others[:index], [first, second], *others[index:]]
        self._draw_changed()

    def remove_restriction(self, first: str, second: str) -> None:
        """Remove a restriction, whichever order its two names are given in."""
        self.data.restrictions = [
            pair for pair in self.data.restrictions if set(pair) != {first, second}
        ]
        self._draw_changed()

    def _check_pair(self, first: str, second: str, others: list[list[str]]) -> None:
        names = {p.name for p in self.data.participants}
        for name in (first, second):
            if name not in names:
                raise InputError("errors.unknown_person", name=name)
        if first == second:
            raise InputError("errors.restriction_same")
        if any(set(pair) == {first, second} for pair in others):
            raise InputError("errors.restriction_exists")

    # -- groups --------------------------------------------------------------

    def add_group(self, name: str, members: list[str]) -> Group:
        """Forbid everybody in a group (a family...) from drawing each other."""
        group = self._make_group(name, members, replacing=None)
        self.data.event.groups.append(group)
        self._draw_changed()
        return group

    def update_group(self, old_name: str, name: str, members: list[str]) -> Group:
        """Change the name of a group, who is in it, or both."""
        index = self._group_index(old_name)
        group = self._make_group(name, members, replacing=old_name)
        self.data.event.groups[index] = group
        self._draw_changed()
        return group

    def remove_group(self, name: str) -> None:
        """Remove a group; its members stay in the event."""
        del self.data.event.groups[self._group_index(name)]
        self._draw_changed()

    def group_problem(self) -> InputError | None:
        """Why a group leaves no possible draw, to say so before anybody tries one."""
        event = self.data.event
        group = event.oversized_group()
        if group is None:
            return None
        return InputError(
            "groups.too_big",
            name=group.name,
            members=len(event.playing_members(group)),
            players=len(event.players),
            most=len(event.players) // 2,
        )

    def _group_index(self, name: str) -> int:
        for index, group in enumerate(self.data.event.groups):
            if group.name == name:
                return index
        raise InputError("groups.unknown", name=name)

    def _make_group(self, name: str, members: list[str], replacing: str | None) -> Group:
        name = " ".join(name.split())
        if not name:
            raise InputError("groups.name_required")
        taken = {g.name.casefold() for g in self.data.event.groups if g.name != replacing}
        if name.casefold() in taken:
            raise InputError("groups.name_taken", name=name)
        for member in members:
            self._index_of(member)  # whoever is not a participant is refused by name
        listed = [person.name for person in self.data.participants if person.name in members]
        if len(listed) < 2:
            raise InputError("groups.members_required")
        return Group(name, listed)

    # -- earlier draws -------------------------------------------------------

    def set_avoid_past_draws(self, avoid: bool) -> None:
        """Turn on or off, for this event, that a draw avoids the earlier ones' pairs."""
        self.data.event.avoid_past_draws = avoid
        self._draw_changed()

    def set_ask_wishes(self, ask: bool) -> None:
        """Turn on or off, for this event, the optional step that asks for ideas by email."""
        self.data.event.ask_wishes = ask
        self._changed()  # it changes the emails, not who can draw whom

    def past_draws_note(self) -> tuple[str, dict[str, object]]:
        """What that rule does to the next draw, as a catalogue key and its values."""
        event = self.data.event
        if not event.avoid_past_draws:
            return "gui.past_draws_off", {}
        count = len(previous_draws(self.data, self.paths, self._clock))
        if not count:
            return "gui.past_draws_none", {}
        if len(event.players) - 1 <= GUESSABLE_OPTIONS:
            return "gui.past_draws_few", {"count": count}
        # Plenty of people, but the groups and restrictions leave somebody almost nobody.
        if event.fewest_options() <= GUESSABLE_OPTIONS:
            return "groups.past_draws_few", {"count": count}
        return "gui.past_draws_count", {"count": count}

    # -- gift, language ------------------------------------------------------

    def set_gift(
        self, day: str | int, month: int, min_budget: str | int, max_budget: str | int | None
    ) -> GiftDetails:
        """Set the exchange date and the budget; an empty maximum means no maximum.

        Values that cannot be saved are kept as this event's `gift_draft`, with the reason.
        """
        event_id = self.data.event.id
        try:
            self.data.gift = self._read_gift(day, month, min_budget, max_budget)
            self._changed()
        except InputError as e:
            typed_max = None if max_budget is None else str(max_budget)
            self._gift_drafts[event_id] = GiftDraft(
                str(day), month, str(min_budget), typed_max, problem=e
            )
            raise
        self.drop_gift_draft()
        return self.data.gift

    @property
    def gift_draft(self) -> GiftDraft | None:
        """What the open event has written in Gift that could not be saved, if anything."""
        return self._gift_drafts.get(self.data.event.id)

    def drop_gift_draft(self) -> None:
        """What is written is right again."""
        self._gift_drafts.pop(self.data.event.id, None)

    def gift_problem(self, event: EventData | None = None) -> InputError | None:
        """Why an event's gift details cannot be used, and what they go back to; None when fine."""
        event = event or self.data.event
        draft = self._gift_drafts.get(event.id)
        if draft is None:
            return None
        why = Catalog(self.data.language).text(draft.problem.key, **draft.problem.values)
        return InputError("gui.gift_wrong", problem=why, kept=self.gift_text(event.gift))

    def unsaved_gifts(self) -> list[tuple[str, InputError]]:
        """The events with something wrong written in Gift, by name: closing would lose it."""
        found = ((event.name, self.gift_problem(event)) for event in self.data.events)
        return [(name, problem) for name, problem in found if problem is not None]

    def gift_text(self, gift: GiftDetails | None = None) -> str:
        """A date and a budget in a few words; the open event's by default."""
        key, values = self._gift_key(gift or self.data.gift)
        return Catalog(self.data.language).text(key, **values)

    def _gift_key(self, gift: GiftDetails) -> tuple[str, dict[str, object]]:
        """The catalogue key and the values of `gift_text()`."""
        kind = "range"
        if gift.max_budget is None:
            kind = "min"
        elif gift.max_budget == gift.min_budget:
            kind = "fixed"
        return f"gui.gift_{kind}", {
            "date": EmailTemplate.exchange_date(gift, self.data.language),
            "min": gift.min_budget,
            "max": gift.max_budget,
        }

    def _read_gift(
        self, day: str | int, month: int, min_budget: str | int, max_budget: str | int | None
    ) -> GiftDetails:
        """The gift details that some typed values say."""
        exchange_day = self._whole_number(day)
        minimum = self._whole_number(min_budget)
        maximum = (
            None
            if max_budget is None or str(max_budget).strip() == ""
            else self._whole_number(max_budget)
        )
        if not 1 <= month <= 12:
            raise InputError("errors.date_invalid")
        if not 1 <= exchange_day <= calendar.monthrange(_LEAP_YEAR, month)[1]:
            raise InputError("errors.date_invalid")
        if minimum < 1:
            raise InputError("errors.budget_min")
        if maximum is not None and maximum < minimum:
            raise InputError("errors.budget_range")
        return GiftDetails(exchange_day, month, minimum, maximum)

    @staticmethod
    def _whole_number(value: str | int) -> int:
        try:
            return int(str(value).strip())
        except ValueError as e:
            raise InputError("errors.number_required") from e

    # -- events --------------------------------------------------------------

    def event_summaries(self) -> list[EventSummary]:
        """Every event, in saved order, with who takes part and how many draws went out."""
        return [
            EventSummary(
                id=event.id,
                name=event.name,
                taking_part=len(event.players),
                people=len(event.participants),
                gift=event.gift,
                draws=len(
                    DrawHistory(self.paths.event_history_dir(event.id), self._clock).records()
                ),
                current=event.id == self.data.active_event,
            )
            for event in self.data.events
        ]

    def switch_event(self, event_id: str) -> None:
        """Open another event: every step then works on it."""
        if event_id not in {event.id for event in self.data.events}:
            raise InputError("errors.unknown_event")
        self.data.active_event = event_id
        self._draw_changed()

    def create_event(self, name: str, copy_from: str | None = None) -> EventData:
        """
        Add an event and open it.

        Args:
            name: Its name, unique among the events (case-insensitive)
            copy_from: Id of an event whose people, restrictions, groups and gift
                details are copied, so a new edition needs no retyping; empty when None.
                The new event carries on from it: its draws avoid that one's pairs too
        """
        name = self._event_name(name, ignore=None)
        source = None if copy_from is None else self._event(copy_from)
        event = EventData(
            unique_id(name, {e.id for e in self.data.events} | self._ids_with_files()),
            name,
            participants=(
                [Person(p.name, p.email, p.active) for p in source.participants] if source else []
            ),
            restrictions=[list(pair) for pair in source.restrictions] if source else [],
            gift=source.gift if source else GiftDetails(),
            continues=source.id if source else None,
            avoid_past_draws=source.avoid_past_draws if source else True,
            # Only the switch: what people asked for was for the other exchange.
            ask_wishes=source.ask_wishes if source else False,
            groups=[Group(g.name, list(g.members)) for g in source.groups] if source else [],
        )
        self.data.events.append(event)
        self.data.active_event = event.id
        self._draw_changed()
        return event

    def _ids_with_files(self) -> set[str]:
        """The events that have something on disk, listed or not.

        A new event never takes one of them: it would come up with the draws or the
        ideas that a deleted one left behind.
        """
        found = set()
        for folder in (
            self.paths.history_dir,
            self.paths.draw_file("any").parent,
            self.paths.wishes_file("any").parent,
        ):
            if folder.is_dir():
                found |= {path.name.split(".")[0] for path in folder.iterdir()}
        return found

    def rename_event(self, event_id: str, name: str) -> None:
        """Rename an event; its id, and so its history, stay the same."""
        event = self._event(event_id)
        event.name = self._event_name(name, ignore=event_id)
        self._changed()

    def delete_event(self, event_id: str) -> list[Path]:
        """
        Delete an event with its people, restrictions, last draw, ideas and history.

        Returns:
            The files that could not be deleted because another program is using them:
            the event is gone all the same
        """
        event = self._event(event_id)
        if len(self.data.events) == 1:
            raise InputError("errors.last_event")
        self.data.events.remove(event)
        for other in self.data.events:
            if other.continues == event_id:
                other.continues = event.continues
        if self.data.active_event == event_id:
            self.data.active_event = self.data.events[0].id
            self._draw_changed()
        else:
            self._changed()
        self._gift_drafts.pop(event_id, None)
        left = [
            *DrawHistory(self.paths.event_history_dir(event_id), self._clock).clear(),
            *FileHandler.delete([self.paths.draw_file(event_id)]),
            *WishStore(self.paths.wishes_file(event_id), self._clock).delete(),
        ]
        self._forget_unlisted_addresses()
        return left

    def _event(self, event_id: str) -> EventData:
        for event in self.data.events:
            if event.id == event_id:
                return event
        raise InputError("errors.unknown_event")

    def _event_name(self, name: str, ignore: str | None) -> str:
        name = " ".join(name.split())
        if not name:
            raise InputError("errors.event_name_required")
        taken = {e.name.casefold() for e in self.data.events if e.id != ignore}
        if name.casefold() in taken:
            raise InputError("errors.event_name_taken", name=name)
        return name

    def set_language(self, code: str) -> None:
        """Switch the language of the window and of the emails."""
        if code not in available_languages():
            raise InputError("errors.unexpected", error=code)
        self.data.language = code
        self._changed()

    def language_name(self) -> str:
        """The language of the window and of the emails, called as in that language."""
        return available_languages()[self.data.language]

    # -- sender --------------------------------------------------------------

    @staticmethod
    def sender() -> str | None:
        """The configured Gmail address, if any."""
        return os.environ.get("MAILSENDER") or None

    def has_credentials(self) -> bool:
        """Whether a real delivery has the sender and the app password it needs."""
        return bool(os.environ.get("MAILSENDER") and os.environ.get("PASSWORD"))

    def save_sender(self, sender: str, password: str) -> None:
        """Save the Gmail address and its app password to the app folder's .env."""
        if not is_valid_email(sender.strip()):
            raise InputError("errors.email_invalid", email=sender.strip())
        if not password.strip():
            raise InputError("errors.password_required")
        try:
            write_credentials(self.paths.env_file, sender, password)
        except InvisibleFriendError as e:
            raise InputError("errors.save_failed", error=e) from e

    def check_account(self) -> None:
        """
        Sign in with the saved credentials and sign out again, sending nothing.

        Raises:
            InputError: If no sender is configured
            EmailError: If the server rejects the credentials or cannot be reached
        """
        if not self.has_credentials():
            raise InputError("errors.no_sender")
        EmailService(
            self.data.smtp_server,
            self.data.smtp_port,
            os.environ["MAILSENDER"],
            os.environ["PASSWORD"],
        ).check_login()

    # -- draws ---------------------------------------------------------------

    def _app(self) -> InvisibleFriendApp:
        """The command line's own flow, on the settings this window just saved."""
        return InvisibleFriendApp(
            self.paths.settings_file, self.paths, self.data.active_event, self._clock
        )

    def _check_drawable(self) -> None:
        if len(self.data.event.players) < 2:
            raise InputError("errors.not_enough_people")
        problem = self.group_problem()
        if problem is not None:
            raise problem

    @staticmethod
    def _draw(app: InvisibleFriendApp) -> dict[Person, Person]:
        """A new draw, with a failure explained: impossible is not the same as not found."""
        try:
            return app.generate_assignments()
        except ImpossibleDrawError as e:
            grouped = bool(app.config.event.groups)
            raise InputError(
                "groups.draw_impossible" if grouped else "errors.draw_impossible"
            ) from e
        except AssignmentError as e:
            raise InputError("errors.draw_not_found") from e

    def run_test_draw(self) -> dict[str, str]:
        """Make a draw that is shown but never sent nor archived."""
        self._check_drawable()
        self._changed()
        app = self._app()
        assignments = self._draw(app)
        self.test_draw = app.secret_santa_service.get_formatted_assignments(assignments)
        self.test_overlap = app.overlap
        return self.test_draw

    def preview_email(self) -> tuple[str, str]:
        """Subject and body of one email from the test draw, exactly as it would be sent."""
        if not self.test_draw:
            raise InputError("errors.no_test_draw")
        giver, receiver = next(iter(self.test_draw.items()))
        language = self.data.language
        wishes = wishes_for_draw(self.data, self.paths, self._clock)
        wish = None if wishes is None else wishes.get(receiver)
        body = EmailTemplate.render_body(giver, receiver, self.data.gift, language, wish)
        return EmailTemplate.subject(language), body

    def send(self, progress: Callable[[int, int], None] | None = None) -> SendResult:
        """
        Make a NEW draw, email it for real and archive it.

        The test draw is deliberately not reused: the organiser may have seen it.
        Runs on a worker thread in the window, so it must not touch Tk.

        Args:
            progress: Called with (done, total) after each recipient

        Raises:
            InputError: If the sender is missing, Gift has a wrong value or no draw is possible
            EmailError: If the SMTP session cannot be opened at all (nothing was sent)
            WishesUnreadableError: If the ideas for the emails cannot be read (the same)
        """
        if not self.has_credentials():
            raise InputError("errors.no_sender")
        self._check_drawable()
        problem = self.gift_problem()
        if problem is not None:
            raise problem
        self._changed()
        app = self._app()
        assignments = self._draw(app)
        sent, failed, record = app.deliver(assignments, progress)
        self.test_draw = None
        return SendResult(sent, failed, record, app.overlap)

    def history_records(self) -> list[DrawRecord]:
        """The archived draws, newest first."""
        return self.history.records()

    def current_draw(self) -> DrawRecord | None:
        """The last draw sent for the coming exchange, if any: last year's does not count."""
        return self.history.current(self.data.gift)

    def days_left(self) -> int:
        """Days until the open event's exchange: 0 is today."""
        today = self._clock().date()
        return (self.data.gift.next_exchange(today) - today).days

    def ready_to_email(self) -> bool:
        """Whether a real delivery has the people, the gift details and the sender it needs."""
        return (
            len(self.data.event.players) >= 2
            and self.group_problem() is None
            and self.gift_draft is None
            and self.has_credentials()
        )

    def tab_states(self) -> dict[str, Step]:
        """How each of the window's three steps stands, in a few words: "people", "gift", "draw"."""
        event = self.data.event
        people = self._people_step()
        if people.state == "done":
            values: dict[str, object] = {
                "active": len(event.players),
                "count": len(event.participants),
            }
            people = Step("people", "done", "gui.people_count", values)
        elif self.group_problem() is not None:
            people = Step("people", "missing", "gui.tab_people_group")
        else:
            people = Step("people", "missing", "gui.tab_people_few")
        gift = self._gift_step()
        if gift.state != "done":
            gift = Step("gift", "missing", "gui.tab_gift_wrong")
        return {"people": people, "gift": gift, "draw": self._draw_state(people)}

    def _gift_step(self) -> Step:
        """The date and the budget: there always are some, unless something wrong was written."""
        problem = self.gift_problem()
        if problem is not None:
            return Step("gift", "missing", problem.key, problem.values)
        key, values = self._gift_key(self.data.gift)
        return Step("gift", "done", key, values)

    def _draw_state(self, people: Step) -> Step:
        """The draw itself: sent, ready or what it is waiting for."""
        sent = self.current_draw()
        if sent is not None:
            if sent.undelivered():
                return Step("draw", "missing", "gui.tab_draw_failed")
            when = Catalog(self.data.language).date(sent.created.day, sent.created.month)
            return Step("draw", "done", "gui.tab_draw_sent", {"date": when})
        if people.state != "done":
            return Step("draw", "todo", "gui.tab_draw_people")
        if self.gift_draft is not None:
            return Step("draw", "todo", "gui.tab_draw_gift")
        if not self.has_credentials():
            return Step("draw", "missing", "gui.tab_draw_account")
        return Step("draw", "todo", "gui.tab_draw_ready")

    def checklist(self) -> list[Step]:
        """What a real draw goes out with, to look over before sending it."""
        if self.data.event.ask_wishes:
            wishes = self._wishes_step()
        else:
            wishes = Step("wishes", "todo", "wishes.step_off")
        return [self._people_step(), self._gift_step(), wishes, self._sender_step()]

    def kept_apart(self) -> dict[str, list[str]]:
        """For each participant, the groups they are in and whoever they are paired with."""
        event = self.data.event
        found: dict[str, list[str]] = {person.name: [] for person in event.participants}
        for group in event.groups:
            for name in group.members:
                found[name].append(group.name)
        for first, second in event.restrictions:
            found[first].append(second)
            found[second].append(first)
        return found

    def _sender_step(self) -> Step:
        if not self.has_credentials():
            return Step("sender", "missing", "gui.sender_missing")
        address = mask_email(self.sender() or "")
        values: dict[str, object] = {"sender": address, "language": self.language_name()}
        return Step("sender", "done", "gui.step_sender_done", values)

    def trials(self) -> list[Step]:
        """The optional tests before a draw, which send none: of the draw and of the email."""
        if self.test_draw:
            draw = Step("test_draw", "done", _TEST_DRAW_TEXTS[self.test_overlap])
        else:
            draw = Step("test_draw", "todo", "gui.step_test_draw_todo")
        return [draw, self._test_email_step()]

    def _people_step(self) -> Step:
        event = self.data.event
        if len(event.players) < 2:
            return Step("people", "missing", "errors.not_enough_people")
        problem = self.group_problem()
        if problem is not None:
            return Step("people", "missing", problem.key, problem.values)
        # Sharing an address is allowed (a family with one mailbox), so it is
        # pointed out without holding anything up.
        shared = event.shared_addresses()
        # The texts that also count the groups, only for an event that has any.
        section = "groups" if event.groups else "gui"
        return Step(
            "people",
            "done",
            f"{section}.step_people_shared" if shared else f"{section}.step_people_done",
            {
                "active": len(event.players),
                "count": len(event.participants),
                "restrictions": len(event.restrictions),
                "groups": len(event.groups),
                "names": "; ".join(", ".join(names) for names in shared),
            },
        )

    def _test_email_step(self) -> Step:
        checks = self.address_checks()
        count = len(self.data.event.players)
        tried = [checks[p.email] for p in self.data.event.players if p.email in checks]
        failed = sum(1 for check in tried if not check.delivered)
        values: dict[str, object] = {"count": count}
        if failed:
            return Step(
                "test_email", "missing", "gui.step_test_email_failed", {**values, "failed": failed}
            )
        if not tried:
            return Step("test_email", "todo", "gui.step_test_email_todo")
        if len(tried) < count:
            return Step(
                "test_email", "todo", "gui.step_test_email_some", {**values, "sent": len(tried)}
            )
        return Step("test_email", "done", "gui.step_test_email_done", values)

    def _wishes_step(self) -> Step:
        """How asking for ideas goes: optional, so answers that never come hold nothing up."""
        if self.current_draw() is not None:
            return Step("wishes", "done", "wishes.step_locked")
        try:
            found = self.wish_store.current(self.data.gift)
        except WishesUnreadableError as e:
            return Step("wishes", "missing", ideas_problem(e))
        if found is None:
            return Step("wishes", "todo", "wishes.step_todo")
        players = self.data.event.players
        failed = 0
        for person in players:
            answers = found.people.get(person.name)
            sent = answers.last_email(person.email) if answers else None
            failed += sent is not None and not sent.delivered
        if failed:
            values: dict[str, object] = {"failed": failed, "count": len(players)}
            return Step("wishes", "missing", "wishes.step_failed", values)
        counts = tally(found.wish(person.name) for person in players)
        if counts["none"]:
            return Step("wishes", "todo", "wishes.summary", {**counts})
        return Step("wishes", "done", "wishes.step_done", {**counts})

    # -- test emails, resends ------------------------------------------------

    def _email_service(self, gift: GiftDetails, language: str) -> EmailService:
        return EmailService(
            self.data.smtp_server,
            self.data.smtp_port,
            os.environ["MAILSENDER"],
            os.environ["PASSWORD"],
            gift=gift,
            language=language,
        )

    def send_test_emails(
        self,
        progress: Callable[[int, int], None] | None = None,
        names: list[str] | None = None,
    ) -> BatchResult:
        """
        Email participants a test that reveals nothing, to prove their address works.

        Not a draw: nothing is archived. Runs on a worker thread in the window.

        Args:
            progress: Called with (done, total) after each recipient
            names: The people to write to; everyone taking part when None
        """
        if not self.has_credentials():
            raise InputError("errors.no_sender")
        if not self.data.event.players:
            raise InputError("errors.no_participants")
        # Only the people taking part: the others will not get the real email either.
        emails = {person.name: person.email for person in self.data.event.players}
        if names is not None:
            for name in names:
                if name not in emails:
                    raise InputError("errors.unknown_person", name=name)
            emails = {name: address for name, address in emails.items() if name in names}
        # An empty pick must never fall back to writing to everybody.
        if not emails:
            raise InputError("errors.nobody_chosen")
        outcomes: dict[str, bool] = {}
        sent, _ = self._email_service(self.data.gift, self.data.language).send_test_emails(
            emails, progress=progress, on_delivery=outcomes.__setitem__
        )
        when = self._clock().replace(microsecond=0)
        self._save_address_checks(
            self.address_checks()
            | {emails[name]: AddressCheck(ok, when) for name, ok in outcomes.items()}
        )
        return BatchResult(
            sent, sorted((name for name, ok in outcomes.items() if not ok), key=str.casefold)
        )

    def address_checks(self) -> dict[str, AddressCheck]:
        """
        How the last test email to each address went, leaving out the old ones.

        Kept by address, not by name: a corrected address starts unchecked, and one
        that works is known to work in every event. "Delivered" means that the
        server accepted it, not that anybody read it.
        """
        stored = self._window_state().get("test_emails")
        if not isinstance(stored, dict):
            return {}
        oldest = self._clock() - timedelta(days=CHECK_DAYS)
        checks = {}
        for address, entry in stored.items():
            try:
                check = AddressCheck(
                    entry["delivered"] is True, datetime.fromisoformat(entry["when"])
                )
                if check.when >= oldest:
                    checks[str(address)] = check
            except (KeyError, TypeError, ValueError):
                continue  # edited by hand: as if it had never been tested
        return checks

    def _save_address_checks(self, checks: dict[str, AddressCheck]) -> None:
        """Remember the checks of the addresses still in some event, and only those."""
        listed = {person.email for event in self.data.events for person in event.participants}
        state = self._window_state()
        state["test_emails"] = {
            address: {"delivered": check.delivered, "when": check.when.isoformat()}
            for address, check in checks.items()
            if address in listed
        }
        try:
            self._save_window_state(state)
        except InvisibleFriendError as e:
            # The emails did go out: failing here would say the opposite.
            logger.warning("Could not remember how the test emails went: %s", e)

    def _forget_unlisted_addresses(self) -> None:
        """Somebody left or changed address: do not keep the old one around."""
        if self._window_state().get("test_emails"):
            self._save_address_checks(self.address_checks())

    def recipients(self, record: DrawRecord) -> list[Recipient]:
        """
        The people of a draw with the address a resend would use and how their email went.

        The address is the one they have now in Participants, so a corrected typo
        is picked up; someone no longer listed falls back to the address used then.
        """
        current = {person.name: person.email for person in self.data.participants}
        rows = []
        # Alphabetical, whatever order the record keeps: a list in draw order
        # would let the next row give away each person's receiver.
        for name in sorted(record.assignments, key=str.casefold):
            delivery = record.deliveries.get(name)
            address = current.get(name) or (delivery.email if delivery else "")
            outcome = None if delivery is None else delivery.delivered
            status = {None: "unknown", True: "sent", False: "failed"}[outcome]
            rows.append(Recipient(name, address, status))
        return rows

    def resend(
        self,
        record: DrawRecord,
        names: list[str] | None = None,
        progress: Callable[[int, int], None] | None = None,
    ) -> BatchResult:
        """
        Send a draw's emails again: the SAME assignment, never a new draw.

        The emails carry the gift details, ideas and language the draw was sent with;
        the address is each person's current one (see `recipients`).

        Args:
            record: The archived draw
            names: The givers to resend to; everyone in the draw when None
            progress: Called with (done, total) after each recipient
        """
        if not self.has_credentials():
            raise InputError("errors.no_sender")
        # Re-read it: an earlier resend may have updated the file since it was listed.
        fresh = next((r for r in self.history.records() if r.path == record.path), record)
        targets = sorted(fresh.assignments, key=str.casefold) if names is None else names
        addresses = {row.name: row.email for row in self.recipients(fresh)}
        emails = {name: addresses[name] for name in targets if addresses.get(name)}
        missing = [name for name in targets if not addresses.get(name)]
        if not emails:
            raise InputError("errors.no_address", names=", ".join(missing))

        service = self._email_service(
            fresh.gift or self.data.gift, fresh.language or self.data.language
        )
        outcomes: dict[str, bool] = {}
        sent, _ = service.send_assignments(
            {name: fresh.assignments[name] for name in emails},
            emails,
            progress=progress,
            on_delivery=outcomes.__setitem__,
            wishes=fresh.wishes,
        )
        when = self._clock().replace(microsecond=0)
        try:
            self.history.update_deliveries(
                fresh, {name: Delivery(emails[name], ok, when) for name, ok in outcomes.items()}
            )
        except InvisibleFriendError as e:
            # The emails did go out: failing here would invite to send them again.
            logger.warning("Could not note in the history how the resend went: %s", e)
        failed = sorted((name for name, ok in outcomes.items() if not ok), key=str.casefold)
        return BatchResult(sent, failed, missing)

    # -- tutorial ------------------------------------------------------------

    def _window_state(self) -> dict[str, object]:
        try:
            state = json.loads((self.paths.config_dir / WINDOW_STATE).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        return state if isinstance(state, dict) else {}

    def _save_window_state(self, state: dict[str, object]) -> None:
        FileHandler.write_text_atomically(
            self.paths.config_dir / WINDOW_STATE,
            json.dumps(state, indent=2, ensure_ascii=False) + "\n",
        )

    def tutorial_pending(self) -> bool:
        """Whether the guided tour has never been finished or skipped."""
        return not self._window_state().get("tutorial_done")

    def mark_tutorial_done(self) -> None:
        """Remember that the tour was seen, so it does not open again by itself."""
        state = self._window_state()
        state["tutorial_done"] = True
        self._save_window_state(state)
