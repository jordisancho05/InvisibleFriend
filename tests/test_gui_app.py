"""Smoke tests for the Tk window itself.

They need a display: on a headless machine (the CI's Linux runners) Tk cannot
start and the whole module is skipped. Where it must start (the CI's Windows
runner, the release) REQUIRE_TK turns that skip into a failure. Dialogs are built
but never shown, and nothing here opens a network connection (every send is
patched at `smtplib.SMTP_SSL`).
"""

import contextlib
import os
import smtplib
import threading
import time
import tkinter as tk
from collections.abc import Iterator
from datetime import datetime
from unittest.mock import patch

import pytest

from invisible_friend.gui.app import VIEWS, SantaApp, window_size
from invisible_friend.gui.controller import GuiController
from invisible_friend.gui.dialogs import ThemedDialog
from invisible_friend.gui.tour import STEPS
from invisible_friend.paths import app_paths

PEOPLE = [
    ("Alice", "alice@example.com"),
    ("Bob", "bob@example.com"),
    ("Charlie", "charlie@example.com"),
]


@pytest.fixture(scope="module")
def shared_root() -> Iterator[tk.Tk]:
    """One hidden Tk root for the whole module, or a skip where Tk cannot start.

    Creating a second root in the same process fails now and then on Windows
    ("invalid command name tcl_findLibrary"), so the tests share one and the
    creation is retried before giving up.
    """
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
def root(shared_root: tk.Tk) -> Iterator[tk.Tk]:
    """The shared root, put back as fresh after each test: no widgets, no callbacks."""
    yield shared_root
    with contextlib.suppress(tk.TclError):
        for after_id in shared_root.tk.splitlist(shared_root.tk.call("after", "info")):
            shared_root.after_cancel(after_id)
        for child in list(shared_root.winfo_children()):
            child.destroy()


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


def test_every_section_opens(app: SantaApp) -> None:
    """Each sidebar entry builds its view without an error."""
    for view in VIEWS:
        app.show(view)
        app.root.update_idletasks()

        assert app.view == view
        assert app.nav[view].active


def test_switching_to_english_rebuilds_the_window(app: SantaApp) -> None:
    """The language choice retitles the window and is saved for next time."""
    app.show("settings")
    app.language.set("English")

    app.change_language()

    assert app.root.title() == "Secret Santa"
    assert app.controller.data.language == "en"


def test_the_person_window_adds_a_participant(app: SantaApp) -> None:
    """Fill the separate window, Save: the person is listed and the window closes."""
    dialog = app.add_person()
    dialog.name.set("Diana")
    dialog.email.set("diana@example.com")

    dialog.submit()

    assert "Diana" in [p.name for p in app.controller.data.participants]
    assert not dialog.winfo_exists()


def test_the_person_window_explains_a_mistake_and_stays_open(app: SantaApp) -> None:
    """A bad address is reported inside the window, which waits for a fix."""
    dialog = app.add_person()
    dialog.name.set("Diana")
    dialog.email.set("not-an-email")

    dialog.submit()

    assert dialog.winfo_exists()
    assert dialog.error.cget("text")


def test_the_restriction_window_adds_a_pair(app: SantaApp) -> None:
    """Pick two people in the separate window: the pair is saved."""
    dialog = app.add_restriction()
    assert dialog is not None
    dialog.first.set("Alice")
    dialog.second.set("Bob")

    dialog.submit()

    assert app.controller.data.restrictions == [["Alice", "Bob"]]


def test_the_tour_visits_every_section_and_is_remembered(root: tk.Tk, app: SantaApp) -> None:
    """Continue through every step; at the end the tour does not open by itself again."""
    (app_paths().config_dir / "window.json").unlink()
    app.start_tour()
    tour = app.tour
    assert tour is not None
    visited = []

    for _ in STEPS:
        visited.append(app.view)
        assert tour.active
        tour.next()

    assert set(visited) >= {
        "events", "people", "restrictions", "gift", "sender", "draw", "history"
    }  # fmt: skip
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


def test_the_history_lists_the_people_of_a_draw_without_their_receivers(app: SantaApp) -> None:
    """Name, address and status per person; the result stays behind its warning."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    with patch("smtplib.SMTP_SSL"):
        app.controller.send()

    app.show("history")

    rows = [app.recipient_tree.item(iid, "values") for iid in app.recipient_tree.get_children()]
    assert sorted(row[0] for row in rows) == ["Alice", "Bob", "Charlie"]
    assert all(len(row) == 3 for row in rows), "no receiver column"
    dialog = app.view_record()
    assert dialog is not None
    assert not dialog.revealed, "the result needs a second click to show"


def _finish_job(app: SantaApp) -> None:
    """Run the event loop until the worker thread's result has been shown."""
    deadline = time.monotonic() + 10
    while app.busy and time.monotonic() < deadline:
        app.root.update()
        time.sleep(0.01)
    assert not app.busy, "the background job never finished"


def test_the_test_email_goes_only_to_the_people_ticked(app: SantaApp) -> None:
    """Draw > 'Test email to...': tick Bob, confirm, and only Bob is written to."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    app.show("draw")
    dialog = app.pick_test_emails()
    assert dialog is not None
    assert [name for name, *_ in dialog.people] == ["Alice", "Bob", "Charlie"]
    assert dialog.chosen() == [], "nobody is ticked until the organiser does it"

    dialog.toggle(1)
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        dialog.confirm_button.invoke()
        _finish_job(app)

    connection = mock_smtp.return_value.__enter__.return_value
    assert [call.args[1] for call in connection.sendmail.call_args_list] == ["bob@example.com"]


def test_with_nobody_ticked_the_test_email_cannot_be_sent(app: SantaApp) -> None:
    """The button stays off until somebody is ticked, and goes off again without anybody."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    app.show("draw")
    dialog = app.pick_test_emails()
    assert dialog is not None

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        dialog.confirm_button.invoke()
        assert not app.busy
        dialog.tick_all(True)
        assert dialog.chosen() == ["Alice", "Bob", "Charlie"]
        assert dialog.confirm_button.enabled
        dialog.tick_all(False)
        dialog.confirm_button.invoke()

    assert not app.busy
    mock_smtp.assert_not_called()


def test_the_test_email_list_leaves_out_who_does_not_take_part(app: SantaApp) -> None:
    """Only this event's players are offered; with none, or no sender, it does not open."""
    assert app.pick_test_emails() is None, "no sender yet"
    app.controller.save_sender("sender@gmail.com", "app-password")
    app.controller.set_active("Bob", False)

    dialog = app.pick_test_emails()

    assert dialog is not None
    assert [name for name, *_ in dialog.people] == ["Alice", "Charlie"]


def test_the_header_snow_stops_when_the_window_closes(app: SantaApp) -> None:
    """No animation callback is left behind once the header is gone."""
    app.header.destroy()

    assert app.header._after_id is None


def test_the_person_window_can_leave_someone_out(app: SantaApp) -> None:
    """Untick 'Takes part' in the window: listed, but out of this event's draw."""
    dialog = app.add_person()
    dialog.name.set("Diana")
    dialog.email.set("diana@example.com")
    dialog.active.set(False)

    dialog.submit()

    assert [p.name for p in app.controller.data.event.players] == ["Alice", "Bob", "Charlie"]
    assert "Diana" in [p.name for p in app.controller.data.participants]


def test_the_takes_part_box_toggles_in_place(app: SantaApp) -> None:
    """The row and the count change without rebuilding the list."""
    app.show("people")
    tree = app.people_tree
    tree.selection_set("1")

    app.toggle_person()

    assert app.people_tree is tree, "the list was not rebuilt"
    assert tree.item("1", "values")[2] == app.t("gui.takes_part_no")
    assert app.people_count.cget("text") == app.t("gui.people_count", active=2, count=3)
    assert not app.controller.data.participants[1].active


def test_a_new_event_is_made_in_its_window_and_opened(app: SantaApp) -> None:
    """New event copying the open one: the sidebar and every section switch to it."""
    app.show("events")
    dialog = app.add_event()
    dialog.name.set("Reyes")
    assert dialog.source() == app.controller.data.event.id, "copies the open event by default"

    dialog.submit()

    assert app.controller.data.event.name == "Reyes"
    assert [p.name for p in app.controller.data.participants] == ["Alice", "Bob", "Charlie"]
    assert app.event_choice.get() == "Reyes"
    assert list(app.event_picker.cget("values")) == ["Navidad", "Reyes"]  # type: ignore[union-attr]


def test_a_new_event_can_start_empty(app: SantaApp) -> None:
    """'Start from scratch' copies nobody."""
    dialog = app.add_event()
    dialog.name.set("Amigos")
    dialog.start.set(dialog.choices[0][0])

    dialog.submit()

    assert app.controller.data.event.name == "Amigos"
    assert app.controller.data.participants == []


def test_the_sidebar_chooser_opens_another_event(app: SantaApp) -> None:
    """Pick an event at the top of the menu: the open view shows its people."""
    christmas = app.controller.data.event.name
    app.controller.create_event("Reyes")
    app.sync_event_picker()
    app.show("people")
    assert app.people_tree.get_children() == ()

    app.event_choice.set(christmas)
    app.pick_event()

    assert app.controller.data.event.name == christmas
    assert len(app.people_tree.get_children()) == len(PEOPLE)


def test_removing_an_event_asks_first(app: SantaApp) -> None:
    """Nothing is deleted until the confirmation; then it is gone from the chooser too."""
    app.controller.create_event("Reyes")
    app.show("events")
    app.event_tree.selection_set("1")

    dialog = app.remove_event()
    assert dialog is not None
    assert [e.name for e in app.controller.data.events] == ["Navidad", "Reyes"]

    dialog.confirm()

    assert [e.name for e in app.controller.data.events] == ["Navidad"]
    assert list(app.event_picker.cget("values")) == ["Navidad"]  # type: ignore[union-attr]


def test_the_only_event_is_not_offered_for_deletion(app: SantaApp) -> None:
    """With a single event the window explains instead of asking."""
    app.show("events")
    app.event_tree.selection_set("0")

    assert app.remove_event() is None
    assert len(app.controller.data.events) == 1


def _texts(widget: tk.Misc) -> list[str]:
    """Every text on screen under a widget."""
    found = [str(widget.cget("text"))] if isinstance(widget, tk.Label) else []
    for child in widget.winfo_children():
        found += _texts(child)
    return found


def test_the_draw_view_blocks_the_delivery_until_it_can_work(app: SantaApp) -> None:
    """No sender yet: the button is off and the step says what to complete."""
    app.show("draw")

    assert app.t("gui.sender_missing") in _texts(app.content)
    assert app.t("gui.step_send_blocked") in _texts(app.content)
    assert len(app.action_buttons) == 3, "sending is not one of the live buttons"


def test_sending_twice_warns_that_everyone_gets_somebody_else(app: SantaApp) -> None:
    """The mistake to prevent: a second draw on top of one that already went out."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    first = app.ask_send()
    assert first is not None
    assert first.title() == app.t("gui.confirm_send_title")
    first.close()

    with patch("smtplib.SMTP_SSL"):
        app.controller.send()
    app.show("draw")

    second = app.ask_send()
    assert second is not None
    assert second.title() == app.t("gui.confirm_again_title")
    assert app.t("gui.send_again") in _texts(app.content)
    assert app.t("gui.send_emails") not in _texts(app.content)


@pytest.mark.parametrize(
    ("error", "key"),
    [
        (OSError("getaddrinfo failed"), "errors.offline"),
        (smtplib.SMTPAuthenticationError(535, b"no"), "errors.login_rejected"),
    ],
)
def test_a_failed_connection_is_explained_in_plain_words(
    app: SantaApp, error: Exception, key: str
) -> None:
    """Not 'something went wrong: [Errno 11001]'. Nothing was sent, and it says so."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    app.show("draw")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        mock_smtp.return_value.__enter__.side_effect = error
        app.start_send()
        _finish_job(app)

    assert app.status is not None
    assert app.status.cget("text") == app.t(key)
    assert app.controller.history_records() == []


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


def test_participants_shows_how_the_test_email_went(app: SantaApp) -> None:
    """One column more: sent, failed or not tested yet."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    with patch("smtplib.SMTP_SSL"):
        app.controller.send_test_emails(names=["Bob"])

    app.show("people")

    column = [app.people_tree.item(iid, "values")[3] for iid in app.people_tree.get_children()]
    assert column[0] == column[2] == app.t("gui.check_none")
    assert column[1].startswith("✔")


def test_an_empty_list_says_what_to_do(app: SantaApp) -> None:
    """The hint is there only while the list is empty."""
    app.show("people")
    assert app.t("gui.people_empty") not in _texts(app.content)

    app.controller.create_event("Office")
    app.show("people")
    assert app.t("gui.people_empty") in _texts(app.content)
    app.show("restrictions")
    assert app.t("gui.restrictions_empty") in _texts(app.content)


def test_the_banner_names_the_open_event(app: SantaApp) -> None:
    """It used to say Christmas whatever the event was."""
    app.controller.create_event("Reyes")
    app.show("people")

    assert app.header._subtitle.startswith("Reyes")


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


def test_nothing_else_can_start_during_a_delivery(app: SantaApp) -> None:
    """A click on the open section used to rebuild it with its buttons alive again."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    app.show("draw")
    release = threading.Event()
    app.run_in_background("checked", release.wait)
    buttons, progress = app.action_buttons, app.progress

    app.nav["draw"]._command()
    app.run_in_background("checked", lambda: pytest.fail("a second job started"))

    assert app.action_buttons is buttons, "the view was not rebuilt"
    assert app.progress is progress
    assert not any(button.enabled for button in app.action_buttons)

    release.set()
    _finish_job(app)
    assert all(button.enabled for button in app.action_buttons)


def test_saving_somebody_elses_address_is_pointed_out(app: SantaApp) -> None:
    """Saved all the same, with a warning under the list instead of the usual tick."""
    app.show("people")
    dialog = app.add_person()
    dialog.name.set("Diana")
    dialog.email.set("alice@example.com")

    dialog.submit()

    assert app.status is not None
    expected = app.t("gui.saved_shared", name="Diana", others="Alice")
    assert app.status.cget("text") == expected
    assert len(app.controller.data.participants) == len(PEOPLE) + 1


def _texts(widget: tk.Misc) -> list[str]:
    """Every text shown under a widget."""
    own = [str(widget.cget("text"))] if "text" in widget.keys() else []  # noqa: SIM118 - Tk
    return own + [text for child in widget.winfo_children() for text in _texts(child)]


def test_the_earlier_draws_rule_has_its_switch(app: SantaApp) -> None:
    """Restrictions: untick it and it is saved, with a note that says it is off."""
    app.show("restrictions")
    assert app.avoid_past.get()
    assert app.t("gui.past_draws_none") in _texts(app.root)

    app.avoid_past.set(False)
    app.toggle_past_draws()

    assert not app.controller.data.event.avoid_past_draws
    assert not app.avoid_past.get()
    assert app.t("gui.past_draws_off") in _texts(app.root)


def test_a_draw_that_had_to_swap_somebody_says_so(
    root: tk.Tk, app: SantaApp, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three people, second year: the message after sending carries the warning."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    with patch("smtplib.SMTP_SSL"):
        GuiController(app_paths(), lambda: datetime(2026, 12, 1)).send()
        later = SantaApp(root, GuiController(app_paths(), lambda: datetime(2027, 12, 1)))
        shown: list[str] = []
        monkeypatch.setattr(later, "report", lambda text, ok=False: shown.append(text))
        later.finish("sent", later.controller.send())

    assert len(shown) == 1
    assert later.t("gui.sent_swapped") in shown[0]


def test_the_switch_is_never_pushed_out_of_a_low_window(app: SantaApp) -> None:
    """Packed before the list, so the list is what gives up its height."""
    app.show("restrictions")
    pairs = app.restriction_tree.master
    packed = pairs.master.pack_slaves()

    panel = next(w for w in packed if app.t("gui.avoid_past_draws") in _texts(w))

    assert panel.pack_info()["side"] == "bottom"
    assert packed.index(panel) < packed.index(pairs)
