"""Lists whose rows are ordinary widgets: a box to tick, words that wrap, buttons, tags.

A `ttk.Treeview` draws text only, so whatever could be done to a person used to need
selecting them first and finding the button afterwards. Here each row carries its own,
and the shortcuts of a table still work: a double click, the arrows, Space and Del.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from tkinter import ttk
from typing import TypeVar

from invisible_friend.gui.theme import PALETTE, SPACING, Fonts, tick_image, ui_scale
from invisible_friend.gui.widgets import FlatButton, clip_text, empty_hint, label

W = TypeVar("W", bound=tk.Misc)

# These move their own content with the wheel.
_SCROLL_THEMSELVES = frozenset({"Treeview", "Text", "Listbox"})


class ScrollArea(tk.Frame):
    """A frame (`inner`) that scrolls when it does not fit, with a bar only when needed.

    `enable_scrolling` must have been called once on the root for the wheel to work.
    """

    def __init__(self, parent: tk.Misc, surface: str = "bg") -> None:
        super().__init__(parent, bg=PALETTE[surface])
        self.surface = surface
        self._wanted: float | None = None  # where to be once there is something to scroll
        self.canvas = tk.Canvas(
            self, bg=PALETTE[surface], highlightthickness=0, bd=0, width=1, height=1,
            yscrollincrement=round(20 * ui_scale(parent)),
        )  # fmt: skip
        self.bar = ttk.Scrollbar(
            self, orient="vertical", command=self._drag, style="Santa.Vertical.TScrollbar"
        )
        self.canvas.configure(yscrollcommand=self.bar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=PALETTE[surface])
        self._window = self.canvas.create_window(0, 0, window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda _event: self._sync())
        self.canvas.bind("<Configure>", lambda _event: self._sync())

    @property
    def overflows(self) -> bool:
        """Whether there is more than what fits."""
        return self.inner.winfo_reqheight() > self.canvas.winfo_height()

    def _sync(self) -> None:
        width = self.canvas.winfo_width()
        self.canvas.itemconfigure(self._window, width=width)
        self.canvas.configure(scrollregion=(0, 0, width, self.inner.winfo_reqheight()))
        if self.overflows:
            self.bar.pack(side="right", fill="y")
            if self._wanted is not None:
                self.canvas.yview_moveto(self._wanted)
        else:
            self.bar.pack_forget()
            self.canvas.yview_moveto(0)

    def _drag(self, *move: str) -> None:
        self._wanted = None
        self.canvas.yview(*move)  # type: ignore[no-untyped-call]

    def scroll(self, units: int) -> None:
        """Move the content, unless all of it is already in sight."""
        if self.overflows:
            self._wanted = None
            self.canvas.yview_scroll(units, "units")

    def start_at(self, position: float) -> None:
        """Open at this share of the content, as soon as it is laid out."""
        self._wanted = position

    def reveal(self, widget: tk.Misc) -> None:
        """Scroll just enough to see a widget whole."""
        if not self.overflows:
            return
        self._wanted = None
        total = max(self.inner.winfo_reqheight(), 1)
        top = widget.winfo_rooty() - self.inner.winfo_rooty()
        bottom = top + widget.winfo_height()
        seen = self.canvas.canvasy(0)
        height = self.canvas.winfo_height()
        if top < seen:
            self.canvas.yview_moveto(top / total)
        elif bottom > seen + height:
            self.canvas.yview_moveto((bottom - height) / total)


def scroll_positions(widget: tk.Misc) -> list[float]:
    """How far down each scrolling frame inside a widget is, in order."""
    return [float(area.canvas.yview()[0]) for area in _all_in(widget, ScrollArea)]


def restore_positions(widget: tk.Misc, positions: list[float]) -> None:
    """Leave the frames of a view drawn again where the ones before were."""
    areas = _all_in(widget, ScrollArea)
    if len(areas) == len(positions):  # otherwise it is not the same view any more
        for area, position in zip(areas, positions, strict=True):
            area.start_at(position)


def _all_in(widget: tk.Misc, kind: type[W]) -> list[W]:
    """The widgets of a kind inside another one, in order; those of other windows are not."""
    found = [widget] if isinstance(widget, kind) else []
    for child in widget.winfo_children():
        if not isinstance(child, tk.Toplevel):
            found += _all_in(child, kind)
    return found


def _closest(widget: tk.Misc | None, kind: type[W]) -> W | None:
    """What a widget is inside of, of some kind, if anything (it may be the widget itself)."""
    while widget is not None and not isinstance(widget, kind):
        widget = widget.master
    return widget


def _on_wheel(event: tk.Event[tk.Misc]) -> None:
    # Not a widget of ours: the open list of a combobox comes as its Tcl name.
    if not isinstance(event.widget, tk.Misc):
        return
    try:
        under = event.widget.winfo_containing(event.x_root, event.y_root)
    except KeyError:
        return
    if under is None or under.winfo_class() in _SCROLL_THEMSELVES:
        return
    area = _closest(under, ScrollArea)
    if area is not None:
        area.scroll(-2 if event.num == 4 or event.delta > 0 else 2)


def _on_focus(event: tk.Event[tk.Misc]) -> None:
    reached = event.widget
    if isinstance(reached, PickList) and reached.picked is not None:
        reached = reached.picked.parts[0]  # what matters of a list is the row with the mark
    if isinstance(reached, tk.Misc):
        area = _closest(reached, ScrollArea)
        if area is not None:
            area.reveal(reached)


def enable_scrolling(root: tk.Misc) -> None:
    """The wheel moves the list under the pointer; moving with Tab brings what it reaches in."""
    x11 = root.tk.call("tk", "windowingsystem") == "x11"
    for sequence in ("<Button-4>", "<Button-5>") if x11 else ("<MouseWheel>",):
        root.bind_all(sequence, _on_wheel)
    root.bind_all("<FocusIn>", _on_focus)


def ignore_wheel(widget: tk.Misc) -> None:
    """Keep the wheel from changing a field somebody only passes over: it saves by itself."""
    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        widget.bind(sequence, lambda _event: "break")


class TickBox(tk.Label):
    """A box to tick with a click, Enter or Space."""

    def __init__(
        self,
        parent: tk.Misc,
        ticked: bool,
        command: Callable[[], object],
        surface: str = "surface",
    ) -> None:
        super().__init__(
            parent, bg=PALETTE[surface], cursor="hand2", takefocus=1,
            highlightthickness=1, highlightbackground=PALETTE[surface],
            highlightcolor=PALETTE["gold"], padx=SPACING["xs"], pady=SPACING["xs"],
        )  # fmt: skip
        self.ticked = ticked
        self._command = command
        self.set_ticked(ticked)
        for sequence in ("<Button-1>", "<Return>", "<space>"):
            self.bind(sequence, lambda _event: self.invoke())

    def set_ticked(self, ticked: bool) -> None:
        """Paint the box; it never changes by itself, only when its owner says so."""
        self.ticked = ticked
        self.configure(image=tick_image(self, ticked))

    def invoke(self) -> None:
        self.focus_set()
        self._command()


class Tags(tk.Frame):
    """Short words side by side, in as many lines as they need."""

    GAP = 4

    def __init__(
        self, parent: tk.Misc, texts: Iterable[str], fonts: Fonts, surface: str = "surface"
    ) -> None:
        super().__init__(parent, bg=PALETTE[surface], width=1, height=1)
        self.texts = list(texts)
        self._font = fonts["small"]
        self._tags = []
        for text in self.texts:
            tag = label(self, text, fonts, "small", "text", "surface_alt")
            tag.configure(
                padx=SPACING["sm"], highlightthickness=1, highlightbackground=PALETTE["border"]
            )
            self._tags.append(tag)
        self.bind("<Configure>", lambda event: self._arrange(event.width))
        self._arrange(round(140 * ui_scale(parent)))

    def _arrange(self, width: int) -> None:
        x = y = line = 0
        for tag, text in zip(self._tags, self.texts, strict=True):
            tag.configure(text=text)
            wide, high = min(tag.winfo_reqwidth(), width), tag.winfo_reqheight()
            edges = tag.winfo_reqwidth() - self._font.measure(text)
            tag.configure(text=clip_text(text, self._font, wide - edges))
            if x and x + wide > width:
                x, y = 0, y + line + self.GAP
            tag.place(x=x, y=y, width=wide)
            x, line = x + wide + self.GAP, high
        self.configure(height=max(y + line, 1))


@dataclass(frozen=True)
class Column:
    """One column of a `RowList`: a share of the width, or as wide as what it holds."""

    heading: str = ""
    share: int = 0


class Row:
    """One row of a `PickList`: the frames it is made of and what can be done to it."""

    def __init__(self, surface: str, *parts: tk.Misc) -> None:
        self.surface = surface  # the palette's name of the background it has right now
        self.parts = list(parts)
        self.key = ""  # what it is about, to find it again when the list is drawn again
        self.on_open: Callable[[], object] | None = None
        self.on_toggle: Callable[[], object] | None = None
        self.on_remove: Callable[[], object] | None = None
        self._resting = surface

    def paint(self, picked: bool) -> None:
        """Show whether it is the one the keys act on."""
        before = PALETTE[self.surface]
        self.surface = "surface_hover" if picked else self._resting
        for part in self.parts:
            _recolour(part, before, PALETTE[self.surface])


def _recolour(widget: tk.Misc, before: str, after: str) -> None:
    """Change the background of a widget, and of what is in it, wherever it was `before`."""
    for option in ("background", "highlightbackground"):
        # The colour of a button says what it does; only the edge around it is the row's.
        fixed = option == "background" and isinstance(widget, FlatButton)
        if not fixed and str(widget.cget(option)) == before:
            widget.configure({option: after})  # type: ignore[call-arg]
    for child in widget.winfo_children():
        _recolour(child, before, after)


class PickList(tk.Frame):
    """Rows of which one can be picked, with a click or the arrows, for the keys to act on.

    A double click or Enter opens it, Space ticks it and Del removes it, as far as the row
    allows. `enable_shortcuts` must have been called once on the root.
    """

    def __init__(self, parent: tk.Misc, edge: str = "surface") -> None:
        super().__init__(
            parent, bg=PALETTE["surface"], takefocus=0, highlightthickness=1,
            highlightbackground=PALETTE[edge], highlightcolor=PALETTE["gold"],
        )  # fmt: skip
        self.rows: list[Row] = []
        self.picked: Row | None = None
        self.bind("<FocusIn>", lambda _event: self._start())

    def offer(
        self,
        row: Row,
        key: str,
        on_open: Callable[[], object] | None = None,
        on_toggle: Callable[[], object] | None = None,
        on_remove: Callable[[], object] | None = None,
    ) -> None:
        """
        Let a row be picked, and say what the shortcuts do to it.

        Args:
            row: One of this list
            key: What it is about: the same one is picked when the list is drawn again
            on_open: A double click or Enter
            on_toggle: The space bar
            on_remove: The Del key
        """
        row.key, row.on_open, row.on_toggle, row.on_remove = key, on_open, on_toggle, on_remove
        if row not in self.rows:
            self.rows.append(row)
        self.configure(takefocus=1)

    def pick(self, row: Row | None) -> None:
        """Mark a row as the one the keys act on: the only one of the whole window."""
        for other in _all_in(self.winfo_toplevel(), PickList):
            if other.picked is not None and other.picked is not row:
                other.picked.paint(picked=False)
                other.picked = None
        if row is not None and self.picked is not row:
            row.paint(picked=True)
            self.picked = row
            area = _closest(row.parts[0], ScrollArea)
            if area is not None:
                area.reveal(row.parts[0])

    def pick_key(self, key: str) -> None:
        """Pick the row about something, if it is still there."""
        self.pick(next((row for row in self.rows if row.key == key), None))

    def move(self, step: int) -> None:
        """Pick the row above (-1) or below (1)."""
        if self.picked is None:
            self._start()
            return
        index = self.rows.index(self.picked) + step
        if 0 <= index < len(self.rows):
            self.pick(self.rows[index])

    def row_of(self, widget: tk.Misc) -> Row | None:
        """The row a widget is in, if it can be picked."""
        inside: tk.Misc | None = widget
        while inside is not None and inside is not self:
            for row in self.rows:
                if inside in row.parts:
                    return row
            inside = inside.master
        return None

    def _start(self) -> None:
        """Reached with the keyboard: there has to be a row to begin with."""
        if self.picked is None and self.rows:
            self.pick(self.rows[0])


def picked_keys(widget: tk.Misc) -> list[str]:
    """What is picked in each list inside a widget ("" for nothing), in order."""
    return ["" if each.picked is None else each.picked.key for each in _all_in(widget, PickList)]


def restore_picked(widget: tk.Misc, keys: list[str]) -> None:
    """Pick again, in the lists of a view drawn again, what was picked in the ones before."""
    lists = _all_in(widget, PickList)
    if len(lists) == len(keys):  # otherwise it is not the same view any more
        for each, key in zip(lists, keys, strict=True):
            if key:
                each.pick_key(key)


def _modal_elsewhere(widget: tk.Misc) -> bool:
    """Whether another window has to be closed before anything happens in this one."""
    try:
        modal = widget.grab_current()
    except KeyError:  # not one of ours: the open list of a combobox
        return True
    return modal is not None and modal is not widget.winfo_toplevel()


def _on_press(event: tk.Event[tk.Misc]) -> tuple[Row, tk.Misc] | None:
    """A click anywhere on a row picks it."""
    widget = event.widget
    # What was clicked may have drawn the list again, or opened a window, on its own.
    if not isinstance(widget, tk.Misc) or not widget.winfo_exists() or _modal_elsewhere(widget):
        return None
    rows = _closest(widget, PickList)
    row = None if rows is None else rows.row_of(widget)
    if rows is None or row is None:
        return None
    rows.pick(row)
    rows.focus_set()
    return row, widget


def _on_double_press(event: tk.Event[tk.Misc]) -> None:
    pressed = _on_press(event)
    if pressed is not None:
        row, widget = pressed
        # Twice on a button or a box is twice that button or that box.
        if row.on_open is not None and not isinstance(widget, (FlatButton, TickBox)):
            row.on_open()


def _on_key(event: tk.Event[tk.Misc]) -> None:
    widget = event.widget
    if not isinstance(widget, tk.Misc) or not widget.winfo_exists() or _modal_elsewhere(widget):
        return
    rows = _closest(widget, PickList)
    if rows is None and widget is widget.winfo_toplevel():
        # Nothing has the focus, as when the list was just drawn again: the marked row has it.
        rows = next((each for each in _all_in(widget, PickList) if each.picked), None)
    if rows is None:
        return
    if event.keysym in _ARROWS:
        rows.move(_ARROWS[event.keysym])
        rows.focus_set()
        return
    row = rows.picked
    if row is None:
        return
    if event.keysym in ("Delete", "BackSpace"):
        action = row.on_remove
    elif isinstance(widget, (FlatButton, TickBox)):
        return  # Enter and Space are for the button that has the focus
    else:
        action = row.on_toggle if event.keysym == "space" else row.on_open
    if action is not None:
        action()


_ARROWS = {"Up": -1, "Down": 1}


def enable_shortcuts(root: tk.Misc) -> None:
    """A click picks a row in any list; a double click and the keys act on the one picked."""
    root.bind_all("<Button-1>", _on_press)
    root.bind_all("<Double-Button-1>", _on_double_press)
    keys = ["<Up>", "<Down>", "<Return>", "<space>", "<Delete>"]
    if root.tk.call("tk", "windowingsystem") == "aqua":
        keys.append("<BackSpace>")  # what the key to delete is on a Mac
    for key in keys:
        root.bind_all(key, _on_key)


class GridRow(Row):
    """One row of a `RowList`: hands out the frame of each of its cells."""

    def __init__(self, grid: tk.Frame, number: int, columns: int, surface: str) -> None:
        back = tk.Frame(grid, bg=PALETTE[surface])
        back.grid(row=number, column=0, columnspan=columns, sticky="nsew")
        back.lower()
        super().__init__(surface, back)
        self._grid = grid
        self._number = number

    def cell(self, column: int) -> tk.Frame:
        """The frame of a cell, centred in the height of its row."""
        frame = tk.Frame(self._grid, bg=PALETTE[self.surface])
        frame.grid(
            row=self._number, column=column, sticky="ew", padx=SPACING["sm"], pady=SPACING["xs"]
        )
        self.parts.append(frame)
        return frame


class RowList(PickList):
    """A striped list of rows made of widgets, under headings that stay when it scrolls."""

    def __init__(self, parent: tk.Misc, fonts: Fonts, columns: Sequence[Column]) -> None:
        super().__init__(parent, edge="border")
        self.fonts = fonts
        self._columns = len(columns)
        self._count = 0
        height = fonts["section"].metrics("linespace") + 2 * SPACING["sm"]
        self._head = tk.Frame(self, bg=PALETTE["surface_alt"], height=height)
        self._head.pack(fill="x")
        self.area = ScrollArea(self, "surface")
        self.area.pack(fill="both", expand=True)
        self._grid = self.area.inner
        for index, column in enumerate(columns):
            if column.share:
                # The same unit for all: what a cell holds does not widen its column.
                self._grid.columnconfigure(index, weight=column.share, uniform="share")
            heading = label(self._head, column.heading, fonts, "section", "gold", "surface_alt")
            # An invisible row with the width of each column, for the heading to follow.
            # A column as wide as what it holds is never narrower than its heading.
            width = 1 if column.share else heading.winfo_reqwidth() + 2 * SPACING["sm"]
            ruler = tk.Frame(self._grid, bg=PALETTE["surface"], width=width, height=1)
            ruler.grid(row=0, column=index, sticky="ew")
            ruler.bind("<Configure>", self._follower(heading))

    @staticmethod
    def _follower(heading: tk.Label) -> Callable[[tk.Event[tk.Misc]], None]:
        def follow(event: tk.Event[tk.Misc]) -> None:
            heading.place(x=event.x + SPACING["sm"], rely=0.5, anchor="w")

        return follow

    def __len__(self) -> int:
        return self._count

    def add_row(self) -> GridRow:
        """Another row at the end; `offer` lets it be picked."""
        self._count += 1
        surface = "stripe" if self._count % 2 == 0 else "surface"
        return GridRow(self._grid, self._count, self._columns, surface)

    def hint(self, text: str) -> tk.Label:
        """What to do next, when there are no rows."""
        return empty_hint(self.area.canvas, text, self.fonts)
