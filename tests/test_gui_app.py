"""Smoke tests for the Tk window itself.

They need a display: on a headless machine (the CI's Linux runners) Tk cannot
start and the whole module is skipped. Where it must start (the CI's Windows
runner, the release) REQUIRE_TK turns that skip into a failure. Dialogs are built
but never shown, and nothing here opens a network connection (every send is
patched at `smtplib.SMTP_SSL`).
"""

import imaplib
import smtplib
import threading
import time
import tkinter as tk
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from invisible_friend.gui.app import VIEWS, SantaApp, window_size
from invisible_friend.gui.controller import GuiController, mask_email
from invisible_friend.gui.dialogs import (
    ConfirmDialog,
    MessageDialog,
    PersonDialog,
    RestrictionDialog,
    ThemedDialog,
)
from invisible_friend.gui.draw_view import RecordDialog
from invisible_friend.gui.events_dialog import EventsDialog
from invisible_friend.gui.groups_dialog import GroupDialog
from invisible_friend.gui.lists import RowList, picked_keys
from invisible_friend.gui.settings_dialog import SettingsDialog
from invisible_friend.gui.tour import STEPS
from invisible_friend.gui.widgets import FlatButton
from invisible_friend.gui.wish_view import WishDialog
from invisible_friend.paths import app_paths
from invisible_friend.utils import file_handler
from tests.mailbox import FakeMailbox, reply
from tests.user_input import click, double_click, press

PEOPLE = [
    ("Alice", "alice@example.com"),
    ("Bob", "bob@example.com"),
    ("Charlie", "charlie@example.com"),
]
NAMES = [name for name, _ in PEOPLE]


@pytest.fixture
def app(root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> SantaApp:
    """The window on three fictional people, with dialogs kept off screen."""
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)
    monkeypatch.setattr(ThemedDialog, "present", lambda self: None)
    controller = GuiController(app_paths())
    controller.mark_tutorial_done()
    for name, email in PEOPLE:
        controller.add_person(name, email)
    return SantaApp(root, controller)


@pytest.fixture
def ready(app: SantaApp) -> SantaApp:
    """The same window with a sender: nothing is missing to send the draw."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    return app


def _finish_job(app: SantaApp) -> None:
    """Run the event loop until the worker thread's result has been shown."""
    deadline = time.monotonic() + 10
    while app.busy and time.monotonic() < deadline:
        app.root.update()
        time.sleep(0.01)
    assert not app.busy, "the background job never finished"


def _texts(widget: tk.Misc) -> list[str]:
    """Every text shown under a widget."""
    own = [str(widget.cget("text"))] if "text" in widget.keys() else []  # noqa: SIM118 - Tk
    return own + [text for child in widget.winfo_children() for text in _texts(child)]


def _list_in(widget: tk.Misc) -> RowList | None:
    """The list of a view, if it has one."""
    if isinstance(widget, RowList):
        return widget
    return next(filter(None, map(_list_in, widget.winfo_children())), None)


def _rows(widget: tk.Misc) -> list[list[str]]:
    """The words of each row of the list of a view, by column and without the buttons."""
    listed = _list_in(widget)
    assert listed is not None
    rows = []
    for number in range(1, len(listed) + 1):
        cells = [
            cell
            for cell in listed.area.inner.grid_slaves(row=number)
            if int(cell.grid_info()["columnspan"]) == 1
        ]
        cells.sort(key=lambda cell: int(cell.grid_info()["column"]))
        rows.append([" ".join(filter(None, _texts(cell))) for cell in cells[:-1]])
    return rows


def _messages(app: SantaApp) -> list[str]:
    """What the message windows open right now say."""
    return [
        text
        for child in app.root.winfo_children()
        if isinstance(child, MessageDialog)
        for text in _texts(child)
    ]


def _pair_window(app: SantaApp) -> RestrictionDialog | None:
    """The window of a pair, if it is open."""
    windows = [w for w in app.root.winfo_children() if isinstance(w, RestrictionDialog)]
    return windows[-1] if windows else None


def _question(app: SantaApp) -> ConfirmDialog | None:
    """The question that is open right now, if there is one."""
    found = [
        child
        for parent in (app.root, app.settings)
        if parent is not None and parent.winfo_exists()
        for child in parent.winfo_children()
        if isinstance(child, ConfirmDialog)
    ]
    assert len(found) <= 1
    return found[0] if found else None


@contextmanager
def _in_use(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every file refuses to be replaced: another program has it open and does not let go."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    with patch("os.replace", side_effect=PermissionError(13, "in use")):
        yield


# -- the frame: banner, tabs and footer --------------------------------------


def test_every_step_opens(app: SantaApp) -> None:
    """Each tab builds its view without an error, and only that tab is lit."""
    for view in VIEWS:
        app.header.tabs[view]._command()
        app.root.update_idletasks()

        assert app.view == view
        assert [name for name, tab in app.header.tabs.items() if tab.active] == [view]


def test_the_footer_leads_from_one_step_to_the_next(app: SantaApp) -> None:
    """One green button until the last step, where there is nowhere else to go."""
    seen = [app.view]
    while app.next_button.winfo_manager():
        following = VIEWS[len(seen)]
        assert app.t("gui.next_step", step=app.t(f"gui.nav_{following}")) in str(
            app.next_button.cget("text")
        )
        app.next_button.invoke()
        seen.append(app.view)

    assert tuple(seen) == VIEWS
    app.next_step()
    assert app.view == VIEWS[-1]


def test_the_tabs_always_say_how_each_step_stands(app: SantaApp) -> None:
    """They change with an edit, without going to look at the step."""

    def said() -> dict[str, str]:
        return {name: tab.state_text for name, tab in app.header.tabs.items()}

    def expected() -> dict[str, str]:
        steps = app.controller.tab_states()
        return {name: app.t(step.key, **step.values) for name, step in steps.items()}

    before = said()
    assert before == expected()
    assert all(before.values())

    app.people.toggle_person("Bob")

    assert said() == expected()
    assert said()["people"] != before["people"]


def test_the_banner_names_the_open_event(app: SantaApp) -> None:
    """It used to say Christmas whatever the event was."""
    app.controller.create_event("Reyes")
    app.refresh()

    assert app.header._event == "Reyes"
    assert app.header._when


def test_the_header_snow_stops_when_the_window_closes(app: SantaApp) -> None:
    """No animation callback is left behind once the header is gone."""
    app.header.destroy()

    assert app.header._after_id is None


def test_the_snow_covers_the_whole_banner_behind_the_words(
    app: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spread over the real width, also after a resize, and never over the title."""
    header = app.header
    for width in (1000, 2000):
        monkeypatch.setattr(header, "winfo_width", lambda width=width: width)
        header._redraw()

        xs = [header.coords(item)[0] for item, _, _ in header._flakes]
        assert max(xs) > width * 0.7
        assert min(xs) < width * 0.3
    order = list(header.find_all())
    assert max(order.index(item) for item, _, _ in header._flakes) < min(
        order.index(item) for item in header.find_withtag("front")
    )
    assert app.controller.data.event.name in str(header.event_button.cget("text"))


def test_the_window_grows_with_the_display_but_fits_in_it(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On a laptop at 150 % the last step, the one that sends, must stay on screen."""
    monkeypatch.setattr(root, "winfo_screenwidth", lambda: 1920)
    monkeypatch.setattr(root, "winfo_screenheight", lambda: 1080)

    monkeypatch.setattr(root, "winfo_fpixels", lambda _distance: 96.0)
    assert window_size(root, 1060, 720) == (1060, 720)
    monkeypatch.setattr(root, "winfo_fpixels", lambda _distance: 144.0)
    assert window_size(root, 1060, 720) == (1590, 945)


def test_a_window_opened_near_the_bottom_stays_on_the_screen(
    root: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its buttons are the last thing in it: they must not fall below the edge."""
    app = SantaApp(root, GuiController(app_paths()))
    monkeypatch.setattr(root, "winfo_rooty", lambda: 5 * root.winfo_screenheight())

    dialog = MessageDialog(root, app.fonts, app.catalog, "Hello")

    top = int(dialog.geometry().rsplit("+", 1)[1])
    assert 0 <= top <= dialog.winfo_screenheight() - dialog.winfo_reqheight()


# -- the tour ----------------------------------------------------------------


def test_the_tour_visits_every_step_and_is_remembered(app: SantaApp) -> None:
    """Continue through every card; at the end the tour does not open by itself again."""
    (app_paths().config_dir / "window.json").unlink()
    app.start_tour()
    tour = app.tour
    assert tour is not None
    visited = []

    for _ in STEPS:
        visited.append(app.view)
        assert tour.active
        tour.next()

    assert set(visited) == set(VIEWS)
    assert app.tour is None
    assert not app.controller.tutorial_pending()


def test_the_tour_can_be_skipped(app: SantaApp) -> None:
    """Skip ends it at once and counts as seen."""
    (app_paths().config_dir / "window.json").unlink()
    app.start_tour()
    assert app.tour is not None

    app.tour.finish()

    assert app.tour is None
    assert not app.controller.tutorial_pending()


def test_the_tour_ends_even_if_it_cannot_be_noted(
    app: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The worst that can happen is that it opens again next time."""
    (app_paths().config_dir / "window.json").unlink()
    app.start_tour()
    assert app.tour is not None

    with _in_use(monkeypatch):
        app.tour.finish()

    assert app.tour is None
    assert app.controller.tutorial_pending()


# -- people ------------------------------------------------------------------


def test_the_person_window_adds_a_participant(app: SantaApp) -> None:
    """Fill the separate window, Save: the person is listed and the window closes."""
    dialog = app.people.add_person()
    dialog.name.set("Diana")
    dialog.email.set("diana@example.com")

    dialog.submit()

    assert list(app.people.rows) == [*NAMES, "Diana"]
    assert app.people.rows["Diana"].email.cget("text") == "diana@example.com"
    assert not dialog.winfo_exists()


def test_the_person_window_explains_a_mistake_and_stays_open(app: SantaApp) -> None:
    """A bad address is reported inside the window, which waits for a fix."""
    dialog = app.people.add_person()
    dialog.name.set("Diana")
    dialog.email.set("not-an-email")

    dialog.submit()

    assert dialog.winfo_exists()
    assert dialog.error.cget("text")


def test_the_person_window_can_leave_someone_out(app: SantaApp) -> None:
    """Untick 'Takes part' in the window: listed, but out of this event's draw."""
    dialog = app.people.add_person()
    dialog.name.set("Diana")
    dialog.email.set("diana@example.com")
    dialog.active.set(False)

    dialog.submit()

    assert [p.name for p in app.controller.data.event.players] == NAMES
    assert not app.people.rows["Diana"].tick.ticked


def test_somebody_is_changed_from_their_own_row(app: SantaApp) -> None:
    """The row's button opens the window with what is saved, and Remove asks first."""
    app.people.edit_person("Bob").close()
    dialog = app.people.edit_person("Bob")
    assert (dialog.name.get(), dialog.email.get()) == PEOPLE[1]
    assert dialog.remove_button is not None
    dialog.name.set("Bobby")

    dialog.submit()

    assert list(app.people.rows) == ["Alice", "Bobby", "Charlie"]
    question = app.people.remove_person("Bobby")
    assert "Bobby" in app.people.rows, "nothing goes until it is confirmed"
    question.confirm()
    assert list(app.people.rows) == ["Alice", "Charlie"]


def test_the_takes_part_box_toggles_in_place(app: SantaApp) -> None:
    """The row and the count change without rebuilding the list."""
    listed = app.people.list
    row = app.people.rows["Bob"]
    colour = row.name.cget("fg")

    row.tick.invoke()

    assert app.people.list is listed, "the list was not rebuilt"
    assert app.people.rows["Bob"] is row
    assert not row.tick.ticked
    assert row.name.cget("fg") != colour
    assert not app.controller.data.participants[1].active


def test_nobody_is_left_out_while_emails_go_out(app: SantaApp) -> None:
    """The box of a row is dead during a delivery, like the buttons."""
    app.set_busy(True)

    app.people.rows["Bob"].tick.invoke()

    assert app.people.rows["Bob"].tick.ticked
    assert app.controller.data.participants[1].active
    app.set_busy(False)


def test_a_person_has_shortcuts(app: SantaApp) -> None:
    """Double click changes them, the space bar ticks them and Del asks to remove them."""
    row = app.people.rows["Bob"]

    double_click(row.email)
    dialogs = [child for child in app.root.winfo_children() if isinstance(child, PersonDialog)]
    assert [dialog.name.get() for dialog in dialogs] == ["Bob"]
    dialogs[0].close()

    press(app.people.list, "space")
    assert not row.tick.ticked
    assert not app.controller.data.participants[1].active
    press(app.people.list, "space")
    assert app.controller.data.participants[1].active

    press(app.people.list, "Delete")
    question = _question(app)
    assert question is not None
    assert app.t("gui.confirm_remove_person", name="Bob") in _texts(question)
    assert "Bob" in app.people.rows, "nothing goes until it is confirmed"
    question.confirm()
    assert list(app.people.rows) == ["Alice", "Charlie"]


def test_a_pair_and_a_group_have_shortcuts(app: SantaApp) -> None:
    """As their buttons: a pair goes at once, a group asks first."""
    app.controller.add_group("The Smiths", ["Alice", "Bob"])
    app.controller.add_restriction("Alice", "Charlie")
    app.refresh()

    double_click(app.people.pair_buttons["Alice", "Charlie"].master)
    opened = _pair_window(app)
    assert opened is not None
    opened.close()
    press(app.people.rules, "Delete")
    assert app.controller.data.event.restrictions == []

    double_click(app.people.group_buttons["The Smiths"].master)
    dialogs = [child for child in app.root.winfo_children() if isinstance(child, GroupDialog)]
    assert len(dialogs) == 1
    dialogs[0].close()
    press(app.people.rules, "Delete")
    question = _question(app)
    assert question is not None
    assert [group.name for group in app.controller.data.event.groups] == ["The Smiths"]
    question.confirm()
    assert app.controller.data.event.groups == []


def test_the_row_picked_is_still_picked_after_an_edit(app: SantaApp) -> None:
    """The list is made again, but the keys go on with the same person."""
    click(app.people.rows["Charlie"].name)

    app.controller.add_restriction("Alice", "Bob")
    app.refresh()

    assert picked_keys(app.people.list) == ["Charlie"]
    press(app.root, "space")
    assert [p.name for p in app.controller.data.event.players] == ["Alice", "Bob"]


def test_no_shortcut_works_while_emails_go_out(app: SantaApp) -> None:
    """They are as dead as the buttons they stand for."""
    app.controller.add_restriction("Alice", "Charlie")
    app.controller.add_group("The Smiths", ["Alice", "Bob"])
    app.refresh()
    open_before = len(app.root.winfo_children())
    app.set_busy(True)

    double_click(app.people.rows["Bob"].name)
    press(app.people.list, "space", "Delete", "Return")
    for button in (
        app.people.pair_buttons["Alice", "Charlie"],
        app.people.group_buttons["The Smiths"],
    ):
        double_click(button.master)
        press(app.people.rules, "Delete", "Return")

    assert len(app.root.winfo_children()) == open_before, "no window was opened"
    event = app.controller.data.event
    assert [p.name for p in event.players] == NAMES
    assert (len(event.restrictions), len(event.groups)) == (1, 1)


def test_saving_somebody_elses_address_is_pointed_out(app: SantaApp) -> None:
    """Saved all the same, with a warning in the footer instead of the usual tick."""
    dialog = app.people.add_person()
    dialog.name.set("Diana")
    dialog.email.set("alice@example.com")

    dialog.submit()

    expected = app.t("gui.saved_shared", name="Diana", others="Alice")
    assert app.status.cget("text") == expected
    assert len(app.controller.data.participants) == len(PEOPLE) + 1
    noted = _texts(app.people.rows["Alice"].notes)
    assert noted == [app.t("gui.note_shared", names="Diana")]


def test_a_person_says_how_their_test_email_went(ready: SantaApp) -> None:
    """Under the address: sent or failed, and nothing at all when not tested yet."""
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        connection = mock_smtp.return_value.__enter__.return_value
        ready.controller.send_test_emails(names=["Bob"])
        connection.sendmail.side_effect = smtplib.SMTPException("no")
        ready.controller.send_test_emails(names=["Charlie"])

    ready.refresh()

    now = datetime.now()
    today = ready.catalog.date(now.day, now.month)
    notes = [_texts(ready.people.rows[name].notes) for name in NAMES]
    assert notes == [
        [],
        [ready.t("gui.note_check_ok", date=today)],
        [ready.t("gui.note_check_failed", date=today)],
    ]


def test_an_empty_event_says_what_to_do(app: SantaApp) -> None:
    """The hints are there only while there is nothing to show."""
    hints = {app.t("gui.people_empty"), app.t("gui.restrictions_empty")}
    app.controller.add_restriction("Alice", "Bob")
    app.refresh()
    assert not hints & set(_texts(app.content))

    app.controller.create_event("Office")
    app.refresh()

    assert hints <= set(_texts(app.content))


def test_the_restriction_window_adds_a_pair(app: SantaApp) -> None:
    """Pick two people in the separate window: the pair is saved, and shown on both."""
    dialog = app.people.add_restriction()
    assert dialog is not None
    dialog.first.set("Alice")
    dialog.second.set("Bob")

    dialog.submit()

    assert app.controller.data.restrictions == [["Alice", "Bob"]]
    assert app.t("gui.pair", first="Alice", second="Bob") in _texts(app.content)
    assert dialog.remove_button is None, "there is nothing to remove yet"


def test_a_pair_is_edited_from_the_list(app: SantaApp) -> None:
    """Its window opens with the two as they are, and explains a mistake inside."""
    app.controller.add_restriction("Alice", "Bob")
    app.controller.add_restriction("Bob", "Charlie")
    app.refresh()

    app.people.pair_buttons["Alice", "Bob"].invoke()
    dialog = _pair_window(app)
    assert dialog is not None
    assert (dialog.first.get(), dialog.second.get()) == ("Alice", "Bob")
    assert dialog.title() == app.t("gui.restriction_dialog_edit")

    dialog.first.set("Charlie")
    dialog.submit()
    assert dialog.winfo_exists()
    assert dialog.error.cget("text") == app.t("errors.restriction_exists")

    dialog.first.set("Alice")
    dialog.second.set("Charlie")
    dialog.submit()
    assert not dialog.winfo_exists()
    assert app.controller.data.restrictions == [["Alice", "Charlie"], ["Bob", "Charlie"]]
    assert app.t("gui.pair", first="Alice", second="Charlie") in _texts(app.people.area.inner)


def test_a_pair_is_removed_from_its_window(app: SantaApp) -> None:
    """At once, with no question: it takes a moment to add it again."""
    app.controller.add_restriction("Alice", "Bob")
    app.refresh()

    dialog = app.people.edit_restriction("Alice", "Bob")
    assert dialog.remove_button is not None
    dialog.remove_button.invoke()

    assert not dialog.winfo_exists()
    assert app.controller.data.restrictions == []
    assert app.people.pair_buttons == {}


def test_the_earlier_draws_rule_has_its_switch(app: SantaApp) -> None:
    """Untick it and it is saved, with a note that says it is off."""
    assert app.people.avoid_past.get()
    assert app.t("gui.past_draws_none") in _texts(app.content)

    app.people.avoid_past.set(False)
    app.people.toggle_past_draws()

    assert not app.controller.data.event.avoid_past_draws
    assert not app.people.avoid_past.get()
    assert app.t("gui.past_draws_off") in _texts(app.content)


def test_a_switch_that_cannot_be_saved_goes_back(app: SantaApp) -> None:
    """What is on screen is what is saved, always."""
    app.people.avoid_past.set(False)
    with patch.object(app.controller, "set_avoid_past_draws", side_effect=OSError("disk full")):
        app.people.toggle_past_draws()
    assert app.people.avoid_past.get()

    app.show("gift")
    assert app.wishes.switch is not None
    app.wishes.switch.set(True)
    with patch.object(app.controller, "set_ask_wishes", side_effect=OSError("disk full")):
        app.wishes.toggle()
    assert not app.wishes.switch.get()
    assert len(_messages(app)) >= 2


def test_the_switch_is_never_pushed_out_of_a_low_window(app: SantaApp) -> None:
    """Packed before the list, so the list is what gives up its height."""
    rules = app.people.rules
    packed = rules.master.pack_slaves()

    panel = next(w for w in packed if app.t("gui.avoid_past_draws") in _texts(w))

    assert panel.pack_info()["side"] == "bottom"
    assert packed.index(panel) < packed.index(rules)


# -- the gift ----------------------------------------------------------------


def test_the_gift_is_saved_as_it_is_typed(app: SantaApp) -> None:
    """No button to remember: the preview and the file follow the fields."""
    app.show("gift")
    app.gift.no_max.set(False)
    for field, value in ((app.gift.day, "24"), (app.gift.minimum, "15"), (app.gift.maximum, "30")):
        field.set(value)
    assert app.gift._pending is not None, "it waits for the last key"

    assert app.gift.flush() == ""

    gift = GuiController(app_paths()).data.gift
    assert (gift.exchange_day, gift.min_budget, gift.max_budget) == (24, 15, 30)
    preview = str(app.gift.preview.cget("text"))
    assert all(number in preview for number in ("24", "15", "30"))
    assert app.status.cget("text") == app.t("gui.saved")


def test_what_was_just_typed_is_not_lost_by_leaving(app: SantaApp) -> None:
    """Going to another step, or to the events, saves it first."""
    app.show("gift")
    app.gift.day.set("20")
    app.show("draw")
    assert app.controller.data.gift.exchange_day == 20

    app.show("gift")
    app.gift.day.set("21")
    assert app.open_events() is not None
    assert app.controller.data.gift.exchange_day == 21


def test_a_wrong_value_is_explained_and_not_saved(app: SantaApp) -> None:
    """Beside the field and, when it is left like that, in the footer of the next step."""
    app.show("gift")
    before = app.controller.data.gift

    app.gift.minimum.set("a lot")
    problem = app.gift.flush()

    assert problem
    assert app.gift.problem.cget("text") == problem
    assert app.controller.data.gift == before

    app.gift.minimum.set("plenty")
    app.show("draw")
    assert app.status.cget("text") == problem
    assert app.controller.data.gift == before


def test_a_wrong_value_waits_in_its_step_to_be_corrected(ready: SantaApp) -> None:
    """It can be left: it is still there on coming back, and the draw waits for it."""
    kept = ready.controller.gift_text()
    ready.show("gift")
    ready.gift.day.set("40")

    ready.show("draw")

    said = str(ready.status.cget("text"))
    assert kept in said, "it says what it goes back to if it is not corrected"
    assert ready.header.tabs["gift"].state_text == ready.t("gui.tab_gift_wrong")
    assert ready.draw.send_button is not None and not ready.draw.send_button.enabled
    assert said in _texts(ready.content), "the list says it too"

    ready.draw.checks["gift"].invoke()
    assert ready.view == "gift"
    assert ready.gift.day.get() == "40"
    assert ready.gift.problem.cget("text") == said

    ready.gift.day.set("20")
    ready.show("draw")
    assert ready.controller.data.gift.exchange_day == 20
    assert ready.header.tabs["gift"].state_text != ready.t("gui.tab_gift_wrong")
    assert ready.draw.send_button is not None and ready.draw.send_button.enabled


def test_going_back_to_the_saved_value_is_enough(app: SantaApp) -> None:
    """Typing what there was leaves nothing to correct."""
    app.show("gift")
    before = app.gift.minimum.get()
    app.gift.minimum.set("a lot")
    assert app.gift.flush()

    app.gift.minimum.set(before)

    assert app.gift.flush() == ""
    assert app.gift.problem.cget("text") == ""
    assert app.controller.gift_problem() is None
    assert app.header.tabs["gift"].state_text != app.t("gui.tab_gift_wrong")


def test_nothing_is_sent_with_a_wrong_value(ideas: SantaApp) -> None:
    """Neither the draw nor the emails that ask for ideas: both say the date."""
    ideas.gift.day.set("40")

    assert ideas.draw.ask_send() is None
    assert ideas.wishes.pick_ask() is None
    assert ideas.wishes.pick_reminder() is None

    problem = ideas.gift.flush()
    assert problem
    assert _messages(ideas).count(problem) == 3


def test_each_event_has_its_own_gift_to_correct(app: SantaApp) -> None:
    """What was typed in one event never ends up in another, and waits for its return."""
    christmas = app.controller.data.event.id
    app.show("gift")
    app.gift.day.set("40")
    app.gift.minimum.set("33")
    dialog = _events(app).add_event()
    dialog.name.set("Reyes")

    dialog.submit()

    assert app.controller.data.event.name == "Reyes"
    assert app.gift.day.get() != "40"
    assert app.gift.flush() == ""
    assert app.controller.data.gift.min_budget != 33
    assert app.header.tabs["gift"].state_text != app.t("gui.tab_gift_wrong")

    _events(app).rows[christmas].open.invoke()
    assert (app.gift.day.get(), app.gift.minimum.get()) == ("40", "33")
    assert app.gift.problem.cget("text")


def test_closing_asks_when_the_gift_is_wrong(
    app: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What was typed would be lost: the window says so, and what the gift goes back to."""
    closed: list[bool] = []
    monkeypatch.setattr(app.root, "destroy", lambda: closed.append(True))
    app.show("gift")
    app.gift.day.set("40")

    app.close()
    app.close()

    question = app.close_question
    assert question is not None and question.winfo_exists()
    assert _question(app) is question, "asked once"
    said = " ".join(_texts(question))
    assert app.controller.gift_text() in said
    assert app.controller.data.event.name not in said, "there is only one event"
    question.close()
    assert not closed

    app.close()
    assert app.close_question is not None
    app.close_question.confirm()
    assert closed == [True]


def test_closing_names_the_event_whose_gift_is_wrong(
    app: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It may not be the one on screen."""
    closed: list[bool] = []
    monkeypatch.setattr(app.root, "destroy", lambda: closed.append(True))
    app.show("gift")
    app.gift.day.set("40")
    app.gift.flush()
    wrong = app.controller.data.event.name
    app.controller.create_event("Reyes")
    app.refresh()

    app.close()

    assert app.close_question is not None
    said = " ".join(_texts(app.close_question))
    assert wrong in said
    assert "Reyes" not in said
    assert not closed


def test_closing_saves_what_was_just_typed(app: SantaApp, monkeypatch: pytest.MonkeyPatch) -> None:
    """With nothing wrong there is no question."""
    closed: list[bool] = []
    monkeypatch.setattr(app.root, "destroy", lambda: closed.append(True))
    app.show("gift")
    app.gift.day.set("20")

    app.close()

    assert closed == [True]
    assert GuiController(app_paths()).data.gift.exchange_day == 20


def test_no_maximum_locks_its_field(app: SantaApp) -> None:
    """It comes back when a maximum is wanted, and not before a delivery is over."""
    app.show("gift")
    app.gift.no_max.set(True)
    app.gift._sync_max_box()
    assert app.gift.max_box.instate(["disabled"])

    app.set_busy(True)
    assert all(field.instate(["disabled"]) for field in app.gift._fields)
    app.set_busy(False)

    assert app.gift.max_box.instate(["disabled"])
    assert sum(field.instate(["disabled"]) for field in app.gift._fields) == 1


# -- ideas -------------------------------------------------------------------


@pytest.fixture
def ideas(ready: SantaApp) -> SantaApp:
    """The gift step with the ideas on and everybody already asked."""
    ready.controller.set_ask_wishes(True)
    with patch("smtplib.SMTP_SSL"):
        ready.wishes.desk.ask(NAMES)
    ready.show("gift")
    return ready


def _reply(app: SantaApp, name: str, text: str) -> FakeMailbox:
    """A mailbox with somebody's reply."""
    found = app.wishes.desk.current()
    assert found is not None
    mailbox = FakeMailbox()
    mailbox.add(reply(f"Re: ({found.reference(name)})", text), datetime(2026, 12, 7, 10, 30))
    return mailbox


def test_the_ideas_have_their_switch(app: SantaApp) -> None:
    """Off, there is only the switch, and the draw's list says they are not asked for."""
    app.show("gift")
    assert _list_in(app.content) is None
    assert app.action_buttons == []
    assert app.wishes.switch is not None and not app.wishes.switch.get()

    app.wishes.switch.set(True)
    app.wishes.toggle()

    assert app.controller.data.event.ask_wishes
    assert [row[0] for row in _rows(app.content)] == NAMES
    app.show("draw")
    assert app.t("gui.step_wishes") in _texts(app.content)


def test_asking_for_ideas_offers_whoever_has_not_been_asked(app: SantaApp) -> None:
    """They come ticked; once asked, a tick means sending it again."""
    app.controller.set_ask_wishes(True)
    app.show("gift")
    assert app.wishes.pick_ask() is None, "no sender yet"
    app.controller.save_sender("sender@gmail.com", "app-password")
    dialog = app.wishes.pick_ask()
    assert dialog is not None
    assert dialog.chosen() == NAMES
    dialog.toggle(2)

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        dialog.confirm_button.invoke()
        _finish_job(app)

    connection = mock_smtp.return_value.__enter__.return_value
    assert [call.args[1] for call in connection.sendmail.call_args_list] == [
        "alice@example.com",
        "bob@example.com",
    ]
    again = app.wishes.pick_ask()
    assert again is not None
    assert again.chosen() == ["Charlie"]


def test_the_reminder_is_for_whoever_has_not_answered(ideas: SantaApp) -> None:
    """Alice said it already: she is offered, but not ticked."""
    with patch("imaplib.IMAP4_SSL", _reply(ideas, "Alice", "Una bufanda")):
        ideas.wishes.buttons["read"].invoke()
        _finish_job(ideas)

    dialog = ideas.wishes.pick_reminder()

    assert dialog is not None
    assert dialog.chosen() == ["Bob", "Charlie"]


def test_reading_the_replies_shows_them(ideas: SantaApp) -> None:
    """Each person's words, and never who gives to them."""
    ideas.controller.run_test_draw()

    with patch("imaplib.IMAP4_SSL", _reply(ideas, "Bob", "Un libro")):
        ideas.wishes.read()
        _finish_job(ideas)

    rows = _rows(ideas.content)
    assert [row[0] for row in rows] == NAMES
    assert rows[1][1:3] == [ideas.t("wishes.state_ideas"), "Un libro"]
    for index, row in enumerate(rows):
        others = [name for name in NAMES if name != NAMES[index]]
        assert not any(name in " ".join(row) for name in others)
    assert ideas.status.cget("text") == ideas.t("wishes.read_new", names="Bob")


def test_a_mailbox_that_cannot_be_read_is_explained(ideas: SantaApp) -> None:
    """A work account may not allow it: that is not a wrong password."""
    error = imaplib.IMAP4.error("[ALERT] Your account is not enabled for IMAP use")

    with patch("imaplib.IMAP4_SSL", FakeMailbox(login_error=error)):
        ideas.wishes.read()
        _finish_job(ideas)

    assert ideas.status.cget("text") == ideas.t("wishes.error_mailbox")


def test_the_ideas_can_be_corrected_in_their_window(ideas: SantaApp) -> None:
    """Saving it as it was changes nothing; going back brings what they wrote."""
    with patch("imaplib.IMAP4_SSL", _reply(ideas, "Bob", "Un livro")):
        ideas.wishes.read()
        _finish_job(ideas)

    def opened() -> WishDialog:
        dialog = ideas.wishes.open_person("Bob")
        assert dialog is not None
        return dialog

    opened().save()
    assert ideas.wishes.desk.answers("Bob").correction is None

    dialog = opened()
    assert "Un livro" in dialog.wrote.get("1.0", "end")
    dialog.text.replace("1.0", "end", "Un libro")
    dialog.save()
    assert _rows(ideas.content)[1][2] == "Un libro"

    opened().restore()
    assert _rows(ideas.content)[1][2] == "Un livro"


def test_a_correction_that_cannot_be_saved_is_not_lost(
    ideas: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window stays open with it, to try again."""
    with patch("imaplib.IMAP4_SSL", _reply(ideas, "Bob", "Un livro")):
        ideas.wishes.read()
        _finish_job(ideas)
    dialog = ideas.wishes.open_person("Bob")
    assert dialog is not None
    dialog.text.replace("1.0", "end", "Un libro")

    with _in_use(monkeypatch):
        dialog.save()

    assert dialog.winfo_exists()
    assert dialog.text.get("1.0", "end").strip() == "Un libro"
    assert _messages(ideas), "and it is explained"
    dialog.save()
    assert not dialog.winfo_exists()
    assert _rows(ideas.content)[1][2] == "Un libro"


def test_a_double_click_opens_somebodys_ideas(ideas: SantaApp) -> None:
    """As the button of the row."""
    listed = _list_in(ideas.content)
    assert listed is not None

    double_click(ideas.wishes.see["Bob"].master)

    opened = [child for child in ideas.root.winfo_children() if isinstance(child, WishDialog)]
    assert len(opened) == 1
    assert picked_keys(listed) == ["Bob"]


def test_the_last_replies_are_read_before_sending(ideas: SantaApp) -> None:
    """A change of mind an hour ago counts. Then it asks, as always, and sends nothing yet."""
    asked: list[str] = []
    with (
        patch.object(ideas.draw, "confirm_send", side_effect=asked.append),
        patch("smtplib.SMTP_SSL") as mock_smtp,
        patch("imaplib.IMAP4_SSL", _reply(ideas, "Alice", "Una bufanda")),
    ):
        ideas.show("draw")
        assert ideas.draw.ask_send() is None
        _finish_job(ideas)

    assert asked == [ideas.t("wishes.send_summary", ideas=1, unsure=0, none=2)]
    mock_smtp.assert_not_called()


def test_not_being_able_to_read_does_not_stop_the_draw(ideas: SantaApp) -> None:
    """The question says why, and the organiser decides."""
    asked: list[str] = []
    with (
        patch.object(ideas.draw, "confirm_send", side_effect=asked.append),
        patch("imaplib.IMAP4_SSL", side_effect=OSError("no route")),
    ):
        ideas.draw.ask_send()
        _finish_job(ideas)

    assert len(asked) == 1
    assert ideas.t("wishes.send_not_read", reason=ideas.t("errors.offline")) in asked[0]


def test_a_surprise_while_reading_does_not_stop_the_draw_either(ideas: SantaApp) -> None:
    """Not only the errors somebody thought of: the question comes all the same."""
    asked: list[str] = []
    with (
        patch.object(ideas.draw, "confirm_send", side_effect=asked.append),
        patch.object(ideas.wishes.desk, "read", side_effect=IndexError("odd")),
    ):
        ideas.draw.ask_send()
        _finish_job(ideas)

    assert len(asked) == 1
    assert ideas.t("wishes.send_not_read", reason=ideas.explain(IndexError("odd"))) in asked[0]


def test_damaged_ideas_are_explained_and_can_be_asked_for_again(ideas: SantaApp) -> None:
    """No list that looks as if nobody had answered, and no question to send the draw."""
    ideas.controller.wish_store.path.write_text("not json", encoding="utf-8")

    ideas.show("gift")

    assert ideas.t("wishes.error_damaged") in _texts(ideas.content)
    assert _list_in(ideas.content) is None
    assert ideas.action_buttons == [ideas.wishes.buttons["ask"]]
    dialog = ideas.wishes.pick_ask()
    assert dialog is not None
    assert dialog.chosen() == NAMES

    with (
        patch.object(ideas.draw, "confirm_send") as confirm,
        patch.object(ideas, "message") as message,
    ):
        ideas.draw.ask_send()
        _finish_job(ideas)
    confirm.assert_not_called()
    message.assert_called_once_with(ideas.t("wishes.error_damaged"))


def test_once_the_draw_is_sent_the_ideas_can_only_be_read(ideas: SantaApp) -> None:
    """No button works but the ones to look, and what they open cannot be edited."""
    with patch("smtplib.SMTP_SSL"):
        ideas.controller.send()
    ideas.show("gift")

    assert ideas.t("wishes.locked") in _texts(ideas.content)
    assert ideas.action_buttons == list(ideas.wishes.see.values())
    assert ideas.wishes.buttons == {}
    assert list(ideas.wishes.see) == NAMES
    dialog = ideas.wishes.open_person("Alice")
    assert dialog is not None
    assert (dialog.on_save, dialog.on_restore) == (None, None)
    assert str(dialog.text.cget("state")) == "disabled"


# -- the draw ----------------------------------------------------------------


def test_the_draw_cannot_be_sent_until_everything_is_there(app: SantaApp) -> None:
    """No sender yet: the button is off, the list says so and leads to where it is solved."""
    app.show("draw")

    shown = _texts(app.content)
    assert app.t("gui.draw_not_ready") in shown
    assert app.t("gui.send_draw_blocked") in shown
    send = app.draw.send_button
    assert send is not None and not send.enabled
    assert send not in app.action_buttons

    app.draw.checks["sender"].invoke()
    assert isinstance(app.settings, SettingsDialog)
    app.settings.address.set("sender@gmail.com")
    app.settings.password.set("app-password")
    assert app.settings.save_account()

    assert app.t("gui.draw_ready") in _texts(app.content)
    assert app.t("gui.send_draw", count=3) in _texts(app.content)
    assert app.draw.send_button is not None and app.draw.send_button.enabled


@pytest.mark.parametrize(("step", "view"), [("people", "people"), ("gift", "gift")])
def test_the_list_before_sending_leads_to_each_step(app: SantaApp, step: str, view: str) -> None:
    """Each thing to look over has the button that goes and changes it."""
    app.show("draw")

    app.draw.checks[step].invoke()

    assert app.view == view


def test_the_test_draw_shows_nothing_until_it_is_asked_for(app: SantaApp) -> None:
    """The result needs its button, a warning and a second click; no name before that."""
    app.show("draw")
    assert not app.draw.trials["result"].enabled
    assert not app.draw.trials["email"].enabled

    app.draw.trials["draw"].invoke()

    assert app.draw.trials["result"].enabled
    assert app.draw.trials["email"].enabled
    assert app.status.cget("text") == app.t("gui.test_ready")
    assert "→" not in " ".join(_texts(app.content))
    dialog = app.draw.show_test_result()
    assert dialog is not None
    assert not dialog.revealed
    assert app.draw.show_email_preview() is not None


def test_the_test_email_goes_only_to_the_people_ticked(ready: SantaApp) -> None:
    """'Test email to...': tick Bob, confirm, and only Bob is written to."""
    ready.show("draw")
    dialog = ready.draw.pick_test_emails()
    assert dialog is not None
    assert [name for name, *_ in dialog.people] == NAMES
    assert dialog.chosen() == [], "nobody is ticked until the organiser does it"

    dialog.toggle(1)
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        dialog.confirm_button.invoke()
        _finish_job(ready)

    connection = mock_smtp.return_value.__enter__.return_value
    assert [call.args[1] for call in connection.sendmail.call_args_list] == ["bob@example.com"]


def test_with_nobody_ticked_the_test_email_cannot_be_sent(ready: SantaApp) -> None:
    """The button stays off until somebody is ticked, and goes off again without anybody."""
    ready.show("draw")
    dialog = ready.draw.pick_test_emails()
    assert dialog is not None

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        dialog.confirm_button.invoke()
        assert not ready.busy
        dialog.tick_all(True)
        assert dialog.chosen() == NAMES
        assert dialog.confirm_button.enabled
        dialog.tick_all(False)
        dialog.confirm_button.invoke()

    assert not ready.busy
    mock_smtp.assert_not_called()


def test_the_test_email_list_leaves_out_who_does_not_take_part(app: SantaApp) -> None:
    """Only this event's players are offered; with none, or no sender, it does not open."""
    assert app.draw.pick_test_emails() is None, "no sender yet"
    app.controller.save_sender("sender@gmail.com", "app-password")
    app.controller.set_active("Bob", False)

    dialog = app.draw.pick_test_emails()

    assert dialog is not None
    assert [name for name, *_ in dialog.people] == ["Alice", "Charlie"]


def test_sending_twice_warns_that_everyone_gets_somebody_else(ready: SantaApp) -> None:
    """The mistake to prevent: a second draw on top of one that already went out."""
    first = ready.draw.ask_send()
    assert first is not None
    assert first.title() == ready.t("gui.confirm_send_title")
    first.close()

    with patch("smtplib.SMTP_SSL"):
        ready.controller.send()
    ready.show("draw")

    second = ready.draw.ask_send()
    assert second is not None
    assert second.title() == ready.t("gui.confirm_again_title")
    assert ready.t("gui.send_again") in _texts(ready.content)
    assert ready.t("gui.send_draw", count=3) not in _texts(ready.content)


def test_the_last_question_says_what_the_emails_say(ready: SantaApp) -> None:
    """The date, the budget, the language and the sender: the last chance to see them."""
    ready.controller.set_gift(24, 12, 15, 30)

    def asked() -> str:
        question = ready.draw.ask_send()
        assert question is not None
        text = " ".join(_texts(question))
        question.close()
        return text

    def expected() -> list[str]:
        sender = mask_email("sender@gmail.com")
        return [ready.controller.gift_text(), ready.controller.language_name(), sender]

    assert all(number in expected()[0] for number in ("24", "15", "30"))
    first = asked()
    assert all(words in first for words in expected())

    ready.change_language("en")
    assert "English" in asked()

    with patch("smtplib.SMTP_SSL"):
        ready.controller.send()
    ready.show("draw")
    second = asked()
    assert ready.t("gui.confirm_again_title") != ready.t("gui.confirm_send_title")
    assert all(words in second for words in expected()), "a second draw too"


def test_the_last_question_warns_when_nobody_was_asked(ready: SantaApp) -> None:
    """With the ideas on, the emails would go out without them and nobody would know."""
    warning = ready.t("wishes.send_not_asked")

    def asked() -> str:
        question = ready.draw.confirm_send()
        assert question is not None
        text = " ".join(_texts(question))
        question.close()
        return text

    assert warning not in asked(), "they are off"
    ready.controller.set_ask_wishes(True)
    assert warning in asked()
    with patch("smtplib.SMTP_SSL"):
        ready.wishes.desk.ask(NAMES)
    assert warning not in asked()


def test_the_test_emails_are_still_there_after_sending(ready: SantaApp) -> None:
    """An address corrected late is worth trying; the test draw has no use any more."""
    with patch("smtplib.SMTP_SSL"):
        ready.controller.send()
    ready.show("draw")
    assert set(ready.draw.trials) == {"all", "some"}
    assert ready.t("gui.test_draw") not in _texts(ready.content)

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        ready.draw.trials["all"].invoke()
        question = _question(ready)
        assert question is not None
        question.confirm()
        _finish_job(ready)

    connection = mock_smtp.return_value.__enter__.return_value
    assert connection.sendmail.call_count == len(NAMES)
    assert len(ready.controller.history_records()) == 1, "it is no draw"
    assert set(ready.draw.trials) == {"all", "some"}


def test_nothing_is_sent_again_without_an_account(
    ready: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The buttons are off, the step says why and one of them leads to the account."""
    with patch("smtplib.SMTP_SSL"):
        ready.controller.send()
    monkeypatch.delenv("MAILSENDER")
    monkeypatch.delenv("PASSWORD")
    ready.show("draw")
    draw = ready.draw

    def alive() -> list[bool]:
        assert draw.send_button is not None
        return [button.enabled for button in (*draw.resend.values(), draw.send_button)]

    assert alive() == [False] * 4
    assert ready.t("gui.resend_blocked") in _texts(ready.content)
    ready.set_busy(True)
    ready.set_busy(False)
    assert alive() == [False] * 4, "a job that ends does not bring them back"

    assert draw.account is not None
    draw.account.invoke()
    assert ready.settings is not None and ready.settings.winfo_exists()
    ready.settings.address.set("sender@gmail.com")
    ready.settings.password.set("app-password")
    assert ready.settings.save_account()

    assert alive() == [True] * 4
    assert draw.account is None
    assert ready.t("gui.resend_blocked") not in _texts(ready.content)


def test_an_earlier_draw_is_not_sent_again_without_an_account(
    root: tk.Tk, ready: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its window can be opened to look, and leads to the account as well."""
    with patch("smtplib.SMTP_SSL"):
        GuiController(app_paths(), lambda: datetime(2026, 12, 1)).send()
    later = SantaApp(root, GuiController(app_paths(), lambda: datetime(2027, 11, 1)))
    monkeypatch.delenv("MAILSENDER")
    monkeypatch.delenv("PASSWORD")
    later.show("draw")
    double_click(later.draw.earlier[0].master)
    opened = [child for child in root.winfo_children() if isinstance(child, RecordDialog)]
    assert len(opened) == 1
    dialog = opened[0]
    assert not any(button.enabled for button in (dialog.everybody, *dialog.resend.values()))
    assert later.t("gui.resend_blocked") in _texts(dialog)

    assert dialog.account is not None
    dialog.account.invoke()

    assert not dialog.winfo_exists()
    assert later.settings is not None and later.settings.winfo_exists()


def test_after_sending_the_step_says_how_each_email_went(ready: SantaApp) -> None:
    """The whole way: the button, the question, the emails and one row per person."""
    ready.show("draw")
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        connection = mock_smtp.return_value.__enter__.return_value
        connection.sendmail.side_effect = lambda _sender, to, _message: (
            (_ for _ in ()).throw(smtplib.SMTPException("no")) if to == "bob@example.com" else {}
        )
        question = ready.draw.ask_send()
        assert question is not None
        question.confirm()
        _finish_job(ready)

    rows = _rows(ready.content)
    assert [row[0] for row in rows] == NAMES
    statuses = [ready.t(f"gui.status_{status}") for status in ("sent", "failed", "sent")]
    assert [row[2] for row in rows] == statuses
    assert ready.t("gui.sent_missing", names="Bob") in _texts(ready.content)
    for name, row in zip(NAMES, rows, strict=True):
        assert not any(other in " ".join(row) for other in NAMES if other != name)
    assert ready.draw.earlier == [], "the draw just sent is not an earlier one"


def test_one_email_is_sent_again_as_it_was(ready: SantaApp) -> None:
    """The button of the row repeats that person's, with the same draw."""
    with patch("smtplib.SMTP_SSL"):
        ready.controller.send()
    record = ready.controller.current_draw()
    assert record is not None
    ready.show("draw")

    question = ready.draw.ask_resend_one(record, "Bob")
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        question.confirm()
        _finish_job(ready)

    connection = mock_smtp.return_value.__enter__.return_value
    assert [call.args[1] for call in connection.sendmail.call_args_list] == ["bob@example.com"]
    after = ready.controller.current_draw()
    assert after is not None
    assert after.assignments == record.assignments


def test_an_earlier_draw_lists_its_people_without_their_receivers(
    root: tk.Tk, ready: SantaApp
) -> None:
    """Name, address and status per person; the result stays behind its warning."""
    with patch("smtplib.SMTP_SSL"):
        GuiController(app_paths(), lambda: datetime(2026, 12, 1)).send()
    later = SantaApp(root, GuiController(app_paths(), lambda: datetime(2027, 11, 1)))
    later.show("draw")
    assert len(later.draw.earlier) == 1
    assert later.t("gui.draw_ready") in _texts(later.content), "a new year, a new draw"

    dialog = later.draw.open_record(later.draw.records[0])

    rows = _rows(dialog)
    assert sorted(row[0] for row in rows) == NAMES
    assert all(len(row) == 3 for row in rows), "no receiver column"
    for row in rows:
        assert not any(other in " ".join(row) for other in NAMES if other != row[0])
    assert sorted(dialog.resend) == NAMES
    assert not dialog.reveal().revealed, "the result needs a second click to show"


def test_a_draw_that_had_to_swap_somebody_says_so(
    root: tk.Tk, ready: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three people, second year: the message after sending carries the warning."""
    with patch("smtplib.SMTP_SSL"):
        GuiController(app_paths(), lambda: datetime(2026, 12, 1)).send()
        later = SantaApp(root, GuiController(app_paths(), lambda: datetime(2027, 12, 1)))
        shown: list[str] = []
        monkeypatch.setattr(later, "report", lambda text, ok=False: shown.append(text))
        later.finish("sent", later.controller.send())

    assert len(shown) == 1
    assert later.t("gui.sent_swapped") in shown[0]


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (OSError("getaddrinfo failed"), "errors.offline"),
        (smtplib.SMTPAuthenticationError(535, b"no"), "errors.login_rejected"),
    ],
)
def test_a_failed_connection_is_explained_in_plain_words(
    ready: SantaApp, error: Exception, key: str
) -> None:
    """Not 'something went wrong: [Errno 11001]'. Nothing was sent, and it says so."""
    ready.show("draw")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        mock_smtp.return_value.__enter__.side_effect = error
        ready.draw.start_send()
        _finish_job(ready)

    assert ready.status.cget("text") == ready.t(key)
    assert ready.controller.history_records() == []


# -- while something is being sent -------------------------------------------


def test_nothing_else_can_start_during_a_delivery(ready: SantaApp) -> None:
    """A click on the open step used to rebuild it with its buttons alive again."""
    ready.show("draw")
    release = threading.Event()
    ready.run_in_background("checked", release.wait)
    buttons, progress = ready.action_buttons, ready.progress
    banner = [ready.header.event_button, ready.header.settings_button]

    ready.header.tabs["draw"]._command()
    ready.header.tabs["people"]._command()
    ready.run_in_background("checked", lambda: pytest.fail("a second job started"))

    assert ready.view == "draw"
    assert ready.action_buttons is buttons, "the view was not rebuilt"
    assert ready.progress is progress
    assert buttons and not any(button.enabled for button in [*buttons, *banner])
    assert ready.open_events() is None
    assert ready.open_settings() is None

    release.set()
    _finish_job(ready)
    assert all(button.enabled for button in [*ready.action_buttons, *banner])


@pytest.mark.parametrize("view", VIEWS)
def test_every_button_that_would_do_nothing_looks_dead(ideas: SantaApp, view: str) -> None:
    """On any step, while something is going on, and all of them back afterwards."""

    def alive(widget: tk.Misc) -> list[str]:
        own = [str(widget["text"])] if isinstance(widget, FlatButton) and widget.enabled else []
        return own + [text for child in widget.winfo_children() for text in alive(child)]

    ideas.controller.add_group("The Smiths", ["Alice", "Bob"])
    ideas.controller.add_restriction("Alice", "Charlie")
    ideas.show(view)
    before = alive(ideas.frame)

    ideas.set_busy(True)
    assert alive(ideas.frame) == []

    ideas.set_busy(False)
    assert alive(ideas.frame) == before


def test_closing_during_a_delivery_explains_why_not(app: SantaApp) -> None:
    """Closing would cut the emails off halfway; the notice goes away by itself."""
    app.set_busy(True)

    app.close()
    app.close()

    assert app.root.winfo_exists()
    notice = app.wait_notice
    assert notice is not None
    assert app.t("errors.busy") in _texts(notice)
    app.set_busy(False)
    assert not notice.winfo_exists()


# -- events ------------------------------------------------------------------


def _events(app: SantaApp) -> EventsDialog:
    dialog = app.open_events()
    assert dialog is not None
    return dialog


def test_a_new_event_is_made_in_its_window_and_opened(app: SantaApp) -> None:
    """New event copying the open one: the banner and every step switch to it."""
    events = _events(app)
    dialog = events.add_event()
    dialog.name.set("Reyes")
    assert dialog.source() == app.controller.data.event.id, "copies the open event by default"

    dialog.submit()

    assert app.controller.data.event.name == "Reyes"
    assert list(app.people.rows) == NAMES
    assert app.header._event == "Reyes"
    assert not events.winfo_exists()
    assert [e.name for e in app.controller.data.events] == ["Navidad", "Reyes"]


def test_a_new_event_can_start_empty(app: SantaApp) -> None:
    """'Start from scratch' copies nobody."""
    dialog = _events(app).add_event()
    dialog.name.set("Amigos")
    dialog.start.set(dialog.choices[0][0])

    dialog.submit()

    assert app.controller.data.event.name == "Amigos"
    assert app.controller.data.participants == []


def test_another_event_is_opened_from_its_row(app: SantaApp) -> None:
    """The step on screen shows its people, and the open one is marked in the list."""
    christmas = app.controller.data.event
    app.controller.create_event("Reyes")
    app.refresh()
    assert app.people.rows == {}
    events = _events(app)
    assert not events.rows[app.controller.data.event.id].open.enabled, "it is open already"

    events.rows[christmas.id].open.invoke()

    assert app.controller.data.event.name == christmas.name
    assert list(app.people.rows) == NAMES
    assert app.status.cget("text") == app.t("gui.event_opened", name=christmas.name)


def test_an_event_is_renamed_from_its_row(app: SantaApp) -> None:
    """The list stays open with the new name, and so does the banner."""
    events = _events(app)
    dialog = events.rename_event(app.controller.event_summaries()[0])
    assert dialog.name.get() == "Navidad"
    dialog.name.set("Oficina")

    dialog.submit()

    assert app.controller.data.event.name == "Oficina"
    assert app.header._event == "Oficina"
    assert "Oficina" in _texts(events)


def test_removing_an_event_asks_first(app: SantaApp) -> None:
    """Nothing is deleted until the confirmation; then it is gone from the list too."""
    app.controller.create_event("Reyes")
    events = _events(app)

    dialog = events.remove_event(app.controller.event_summaries()[1])
    assert dialog is not None
    assert [e.name for e in app.controller.data.events] == ["Navidad", "Reyes"]

    dialog.confirm()

    assert [e.name for e in app.controller.data.events] == ["Navidad"]
    assert list(events.rows) == [app.controller.data.event.id]


def test_removing_an_event_names_the_files_it_leaves(
    ready: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They say who gave to whom: if they cannot be deleted, somebody has to know."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    with patch("smtplib.SMTP_SSL"):
        ready.controller.send()
    record = ready.controller.history_records()[0].path
    sent = ready.controller.data.event
    ready.controller.create_event("Reyes")
    ready.refresh()
    events = _events(ready)
    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path == record:
            raise PermissionError(13, "in use", str(path))
        unlink(path, missing_ok=missing_ok)

    events.rows[sent.id].remove.invoke()
    question = _question(ready)
    assert question is not None
    with patch.object(Path, "unlink", refuse):
        question.confirm()

    assert list(events.rows) == [ready.controller.data.event.id]
    assert ready.t("gui.event_files_left", name=sent.name, files=str(record)) in _messages(ready)


def test_an_event_has_shortcuts(app: SantaApp) -> None:
    """Del asks to remove it and a double click opens it."""
    christmas = app.controller.data.event
    app.controller.create_event("Reyes")
    events = _events(app)

    click(events.rows[christmas.id].remove.master)
    press(events, "Delete")
    question = _question(app)
    assert question is not None
    question.close()
    assert len(app.controller.data.events) == 2

    double_click(events.rows[christmas.id].rename.master)
    assert not events.winfo_exists()
    assert app.controller.data.event.name == christmas.name


def test_the_only_event_is_not_deleted(app: SantaApp) -> None:
    """With a single event the window explains instead of asking."""
    events = _events(app)

    assert events.remove_event(app.controller.event_summaries()[0]) is None

    assert app.t("errors.last_event") in _messages(app)
    assert len(app.controller.data.events) == 1


# -- settings ----------------------------------------------------------------


def _settings(app: SantaApp) -> SettingsDialog:
    dialog = app.open_settings()
    assert dialog is not None
    return dialog


def test_switching_to_english_rebuilds_the_window(app: SantaApp) -> None:
    """The language choice retitles everything, is saved and leaves the settings open."""
    app.show("gift")
    dialog = _settings(app)
    dialog.language.set("English")

    dialog.change_language()

    assert app.root.title() == "Secret Santa"
    assert app.controller.data.language == "en"
    assert app.view == "gift"
    assert not dialog.winfo_exists()
    assert app.settings is not None and app.settings.winfo_exists()
    assert app.settings.title() == app.t("gui.settings_title")


def test_another_language_keeps_the_account_being_written(app: SantaApp) -> None:
    """The window is made again, with what was in it."""
    dialog = _settings(app)
    dialog.address.set("half@")
    dialog.password.set("app-pass")
    dialog.show_password.set(True)
    dialog.language.set("English")

    dialog.change_language()

    again = app.settings
    assert again is not None and again is not dialog
    assert (again.address.get(), again.password.get()) == ("half@", "app-pass")
    assert again.password_entry.cget("show") == ""
    assert again.unsaved()
    assert not app.controller.has_credentials()


def test_leaving_the_account_unsaved_asks_first(ready: SantaApp) -> None:
    """Back to it, everything is as it was; discarding it keeps the one there was."""
    dialog = _settings(ready)
    dialog.password.set("another-password")

    dialog.close()

    question = _question(ready)
    assert question is not None
    assert question.title() == ready.t("gui.leave_account_title")
    question.close()
    assert dialog.winfo_exists()
    assert dialog.password.get() == "another-password"

    dialog.close()
    question = _question(ready)
    assert question is not None
    question.confirm()
    assert not dialog.winfo_exists()
    assert not _settings(ready).unsaved(), "the saved one is back"


def test_an_account_that_was_saved_does_not_ask(app: SantaApp) -> None:
    """Nor one that nobody touched, nor one written with spaces around."""
    dialog = _settings(app)
    dialog.close()
    assert not dialog.winfo_exists()

    dialog = _settings(app)
    dialog.address.set("  sender@gmail.com ")
    dialog.password.set(" app-password ")
    assert dialog.unsaved()
    assert dialog.save_account()
    dialog.close()

    assert not dialog.winfo_exists()
    assert app.controller.sender() == "sender@gmail.com"


def test_the_tutorial_and_the_way_out_ask_for_the_account_too(
    app: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """They also close the settings; once it is discarded they go on."""
    closed: list[bool] = []
    monkeypatch.setattr(app.root, "destroy", lambda: closed.append(True))
    dialog = _settings(app)
    dialog.address.set("sender@gmail.com")

    dialog.tutorial_button.invoke()
    question = _question(app)
    assert question is not None
    assert app.tour is None
    question.close()

    app.close()
    app.close()
    question = _question(app)
    assert question is not None, "asked once"
    assert not closed
    question.confirm()
    assert closed == [True]


def test_a_wrong_account_is_explained_in_the_settings(app: SantaApp) -> None:
    """Nothing is saved, and the window keeps what was written."""
    dialog = _settings(app)
    assert dialog.status.cget("text") == app.t("gui.sender_missing")
    dialog.address.set("not-an-email")
    dialog.password.set("app-password")

    assert not dialog.save_account()

    assert not app.controller.has_credentials()
    assert dialog.status.cget("text") not in ("", app.t("gui.sender_missing"))
    assert dialog.address.get() == "not-an-email"


@pytest.mark.parametrize(
    ("error", "key"),
    [(None, "gui.account_ok"), (smtplib.SMTPAuthenticationError(535, b"no"), "login_rejected")],
)
def test_checking_the_account_saves_it_and_sends_nothing(
    app: SantaApp, error: Exception | None, key: str
) -> None:
    """The answer comes back to the settings, where the question was asked."""
    dialog = _settings(app)
    dialog.address.set("sender@gmail.com")
    dialog.password.set("app-password")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        mock_smtp.return_value.__enter__.side_effect = error
        dialog.check_account()
        assert not dialog.save_button.enabled
        assert dialog.status.cget("text") == app.t("gui.checking")
        _finish_job(app)

    expected = app.t(key if error is None else f"errors.{key}")
    assert dialog.status.cget("text") == expected
    assert app.controller.sender() == "sender@gmail.com"
    assert dialog.save_button.enabled
    mock_smtp.return_value.__enter__.return_value.sendmail.assert_not_called()


def test_the_answer_reaches_the_footer_once_the_settings_are_closed(ready: SantaApp) -> None:
    """Checking takes a moment: closing the window meanwhile loses nothing."""
    dialog = _settings(ready)

    with patch("smtplib.SMTP_SSL"):
        dialog.check_account()
        dialog.close()
        _finish_job(ready)

    assert ready.status.cget("text") == ready.t("gui.account_ok")


def test_the_password_is_hidden_until_it_is_asked_for(ready: SantaApp) -> None:
    """Somebody may be looking over the organiser's shoulder."""
    dialog = _settings(ready)

    assert dialog.password_entry.cget("show") == "•"
    assert "app-password" not in _texts(dialog)


def test_the_tutorial_starts_from_the_settings(app: SantaApp) -> None:
    """It closes the settings, so what the tour explains can be seen."""
    dialog = _settings(app)

    dialog.tutorial_button.invoke()

    assert not dialog.winfo_exists()
    assert app.tour is not None and app.tour.active
    app.tour.finish()
