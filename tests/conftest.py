"""Fixtures shared across the whole suite.

All the data is fictional: the real participants live only in the app folder's
`settings.yaml`, outside the repo, which no test should read.
"""

import contextlib
import logging
import os
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from invisible_friend.models import Person
from invisible_friend.paths import HOME_ENV
from invisible_friend.services.email_service import EmailService
from invisible_friend.services.secret_santa import SecretSantaService
from invisible_friend.utils.logger import PACKAGE_LOGGER
from invisible_friend.validators import PairValidator

if TYPE_CHECKING:
    import tkinter as tk


@pytest.fixture(autouse=True)
def isolated_app_folders(
    tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> Path:
    """Point every app folder (config, data, logs) at a fresh temporary directory.

    Autouse on purpose: no test may read or write the real AppData / ~/.config,
    where the organiser's participants, credentials and past draws live.
    """
    home = tmp_path_factory.mktemp("app-home")
    monkeypatch.setenv(HOME_ENV, str(home))
    return home


@pytest.fixture(autouse=True)
def isolated_logging() -> Iterator[None]:
    """Undo any `configure_logging()` a test performs.

    Handlers are global state: without this, a test that configures logging
    leaves an open file handle on its `tmp_path` and pollutes the next one.
    """
    logger = logging.getLogger(PACKAGE_LOGGER)
    original_handlers = logger.handlers[:]
    original_level = logger.level

    yield

    for handler in logger.handlers[:]:
        if handler not in original_handlers:
            handler.close()
            logger.removeHandler(handler)
    logger.setLevel(original_level)


@pytest.fixture
def participants() -> list[Person]:
    """Four fictional participants."""
    return [
        Person("Alice", "alice@example.com"),
        Person("Bob", "bob@example.com"),
        Person("Charlie", "charlie@example.com"),
        Person("Diana", "diana@example.com"),
    ]


@pytest.fixture
def restrictions() -> list[list[str]]:
    """Two forbidden pairs."""
    return [["Alice", "Bob"], ["Charlie", "Diana"]]


@pytest.fixture
def validator(restrictions: list[list[str]]) -> PairValidator:
    """Validator loaded with the fictional restrictions."""
    return PairValidator(restrictions)


@pytest.fixture
def service(validator: PairValidator) -> SecretSantaService:
    """Assignment service with the fictional validator."""
    return SecretSantaService(validator, max_attempts=100)


@pytest.fixture
def email_service() -> EmailService:
    """Email service pointing at a fictional SMTP (never connects)."""
    return EmailService(
        smtp_server="smtp.example.com",
        smtp_port=465,
        email_sender="sender@example.com",
        password="app-password",
    )


@pytest.fixture(scope="session")
def shared_root() -> "Iterator[tk.Tk]":
    """One hidden Tk root for the whole suite, or a skip where Tk cannot start.

    Creating a second root in the same process fails now and then on Windows
    ("invalid command name tcl_findLibrary"), so the tests share one and the
    creation is retried before giving up.
    """
    import tkinter as tk  # here: the other tests also run where Tk is not installed

    error: tk.TclError | None = None
    for _ in range(3):
        try:
            window = tk.Tk()
        except tk.TclError as e:
            error = e
            time.sleep(0.05)
            continue
        break
    else:
        if os.environ.get("REQUIRE_TK"):
            pytest.fail(f"Tk must start here (REQUIRE_TK) and did not: {error}")
        pytest.skip(f"Tk not available here: {error}")
    window.withdraw()
    yield window
    with contextlib.suppress(tk.TclError):
        window.destroy()


@pytest.fixture
def root(shared_root: "tk.Tk") -> "Iterator[tk.Tk]":
    """The shared root, put back as fresh after each test: no widgets, no callbacks."""
    import tkinter as tk

    yield shared_root
    with contextlib.suppress(tk.TclError):
        for after_id in shared_root.tk.splitlist(shared_root.tk.call("after", "info")):
            shared_root.after_cancel(after_id)
        for child in list(shared_root.winfo_children()):
            child.destroy()
