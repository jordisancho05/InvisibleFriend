"""The top of the window: a snowy Christmas night with the event and the three steps.

The banner moves (snow, garland) but nothing in it has to be read in a hurry: the snow
falls behind the words, the buttons and the tabs.
"""

from __future__ import annotations

import math
import random
import tkinter as tk
from collections.abc import Callable, Sequence

from invisible_friend.gui.theme import PALETTE, SPACING, Fonts, blend, ui_scale
from invisible_friend.gui.widgets import FlatButton, clip_text

# How a step stands -> (mark, colour). Shared by the tabs and the list before sending.
STATE_MARKS: dict[str, tuple[str, str]] = {
    "done": ("✔", "green_text"),
    "todo": ("○", "gold"),
    "missing": ("⚠", "red_text"),
}


def draw_present(canvas: tk.Canvas, x: float, y: float, size: float, tag: str = "scene") -> None:
    """A red present with a gold ribbon and bow."""
    lid = size * 0.22
    top = y + lid * 0.45
    ribbon = size * 0.13
    centre = x + size / 2

    def box(colour: str, x1: float, y1: float, x2: float, y2: float) -> None:
        canvas.create_rectangle(x1, y1, x2, y2, fill=PALETTE[colour], outline="", tags=tag)

    box("red", x + size * 0.06, y + lid, x + size * 0.94, y + size)
    box("red_deep", x, top, x + size, y + lid * 1.25)
    box("gold", centre - ribbon / 2, top, centre + ribbon / 2, y + size)
    box("gold", x + size * 0.06, y + size * 0.58, x + size * 0.94, y + size * 0.58 + ribbon)
    loop = size * 0.24
    for left in (centre - loop * 1.1, centre):
        canvas.create_oval(
            left, top - loop * 0.9, left + loop * 1.1, top + loop * 0.1,
            outline=PALETTE["gold"], width=max(2, round(size / 18)), tags=tag,
        )  # fmt: skip


def present_picture(parent: tk.Misc, size: int, surface: str = "bg") -> tk.Canvas:
    """The present on its own, `size` pixels wide at 100 % scaling."""
    side = round(size * ui_scale(parent))
    bow = round(side * 0.14)  # what the bow sticks out over the lid
    canvas = tk.Canvas(
        parent, width=side, height=side + bow, bg=PALETTE[surface], highlightthickness=0, bd=0
    )
    draw_present(canvas, 0, bow, side)
    return canvas


class TabItem(tk.Frame):
    """One of the three steps: its name and, under it, how it stands."""

    def __init__(
        self, parent: tk.Misc, title: str, fonts: Fonts, command: Callable[[], None]
    ) -> None:
        super().__init__(parent, cursor="hand2", takefocus=1, highlightthickness=2)
        self._command = command
        self._fonts = fonts
        self._text = ""
        self.active = False
        self._bar = tk.Frame(self, height=round(4 * ui_scale(parent)))
        self._bar.pack(fill="x")
        self._title = tk.Label(self, text=title, font=fonts["title"], anchor="w")
        self._title.pack(fill="x", padx=SPACING["lg"], pady=(SPACING["sm"], 0))
        self._row = tk.Frame(self)
        self._row.pack(fill="x", padx=SPACING["lg"], pady=(0, SPACING["md"]))
        self._mark = tk.Label(self._row, font=fonts["section"])
        self._mark.pack(side="left")
        # One character wide: the words take the room there is and never ask for more.
        self._state = tk.Label(self._row, font=fonts["body"], anchor="w", width=1)
        self._state.pack(side="left", fill="x", expand=True, padx=(SPACING["xs"], 0))
        self._state.bind("<Configure>", lambda _event: self._clip())
        for widget in (self, self._bar, self._title, self._row, self._mark, self._state):
            widget.bind("<Button-1>", lambda _event: self._command())
            widget.bind("<Enter>", lambda _event: self._paint(hovering=True))
            widget.bind("<Leave>", lambda _event: self._paint(hovering=False))
        self.bind("<Return>", lambda _event: self._command())
        self.bind("<space>", lambda _event: self._command())
        self.set_state("todo", "")
        self._paint(hovering=False)

    @property
    def state_text(self) -> str:
        """The whole line under the title, even when only part of it fits."""
        return self._text

    def set_state(self, state: str, text: str) -> None:
        """Say how the step stands: "done", "todo" or "missing", and in words."""
        mark, colour = STATE_MARKS[state]
        self._text = text
        self._mark.configure(text=mark, fg=PALETTE[colour])
        self._clip()

    def set_active(self, active: bool) -> None:
        """Highlight the step on screen."""
        self.active = active
        self._paint(hovering=False)

    def _clip(self) -> None:
        width = self._state.winfo_width()
        fits = clip_text(self._text, self._fonts["body"], width) if width > 1 else self._text
        self._state.configure(text=fits)

    def _paint(self, hovering: bool) -> None:
        colour = "bg" if self.active else "surface_alt" if hovering else "surface"
        background = PALETTE[colour]
        self.configure(
            bg=background, highlightbackground=background, highlightcolor=PALETTE["gold"]
        )
        self._bar.configure(bg=PALETTE["gold"] if self.active else background)
        self._row.configure(bg=background)
        self._mark.configure(bg=background)
        self._title.configure(bg=background, fg=PALETTE["gold" if self.active else "text"])
        self._state.configure(bg=background, fg=PALETTE["text" if self.active else "text_muted"])


class ChristmasHeader(tk.Canvas):
    """A night sky with falling snow, a twinkling garland, a present and the way around.

    The event on screen, the settings and the tabs are widgets laid on the canvas, over
    the snow that lies on the ground.
    """

    FLAKES = 60
    FRAME_MS = 50
    BULB_COLOURS = ("red_text", "gold", "green_text", "snow")
    GARLAND = 26  # pixels at the top kept for the garland
    TAB_GAP = 14

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        title: str,
        tabs: Sequence[tuple[str, str]],
        on_tab: Callable[[str], None],
        on_event: Callable[[], object],
        settings: str,
        on_settings: Callable[[], object],
    ) -> None:
        """
        Build the banner.

        Args:
            title: The app's name, in gold
            tabs: (id, words) of each step
            on_tab: Called with the id of the step picked
            on_event: Called to see the events or change to another
            settings: Words of the settings button
            on_settings: Called to open the settings
        """
        super().__init__(parent, bg=PALETTE["sky_top"], highlightthickness=0, bd=0)
        self._fonts = fonts
        self._title = title
        self._event = ""
        self._when = ""
        self._random = random.Random()  # noqa: S311 - decorative snow, not a secret
        self._flakes: list[tuple[int, float, float]] = []
        self._snow_width = 0  # the width the flakes are spread over
        self._bulbs: list[int] = []
        self._frame = 0
        self._after_id: str | None = None

        # Their border is their own colour: any other would be a frame on the sky.
        self.event_button = FlatButton(self, "", on_event, fonts, surface="surface_alt")
        self.settings_button = FlatButton(self, settings, on_settings, fonts, surface="surface_alt")
        self.tabs = {
            tab: TabItem(self, text, fonts, self._opener(on_tab, tab)) for tab, text in tabs
        }
        self._event_window = self.create_window(0, 0, window=self.event_button, anchor="nw")
        self._settings_window = self.create_window(0, 0, window=self.settings_button, anchor="ne")
        self._tab_windows = [
            self.create_window(0, 0, window=tab, anchor="nw") for tab in self.tabs.values()
        ]

        self.update_idletasks()  # the buttons and tabs know their height now
        gap = SPACING["sm"]
        self._title_height = fonts["display"].metrics("linespace")
        self._event_top = self.GARLAND + self._title_height + gap
        self._tabs_top = (
            self._event_top + self.settings_button.winfo_reqheight() + SPACING["md"] + gap // 2
        )
        self._tab_height = max(tab.winfo_reqheight() for tab in self.tabs.values())
        self._height = self._tabs_top + self._tab_height
        self.configure(height=self._height)
        self.bind("<Configure>", self._redraw)
        self._after_id = self.after(self.FRAME_MS, self._animate)

    @staticmethod
    def _opener(on_tab: Callable[[str], None], tab: str) -> Callable[[], None]:
        return lambda: on_tab(tab)

    def set_event(self, name: str, when: str) -> None:
        """Say which event is open and how long it is until its exchange."""
        if (name, when) != (self._event, self._when):
            self._event, self._when = name, when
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
        self.delete("scene")
        self._draw_sky(width)
        self._draw_garland(width)
        size = self._tabs_top - self.GARLAND - SPACING["lg"]
        bow = size * 0.12
        draw_present(self, SPACING["xl"], self.GARLAND + bow, size - bow)
        self._place_words(width, SPACING["xl"] + size + SPACING["lg"])
        self._place_tabs(width)

        if not self._flakes:
            self._spawn_flakes(width, self._height)
        elif width != self._snow_width:
            # The window was resized: spread the same snow over the new width.
            for item, _, _ in self._flakes:
                x = self.coords(item)[0]
                self.move(item, x * width / self._snow_width - x, 0)
        self._snow_width = width
        self.tag_raise("flake")
        self.tag_raise("front")  # it snows behind the words, never over them

    def _draw_sky(self, width: int) -> None:
        """The night, lighter towards the ground, and the snow the tabs stand on."""
        height, steps = self._height, 32
        for step in range(steps):
            colour = blend(PALETTE["sky_top"], PALETTE["sky_bottom"], step / (steps - 1))
            top = height * step / steps
            self.create_rectangle(
                0, top, width, top + height / steps + 1, fill=colour, outline="", tags="scene"
            )
        ground = self._tabs_top + self._tab_height * 0.25
        for left, right, top in ((-0.12, 0.58, ground), (0.4, 1.15, ground + 8)):
            self.create_oval(
                width * left, top, width * right, top + self._tab_height * 3,
                fill=PALETTE["snow_hill"], outline="", tags="scene",
            )  # fmt: skip

    def _place_words(self, width: int, left: float) -> None:
        """The name of the app and, under it, the event and how long is left."""
        self.create_text(
            left, self.GARLAND + self._title_height / 2, text=self._title, anchor="w",
            fill=PALETTE["gold"], font=self._fonts["display"], tags=("scene", "front"),
        )  # fmt: skip
        right = width - SPACING["xl"]
        self.coords(self._settings_window, right, self._event_top)
        font = self._fonts["button"]
        gap = SPACING["md"]
        # A long name gives way to the line that says how long is left.
        room = right - left - self.settings_button.winfo_reqwidth() - 4 * gap
        room -= self._fonts["body"].measure(self._when)
        arrow = "  ▾"
        name = clip_text(self._event, font, max(int(room) - font.measure(arrow), 80))
        self.event_button.configure(text=f"{name}{arrow}")
        self.coords(self._event_window, left, self._event_top)
        self.create_text(
            left + self.event_button.winfo_reqwidth() + gap,
            self._event_top + self.event_button.winfo_reqheight() / 2,
            text=self._when, anchor="w",
            fill=PALETTE["text"], font=self._fonts["body"], tags=("scene", "front"),
        )  # fmt: skip

    def _place_tabs(self, width: int) -> None:
        """The three steps, equally wide, from one side to the other."""
        count = len(self._tab_windows)
        margin, gap = SPACING["xl"], self.TAB_GAP
        each = (width - 2 * margin - gap * (count - 1)) / count
        for index, window in enumerate(self._tab_windows):
            self.coords(window, margin + index * (each + gap), self._tabs_top)
            self.itemconfigure(window, width=max(1, int(each)), height=self._tab_height)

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
