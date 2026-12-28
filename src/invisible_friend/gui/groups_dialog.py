"""The window to create or edit a group: a name and a list of people to tick."""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from invisible_friend.gui.dialogs import _FormDialog
from invisible_friend.gui.theme import SPACING, Fonts
from invisible_friend.gui.widgets import entry, label, table
from invisible_friend.i18n import Catalog
from invisible_friend.models import Group


class GroupDialog(_FormDialog):
    """Name a group (a family...) and tick who is in it."""

    MAX_ROWS = 9  # then it scrolls

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        people: list[str],
        on_submit: Callable[[str, list[str]], object],
        group: Group | None = None,
        on_remove: Callable[[], object] | None = None,
    ) -> None:
        """
        Build the dialog and show it.

        Args:
            people: The names that can be ticked, in the order to list them
            on_submit: Called with (name, ticked names)
            group: The group to edit; None to create one
            on_remove: Called when the button to remove it is pressed; None for no button
        """
        title_key = "groups.dialog_new" if group is None else "groups.dialog_edit"
        super().__init__(parent, fonts, catalog, catalog.text(title_key))
        self.people = people
        self.on_submit = on_submit
        self.ticked = {
            index for index, name in enumerate(people) if group and name in group.members
        }
        self.name = tk.StringVar(self, value=group.name if group else "")
        self.name_entry = entry(self.field_row(self.t("groups.field_name")), self.name, fonts)
        self.name_entry.configure(width=38)
        self.name_entry.pack(fill="x")

        self.tree = table(
            self.field_row(self.t("groups.field_members")),
            [("tick", "", 44), ("name", self.t("gui.col_name"), 300)],
            height=min(self.MAX_ROWS, len(people)),
        )
        for index in range(len(people)):
            self.tree.insert(
                "", "end", iid=str(index), values=self._row(index),
                tags=("odd" if index % 2 else "even",),
            )  # fmt: skip
        self.tree.bind("<ButtonRelease-1>", self._on_click)
        self.tree.bind("<space>", self._on_space)
        self.tree.focus("0")
        self.count = label(self.body, "", fonts, "small", "gold")
        self.count.pack(fill="x", pady=(SPACING["xs"], 0))
        self._count_ticked()
        label(self.body, self.t("groups.note"), fonts, "small", "text_muted", wrap=340).pack(
            fill="x", pady=(SPACING["sm"], 0)
        )
        self.finish_layout(on_remove)
        self.present()
        self.name_entry.focus_set()

    def _row(self, index: int) -> tuple[str, str]:
        return "☑" if index in self.ticked else "☐", self.people[index]

    def _count_ticked(self) -> None:
        self.count.configure(
            text=self.t("gui.chosen", chosen=len(self.ticked), count=len(self.people))
        )

    def _on_click(self, event: tk.Event[ttk.Treeview]) -> None:
        row = self.tree.identify_row(event.y)
        if row:  # not the headings, nor the empty space below the last person
            self.toggle(int(row))

    def _on_space(self, _event: tk.Event[ttk.Treeview]) -> None:
        row = self.tree.focus()
        if row:
            self.tree.selection_set(row)
            self.toggle(int(row))

    def toggle(self, index: int) -> None:
        """Put one person in the group, or take them out."""
        self.ticked ^= {index}
        self.tree.item(str(index), values=self._row(index))
        self._count_ticked()

    def members(self) -> list[str]:
        """The ticked names, in the order they are listed."""
        return [name for index, name in enumerate(self.people) if index in self.ticked]

    def submit(self) -> None:
        self.attempt(lambda: self.on_submit(self.name.get(), self.members()))
