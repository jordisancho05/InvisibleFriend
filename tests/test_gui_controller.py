"""Tests for GuiController: everything the window does, with no window and no network.

The app folders point at a temporary directory (conftest) and every real
delivery goes to a patched `smtplib.SMTP_SSL`.
"""

import os
import smtplib
from collections.abc import Callable
from datetime import datetime, timedelta
from email import message_from_string, policy
from pathlib import Path
from unittest.mock import patch

import pytest

from invisible_friend.config import Config
from invisible_friend.exceptions import AssignmentError, EmailError
from invisible_friend.gui.controller import GuiController, InputError, mask_email
from invisible_friend.history import DrawHistory
from invisible_friend.i18n import Catalog
from invisible_friend.models import ConfigData, GiftDetails
from invisible_friend.paths import app_paths
from invisible_friend.services.secret_santa import Overlap, SecretSantaService, overlap
from invisible_friend.utils import file_handler

PEOPLE = [
    ("Alice", "alice@example.com"),
    ("Bob", "bob@example.com"),
    ("Charlie", "charlie@example.com"),
    ("Diana", "diana@example.com"),
]


@pytest.fixture(autouse=True)
def no_real_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no sender; monkeypatch restores what save_sender sets."""
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)


@pytest.fixture
def controller() -> GuiController:
    """A controller on empty app folders."""
    return GuiController(app_paths())


@pytest.fixture
def family(controller: GuiController) -> GuiController:
    """Four participants, no restrictions."""
    for name, email in PEOPLE:
        controller.add_person(name, email)
    return controller


def saved() -> Config:
    """What the command line would read right now."""
    folders = app_paths()
    return Config(folders.settings_file, folders.env_file)


def error_key(excinfo: pytest.ExceptionInfo[InputError]) -> str:
    return excinfo.value.key


def test_a_first_run_starts_empty_and_writes_nothing(controller: GuiController) -> None:
    """Opening the window on a new machine creates no file until something changes."""
    assert controller.data.participants == []
    assert controller.load_problem is None
    assert not app_paths().settings_file.exists()


def test_every_change_is_saved_for_the_command_line(family: GuiController) -> None:
    """The window and `python main.py` share one settings file."""
    assert [p.name for p in saved().participants] == [name for name, _ in PEOPLE]


def test_saved_settings_are_loaded_on_the_next_start(family: GuiController) -> None:
    """Persistence from one year to the next: reopening shows the same people."""
    reopened = GuiController(app_paths())

    assert [p.email for p in reopened.data.participants] == [email for _, email in PEOPLE]


@pytest.mark.parametrize(
    ("name", "email", "key"),
    [
        ("  ", "x@example.com", "errors.name_required"),
        ("alice", "other@example.com", "errors.name_taken"),
        ("Eve", "not-an-email", "errors.email_invalid"),
    ],
    ids=["empty name", "same name in another case", "bad email"],
)
def test_adding_a_person_validates_the_input(
    family: GuiController, name: str, email: str, key: str
) -> None:
    """The window shows why instead of saving a broken participant."""
    with pytest.raises(InputError) as excinfo:
        family.add_person(name, email)

    assert error_key(excinfo) == key
    assert len(saved().participants) == len(PEOPLE)


def test_stray_spaces_in_a_name_are_tidied(controller: GuiController) -> None:
    """'  Mary   Ann ' is stored as 'Mary Ann', as it will read in the email."""
    assert controller.add_person("  Mary   Ann ", " ann@example.com ").name == "Mary Ann"


def test_renaming_a_person_carries_into_their_restrictions(family: GuiController) -> None:
    """A rename must not leave a restriction pointing at nobody."""
    family.add_restriction("Alice", "Bob")

    family.update_person("Alice", "Alicia", "alicia@example.com")

    assert saved().restrictions == [["Alicia", "Bob"]]


def test_a_person_may_keep_their_own_name_when_edited(family: GuiController) -> None:
    """Editing only the email is not a clash with oneself."""
    family.update_person("Bob", "Bob", "bob.new@example.com")

    assert [p.email for p in saved().participants if p.name == "Bob"] == ["bob.new@example.com"]


def test_removing_a_person_removes_their_restrictions(family: GuiController) -> None:
    """Otherwise the settings would fail to load with an unknown name."""
    family.add_restriction("Alice", "Bob")
    family.add_restriction("Charlie", "Diana")

    family.remove_person("Alice")

    assert saved().restrictions == [["Charlie", "Diana"]]


@pytest.mark.parametrize(
    ("first", "second", "key"),
    [
        ("Alice", "Alice", "errors.restriction_same"),
        ("Alice", "Zoe", "errors.unknown_person"),
        ("Bob", "Alice", "errors.restriction_exists"),
    ],
    ids=["same person", "not a participant", "already there, reversed"],
)
def test_adding_a_restriction_validates_the_pair(
    family: GuiController, first: str, second: str, key: str
) -> None:
    """Restrictions are symmetric, so B-A duplicates A-B."""
    family.add_restriction("Alice", "Bob")

    with pytest.raises(InputError) as excinfo:
        family.add_restriction(first, second)

    assert error_key(excinfo) == key


def test_a_restriction_is_removed_whichever_order_it_is_named(family: GuiController) -> None:
    """The pair is a set, not an ordered couple."""
    family.add_restriction("Alice", "Bob")

    family.remove_restriction("Bob", "Alice")

    assert saved().restrictions == []


def test_a_restriction_is_edited_where_it_is(family: GuiController) -> None:
    """It keeps its place in the list, and saving it as it was is no mistake."""
    family.add_restriction("Alice", "Bob")
    family.add_restriction("Charlie", "Diana")

    family.update_restriction(("Bob", "Alice"), "Alice", "Charlie")
    assert saved().restrictions == [["Alice", "Charlie"], ["Charlie", "Diana"]]

    family.update_restriction(("Charlie", "Diana"), "Charlie", "Diana")
    assert saved().restrictions == [["Alice", "Charlie"], ["Charlie", "Diana"]]


@pytest.mark.parametrize(
    ("first", "second", "key"),
    [
        ("Alice", "Alice", "errors.restriction_same"),
        ("Alice", "Nobody", "errors.unknown_person"),
        ("Diana", "Charlie", "errors.restriction_exists"),
    ],
)
def test_editing_a_restriction_validates_the_pair(
    family: GuiController, first: str, second: str, key: str
) -> None:
    """As when it was added: the one there was stays."""
    family.add_restriction("Alice", "Bob")
    family.add_restriction("Charlie", "Diana")

    with pytest.raises(InputError) as excinfo:
        family.update_restriction(("Alice", "Bob"), first, second)

    assert error_key(excinfo) == key
    assert family.data.restrictions == [["Alice", "Bob"], ["Charlie", "Diana"]]


def test_the_gift_details_are_parsed_from_the_form(controller: GuiController) -> None:
    """Spinboxes and entries hand over strings; an empty maximum means none."""
    controller.set_gift(" 6 ", 1, "20", "")

    assert saved().gift == GiftDetails(exchange_day=6, exchange_month=1, min_budget=20)


@pytest.mark.parametrize(
    ("day", "month", "minimum", "maximum", "key"),
    [
        ("31", 4, "30", None, "errors.date_invalid"),
        ("24", 13, "30", None, "errors.date_invalid"),
        ("24", 12, "0", None, "errors.budget_min"),
        ("24", 12, "30", "20", "errors.budget_range"),
        ("24", 12, "treinta", None, "errors.number_required"),
    ],
    ids=["31 April", "month 13", "zero minimum", "max below min", "not a number"],
)
def test_invalid_gift_details_are_rejected(
    controller: GuiController, day: str, month: int, minimum: str, maximum: str | None, key: str
) -> None:
    """Each mistake comes back as its own message."""
    with pytest.raises(InputError) as excinfo:
        controller.set_gift(day, month, minimum, maximum)

    assert error_key(excinfo) == key


def test_the_language_is_saved_and_changes_the_email(family: GuiController) -> None:
    """Switching to English writes app.language and the preview follows it."""
    family.set_language("en")
    family.run_test_draw()

    subject, body = family.preview_email()

    assert saved().language == "en"
    assert "Secret Santa" in subject
    assert body.startswith("Hi ")


def test_the_sender_is_saved_and_shown_masked(controller: GuiController) -> None:
    """The window confirms which account without printing the whole address."""
    controller.save_sender("sender@gmail.com", "abcd efgh ijkl mnop")

    assert controller.has_credentials()
    assert mask_email(controller.sender() or "") == "s***@gmail.com"
    assert app_paths().env_file.is_file()


@pytest.mark.parametrize(
    ("sender", "password", "key"),
    [
        ("nope", "pw", "errors.email_invalid"),
        ("sender@gmail.com", "  ", "errors.password_required"),
    ],
)
def test_invalid_sender_details_are_rejected(
    controller: GuiController, sender: str, password: str, key: str
) -> None:
    """Nothing is written for credentials that could not work."""
    with pytest.raises(InputError) as excinfo:
        controller.save_sender(sender, password)

    assert error_key(excinfo) == key
    assert not app_paths().env_file.exists()


def test_a_password_pasted_with_web_spaces_is_usable(controller: GuiController) -> None:
    """Non-breaking spaces are not ASCII: SMTP would refuse a password that is right."""
    controller.save_sender("sender@gmail.com", "\xa0abcd\xa0efgh ")

    assert os.environ["PASSWORD"] == "abcd efgh"


def test_a_test_draw_needs_two_people(controller: GuiController) -> None:
    """With one participant there is nobody to draw."""
    controller.add_person("Alice", "alice@example.com")

    with pytest.raises(InputError) as excinfo:
        controller.run_test_draw()

    assert error_key(excinfo) == "errors.not_enough_people"


def test_an_impossible_draw_is_explained(controller: GuiController) -> None:
    """Two people who may not draw each other leave no possible draw."""
    controller.add_person("Alice", "alice@example.com")
    controller.add_person("Bob", "bob@example.com")
    controller.add_restriction("Alice", "Bob")

    with pytest.raises(InputError) as excinfo:
        controller.run_test_draw()

    assert error_key(excinfo) == "errors.draw_impossible"


def test_a_test_draw_is_valid_and_leaves_no_trace(family: GuiController) -> None:
    """Shown on screen only: no email, no history, no saved draw."""
    family.add_restriction("Alice", "Bob")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        draw = family.run_test_draw()

    assert sorted(draw) == sorted(draw.values()) == sorted(name for name, _ in PEOPLE)
    assert all(giver != receiver for giver, receiver in draw.items())
    assert draw["Alice"] != "Bob", "the restriction holds one way"
    assert draw["Bob"] != "Alice", "and the other"
    mock_smtp.assert_not_called()
    assert family.history_records() == []
    assert not app_paths().draw_file(family.data.event.id).exists()


def test_the_email_preview_needs_a_test_draw(family: GuiController) -> None:
    """There is nothing to preview before a draw exists."""
    with pytest.raises(InputError) as excinfo:
        family.preview_email()

    assert error_key(excinfo) == "errors.no_test_draw"


def test_sending_needs_a_sender(family: GuiController) -> None:
    """No credentials, no SMTP connection."""
    with patch("smtplib.SMTP_SSL") as mock_smtp, pytest.raises(InputError) as excinfo:
        family.send()

    assert error_key(excinfo) == "errors.no_sender"
    mock_smtp.assert_not_called()


def test_sending_mails_everyone_archives_and_reports_progress(family: GuiController) -> None:
    """A real delivery: one email each, a dated record, and the progress bar fed."""
    family.save_sender("sender@gmail.com", "app-password")
    family.run_test_draw()
    seen: list[tuple[int, int]] = []

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        result = family.send(lambda done, total: seen.append((done, total)))

    connection = mock_smtp.return_value.__enter__.return_value
    assert connection.sendmail.call_count == len(PEOPLE)
    assert (result.sent, result.failed) == (len(PEOPLE), 0)
    assert result.record.exists()
    assert [r.sent for r in family.history_records()] == [len(PEOPLE)]
    assert seen[-1] == (len(PEOPLE), len(PEOPLE))
    assert family.test_draw is None, "the test draw is spent once a real one went out"


def test_check_account_signs_in_without_sending(family: GuiController) -> None:
    """'Check account' never emails anyone."""
    family.save_sender("sender@gmail.com", "app-password")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        family.check_account()

    connection = mock_smtp.return_value.__enter__.return_value
    connection.login.assert_called_once_with("sender@gmail.com", "app-password")
    connection.sendmail.assert_not_called()


def test_check_account_reports_a_rejected_password(family: GuiController) -> None:
    """Gmail's refusal reaches the window as an EmailError."""
    family.save_sender("sender@gmail.com", "wrong")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        mock_smtp.return_value.__enter__.side_effect = OSError("535 rejected")
        with pytest.raises(EmailError):
            family.check_account()


def test_unreadable_settings_are_backed_up_not_overwritten() -> None:
    """A broken settings.yaml is copied aside before the window starts afresh."""
    settings = app_paths().settings_file
    settings.parent.mkdir(parents=True)
    settings.write_text("participants: [\n  - broken", encoding="utf-8")

    controller = GuiController(app_paths(), lambda: datetime(2026, 11, 23, 9, 30, 0))

    assert controller.data.participants == []
    assert controller.load_problem is not None
    backup = controller.load_problem[1]
    assert backup.name == "settings.broken-2026-11-23_09-30-00.yaml"
    assert backup.read_text(encoding="utf-8") == "participants: [\n  - broken"


def test_old_draws_are_forgotten_when_the_window_opens() -> None:
    """Every event's history is pruned at start-up, like on the command line."""
    old = []
    for event_id in ("navidad", "reyes"):
        folder = app_paths().event_history_dir(event_id)
        folder.mkdir(parents=True)
        old.append(folder / "2001-01-01_00-00-00.json")
        old[-1].write_text('{"assignments": {}}', encoding="utf-8")

    GuiController(app_paths())

    assert not any(path.exists() for path in old)


def test_mask_email_handles_a_missing_domain() -> None:
    """Defensive: never show a raw string that is not an address."""
    assert mask_email("nodomain") == "***"


def _sent_messages(mock_smtp: object) -> list[tuple[str, str]]:
    """(recipient, decoded body) of every email the mocked server accepted."""
    connection = mock_smtp.return_value.__enter__.return_value  # type: ignore[attr-defined]
    return [
        (call.args[1], message_from_string(call.args[2], policy=policy.default).get_content())
        for call in connection.sendmail.call_args_list
    ]


def _refuse(address: str) -> object:
    """A sendmail stand-in that rejects one address and accepts the rest."""

    def sendmail(_sender: str, recipient: str, _message: str) -> None:
        if recipient == address:
            raise smtplib.SMTPRecipientsRefused({recipient: (550, b"no such user")})

    return sendmail


@pytest.fixture
def sent_draw(family: GuiController) -> GuiController:
    """A draw already sent to the four people, with Bob's email bounced."""
    family.save_sender("sender@gmail.com", "app-password")
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        mock_smtp.return_value.__enter__.return_value.sendmail.side_effect = _refuse(
            "bob@example.com"
        )
        family.send()
    return family


def test_the_test_email_reaches_everyone_and_reveals_nothing(family: GuiController) -> None:
    """One neutral email per participant: no draw, no other participant named."""
    family.save_sender("sender@gmail.com", "app-password")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        result = family.send_test_emails()

    messages = _sent_messages(mock_smtp)
    assert (result.sent, result.failed) == (len(PEOPLE), [])
    assert sorted(to for to, _ in messages) == sorted(email for _, email in PEOPLE)
    for to, body in messages:
        others = [name for name, email in PEOPLE if email != to]
        assert "prueba" in body
        assert not any(name in body for name in others), "a test email names nobody else"
    assert family.history_records() == [], "a test email is not a draw"


def test_the_test_email_reports_who_did_not_get_it(family: GuiController) -> None:
    """A bounced address is named so it can be fixed in Participants."""
    family.save_sender("sender@gmail.com", "app-password")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        mock_smtp.return_value.__enter__.return_value.sendmail.side_effect = _refuse(
            "charlie@example.com"
        )
        result = family.send_test_emails()

    assert result.failed == ["Charlie"]
    assert result.sent == len(PEOPLE) - 1


def test_the_test_email_can_go_to_some_people_only(family: GuiController) -> None:
    """Only the people picked get it: nobody else is written to."""
    family.save_sender("sender@gmail.com", "app-password")
    steps: list[tuple[int, int]] = []

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        result = family.send_test_emails(
            lambda done, total: steps.append((done, total)), ["Diana", "Bob"]
        )

    recipients = [to for to, _ in _sent_messages(mock_smtp)]
    assert sorted(recipients) == ["bob@example.com", "diana@example.com"]
    assert (result.sent, result.failed) == (2, [])
    assert steps[-1] == (2, 2), "the progress counts the people picked, not the whole event"


@pytest.mark.parametrize(
    ("names", "key"),
    [
        ([], "errors.nobody_chosen"),
        (["Nobody"], "errors.unknown_person"),
        (["Alice", "Diana"], "errors.unknown_person"),
    ],
)
def test_a_wrong_pick_for_the_test_email_sends_nothing(
    family: GuiController, names: list[str], key: str
) -> None:
    """An empty pick never means everybody, and Diana, left out of the event, is refused."""
    family.save_sender("sender@gmail.com", "app-password")
    family.set_active("Diana", False)

    with patch("smtplib.SMTP_SSL") as mock_smtp, pytest.raises(InputError) as excinfo:
        family.send_test_emails(names=names)

    assert error_key(excinfo) == key
    mock_smtp.assert_not_called()


def test_the_test_email_needs_a_sender(family: GuiController) -> None:
    """Without credentials nothing is attempted."""
    with pytest.raises(InputError) as excinfo:
        family.send_test_emails()

    assert error_key(excinfo) == "errors.no_sender"


def test_the_history_lists_each_person_and_how_their_email_went(
    sent_draw: GuiController,
) -> None:
    """The history shows who got it; Bob's bounce is visible, nobody's receiver is."""
    rows = {row.name: row for row in sent_draw.recipients(sent_draw.history_records()[0])}

    assert rows["Bob"].status == "failed"
    assert {rows[name].status for name in ("Alice", "Charlie", "Diana")} == {"sent"}
    assert rows["Bob"].email == "bob@example.com"


def test_resending_to_one_person_sends_the_same_draw_to_their_current_address(
    sent_draw: GuiController,
) -> None:
    """Fix Bob's address, resend to him only: same receiver, new address, record updated."""
    record = sent_draw.history_records()[0]
    sent_draw.update_person("Bob", "Bob", "bob.fixed@example.com")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        result = sent_draw.resend(record, ["Bob"])

    messages = _sent_messages(mock_smtp)
    assert [to for to, _ in messages] == ["bob.fixed@example.com"]
    assert f"Tu amigo invisible es: {record.assignments['Bob']}" in messages[0][1]
    assert (result.sent, result.failed) == (1, [])
    updated = sent_draw.history_records()[0]
    assert (updated.sent, updated.failed) == (len(PEOPLE), 0)
    assert updated.assignments == record.assignments


def test_resending_to_everyone_repeats_every_assignment(sent_draw: GuiController) -> None:
    """Everyone gets their own email again, with the Secret Santa they already had."""
    record = sent_draw.history_records()[0]

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        result = sent_draw.resend(record)

    messages = dict(_sent_messages(mock_smtp))
    assert result.sent == len(PEOPLE)
    for name, email in PEOPLE:
        assert f"Tu amigo invisible es: {record.assignments[name]}" in messages[email]


def test_resending_to_someone_removed_uses_the_address_of_the_draw(
    sent_draw: GuiController,
) -> None:
    """A person taken out of Participants afterwards still has the address used then."""
    record = sent_draw.history_records()[0]
    sent_draw.remove_person("Alice")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        sent_draw.resend(record, ["Alice"])

    assert [to for to, _ in _sent_messages(mock_smtp)] == ["alice@example.com"]


def test_resending_needs_a_sender(
    sent_draw: GuiController, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No credentials, no connection."""
    record = sent_draw.history_records()[0]
    monkeypatch.delenv("PASSWORD")

    with patch("smtplib.SMTP_SSL") as mock_smtp, pytest.raises(InputError) as excinfo:
        sent_draw.resend(record, ["Bob"])

    assert error_key(excinfo) == "errors.no_sender"
    mock_smtp.assert_not_called()


def test_the_tutorial_opens_until_it_is_seen_once(controller: GuiController) -> None:
    """Finished or skipped once, it stays closed on the next start."""
    assert controller.tutorial_pending()

    controller.mark_tutorial_done()

    assert not GuiController(app_paths()).tutorial_pending()
    assert (app_paths().config_dir / "window.json").is_file()


# -- taking part -------------------------------------------------------------


def test_someone_left_out_keeps_their_details_but_is_not_drawn(family: GuiController) -> None:
    """'This year Diana does not play': still listed, restriction kept, out of the draw."""
    family.add_restriction("Alice", "Diana")

    family.set_active("Diana", False)
    draw = family.run_test_draw()

    assert sorted(draw) == sorted(draw.values()) == ["Alice", "Bob", "Charlie"]
    assert [p.name for p in saved().participants] == [name for name, _ in PEOPLE]
    assert [p.name for p in saved().players] == ["Alice", "Bob", "Charlie"]
    assert saved().restrictions == [["Alice", "Diana"]]


def test_toggling_twice_puts_someone_back_in_the_draw(family: GuiController) -> None:
    """The toggle returns the new state, and that state is saved."""
    assert family.toggle_active("Bob") is False
    assert [p.name for p in saved().players] == ["Alice", "Charlie", "Diana"]

    assert family.toggle_active("Bob") is True
    assert [p.name for p in saved().players] == [name for name, _ in PEOPLE]


def test_editing_someone_keeps_whether_they_take_part(family: GuiController) -> None:
    """Fixing an address does not put a person back in the draw by surprise."""
    family.set_active("Bob", False)

    family.update_person("Bob", "Bob", "bob.new@example.com")
    assert not family.data.participants[1].active

    family.update_person("Bob", "Bob", "bob.new@example.com", active=True)
    assert family.data.participants[1].active


def test_leaving_someone_out_forgets_the_test_draw(family: GuiController) -> None:
    """A test draw made with Bob in it says nothing about a draw without him."""
    family.run_test_draw()

    family.set_active("Bob", False)

    assert family.test_draw is None


def test_a_draw_needs_two_people_taking_part(family: GuiController) -> None:
    """Four listed but one playing is not a draw."""
    for name in ("Bob", "Charlie", "Diana"):
        family.set_active(name, False)

    with pytest.raises(InputError) as excinfo:
        family.run_test_draw()

    assert error_key(excinfo) == "errors.not_enough_people"


def test_only_the_people_taking_part_are_emailed(family: GuiController) -> None:
    """Diana is left out: neither the draw nor the test email goes to her."""
    family.save_sender("sender@gmail.com", "app-password")
    family.set_active("Diana", False)

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        result = family.send()
        family.send_test_emails()

    recipients = [to for to, _ in _sent_messages(mock_smtp)]
    assert "diana@example.com" not in recipients
    assert len(recipients) == 2 * 3
    assert result.sent == 3
    assert sorted(family.history_records()[0].assignments) == ["Alice", "Bob", "Charlie"]


# -- events ------------------------------------------------------------------


def _send_for_real(controller: GuiController) -> None:
    """A real delivery of the open event, to a patched server."""
    controller.save_sender("sender@gmail.com", "app-password")
    with patch("smtplib.SMTP_SSL"):
        controller.send()


def test_a_new_event_starts_empty_and_is_opened(family: GuiController) -> None:
    """Epiphany with other people: the Christmas list stays as it was."""
    christmas = family.data.event.id

    event = family.create_event("  Reyes  ")

    assert family.data.event is event
    assert (event.id, event.name) == ("reyes", "Reyes")
    assert family.data.participants == []
    assert saved().event.name == "Reyes", "the command line draws the event last opened"
    family.switch_event(christmas)
    assert [p.name for p in family.data.participants] == [name for name, _ in PEOPLE]


def test_a_new_event_can_start_as_a_copy(family: GuiController) -> None:
    """Same people, pairs and gift; changing the copy leaves the original alone."""
    family.add_restriction("Alice", "Bob")
    family.set_gift(6, 1, 20, 40)
    family.set_active("Diana", False)
    christmas = family.data.event.id

    family.create_event("Reyes", copy_from=christmas)
    family.remove_person("Alice")

    copy = family.data.event
    assert [(p.name, p.active) for p in copy.participants] == [
        ("Bob", True),
        ("Charlie", True),
        ("Diana", False),
    ]
    assert copy.restrictions == []
    assert copy.gift == GiftDetails(6, 1, 20, 40)
    family.switch_event(christmas)
    assert [p.name for p in family.data.participants] == [name for name, _ in PEOPLE]
    assert family.data.restrictions == [["Alice", "Bob"]]


@pytest.mark.parametrize(
    ("name", "key"),
    [("   ", "errors.event_name_required"), ("NAVIDAD", "errors.event_name_taken")],
    ids=["empty", "same name in another case"],
)
def test_an_event_needs_a_new_name(controller: GuiController, name: str, key: str) -> None:
    """Two events called the same would be impossible to tell apart."""
    with pytest.raises(InputError) as excinfo:
        controller.create_event(name)

    assert error_key(excinfo) == key
    assert len(controller.data.events) == 1


def test_each_event_keeps_its_own_history(family: GuiController) -> None:
    """A draw sent for Christmas is not listed under Epiphany."""
    _send_for_real(family)
    christmas = family.data.event.id

    family.create_event("Reyes", copy_from=christmas)

    assert family.history_records() == []
    family.switch_event(christmas)
    assert len(family.history_records()) == 1


def test_renaming_an_event_keeps_its_history(family: GuiController) -> None:
    """The id names the history folder, so it survives a rename."""
    _send_for_real(family)
    event_id = family.data.event.id

    family.rename_event(event_id, "Navidad 2026")

    assert family.data.event.id == event_id
    assert saved().event.name == "Navidad 2026"
    assert len(family.history_records()) == 1


def test_an_event_cannot_be_renamed_like_another(family: GuiController) -> None:
    """Renaming Epiphany to 'navidad' would leave two Christmases."""
    family.create_event("Reyes")

    with pytest.raises(InputError) as excinfo:
        family.rename_event(family.data.event.id, "navidad")

    assert error_key(excinfo) == "errors.event_name_taken"
    assert family.data.event.name == "Reyes"


def test_deleting_an_event_deletes_its_draw_and_its_history(family: GuiController) -> None:
    """Gone for good; the other events keep theirs."""
    christmas = family.data.event.id
    _send_for_real(family)
    epiphany = family.create_event("Reyes", copy_from=christmas).id
    _send_for_real(family)
    folders = app_paths()
    assert folders.draw_file(epiphany).is_file()

    family.delete_event(epiphany)

    assert [e.id for e in family.data.events] == [christmas]
    assert family.data.active_event == christmas
    assert not folders.event_history_dir(epiphany).exists()
    assert not folders.draw_file(epiphany).exists()
    assert len(family.history_records()) == 1
    assert folders.draw_file(christmas).is_file()
    assert [e.name for e in saved().events] == ["Navidad"]


def test_the_last_event_cannot_be_deleted(controller: GuiController) -> None:
    """There is always an event to work on."""
    with pytest.raises(InputError) as excinfo:
        controller.delete_event(controller.data.event.id)

    assert error_key(excinfo) == "errors.last_event"


@pytest.mark.parametrize(
    "action",
    [
        lambda c: c.switch_event("nope"),
        lambda c: c.create_event("Reyes", copy_from="nope"),
        lambda c: c.rename_event("nope", "Reyes"),
        lambda c: c.delete_event("nope"),
    ],
    ids=["open", "copy", "rename", "delete"],
)
def test_an_unknown_event_is_refused(
    family: GuiController, action: Callable[[GuiController], object]
) -> None:
    """A stale id changes nothing."""
    with pytest.raises(InputError) as excinfo:
        action(family)

    assert error_key(excinfo) == "errors.unknown_event"
    assert [e.name for e in family.data.events] == ["Navidad"]


def test_opening_another_event_forgets_the_test_draw(family: GuiController) -> None:
    """The test draw belongs to the event it was made for."""
    family.run_test_draw()

    family.create_event("Reyes")

    assert family.test_draw is None


def test_the_events_are_listed_with_who_takes_part_and_their_draws(
    family: GuiController,
) -> None:
    """What the Events view shows: names, people taking part, draws sent, the open one."""
    _send_for_real(family)
    family.set_active("Diana", False)
    family.create_event("Reyes")

    rows = family.event_summaries()

    assert [(r.name, r.taking_part, r.people, r.draws, r.current) for r in rows] == [
        ("Navidad", 3, 4, 1, False),
        ("Reyes", 0, 0, 0, True),
    ]


# -- the test draw, the steps and the test emails' outcome --------------------


@pytest.mark.parametrize(
    "change",
    [
        lambda c: c.add_restriction("Alice", "Bob"),
        lambda c: c.update_restriction(("Charlie", "Diana"), "Alice", "Bob"),
        lambda c: c.remove_restriction("Charlie", "Diana"),
        lambda c: c.add_person("Eve", "eve@example.com"),
        lambda c: c.remove_person("Diana"),
        lambda c: c.update_person("Diana", "Dana", "diana@example.com"),
        lambda c: c.set_active("Diana", False),
        lambda c: c.set_avoid_past_draws(False),
    ],
    ids=[
        "restriction",
        "restriction edited",
        "restriction removed",
        "added",
        "removed",
        "renamed",
        "left out",
        "earlier draws",
    ],
)
def test_a_test_draw_does_not_outlive_what_it_was_made_with(
    family: GuiController, change: Callable[[GuiController], object]
) -> None:
    """It could show somebody who left, or a pair that has just been forbidden."""
    family.add_restriction("Charlie", "Diana")
    family.run_test_draw()

    change(family)

    assert family.test_draw is None


def test_correcting_an_address_keeps_the_test_draw(family: GuiController) -> None:
    """Who gives to whom does not depend on the address."""
    draw = family.run_test_draw()

    family.update_person("Bob", "Bob", "bob.fixed@example.com")

    assert family.test_draw == draw


def test_a_draw_that_is_not_found_is_not_called_impossible(
    family: GuiController, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Telling the user to remove restrictions for nothing would be a lie."""

    def give_up(*_args: object) -> None:
        raise AssignmentError("gave up")

    monkeypatch.setattr(SecretSantaService, "generate_assignments", give_up)

    with pytest.raises(InputError) as excinfo:
        family.run_test_draw()

    assert error_key(excinfo) == "errors.draw_not_found"


def _send_tests(controller: GuiController, refused: str = "") -> None:
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        mock_smtp.return_value.__enter__.return_value.sendmail.side_effect = _refuse(refused)
        controller.send_test_emails()


def _steps(controller: GuiController) -> dict[str, tuple[str, str]]:
    """Everything the Draw step shows: what goes out, the tests, and the draw itself."""
    steps = [*controller.checklist(), *controller.trials(), controller.tab_states()["draw"]]
    return {step.id: (step.state, step.key) for step in steps}


def _tabs(controller: GuiController) -> dict[str, tuple[str, str]]:
    return {tab: (step.state, step.key) for tab, step in controller.tab_states().items()}


def test_the_outcome_of_a_test_email_is_remembered(family: GuiController) -> None:
    """Participants shows who it worked for, also after closing the window."""
    family.save_sender("sender@gmail.com", "app-password")
    _send_tests(family, refused="charlie@example.com")

    checks = GuiController(app_paths()).address_checks()

    assert {address: check.delivered for address, check in checks.items()} == {
        "alice@example.com": True,
        "bob@example.com": True,
        "charlie@example.com": False,
        "diana@example.com": True,
    }


def test_a_new_address_starts_untested_and_the_old_one_is_forgotten(
    family: GuiController,
) -> None:
    """The check belongs to the address; nothing is kept of whoever is gone."""
    family.save_sender("sender@gmail.com", "app-password")
    _send_tests(family)

    family.update_person("Bob", "Bob", "bob.fixed@example.com")
    family.remove_person("Diana")

    assert sorted(family.address_checks()) == ["alice@example.com", "charlie@example.com"]
    state = (app_paths().config_dir / "window.json").read_text(encoding="utf-8")
    assert "bob@example.com" not in state
    assert "diana@example.com" not in state


def test_an_old_test_email_no_longer_counts(family: GuiController) -> None:
    """Last Christmas's test says nothing about this one."""
    family.save_sender("sender@gmail.com", "app-password")
    _send_tests(family)

    next_year = GuiController(app_paths(), lambda: datetime.now() + timedelta(days=360))

    assert next_year.address_checks() == {}


def test_a_damaged_window_state_is_as_good_as_none(family: GuiController) -> None:
    """window.json is a convenience: nothing in it may stop the window."""
    (app_paths().config_dir / "window.json").write_text(
        '{"test_emails": {"a@example.com": 3, "b@example.com": {"delivered": true, "when": "x"},'
        ' "c@example.com": {"delivered": true, "when": "2026-12-22T10:00:00+01:00"}}}',
        encoding="utf-8",
    )

    assert family.address_checks() == {}


def test_the_steps_say_what_is_missing(controller: GuiController) -> None:
    """An empty event with no sender: two things in red, and the draw waits for them."""
    assert _steps(controller) == {
        "people": ("missing", "errors.not_enough_people"),
        "gift": ("done", "gui.gift_min"),
        "wishes": ("todo", "wishes.step_off"),
        "sender": ("missing", "gui.sender_missing"),
        "test_draw": ("todo", "gui.step_test_draw_todo"),
        "test_email": ("todo", "gui.step_test_email_todo"),
        "draw": ("todo", "gui.tab_draw_people"),
    }
    assert not controller.ready_to_email()


def test_the_steps_follow_the_work(family: GuiController) -> None:
    """People, sender, tests and the real delivery tick themselves off."""
    assert _steps(family)["draw"] == ("missing", "gui.tab_draw_account")
    family.save_sender("sender@gmail.com", "app-password")
    family.run_test_draw()
    with patch("smtplib.SMTP_SSL"):
        family.send_test_emails(names=["Alice"])
    assert _steps(family)["test_email"] == ("todo", "gui.step_test_email_some")
    _send_tests(family, refused="bob@example.com")
    assert _steps(family) == {
        "people": ("done", "gui.step_people_done"),
        "gift": ("done", "gui.gift_min"),
        "wishes": ("todo", "wishes.step_off"),
        "sender": ("done", "gui.step_sender_done"),
        "test_draw": ("done", "gui.step_test_draw_done"),
        "test_email": ("missing", "gui.step_test_email_failed"),
        "draw": ("todo", "gui.tab_draw_ready"),
    }

    _send_tests(family)
    with patch("smtplib.SMTP_SSL"):
        family.send()

    assert _steps(family)["test_email"] == ("done", "gui.step_test_email_done")
    assert _steps(family)["draw"] == ("done", "gui.tab_draw_sent")


def test_the_last_step_points_at_whoever_did_not_get_it(sent_draw: GuiController) -> None:
    """Bob's email bounced: the draw is out, but not finished."""
    assert _tabs(sent_draw)["draw"] == ("missing", "gui.tab_draw_failed")
    record = sent_draw.current_draw()
    assert record is not None
    assert record.undelivered() == ["Bob"]

    with patch("smtplib.SMTP_SSL"):
        sent_draw.resend(record, ["Bob"])

    assert _tabs(sent_draw)["draw"] == ("done", "gui.tab_draw_sent")


def _reads_well(controller: GuiController) -> None:
    """Each text gets every value it asks for, in both languages."""
    steps = [*controller.checklist(), *controller.trials(), *controller.tab_states().values()]
    for step in steps:
        for code in ("es", "en"):
            text = Catalog(code).text(step.key, **step.values)
            assert text != step.key
            assert "{" not in text


def test_every_step_reads_well_in_both_languages(
    controller: GuiController, sent_draw: GuiController
) -> None:
    """At each point of the way, from an empty event to a draw already sent."""
    _reads_well(sent_draw)

    controller.create_event("Reyes")
    _reads_well(controller)
    for name, email in PEOPLE:
        controller.add_person(name, email)
    controller.set_gift(6, 1, 20, 20)
    controller.run_test_draw()
    controller.set_ask_wishes(True)
    _reads_well(controller)
    controller.add_group("Everybody", [name for name, _ in PEOPLE])
    _reads_well(controller)


def test_the_tabs_say_how_each_step_stands(controller: GuiController) -> None:
    """The line under each of the window's three steps."""
    assert _tabs(controller) == {
        "people": ("missing", "gui.tab_people_few"),
        "gift": ("done", "gui.gift_min"),
        "draw": ("todo", "gui.tab_draw_people"),
    }

    for name, email in PEOPLE:
        controller.add_person(name, email)
    controller.set_active("Diana", False)

    people = controller.tab_states()["people"]
    assert (people.state, people.key) == ("done", "gui.people_count")
    assert people.values == {"active": 3, "count": 4}
    assert _tabs(controller)["draw"] == ("missing", "gui.tab_draw_account")

    controller.add_group("Gil", ["Alice", "Bob"])
    assert _tabs(controller)["people"] == ("missing", "gui.tab_people_group")
    assert _tabs(controller)["draw"] == ("todo", "gui.tab_draw_people")

    controller.set_active("Diana", True)
    controller.save_sender("sender@gmail.com", "app-password")
    assert _tabs(controller)["draw"] == ("todo", "gui.tab_draw_ready")
    assert controller.ready_to_email()


@pytest.mark.parametrize(
    ("maximum", "key", "words"),
    [
        (None, "gui.gift_min", ("20",)),
        (20, "gui.gift_fixed", ("20",)),
        (35, "gui.gift_range", ("20", "35")),
    ],
)
def test_the_gift_tab_says_the_date_and_the_budget(
    controller: GuiController, maximum: int | None, key: str, words: tuple[str, ...]
) -> None:
    """As the emails will say them, in the language of the event."""
    controller.set_gift(6, 1, 20, maximum)

    step = controller.tab_states()["gift"]

    assert step.key == key
    text = Catalog("es").text(step.key, **step.values)
    assert "6 de enero" in text
    assert all(word in text for word in words)


def test_each_person_carries_what_keeps_them_apart(family: GuiController) -> None:
    """Their groups first and then the other half of each of their pairs."""
    family.add_restriction("Alice", "Bob")
    family.add_restriction("Charlie", "Alice")
    family.add_group("Gil", ["Alice", "Diana"])

    assert family.kept_apart() == {
        "Alice": ["Gil", "Bob", "Charlie"],
        "Bob": ["Alice"],
        "Charlie": ["Alice"],
        "Diana": ["Gil"],
    }


def test_last_years_draw_does_not_count_as_this_years(family: GuiController) -> None:
    """In December 2026 the draw of December 2025 is history, not 'already sent'."""
    family.set_gift(24, 12, 30, None)
    folder = app_paths().event_history_dir(family.data.event.id)
    DrawHistory(folder, lambda: datetime(2025, 12, 20)).archive({"Alice": "Bob"}, language="es")
    now = [datetime(2026, 12, 10)]
    controller = GuiController(app_paths(), lambda: now[0])
    assert controller.current_draw() is None

    controller.history.archive({"Alice": "Bob"}, language="es")
    assert controller.current_draw() is not None

    now[0] = datetime(2026, 12, 25)
    assert controller.current_draw() is None, "the exchange is over"


@pytest.mark.parametrize(
    ("today", "days"),
    [(datetime(2026, 12, 22), 2), (datetime(2026, 12, 24, 23), 0), (datetime(2026, 12, 25), 364)],
)
def test_the_days_left_to_the_exchange(family: GuiController, today: datetime, days: int) -> None:
    """What the banner counts."""
    family.set_gift(24, 12, 30, None)

    assert GuiController(app_paths(), lambda: today).days_left() == days


def test_a_shared_address_is_pointed_out_without_blocking(family: GuiController) -> None:
    """A family mailbox is fine; an address pasted twice would leak somebody's result."""
    assert family.shares_address_with("Alice") == []

    family.update_person("Bob", "Bob", "Alice@example.com")

    assert family.shares_address_with("Alice") == ["Bob"]
    assert family.shares_address_with("Charlie") == []
    step = family.checklist()[0]
    assert (step.state, step.key) == ("done", "gui.step_people_shared")
    for code in ("es", "en"):
        assert "Alice, Bob" in Catalog(code).text(step.key, **step.values)

    family.set_active("Bob", False)
    assert family.shares_address_with("Alice") == [], "Bob gets no email this time"


def test_a_failed_attempt_does_not_replace_the_saved_draw(sent_draw: GuiController) -> None:
    """Without network nobody gets the new draw, so the file keeps the one they have."""
    saved_draw = app_paths().draw_file(sent_draw.data.event.id)
    received = saved_draw.read_bytes()

    with patch("smtplib.SMTP_SSL", side_effect=OSError("no network")):
        for _ in range(5):  # one new draw could happen to be the same
            with pytest.raises(EmailError):
                sent_draw.send()
            assert saved_draw.read_bytes() == received


def _a_year_later(controller: GuiController) -> GuiController:
    """The window opened next December, after this one's draw was sent."""
    now = datetime(2026, 12, 1)
    before = GuiController(controller.paths, lambda: now)
    _send_for_real(before)
    return GuiController(controller.paths, lambda: datetime(2027, 12, 1))


def test_the_rule_about_earlier_draws_can_be_turned_off(family: GuiController) -> None:
    """A switch per event, saved at once and read by the command line too."""
    assert saved().event.avoid_past_draws

    family.set_avoid_past_draws(False)

    assert not saved().event.avoid_past_draws
    family.create_event("Reyes")
    assert saved().event.avoid_past_draws, "another event keeps its own"


def test_the_test_draw_avoids_last_years_pairs(family: GuiController) -> None:
    """Four people can only swap places, and the step says so; off, it says nothing."""
    later = _a_year_later(family)
    last = later.history_records()[0].assignments

    draw = later.run_test_draw()

    assert overlap(draw, [last]) is Overlap.SWAPPED
    assert _steps(later)["test_draw"] == ("done", "gui.step_test_draw_swapped")
    later.set_avoid_past_draws(False)
    later.run_test_draw()
    assert _steps(later)["test_draw"] == ("done", "gui.step_test_draw_done")


def test_a_real_send_says_what_it_had_to_give_up(family: GuiController) -> None:
    """The window warns after sending, as the console does."""
    later = _a_year_later(family)

    with patch("smtplib.SMTP_SSL"):
        result = later.send()

    assert result.overlap is Overlap.SWAPPED


def test_the_note_says_what_the_rule_does_now(family: GuiController) -> None:
    """Nothing to avoid yet, too few people, enough people, or turned off."""
    assert family.past_draws_note() == ("gui.past_draws_none", {})
    later = _a_year_later(family)
    assert later.past_draws_note() == ("gui.past_draws_few", {"count": 1})
    later.add_person("Eve", "eve@example.com")
    later.add_person("Frank", "frank@example.com")
    assert later.past_draws_note() == ("gui.past_draws_count", {"count": 1})
    later.set_avoid_past_draws(False)
    assert later.past_draws_note() == ("gui.past_draws_off", {})


def test_a_copied_event_avoids_the_pairs_of_the_original(family: GuiController) -> None:
    """'Navidad 2027' made from 'Navidad': the same group goes on."""
    later = _a_year_later(family)
    christmas = later.data.event.id
    last = later.history_records()[0].assignments

    copy = later.create_event("Navidad 2027", copy_from=christmas)

    assert copy.continues == christmas
    assert saved().event.continues == christmas
    assert overlap(later.run_test_draw(), [last]) is Overlap.SWAPPED
    assert later.create_event("Amigos").continues is None
    assert later.past_draws_note() == ("gui.past_draws_none", {})


def test_a_copy_keeps_the_switch_as_it_was(family: GuiController) -> None:
    """Turned off in the original, off in the new edition."""
    family.set_avoid_past_draws(False)

    copy = family.create_event("Reyes", copy_from=family.data.event.id)

    assert not copy.avoid_past_draws


def test_deleting_an_event_in_the_middle_keeps_the_chain(family: GuiController) -> None:
    """The third edition goes on from the first one; the settings still load."""
    first = family.data.event.id
    second = family.create_event("Navidad 2027", copy_from=first).id
    third = family.create_event("Navidad 2028", copy_from=second)

    family.delete_event(second)
    assert third.continues == first
    assert saved().event.continues == first

    family.delete_event(first)
    assert saved().event.continues is None


def test_a_wrong_gift_value_is_kept_as_it_was_typed(family: GuiController) -> None:
    """Leaving the step loses nothing: what was written waits there, with what is wrong."""
    family.set_gift(24, 12, 20, 30)
    assert family.gift_problem() is None

    with pytest.raises(InputError):
        family.set_gift("31", 2, "20", "40")

    draft = family.gift_draft
    assert draft is not None
    assert (draft.day, draft.month, draft.min_budget, draft.max_budget) == ("31", 2, "20", "40")
    assert saved().gift == GiftDetails(24, 12, 20, 30), "the last good one stays saved"
    problem = family.gift_problem()
    assert problem is not None
    assert problem.values["kept"] == family.gift_text(), "and it says what it goes back to"


def test_correcting_the_gift_forgets_what_was_wrong(family: GuiController) -> None:
    """Also when it goes back to exactly what was saved."""
    family.set_gift(24, 12, 20, 30)
    with pytest.raises(InputError):
        family.set_gift("24", 12, "abc", None)

    family.set_gift("24", 12, "20", "30")

    assert family.gift_draft is None
    assert family.gift_problem() is None
    assert family.unsaved_gifts() == []


def test_a_wrong_gift_value_holds_up_the_draw(family: GuiController) -> None:
    """A date the organiser believes is changed must not go out in the emails as it was."""
    family.save_sender("sender@gmail.com", "app-password")
    with pytest.raises(InputError):
        family.set_gift("", 12, "20", None)

    assert not family.ready_to_email()
    assert _tabs(family)["gift"] == ("missing", "gui.tab_gift_wrong")
    assert _tabs(family)["draw"] == ("todo", "gui.tab_draw_gift")
    assert _steps(family)["gift"] == ("missing", "gui.gift_wrong")
    with patch("smtplib.SMTP_SSL") as mock_smtp, pytest.raises(InputError) as excinfo:
        family.send()
    assert error_key(excinfo) == "gui.gift_wrong"
    mock_smtp.assert_not_called()
    assert family.history_records() == []

    family.set_gift(24, 12, 20, None)
    assert family.ready_to_email()


def test_each_event_has_its_own_wrong_gift_value(family: GuiController) -> None:
    """One mistake does not hold up another event, nor is it lost by opening it."""
    christmas = family.data.event
    with pytest.raises(InputError):
        family.set_gift("40", 12, "20", None)

    reyes = family.create_event("Reyes")
    assert family.gift_draft is None
    assert [name for name, _ in family.unsaved_gifts()] == [christmas.name]
    family.switch_event(christmas.id)
    assert family.gift_draft is not None

    family.switch_event(reyes.id)
    family.delete_event(christmas.id)
    assert family.unsaved_gifts() == []


def _no_disk(monkeypatch: pytest.MonkeyPatch) -> object:
    """Every file refuses to be replaced, as when another program does not let go of it."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    return patch("os.replace", side_effect=PermissionError(13, "in use"))


EDITS: dict[str, Callable[[GuiController], object]] = {
    "add": lambda c: c.add_person("Eve", "eve@example.com"),
    "paste": lambda c: c.add_people("Eve eve@example.com"),
    "rename": lambda c: c.update_person("Alice", "Alicia", "alice@example.com"),
    "address": lambda c: c.update_person("Alice", "Alice", "other@example.com"),
    "remove": lambda c: c.remove_person("Alice"),
    "leave out": lambda c: c.toggle_active("Alice"),
    "add pair": lambda c: c.add_restriction("Charlie", "Diana"),
    "edit pair": lambda c: c.update_restriction(("Alice", "Bob"), "Alice", "Diana"),
    "remove pair": lambda c: c.remove_restriction("Alice", "Bob"),
    "add group": lambda c: c.add_group("Cousins", ["Alice", "Diana"]),
    "edit group": lambda c: c.update_group("Home", "House", ["Bob", "Diana"]),
    "remove group": lambda c: c.remove_group("Home"),
    "gift": lambda c: c.set_gift(6, 1, 50, None),
    "earlier draws": lambda c: c.set_avoid_past_draws(False),
    "ideas": lambda c: c.set_ask_wishes(True),
    "language": lambda c: c.set_language("en"),
    "new event": lambda c: c.create_event("Work"),
    "copied event": lambda c: c.create_event("Work", c.data.event.id),
    "open event": lambda c: c.switch_event("reyes"),
    "rename event": lambda c: c.rename_event("reyes", "Epiphany"),
    "delete event": lambda c: c.delete_event("reyes"),
}


def _in_full(data: ConfigData) -> tuple[str, list[bool]]:
    """Everything the settings say: two people are equal by name alone, so `==` is not enough."""
    return repr(data), [person.active for event in data.events for person in event.participants]


@pytest.mark.parametrize("edit", EDITS.values(), ids=EDITS.keys())
def test_an_edit_that_cannot_be_saved_is_undone(
    family: GuiController, monkeypatch: pytest.MonkeyPatch, edit: Callable[[GuiController], object]
) -> None:
    """The window never shows as done what the next start would know nothing about."""
    first = family.data.event.id
    family.create_event("Reyes")
    family.switch_event(first)
    family.add_restriction("Alice", "Bob")
    family.add_group("Home", ["Bob", "Charlie"])
    before = _in_full(GuiController(app_paths()).data)

    with _no_disk(monkeypatch), pytest.raises(InputError) as excinfo:
        edit(family)

    assert error_key(excinfo) == "errors.save_failed"
    assert _in_full(family.data) == before
    assert _in_full(GuiController(app_paths()).data) == before

    family.drop_gift_draft()
    edit(family)
    assert _in_full(family.data) != before, "and with the disk back it works as always"
    assert _in_full(GuiController(app_paths()).data) == _in_full(family.data)


def test_a_gift_that_cannot_be_saved_is_kept_too(
    family: GuiController, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is right, but it is not in the file the draw reads: it holds up the send as well."""
    family.save_sender("sender@gmail.com", "app-password")
    with _no_disk(monkeypatch), pytest.raises(InputError):
        family.set_gift("6", 1, "50", None)

    draft = family.gift_draft
    assert draft is not None
    assert (draft.day, draft.month, draft.min_budget) == ("6", 1, "50")
    assert not family.ready_to_email()


def test_a_test_draw_outlives_an_edit_that_was_undone(
    family: GuiController, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nothing changed, so it still holds."""
    draw = family.run_test_draw()

    with _no_disk(monkeypatch), pytest.raises(InputError):
        family.remove_person("Alice")

    assert family.test_draw == draw


def _in_use(*held: Path) -> object:
    """Some files that cannot be deleted, because another program has them open."""
    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path in held:
            raise PermissionError(13, "in use", str(path))
        unlink(path, missing_ok=missing_ok)

    return patch.object(Path, "unlink", refuse)


def test_deleting_an_event_tells_the_files_it_leaves(
    family: GuiController, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The event goes all the same; what stays on disk says who gave to whom, so it is told."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    christmas = family.data.event.id
    _send_for_real(family)
    record = family.history_records()[0].path
    draw = app_paths().draw_file(christmas)
    assert draw.exists()
    family.create_event("Reyes")

    with _in_use(record):
        left = family.delete_event(christmas)

    assert left == [record]
    assert not draw.exists(), "one file in use does not save the others"
    assert [event.name for event in saved().events] == ["Reyes"]


def test_a_new_event_never_inherits_the_files_of_a_deleted_one(
    family: GuiController, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With the same name it would come up with a draw that is already sent."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    family.create_event("Reyes", family.data.event.id)
    _send_for_real(family)
    with _in_use(family.history_records()[0].path):
        family.delete_event("reyes")

    event = family.create_event("Reyes")

    assert event.name == "Reyes"
    assert event.id != "reyes"
    assert family.history_records() == []
    assert family.current_draw() is None


def test_a_resend_that_cannot_be_noted_is_still_a_resend(
    sent_draw: GuiController, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The email went out: saying that it failed would invite to send it twice."""
    record = sent_draw.history_records()[0]

    with _no_disk(monkeypatch), patch("smtplib.SMTP_SSL") as mock_smtp:
        result = sent_draw.resend(record, ["Bob"])

    assert (result.sent, result.failed) == (1, [])
    assert [to for to, _ in _sent_messages(mock_smtp)] == ["bob@example.com"]
