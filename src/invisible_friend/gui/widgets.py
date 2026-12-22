"""Shared building blocks: flat buttons, form fields, cards, tables and the Christmas header.

Everything takes its colours, fonts and paddings from `theme`.
"""

from __future__ import annotations

import math
import random
import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from invisible_friend.gui.theme import PALETTE, SPACING, Fonts, blend, ui_scale

# kind -> (background, hover background, text)
_BUTTON_COLOURS: dict[str, tuple[str, str, str]] = {
    "primary": ("red", "red_hover", "on_accent"),
    "success": ("green", "green_hover", "on_accent"),
    "gold": ("gold", "gold_hover", "on_gold"),
    "secondary": ("surface_alt", "surface_hover", "text"),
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
    ) -> None:
        background, hover, foreground = (PALETTE[key] for key in _BUTTON_COLOURS[kind])
        super().__init__(
            parent,
            text=text,
            bg=background,
            fg=foreground,
            font=fonts["button"],
            padx=SPACING["md"],
            pady=SPACING["sm"],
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


class NavItem(tk.Frame):
    """One entry of the sidebar: a gold bar when active, an icon and a label."""

    def __init__(
        self, parent: tk.Misc, icon: str, text: str, fonts: Fonts, command: Callable[[], None]
    ) -> None:
        super().__init__(parent, bg=PALETTE["surface"], cursor="hand2")
        self._command = command
        self.active = False
        self._marker = tk.Frame(self, bg=PALETTE["surface"], width=4)
        self._marker.pack(side="left", fill="y")
        self._icon = tk.Label(
            self, text=icon, font=fonts["nav_icon"], width=2, bg=PALETTE["surface"]
        )
        self._icon.pack(side="left", padx=(SPACING["md"], SPACING["sm"]), pady=SPACING["sm"])
        self._label = tk.Label(
            self, text=text, font=fonts["nav"], anchor="w", bg=PALETTE["surface"]
        )
        self._label.pack(side="left", fill="x", expand=True, pady=SPACING["sm"])
        for widget in (self, self._icon, self._label):
            widget.bind("<Button-1>", lambda _event: self._command())
            widget.bind("<Enter>", lambda _event: self._paint(hovering=True))
            widget.bind("<Leave>", lambda _event: self._paint(hovering=False))
        self._paint(hovering=False)

    def set_active(self, active: bool) -> None:
        """Highlight the entry of the view on screen."""
        self.active = active
        self._paint(hovering=False)

    def _paint(self, hovering: bool) -> None:
        background = PALETTE["surface_alt"] if self.active or hovering else PALETTE["surface"]
        self.configure(bg=background)
        self._marker.configure(bg=PALETTE["gold"] if self.active else background)
        self._icon.configure(bg=background, fg=PALETTE["gold"])
        self._label.configure(
            bg=background, fg=PALETTE["text"] if self.active else PALETTE["text_muted"]
        )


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


def empty_hint(tree: ttk.Treeview, text: str, fonts: Fonts) -> tk.Label:
    """What to do next, written over a list that has nobody in it yet."""
    hint = label(tree, text, fonts, "body", "text_muted", "surface", wrap=420)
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


class ChristmasHeader(tk.Canvas):
    """The banner: a night sky with falling snow, a twinkling garland and a present."""

    FLAKES = 55
    FRAME_MS = 50
    BULB_COLOURS = ("red_text", "gold", "green_text", "snow")

    def __init__(self, parent: tk.Misc, fonts: Fonts, title: str, subtitle: str) -> None:
        self._height = int(fonts["display"].metrics("linespace") * 3.2)
        super().__init__(
            parent,
            height=self._height,
            bg=PALETTE["sky_top"],
            highlightthickness=0,
            bd=0,
        )
        self._fonts = fonts
        self._title = title
        self._subtitle = subtitle
        self._random = random.Random()  # noqa: S311 - decorative snow, not a secret
        self._flakes: list[tuple[int, float, float]] = []
        self._snow_width = 0  # the width the flakes are spread over
        self._bulbs: list[int] = []
        self._frame = 0
        self._after_id: str | None = None
        self.bind("<Configure>", self._redraw)
        self._after_id = self.after(self.FRAME_MS, self._animate)

    def set_texts(self, title: str, subtitle: str) -> None:
        """Change the title and the line under it."""
        if (title, subtitle) == (self._title, self._subtitle):
            return
        self._title = title
        self._subtitle = subtitle
        self._redraw()

    def destroy(self) -> None:
        """Stop the snow before the canvas goes away."""
        if self._after_id is not None:
            self.after_cancel(self._after_id)
            self._after_id = None
        super().destroy()

    # -- drawing -------------------------------------------------------------

    def _redraw(self, _event: tk.Event[tk.Misc] | None = None) -> None:
        width = self.winfo_width()
        if width <= 1:
            return  # not laid out yet: <Configure> comes back with the real width
        height = self._height
        self.delete("scene")

        steps = 32
        for step in range(steps):
            colour = blend(PALETTE["sky_top"], PALETTE["sky_bottom"], step / (steps - 1))
            top = height * step / steps
            self.create_rectangle(
                0, top, width, top + height / steps + 1, fill=colour, outline="", tags="scene"
            )

        # Two soft snow hills along the bottom edge.
        self.create_oval(
            -width * 0.1, height - 16, width * 0.55, height + 60,
            fill=PALETTE["snow_hill"], outline="", tags="scene",
        )  # fmt: skip
        self.create_oval(
            width * 0.42, height - 12, width * 1.15, height + 60,
            fill=PALETTE["snow_hill"], outline="", tags="scene",
        )  # fmt: skip

        self._draw_garland(width)
        gift_size = height * 0.52
        self._draw_present(SPACING["xl"], height * 0.24, gift_size)

        text_x = SPACING["xl"] * 2 + gift_size
        self.create_text(
            text_x, height * 0.40, text=self._title, anchor="w",
            fill=PALETTE["gold"], font=self._fonts["display"], tags=("scene", "front"),
        )  # fmt: skip
        self.create_text(
            text_x + 2, height * 0.68, text=self._subtitle, anchor="w",
            fill=PALETTE["text"], font=self._fonts["body"], tags=("scene", "front"),
        )  # fmt: skip

        if not self._flakes:
            self._spawn_flakes(width, height)
        elif width != self._snow_width:
            # The window was resized: spread the same snow over the new width.
            for item, _, _ in self._flakes:
                x = self.coords(item)[0]
                self.move(item, x * width / self._snow_width - x, 0)
        self._snow_width = width
        self.tag_raise("flake")
        self.tag_raise("front")  # it snows behind the words, never over them

    def _draw_garland(self, width: int) -> None:
        """A pine garland hanging across the top, with coloured bulbs."""
        points: list[float] = []
        sag = 14
        for step in range(0, 41):
            x = width * step / 40
            points += [x, 4 + sag * math.sin(math.pi * (x % (width / 3)) / (width / 3))]
        self.create_line(*points, fill=PALETTE["pine"], width=3, smooth=True, tags="scene")
        self._bulbs = []
        count = max(6, width // 48)
        for index in range(count):
            x = width * (index + 0.5) / count
            y = 4 + sag * math.sin(math.pi * (x % (width / 3)) / (width / 3)) + 5
            colour = PALETTE[self.BULB_COLOURS[index % len(self.BULB_COLOURS)]]
            self._bulbs.append(
                self.create_oval(x - 4, y - 4, x + 4, y + 5, fill=colour, outline="", tags="scene")
            )

    def _draw_present(self, x: float, y: float, size: float) -> None:
        """A red present with a gold ribbon and bow."""
        lid = size * 0.22
        self.create_rectangle(
            x + size * 0.06, y + lid, x + size * 0.94, y + size,
            fill=PALETTE["red"], outline="", tags="scene",
        )  # fmt: skip
        self.create_rectangle(
            x, y + lid * 0.45, x + size, y + lid * 1.25,
            fill=PALETTE["red_deep"], outline="", tags="scene",
        )  # fmt: skip
        ribbon = size * 0.13
        centre = x + size / 2
        self.create_rectangle(
            centre - ribbon / 2, y + lid * 0.45, centre + ribbon / 2, y + size,
            fill=PALETTE["gold"], outline="", tags="scene",
        )  # fmt: skip
        self.create_rectangle(
            x + size * 0.06, y + size * 0.58, x + size * 0.94, y + size * 0.58 + ribbon,
            fill=PALETTE["gold"], outline="", tags="scene",
        )  # fmt: skip
        loop = size * 0.24
        top = y + lid * 0.45
        self.create_oval(
            centre - loop * 1.1, top - loop * 0.9, centre, top + loop * 0.1,
            outline=PALETTE["gold"], width=max(2, round(size / 18)), tags="scene",
        )  # fmt: skip
        self.create_oval(
            centre, top - loop * 0.9, centre + loop * 1.1, top + loop * 0.1,
            outline=PALETTE["gold"], width=max(2, round(size / 18)), tags="scene",
        )  # fmt: skip

    def _spawn_flakes(self, width: int, height: int) -> None:
        for _ in range(self.FLAKES):
            radius = self._random.choice((1, 1, 1.5, 2, 2.5))
            x = self._random.uniform(0, width)
            y = self._random.uniform(0, height)
            item = self.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                fill=PALETTE["snow"], outline="", tags="flake",
            )  # fmt: skip
            speed = 0.35 + radius * 0.35
            self._flakes.append((item, speed, self._random.uniform(0, math.tau)))

    # -- animation -----------------------------------------------------------

    def _animate(self) -> None:
        self._frame += 1
        width = max(self.winfo_width(), 1)
        for item, speed, phase in self._flakes:
            self.move(item, 0.35 * math.sin(self._frame / 18 + phase), speed)
            coords = self.coords(item)
            if coords and coords[1] > self._height:
                self.move(item, self._random.uniform(0, width) - coords[0], -self._height - 6)
        if self._frame % 12 == 0:
            self._twinkle()
        self._after_id = self.after(self.FRAME_MS, self._animate)

    def _twinkle(self) -> None:
        """Every few frames, alternate bulbs dim and light up again."""
        lit = (self._frame // 12) % 2
        for index, bulb in enumerate(self._bulbs):
            name = self.BULB_COLOURS[index % len(self.BULB_COLOURS)]
            dim = index % 2 == lit
            self.itemconfigure(
                bulb, fill=blend(PALETTE[name], PALETTE["sky_top"], 0.55) if dim else PALETTE[name]
            )
