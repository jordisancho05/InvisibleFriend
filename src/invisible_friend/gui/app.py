"""The Secret Santa window: a Christmas-night front end for `GuiController`.

Run it with ``invisible-friend-gui``, ``python -m invisible_friend.gui`` or
``python gui.py``. Every action goes through the controller; this module only
lays out widgets, turns clicks into controller calls and results into text.
Network work (checking the account, sending) runs on a worker thread that
reports back through a queue, so the window never freezes.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk

from invisible_friend.exceptions import (
    EmailError,
    InvisibleFriendError,
    LoginRejectedError,
    MailboxRefusedError,
    ServerUnreachableError,
    WishesUnreadableError,
)
from invisible_friend.gui.controller import (
    BatchResult,
    EventSummary,
    GuiController,
    InputError,
    SendResult,
    Step,
    ideas_problem,
    mask_email,
)
from invisible_friend.gui.dialogs import (
    ConfirmDialog,
    EventDialog,
    MessageDialog,
    PersonDialog,
    RecipientsDialog,
    RestrictionDialog,
    TextDialog,
    ThemedDialog,
)
from invisible_friend.gui.groups_dialog import GroupDialog
from invisible_friend.gui.paste_dialog import PasteDialog
from invisible_friend.gui.theme import PALETTE, SPACING, Fonts, apply_ttk_styles, ui_scale
from invisible_friend.gui.tour import GuidedTour
from invisible_friend.gui.widgets import (
    ChristmasHeader,
    FlatButton,
    NavItem,
    card,
    empty_hint,
    entry,
    label,
    table,
)
from invisible_friend.gui.widgets import gift_icon as make_gift_icon
from invisible_friend.gui.wish_view import WishView
from invisible_friend.history import DrawRecord
from invisible_friend.i18n import Catalog, available_languages
from invisible_friend.models import Group
from invisible_friend.paths import app_paths, migrate_legacy_files
from invisible_friend.people_list import PeopleList
from invisible_friend.services.secret_santa import Overlap
from invisible_friend.templates.email_template import EmailTemplate
from invisible_friend.utils.logger import configure_logging, get_logger

logger = get_logger(__name__)

APP_PASSWORDS_URL = "https://myaccount.google.com/apppasswords"
VIEWS = (
    "events", "people", "restrictions", "gift", "wishes", "sender", "draw", "history", "settings",
)  # fmt: skip
# The views that show and edit the open event (the others are shared by all events).
EVENT_VIEWS = frozenset({"people", "restrictions", "gift", "wishes", "draw", "history"})
ICONS = {
    "events": "✦",
    "people": "☃",
    "restrictions": "⛔",
    "gift": "★",
    "wishes": "♥",
    "sender": "✉",
    "draw": "⚄",
    "history": "⌛",
    "settings": "⚙",
}
WRAP = 640
# The mark of a step of the Draw view: (symbol, colour); None shows its number.
STEP_MARKS = {"done": ("✔", "green_text"), "todo": (None, "gold"), "missing": ("⚠", "red_text")}
POLL_MS = 100


class SantaApp:
    """The main window: header, sidebar and one view at a time."""

    def __init__(self, root: tk.Tk, controller: GuiController) -> None:
        self.root = root
        self.controller = controller
        self.fonts = Fonts(root)
        apply_ttk_styles(root, self.fonts)
        self.catalog = Catalog(controller.data.language)
        self.icon = make_gift_icon(root)
        root.iconphoto(True, self.icon)
        root.configure(bg=PALETTE["bg"])
        root.minsize(*window_size(root, 980, 640))
        root.protocol("WM_DELETE_WINDOW", self.close)

        self.view = "people"
        self.busy = False
        self.jobs: queue.Queue[tuple[str, object]] = queue.Queue()
        self.nav: dict[str, NavItem] = {}
        self.event_picker: ttk.Combobox | None = None
        self.event_rows: list[EventSummary] = []
        self.status: tk.Label | None = None
        self.progress: ttk.Progressbar | None = None
        self.progress_key = "gui.sending"
        self.action_buttons: list[FlatButton] = []
        self.tour: GuidedTour | None = None
        self.wait_notice: ThemedDialog | None = None
        self.records: list[DrawRecord] = []
        self.history_index = 0
        self.wishes = WishView(self)

        self.header = ChristmasHeader(root, self.fonts, "", "")
        self.header.pack(fill="x")
        self.body = tk.Frame(root, bg=PALETTE["bg"])
        self.body.pack(fill="both", expand=True)
        self.build()
        if controller.load_problem:
            error, backup = controller.load_problem
            self.message(self.t("errors.load_failed", error=error, backup=backup))
        elif controller.tutorial_pending():
            root.after(500, self.start_tour)

    def t(self, key: str, **values: object) -> str:
        return self.catalog.text(key, **values)

    # -- frame ---------------------------------------------------------------

    def build(self) -> None:
        """(Re)build the sidebar and the current view, e.g. after a language change."""
        for child in self.body.winfo_children():
            child.destroy()
        self.root.title(self.t("gui.app_title"))

        width = round(220 * ui_scale(self.root))
        sidebar = tk.Frame(self.body, bg=PALETTE["surface"], width=width)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        # The open event, on top of everything it scopes.
        picker = tk.Frame(sidebar, bg=PALETTE["surface"], padx=SPACING["md"])
        picker.pack(fill="x", pady=(SPACING["md"], SPACING["sm"]))
        label(
            picker, self.t("gui.sidebar_event"), self.fonts, "small", "text_muted", "surface"
        ).pack(fill="x")
        self.event_choice = tk.StringVar(picker)
        self.event_picker = ttk.Combobox(
            picker, textvariable=self.event_choice, state="readonly", width=18,
            style="Santa.TCombobox", font=self.fonts["body"],
        )  # fmt: skip
        self.event_picker.pack(fill="x", pady=(SPACING["xs"], 0))
        self.event_picker.bind("<<ComboboxSelected>>", lambda _event: self.pick_event())
        self.sync_event_picker()
        tk.Frame(sidebar, bg=PALETTE["border"], height=1).pack(
            fill="x", padx=SPACING["md"], pady=(SPACING["sm"], SPACING["sm"])
        )
        self.nav = {}
        for view in VIEWS:
            item = NavItem(
                sidebar, ICONS[view], self.t(f"gui.nav_{view}"), self.fonts, self._goto(view)
            )
            item.pack(fill="x")
            self.nav[view] = item

        self.content = tk.Frame(self.body, bg=PALETTE["bg"])
        self.content.pack(
            side="left", fill="both", expand=True, padx=SPACING["xl"], pady=SPACING["lg"]
        )
        self.show(self.view)

    def _goto(self, view: str) -> Callable[[], None]:
        return lambda: self.show(view)

    def show(self, view: str) -> None:
        """Switch to one of the VIEWS (ignored while an email job runs).

        The view on screen is not rebuilt either: its buttons would come back
        enabled, and a second delivery could start on top of the first.
        """
        if self.busy:
            return
        self.view = view
        self.refresh_header()
        for name, item in self.nav.items():
            item.set_active(name == view)
        for child in self.content.winfo_children():
            child.destroy()
        self.status = None
        self.progress = None
        self.action_buttons = []
        getattr(self, f"view_{view}")(self.content)

    def refresh(self) -> None:
        self.show(self.view)

    def refresh_header(self) -> None:
        """The banner names the open event and counts the days to its exchange."""
        days = self.controller.days_left()
        key = {0: "gui.header_today", 1: "gui.header_tomorrow"}.get(days, "gui.header_days")
        subtitle = self.t(key, event=self.controller.data.event.name, days=days)
        self.header.set_texts(self.t("gui.app_title"), subtitle)

    def close(self) -> None:
        """Close the window; while emails are going out, say why it has to wait."""
        if not self.busy:
            self.root.destroy()
        elif self.wait_notice is None or not self.wait_notice.winfo_exists():
            self.wait_notice = MessageDialog(
                self.root, self.fonts, self.catalog, self.t("errors.busy")
            )

    # -- shared pieces -------------------------------------------------------

    def heading(self, parent: tk.Misc, title_key: str, help_key: str) -> tk.Frame:
        """The view's title and help; a view of the open event also names the event.

        Returns the row of the title, for whatever else goes in it.
        """
        row = tk.Frame(parent, bg=PALETTE["bg"])
        row.pack(fill="x")
        label(row, self.t(title_key), self.fonts, "title", "gold").pack(side="left")
        if self.view in EVENT_VIEWS:
            chip = label(
                row, f"✦  {self.controller.data.event.name}", self.fonts, "section", "text",
                "surface_alt",
            )  # fmt: skip
            chip.configure(padx=SPACING["md"], pady=SPACING["xs"])
            chip.pack(side="right")
        label(parent, self.t(help_key), self.fonts, "body", "text_muted", wrap=WRAP).pack(
            fill="x", pady=(SPACING["xs"], SPACING["md"])
        )
        return row

    def toolbar(self, parent: tk.Misc) -> tk.Frame:
        bar = tk.Frame(parent, bg=PALETTE["bg"])
        bar.pack(fill="x", pady=(0, SPACING["sm"]))
        return bar

    def button(
        self, parent: tk.Misc, text: str, command: Callable[[], object], kind: str = "secondary"
    ) -> FlatButton:
        surface = "surface" if parent.cget("bg") == PALETTE["surface"] else "bg"
        return FlatButton(parent, text, command, self.fonts, kind, surface)

    def selected_index(self, tree: ttk.Treeview) -> int | None:
        selection = tree.selection()
        return int(selection[0]) if selection else None

    def say(self, text: str, ok: bool = True) -> None:
        """Show a one-line result under the current form."""
        if self.status is not None:
            self.status.configure(text=text, fg=PALETTE["green_text" if ok else "red_text"])

    def message(self, text: str, error: bool = True) -> None:
        MessageDialog(self.root, self.fonts, self.catalog, text, error)

    def explain(self, error: Exception) -> str:
        """The user's-language reason for a failure."""
        if isinstance(error, InputError):
            return self.t(error.key, **error.values)
        if isinstance(error, LoginRejectedError):
            return self.t("errors.login_rejected")
        if isinstance(error, ServerUnreachableError):
            return self.t("errors.offline")
        if isinstance(error, MailboxRefusedError):
            return self.t("wishes.error_mailbox")
        if isinstance(error, WishesUnreadableError):
            return self.t(ideas_problem(error))
        if isinstance(error, EmailError):
            return self.t("gui.send_failed", error=error)
        logger.exception("Unexpected error in the window", exc_info=error)
        return self.t("errors.unexpected", error=error)

    def attempt(self, action: Callable[[], object], saved: bool = True) -> bool:
        """Run an edit, refresh the view and report; False when it was rejected."""
        try:
            action()
        except Exception as e:  # noqa: BLE001 - every failure is shown, never swallowed
            self.message(self.explain(e))
            return False
        self.refresh()
        if saved:
            self.say(self.t("gui.saved"))
        return True

    # -- events --------------------------------------------------------------

    def sync_event_picker(self) -> None:
        """Show the events, and the open one, in the sidebar's chooser."""
        if self.event_picker is None:
            return
        self.event_picker.configure(values=[event.name for event in self.controller.data.events])
        self.event_choice.set(self.controller.data.event.name)

    def pick_event(self) -> None:
        """The sidebar's chooser changed: open that event."""
        by_name = {event.name: event.id for event in self.controller.data.events}
        chosen = by_name.get(self.event_choice.get())
        if self.busy or chosen is None or chosen == self.controller.data.active_event:
            self.sync_event_picker()
            return
        self.open_event(chosen)

    def open_event(self, event_id: str) -> None:
        """Make an event the open one: every section then shows and edits it."""
        opened = self.attempt(lambda: self.controller.switch_event(event_id), saved=False)
        self.sync_event_picker()
        if opened:
            self.say(self.t("gui.event_opened", name=self.controller.data.event.name))

    def view_events(self, parent: tk.Frame) -> None:
        self.heading(parent, "gui.events_title", "gui.events_help")
        self.event_rows = self.controller.event_summaries()
        bar = self.toolbar(parent)
        self.button(bar, f"+  {self.t('gui.new_event')}", self.add_event, "primary").pack(
            side="left"
        )
        for text, command in (
            (f"▶  {self.t('gui.open_event')}", self.open_selected_event),
            (f"✎  {self.t('gui.rename_event')}", self.rename_event),
            (f"✖  {self.t('gui.remove')}", self.remove_event),
        ):
            self.button(bar, text, command).pack(side="left", padx=(SPACING["sm"], 0))
        label(
            bar, self.t("gui.events_count", count=len(self.event_rows)), self.fonts, "section",
            "gold",
        ).pack(side="right")  # fmt: skip
        self.event_tree = table(
            parent,
            [
                ("current", "", 44),
                ("name", self.t("gui.col_event"), 220),
                ("people", self.t("gui.col_taking_part"), 120),
                ("date", self.t("gui.col_exchange"), 170),
                ("draws", self.t("gui.col_draws"), 150),
            ],
        )
        language = self.controller.data.language
        for index, row in enumerate(self.event_rows):
            values = (
                "▶" if row.current else "",
                row.name,
                self.t("gui.taking_part_of", active=row.taking_part, count=row.people),
                EmailTemplate.exchange_date(row.gift, language),
                row.draws,
            )
            self.event_tree.insert(
                "", "end", iid=str(index), values=values, tags=("odd" if index % 2 else "even",)
            )
            if row.current:
                self.event_tree.selection_set(str(index))
        self.event_tree.bind("<Double-1>", lambda _event: self.open_selected_event())
        self.event_tree.bind("<Delete>", lambda _event: self.remove_event())
        self.status = label(parent, "", self.fonts, "small", "green_text")
        self.status.pack(fill="x", pady=(SPACING["sm"], 0))

    def selected_event(self) -> EventSummary | None:
        index = self.selected_index(self.event_tree)
        return None if index is None else self.event_rows[index]

    def add_event(self) -> EventDialog:
        def submit(name: str, copy_from: str | None) -> None:
            event = self.controller.create_event(name, copy_from)
            self.sync_event_picker()
            self.refresh()
            self.say(self.t("gui.event_opened", name=event.name))

        current = self.controller.data.event
        return EventDialog(
            self.root, self.fonts, self.catalog, submit,
            sources=[(event.id, event.name) for event in self.controller.data.events],
            # Next year's edition usually has (almost) the same people: copy by default.
            default_source=current.id if current.participants else None,
        )  # fmt: skip

    def open_selected_event(self) -> None:
        row = self.selected_event()
        if row is None:
            self.message(self.t("gui.select_event_first"))
            return
        self.open_event(row.id)

    def rename_event(self) -> EventDialog | None:
        row = self.selected_event()
        if row is None:
            self.message(self.t("gui.select_event_first"))
            return None

        def submit(name: str, _copy_from: str | None) -> None:
            self.controller.rename_event(row.id, name)
            self.sync_event_picker()
            self.refresh()
            self.say(self.t("gui.saved"))

        return EventDialog(self.root, self.fonts, self.catalog, submit, name=row.name)

    def remove_event(self) -> ConfirmDialog | None:
        row = self.selected_event()
        if row is None:
            self.message(self.t("gui.select_event_first"))
            return None
        if len(self.event_rows) == 1:
            self.message(self.t("errors.last_event"))
            return None
        return ConfirmDialog(
            self.root, self.fonts, self.catalog, self.t("gui.confirm_title"),
            self.t("gui.confirm_remove_event", name=row.name, draws=row.draws),
            self.t("gui.yes_remove"), lambda: self.delete_event(row.id),
        )  # fmt: skip

    def delete_event(self, event_id: str) -> None:
        if self.attempt(lambda: self.controller.delete_event(event_id)):
            self.sync_event_picker()

    # -- participants --------------------------------------------------------

    def view_people(self, parent: tk.Frame) -> None:
        title = self.heading(parent, "gui.people_title", "gui.people_help")
        people = self.controller.data.participants
        bar = self.toolbar(parent)
        self.button(bar, f"+  {self.t('gui.add_person')}", self.add_person, "primary").pack(
            side="left"
        )
        for text, command in (
            (f"≡  {self.t('paste.button')}", self.paste_people),
            (f"✎  {self.t('gui.edit_person')}", self.edit_person),
            (f"☑  {self.t('gui.toggle_active')}", self.toggle_person),
            (f"✖  {self.t('gui.remove')}", self.remove_person),
        ):
            self.button(bar, text, command).pack(side="left", padx=(SPACING["sm"], 0))
        # Beside the title: the toolbar has no room left for it at the minimum size.
        self.people_count = label(title, "", self.fonts, "section", "gold")
        self.people_count.pack(side="left", padx=(SPACING["md"], 0))
        self._count_people()
        # Packed before the list, from the bottom up: in a low window the list gives
        # up its height, never the message below it.
        self.status = label(parent, "", self.fonts, "small", "green_text", wrap=WRAP)
        self.status.pack(side="bottom", fill="x", pady=(SPACING["sm"], 0))
        self.people_tree = table(
            parent,
            [
                ("name", self.t("gui.col_name"), 170),
                ("email", self.t("gui.col_email"), 250),
                ("active", self.t("gui.col_takes_part"), 90),
                ("check", self.t("gui.col_check"), 160),
            ],
        )
        if not people:
            empty_hint(self.people_tree, self.t("gui.people_empty"), self.fonts)
        for index in range(len(people)):
            self.people_tree.insert(
                "", "end", iid=str(index), values=self._person_row(index),
                tags=("odd" if index % 2 else "even",),
            )  # fmt: skip
        self.people_tree.bind("<Double-1>", self._people_double_click)
        self.people_tree.bind("<ButtonRelease-1>", self._people_click)
        self.people_tree.bind("<space>", lambda _event: self.toggle_person())
        self.people_tree.bind("<Delete>", lambda _event: self.remove_person())

    def _person_row(self, index: int) -> tuple[str, str, str, str]:
        person = self.controller.data.participants[index]
        taking_part = self.t("gui.takes_part_yes" if person.active else "gui.takes_part_no")
        return person.name, person.email, taking_part, self._check_text(person.email)

    def _check_text(self, address: str) -> str:
        """How the last test email to an address went, and when."""
        check = self.controller.address_checks().get(address)
        if check is None:
            return self.t("gui.check_none")
        key = "gui.check_ok" if check.delivered else "gui.check_failed"
        return self.t(key, day=check.when.day, month=check.when.month)

    def _count_people(self) -> None:
        event = self.controller.data.event
        self.people_count.configure(
            text=self.t(
                "gui.people_count", active=len(event.players), count=len(event.participants)
            )
        )

    def _on_takes_part_column(self, event: tk.Event[ttk.Treeview]) -> bool:
        return (
            self.people_tree.identify_region(event.x, event.y) == "cell"
            and self.people_tree.identify_column(event.x) == "#3"
        )

    def _people_click(self, event: tk.Event[ttk.Treeview]) -> None:
        """A click on the 'Takes part' box ticks or unticks it."""
        row = self.people_tree.identify_row(event.y)
        if row and self._on_takes_part_column(event):
            self.people_tree.selection_set(row)
            self.toggle_person()

    def _people_double_click(self, event: tk.Event[ttk.Treeview]) -> None:
        # On the box, the two clicks already toggled it twice: no editing on top.
        if not self._on_takes_part_column(event):
            self.edit_person()

    def toggle_person(self) -> None:
        """Put the selected person in this event's draw or leave them out, in place."""
        index = self.selected_index(self.people_tree)
        if index is None:
            self.message(self.t("gui.select_person_first"))
            return
        try:
            self.controller.toggle_active(self.controller.data.participants[index].name)
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.message(self.explain(e))
            return
        # Updated in place rather than rebuilt: the list keeps its scroll and selection.
        self.people_tree.item(str(index), values=self._person_row(index))
        self._count_people()
        self.say_person_saved(self.controller.data.participants[index].name)

    def say_person_saved(self, name: str) -> None:
        """Confirm the edit, and point out an address somebody else has too."""
        others = self.controller.shares_address_with(name)
        if others:
            self.say(self.t("gui.saved_shared", name=name, others=", ".join(others)), ok=False)
        else:
            self.say(self.t("gui.saved"))

    def add_person(self) -> PersonDialog:
        def submit(name: str, email: str, active: bool) -> None:
            person = self.controller.add_person(name, email, active)
            self.refresh()
            self.say_person_saved(person.name)

        return PersonDialog(self.root, self.fonts, self.catalog, submit)

    def paste_people(self) -> PasteDialog:
        """Add many at once; the window stays open while something needs correcting."""
        added: list[str] = []  # by every try made in the same window

        def submit(text: str) -> PeopleList:
            pasted = self.controller.add_people(text)
            if pasted.people:
                added.extend(person.name for person in pasted.people)
                self.refresh()
                self._say_people_added(added)
            return pasted

        return PasteDialog(self.root, self.fonts, self.catalog, submit)

    def _say_people_added(self, names: list[str]) -> None:
        """Confirm how many, and point out the addresses that several people have."""
        texts = [self.t("paste.added", count=len(names))]
        for group in self.controller.data.event.shared_addresses():
            if not set(group).isdisjoint(names):
                name, *others = group
                texts.append(self.t("gui.saved_shared", name=name, others=", ".join(others)))
        self.say("\n".join(texts), ok=len(texts) == 1)

    def edit_person(self) -> PersonDialog | None:
        index = self.selected_index(self.people_tree)
        if index is None:
            self.message(self.t("gui.select_person_first"))
            return None
        person = self.controller.data.participants[index]

        def submit(name: str, email: str, active: bool) -> None:
            edited = self.controller.update_person(person.name, name, email, active)
            self.refresh()
            self.say_person_saved(edited.name)

        return PersonDialog(
            self.root, self.fonts, self.catalog, submit, person.name, person.email, person.active
        )

    def remove_person(self) -> ConfirmDialog | None:
        index = self.selected_index(self.people_tree)
        if index is None:
            self.message(self.t("gui.select_person_first"))
            return None
        name = self.controller.data.participants[index].name
        return ConfirmDialog(
            self.root, self.fonts, self.catalog, self.t("gui.confirm_title"),
            self.t("gui.confirm_remove_person", name=name), self.t("gui.yes_remove"),
            lambda: self.attempt(lambda: self.controller.remove_person(name)),
        )  # fmt: skip

    # -- restrictions --------------------------------------------------------

    def view_restrictions(self, parent: tk.Frame) -> None:
        self.heading(parent, "gui.restrictions_title", "gui.restrictions_help")
        pairs = self.controller.data.restrictions
        groups = self.controller.data.event.groups
        bar = self.toolbar(parent)
        self.button(
            bar, f"+  {self.t('gui.add_restriction')}", self.add_restriction, "primary"
        ).pack(side="left")
        for text, command in (
            (f"+  {self.t('groups.add')}", self.add_group),
            (f"✎  {self.t('groups.edit')}", self.edit_group),
            (f"✖  {self.t('gui.remove')}", self.remove_restriction),
        ):
            self.button(bar, text, command).pack(side="left", padx=(SPACING["sm"], 0))
        if groups:  # in two lines: beside the four buttons there is no room for one
            text = self.t("groups.count", groups=len(groups), restrictions=len(pairs))
            count = label(bar, text, self.fonts, "small", "gold")
        else:
            text = self.t("gui.restrictions_count", count=len(pairs))
            count = label(bar, text, self.fonts, "section", "gold")
        count.pack(side="right")
        # Packed before the list, from the bottom up: in a low window the list
        # gives up its height, never the switch below it.
        self.status = label(parent, "", self.fonts, "small", "green_text", wrap=WRAP)
        self.status.pack(side="bottom", fill="x", pady=(SPACING["sm"], 0))
        self._past_draws_option(parent)
        self.restriction_tree = table(
            parent,
            [
                ("rule", self.t("groups.col_rule"), 170),
                ("people", self.t("groups.col_members"), 480),
            ],
        )
        if not pairs and not groups:
            empty_hint(self.restriction_tree, self.t("gui.restrictions_empty"), self.fonts)
        # The groups first, then the pairs, numbered in one go: see `selected_group`.
        rows = [
            (
                group.name,
                self.t(
                    "groups.row_members", count=len(group.members), names=", ".join(group.members)
                ),
            )
            for group in groups
        ] + [(self.t("gui.col_pair"), f"{first}   ↔   {second}") for first, second in pairs]
        for index, row in enumerate(rows):
            self.restriction_tree.insert(
                "", "end", iid=str(index), values=row, tags=("odd" if index % 2 else "even",)
            )
        self.restriction_tree.bind("<Delete>", lambda _event: self.remove_restriction())
        self.restriction_tree.bind("<Double-1>", lambda _event: self._rule_double_click())
        self._say_group_problem()

    def _past_draws_option(self, parent: tk.Frame) -> None:
        """The switch of the other rule about who can draw whom: not repeating earlier draws."""
        panel = card(parent)
        panel.pack(side="bottom", fill="x", pady=(SPACING["md"], 0))
        self.avoid_past = tk.BooleanVar(value=self.controller.data.event.avoid_past_draws)
        ttk.Checkbutton(
            panel, text=self.t("gui.avoid_past_draws"), variable=self.avoid_past,
            style="Santa.TCheckbutton", command=self.toggle_past_draws,
        ).pack(anchor="w")  # fmt: skip
        key, values = self.controller.past_draws_note()
        label(
            panel, self.t(key, **values), self.fonts, "small", "text_muted", "surface", wrap=WRAP
        ).pack(fill="x", pady=(SPACING["xs"], 0))

    def toggle_past_draws(self) -> None:
        avoid = self.avoid_past.get()
        self.attempt(lambda: self.controller.set_avoid_past_draws(avoid))

    def add_restriction(self) -> RestrictionDialog | None:
        names = [person.name for person in self.controller.data.participants]
        if len(names) < 2:
            self.message(self.t("errors.not_enough_people"))
            return None

        def submit(first: str, second: str) -> None:
            self.controller.add_restriction(first, second)
            self.refresh()
            self.say(self.t("gui.saved"))

        return RestrictionDialog(self.root, self.fonts, self.catalog, names, submit)

    def remove_restriction(self) -> ConfirmDialog | None:
        """Remove the selected row: a pair at once, a group (more work to redo) after asking."""
        index = self.selected_index(self.restriction_tree)
        if index is None:
            self.message(self.t("gui.select_restriction_first"))
            return None
        group = self.selected_group()
        if group is not None:
            return self.ask_remove_group(group)
        pairs = self.controller.data.restrictions
        first, second = pairs[index - len(self.controller.data.event.groups)]
        if self.attempt(lambda: self.controller.remove_restriction(first, second)):
            self._say_group_problem()
        return None

    # -- groups --------------------------------------------------------------

    def selected_group(self) -> Group | None:
        """The group selected in the list, whose first rows are the groups."""
        index = self.selected_index(self.restriction_tree)
        groups = self.controller.data.event.groups
        return groups[index] if index is not None and index < len(groups) else None

    def _rule_double_click(self) -> None:
        if self.selected_group() is not None:
            self.edit_group()

    def _say_group_problem(self) -> None:
        """Warn, as soon as it happens, that a group leaves no possible draw."""
        problem = self.controller.group_problem()
        if problem is not None:
            self.say(self.t(problem.key, **problem.values), ok=False)

    def _group_dialog(
        self, submit: Callable[[str, list[str]], object], group: Group | None = None
    ) -> GroupDialog:
        def save(name: str, members: list[str]) -> None:
            submit(name, members)
            self.refresh()
            self.say(self.t("gui.saved"))
            self._say_group_problem()

        people = [person.name for person in self.controller.data.participants]
        return GroupDialog(self.root, self.fonts, self.catalog, people, save, group)

    def add_group(self) -> GroupDialog | None:
        if len(self.controller.data.participants) < 2:
            self.message(self.t("errors.not_enough_people"))
            return None
        return self._group_dialog(self.controller.add_group)

    def edit_group(self) -> GroupDialog | None:
        group = self.selected_group()
        if group is None:
            self.message(self.t("groups.select_first"))
            return None
        old_name = group.name
        return self._group_dialog(
            lambda name, members: self.controller.update_group(old_name, name, members), group
        )

    def ask_remove_group(self, group: Group) -> ConfirmDialog:
        name = group.name

        def remove() -> None:
            if self.attempt(lambda: self.controller.remove_group(name)):
                self._say_group_problem()

        return ConfirmDialog(
            self.root, self.fonts, self.catalog, self.t("gui.confirm_title"),
            self.t("groups.confirm_remove", name=name), self.t("gui.yes_remove"), remove,
        )  # fmt: skip

    # -- gift ----------------------------------------------------------------

    def view_gift(self, parent: tk.Frame) -> None:
        self.heading(parent, "gui.gift_title", "gui.gift_help")
        gift = self.controller.data.gift
        months = [self.t(f"months.{number}") for number in range(1, 13)]
        form = card(parent)
        form.pack(fill="x")
        self.gift_day = tk.StringVar(form, value=str(gift.exchange_day))
        self.gift_month = tk.StringVar(form, value=months[gift.exchange_month - 1])
        self.gift_min = tk.StringVar(form, value=str(gift.min_budget))
        self.gift_max = tk.StringVar(
            form, value="" if gift.max_budget is None else str(gift.max_budget)
        )
        self.gift_no_max = tk.BooleanVar(form, value=gift.max_budget is None)

        def spinbox(variable: tk.StringVar, top: int) -> ttk.Spinbox:
            return ttk.Spinbox(
                form, from_=1, to=top, textvariable=variable, width=8,
                style="Santa.TSpinbox", font=self.fonts["body"],
            )  # fmt: skip

        rows: list[tuple[str, tk.Widget]] = [
            ("gui.field_day", spinbox(self.gift_day, 31)),
            (
                "gui.field_month",
                ttk.Combobox(
                    form,
                    textvariable=self.gift_month,
                    values=months,
                    state="readonly",
                    width=16,
                    style="Santa.TCombobox",
                    font=self.fonts["body"],
                ),  # fmt: skip
            ),
            ("gui.field_min", spinbox(self.gift_min, 100000)),
        ]
        self.gift_max_box = spinbox(self.gift_max, 100000)
        rows.append(("gui.field_max", self.gift_max_box))
        for row, (key, widget) in enumerate(rows):
            label(form, self.t(key), self.fonts, "section", "text", "surface").grid(
                row=row, column=0, sticky="w", pady=SPACING["xs"], padx=(0, SPACING["lg"])
            )
            widget.grid(row=row, column=1, sticky="w", pady=SPACING["xs"])
        ttk.Checkbutton(
            form, text=self.t("gui.no_max"), variable=self.gift_no_max,
            style="Santa.TCheckbutton", command=self._sync_max_box,
        ).grid(row=len(rows) - 1, column=2, sticky="w", padx=(SPACING["md"], 0))  # fmt: skip
        self._sync_max_box()

        preview = card(parent)
        preview.pack(fill="x", pady=(SPACING["md"], 0))
        label(preview, self.t("gui.gift_preview"), self.fonts, "section", "gold", "surface").pack(
            fill="x"
        )
        self.gift_preview = label(preview, "", self.fonts, "body", "text", "surface", WRAP)
        self.gift_preview.pack(fill="x", pady=(SPACING["xs"], 0))
        self._refresh_gift_preview()

        bar = self.toolbar(parent)
        bar.pack_configure(pady=(SPACING["md"], 0))
        self.button(bar, self.t("gui.save"), self.save_gift, "success").pack(side="left")
        self.status = label(bar, "", self.fonts, "small", "green_text")
        self.status.pack(side="left", padx=SPACING["md"])

    def _sync_max_box(self) -> None:
        self.gift_max_box.configure(state="disabled" if self.gift_no_max.get() else "normal")

    def _gift_month_number(self) -> int:
        months = [self.t(f"months.{number}") for number in range(1, 13)]
        return months.index(self.gift_month.get()) + 1

    def _refresh_gift_preview(self) -> None:
        gift = self.controller.data.gift
        language = self.controller.data.language
        date = EmailTemplate.exchange_date(gift, language)
        lines = (
            Catalog(language).text("email.exchange", date=date),
            EmailTemplate.budget(gift, language),
        )
        self.gift_preview.configure(text="\n".join(f"•  {line}" for line in lines))

    def save_gift(self) -> None:
        maximum = None if self.gift_no_max.get() else self.gift_max.get()
        try:
            self.controller.set_gift(
                self.gift_day.get(), self._gift_month_number(), self.gift_min.get(), maximum
            )
        except InputError as e:
            self.say(self.t(e.key, **e.values), ok=False)
            return
        self._refresh_gift_preview()
        self.refresh_header()  # the days left may have changed
        self.say(self.t("gui.saved"))

    # -- sender --------------------------------------------------------------

    def view_sender(self, parent: tk.Frame) -> None:
        self.heading(parent, "gui.sender_title", "gui.sender_help")
        form = card(parent)
        form.pack(fill="x")
        self.sender_address = tk.StringVar(form, value=self.controller.sender() or "")
        self.sender_password = tk.StringVar(form, value=os.environ.get("PASSWORD", ""))
        self.show_password = tk.BooleanVar(form, value=False)

        label(form, self.t("gui.field_sender"), self.fonts, "section", "text", "surface").grid(
            row=0, column=0, sticky="w", pady=SPACING["xs"], padx=(0, SPACING["lg"])
        )
        entry(form, self.sender_address, self.fonts).grid(row=0, column=1, sticky="we")
        label(form, self.t("gui.field_password"), self.fonts, "section", "text", "surface").grid(
            row=1, column=0, sticky="w", pady=SPACING["xs"], padx=(0, SPACING["lg"])
        )
        self.password_entry = entry(form, self.sender_password, self.fonts, show="•")
        self.password_entry.grid(row=1, column=1, sticky="we", pady=SPACING["xs"])
        ttk.Checkbutton(
            form, text=self.t("gui.show_password"), variable=self.show_password,
            style="Santa.TCheckbutton",
            command=lambda: self.password_entry.configure(
                show="" if self.show_password.get() else "•"
            ),
        ).grid(row=1, column=2, sticky="w", padx=(SPACING["md"], 0))  # fmt: skip
        form.columnconfigure(1, weight=1, minsize=320)

        link = label(form, self.t("gui.app_password_link"), self.fonts, "small", "gold", "surface")
        link.configure(cursor="hand2", font=self.fonts["small"])
        link.grid(row=2, column=1, sticky="w", pady=(SPACING["sm"], 0))
        link.bind("<Button-1>", lambda _event: webbrowser.open(APP_PASSWORDS_URL))

        sender = self.controller.sender()
        state = (
            self.t("gui.sender_configured", sender=mask_email(sender))
            if sender and self.controller.has_credentials()
            else self.t("gui.sender_missing")
        )
        label(parent, state, self.fonts, "body", "text_muted").pack(
            fill="x", pady=(SPACING["md"], 0)
        )

        bar = self.toolbar(parent)
        bar.pack_configure(pady=(SPACING["md"], 0))
        self.button(bar, self.t("gui.save"), self.save_sender, "success").pack(side="left")
        check = self.button(bar, self.t("gui.check_account"), self.check_account)
        check.pack(side="left", padx=(SPACING["sm"], 0))
        self.action_buttons = [check]
        self.status = label(parent, "", self.fonts, "body", "green_text", wrap=WRAP)
        self.status.pack(fill="x", pady=(SPACING["sm"], 0))

    def save_sender(self) -> None:
        try:
            self.controller.save_sender(self.sender_address.get(), self.sender_password.get())
        except InputError as e:
            self.say(self.t(e.key, **e.values), ok=False)
            return
        self.refresh()
        self.say(self.t("gui.sender_saved"))

    def check_account(self) -> None:
        self.say(self.t("gui.checking"))
        self.run_in_background("checked", self.controller.check_account)

    # -- draw ----------------------------------------------------------------

    def view_draw(self, parent: tk.Frame) -> None:
        """The way to the real delivery, step by step, each saying what it still needs."""
        self.heading(parent, "gui.draw_title", "gui.draw_help")
        data = self.controller.data
        details = self.t(
            "gui.draw_details",
            date=EmailTemplate.exchange_date(data.gift, data.language),
            budget=EmailTemplate.budget(data.gift, data.language),
            language=available_languages()[data.language],
        )
        label(parent, details, self.fonts, "small", "text_muted").pack(
            fill="x", pady=(0, SPACING["sm"])
        )
        steps = card(parent)
        steps.configure(pady=SPACING["xs"])
        steps.pack(fill="x")
        self.steps = self.controller.draw_steps()
        for number, step in enumerate(self.steps, 1):
            if number > 1:
                tk.Frame(steps, bg=PALETTE["border"], height=1).pack(fill="x")
            self._show_step(steps, number, step)

        self.progress = ttk.Progressbar(
            parent, style="Santa.Horizontal.TProgressbar", mode="determinate", length=420
        )
        self.status = label(parent, "", self.fonts, "body", "green_text", wrap=WRAP)
        self.status.pack(fill="x", pady=(SPACING["sm"], 0))

    def _show_step(self, parent: tk.Frame, number: int, step: Step) -> None:
        """One row: its mark, what it is and how it stands, and its buttons."""
        row = tk.Frame(parent, bg=PALETTE["surface"])
        row.pack(fill="x")
        row.columnconfigure(1, weight=1)
        symbol, colour = STEP_MARKS[step.state]
        mark = label(row, symbol or str(number), self.fonts, "title", colour, "surface")
        mark.configure(width=2, anchor="center")
        mark.grid(row=0, column=0, padx=(0, SPACING["md"]))

        words = tk.Frame(row, bg=PALETTE["surface"])
        # With the optional step of the ideas, six rows have to fit in a small window.
        words.grid(
            row=0, column=1, sticky="we", pady=SPACING["xs" if len(self.steps) > 5 else "sm"]
        )
        label(words, self.t(f"gui.step_{step.id}"), self.fonts, "section", "text", "surface").pack(
            fill="x"
        )
        state = label(
            words, self.t(step.key, **step.values), self.fonts, "small",
            "red_text" if step.state == "missing" else "text_muted", "surface", wrap=240,
        )  # fmt: skip
        state.pack(fill="x")
        # The text takes whatever width the buttons leave.
        words.bind("<Configure>", lambda event: state.configure(wraplength=event.width))

        buttons = tk.Frame(row, bg=PALETTE["surface"])
        buttons.grid(row=0, column=2, sticky="e", padx=(SPACING["md"], 0))
        self._step_buttons(buttons, step)

    def _step_buttons(self, holder: tk.Frame, step: Step) -> None:
        def add(key: str, command: Callable[[], object], kind: str = "secondary") -> FlatButton:
            button = self.button(holder, self.t(key), command, kind)
            button.pack(side="left", padx=(SPACING["sm"], 0))
            return button

        if step.id in ("people", "sender"):
            missing = step.state == "missing"
            view = "restrictions" if step.key == "groups.too_big" else step.id
            add(
                "gui.step_complete" if missing else "gui.step_change", self._goto(view),
                "gold" if missing else "secondary",
            )  # fmt: skip
        elif step.id == "test_draw":
            self.action_buttons.append(add("gui.test_draw", self.test_draw, "success"))
            for key, command in (
                ("gui.show_result", self.show_test_result),
                ("gui.show_email", self.show_email_preview),
            ):
                add(key, command).set_enabled(self.controller.test_draw is not None)
        elif step.id == "test_email":
            self.action_buttons += [
                add("gui.test_email_all", self.ask_test_emails, "gold"),
                add("gui.test_email_some", self.pick_test_emails),
            ]
        elif step.id == "wishes":
            kind = "gold" if step.state == "missing" else "secondary"
            add("gui.nav_wishes", self._goto("wishes"), kind)
        else:
            self._send_buttons(add, step)

    def _send_buttons(self, add: Callable[..., FlatButton], step: Step) -> None:
        """The real delivery. Once it is done, sending again is no longer the obvious button."""
        if self.controller.current_draw() is None:
            send = add("gui.send_emails", self.ask_send, "primary")
        else:
            add(
                "gui.nav_history",
                self._goto("history"),
                "gold" if step.state == "missing" else "secondary",
            )
            send = add("gui.send_again", self.ask_send)
        if self.controller.ready_to_email():
            self.action_buttons.append(send)
        else:
            send.set_enabled(False)

    def test_draw(self) -> None:
        try:
            self.controller.run_test_draw()
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.message(self.explain(e))
            return
        self.refresh()
        self.say(self.t("gui.test_ready"))

    def show_test_result(self) -> TextDialog | None:
        if not self.controller.test_draw:
            self.message(self.t("errors.no_test_draw"))
            return None
        return self.reveal_draw(self.controller.test_draw)

    def reveal_draw(self, draw: dict[str, str]) -> TextDialog:
        text = "\n".join(f"{giver}   →   {receiver}" for giver, receiver in draw.items())
        return TextDialog(
            self.root, self.fonts, self.catalog, self.t("gui.result_title"), text,
            warning=self.t("gui.result_warning"),
        )  # fmt: skip

    def show_email_preview(self) -> TextDialog | None:
        try:
            subject, body = self.controller.preview_email()
        except InvisibleFriendError as e:
            self.message(self.explain(e))
            return None
        return TextDialog(
            self.root, self.fonts, self.catalog, self.t("gui.email_preview_title"), body,
            heading=self.t("gui.email_preview_subject", subject=subject),
        )  # fmt: skip

    # -- ideas ---------------------------------------------------------------

    def view_wishes(self, parent: tk.Frame) -> None:
        self.wishes.build(parent)

    # -- the real delivery ---------------------------------------------------

    def ask_send(self) -> ConfirmDialog | None:
        event = self.controller.data.event
        if not self.controller.has_credentials():
            self.message(self.t("errors.no_sender"))
            return None
        if len(event.players) < 2:
            self.message(self.t("errors.not_enough_people"))
            return None
        problem = self.controller.group_problem()
        if problem is not None:
            self.message(self.explain(problem))
            return None
        sent = self.controller.current_draw()
        if sent is not None:
            # A second draw contradicts the first: everybody would get another person.
            return ConfirmDialog(
                self.root, self.fonts, self.catalog, self.t("gui.confirm_again_title"),
                self.t(
                    "gui.confirm_again",
                    event=event.name,
                    day=sent.created.day,
                    month=sent.created.month,
                ),
                self.t("gui.yes_again"), self.start_send,
            )  # fmt: skip
        if self.wishes.desk.to_read():
            self.wishes.read_before_send()  # it asks to confirm afterwards
            return None
        return self.confirm_send()

    def confirm_send(self, note: str = "") -> ConfirmDialog:
        """The last question before the real delivery; `note` is added to it."""
        event = self.controller.data.event
        message = self.t(
            "gui.confirm_send",
            event=event.name,
            count=len(event.players),
            sender=mask_email(self.controller.sender() or ""),
        )
        return ConfirmDialog(
            self.root, self.fonts, self.catalog, self.t("gui.confirm_send_title"),
            f"{message}\n\n{note}" if note else message,
            self.t("gui.yes_send"), self.start_send,
        )  # fmt: skip

    def start_progress(self, key: str, total: int) -> Callable[[int, int], None]:
        """Show the progress bar for a batch; the returned callback feeds it from the worker."""
        self.progress_key = key
        if self.progress is not None and self.status is not None:
            self.progress.configure(maximum=total, value=0)
            self.progress.pack(fill="x", pady=(SPACING["md"], 0), before=self.status)
        self.say(self.t(key, done=0, total=total))
        return lambda done, of: self.jobs.put(("progress", (done, of)))

    def start_send(self) -> None:
        report = self.start_progress("gui.sending", len(self.controller.data.event.players))

        def deliver() -> SendResult:
            return self.controller.send(report)

        self.run_in_background("sent", deliver)

    def _can_test_emails(self) -> bool:
        """Whether a test email has a sender and somebody to reach; says so when not."""
        if not self.controller.has_credentials():
            self.message(self.t("errors.no_sender"))
            return False
        if not self.controller.data.event.players:
            self.message(self.t("errors.no_participants"))
            return False
        return True

    def ask_test_emails(self) -> ConfirmDialog | None:
        """The test email to everyone taking part, after a confirmation."""
        if not self._can_test_emails():
            return None
        event = self.controller.data.event
        return ConfirmDialog(
            self.root, self.fonts, self.catalog, self.t("gui.confirm_test_title"),
            self.t(
                "gui.confirm_test",
                event=event.name,
                count=len(event.players),
                sender=mask_email(self.controller.sender() or ""),
            ),
            self.t("gui.yes_test"), self.start_test_emails,
        )  # fmt: skip

    def pick_test_emails(self) -> RecipientsDialog | None:
        """The test email to some people only: the window to tick them is the confirmation."""
        if not self._can_test_emails():
            return None
        event = self.controller.data.event
        return RecipientsDialog(
            self.root, self.fonts, self.catalog, self.t("gui.pick_test_title"),
            self.t(
                "gui.pick_test",
                event=event.name,
                sender=mask_email(self.controller.sender() or ""),
            ),
            [
                (person.name, person.email, self._check_text(person.email))
                for person in event.players
            ],
            self.t("gui.yes_test"), self.start_test_emails,
        )  # fmt: skip

    def start_test_emails(self, names: list[str] | None = None) -> None:
        """Send the test email to those people, or to everyone taking part."""
        total = len(self.controller.data.event.players) if names is None else len(names)
        report = self.start_progress("gui.sending_test", total)
        self.run_in_background("tested", lambda: self.controller.send_test_emails(report, names))

    # -- history -------------------------------------------------------------

    def view_history(self, parent: tk.Frame) -> None:
        self.heading(parent, "gui.history_title", "gui.history_help")
        self.records = self.controller.history_records()
        if not self.records:
            label(parent, self.t("gui.history_empty"), self.fonts, "body", "text_muted").pack(
                fill="x", pady=(SPACING["sm"], 0)
            )
            return

        bar = self.toolbar(parent)
        self.button(bar, self.t("gui.show_result"), self.view_record, "gold").pack(side="left")
        one = self.button(bar, f"✉  {self.t('gui.resend_one')}", self.ask_resend_one)
        one.pack(side="left", padx=(SPACING["sm"], 0))
        everyone = self.button(
            bar, f"✉  {self.t('gui.resend_all')}", self.ask_resend_all, "primary"
        )
        everyone.pack(side="left", padx=(SPACING["sm"], 0))
        self.action_buttons = [one, everyone]

        self.history_tree = table(
            parent,
            [
                ("date", self.t("gui.col_date"), 220),
                ("people", self.t("gui.col_people"), 120),
                ("sent", self.t("gui.col_sent"), 100),
                ("failed", self.t("gui.col_failed"), 100),
            ],
            height=4,
            expand=False,
        )
        for index, record in enumerate(self.records):
            created = record.created
            when = self.t(
                "gui.date_time", day=created.day, month=created.month, year=created.year,
                hour=created.hour, minute=created.minute, second=created.second,
            )  # fmt: skip
            self.history_tree.insert(
                "", "end", iid=str(index),
                values=(when, len(record.assignments), record.sent, record.failed),
                tags=("odd" if index % 2 else "even",),
            )  # fmt: skip

        label(parent, self.t("gui.history_people"), self.fonts, "section", "gold").pack(
            fill="x", pady=(SPACING["md"], SPACING["xs"])
        )
        self.recipient_tree = table(
            parent,
            [
                ("name", self.t("gui.col_name"), 220),
                ("email", self.t("gui.col_email"), 300),
                ("status", self.t("gui.col_status"), 140),
            ],
            height=6,
        )
        self.progress = ttk.Progressbar(
            parent, style="Santa.Horizontal.TProgressbar", mode="determinate", length=420
        )
        self.status = label(parent, "", self.fonts, "body", "green_text", wrap=WRAP)
        self.status.pack(fill="x", pady=(SPACING["sm"], 0))

        self.history_tree.bind("<<TreeviewSelect>>", lambda _event: self.show_recipients())
        self.history_tree.bind("<Double-1>", lambda _event: self.view_record())
        self.history_index = min(self.history_index, len(self.records) - 1)
        self.history_tree.selection_set(str(self.history_index))
        self.show_recipients()

    def selected_record(self) -> DrawRecord | None:
        index = self.selected_index(self.history_tree) if self.records else None
        return None if index is None else self.records[index]

    def show_recipients(self) -> None:
        """List the selected draw's people: their address and how their email went."""
        index = self.selected_index(self.history_tree)
        if index is None:
            return
        self.history_index = index
        status_text = {
            "sent": self.t("gui.status_sent"),
            "failed": self.t("gui.status_failed"),
            "unknown": self.t("gui.status_unknown"),
        }
        self.recipient_tree.delete(*self.recipient_tree.get_children())
        for row, person in enumerate(self.controller.recipients(self.records[index])):
            values = (person.name, person.email, status_text[person.status])
            self.recipient_tree.insert(
                "", "end", iid=str(row), values=values, tags=("odd" if row % 2 else "even",)
            )

    def view_record(self) -> TextDialog | None:
        record = self.selected_record()
        if record is None:
            self.message(self.t("gui.select_draw_first"))
            return None
        return self.reveal_draw(record.assignments)

    def ask_resend_one(self) -> ConfirmDialog | None:
        record = self.selected_record()
        row = self.selected_index(self.recipient_tree) if record is not None else None
        if record is None or row is None:
            self.message(self.t("gui.select_person_first"))
            return None
        person = self.controller.recipients(record)[row]
        return ConfirmDialog(
            self.root, self.fonts, self.catalog, self.t("gui.confirm_resend_one_title"),
            self.t("gui.confirm_resend_one", name=person.name, email=person.email or "-"),
            self.t("gui.yes_resend"), lambda: self.start_resend(record, [person.name]),
        )  # fmt: skip

    def ask_resend_all(self) -> ConfirmDialog | None:
        record = self.selected_record()
        if record is None:
            self.message(self.t("gui.select_draw_first"))
            return None
        return ConfirmDialog(
            self.root, self.fonts, self.catalog, self.t("gui.confirm_resend_all_title"),
            self.t("gui.confirm_resend_all", count=len(record.assignments)),
            self.t("gui.yes_resend"), lambda: self.start_resend(record, None),
        )  # fmt: skip

    def start_resend(self, record: DrawRecord, names: list[str] | None) -> None:
        total = len(record.assignments) if names is None else len(names)
        report = self.start_progress("gui.resending", total)
        self.run_in_background("resent", lambda: self.controller.resend(record, names, report))

    # -- settings ------------------------------------------------------------

    def view_settings(self, parent: tk.Frame) -> None:
        self.heading(parent, "gui.settings_title", "gui.folders")
        languages = available_languages()
        form = card(parent)
        form.pack(fill="x")
        label(form, self.t("gui.field_language"), self.fonts, "section", "text", "surface").pack(
            side="left", padx=(0, SPACING["lg"])
        )
        self.language = tk.StringVar(form, value=languages[self.controller.data.language])
        chooser = ttk.Combobox(
            form, textvariable=self.language, values=list(languages.values()),
            state="readonly", width=16, style="Santa.TCombobox", font=self.fonts["body"],
        )  # fmt: skip
        chooser.pack(side="left")
        chooser.bind("<<ComboboxSelected>>", lambda _event: self.change_language())

        folders = card(parent)
        folders.pack(fill="x", pady=(SPACING["md"], 0))
        paths = self.controller.paths
        for row, (key, folder) in enumerate(
            (
                ("gui.folder_config", paths.config_dir),
                ("gui.folder_data", paths.data_dir),
                ("gui.folder_logs", paths.log_dir),
            )
        ):
            label(folders, self.t(key), self.fonts, "section", "gold", "surface").grid(
                row=row * 2, column=0, columnspan=2, sticky="w", pady=(SPACING["sm"], 0)
            )
            label(folders, str(folder), self.fonts, "small", "text_muted", "surface").grid(
                row=row * 2 + 1, column=0, sticky="w"
            )
            self.button(folders, self.t("gui.open_folder"), self._opener(folder)).grid(
                row=row * 2 + 1, column=1, sticky="e", padx=(SPACING["md"], 0)
            )
        folders.columnconfigure(0, weight=1)

        bar = self.toolbar(parent)
        bar.pack_configure(pady=(SPACING["md"], 0))
        self.button(bar, f"★  {self.t('gui.show_tutorial')}", self.start_tour, "gold").pack(
            side="left"
        )

    def start_tour(self) -> None:
        """Open the guided tour (by itself on the first start, or from Settings)."""
        if self.busy or self.tour is not None:
            return
        self.tour = GuidedTour(self)
        self.tour.start()

    def change_language(self) -> None:
        names = {name: code for code, name in available_languages().items()}
        code = names[self.language.get()]
        if code == self.controller.data.language:
            return
        try:
            self.controller.set_language(code)
        except InputError as e:
            self.message(self.explain(e))
            return
        self.catalog = Catalog(code)
        self.build()
        if self.tour is not None:
            self.tour.refresh()

    def _opener(self, folder: Path) -> Callable[[], None]:
        return lambda: open_folder(folder)

    # -- background work -----------------------------------------------------

    def set_busy(self, busy: bool) -> None:
        """While emails go out (or the account is checked) nothing else can start."""
        self.busy = busy
        if not busy and self.wait_notice is not None:
            if self.wait_notice.winfo_exists():
                self.wait_notice.close()
            self.wait_notice = None
        for button in self.action_buttons:
            button.set_enabled(not busy)
        if self.event_picker is not None:
            self.event_picker.configure(state="disabled" if busy else "readonly")
        self.root.configure(cursor="watch" if busy else "")

    def run_in_background(self, kind: str, work: Callable[[], object]) -> None:
        """Run network work on a thread, one at a time; its result comes back by the queue."""
        if self.busy:
            return
        self.set_busy(True)

        def worker() -> None:
            try:
                self.jobs.put((kind, work()))
            except Exception as e:  # noqa: BLE001 - handed to the window thread
                self.jobs.put(("error", e))

        threading.Thread(target=worker, name=f"santa-{kind}", daemon=True).start()
        self.root.after(POLL_MS, self.poll)

    def poll(self) -> None:
        """Apply what the worker reported; keep polling until it is done."""
        while True:
            try:
                kind, payload = self.jobs.get_nowait()
            except queue.Empty:
                self.root.after(POLL_MS, self.poll)
                return
            if kind == "progress" and isinstance(payload, tuple):
                done, total = payload
                if self.progress is not None:
                    self.progress.configure(value=done, maximum=max(total, 1))
                self.say(self.t(self.progress_key, done=done, total=total))
                continue
            self.set_busy(False)
            self.finish(kind, payload)
            return

    def finish(self, kind: str, payload: object) -> None:
        if kind == "error" and isinstance(payload, Exception):
            if self.view == "sender" and isinstance(payload, EmailError):
                known = isinstance(payload, (LoginRejectedError, ServerUnreachableError))
                self.say(
                    self.explain(payload) if known else self.t("gui.account_failed", error=payload),
                    ok=False,
                )
            else:
                if self.view in ("draw", "history", "wishes"):
                    self.refresh()  # part of the delivery may have gone out
                self.say(self.explain(payload), ok=False)
                self.message(self.explain(payload))
            return
        if kind.startswith("wishes_"):
            self.wishes.finish(kind, payload)
            return
        if kind == "checked":
            self.say(self.t("gui.account_ok"))
            return
        if kind == "sent" and isinstance(payload, SendResult):
            self.refresh()
            if payload.failed:
                text = self.t("gui.sent_partial", sent=payload.sent, failed=payload.failed)
            else:
                text = self.t("gui.sent_ok", sent=payload.sent)
            if payload.overlap is not Overlap.NONE:
                text += "\n\n" + self.t(f"gui.sent_{payload.overlap.value}")
            self.report(text, ok=not payload.failed)
            return
        if kind == "tested" and isinstance(payload, BatchResult):
            self.refresh()  # the step now says how it went
            if payload.failed:
                self.report(self.t("gui.test_partial", names=", ".join(payload.failed)))
            else:
                self.report(self.t("gui.test_ok", count=payload.sent), ok=True)
            return
        if kind == "resent" and isinstance(payload, BatchResult):
            self.refresh()  # the statuses changed
            problems = payload.failed + payload.missing
            if problems:
                self.report(
                    self.t("gui.resent_partial", sent=payload.sent, names=", ".join(problems))
                )
            else:
                self.report(self.t("gui.resent_ok", count=payload.sent), ok=True)

    def report(self, text: str, ok: bool = False) -> None:
        """The outcome of a batch, both under the form and in a message window."""
        self.say(text, ok=ok)
        self.message(text, error=not ok)


def open_folder(folder: Path) -> None:
    """Open a folder in the system's file manager, creating it first."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(folder)  # noqa: S606 - opens our own app folder in Explorer
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])  # noqa: S603, S607 - fixed argv
    else:
        subprocess.Popen(["xdg-open", str(folder)])  # noqa: S603, S607 - fixed argv


def enable_high_dpi() -> None:
    """Crisp text on scaled Windows displays (125 %, 150 %...) instead of a blurry bitmap."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def window_size(root: tk.Misc, width: int, height: int) -> tuple[int, int]:
    """A size given at 100 % scaling, in this display's pixels and never bigger than it."""
    scale = ui_scale(root)
    room = root.winfo_screenheight() - round(90 * scale)  # the title bar and the taskbar
    return min(round(width * scale), root.winfo_screenwidth()), min(round(height * scale), room)


def main() -> int:
    """Open the window. Returns the process exit code."""
    enable_high_dpi()
    folders = app_paths()
    configure_logging(log_dir=folders.log_dir, console=False)
    for copied in migrate_legacy_files(folders, Path.cwd()):
        logger.info("Copied %s from the project folder to %s", copied.name, copied.parent)
    try:
        root = tk.Tk()
    except tk.TclError as e:
        logger.error("Cannot open the window: %s", e)
        if sys.stderr is not None:
            print(f"Cannot open the window: {e}", file=sys.stderr)
        return 1
    controller = GuiController(folders)
    width, height = window_size(root, 1060, 720)
    x = max((root.winfo_screenwidth() - width) // 2, 0)
    y = max((root.winfo_screenheight() - height) // 3, 0)
    root.geometry(f"{width}x{height}+{x}+{y}")
    SantaApp(root, controller)
    logger.info("Window opened")
    root.mainloop()
    return 0
