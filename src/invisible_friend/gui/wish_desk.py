"""What the ideas beside the gift do, without the window.

Asking people by email what they would like, reading their replies and going over
them before the draw. Like `controller.py`, whose settings and validation it uses,
it never touches Tk. Nothing here knows who gives to whom, and once the draw is
sent everything is locked: its emails already carry the ideas.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from invisible_friend.exceptions import (
    EmailError,
    InvisibleFriendError,
    LoginRejectedError,
    MailboxRefusedError,
    ServerUnreachableError,
    WishesUnreadableError,
)
from invisible_friend.gui.controller import BatchResult, GuiController, InputError
from invisible_friend.history import Delivery
from invisible_friend.models import Wish
from invisible_friend.services.reply_service import ReplyService, imap_server
from invisible_friend.utils.logger import get_logger
from invisible_friend.wishes import Answers, WishRound, tally

logger = get_logger(__name__)

# How much of somebody's words fits in the list; the dialog shows them whole.
EXCERPT = 90


@dataclass(frozen=True)
class WishRow:
    """One person of the list of ideas."""

    name: str
    email: str
    state: str  # "ideas", "unsure", "none" (no reply) or "empty" (a reply with nothing in it)
    excerpt: str
    files: bool  # they sent pictures or files, which the app does not pass on
    asked: bool  # an email that asks for ideas got to their current address
    mail: str  # catalogue key: how the last one went
    mail_values: dict[str, object] = field(default_factory=dict)


class WishDesk:
    """
    What can be done about the ideas, on the controller's open event.

    Whatever looks at the ideas raises WishesUnreadableError while they cannot be read.
    """

    def __init__(self, controller: GuiController) -> None:
        """
        Initialize the desk; it keeps no state of its own.

        Args:
            controller: The window's controller
        """
        self.controller = controller

    # -- what there is -------------------------------------------------------

    def locked(self) -> bool:
        """Whether the draw is already sent, and with it the ideas."""
        return self.controller.current_draw() is not None

    def current(self) -> WishRound | None:
        """The request for the coming exchange, if anybody was asked."""
        return self.controller.wish_store.current(self.controller.data.gift)

    def rows(self) -> list[WishRow]:
        """Everyone taking part, in the participants' order."""
        return self.rows_of(self.current())

    def rows_of(self, found: WishRound | None) -> list[WishRow]:
        """The same with a request already at hand; None is that nobody was asked."""
        rows = []
        for person in self.controller.data.event.players:
            answers = (found.people.get(person.name) if found else None) or Answers(0)
            wish = answers.wish(person.name)
            state = "empty" if wish.state == "none" and answers.messages else wish.state
            last = answers.last_email(person.email)
            key, values = "wishes.mail_none", {}
            if last is not None:
                kind = "reminded" if last is answers.reminded else "asked"
                key = f"wishes.mail_{kind if last.delivered else 'failed'}"
                values = {"day": last.when.day, "month": last.when.month}
            rows.append(
                WishRow(
                    person.name,
                    person.email,
                    state,
                    _excerpt(answers.texts()),
                    any(message.files for message in answers.messages),
                    any(
                        sent is not None and sent.delivered and sent.email == person.email
                        for sent in (answers.asked, answers.reminded)
                    ),
                    key,
                    {**values},
                )
            )
        return rows

    def summary(self) -> dict[str, int]:
        """How many people gave ideas, do not know, or have not said."""
        found = self.current()
        players = self.controller.data.event.players
        return tally(found.wish(p.name) if found else Wish("none") for p in players)

    def last_read(self) -> datetime | None:
        """When the replies were last read."""
        found = self.current()
        return found.read if found else None

    def answers(self, name: str) -> Answers:
        """Everything about one person: their messages and the organiser's correction."""
        found = self.current()
        return (found.people.get(name) if found else None) or Answers(0)

    def to_read(self) -> bool:
        """Whether there can be replies the draw should wait for."""
        if not self.controller.data.event.ask_wishes or self.locked():
            return False
        try:
            return self.current() is not None
        except WishesUnreadableError:
            return True  # trying to read them will say what is wrong

    # -- emails --------------------------------------------------------------

    def ask(
        self,
        names: list[str],
        reminder: bool = False,
        progress: Callable[[int, int], None] | None = None,
    ) -> BatchResult:
        """
        Email people to ask what they would like, or to remind them to say it.

        Doing it again resends it: each person keeps their own code. Runs on a worker
        thread in the window, so it must not touch Tk.

        Args:
            names: The people to write to
            reminder: Whether it is the reminder
            progress: Called with (done, total) after each recipient

        Raises:
            InputError: If the draw is already sent, something is missing, or Gift has a
                wrong value: the email says the date and the budget
            EmailError: If the SMTP session cannot be opened at all (nothing was sent)
        """
        control = self.controller
        self._check_open()
        problem = control.gift_problem()
        if problem is not None:
            raise problem
        if reminder and self.current() is None:
            raise InputError("wishes.error_not_asked")
        players = {person.name: person.email for person in control.data.event.players}
        for name in names:
            if name not in players:
                raise InputError("errors.unknown_person", name=name)
        emails = {name: address for name, address in players.items() if name in names}
        if not emails:
            raise InputError("errors.nobody_chosen")

        gift, store = control.data.gift, control.wish_store
        requests: list[WishRound] = []
        outcomes: dict[str, bool] = {}
        # The codes are only saved once signed in: an attempt that never gets there
        # must not look like a request that people could have answered.
        sent, _ = control._email_service(gift, control.data.language).send_wish_requests(
            emails,
            lambda name: requests[-1].reference(name),
            reminder,
            progress=progress,
            on_delivery=outcomes.__setitem__,
            on_session=lambda: requests.append(store.ensure(gift, emails)),
        )
        when = control._clock().replace(microsecond=0)
        deliveries = {name: Delivery(emails[name], ok, when) for name, ok in outcomes.items()}
        try:
            store.note_sent(gift, deliveries, reminder)
        except InvisibleFriendError:
            # The emails did go out, and the codes in them are already saved.
            logger.warning("Could not note how the emails that ask for ideas went")
        return BatchResult(
            sent, sorted((name for name, ok in outcomes.items() if not ok), key=str.casefold)
        )

    def read(self, progress: Callable[[int, int], None] | None = None) -> list[str]:
        """
        Read the new replies from the sender's mailbox, changing nothing in it.

        Args:
            progress: Called with (done, total) after each reply

        Returns:
            Who has a new reply, in the participants' order

        Raises:
            InputError: If the draw is already sent, nobody was asked, or the server
                gives an error while reading
            EmailError: If the account cannot be reached, signed in to or read at all
        """
        control = self.controller
        self._check_open()
        found = self.current()
        if found is None:
            raise InputError("wishes.error_not_asked")
        known = {message.id for answers in found.people.values() for message in answers.messages}
        service = ReplyService(
            imap_server(control.data.smtp_server),
            os.environ["MAILSENDER"],
            os.environ["PASSWORD"],
        )
        try:
            replies = service.fetch(found.code, found.started.date(), known, progress)
        except (LoginRejectedError, MailboxRefusedError, ServerUnreachableError):
            raise
        except EmailError as e:
            raise InputError("wishes.error_read", error=e) from e
        added = set(control.wish_store.add_replies(control.data.gift, replies))
        return [person.name for person in control.data.participants if person.name in added]

    def _check_open(self) -> None:
        """Emails and replies need the draw not to be sent yet, and an account."""
        if self.locked():
            raise InputError("wishes.error_locked")
        if not self.controller.has_credentials():
            raise InputError("errors.no_sender")
        if not self.controller.data.event.players:
            raise InputError("errors.no_participants")

    # -- corrections ---------------------------------------------------------

    def correct(self, name: str, text: str) -> None:
        """Put something in better words; whatever they write later is added to it."""
        self._edit(name, text)

    def restore(self, name: str) -> None:
        """Drop the correction: what counts is what they wrote."""
        self._edit(name, None)

    def _edit(self, name: str, text: str | None) -> None:
        if self.locked():
            raise InputError("wishes.error_locked")
        self.controller.wish_store.correct(self.controller.data.gift, name, text)


def _excerpt(texts: list[str]) -> str:
    """The start of what somebody wrote, on one line."""
    line = "  ·  ".join(" ".join(text.split()) for text in texts)
    return line if len(line) <= EXCERPT else f"{line[:EXCERPT].rstrip()}…"
