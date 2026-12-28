"""Tests for EmailService.

No test opens a socket: `smtplib.SMTP_SSL` is always patched and bulk sends use
`simulate=True`.
"""

import logging
import smtplib
from email import message_from_string, policy
from email.message import EmailMessage
from unittest.mock import MagicMock, patch

import pytest

from invisible_friend.exceptions import (
    EmailError,
    InvisibleFriendError,
    LoginRejectedError,
    ServerUnreachableError,
)
from invisible_friend.models import GiftDetails, Wish
from invisible_friend.services.email_service import WISHES_HEADER, EmailService
from invisible_friend.utils.logger import PACKAGE_LOGGER


def test_create_email_fills_the_headers(email_service: EmailService) -> None:
    """From, To and Subject come from the configured sender and the arguments."""
    email = email_service.create_email("recipient@example.com", "Subject", "Body")

    assert email["From"] == "sender@example.com"
    assert email["To"] == "recipient@example.com"
    assert email["Subject"] == "Subject"
    assert "Body" in email.get_content()


@patch("smtplib.SMTP_SSL")
def test_send_email_logs_in_and_sends(mock_smtp: MagicMock, email_service: EmailService) -> None:
    """Sending enters the context manager, authenticates and mails the recipient."""
    connection = MagicMock()
    mock_smtp.return_value.__enter__.return_value = connection
    email = email_service.create_email("test@example.com", "Subject", "Body")

    result = email_service.send_email("test@example.com", email)

    assert result is True
    assert mock_smtp.call_args.args == ("smtp.example.com", 465)
    assert "context" in mock_smtp.call_args.kwargs, "the connection must be over SSL"
    connection.login.assert_called_once_with("sender@example.com", "app-password")
    assert connection.sendmail.call_args.args[1] == "test@example.com"


@patch("smtplib.SMTP_SSL")
def test_smtp_error_is_translated_to_email_error(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """An SMTP failure does not escape as a library exception."""
    mock_smtp.return_value.__enter__.side_effect = smtplib.SMTPAuthenticationError(535, b"nope")
    email = email_service.create_email("test@example.com", "Subject", "Body")

    with pytest.raises(EmailError, match="test@example.com"):
        email_service.send_email("test@example.com", email)


def test_send_assignment_uses_the_template(email_service: EmailService) -> None:
    """The body is always rendered by EmailTemplate: there is no second path."""
    with patch.object(email_service, "send_email", return_value=True) as mock_send:
        result = email_service.send_assignment("recipient@example.com", "Alice", "Bob")

    assert result is True
    sent_email = mock_send.call_args.args[1]
    body = sent_email.get_content()
    assert "Alice" in body
    assert "Bob" in body


def test_send_assignment_uses_the_configured_gift_details() -> None:
    """The body carries the date and budget the service was built with."""
    service = EmailService(
        "smtp.example.com",
        465,
        "sender@example.com",
        "app-password",
        gift=GiftDetails(min_budget=20, max_budget=40),
    )

    with patch.object(service, "send_email", return_value=True) as mock_send:
        service.send_assignment("recipient@example.com", "Alice", "Bob")

    assert "entre 20 € y 40 €" in mock_send.call_args.args[1].get_content()


def test_send_assignment_writes_in_the_configured_language() -> None:
    """An English service sends the English subject and body."""
    service = EmailService("smtp.example.com", 465, "sender@example.com", "pw", language="en")

    with patch.object(service, "send_email", return_value=True) as mock_send:
        service.send_assignment("recipient@example.com", "Alice", "Bob")

    sent = mock_send.call_args.args[1]
    assert "Secret Santa" in sent["Subject"]
    assert sent.get_content().startswith("Hi Alice,")


def test_progress_is_reported_after_each_recipient(email_service: EmailService) -> None:
    """The window's progress bar gets (done, total) once per person, failures included."""
    seen: list[tuple[int, int]] = []

    email_service.send_assignments(
        {"Alice": "Bob", "Bob": "Charlie", "Charlie": "Alice"},
        {"Alice": "alice@example.com", "Bob": "", "Charlie": "charlie@example.com"},
        simulate=True,
        progress=lambda done, total: seen.append((done, total)),
    )

    assert seen == [(1, 3), (2, 3), (3, 3)]


@patch("smtplib.SMTP_SSL")
def test_check_login_signs_in_and_sends_nothing(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """'Check account' authenticates and closes the session: no message goes out."""
    connection = mock_smtp.return_value.__enter__.return_value

    email_service.check_login()

    connection.login.assert_called_once_with("sender@example.com", "app-password")
    connection.sendmail.assert_not_called()


@patch("smtplib.SMTP_SSL")
def test_check_login_reports_rejected_credentials(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """A wrong app password becomes an EmailError the window can show."""
    mock_smtp.return_value.__enter__.side_effect = smtplib.SMTPAuthenticationError(535, b"no")

    with pytest.raises(EmailError, match="sign in"):
        email_service.check_login()


@patch("smtplib.SMTP_SSL", side_effect=OSError("network unreachable"))
def test_check_login_reports_an_unreachable_server(
    _mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """No connection at all is reported the same way, not as a crash."""
    with pytest.raises(EmailError, match="network unreachable"):
        email_service.check_login()


def test_the_plain_text_fallback_is_gone(email_service: EmailService) -> None:
    """use_template was dead code: the template is the only body."""
    import inspect

    assert "use_template" not in inspect.signature(email_service.send_assignment).parameters


@patch("smtplib.SMTP_SSL")
def test_the_whole_batch_uses_a_single_login(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """One connection and one login for everyone, not one per recipient.

    A login per participant is what makes Gmail flag the account halfway
    through a batch.
    """
    connection = MagicMock()
    mock_smtp.return_value.__enter__.return_value = connection

    successful, failed = email_service.send_assignments(
        {"Alice": "Bob", "Bob": "Charlie", "Charlie": "Alice"},
        {
            "Alice": "alice@example.com",
            "Bob": "bob@example.com",
            "Charlie": "charlie@example.com",
        },
        simulate=False,
    )

    assert (successful, failed) == (3, 0)
    assert mock_smtp.call_count == 1, "one SMTP connection for the whole batch"
    connection.login.assert_called_once_with("sender@example.com", "app-password")
    assert connection.sendmail.call_count == 3


def test_the_logs_never_name_the_receiver(
    email_service: EmailService, caplog: pytest.LogCaptureFixture
) -> None:
    """The log says a message went out, never what it revealed."""
    with caplog.at_level(logging.INFO, logger=PACKAGE_LOGGER):
        email_service.send_assignments(
            {"Alice": "Bob"}, {"Alice": "alice@example.com"}, simulate=True
        )

    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "Alice" in logged, "the recipient is still traceable"
    assert "Bob" not in logged, "the receiver leaked into the log"


def _bodies(mock_smtp: MagicMock) -> dict[str, EmailMessage]:
    """Recipient -> the message handed to the patched server."""
    connection = mock_smtp.return_value.__enter__.return_value
    return {
        call.args[1]: message_from_string(call.args[2], policy=policy.default)
        for call in connection.sendmail.call_args_list
    }


@patch("smtplib.SMTP_SSL")
def test_each_giver_reads_what_their_own_receiver_asked_for(
    mock_smtp: MagicMock, email_service: EmailService, caplog: pytest.LogCaptureFixture
) -> None:
    """Swapping them would spoil two presents; and the words never go to the log."""
    wishes = {"Alice": Wish("ideas", ("Una bufanda",))}

    with caplog.at_level(logging.DEBUG, logger=PACKAGE_LOGGER):
        email_service.send_assignments(DRAW, PEOPLE, wishes=wishes)

    bodies = {to: message.get_content() for to, message in _bodies(mock_smtp).items()}
    assert "Una bufanda" in bodies["bob@example.com"]
    assert "Una bufanda" not in bodies["alice@example.com"]
    assert "Bob no ha dicho" in bodies["alice@example.com"], "nothing is known of Bob"
    assert "bufanda" not in caplog.text


@patch("smtplib.SMTP_SSL")
def test_asking_for_ideas_marks_the_email_and_names_nobody_else(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """The mark keeps the app from taking its own email for a reply."""
    events: list[object] = []

    result = email_service.send_wish_requests(
        PEOPLE,
        lambda name: f"BCDFGH-{len(name)}",
        progress=lambda done, total: events.append((done, total)),
        on_delivery=lambda name, delivered: events.append((name, delivered)),
        on_session=lambda: events.append("signed in"),
    )

    messages = _bodies(mock_smtp)
    assert result == (2, 0)
    assert events == ["signed in", ("Alice", True), (1, 2), ("Bob", True), (2, 2)]
    assert "BCDFGH-5" in str(messages["alice@example.com"]["Subject"])
    assert "BCDFGH-3" in str(messages["bob@example.com"]["Subject"])
    assert all(message[WISHES_HEADER] for message in messages.values())
    assert "Bob" not in messages["alice@example.com"].get_content()


def test_simulated_bulk_send_does_not_touch_the_network(email_service: EmailService) -> None:
    """simulate=True counts everyone as successful without opening a connection."""
    assignments = {"Alice": "Bob", "Bob": "Charlie", "Charlie": "Alice"}
    emails = {
        "Alice": "alice@example.com",
        "Bob": "bob@example.com",
        "Charlie": "charlie@example.com",
    }

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        successful, failed = email_service.send_assignments(assignments, emails, simulate=True)

    assert (successful, failed) == (3, 0)
    mock_smtp.assert_not_called()


def test_participant_without_email_counts_as_failed(email_service: EmailService) -> None:
    """Someone's email is missing: it is recorded as a failure and does not break the batch."""
    successful, failed = email_service.send_assignments(
        {"Alice": "Bob", "Bob": "Alice"},
        {"Alice": "", "Bob": "bob@example.com"},
        simulate=True,
    )

    assert (successful, failed) == (1, 1)


@patch("smtplib.SMTP_SSL")
def test_one_failure_does_not_abort_the_batch(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """If one send blows up, the rest continues and is counted."""
    mock_smtp.return_value.__enter__.return_value.sendmail.side_effect = [
        None,
        smtplib.SMTPRecipientsRefused({}),
    ]

    successful, failed = email_service.send_assignments(
        {"Alice": "Bob", "Bob": "Alice"},
        {"Alice": "alice@example.com", "Bob": "bob@example.com"},
        simulate=False,
    )

    assert (successful, failed) == (1, 1)


PEOPLE = {"Alice": "alice@example.com", "Bob": "bob@example.com"}
DRAW = {"Alice": "Bob", "Bob": "Alice"}


@patch("smtplib.SMTP_SSL")
def test_a_bad_goodbye_does_not_undo_the_delivery(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """The emails are out: a server that fails to say goodbye is not a failed delivery."""
    mock_smtp.return_value.__exit__.side_effect = smtplib.SMTPResponseException(421, b"bye")

    assert email_service.send_assignments(DRAW, PEOPLE) == (2, 0)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (OSError("getaddrinfo failed"), ServerUnreachableError),
        (TimeoutError("timed out"), ServerUnreachableError),
        (smtplib.SMTPServerDisconnected("closed"), ServerUnreachableError),
        (smtplib.SMTPAuthenticationError(535, b"no"), LoginRejectedError),
        (UnicodeEncodeError("ascii", "\xa0", 0, 1, "ordinal not in range"), LoginRejectedError),
        (smtplib.SMTPResponseException(554, b"no service"), EmailError),
    ],
)
def test_a_session_that_does_not_open_says_why_and_sends_nothing(
    email_service: EmailService, error: Exception, expected: type[EmailError]
) -> None:
    """No network and a wrong password need different fixes, so they are told apart."""
    started: list[bool] = []

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        connection = mock_smtp.return_value.__enter__.return_value
        connection.login.side_effect = error
        with pytest.raises(EmailError) as excinfo:
            email_service.send_assignments(DRAW, PEOPLE, on_session=lambda: started.append(True))

    assert type(excinfo.value) is expected
    assert started == [], "the draw must not be archived: nobody was written to"
    connection.sendmail.assert_not_called()


@patch("smtplib.SMTP_SSL")
def test_the_connection_never_waits_for_ever(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """Without a timeout a dead network would hang the window for good."""
    email_service.check_login()

    assert 0 < mock_smtp.call_args.kwargs["timeout"] <= 60


@patch("smtplib.SMTP_SSL")
def test_each_attempt_is_reported_as_it_happens(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """Signed in first, then one report per person, before the next email goes out."""
    events: list[object] = []
    connection = mock_smtp.return_value.__enter__.return_value
    connection.sendmail.side_effect = lambda _from, to, _message: events.append(to)

    email_service.send_assignments(
        DRAW,
        PEOPLE,
        on_delivery=lambda name, delivered: events.append((name, delivered)),
        on_session=lambda: events.append("signed in"),
    )

    assert events == [
        "signed in",
        "alice@example.com",
        ("Alice", True),
        "bob@example.com",
        ("Bob", True),
    ]


@patch("smtplib.SMTP_SSL")
def test_nothing_is_sent_when_the_draw_cannot_be_archived(
    mock_smtp: MagicMock, email_service: EmailService
) -> None:
    """A delivery with no record could not be resent, so it does not start."""

    def disk_full() -> None:
        raise InvisibleFriendError("disk full")

    with pytest.raises(InvisibleFriendError, match="disk full"):
        email_service.send_assignments(DRAW, PEOPLE, on_session=disk_full)

    mock_smtp.return_value.__enter__.return_value.sendmail.assert_not_called()
