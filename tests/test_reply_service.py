"""Tests for reading the replies over IMAP. No test opens a connection: see `mailbox.py`."""

import base64
import imaplib
import json
import logging
from collections.abc import Callable
from datetime import date, datetime
from email.message import EmailMessage
from unittest.mock import patch

import pytest

from invisible_friend.exceptions import (
    EmailError,
    LoginRejectedError,
    MailboxRefusedError,
    ServerUnreachableError,
)
from invisible_friend.replies import Reply
from invisible_friend.services.reply_service import ReplyService, imap_server
from tests.mailbox import ALL_MAIL, JUNK, FakeMailbox, raw_reply, reply

CODE = "BCDFGH"
SINCE = date(2026, 12, 1)
MONDAY = datetime(2026, 12, 7, 10, 30)
TUESDAY = datetime(2026, 12, 8, 9, 15)


@pytest.fixture
def mailbox() -> FakeMailbox:
    return FakeMailbox()


def fetch(mailbox: FakeMailbox, known: tuple[str, ...] = ()) -> list[tuple[int, Reply]]:
    service = ReplyService("imap.example.com", "organiser@example.com", "app-password")
    with patch("imaplib.IMAP4_SSL", mailbox):
        return service.fetch(CODE, SINCE, known)


def test_replies_come_with_their_number_in_the_order_they_arrived(mailbox: FakeMailbox) -> None:
    """A change of mind only makes sense after what it changes."""
    mailbox.add(reply(f"Re: Ideas ({CODE}-2)", "Al final un libro"), TUESDAY)
    mailbox.add(reply(f"Re: Ideas ({CODE}-2)", "Una bufanda"), MONDAY)

    found = fetch(mailbox)

    assert [(number, r.when, r.text) for number, r in found] == [
        (2, MONDAY, "Una bufanda"),
        (2, TUESDAY, "Al final un libro"),
    ]


def test_the_mailbox_is_left_as_it_was(mailbox: FakeMailbox) -> None:
    """It is somebody's own mail: folders open read-only and nothing is marked as read."""
    mailbox.add(reply(f"Re: Ideas ({CODE}-1)", "Una bufanda"), MONDAY)

    fetch(mailbox)

    selected = [command for command in mailbox.commands if command[0] == "SELECT"]
    assert selected and all(command[2] == "read-only" for command in selected)
    fetched = [command[2] for command in mailbox.commands if command[0] == "FETCH"]
    assert fetched and all("BODY.PEEK[" in what for what in fetched)
    assert {command[0] for command in mailbox.commands} <= {
        "CONNECT", "LOGIN", "SELECT", "SEARCH", "FETCH", "LOGOUT",
    }  # fmt: skip


def test_only_the_messages_of_this_request_are_looked_at(mailbox: FakeMailbox) -> None:
    """Nobody else's mail is downloaded, nor the answers to another event."""
    mailbox.add(reply("Factura de la luz", "Privado"), MONDAY)
    mailbox.add(reply("Re: Ideas (ZZZZZZ-1)", "Otra cosa"), MONDAY)

    assert fetch(mailbox) == []
    assert not [command for command in mailbox.commands if command[0] == "FETCH"]


def test_our_own_emails_and_automatic_answers_are_not_replies(mailbox: FakeMailbox) -> None:
    """The request itself is in the mailbox too, with the same subject."""
    subject = f"Ideas ({CODE}-1)"
    ours = "organiser@example.com"
    mailbox.add(reply(subject, "¿Qué quieres?", ours, X_Invisible_Friend="wishes"), MONDAY)
    mailbox.add(reply(subject, "De vacaciones", Auto_Submitted="auto-replied"), MONDAY)
    mailbox.add(reply(f"Re: {subject}", "¡Anotado!", ours, To="alice@example.com"), MONDAY)

    assert fetch(mailbox) == []


def test_an_organiser_who_takes_part_can_answer_too(mailbox: FakeMailbox) -> None:
    """Their reply goes from their account to itself."""
    mailbox.add(reply(f"Re: Ideas ({CODE}-1)", "Un libro", "organiser@example.com"), MONDAY)

    assert [r.text for _, r in fetch(mailbox)] == ["Un libro"]


def test_a_reply_in_the_spam_counts_once(mailbox: FakeMailbox) -> None:
    """Some answers end up there; one that is in two folders is still one answer."""
    message = reply(f"Re: Ideas ({CODE}-1)", "Un libro", id_="<one@example.com>")
    mailbox.add(message, MONDAY, JUNK)
    mailbox.add(message, MONDAY, ALL_MAIL)

    assert len(fetch(mailbox)) == 1


def test_known_replies_are_not_downloaded_again(mailbox: FakeMailbox) -> None:
    """Reading twice costs nothing, and progress counts only the new ones."""
    mailbox.add(reply(f"Re: Ideas ({CODE}-1)", "Un libro", id_="<old@example.com>"), MONDAY)
    mailbox.add(reply(f"Re: Ideas ({CODE}-3)", "Té", id_="<new@example.com>"), TUESDAY)
    progress: list[tuple[int, int]] = []
    service = ReplyService("imap.example.com", "organiser@example.com", "app-password")

    with patch("imaplib.IMAP4_SSL", mailbox):
        found = service.fetch(
            CODE, SINCE, {"<old@example.com>"}, lambda done, total: progress.append((done, total))
        )

    assert [number for number, _ in found] == [3]
    assert progress == [(1, 1)]


def test_a_server_without_the_all_mail_folder_is_read_from_the_inbox(
    mailbox: FakeMailbox,
) -> None:
    """Only Gmail has that folder."""
    del mailbox.folders[ALL_MAIL]
    mailbox.add(reply(f"Re: Ideas ({CODE}-1)", "Un libro"), MONDAY, "INBOX")

    assert [r.text for _, r in fetch(mailbox)] == ["Un libro"]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (imaplib.IMAP4.error("[AUTHENTICATIONFAILED] Invalid credentials"), LoginRejectedError),
        (imaplib.IMAP4.error("[ALERT] Your account is not enabled for IMAP"), MailboxRefusedError),
        (imaplib.IMAP4.abort("socket error: EOF"), ServerUnreachableError),
        (TimeoutError("timed out"), ServerUnreachableError),
    ],
    ids=["password", "no IMAP", "dropped", "timeout"],
)
def test_a_login_that_fails_says_why(
    mailbox: FakeMailbox, error: Exception, expected: type[EmailError]
) -> None:
    """Each one has a different remedy, so the window has to tell them apart."""
    mailbox.login_error = error

    with pytest.raises(expected):
        fetch(mailbox)


def test_no_connection_is_told_apart_from_a_wrong_password() -> None:
    """Not even connecting is a problem of the internet, not of the account."""
    service = ReplyService("imap.example.com", "organiser@example.com", "app-password")

    with patch("imaplib.IMAP4_SSL", side_effect=OSError("no route")):  # noqa: SIM117
        with pytest.raises(ServerUnreachableError):
            service.fetch(CODE, SINCE)


def test_any_other_refusal_is_an_email_error(mailbox: FakeMailbox) -> None:
    """Whatever the server says, the window gets one of our own errors."""
    mailbox.select_error = imaplib.IMAP4.error("no such folder")

    with pytest.raises(EmailError, match="no such folder"):
        fetch(mailbox)


def test_nothing_anybody_wrote_goes_to_the_log(
    mailbox: FakeMailbox, caplog: pytest.LogCaptureFixture
) -> None:
    """The log is what people send when asking for help."""
    mailbox.add(reply(f"Re: Ideas ({CODE}-1)", "Una bufanda", "alice@example.com"), MONDAY)

    with caplog.at_level(logging.DEBUG):
        fetch(mailbox)

    assert "bufanda" not in caplog.text
    assert "alice" not in caplog.text


@pytest.mark.parametrize(
    ("smtp", "imap"),
    [("smtp.gmail.com", "imap.gmail.com"), ("SMTP.example.com", "imap.example.com"),
     ("mail.example.com", "mail.example.com")],
)  # fmt: skip
def test_the_reading_server_follows_from_the_sending_one(smtp: str, imap: str) -> None:
    """One setting less to fill in."""
    assert imap_server(smtp) == imap


BROKEN_HEADERS = {
    "sender": b'From: "\nMessage-ID: <b@example.com>',
    "id in brackets": b"From: bob@example.com\nMessage-ID: <[abc]@example.com>",
    "id half closed": b"From: bob@example.com\nMessage-ID: <[abc@example.com]>",
    "id with odd letters": b"From: bob@example.com\nMessage-ID: <\xe1\xff@example.com>",
    "no id": b"From: bob@example.com",
    "nothing": b"X-Other: 1",
}


@pytest.mark.parametrize("headers", BROKEN_HEADERS.values(), ids=BROKEN_HEADERS)
def test_a_badly_written_header_does_not_lose_any_reply(
    mailbox: FakeMailbox, headers: bytes
) -> None:
    """One message with a stray quote used to keep all the others from being read."""
    mailbox.add(reply(f"Re: Ideas ({CODE}-1)", "Una bufanda"), MONDAY)
    subject = f"Subject: Re: Ideas ({CODE}-2)".encode()
    mailbox.add(raw_reply(subject + b"\n" + headers + b"\n\nUn libro\n"), TUESDAY)

    found = fetch(mailbox)

    assert [(number, r.text) for number, r in found] == [(1, "Una bufanda"), (2, "Un libro")]
    json.dumps([r.id for _, r in found], ensure_ascii=False).encode("utf-8")
    assert fetch(mailbox, tuple(r.id for _, r in found)) == [], "and none is read twice"


def test_a_subject_that_comes_encoded_still_has_its_code(mailbox: FakeMailbox) -> None:
    """Mail programs encode the whole subject when it has an accent."""
    encoded = base64.b64encode(f"Re: ¿Qué te gustaría? ({CODE}-2)".encode())
    headers = b"From: bob@example.com\nSubject: =?utf-8?B?" + encoded + b"?="
    message = raw_reply(headers + b"\n\nUn libro\n")

    with patch.object(mailbox, "uid", _found_whatever_the_subject(mailbox)):
        mailbox.add(message, MONDAY)
        assert [(number, r.text) for number, r in fetch(mailbox)] == [(2, "Un libro")]


def _found_whatever_the_subject(mailbox: FakeMailbox) -> Callable[..., tuple[str, list[object]]]:
    """A real server searches the decoded subject; the one in memory does not decode."""
    uid = mailbox.uid

    def answer(command: str, *args: str) -> tuple[str, list[object]]:
        if command != "SEARCH":
            return uid(command, *args)
        count = len(mailbox.folders[mailbox._open])
        return "OK", [" ".join(str(n) for n in range(1, count + 1)).encode()]

    return answer


BROKEN_BODIES = {
    "half a letter": b"Content-Type: text/plain; charset=utf-7\n\nUn libro +2AA-\n",
    "unknown letters": b"Content-Type: text/plain; charset=nonsense\n\nUn libro \xe1\xff\n",
    "odd marks": b"Content-Type: text/html; charset=utf-8\n\n<p>Un libro</p><![ x ]>\n",
}


@pytest.mark.parametrize("content", BROKEN_BODIES.values(), ids=BROKEN_BODIES)
def test_odd_letters_do_not_spoil_a_reply(mailbox: FakeMailbox, content: bytes) -> None:
    """The words are read, and what is kept can be written to a file and to an email."""
    head = f"From: bob@example.com\nSubject: Re: Ideas ({CODE}-2)\n".encode()
    mailbox.add(raw_reply(head + content), MONDAY)

    ((_, found),) = fetch(mailbox)

    assert found.text.startswith("Un libro")
    found.text.encode("utf-8")


def test_a_reply_nobody_can_read_does_not_take_the_others_with_it(
    mailbox: FakeMailbox, caplog: pytest.LogCaptureFixture
) -> None:
    """It is pointed out, so that the organiser looks at it. The log never says what it was."""
    mailbox.add(reply(f"Re: Ideas ({CODE}-1)", "Una bufanda"), MONDAY)
    mailbox.add(reply(f"Re: Ideas ({CODE}-2)", "Un libro"), TUESDAY)

    def reply_text(message: EmailMessage) -> str:
        text = str(message.get_content()).strip()
        if text == "Un libro":
            raise IndexError(f"cannot read {text}")
        return text

    with (
        caplog.at_level(logging.DEBUG),
        patch("invisible_friend.services.reply_service.reply_text", reply_text),
    ):
        found = fetch(mailbox)

    assert [(number, r.text, r.files) for number, r in found] == [
        (1, "Una bufanda", False),
        (2, "", True),
    ]
    assert "IndexError" in caplog.text
    assert "libro" not in caplog.text
