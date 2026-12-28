"""The window with all the events: open one, create, rename or delete."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from invisible_friend.gui.controller import EventSummary
from invisible_friend.gui.dialogs import ConfirmDialog, EventDialog, ThemedDialog
from invisible_friend.gui.lists import Column, RowList, picked_keys, restore_picked
from invisible_friend.gui.theme import PALETTE, SPACING, ui_scale
from invisible_friend.gui.widgets import FlatButton, label, paragraph
from invisible_friend.templates.email_template import EmailTemplate

if TYPE_CHECKING:
    from invisible_friend.gui.app import SantaApp


@dataclass
class EventRow:
    """The buttons of one event of the list."""

    open: FlatButton
    rename: FlatButton
    remove: FlatButton


class EventsDialog(ThemedDialog):
    """Every event, the open one marked. Opening or creating one closes the window."""

    def __init__(self, app: SantaApp) -> None:
        super().__init__(app.root, app.fonts, app.catalog, app.t("gui.events_title"))
        self.app = app
        self.rows: dict[str, EventRow] = {}  # by the event's id
        label(self.body, app.t("gui.events_title"), app.fonts, "title", "gold").pack(fill="x")
        label(
            self.body, app.t("gui.events_help"), app.fonts, "body", "text_muted", wrap=640
        ).pack(fill="x", pady=(SPACING["xs"], SPACING["md"]))  # fmt: skip
        self.holder = tk.Frame(self.body, bg=PALETTE["bg"])
        self.holder.pack(fill="both", expand=True)
        self.fill()
        self.buttons(
            (app.t("gui.close"), self.close, "secondary"),
            (f"+  {app.t('gui.new_event')}", self.add_event, "success"),
        )
        self.present()

    def fill(self) -> None:
        """List the events (again, after changing one)."""
        picked = picked_keys(self.holder)
        for child in self.holder.winfo_children():
            child.destroy()
        app = self.app
        events = app.controller.event_summaries()
        self.rows = {}
        listed = RowList(
            self.holder,
            app.fonts,
            [Column(app.t("gui.col_event"), 1), Column(), Column(), Column()],
        )
        scale = ui_scale(app.root)
        listed.area.canvas.configure(
            width=round(660 * scale), height=round(58 * scale) * min(max(len(events), 2), 6)
        )
        listed.pack(fill="both", expand=True)
        for event in events:
            row = listed.add_row()
            words = row.cell(0)
            paragraph(
                words, event.name, app.fonts, "section", "gold" if event.current else "text",
                row.surface,
            ).pack(fill="x")  # fmt: skip
            paragraph(words, self._info(event), app.fonts, "small", "text_muted", row.surface).pack(
                fill="x"
            )
            buttons = []
            for column, (key, command, kind) in enumerate(
                (
                    ("gui.event_current", self.close, "secondary")
                    if event.current
                    else ("gui.open_event", self._opener(event), "success"),
                    ("gui.rename_event", self._renamer(event), "secondary"),
                    ("gui.remove", self._remover(event), "danger"),
                ),
                1,
            ):
                button = FlatButton(
                    row.cell(column), app.t(key), command, app.fonts, kind, row.surface, "small"
                )
                button.pack(fill="x")
                buttons.append(button)
            buttons[0].set_enabled(not event.current)
            self.rows[event.id] = shown = EventRow(*buttons)
            listed.offer(row, event.id, on_open=shown.open.invoke, on_remove=shown.remove.invoke)
        restore_picked(self.holder, picked)

    def _info(self, event: EventSummary) -> str:
        return self.t(
            "gui.event_info",
            active=event.taking_part,
            count=event.people,
            date=EmailTemplate.exchange_date(event.gift, self.app.controller.data.language),
            draws=event.draws,
        )

    def _opener(self, event: EventSummary) -> Callable[[], object]:
        return lambda: self.open_event(event.id)

    def _renamer(self, event: EventSummary) -> Callable[[], object]:
        return lambda: self.rename_event(event)

    def _remover(self, event: EventSummary) -> Callable[[], object]:
        return lambda: self.remove_event(event)

    def open_event(self, event_id: str) -> None:
        """Make an event the open one: the whole window then shows and edits it."""
        self.close()
        app = self.app
        if app.attempt(lambda: app.controller.switch_event(event_id), saved=False):
            app.say(app.t("gui.event_opened", name=app.controller.data.event.name))

    def add_event(self) -> EventDialog:
        app = self.app

        def submit(name: str, copy_from: str | None) -> None:
            event = app.controller.create_event(name, copy_from)
            self.close()
            app.refresh()
            app.say(app.t("gui.event_opened", name=event.name))

        current = app.controller.data.event
        return EventDialog(
            app.root, app.fonts, app.catalog, submit,
            sources=[(event.id, event.name) for event in app.controller.data.events],
            # Next year's edition usually has (almost) the same people: copy by default.
            default_source=current.id if current.participants else None,
        )  # fmt: skip

    def rename_event(self, event: EventSummary) -> EventDialog:
        app = self.app

        def submit(name: str, _copy_from: str | None) -> None:
            app.controller.rename_event(event.id, name)
            self.fill()
            app.refresh()
            app.say(app.t("gui.saved"))

        return EventDialog(app.root, app.fonts, app.catalog, submit, name=event.name)

    def remove_event(self, event: EventSummary) -> ConfirmDialog | None:
        """Delete an event with all it has, after asking; there is always one left."""
        app = self.app
        if len(self.rows) == 1:
            app.message(app.t("errors.last_event"))
            return None

        def remove() -> None:
            left: list[Path] = []
            app.attempt(lambda: left.extend(app.controller.delete_event(event.id)))
            self.fill()
            if left:
                # Real names and addresses are in there: it is not for the log alone.
                files = "\n".join(str(path) for path in left)
                app.message(app.t("gui.event_files_left", name=event.name, files=files))

        return ConfirmDialog(
            app.root, app.fonts, app.catalog, app.t("gui.confirm_title"),
            app.t("gui.confirm_remove_event", name=event.name, draws=event.draws),
            app.t("gui.yes_remove"), remove,
        )  # fmt: skip
