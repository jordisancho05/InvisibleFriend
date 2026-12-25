"""Lists whose rows are ordinary widgets: a box to tick, words that wrap, buttons, tags.

A `ttk.Treeview` draws text only, so whatever could be done to a person used to need
selecting them first and finding the button afterwards. Here each row carries its own.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from tkinter import ttk

from invisible_friend.gui.theme import PALETTE, SPACING, Fonts, tick_image, ui_scale
from invisible_friend.gui.widgets import empty_hint, label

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
    return [float(area.canvas.yview()[0]) for area in _areas_in(widget)]


def restore_positions(widget: tk.Misc, positions: list[float]) -> None:
    """Leave the frames of a view drawn again where the ones before were."""
    areas = _areas_in(widget)
    if len(areas) == len(positions):  # otherwise it is not the same view any more
        for area, position in zip(areas, positions, strict=True):
            area.start_at(position)


def _areas_in(widget: tk.Misc) -> list[ScrollArea]:
    found = [widget] if isinstance(widget, ScrollArea) else []
    for child in widget.winfo_children():
        found += _areas_in(child)
    return found


def _area_of(widget: tk.Misc | None) -> ScrollArea | None:
    """The scrolling frame a widget is in, if any."""
    while widget is not None and not isinstance(widget, ScrollArea):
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
    area = _area_of(under)
    if area is not None:
        area.scroll(-2 if event.num == 4 or event.delta > 0 else 2)


def _on_focus(event: tk.Event[tk.Misc]) -> None:
    if isinstance(event.widget, tk.Misc):
        area = _area_of(event.widget)
        if area is not None:
            area.reveal(event.widget)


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
        for tag in self._tags:
            wide, high = min(tag.winfo_reqwidth(), width), tag.winfo_reqheight()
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
    """One row of a `RowList`: hands out the frame of each of its cells."""

    def __init__(self, grid: tk.Frame, number: int, columns: int, surface: str) -> None:
        self.surface = surface
        self._grid = grid
        self._number = number
        back = tk.Frame(grid, bg=PALETTE[surface])
        back.grid(row=number, column=0, columnspan=columns, sticky="nsew")
        back.lower()

    def cell(self, column: int) -> tk.Frame:
        """The frame of a cell, centred in the height of its row."""
        frame = tk.Frame(self._grid, bg=PALETTE[self.surface])
        frame.grid(
            row=self._number, column=column, sticky="ew", padx=SPACING["sm"], pady=SPACING["xs"]
        )
        return frame


class RowList(tk.Frame):
    """A striped list of rows made of widgets, under headings that stay when it scrolls."""

    def __init__(self, parent: tk.Misc, fonts: Fonts, columns: Sequence[Column]) -> None:
        super().__init__(parent, bg=PALETTE["border"], padx=1, pady=1)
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

    def add_row(self) -> Row:
        """Another row at the end."""
        self._count += 1
        surface = "stripe" if self._count % 2 == 0 else "surface"
        return Row(self._grid, self._count, self._columns, surface)

    def hint(self, text: str) -> tk.Label:
        """What to do next, when there are no rows."""
        return empty_hint(self.area.canvas, text, self.fonts)
