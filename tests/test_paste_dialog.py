"""Tests for adding a pasted list: the controller call and the window that makes it.

The first half needs no display. The second one skips itself where Tk cannot start,
like `test_gui_app.py`. Every name and address is fictional.
"""

import contextlib
import logging
import os
import time
import tkinter as tk
from collections.abc import Iterator
from unittest.mock import patch

import pytest

from invisible_friend.config import Config
from invisible_friend.exceptions import ConfigError
from invisible_friend.gui import controller as controller_module
from invisible_friend.gui.app import SantaApp
from invisible_friend.gui.controller import GuiController, InputError
from invisible_friend.gui.dialogs import ThemedDialog
from invisible_friend.gui.paste_dialog import PasteDialog
from invisible_friend.paths import app_paths

PEOPLE = [
    ("Alice", "alice@example.com"),
    ("Bob", "bob@example.com"),
    ("Charlie", "charlie@example.com"),
]


@pytest.fixture(autouse=True)
def no_real_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """No sender, whatever the machine that runs the tests has set."""
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)


@pytest.fixture
def controller() -> GuiController:
    """Three fictional people, in temporary app folders."""
    controller = GuiController(app_paths())
    controller.mark_tutorial_done()
    for name, email in PEOPLE:
        controller.add_person(name, email)
    return controller


def names(controller: GuiController) -> list[str]:
    return [person.name for person in controller.data.participants]


def saved_names() -> list[str]:
    """Who the command line would read right now."""
    folders = app_paths()
    return [person.name for person in Config(folders.settings_file, folders.env_file).participants]


# -- the controller ----------------------------------------------------------


def test_a_pasted_list_is_saved_once_at_the_end(controller: GuiController) -> None:
    """Three people, one write of the settings file, all of them taking part."""
    with patch.object(
        controller_module, "save_settings", wraps=controller_module.save_settings
    ) as save:
        pasted = controller.add_people(
            "Ana   ana@example.com / Luis Juan luis@example.com / marta    marta@example.com"
        )

    assert save.call_count == 1
    assert pasted.wrong == []
    assert saved_names() == ["Alice", "Bob", "Charlie", "Ana", "Luis Juan", "marta"]
    assert all(person.active for person in controller.data.participants)


def test_the_right_ones_go_in_and_the_wrong_ones_come_back(controller: GuiController) -> None:
    """A name of this event is taken, whatever its capitals."""
    pasted = controller.add_people("Ana ana@example.com\nALICE a@example.com\nLuis luis@example")

    assert saved_names() == ["Alice", "Bob", "Charlie", "Ana"]
    assert [(line.text, line.key) for line in pasted.wrong] == [
        ("ALICE a@example.com", "paste.name_taken"),
        ("Luis luis@example", "paste.bad_address"),
    ]


def test_the_same_name_in_another_event_is_not_taken(controller: GuiController) -> None:
    """Each event has its own participants."""
    controller.create_event("Reyes")

    pasted = controller.add_people("Alice alice@example.com")

    assert pasted.wrong == []
    assert names(controller) == ["Alice"]


def test_adding_somebody_discards_the_test_draw(controller: GuiController) -> None:
    """It was made without them."""
    controller.run_test_draw()

    controller.add_people("Ana ana@example.com")

    assert controller.test_draw is None


def test_a_list_with_nobody_right_changes_nothing(controller: GuiController) -> None:
    """No save, and the test draw still holds."""
    controller.run_test_draw()

    with patch.object(controller_module, "save_settings") as save:
        pasted = controller.add_people("Ana\nluis@example.com")

    assert len(pasted.wrong) == 2
    assert names(controller) == ["Alice", "Bob", "Charlie"]
    assert controller.test_draw is not None
    save.assert_not_called()


@pytest.mark.parametrize("text", ["", " \n \n"])
def test_an_empty_box_is_pointed_out(controller: GuiController, text: str) -> None:
    """Rather than a button that seems to do nothing."""
    with pytest.raises(InputError) as excinfo:
        controller.add_people(text)

    assert excinfo.value.key == "paste.empty"


def test_a_failed_save_adds_nobody_so_it_can_be_tried_again(controller: GuiController) -> None:
    """Otherwise the second try would find every name taken."""
    text = "Ana ana@example.com\nLuis luis@example.com"
    with (
        patch.object(controller_module, "save_settings", side_effect=ConfigError("disk full")),
        pytest.raises(InputError) as excinfo,
    ):
        controller.add_people(text)

    assert excinfo.value.key == "errors.save_failed"
    assert names(controller) == ["Alice", "Bob", "Charlie"]
    assert controller.add_people(text).wrong == []
    assert saved_names() == ["Alice", "Bob", "Charlie", "Ana", "Luis"]


def test_nothing_pasted_reaches_the_log(
    controller: GuiController, caplog: pytest.LogCaptureFixture
) -> None:
    """Neither the good lines nor the wrong ones, not even with --debug."""
    with caplog.at_level(logging.DEBUG):
        controller.add_people("Ana ana@example.com\nLuis luis@example\nMarta")

    for pasted in ("Ana", "Luis", "Marta", "@example"):
        assert pasted not in caplog.text


# -- the window --------------------------------------------------------------


@pytest.fixture(scope="module")
def shared_root() -> Iterator[tk.Tk]:
    """One hidden Tk root for the module, or a skip where Tk cannot start (test_gui_app.py)."""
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
def app(
    shared_root: tk.Tk, controller: GuiController, monkeypatch: pytest.MonkeyPatch
) -> Iterator[SantaApp]:
    """The window on the participants, with dialogs kept off screen."""
    monkeypatch.setattr(ThemedDialog, "present", lambda self: None)
    app = SantaApp(shared_root, controller)
    app.show("people")
    yield app
    with contextlib.suppress(tk.TclError):
        for after_id in shared_root.tk.splitlist(shared_root.tk.call("after", "info")):
            shared_root.after_cancel(after_id)
        for child in list(shared_root.winfo_children()):
            child.destroy()


def paste(dialog: PasteDialog, text: str) -> None:
    """Replace what is in the box and press the button."""
    dialog.text.delete("1.0", "end")
    dialog.text.insert("1.0", text)
    dialog.submit()


def content(box: tk.Text) -> list[str]:
    return box.get("1.0", "end-1c").split("\n")


def test_a_right_list_goes_in_and_the_window_closes(app: SantaApp) -> None:
    """The list behind shows them, and says how many were added."""
    dialog = app.paste_people()

    paste(dialog, "Ana ana@example.com\nLuis Juan; luis@example.com")

    assert not dialog.winfo_exists()
    shown = [app.people_tree.item(row, "values")[0] for row in app.people_tree.get_children()]
    assert shown == ["Alice", "Bob", "Charlie", "Ana", "Luis Juan"]
    assert app.status is not None
    assert app.status.cget("text") == app.t("paste.added", count=2)


def test_wrong_lines_stay_in_the_box_with_their_reason(app: SantaApp) -> None:
    """The right one is already in; correcting the others and trying again finishes."""
    dialog = app.paste_people()

    paste(dialog, "Luis luis@example\nAna ana@example.com\nMarta")

    assert names(app.controller) == ["Alice", "Bob", "Charlie", "Ana"]
    assert content(dialog.text) == ["Luis luis@example", "Marta"]
    assert content(dialog.reasons) == [
        app.t("paste.line", line=1, reason=app.t("paste.bad_address", email="luis@example")),
        app.t("paste.line", line=2, reason=app.t("paste.no_address", name="Marta")),
    ]
    assert app.t("paste.added", count=1) in dialog.summary.cget("text")
    assert app.t("paste.left", count=2) in dialog.summary.cget("text")

    paste(dialog, "Luis luis@example.com\nMarta marta@example.com")

    assert not dialog.winfo_exists()
    assert names(app.controller) == ["Alice", "Bob", "Charlie", "Ana", "Luis", "Marta"]
    # Both tries: it was one list for whoever pasted it.
    assert app.status is not None
    assert app.status.cget("text") == app.t("paste.added", count=3)


def test_the_text_stays_when_nothing_could_be_saved(app: SantaApp) -> None:
    """The reason is shown and the box keeps the list for another try."""
    dialog = app.paste_people()
    paste(dialog, "Marta")

    with patch.object(controller_module, "save_settings", side_effect=ConfigError("disk full")):
        paste(dialog, "Ana ana@example.com")

    assert content(dialog.text) == ["Ana ana@example.com"]
    assert "disk full" in dialog.summary.cget("text")
    assert content(dialog.reasons) == [""]
    assert names(app.controller) == ["Alice", "Bob", "Charlie"]


def test_an_empty_box_says_so(app: SantaApp) -> None:
    """The window waits for a list."""
    dialog = app.paste_people()

    paste(dialog, "\n")

    assert dialog.winfo_exists()
    assert dialog.summary.cget("text") == app.t("paste.empty")


def test_a_shared_address_is_allowed_with_the_usual_warning(app: SantaApp) -> None:
    """One mailbox for two is right for a family and a leak after a slip: it is said."""
    dialog = app.paste_people()

    paste(dialog, "Ana alice@example.com\nLuis luis@example.com")

    assert names(app.controller)[-2:] == ["Ana", "Luis"]
    assert app.status is not None
    assert app.t("gui.saved_shared", name="Alice", others="Ana") in app.status.cget("text")


def test_people_who_already_shared_an_address_are_not_mentioned(app: SantaApp) -> None:
    """The warning is about the list just pasted."""
    app.controller.add_person("Diana", "alice@example.com")
    dialog = app.paste_people()

    paste(dialog, "Ana ana@example.com")

    assert app.status is not None
    assert app.status.cget("text") == app.t("paste.added", count=1)


def test_enter_adds_a_line_instead_of_submitting(app: SantaApp) -> None:
    """Unlike the windows with one-line fields."""
    dialog = app.paste_people()

    assert not dialog.bind("<Return>")
    assert not dialog.text.bind("<Return>")


def test_what_was_added_does_not_come_back_with_undo(app: SantaApp) -> None:
    """Ctrl+Z after a try is about the correction, not about the whole list."""
    dialog = app.paste_people()
    paste(dialog, "Ana ana@example.com\nMarta")

    with contextlib.suppress(tk.TclError):  # "nothing to undo"
        dialog.text.edit_undo()

    assert content(dialog.text) == ["Marta"]


def test_the_warning_keeps_its_place_under_a_long_list(app: SantaApp) -> None:
    """In a low window the list gives up its height, not the message below it."""
    assert app.status is not None
    siblings = app.status.master.pack_slaves()

    assert app.status.pack_info()["side"] == "bottom"
    assert siblings.index(app.status) < siblings.index(app.people_tree.master)
