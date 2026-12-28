"""The separate windows: a person, a restriction, an event, who to email, a result...

Each one is a themed, modal `Toplevel` driven by callbacks rather than by a
blocking `wait_window`, so the tests can open, fill and submit them directly.
"""

from __future__ import annotations

import contextlib
import tkinter as tk
from collections.abc import Callable, Iterable
from tkinter import ttk

from invisible_friend.gui.controller import InputError
from invisible_friend.gui.theme import PALETTE, SPACING, Fonts
from invisible_friend.gui.widgets import FlatButton, entry, label, table
from invisible_friend.i18n import Catalog


class ThemedDialog(tk.Toplevel):
    """A modal window centred over what it was opened from, closed with Escape or the title bar.

    One can open on top of another (rename, over the list of events): closing it gives
    the turn back to the one below.
    """

    def __init__(self, parent: tk.Misc, fonts: Fonts, catalog: Catalog, title: str) -> None:
        super().__init__(parent)
        self.withdraw()  # built hidden, then shown already centred
        self.title(title)
        self.configure(bg=PALETTE["bg"])
        self.resizable(False, False)
        self.below = _modal_window(self) or parent.winfo_toplevel()
        self.transient(self.below)
        self.fonts = fonts
        self.catalog = catalog
        self.body = tk.Frame(self, bg=PALETTE["bg"], padx=SPACING["xl"], pady=SPACING["lg"])
        self.body.pack(fill="both", expand=True)
        self.bind("<Escape>", lambda _event: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)

    def t(self, key: str, **values: object) -> str:
        return self.catalog.text(key, **values)

    def buttons(self, *specs: tuple[str, Callable[[], object], str]) -> tk.Frame:
        """A right-aligned row of (text, command, kind) buttons, primary last."""
        row = tk.Frame(self.body, bg=PALETTE["bg"])
        row.pack(fill="x", pady=(SPACING["lg"], 0))
        for text, command, kind in reversed(specs):
            FlatButton(row, text, command, self.fonts, kind).pack(
                side="right", padx=(SPACING["sm"], 0)
            )
        return row

    def present(self) -> None:
        """Centre over the window below, all of it on the screen, and make it modal."""
        self.update_idletasks()
        below = self.below
        x = below.winfo_rootx() + (below.winfo_width() - self.winfo_reqwidth()) // 2
        y = below.winfo_rooty() + (below.winfo_height() - self.winfo_reqheight()) // 3
        # Room for the title bar and, in most systems, a bar at the bottom.
        lowest = self.winfo_screenheight() - self.winfo_reqheight() - 80
        y = min(y, lowest)
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        self.deiconify()
        # Not viewable yet (e.g. kept hidden by a test): it still works, just not modal.
        with contextlib.suppress(tk.TclError):
            self.grab_set()
        self.focus_set()

    def close(self) -> None:
        """Destroy the window; the one below, if it is modal too, takes over again."""
        with contextlib.suppress(tk.TclError):
            self.grab_release()
        self.destroy()
        if isinstance(self.below, ThemedDialog) and self.below.winfo_exists():
            with contextlib.suppress(tk.TclError):
                self.below.grab_set()
            self.below.focus_set()


def _modal_window(widget: tk.Misc) -> ThemedDialog | None:
    """The modal window that is open right now, whatever opens the next one."""
    try:
        current = widget.grab_current()
    except KeyError:  # not one of ours: the open list of a combobox
        return None
    return current if isinstance(current, ThemedDialog) else None


class _FormDialog(ThemedDialog):
    """A dialog with fields, an inline error line and Save / Cancel."""

    def __init__(self, parent: tk.Misc, fonts: Fonts, catalog: Catalog, title: str) -> None:
        super().__init__(parent, fonts, catalog, title)
        self.error = label(self.body, "", fonts, "small", "red_text", wrap=340)

    def field_row(self, text: str) -> tk.Frame:
        """A label above whatever widget the caller packs into the returned frame."""
        label(self.body, text, self.fonts, "section", "gold").pack(
            fill="x", pady=(SPACING["sm"], SPACING["xs"])
        )
        holder = tk.Frame(self.body, bg=PALETTE["bg"])
        holder.pack(fill="x")
        return holder

    def finish_layout(self, on_remove: Callable[[], object] | None = None) -> None:
        """The error line and the buttons, with one to remove what is being edited."""
        self.error.pack(fill="x", pady=(SPACING["sm"], 0))
        row = self.buttons(
            (self.t("gui.cancel"), self.close, "secondary"),
            (self.t("gui.save"), self.submit, "success"),
        )
        self.remove_button: FlatButton | None = None
        if on_remove is not None:
            # Far from Save, and `on_remove` still asks when it is much work to redo.
            self.remove_button = FlatButton(
                row, self.t("gui.remove"), self._closing(on_remove), self.fonts, "danger"
            )
            self.remove_button.pack(side="left", padx=(0, SPACING["xl"]))
        self.bind("<Return>", self._on_return)

    def _closing(self, then: Callable[[], object]) -> Callable[[], None]:
        def run() -> None:
            self.close()
            then()

        return run

    def _on_return(self, event: tk.Event[tk.Misc]) -> None:
        # Enter on a button is that button's: on Remove or Cancel it must not save.
        if not isinstance(event.widget, FlatButton):
            self.submit()

    def attempt(self, action: Callable[[], object]) -> None:
        """Run the edit; keep the window open with the reason when it is rejected."""
        try:
            action()
        except InputError as e:
            self.error.configure(text=self.t(e.key, **e.values))
            return
        self.close()

    def submit(self) -> None:
        raise NotImplementedError


class PersonDialog(_FormDialog):
    """Add a participant, or edit one."""

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        on_submit: Callable[[str, str, bool], object],
        name: str = "",
        email: str = "",
        active: bool = True,
        on_remove: Callable[[], object] | None = None,
    ) -> None:
        editing = bool(name)
        title_key = "gui.person_dialog_edit" if editing else "gui.person_dialog_add"
        super().__init__(parent, fonts, catalog, catalog.text(title_key))
        self.on_submit = on_submit
        self.name = tk.StringVar(self, value=name)
        self.email = tk.StringVar(self, value=email)
        self.active = tk.BooleanVar(self, value=active)
        self.name_entry = entry(self.field_row(self.t("gui.field_name")), self.name, fonts)
        self.name_entry.configure(width=34)
        self.name_entry.pack(fill="x")
        entry(self.field_row(self.t("gui.field_email")), self.email, fonts).pack(fill="x")
        ttk.Checkbutton(
            self.body,
            text=self.t("gui.field_active"),
            variable=self.active,
            style="Santa.Bg.TCheckbutton",
        ).pack(fill="x", pady=(SPACING["md"], 0))
        self.finish_layout(on_remove)
        self.present()
        self.name_entry.focus_set()

    def submit(self) -> None:
        self.attempt(lambda: self.on_submit(self.name.get(), self.email.get(), self.active.get()))


class EventDialog(_FormDialog):
    """Create an event, starting empty or as a copy of another, or rename one."""

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        on_submit: Callable[[str, str | None], object],
        name: str = "",
        sources: list[tuple[str, str]] | None = None,
        default_source: str | None = None,
    ) -> None:
        """
        Build the dialog and show it.

        Args:
            on_submit: Called with (name, id of the event to copy or None)
            name: The current name when renaming
            sources: (id, name) of the events a new one may copy; None to rename
            default_source: The id preselected among `sources`
        """
        title_key = "gui.event_dialog_rename" if sources is None else "gui.event_dialog_new"
        super().__init__(parent, fonts, catalog, catalog.text(title_key))
        self.on_submit = on_submit
        self.name = tk.StringVar(self, value=name)
        self.name_entry = entry(self.field_row(self.t("gui.field_event_name")), self.name, fonts)
        self.name_entry.configure(width=34)
        self.name_entry.pack(fill="x")
        # (text shown, id copied): event names are unique, so the texts are too.
        self.choices: list[tuple[str, str | None]] = []
        self.start = tk.StringVar(self)
        if sources is not None:
            self.choices = [(self.t("gui.event_start_empty"), None)] + [
                (self.t("gui.event_start_copy", name=source_name), source_id)
                for source_id, source_name in sources
            ]
            self.start.set(
                next((text for text, ident in self.choices if ident == default_source), "")
                or self.choices[0][0]
            )
            ttk.Combobox(
                self.field_row(self.t("gui.field_event_start")),
                textvariable=self.start,
                values=[text for text, _ in self.choices],
                state="readonly",
                style="Santa.TCombobox",
                font=fonts["body"],
                width=32,
            ).pack(fill="x")
        self.finish_layout()
        self.present()
        self.name_entry.focus_set()

    def source(self) -> str | None:
        """The id of the event to copy, or None to start from scratch."""
        return dict(self.choices).get(self.start.get())

    def submit(self) -> None:
        self.attempt(lambda: self.on_submit(self.name.get(), self.source()))


class RestrictionDialog(_FormDialog):
    """Pick the two people who must not draw each other."""

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        names: list[str],
        on_submit: Callable[[str, str], object],
        pair: tuple[str, str] | None = None,
        on_remove: Callable[[], object] | None = None,
    ) -> None:
        """
        Build the dialog and show it.

        Args:
            names: Who can be picked, at least two people
            on_submit: Called with the two names
            pair: The pair to edit; None to create one
            on_remove: Called when the button to remove it is pressed; None for no button
        """
        title_key = "gui.restriction_dialog" if pair is None else "gui.restriction_dialog_edit"
        super().__init__(parent, fonts, catalog, catalog.text(title_key))
        self.on_submit = on_submit
        first, second = pair or (names[0], names[1])
        self.first = tk.StringVar(self, value=first)
        self.second = tk.StringVar(self, value=second)
        for key, variable in (
            ("gui.restriction_first", self.first),
            ("gui.restriction_second", self.second),
        ):
            ttk.Combobox(
                self.field_row(self.t(key)),
                textvariable=variable,
                values=names,
                state="readonly",
                style="Santa.TCombobox",
                font=fonts["body"],
                width=32,
            ).pack(fill="x")
        label(self.body, self.t("gui.restriction_note"), fonts, "small", "text_muted").pack(
            fill="x", pady=(SPACING["md"], 0)
        )
        self.finish_layout(on_remove)
        self.present()

    def submit(self) -> None:
        self.attempt(lambda: self.on_submit(self.first.get(), self.second.get()))


class ConfirmDialog(ThemedDialog):
    """Ask before doing something that cannot be undone."""

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        title: str,
        message: str,
        confirm: str,
        on_confirm: Callable[[], object],
        kind: str = "primary",
        cancel: str = "",
    ) -> None:
        super().__init__(parent, fonts, catalog, title)
        self.on_confirm = on_confirm
        label(self.body, message, fonts, "body", wrap=420).pack(fill="x")
        self.buttons(
            (cancel or self.t("gui.cancel"), self.close, "secondary"),
            (confirm, self.confirm, kind),
        )
        self.present()

    def confirm(self) -> None:
        self.close()
        self.on_confirm()


class RecipientsDialog(ThemedDialog):
    """Tick who gets an email. Nobody is ticked at first unless the caller says who."""

    MAX_ROWS = 9  # then it scrolls

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        title: str,
        message: str,
        people: list[tuple[str, str, str]],
        confirm: str,
        on_confirm: Callable[[list[str]], object],
        last_column: str = "",
        ticked: Iterable[int] = (),
    ) -> None:
        """
        Build the dialog and show it.

        Args:
            message: What will be sent, above the list
            people: (name, address, how their last one went) of whoever can be ticked
            confirm: Text of the button that sends
            on_confirm: Called with the ticked names, in the order of `people`
            last_column: Heading of how the last one went; the test email's by default
            ticked: Positions in `people` of whoever is ticked from the start
        """
        super().__init__(parent, fonts, catalog, title)
        self.people = people
        self.ticked: set[int] = set(ticked)
        self.on_confirm = on_confirm
        self._confirm_text = confirm
        label(self.body, message, fonts, "body", wrap=600).pack(fill="x")

        bar = tk.Frame(self.body, bg=PALETTE["bg"])
        bar.pack(fill="x", pady=(SPACING["md"], SPACING["sm"]))
        for key, everyone in (("gui.tick_all", True), ("gui.tick_none", False)):
            FlatButton(bar, self.t(key), self._ticker(everyone), fonts).pack(
                side="left", padx=(0, SPACING["sm"])
            )
        self.count = label(bar, "", fonts, "section", "gold")
        self.count.pack(side="right")

        self.tree = table(
            self.body,
            [
                ("tick", "", 44),
                ("name", self.t("gui.col_name"), 170),
                ("email", self.t("gui.col_email"), 260),
                ("check", last_column or self.t("gui.col_check"), 160),
            ],
            height=min(self.MAX_ROWS, len(people)),
        )
        for index in range(len(people)):
            self.tree.insert(
                "", "end", iid=str(index), values=self._row(index),
                tags=("odd" if index % 2 else "even",),
            )  # fmt: skip
        self.tree.bind("<ButtonRelease-1>", self._on_click)
        self.tree.bind("<space>", self._on_space)

        row = tk.Frame(self.body, bg=PALETTE["bg"])
        row.pack(fill="x", pady=(SPACING["lg"], 0))
        self.confirm_button = FlatButton(row, confirm, self.confirm, fonts, "success")
        self.confirm_button.pack(side="right", padx=(SPACING["sm"], 0))
        FlatButton(row, self.t("gui.cancel"), self.close, fonts).pack(side="right")
        self._sync()
        self.present()
        self.tree.focus_set()
        self.tree.focus("0")

    def _row(self, index: int) -> tuple[str, str, str, str]:
        return ("☑" if index in self.ticked else "☐", *self.people[index])

    def _ticker(self, everyone: bool) -> Callable[[], None]:
        return lambda: self.tick_all(everyone)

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
        """Tick or untick one person."""
        self.ticked ^= {index}
        self._sync()

    def tick_all(self, everyone: bool) -> None:
        """Tick everybody, or nobody."""
        self.ticked = set(range(len(self.people))) if everyone else set()
        self._sync()

    def _sync(self) -> None:
        """Repaint the boxes and the count; with nobody ticked there is nothing to send."""
        for index in range(len(self.people)):
            self.tree.item(str(index), values=self._row(index))
        chosen = len(self.ticked)
        self.count.configure(text=self.t("gui.chosen", chosen=chosen, count=len(self.people)))
        self.confirm_button.configure(
            text=f"{self._confirm_text} ({chosen})" if chosen else self._confirm_text
        )
        self.confirm_button.set_enabled(bool(chosen))

    def chosen(self) -> list[str]:
        """The ticked names, in the order they are listed."""
        return [name for index, (name, _, _) in enumerate(self.people) if index in self.ticked]

    def confirm(self) -> None:
        names = self.chosen()
        self.close()
        self.on_confirm(names)


class MessageDialog(ThemedDialog):
    """Tell the user something: an error (red) or good news (green)."""

    def __init__(
        self, parent: tk.Misc, fonts: Fonts, catalog: Catalog, message: str, error: bool = True
    ) -> None:
        super().__init__(
            parent, fonts, catalog, catalog.text("gui.error_title" if error else "gui.app_title")
        )
        row = tk.Frame(self.body, bg=PALETTE["bg"])
        row.pack(fill="x")
        label(
            row, "⚠" if error else "✔", fonts, "title", "red_text" if error else "green_text"
        ).pack(side="left", anchor="n", padx=(0, SPACING["md"]))
        label(row, message, fonts, "body", wrap=420).pack(side="left", fill="x")
        self.buttons((self.t("gui.close"), self.close, "secondary"))
        self.present()


class TextDialog(ThemedDialog):
    """Read-only text: the draw result (hidden until revealed) or an email preview."""

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        title: str,
        text: str,
        warning: str = "",
        heading: str = "",
    ) -> None:
        super().__init__(parent, fonts, catalog, title)
        if heading:
            label(self.body, heading, fonts, "section", "gold").pack(fill="x")
        if warning:
            label(self.body, warning, fonts, "body", "text_muted", wrap=440).pack(fill="x")
        self.text = tk.Text(
            self.body,
            width=58,
            height=min(18, max(6, text.count("\n") + 2)),
            wrap="word",
            font=fonts["body"],
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            insertbackground=PALETTE["gold"],
            relief="flat",
            padx=SPACING["md"],
            pady=SPACING["md"],
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
        )
        self.text.insert("1.0", text)
        self.text.configure(state="disabled")
        self.revealed = False
        if warning:
            self._row = self.buttons(
                (self.t("gui.close"), self.close, "secondary"),
                (self.t("gui.reveal"), self.reveal, "gold"),
            )
        else:
            self._row = self.buttons((self.t("gui.close"), self.close, "secondary"))
            self.reveal()
        self.present()

    def reveal(self) -> None:
        """Show the hidden text (the organiser chose to look), above the buttons."""
        if not self.revealed:
            self.revealed = True
            self.text.pack(fill="both", expand=True, pady=(SPACING["md"], 0), before=self._row)
