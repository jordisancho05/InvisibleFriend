"""Tests for the Ideas view without the window: asking, reading, going over and sending.

Emails go to a patched `smtplib.SMTP_SSL` and replies come from a mailbox in memory.
"""

import imaplib
import os
import re
import smtplib
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from email import message_from_string, policy
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from invisible_friend.config import Config
from invisible_friend.exceptions import (
    LoginRejectedError,
    WishesDamagedError,
    WishesUnreadableError,
)
from invisible_friend.gui.controller import GuiController, InputError
from invisible_friend.gui.wish_desk import EXCERPT, WishDesk
from invisible_friend.i18n import Catalog
from invisible_friend.models import Wish
from invisible_friend.paths import app_paths
from invisible_friend.utils import file_handler
from tests.mailbox import FakeMailbox, reply

NAMES = ("Alice", "Bob", "Charlie", "Diana")
MONDAY = datetime(2026, 12, 7, 10, 0)
FRIDAY = datetime(2026, 12, 11, 18, 0)


class Clock:
    def __init__(self) -> None:
        self.now = MONDAY

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def control(clock: Clock, monkeypatch: pytest.MonkeyPatch) -> GuiController:
    """Four people, a sender and the ideas step on."""
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)
    controller = GuiController(app_paths(), clock)
    for name in NAMES:
        controller.add_person(name, f"{name.lower()}@example.com")
    controller.set_gift(24, 12, 30, None)
    controller.save_sender("organiser@gmail.com", "app-password")
    controller.set_ask_wishes(True)
    return controller


@pytest.fixture
def desk(control: GuiController) -> WishDesk:
    return WishDesk(control)


def _messages(mock_smtp: MagicMock) -> dict[str, tuple[str, str]]:
    """Recipient -> (subject, body) of everything handed to the patched server."""
    connection = mock_smtp.return_value.__enter__.return_value
    found = {}
    for call in connection.sendmail.call_args_list:
        message = message_from_string(call.args[2], policy=policy.default)
        body = message.get_body(("plain",))
        assert body is not None
        found[call.args[1]] = (str(message["Subject"]), str(body.get_content()))
    return found


def _ask(
    desk: WishDesk, *names: str, reminder: bool = False, refused: str = ""
) -> dict[str, tuple[str, str]]:
    def sendmail(sender: str, recipient: str, message: str) -> None:
        if recipient == refused:
            raise smtplib.SMTPRecipientsRefused({recipient: (550, b"no such user")})

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        mock_smtp.return_value.__enter__.return_value.sendmail.side_effect = sendmail
        desk.ask(list(names or NAMES), reminder)
    return _messages(mock_smtp)


def _code(desk: WishDesk, name: str) -> str:
    found = desk.current()
    assert found is not None
    return found.reference(name)


def _answer(desk: WishDesk, *answers: tuple[str, str]) -> list[str]:
    """People reply and the app reads it."""
    mailbox = FakeMailbox()
    for name, text in answers:
        subject = f"Re: Ideas ({_code(desk, name)})"
        mailbox.add(reply(subject, text, f"{name.lower()}@example.com"), FRIDAY)
    with patch("imaplib.IMAP4_SSL", mailbox):
        return desk.read()


def _send(control: GuiController) -> dict[str, tuple[str, str]]:
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        control.send()
    return _messages(mock_smtp)


def _step(control: GuiController) -> tuple[str, str]:
    return next((s.state, s.key) for s in control.checklist() if s.id == "wishes")


def _refused(excinfo: pytest.ExceptionInfo[InputError]) -> str:
    return excinfo.value.key


def test_the_step_is_optional_and_off_by_default(control: GuiController) -> None:
    """Whoever does not want it is held up by nothing and sends the same emails as always."""
    fresh = control.create_event("Reyes")
    assert not fresh.ask_wishes
    assert _step(control) == ("todo", "wishes.step_off")
    control.switch_event(control.data.events[0].id)
    assert _step(control) == ("todo", "wishes.step_todo")

    control.set_ask_wishes(False)
    assert _step(control) == ("todo", "wishes.step_off")
    assert control.ready_to_email()
    messages = _send(control)

    assert not Config(app_paths().settings_file, app_paths().env_file).event.ask_wishes
    for _, body in messages.values():
        assert "ha pedido" not in body
        assert "sorprender" not in body


def test_the_draw_never_waits_for_the_ideas(control: GuiController) -> None:
    """With the step on and nobody asked, the draw goes out as always."""
    messages = _send(control)

    assert len(messages) == len(NAMES)
    assert all("sorprender" not in body for _, body in messages.values())


def test_everybody_is_asked_with_their_own_code(desk: WishDesk) -> None:
    """The code in the subject is what tells whose reply it is."""
    messages = _ask(desk)

    subjects = {subject for subject, _ in messages.values()}
    assert len(subjects) == len(NAMES)
    for name in NAMES:
        subject, body = messages[f"{name.lower()}@example.com"]
        assert _code(desk, name) in subject
        assert body.startswith(f"Hola {name},")
        assert not any(other in body for other in NAMES if other != name)
    assert [row.mail for row in desk.rows()] == ["wishes.mail_asked"] * 4
    assert all(row.asked for row in desk.rows())


def test_the_request_and_the_reminder_can_be_resent(desk: WishDesk, clock: Clock) -> None:
    """Same code each time, so an answer to any of them is understood."""
    first = _ask(desk)["bob@example.com"][0]
    again = _ask(desk, "Bob")
    clock.now = FRIDAY
    reminder = _ask(desk, "Bob", reminder=True)
    repeated = _ask(desk, "Bob", reminder=True)

    assert again["bob@example.com"][0] == first
    assert list(reminder) == ["bob@example.com"], "only who was picked"
    assert reminder["bob@example.com"][0].startswith("Recordatorio")
    assert reminder == repeated
    assert _code(desk, "Bob") in reminder["bob@example.com"][0]
    assert [row.mail for row in desk.rows()] == [
        "wishes.mail_asked", "wishes.mail_reminded", "wishes.mail_asked", "wishes.mail_asked",
    ]  # fmt: skip


def test_a_bounced_request_is_pointed_out(control: GuiController, desk: WishDesk) -> None:
    """Its address can be fixed, and it is then asked again."""
    _ask(desk, refused="bob@example.com")
    row = desk.rows()[1]
    assert (row.mail, row.asked) == ("wishes.mail_failed", False)
    assert _step(control) == ("missing", "wishes.step_failed")

    control.update_person("Bob", "Bob", "bob.new@example.com")
    assert desk.rows()[1].mail == "wishes.mail_none"
    assert list(_ask(desk, "Bob")) == ["bob.new@example.com"]

    assert desk.rows()[1].asked
    assert _step(control) == ("todo", "wishes.summary")


def test_a_failed_login_is_not_a_request(control: GuiController, desk: WishDesk) -> None:
    """Nobody got anything, so there is nothing to wait for."""
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        connection = mock_smtp.return_value.__enter__.return_value
        connection.login.side_effect = smtplib.SMTPAuthenticationError(535, b"rejected")
        with pytest.raises(LoginRejectedError):
            desk.ask(list(NAMES))

    assert desk.current() is None
    assert _step(control) == ("todo", "wishes.step_todo")


@pytest.mark.parametrize(
    ("names", "reminder", "key"),
    [
        ([], False, "errors.nobody_chosen"),
        (["Nobody"], False, "errors.unknown_person"),
        (["Diana"], False, "errors.unknown_person"),
        (["Alice"], True, "wishes.error_not_asked"),
    ],
    ids=["nobody", "unknown", "left out", "reminder first"],
)
def test_a_wrong_pick_sends_nothing(
    control: GuiController, desk: WishDesk, names: list[str], reminder: bool, key: str
) -> None:
    """An empty pick never means everybody."""
    control.set_active("Diana", False)

    with patch("smtplib.SMTP_SSL") as mock_smtp, pytest.raises(InputError) as excinfo:
        desk.ask(names, reminder)

    assert _refused(excinfo) == key
    mock_smtp.assert_not_called()


def test_an_account_is_needed(
    desk: WishDesk, monkeypatch: pytest.MonkeyPatch
) -> None:  # fmt: skip
    """Without it there is nobody to send from, nor a mailbox to read."""
    monkeypatch.delenv("PASSWORD")

    for action in (lambda: desk.ask(["Alice"]), desk.read):
        with pytest.raises(InputError) as excinfo:
            action()
        assert _refused(excinfo) == "errors.no_sender"


def test_the_replies_are_matched_to_who_wrote_them(
    control: GuiController, desk: WishDesk, clock: Clock
) -> None:
    """The whole point: the organiser copies nothing."""
    _ask(desk)
    clock.now = FRIDAY

    new = _answer(
        desk, ("Diana", "ok gracias"), ("Bob", "No lo tengo nada claro"), ("Alice", "Una bufanda")
    )

    assert new == ["Alice", "Bob", "Diana"], "in the participants' order, not the arrival's"
    assert [(row.name, row.state) for row in desk.rows()] == [
        ("Alice", "ideas"), ("Bob", "unsure"), ("Charlie", "none"), ("Diana", "empty"),
    ]  # fmt: skip
    assert desk.summary() == {"ideas": 1, "unsure": 1, "none": 2}
    assert desk.last_read() == FRIDAY
    assert _step(control) == ("todo", "wishes.summary")
    assert _answer(desk, ("Diana", "ok gracias")) == [], "it was already read"


def test_the_replies_of_a_gmail_in_catalan_are_understood(
    control: GuiController, desk: WishDesk
) -> None:
    """As in the first real try-out: the line above the quote counted as an idea."""
    _ask(desk)
    head = (
        "\n\nMissatge de l'adreça <organiser.invisible@example.com> del dia dv., 11 de\n"
        "des. 2026 a les 3:00:\n\n> Hola,\n>\n> Dentro de poco haremos el sorteo\n"
    )

    _answer(
        desk,
        ("Alice", f"Una bufanda azul{head}"),
        ("Alice", f"No, eso no. Mejor una novela{head}"),
        ("Bob", f"Ni idea, la verdad{head}"),
    )

    assert [row.state for row in desk.rows()] == ["ideas", "unsure", "none", "none"]
    assert "Missatge" not in "".join(body for _, body in _send(control).values())
    assert control.history_records()[0].wishes["Alice"] == Wish(
        "ideas", ("Una bufanda azul", "No, eso no. Mejor una novela")
    )


def test_reading_needs_a_request(desk: WishDesk) -> None:
    """No connection is opened to look for answers to nothing."""
    with patch("imaplib.IMAP4_SSL") as mock_imap, pytest.raises(InputError) as excinfo:
        desk.read()

    assert _refused(excinfo) == "wishes.error_not_asked"
    mock_imap.assert_not_called()


def test_an_error_while_reading_says_so(desk: WishDesk) -> None:
    """Not every problem is the password or the connection."""
    _ask(desk)
    mailbox = FakeMailbox(select_error=imaplib.IMAP4.error("odd"))

    with patch("imaplib.IMAP4_SSL", mailbox), pytest.raises(InputError) as excinfo:
        desk.read()

    assert _refused(excinfo) == "wishes.error_read"
    assert "odd" in Catalog("es").text(excinfo.value.key, **excinfo.value.values)


def test_a_long_answer_is_shortened_in_the_list(desk: WishDesk) -> None:
    """One line each; the dialog shows it whole."""
    _ask(desk)
    _answer(desk, ("Alice", "Una bufanda\nroja\n" + "muy larga " * 30))

    excerpt = desk.rows()[0].excerpt

    assert excerpt.startswith("Una bufanda roja muy larga")
    assert "\n" not in excerpt
    assert len(excerpt) <= EXCERPT + 1


def test_the_draw_carries_the_ideas_of_the_right_person(
    control: GuiController, desk: WishDesk
) -> None:
    """Each giver reads their own receiver's ideas, in the receiver's words, and no others."""
    ideas = {"Alice": "Una bufanda", "Bob": "Un libro", "Charlie": "No tengo ni idea"}
    _ask(desk)
    _answer(desk, *ideas.items())

    messages = _send(control)

    record = control.history_records()[0]
    for giver, receiver in record.assignments.items():
        body = messages[f"{giver.lower()}@example.com"][1]
        for name, text in ideas.items():
            assert (text in body) == (name == receiver)
        assert ("no ha dicho qué le gustaría" in body) == (receiver == "Diana")
        assert ("no tiene claro qué pedir" in body) == (receiver == "Charlie")
    assert record.wishes == {
        "Alice": Wish("ideas", ("Una bufanda",)),
        "Bob": Wish("ideas", ("Un libro",)),
        "Charlie": Wish("unsure", ("No tengo ni idea",)),
        "Diana": Wish("none"),
    }


def test_after_the_draw_the_ideas_are_locked(control: GuiController, desk: WishDesk) -> None:
    """Its emails already carry them: a change would only reach some."""
    _ask(desk)
    _answer(desk, ("Alice", "Una bufanda"))
    assert desk.to_read() and not desk.locked()
    _send(control)

    assert desk.locked() and not desk.to_read()
    assert _step(control) == ("done", "wishes.step_locked")
    for action in (
        lambda: desk.ask(["Alice"]),
        lambda: desk.ask(["Alice"], reminder=True),
        desk.read,
        lambda: desk.correct("Alice", "Un coche"),
        lambda: desk.restore("Alice"),
    ):
        with (
            patch("smtplib.SMTP_SSL") as mock_smtp,
            patch("imaplib.IMAP4_SSL") as mock_imap,
            pytest.raises(InputError) as excinfo,
        ):
            action()
        assert _refused(excinfo) == "wishes.error_locked"
        mock_smtp.assert_not_called()
        mock_imap.assert_not_called()
    assert desk.rows()[0].excerpt == "Una bufanda", "they can still be looked at"


def test_a_resend_is_the_very_same_email(control: GuiController, desk: WishDesk) -> None:
    """Whatever happens to the ideas or the switch afterwards."""
    _ask(desk)
    _answer(desk, ("Alice", "Una bufanda"), ("Bob", "Ni idea"))
    original = _send(control)
    control.wish_store.correct(control.data.gift, "Alice", "Un coche")
    control.set_ask_wishes(False)

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        control.resend(control.history_records()[0])

    assert _messages(mock_smtp) == original


def test_a_correction_is_what_the_giver_reads(control: GuiController, desk: WishDesk) -> None:
    """The organiser fixes a mistake before the draw, or goes back to the original."""
    _ask(desk)
    _answer(desk, ("Alice", "Una vufanda"))

    desk.correct("Alice", "Una bufanda")
    assert desk.rows()[0].excerpt == "Una bufanda"
    desk.restore("Alice")
    assert desk.rows()[0].excerpt == "Una vufanda"
    desk.correct("Alice", "Una bufanda")

    bodies = [body for _, body in _send(control).values()]
    assert sum("Una bufanda" in body for body in bodies) == 1
    assert not any("vufanda" in body for body in bodies)


def test_the_preview_shows_the_ideas_too(control: GuiController, desk: WishDesk) -> None:
    """It is the email as it will be, of the test draw's first pair."""
    _ask(desk)
    _answer(desk, *((name, f"Una taza de {name}") for name in NAMES))
    draw = control.run_test_draw()

    _, body = control.preview_email()

    receiver = next(iter(draw.values()))
    assert f"    Una taza de {receiver}" in body
    assert len(re.findall("Una taza de", body)) == 1


def test_all_answered_ticks_the_step(control: GuiController, desk: WishDesk) -> None:
    """Saying "I don't know" is an answer."""
    _ask(desk)
    _answer(desk, *((name, "Un libro") for name in NAMES[1:]), ("Alice", "No sé"))

    assert _step(control) == ("done", "wishes.step_done")


@pytest.mark.parametrize("code", ["es", "en"])
def test_every_text_gets_its_values(control: GuiController, desk: WishDesk, code: str) -> None:
    """In both languages, at each point of the way."""
    text = Catalog(code).text

    def check() -> None:
        steps = [*control.checklist(), *control.trials(), *control.tab_states().values()]
        wanted = [(step.key, step.values) for step in steps]
        wanted += [(row.mail, row.mail_values) for row in desk.rows()]
        for key, values in wanted:
            assert text(key, **values) != key
            assert "{" not in text(key, **values)

    check()
    _ask(desk, refused="bob@example.com")
    check()
    _ask(desk, "Bob", reminder=True)
    check()
    _answer(desk, *((name, "Un libro") for name in NAMES))
    check()
    _send(control)
    check()


def test_the_ideas_follow_their_person(control: GuiController, desk: WishDesk) -> None:
    """A rename keeps them; removing somebody or the event forgets them."""
    _ask(desk)
    _answer(desk, ("Alice", "Una bufanda"), ("Bob", "Un libro"))

    control.update_person("Alice", "Alicia", "alicia@example.com")
    control.remove_person("Bob")

    assert [(row.name, row.excerpt) for row in desk.rows()][0] == ("Alicia", "Una bufanda")
    assert "Un libro" not in control.wish_store.path.read_text(encoding="utf-8")

    path = control.wish_store.path
    first = control.data.event.id
    copy = control.create_event("Reyes", copy_from=first)
    assert copy.ask_wishes, "the switch is copied"
    assert desk.current() is None, "the ideas are not: they were for the other exchange"
    control.delete_event(first)
    assert not path.exists()


def test_who_does_not_take_part_is_not_listed(control: GuiController, desk: WishDesk) -> None:
    """Nobody will give to them."""
    _ask(desk)
    _answer(desk, ("Diana", "Un reloj"))
    control.set_active("Diana", False)

    assert [row.name for row in desk.rows()] == ["Alice", "Bob", "Charlie"]
    assert desk.summary() == {"ideas": 0, "unsure": 0, "none": 3}
    assert all("reloj" not in body for _, body in _send(control).values())


@contextmanager
def _in_use(path: Path) -> Iterator[None]:
    """Another program, such as an antivirus, keeps the app from opening one file."""
    read = Path.read_text

    def read_text(self: Path, *args: str, **options: str) -> str:
        if self == path:
            raise PermissionError(13, "in use")
        return read(self, *args, **options)

    with patch.object(file_handler, "REPLACE_WAIT", 0), patch.object(Path, "read_text", read_text):
        yield


def test_the_draw_waits_until_the_ideas_can_be_read(control: GuiController, desk: WishDesk) -> None:
    """Sent without them, nobody would know that Bob had asked for a book."""
    _ask(desk)
    _answer(desk, ("Bob", "Un libro"))

    with (
        _in_use(control.wish_store.path),
        patch("smtplib.SMTP_SSL") as mock_smtp,
        pytest.raises(WishesUnreadableError),
    ):
        assert _step(control) == ("missing", "wishes.error_unreadable")
        assert desk.to_read(), "reading the replies says what is wrong"
        control.send()

    mock_smtp.return_value.__enter__.return_value.sendmail.assert_not_called()
    assert control.current_draw() is None
    assert any("Un libro" in body for _, body in _send(control).values())


def test_a_person_changes_together_with_their_ideas_or_not_at_all(
    control: GuiController, desk: WishDesk
) -> None:
    """Renamed on one side only, Alicia would have lost what she asked for."""
    _ask(desk)
    _answer(desk, ("Alice", "Una bufanda"))

    with _in_use(control.wish_store.path):
        with pytest.raises(WishesUnreadableError):
            control.update_person("Alice", "Alicia", "alicia@example.com")
        with pytest.raises(WishesUnreadableError):
            control.remove_person("Alice")

    assert [person.name for person in control.data.participants] == list(NAMES)
    assert desk.rows()[0].excerpt == "Una bufanda"


def test_damaged_ideas_are_said_and_asking_again_puts_it_right(
    control: GuiController, desk: WishDesk
) -> None:
    """The codes are gone with the file, so people have to answer to the new ones."""
    _ask(desk)
    control.wish_store.path.write_text("not json", encoding="utf-8")

    assert _step(control) == ("missing", "wishes.error_damaged")
    with pytest.raises(WishesDamagedError):
        _send(control)
    assert [row.name for row in desk.rows_of(None)] == list(NAMES)

    _ask(desk)
    _answer(desk, ("Alice", "Una bufanda"))
    assert desk.summary() == {"ideas": 1, "unsure": 0, "none": 3}


def test_a_request_that_went_out_is_never_reported_as_failed(
    control: GuiController, desk: WishDesk
) -> None:
    """Only the note of how it went is lost: asking again would send it twice."""
    with (
        patch("smtplib.SMTP_SSL"),
        patch.object(
            type(control.wish_store), "note_sent", side_effect=WishesUnreadableError("in use")
        ),
    ):
        result = desk.ask(list(NAMES))

    assert (result.sent, result.failed) == (4, [])
    assert desk.current() is not None


@contextmanager
def _settings_in_use() -> Iterator[None]:
    """The ideas can be written, but the list of people cannot."""
    replace = os.replace

    def refuse(source: Path, target: Path) -> None:
        if target == app_paths().settings_file:
            raise PermissionError(13, "in use")
        replace(source, target)

    with patch.object(file_handler, "REPLACE_WAIT", 0), patch("os.replace", refuse):
        yield


def test_the_ideas_go_back_when_the_people_cannot_be_saved(
    control: GuiController, desk: WishDesk
) -> None:
    """Otherwise Alice would still be in the list, with her ideas under another name or gone."""
    _ask(desk)
    _answer(desk, ("Alice", "Una bufanda"))
    before = desk.current()

    with _settings_in_use():
        with pytest.raises(InputError) as renamed:
            control.update_person("Alice", "Alicia", "alicia@example.com")
        with pytest.raises(InputError) as removed:
            control.remove_person("Alice")

    assert (_refused(renamed), _refused(removed)) == ("errors.save_failed", "errors.save_failed")
    assert desk.current() == before
    assert desk.rows()[0].excerpt == "Una bufanda"
    assert _answer(desk, ("Alice", "Y un libro")) == ["Alice"], "and her code is still hers"


def test_nobody_is_asked_with_a_wrong_gift_value(control: GuiController, desk: WishDesk) -> None:
    """The request says the date and the budget: it would go out with the old ones."""
    with pytest.raises(InputError):
        control.set_gift("24", 12, "50", "20")

    with patch("smtplib.SMTP_SSL") as mock_smtp, pytest.raises(InputError) as excinfo:
        desk.ask(list(NAMES))

    assert _refused(excinfo) == "gui.gift_wrong"
    mock_smtp.assert_not_called()
    assert desk.current() is None
