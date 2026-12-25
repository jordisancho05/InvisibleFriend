"""Reading the replies to the email that asks for gift ideas, over IMAP.

The mailbox is the sender's own, so this module is as shy as it can be: every folder is
opened read-only, only messages with the request's code in the subject are looked at,
and nothing is marked as read, moved or deleted. What people wrote is never logged.
"""

import email
import imaplib
import re
import ssl
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from email import policy
from email.message import EmailMessage, Message
from email.utils import getaddresses
from typing import Any

from invisible_friend.exceptions import (
    EmailError,
    LoginRejectedError,
    MailboxRefusedError,
    ServerUnreachableError,
)
from invisible_friend.replies import Reply, has_files, number_in, reply_text
from invisible_friend.services.email_service import WISHES_HEADER
from invisible_friend.utils.logger import get_logger

logger = get_logger(__name__)

IMAP_PORT = 993
IMAP_TIMEOUT = 30  # seconds, at each step

# The words come first in a message and the photos after them: a huge one is cut here.
MAX_BYTES = 2_000_000

# IMAP writes the months in English whatever the language of the computer.
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_FOLDER = re.compile(rb'\((?P<flags>[^)]*)\) (?:"(?:[^"\\]|\\.)*"|NIL) (?P<name>.+)')
_UID = re.compile(rb"\bUID (\d+)")
_HEADERS = f"MESSAGE-ID SUBJECT FROM TO CC AUTO-SUBMITTED {WISHES_HEADER.upper()}"


def imap_server(smtp_server: str) -> str:
    """The server that reads the account the emails are sent from: smtp.X -> imap.X."""
    return re.sub(r"^smtp\.", "imap.", smtp_server.strip(), flags=re.IGNORECASE)


class ReplyService:
    """Finds the replies to one request in the sender's mailbox."""

    def __init__(self, server: str, address: str, password: str, port: int = IMAP_PORT) -> None:
        """
        Initialize the service; nothing is opened yet.

        Args:
            server: IMAP server
            address: The account the request was sent from
            password: Its app password
            port: IMAP port (always over SSL)
        """
        self.server = server
        self.port = port
        self.address = address
        self.password = password

    def fetch(
        self,
        code: str,
        since: date,
        known: Collection[str] = (),
        progress: Callable[[int, int], None] | None = None,
    ) -> list[tuple[int, Reply]]:
        """
        Read the replies to a request.

        Args:
            code: The request's code, in the subject of every email
            since: The day the request started
            known: Ids of the replies already read, which are not downloaded again
            progress: Called with (done, total) after each reply

        Returns:
            (number in the subject, reply), in the order they arrived

        Raises:
            ServerUnreachableError: If there is no connection to the server
            LoginRejectedError: If the server refuses the credentials
            MailboxRefusedError: If the account cannot be read over IMAP
            EmailError: If the mailbox cannot be read for any other reason
        """
        found: dict[str, tuple[int, Reply]] = {}
        with self._session() as mailbox:
            pending: dict[str, list[tuple[bytes, str, int]]] = {}
            for folder in self._folders(mailbox):
                self._open(mailbox, folder)
                rows = self._headers(mailbox, code, since)
                pending[folder] = [row for row in rows if row[1] not in known]
            total = sum(len(rows) for rows in pending.values())
            done = 0
            for folder, rows in pending.items():
                if rows:
                    self._open(mailbox, folder)
                for uid, id_, number in rows:
                    found.setdefault(id_, (number, self._read(mailbox, uid, id_)))
                    done += 1
                    if progress is not None:
                        progress(done, total)
        logger.info("Found %s new replies in the mailbox", len(found))
        return sorted(found.values(), key=lambda item: item[1].when)

    @contextmanager
    def _session(self) -> Iterator[imaplib.IMAP4_SSL]:
        """A signed-in connection; whatever breaks it comes out as one of our errors."""
        try:
            with imaplib.IMAP4_SSL(
                self.server,
                self.port,
                ssl_context=ssl.create_default_context(),
                timeout=IMAP_TIMEOUT,
            ) as mailbox:
                self._login(mailbox)
                yield mailbox
        except EmailError as e:
            logger.error("%s", e)
            raise
        except (OSError, imaplib.IMAP4.abort) as e:
            logger.error("Lost the connection with %s: %s", self.server, e)
            raise ServerUnreachableError(f"Could not reach {self.server}: {e}") from e
        except imaplib.IMAP4.error as e:
            logger.error("%s could not read the mailbox: %s", self.server, e)
            raise EmailError(f"Could not read the mailbox: {e}") from e

    def _login(self, mailbox: imaplib.IMAP4_SSL) -> None:
        try:
            mailbox.login(self.address, self.password)
        except imaplib.IMAP4.abort:
            raise
        except (imaplib.IMAP4.error, UnicodeError) as e:
            # Gmail: "Your account is not enabled for IMAP use" (or "IMAP access is disabled").
            if re.search(r"not enabled|disabled", str(e), re.IGNORECASE):
                raise MailboxRefusedError(f"{self.server} does not allow IMAP: {e}") from e
            raise LoginRejectedError(f"Could not sign in to {self.server}: {e}") from e

    @staticmethod
    def _command(answer: tuple[str, list[Any]]) -> list[Any]:
        """The data of an answer, or an error when the server said no."""
        status, data = answer
        if status != "OK":
            raise EmailError(f"The mail server refused to read the mailbox: {data!r}")
        return data

    def _open(self, mailbox: imaplib.IMAP4_SSL, folder: str) -> None:
        """Look into a folder, with no permission to change anything in it."""
        self._command(mailbox.select(folder, readonly=True))

    def _folders(self, mailbox: imaplib.IMAP4_SSL) -> list[str]:
        """
        Where a reply can be: everything but the bin, and the spam.

        Gmail has a folder with all the mail, archived or not, whose name depends on the
        account's language but which is always flagged; elsewhere the inbox does.
        """
        everything, junk = "INBOX", None
        for line in self._command(mailbox.list()):
            match = _FOLDER.fullmatch(line) if isinstance(line, bytes) else None
            if match is None:
                continue
            flags = match["flags"].lower().split()
            # Names with accents come in a 7-bit encoding, and go back as they came.
            name = match["name"].decode("ascii", "replace")
            if b"\\all" in flags:
                everything = name
            elif b"\\junk" in flags:
                junk = name
        return [everything] if junk is None else [everything, junk]

    def _headers(
        self, mailbox: imaplib.IMAP4_SSL, code: str, since: date
    ) -> list[tuple[bytes, str, int]]:
        """(uid, message id, person's number) of the request's replies in the open folder."""
        # A day before: the server's day may not be ours.
        day = since - timedelta(days=1)
        uids = b" ".join(
            part
            for part in self._command(
                mailbox.uid(
                    "SEARCH",
                    "SINCE",
                    f"{day.day}-{_MONTHS[day.month - 1]}-{day.year}",
                    "SUBJECT",
                    f'"{code}"',
                )
            )
            if part
        ).split()
        if not uids:
            return []
        data = self._command(
            mailbox.uid(
                "FETCH",
                b",".join(uids).decode("ascii"),
                f"(UID BODY.PEEK[HEADER.FIELDS ({_HEADERS})])",
            )
        )
        rows = []
        for meta, content in _items(data):
            uid = _UID.search(meta)
            number = number_in(_subject(content), code)
            headers = email.message_from_bytes(content)
            automatic = [value.lower() for value in _values(headers, "Auto-Submitted")]
            # Our own emails are there too, and so are "I am on holiday" answers.
            if uid is None or number is None or set(automatic) - {"no"}:
                continue
            if any(_values(headers, WISHES_HEADER)) or self._is_ours(headers):
                continue
            id_ = next(iter(_values(headers, "Message-ID")), "") or f"{code}-{uid[1].decode()}"
            rows.append((uid[1], id_, number))
        return rows

    def _is_ours(self, headers: Message) -> bool:
        """
        Whether the organiser wrote it to somebody ("Thanks, noted!").

        An organiser who takes part with this same account answers to themselves, and
        that one does count.
        """

        def addresses(*names: str) -> set[str]:
            values = [value for name in names for value in _values(headers, name)]
            return {address.casefold() for _, address in getaddresses(values)}

        own = self.address.strip().casefold()
        return own in addresses("From") and own not in addresses("To", "Cc")

    def _read(self, mailbox: imaplib.IMAP4_SSL, uid: bytes, id_: str) -> Reply:
        """
        Download one reply, without marking it as read.

        People's mail is written by all sorts of programs. One message that cannot be
        understood does not take the other replies with it: it comes back as one whose
        contents have to be looked at in the mailbox, like those that only bring files.
        """
        data = self._command(
            mailbox.uid(
                "FETCH", uid.decode("ascii"), f"(UID INTERNALDATE BODY.PEEK[]<0.{MAX_BYTES}>)"
            )
        )
        for meta, content in _items(data):
            arrived = imaplib.Internaldate2tuple(meta)
            when = datetime(*arrived[:6]) if arrived else datetime.now().replace(microsecond=0)
            try:
                message = _parse(content)
                return Reply(id_, when, reply_text(message), has_files(message))
            except Exception as e:  # noqa: BLE001 - whatever the message has made it stumble on
                logger.warning("One reply could not be understood (%s)", type(e).__name__)
                return Reply(id_, when, "", files=True)
        raise EmailError("The mail server did not return a message it had listed")


def _items(data: list[Any]) -> Iterator[tuple[bytes, bytes]]:
    """(what the server says about a message, the text it sent) for each message of a FETCH."""
    for index, item in enumerate(data):
        if isinstance(item, tuple):
            after = data[index + 1] if index + 1 < len(data) else b""
            yield item[0] + (after if isinstance(after, bytes) else b""), item[1]


def _parse(content: bytes) -> EmailMessage:
    # policy.default builds EmailMessage objects, with decoded headers and contents.
    return email.message_from_bytes(content, policy=policy.default)


def _subject(content: bytes) -> str:
    """The subject, decoded; as it came if it is too badly written for that."""
    try:
        return str(_parse(content).get("Subject", ""))
    except Exception:  # noqa: BLE001 - the parser fails in many ways on a broken header
        return " ".join(_values(email.message_from_bytes(content), "Subject"))


def _values(headers: Message, name: str) -> list[str]:
    """
    What a header says, as it was written: nothing to interpret, so nothing can go wrong.

    policy.default does interpret it, and fails on some that are badly written ('From: "').
    """
    return [" ".join(str(value).split()) for value in headers.get_all(name, [])]
