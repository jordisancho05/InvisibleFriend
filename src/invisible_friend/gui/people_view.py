"""The first step: who takes part and who must not draw whom."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass
from tkinter import ttk
from typing import TYPE_CHECKING

from invisible_friend.gui.dialogs import ConfirmDialog, PersonDialog, RestrictionDialog
from invisible_friend.gui.groups_dialog import GroupDialog
from invisible_friend.gui.lists import (
    Column,
    PickList,
    Row,
    RowList,
    ScrollArea,
    Tags,
    TickBox,
)
from invisible_friend.gui.paste_dialog import PasteDialog
from invisible_friend.gui.theme import PALETTE, SPACING
from invisible_friend.gui.widgets import FlatButton, card, label, paragraph, split
from invisible_friend.models import Group, Person
from invisible_friend.people_list import PeopleList

if TYPE_CHECKING:
    from invisible_friend.gui.app import SantaApp


@dataclass
class PersonRow:
    """The parts of somebody's row that change without drawing the list again."""

    row: Row
    tick: TickBox
    name: tk.Label
    email: tk.Label
    notes: tk.Frame
    edit: FlatButton
    noted: list[tuple[str, str]]  # (text, colour) of the notes on screen


class PeopleView:
    """The people of the open event and, beside them, the pairs and groups kept apart."""

    def __init__(self, app: SantaApp) -> None:
        self.app = app
        self.rows: dict[str, PersonRow] = {}
        self.group_buttons: dict[str, FlatButton] = {}
        self.pair_buttons: dict[tuple[str, str], FlatButton] = {}

    def build(self, parent: tk.Frame) -> None:
        """Draw the view."""
        left, right = split(parent, 5, 3)
        self._people(left)
        self._apart(right)
        self.update()

    # -- people --------------------------------------------------------------

    def _people(self, parent: tk.Frame) -> None:
        app = self.app
        bar = tk.Frame(parent, bg=PALETTE["bg"])
        bar.pack(fill="x", pady=(0, SPACING["md"]))
        add = app.button(bar, f"+  {app.t('gui.add_person')}", self.add_person, "success")
        add.pack(side="right")
        paste = app.button(bar, app.t("paste.button"), self.paste_people)
        paste.pack(side="right", padx=(0, SPACING["sm"]))
        app.action_buttons += [add, paste]
        # After the buttons: in a narrow window the words give up the room, not them.
        label(bar, app.t("gui.people_title"), app.fonts, "title", "gold").pack(side="left")

        self.list = RowList(
            parent,
            app.fonts,
            [
                Column(app.t("gui.col_takes_part")),
                Column(app.t("gui.col_name"), 4),
                Column(app.t("gui.col_email"), 6),
                Column(app.t("gui.col_apart"), 5),
                Column(),
            ],
        )
        self.list.pack(fill="both", expand=True)
        self.rows = {}
        apart = app.controller.kept_apart()
        for person in app.controller.data.participants:
            self.rows[person.name] = self._person_row(person, apart[person.name])
        if not self.rows:
            self.list.hint(app.t("gui.people_empty"))

    def _person_row(self, person: Person, apart: list[str]) -> PersonRow:
        app, name = self.app, person.name
        row = self.list.add_row()
        tick = TickBox(row.cell(0), person.active, lambda: self.toggle_person(name), row.surface)
        tick.pack()
        who = paragraph(row.cell(1), name, app.fonts, "section", "text", row.surface)
        who.pack(fill="x")
        cell = row.cell(2)
        email = paragraph(cell, person.email, app.fonts, "body", "text", row.surface)
        email.pack(fill="x")
        notes = tk.Frame(cell, bg=PALETTE[row.surface])
        if apart:
            Tags(row.cell(3), apart, app.fonts, row.surface).pack(fill="x")
        edit = FlatButton(
            row.cell(4), app.t("gui.edit_person"), lambda: self.edit_person(name), app.fonts,
            surface=row.surface, size="small",
        )  # fmt: skip
        edit.pack()
        app.action_buttons.append(edit)
        self.list.offer(
            row, name, on_open=edit.invoke, on_toggle=lambda: self.toggle_person(name),
            on_remove=self._unless_busy(lambda: self.remove_person(name)),
        )  # fmt: skip
        return PersonRow(row, tick, who, email, notes, edit, [])

    def _unless_busy(self, action: Callable[[], object]) -> Callable[[], object]:
        """What a key does with no button of its own: nothing while a job runs, like them."""
        return lambda: None if self.app.busy else action()

    def update(self) -> None:
        """Say again what depends on who takes part, leaving the list where it is."""
        app = self.app
        checks = app.controller.address_checks()
        for person in app.controller.data.participants:
            row = self.rows[person.name]
            row.tick.set_ticked(person.active)
            colour = PALETTE["text" if person.active else "text_muted"]
            row.name.configure(fg=colour)
            row.email.configure(fg=colour)
            notes: list[tuple[str, str]] = []
            others = app.controller.shares_address_with(person.name)
            if others:
                notes.append((app.t("gui.note_shared", names=", ".join(others)), "gold"))
            check = checks.get(person.email)
            if check is not None:
                when = app.catalog.date(check.when.day, check.when.month)
                if check.delivered:
                    notes.append((app.t("gui.note_check_ok", date=when), "text_muted"))
                else:
                    notes.append((app.t("gui.note_check_failed", date=when), "red_text"))
            self._write_notes(row, notes)
        problem = app.controller.group_problem()
        self.problem.configure(text=app.t(problem.key, **problem.values) if problem else "")
        if problem:
            self.problem.pack(fill="x", pady=(0, SPACING["sm"]), before=self.rules)
        else:
            self.problem.pack_forget()
        key, values = app.controller.past_draws_note()
        self.past_note.configure(text=app.t(key, **values))

    def _write_notes(self, row: PersonRow, notes: list[tuple[str, str]]) -> None:
        if notes == row.noted:
            return
        row.noted = notes
        for child in row.notes.winfo_children():
            child.destroy()
        for text, colour in notes:
            paragraph(row.notes, text, self.app.fonts, "small", colour, row.row.surface).pack(
                fill="x"
            )
        if notes:
            row.notes.pack(fill="x")
        else:
            row.notes.pack_forget()

    def toggle_person(self, name: str) -> None:
        """Put somebody in this event's draw or leave them out, in place."""
        app = self.app
        if app.busy:
            return
        try:
            app.controller.toggle_active(name)
        except Exception as e:  # noqa: BLE001 - shown to the user
            app.message(app.explain(e))
            return
        self.update()
        app.refresh_header()
        self.say_person_saved(name)

    def say_person_saved(self, name: str) -> None:
        """Confirm the edit, and point out an address somebody else has too."""
        app = self.app
        others = app.controller.shares_address_with(name)
        if others:
            app.say(app.t("gui.saved_shared", name=name, others=", ".join(others)), ok=False)
        else:
            app.say(app.t("gui.saved"))

    def add_person(self) -> PersonDialog:
        app = self.app

        def submit(name: str, email: str, active: bool) -> None:
            person = app.controller.add_person(name, email, active)
            app.refresh()
            self.list.area.start_at(1.0)  # the new one is the last
            self.say_person_saved(person.name)

        return PersonDialog(app.root, app.fonts, app.catalog, submit)

    def paste_people(self) -> PasteDialog:
        """Add many at once; the window stays open while something needs correcting."""
        app = self.app
        added: list[str] = []  # by every try made in the same window

        def submit(text: str) -> PeopleList:
            pasted = app.controller.add_people(text)
            if pasted.people:
                added.extend(person.name for person in pasted.people)
                app.refresh()
                self._say_people_added(added)
            return pasted

        return PasteDialog(app.root, app.fonts, app.catalog, submit)

    def _say_people_added(self, names: list[str]) -> None:
        """Confirm how many, and point out the addresses that several people have."""
        app = self.app
        texts = [app.t("paste.added", count=len(names))]
        for group in app.controller.data.event.shared_addresses():
            if not set(group).isdisjoint(names):
                name, *others = group
                texts.append(app.t("gui.saved_shared", name=name, others=", ".join(others)))
        app.say("\n".join(texts), ok=len(texts) == 1)

    def edit_person(self, name: str) -> PersonDialog:
        """Change somebody's details, or remove them."""
        app = self.app
        person = next(p for p in app.controller.data.participants if p.name == name)

        def submit(new_name: str, email: str, active: bool) -> None:
            edited = app.controller.update_person(name, new_name, email, active)
            app.refresh()
            self.say_person_saved(edited.name)

        return PersonDialog(
            app.root, app.fonts, app.catalog, submit, person.name, person.email, person.active,
            on_remove=lambda: self.remove_person(name),
        )  # fmt: skip

    def remove_person(self, name: str) -> ConfirmDialog:
        app = self.app
        return ConfirmDialog(
            app.root, app.fonts, app.catalog, app.t("gui.confirm_title"),
            app.t("gui.confirm_remove_person", name=name), app.t("gui.yes_remove"),
            lambda: app.attempt(lambda: app.controller.remove_person(name)),
        )  # fmt: skip

    # -- who must not draw whom ----------------------------------------------

    def _apart(self, parent: tk.Frame) -> None:
        app = self.app
        panel = card(parent)
        panel.pack(fill="both", expand=True)
        paragraph(
            panel, app.t("gui.restrictions_title"), app.fonts, "title", "gold", "surface"
        ).pack(fill="x", pady=(0, SPACING["sm"]))
        # From the bottom up: in a low window the list of pairs gives up its height,
        # never the buttons and the switch below it.
        self._past_draws_option(panel)
        bar = tk.Frame(panel, bg=PALETTE["surface"])
        bar.pack(side="bottom", fill="x", pady=(SPACING["sm"], SPACING["md"]))
        for key, command in (
            ("groups.add", self.add_group),
            ("gui.add_restriction", self.add_restriction),
        ):
            button = app.button(bar, f"+  {app.t(key)}", command)
            button.pack(side="left", padx=(0, SPACING["sm"]))
            app.action_buttons.append(button)
        self.problem = paragraph(panel, "", app.fonts, "body", "red_text", "surface")
        self.rules = PickList(panel)
        self.rules.pack(fill="both", expand=True)
        self.area = ScrollArea(self.rules, "surface")
        self.area.pack(fill="both", expand=True)

        event = app.controller.data.event
        self.group_buttons, self.pair_buttons = {}, {}
        if not event.groups and not event.restrictions:
            paragraph(
                self.area.inner, app.t("gui.restrictions_empty"), app.fonts, "body", "text_muted",
                "surface",
            ).pack(fill="x")  # fmt: skip
        for group in event.groups:
            row, button = self._rule(
                group.name, ", ".join(group.members), self._group_editor(group.name)
            )
            self.group_buttons[group.name] = button
            self.rules.offer(
                row, f"group {group.name}", on_open=button.invoke,
                on_remove=self._unless_busy(self._group_remover(group.name)),
            )  # fmt: skip
        for first, second in event.restrictions:
            row, button = self._rule(
                app.t("gui.pair", first=first, second=second), app.t("gui.pair_kind"),
                self._pair_editor(first, second),
            )  # fmt: skip
            self.pair_buttons[first, second] = button
            self.rules.offer(
                row, f"pair {first}\n{second}", on_open=button.invoke,
                on_remove=self._unless_busy(self._pair_remover(first, second)),
            )  # fmt: skip

    def _rule(self, title: str, details: str, edit: Callable[[], object]) -> tuple[Row, FlatButton]:
        """A group or a pair, with the button that changes or removes it."""
        fonts = self.app.fonts
        row = tk.Frame(self.area.inner, bg=PALETTE["surface"])
        row.pack(fill="x", pady=(0, SPACING["sm"]), padx=(0, SPACING["xs"]))
        button = FlatButton(
            row, self.app.t("gui.edit_person"), edit, fonts, surface="surface", size="small"
        )
        button.pack(side="right", anchor="n", padx=(SPACING["sm"], 0))
        self.app.action_buttons.append(button)
        paragraph(row, title, fonts, "section", "text", "surface").pack(fill="x")
        paragraph(row, details, fonts, "small", "text_muted", "surface").pack(fill="x")
        return Row("surface", row), button

    def _group_editor(self, name: str) -> Callable[[], object]:
        return lambda: self.edit_group(name)

    def _pair_editor(self, first: str, second: str) -> Callable[[], object]:
        return lambda: self.edit_restriction(first, second)

    def _pair_remover(self, first: str, second: str) -> Callable[[], object]:
        return lambda: self.remove_restriction(first, second)

    def _past_draws_option(self, parent: tk.Frame) -> None:
        """The switch of the other rule about who can draw whom: not repeating earlier draws."""
        app = self.app
        panel = tk.Frame(parent, bg=PALETTE["surface"])
        panel.pack(side="bottom", fill="x")
        tk.Frame(panel, bg=PALETTE["border"], height=1).pack(fill="x", pady=(0, SPACING["sm"]))
        self.avoid_past = tk.BooleanVar(value=app.controller.data.event.avoid_past_draws)
        ttk.Checkbutton(
            panel, text=app.t("gui.avoid_past_draws"), variable=self.avoid_past,
            style="Santa.TCheckbutton", command=self.toggle_past_draws,
        ).pack(anchor="w")  # fmt: skip
        self.past_note = paragraph(panel, "", app.fonts, "small", "text_muted", "surface")
        self.past_note.pack(fill="x", pady=(SPACING["xs"], 0))

    def toggle_past_draws(self) -> None:
        avoid = self.avoid_past.get()
        if not self.app.attempt(lambda: self.app.controller.set_avoid_past_draws(avoid)):
            self.avoid_past.set(not avoid)

    def _enough_people(self) -> bool:
        """Whether there are two people to keep apart; says so when there are not."""
        enough = len(self.app.controller.data.participants) >= 2
        if not enough:
            self.app.message(self.app.t("errors.not_enough_people"))
        return enough

    def _pair_dialog(
        self, submit: Callable[[str, str], object], pair: tuple[str, str] | None = None
    ) -> RestrictionDialog:
        app = self.app

        def save(first: str, second: str) -> None:
            submit(first, second)
            app.refresh()
            app.say(app.t("gui.saved"))

        people = [person.name for person in app.controller.data.participants]
        on_remove = None if pair is None else self._pair_remover(*pair)
        return RestrictionDialog(app.root, app.fonts, app.catalog, people, save, pair, on_remove)

    def add_restriction(self) -> RestrictionDialog | None:
        add = self.app.controller.add_restriction
        return self._pair_dialog(add) if self._enough_people() else None

    def edit_restriction(self, first: str, second: str) -> RestrictionDialog:
        """Change who is in a pair, or remove it."""
        pair, controller = (first, second), self.app.controller
        return self._pair_dialog(
            lambda one, other: controller.update_restriction(pair, one, other), pair
        )

    def remove_restriction(self, first: str, second: str) -> None:
        """Remove a pair at once: it takes a moment to add it again."""
        self.app.attempt(lambda: self.app.controller.remove_restriction(first, second))

    def _group_dialog(
        self, submit: Callable[[str, list[str]], object], group: Group | None = None
    ) -> GroupDialog:
        app = self.app

        def save(name: str, members: list[str]) -> None:
            submit(name, members)
            app.refresh()
            app.say(app.t("gui.saved"))

        people = [person.name for person in app.controller.data.participants]
        on_remove = None if group is None else self._group_remover(group.name)
        return GroupDialog(app.root, app.fonts, app.catalog, people, save, group, on_remove)

    def add_group(self) -> GroupDialog | None:
        return self._group_dialog(self.app.controller.add_group) if self._enough_people() else None

    def edit_group(self, name: str) -> GroupDialog:
        """Change a group's name or people, or remove it."""
        controller = self.app.controller
        group = next(g for g in controller.data.event.groups if g.name == name)
        return self._group_dialog(
            lambda new_name, members: controller.update_group(name, new_name, members), group
        )

    def _group_remover(self, name: str) -> Callable[[], object]:
        return lambda: self.remove_group(name)

    def remove_group(self, name: str) -> ConfirmDialog:
        """Remove a group (more work to redo than a pair) after asking."""
        app = self.app
        return ConfirmDialog(
            app.root, app.fonts, app.catalog, app.t("gui.confirm_title"),
            app.t("groups.confirm_remove", name=name), app.t("gui.yes_remove"),
            lambda: app.attempt(lambda: app.controller.remove_group(name)),
        )  # fmt: skip
