"""A mailbox in memory that answers like `imaplib.IMAP4_SSL`, for the tests that read replies.

It keeps every command it is given, so a test can also check what was never asked for:
nothing is marked as read, moved or deleted.
"""

# Before Python 3.14 the annotations below would take `list` for the method of that name.
from __future__ import annotations

import imaplib
from dataclasses import dataclass, field
from datetime import datetime
from email import message_from_bytes, policy
from email.message import EmailMessage, Message
from types import TracebackType
from typing import Self

ALL_MAIL = '"[Gmail]/Todos"'
JUNK = '"[Gmail]/Spam"'


def reply(
    subject: str, text: str = "", sender: str = "alice@example.com", id_: str = "", **headers: str
) -> EmailMessage:
    """A made-up reply; `headers` adds others, with `_` standing for `-`."""
    message = EmailMessage(policy=policy.default)
    message["From"] = sender
    message["To"] = "organiser@example.com"
    message["Subject"] = subject
    message["Message-ID"] = id_ or f"<{abs(hash((subject, text, sender)))}@example.com>"
    for name, value in headers.items():
        del message[name.replace("_", "-")]
        message[name.replace("_", "-")] = value
    message.set_content(text)
    return message


def raw_reply(content: bytes) -> Message:
    """A reply exactly as it arrived, for the ones no decent program would write."""
    return message_from_bytes(content, policy=policy.compat32)


@dataclass
class FakeMailbox:
    """Folders with messages. Patch `imaplib.IMAP4_SSL` with one: calling it opens it."""

    folders: dict[str, list[tuple[datetime, Message]]] = field(default_factory=dict)
    login_error: Exception | None = None
    select_error: Exception | None = None
    commands: list[tuple[str, ...]] = field(default_factory=list)
    _open: str = ""

    def __post_init__(self) -> None:
        for name in ("INBOX", ALL_MAIL, JUNK):
            self.folders.setdefault(name, [])

    def add(self, message: Message, when: datetime, folder: str = ALL_MAIL) -> None:
        self.folders[folder].append((when, message))

    # -- what imaplib offers -------------------------------------------------

    def __call__(self, host: str, port: int, **options: object) -> Self:
        assert options.get("ssl_context") is not None
        assert options.get("timeout"), "a server that never answers would hang the window"
        self.commands.append(("CONNECT", host, str(port)))
        return self

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.commands.append(("LOGOUT",))

    def login(self, user: str, password: str) -> tuple[str, list[bytes]]:
        self.commands.append(("LOGIN", user))
        if self.login_error is not None:
            raise self.login_error
        return "OK", [b"signed in"]

    def list(self) -> tuple[str, list[bytes]]:
        flags = {"INBOX": "\\HasNoChildren", ALL_MAIL: "\\All \\HasNoChildren", JUNK: "\\Junk"}
        lines = [f'({flags[name]}) "/" {name}'.encode() for name in self.folders]
        return "OK", [b'(\\HasChildren \\Noselect) "/" "[Gmail]"', *lines]

    def select(self, mailbox: str, readonly: bool = False) -> tuple[str, list[bytes]]:
        self.commands.append(("SELECT", mailbox, "read-only" if readonly else "WRITABLE"))
        if self.select_error is not None:
            raise self.select_error
        self._open = mailbox
        return "OK", [str(len(self.folders[mailbox])).encode()]

    def uid(self, command: str, *args: str) -> tuple[str, list[object]]:
        self.commands.append((command, *args))
        messages = self.folders[self._open]
        if command == "SEARCH":
            word = args[-1].strip('"')
            found = [
                str(uid)
                for uid, (_, message) in enumerate(messages, 1)
                if word in str(message["Subject"])
            ]
            return "OK", [" ".join(found).encode()]
        assert command == "FETCH", f"the app must not send {command}"
        answer: list[object] = []
        for uid in args[0].split(","):
            when, message = messages[int(uid) - 1]
            raw = message.as_bytes()
            if "HEADER.FIELDS" in args[1]:
                content = raw.split(b"\n\n", 1)[0] + b"\r\n\r\n"
                meta = f"{uid} (UID {uid} BODY[HEADER.FIELDS (X)] {{{len(content)}}}".encode()
            else:
                content = raw
                moment = imaplib.Time2Internaldate(when.astimezone())
                meta = f"{uid} (UID {uid} INTERNALDATE {moment} BODY[]<0> {{{len(raw)}}}".encode()
            answer += [(meta, content), b")"]
        return "OK", answer
