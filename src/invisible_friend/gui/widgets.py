"""Shared building blocks: flat buttons, words, form fields, cards and tables.

Everything takes its colours, fonts and paddings from `theme`.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import font as tkfont
from tkinter import ttk

from invisible_friend.gui.theme import PALETTE, SPACING, Fonts, ui_scale

# kind -> (background, hover background, text)
_BUTTON_COLOURS: dict[str, tuple[str, str, str]] = {
    "primary": ("red", "red_hover", "on_accent"),
    "success": ("green", "green_hover", "on_accent"),
    "gold": ("gold", "gold_hover", "on_gold"),
    "secondary": ("surface_alt", "surface_hover", "text"),
    "danger": ("surface_alt", "surface_hover", "red_text"),
}

# size -> (horizontal padding, vertical padding, font)
_BUTTON_SIZES: dict[str, tuple[str, str, str]] = {
    "small": ("sm", "xs", "small"),
    "normal": ("md", "sm", "button"),
    "big": ("xl", "md", "title"),
}


class FlatButton(tk.Label):
    """A flat, coloured button that looks the same on Windows, macOS and Linux.

    `tk.Button` ignores its background colour on macOS, where Aqua draws its own
    white button, which would leave light text on white there. A Label honours
    the colours everywhere, so it plays the button: click, Enter or Space.
    """

    def __init__(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], object],
        fonts: Fonts,
        kind: str = "secondary",
        surface: str = "bg",
        size: str = "normal",
    ) -> None:
        """
        Build the button.

        Args:
            kind: One of `_BUTTON_COLOURS`
            surface: The palette's name of the background it stands on
            size: "small" inside a list, "normal", or "big" for the one that sends the draw
        """
        padx, pady, role = _BUTTON_SIZES[size]
        background, hover, foreground = (PALETTE[key] for key in _BUTTON_COLOURS[kind])
        super().__init__(
            parent,
            text=text,
            bg=background,
            fg=foreground,
            font=fonts[role],
            padx=SPACING[padx],
            pady=SPACING[pady],
            cursor="hand2",
            takefocus=1,
            highlightthickness=2,
            highlightbackground=PALETTE[surface],
            highlightcolor=PALETTE["gold"],
        )
        self._background = background
        self._hover = hover
        self._foreground = foreground
        self._command = command
        self.enabled = True
        self.bind("<Enter>", lambda _event: self._paint(hovering=True))
        self.bind("<Leave>", lambda _event: self._paint(hovering=False))
        self.bind("<ButtonRelease-1>", self._on_click)
        self.bind("<Return>", self._on_key)
        self.bind("<space>", self._on_key)

    def _paint(self, hovering: bool) -> None:
        if self.enabled:
            self.configure(bg=self._hover if hovering else self._background, fg=self._foreground)
        else:
            self.configure(bg=PALETTE["surface"], fg=PALETTE["disabled"])

    def _on_click(self, event: tk.Event[tk.Misc]) -> None:
        # Released outside the button: the user changed their mind.
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        if inside:
            self.invoke()

    def _on_key(self, _event: tk.Event[tk.Misc]) -> None:
        self.invoke()

    def invoke(self) -> None:
        """Run the command, unless the button is disabled."""
        if self.enabled:
            self._command()

    def set_enabled(self, enabled: bool) -> None:
        """Grey the button out (and ignore clicks) or bring it back."""
        self.enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._paint(hovering=False)


def card(parent: tk.Misc) -> tk.Frame:
    """A raised panel for a form or a summary."""
    return tk.Frame(
        parent,
        bg=PALETTE["surface"],
        padx=SPACING["lg"],
        pady=SPACING["lg"],
        highlightthickness=1,
        highlightbackground=PALETTE["border"],
    )


def split(parent: tk.Misc, left: int, right: int) -> tuple[tk.Frame, tk.Frame]:
    """Two columns that share the width in a fixed proportion, whatever they hold."""
    grid = tk.Frame(parent, bg=PALETTE["bg"])
    grid.pack(fill="both", expand=True)
    grid.rowconfigure(0, weight=1)
    sides = []
    for column, share in enumerate((left, right)):
        grid.columnconfigure(column, weight=share, uniform="side")
        side = tk.Frame(grid, bg=PALETTE["bg"])
        gap = (0, SPACING["lg"]) if column == 0 else 0
        side.grid(row=0, column=column, sticky="nsew", padx=gap)
        side.pack_propagate(False)  # its size is the window's to say
        sides.append(side)
    return sides[0], sides[1]


def label(
    parent: tk.Misc,
    text: str,
    fonts: Fonts,
    role: str = "body",
    colour: str = "text",
    surface: str = "bg",
    wrap: int = 0,
) -> tk.Label:
    """A themed label; `wrap` (pixels at 100 % scaling) turns it into a paragraph."""
    return tk.Label(
        parent,
        text=text,
        font=fonts[role],
        fg=PALETTE[colour],
        bg=PALETTE[surface],
        wraplength=round(wrap * ui_scale(parent)),
        justify="left",
        anchor="w",
    )


def paragraph(
    parent: tk.Misc,
    text: str,
    fonts: Fonts,
    role: str = "body",
    colour: str = "text",
    surface: str = "bg",
) -> tk.Label:
    """A themed label that wraps at whatever width it is given, now and after a resize."""
    words = label(parent, text, fonts, role, colour, surface)
    # One character wide: it takes the room there is and never pushes for more.
    words.configure(width=1)
    border = 2 * (int(str(words.cget("bd"))) + int(str(words.cget("padx"))))
    words.bind(
        "<Configure>", lambda event: words.configure(wraplength=max(event.width - border, 1))
    )
    return words


def clip_text(text: str, font: tkfont.Font, width: int) -> str:
    """The text, or as much of it as fits in `width` pixels and an ellipsis."""
    if font.measure(text) <= width:
        return text
    clipped = text
    while clipped and font.measure(f"{clipped}…") > width:
        clipped = clipped[:-1]
    return f"{clipped.rstrip()}…"


def entry(parent: tk.Misc, variable: tk.StringVar, fonts: Fonts, show: str = "") -> tk.Entry:
    """A themed text field."""
    return tk.Entry(
        parent,
        textvariable=variable,
        show=show,
        font=fonts["body"],
        bg=PALETTE["surface_alt"],
        fg=PALETTE["text"],
        insertbackground=PALETTE["gold"],
        selectbackground=PALETTE["red_deep"],
        selectforeground=PALETTE["text"],
        disabledbackground=PALETTE["surface"],
        disabledforeground=PALETTE["disabled"],
        relief="flat",
        bd=6,
        highlightthickness=1,
        highlightbackground=PALETTE["border"],
        highlightcolor=PALETTE["gold"],
    )


def table(
    parent: tk.Misc,
    columns: list[tuple[str, str, int]],
    height: int = 10,
    expand: bool = True,
) -> ttk.Treeview:
    """A striped, themed list with a scrollbar; `columns` are (id, heading, width)."""
    frame = tk.Frame(parent, bg=PALETTE["border"], padx=1, pady=1)
    frame.pack(fill="both" if expand else "x", expand=expand)
    tree = ttk.Treeview(
        frame,
        columns=[column for column, _, _ in columns],
        show="headings",
        style="Santa.Treeview",
        selectmode="browse",
        height=height,
    )
    scale = ui_scale(parent)
    for column, heading, width in columns:
        tree.heading(column, text=heading, anchor="w")
        tree.column(column, width=round(width * scale), anchor="w", stretch=True)
    tree.tag_configure("odd", background=PALETTE["stripe"])
    tree.tag_configure("even", background=PALETTE["surface"])
    scrollbar = ttk.Scrollbar(
        frame, orient="vertical", command=tree.yview, style="Santa.Vertical.TScrollbar"
    )
    tree.configure(yscrollcommand=scrollbar.set)
    scrollbar.pack(side="right", fill="y")
    tree.pack(side="left", fill="both", expand=True)
    return tree


def empty_hint(parent: tk.Misc, text: str, fonts: Fonts) -> tk.Label:
    """What to do next, written over a list that has nobody in it yet."""
    hint = label(parent, text, fonts, "body", "text_muted", "surface", wrap=420)
    hint.configure(justify="center")
    hint.place(relx=0.5, rely=0.45, anchor="center")
    return hint


def gift_icon(master: tk.Misc, size: int = 32) -> tk.PhotoImage:
    """A small wrapped present for the window and taskbar icon, drawn pixel by pixel."""
    image = tk.PhotoImage(master=master, width=size, height=size)
    s = size / 32

    def box(colour: str, x1: float, y1: float, x2: float, y2: float) -> None:
        image.put(colour, to=(round(x1 * s), round(y1 * s), round(x2 * s), round(y2 * s)))

    box(PALETTE["red"], 4, 13, 28, 30)  # the box
    box(PALETTE["red_deep"], 3, 9, 29, 14)  # the lid
    box(PALETTE["gold"], 14, 9, 18, 30)  # vertical ribbon
    box(PALETTE["gold"], 4, 19, 28, 22)  # horizontal ribbon
    box(PALETTE["gold"], 8, 3, 14, 9)  # bow, left loop
    box(PALETTE["gold"], 18, 3, 24, 9)  # bow, right loop
    box(PALETTE["gold_hover"], 14, 5, 18, 9)  # knot
    return image
