"""Email sending service.

Two rules shape this module: `simulate=True` never opens a socket, and the log
records *that* a message went out, never *what* it revealed — the receiver's
name belongs in the inbox, not in `logs/`.
"""

import smtplib
import ssl
from collections.abc import Callable, Iterator, Mapping
from contextlib import ExitStack, contextmanager
from email.message import EmailMessage

from invisible_friend.exceptions import (
    EmailError,
    LoginRejectedError,
    ServerUnreachableError,
)
from invisible_friend.i18n import DEFAULT_LANGUAGE
from invisible_friend.models import GiftDetails, Wish
from invisible_friend.templates.email_template import EmailTemplate
from invisible_friend.utils.logger import get_logger

logger = get_logger(__name__)

# Seconds to wait for the server at each step. Without a limit a dead network
# would keep a delivery (and the window, which waits for it) hanging for ever.
SMTP_TIMEOUT = 30

# Marks the emails that ask for ideas, so that a copy of one is never taken for a reply.
WISHES_HEADER = "X-Invisible-Friend"


class EmailService:
    """Handles composing and sending the assignment emails."""

    def __init__(
        self,
        smtp_server: str,
        smtp_port: int,
        email_sender: str,
        password: str,
        gift: GiftDetails | None = None,
        language: str = DEFAULT_LANGUAGE,
    ) -> None:
        """
        Initialize the email service.

        Args:
            smtp_server: SMTP server
            smtp_port: SMTP port
            email_sender: Sender email address
            password: Sender password
            gift: Exchange date and budget for the email body; the defaults when omitted
            language: Language code the emails are written in
        """
        self.smtp_server = smtp_server
        self.smtp_port = smtp_port
        self.email_sender = email_sender
        self.password = password
        self.gift = gift if gift is not None else GiftDetails()
        self.language = language

    def create_email(self, recipient: str, subject: str, body: str) -> EmailMessage:
        """
        Build an EmailMessage object.

        Args:
            recipient: Recipient email address
            subject: Email subject
            body: Email body

        Returns:
            Configured EmailMessage
        """
        email = EmailMessage()
        email["From"] = self.email_sender
        email["To"] = recipient
        email["Subject"] = subject
        email.set_content(body)
        return email

    @contextmanager
    def _session(self) -> Iterator[smtplib.SMTP_SSL]:
        """
        Open one authenticated SMTP session.

        Only a failure to open it is an error. Once the messages are out, a server
        that says goodbye badly changes nothing: raising then would report a
        delivery that did happen as one that did not.

        Yields:
            A logged-in SMTP_SSL connection, closed on exit

        Raises:
            ServerUnreachableError: If there is no connection to the server
            LoginRejectedError: If the server refuses the credentials
            EmailError: If the session cannot be opened for any other reason
        """
        context = ssl.create_default_context()
        stage = "opening"
        try:
            with smtplib.SMTP_SSL(
                self.smtp_server, self.smtp_port, context=context, timeout=SMTP_TIMEOUT
            ) as smtp:
                smtp.login(self.email_sender, self.password)
                stage = "open"
                yield smtp
                stage = "closing"
        except (OSError, UnicodeError) as e:  # smtplib's own errors are OSErrors too
            if stage == "open":
                raise  # the caller's own failure, not the session's
            if stage == "opening":
                raise self._opening_error(e) from e
            logger.warning("The server closed the session with an error, ignored: %s", e)

    def _opening_error(self, error: Exception) -> EmailError:
        """What stopped the session from opening, as the error the window can explain."""
        # A password that is not ASCII cannot even be offered to the server.
        if isinstance(error, (smtplib.SMTPAuthenticationError, UnicodeError)):
            failure: EmailError = LoginRejectedError(
                f"Could not sign in to {self.smtp_server}: {error}"
            )
        elif isinstance(error, smtplib.SMTPServerDisconnected) or not isinstance(
            error, smtplib.SMTPException
        ):
            failure = ServerUnreachableError(f"Could not reach {self.smtp_server}: {error}")
        else:
            failure = EmailError(f"Could not open the SMTP session: {error}")
        logger.error("%s", failure)
        return failure

    def send_email(
        self,
        recipient: str,
        email: EmailMessage,
        connection: smtplib.SMTP_SSL | None = None,
    ) -> bool:
        """
        Send an email over SMTP.

        Args:
            recipient: Recipient email address
            email: EmailMessage object
            connection: An already authenticated session to reuse. Without it a
                new one is opened just for this message

        Returns:
            True if it was sent successfully

        Raises:
            EmailError: If sending fails
        """
        try:
            if connection is None:
                with self._session() as smtp:
                    smtp.sendmail(self.email_sender, recipient, email.as_string())
            else:
                connection.sendmail(self.email_sender, recipient, email.as_string())

            logger.debug("Message accepted by the server for %s", recipient)
            return True
        except smtplib.SMTPException as e:
            error_msg = f"SMTP error while sending email to {recipient}: {e}"
            logger.error(error_msg)
            raise EmailError(error_msg) from e
        except Exception as e:
            error_msg = f"Error while sending email to {recipient}: {e}"
            logger.error(error_msg)
            raise EmailError(error_msg) from e

    def send_assignment(
        self,
        recipient: str,
        person_name: str,
        assigned_person: str,
        connection: smtplib.SMTP_SSL | None = None,
        wish: Wish | None = None,
    ) -> bool:
        """
        Send the email with the Secret Santa assignment.

        Args:
            recipient: Recipient email address
            person_name: Name of the recipient
            assigned_person: Name of their secret friend
            connection: An already authenticated session to reuse
            wish: What the secret friend would like; None when nobody was asked

        Returns:
            True if it was sent successfully

        Raises:
            EmailError: If sending fails (raised by `send_email`, not re-wrapped)
        """
        body = EmailTemplate.render_body(
            person_name, assigned_person, self.gift, self.language, wish
        )
        email = self.create_email(recipient, EmailTemplate.subject(self.language), body)
        return self.send_email(recipient, email, connection)

    def send_assignments(
        self,
        assignments: dict[str, str],
        emails: dict[str, str],
        simulate: bool = False,
        progress: Callable[[int, int], None] | None = None,
        on_delivery: Callable[[str, bool], None] | None = None,
        on_session: Callable[[], None] | None = None,
        wishes: Mapping[str, Wish] | None = None,
    ) -> tuple[int, int]:
        """
        Send emails to multiple people over a single SMTP session.

        Args:
            assignments: Dict {person_name: secret_friend}
            emails: Dict {name: email}
            simulate: If True, only simulate without sending
            progress: Called with (done, total) after each recipient (the window's bar)
            on_delivery: Called with (person_name, delivered) right after each attempt
            on_session: Called once signed in, before the first email goes out. If it
                raises, nothing is sent
            wishes: What each person would like, by name; None when nobody was asked

        Returns:
            Tuple (successful, failed)

        Raises:
            EmailError: If the SMTP session cannot be opened at all
        """

        def send_one(name: str, recipient: str, connection: smtplib.SMTP_SSL | None) -> None:
            receiver = assignments[name]
            wish = None if wishes is None else wishes.get(receiver, Wish("none"))
            self.send_assignment(recipient, name, receiver, connection, wish)

        return self._send_many(
            list(assignments), emails, send_one, "Email", simulate, progress, on_delivery,
            on_session,
        )  # fmt: skip

    def send_test_emails(
        self,
        emails: dict[str, str],
        progress: Callable[[int, int], None] | None = None,
        on_delivery: Callable[[str, bool], None] | None = None,
    ) -> tuple[int, int]:
        """
        Send everyone a test email that reveals nothing, to check their address works.

        Args:
            emails: Dict {name: email}
            progress: Called with (done, total) after each recipient
            on_delivery: Called with (person_name, delivered) right after each attempt

        Returns:
            Tuple (successful, failed)

        Raises:
            EmailError: If the SMTP session cannot be opened at all
        """

        def send_one(name: str, recipient: str, connection: smtplib.SMTP_SSL | None) -> None:
            body = EmailTemplate.render_test_body(name, self.language)
            email = self.create_email(recipient, EmailTemplate.test_subject(self.language), body)
            self.send_email(recipient, email, connection)

        return self._send_many(
            list(emails), emails, send_one, "Test email", False, progress, on_delivery
        )

    def send_wish_requests(
        self,
        emails: dict[str, str],
        reference: Callable[[str], str],
        reminder: bool = False,
        progress: Callable[[int, int], None] | None = None,
        on_delivery: Callable[[str, bool], None] | None = None,
        on_session: Callable[[], None] | None = None,
    ) -> tuple[int, int]:
        """
        Ask people by email what they would like to get; they answer by replying.

        Args:
            emails: Dict {name: email}
            reference: Name -> the code in the subject that tells whose reply it is;
                called after `on_session`
            reminder: Whether it is the second email, for whoever has not answered
            progress: Called with (done, total) after each recipient
            on_delivery: Called with (person_name, delivered) right after each attempt
            on_session: Called once signed in, before the first email goes out

        Returns:
            Tuple (successful, failed)

        Raises:
            EmailError: If the SMTP session cannot be opened at all
        """

        def send_one(name: str, recipient: str, connection: smtplib.SMTP_SSL | None) -> None:
            subject = EmailTemplate.wishes_subject(reference(name), reminder, self.language)
            body = EmailTemplate.render_wishes_body(name, self.gift, reminder, self.language)
            email = self.create_email(recipient, subject, body)
            email[WISHES_HEADER] = "wishes"
            self.send_email(recipient, email, connection)

        label = "Ideas reminder" if reminder else "Ideas request"
        return self._send_many(
            list(emails), emails, send_one, label, False, progress, on_delivery, on_session
        )

    def _send_many(
        self,
        names: list[str],
        emails: dict[str, str],
        send_one: Callable[[str, str, smtplib.SMTP_SSL | None], None],
        label: str,
        simulate: bool,
        progress: Callable[[int, int], None] | None,
        on_delivery: Callable[[str, bool], None] | None,
        on_session: Callable[[], None] | None = None,
    ) -> tuple[int, int]:
        """One session for a whole batch; a person who fails never stops the rest."""
        successful = 0
        failed = 0
        total = len(names)

        logger.info("Starting %s delivery%s", label.lower(), " (SIMULATION)" if simulate else "")

        with ExitStack() as stack:
            # One login for the whole batch: authenticating once per
            # recipient is what makes Gmail flag the account mid-delivery.
            # Simulating enters no session at all.
            connection = None if simulate else stack.enter_context(self._session())
            if on_session is not None:
                on_session()

            for done, name in enumerate(names, 1):
                delivered = self._deliver(name, emails, connection, simulate, send_one, label)
                if delivered:
                    successful += 1
                else:
                    failed += 1
                if on_delivery is not None:
                    on_delivery(name, delivered)
                if progress is not None:
                    progress(done, total)

        logger.info("Delivery finished: %s successful, %s failed", successful, failed)
        return successful, failed

    @staticmethod
    def _deliver(
        name: str,
        emails: dict[str, str],
        connection: smtplib.SMTP_SSL | None,
        simulate: bool,
        send_one: Callable[[str, str, smtplib.SMTP_SSL | None], None],
        label: str,
    ) -> bool:
        """Send (or simulate) one person's email; False when it could not go out."""
        recipient_email = emails.get(name)
        if not recipient_email:
            logger.warning("No email for %s, skipping", name)
            return False
        if simulate:
            logger.info("%s simulated to %s", label, name)
            return True
        try:
            send_one(name, recipient_email, connection)
        except EmailError:
            return False
        logger.info("%s sent to %s", label, name)
        return True

    def check_login(self) -> None:
        """
        Sign in to the SMTP server and close the session, sending nothing.

        Raises:
            EmailError: If the server cannot be reached or rejects the credentials
        """
        with self._session():
            pass
        logger.info("Signed in to %s as the sender; nothing was sent", self.smtp_server)
