"""The "Christmas night" look: palette, type scale, spacing and the ttk styles.

Every colour, font and padding the window uses comes from here. `TEXT_PAIRS`
lists each (text, background) pair the widgets combine, and the test suite
checks that every one of them clears the WCAG AA contrast minimum of 4.5:1.
"""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Literal

PALETTE: dict[str, str] = {
    # The night sky, lightening by layer.
    "sky_top": "#060E1A",
    "sky_bottom": "#173A63",
    "bg": "#0B1626",
    "surface": "#11223A",
    "surface_alt": "#1A3352",
    "surface_hover": "#22406A",
    "stripe": "#142A47",
    "border": "#2B4B74",
    # Snow.
    "text": "#F5F1E8",
    "text_muted": "#AEBBD0",
    "snow": "#FFFFFF",
    "snow_hill": "#D9E4F1",
    # Christmas accents.
    "gold": "#F4C95D",
    "gold_hover": "#F7D57E",
    "red": "#C8323A",
    "red_hover": "#B02A31",
    "red_deep": "#8E2430",
    "red_text": "#FF8A8A",
    "green": "#1E7F52",
    "green_hover": "#196B45",
    "green_text": "#5BE3A4",
    "pine": "#2E7D4F",
    # Text placed on an accent fill.
    "on_accent": "#FFFFFF",
    "on_gold": "#0B1626",
    "disabled": "#6F7E96",
}

# Every (text, background) pair the window draws. A pair that is not here is a
# pair the widgets must not use.
TEXT_PAIRS: tuple[tuple[str, str], ...] = tuple(
    (PALETTE[text], PALETTE[background])
    for text, background in (
        ("text", "bg"),
        ("text", "surface"),
        ("text", "surface_alt"),
        ("text", "surface_hover"),
        ("text", "stripe"),
        ("text", "red_deep"),
        ("text", "sky_top"),
        ("text", "sky_bottom"),
        ("text_muted", "bg"),
        ("text_muted", "surface"),
        ("text_muted", "surface_alt"),
        ("text_muted", "surface_hover"),
        ("text_muted", "stripe"),
        ("gold", "bg"),
        ("gold", "surface"),
        ("gold", "surface_alt"),
        ("gold", "surface_hover"),
        ("gold", "stripe"),
        ("gold", "sky_top"),
        ("red_text", "bg"),
        ("red_text", "surface"),
        ("red_text", "surface_alt"),
        ("red_text", "surface_hover"),
        ("red_text", "stripe"),
        ("green_text", "bg"),
        ("green_text", "surface"),
        ("green_text", "surface_alt"),
        ("green_text", "surface_hover"),
        ("green_text", "stripe"),
        ("on_accent", "red"),
        ("on_accent", "red_hover"),
        ("on_accent", "green"),
        ("on_accent", "green_hover"),
        ("on_gold", "gold"),
        ("on_gold", "gold_hover"),
    )
)

SPACING: dict[str, int] = {"xs": 4, "sm": 8, "md": 12, "lg": 18, "xl": 26}

# role -> (size in points, weight, family group)
_FONT_ROLES: dict[str, tuple[int, Literal["normal", "bold"], str]] = {
    "display": (24, "bold", "serif"),
    "title": (17, "bold", "serif"),
    "section": (11, "bold", "ui"),
    "body": (10, "normal", "ui"),
    "small": (9, "normal", "ui"),
    "button": (10, "bold", "ui"),
}

_FAMILIES: dict[str, tuple[str, ...]] = {
    "ui": ("Segoe UI", "SF Pro Text", "Helvetica Neue", "Ubuntu", "Cantarell", "DejaVu Sans"),
    "serif": ("Georgia", "Palatino Linotype", "Palatino", "DejaVu Serif", "Times New Roman"),
}


def _relative_luminance(colour: str) -> float:
    """WCAG relative luminance of a #RRGGBB colour."""
    channels = []
    for start in (1, 3, 5):
        value = int(colour[start : start + 2], 16) / 255
        channels.append(value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4)
    red, green, blue = channels
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(foreground: str, background: str) -> float:
    """WCAG contrast ratio, from 1 (identical) to 21 (black on white)."""
    a, b = _relative_luminance(foreground), _relative_luminance(background)
    return (max(a, b) + 0.05) / (min(a, b) + 0.05)


def blend(start: str, end: str, ratio: float) -> str:
    """The colour ``ratio`` of the way from ``start`` to ``end`` (the header's sky)."""
    mixed = (
        round(int(start[i : i + 2], 16) * (1 - ratio) + int(end[i : i + 2], 16) * ratio)
        for i in (1, 3, 5)
    )
    return "#" + "".join(f"{channel:02X}" for channel in mixed)


def ui_scale(widget: tk.Misc) -> float:
    """How much bigger than normal the system draws text: 1.5 on a display set to 150 %.

    Fonts are sized in points and grow by themselves; the sizes given in pixels
    (the window, the columns, where a paragraph wraps) have to be multiplied.
    """
    return max(1.0, widget.winfo_fpixels("1i") / 96)


class Fonts:
    """The type scale, built once a Tk root exists (listing font families needs one)."""

    def __init__(self, root: tk.Misc) -> None:
        available = set(tkfont.families(root))
        default = tkfont.nametofont("TkDefaultFont", root).actual("family")
        chosen = {
            group: next((family for family in options if family in available), default)
            for group, options in _FAMILIES.items()
        }
        self._fonts = {
            role: tkfont.Font(root, family=chosen[group], size=size, weight=weight)
            for role, (size, weight, group) in _FONT_ROLES.items()
        }

    def __getitem__(self, role: str) -> tkfont.Font:
        return self._fonts[role]


def tick_image(root: tk.Misc, ticked: bool, enabled: bool = True) -> str:
    """The name of the picture of a box to tick, drawn the first time it is asked for.

    'clam' marks a ticked box with a cross, which reads as "no". The picture belongs to
    the interpreter, so no widget has to keep it alive.
    """
    name = f"santa_tick_{'on' if ticked else 'off'}{'' if enabled else '_disabled'}"
    if name in root.tk.splitlist(root.tk.call("image", "names")):
        return name
    size = round(17 * ui_scale(root))
    line = size / 17
    fill = PALETTE["surface_alt" if enabled else "surface"]
    mark = PALETTE[("gold" if enabled else "disabled")]
    edge = mark if ticked else PALETTE["text_muted" if enabled else "disabled"]
    corners = [(0.24, 0.50), (0.42, 0.69), (0.77, 0.30)]
    strokes = list(zip(corners, corners[1:], strict=False)) if ticked else []

    def distance(x: float, y: float, start: tuple[float, float], end: tuple[float, float]) -> float:
        """From the middle of a pixel to a stroke."""
        (x1, y1), (x2, y2) = ((px * size, py * size) for px, py in (start, end))
        along = ((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / ((x2 - x1) ** 2 + (y2 - y1) ** 2)
        along = min(max(along, 0), 1)
        return math.hypot(x - x1 - along * (x2 - x1), y - y1 - along * (y2 - y1))

    def pixel(column: int, row: int) -> str:
        x, y = column + 0.5, row + 0.5
        if min(x, y, size - x, size - y) < line:
            return edge
        near = min((distance(x, y, *stroke) for stroke in strokes), default=float(size))
        return blend(fill, mark, min(max(line + 0.5 - near, 0), 1))

    rows = (" ".join(pixel(column, row) for column in range(size)) for row in range(size))
    root.tk.call("image", "create", "photo", name, "-width", size, "-height", size)
    root.tk.call(name, "put", " ".join(f"{{{row}}}" for row in rows))
    return name


def apply_ttk_styles(root: tk.Misc, fonts: Fonts) -> None:
    """
    Register the window's ttk styles (all prefixed ``Santa.``).

    'clam' is required: Windows' default 'vista' and macOS's 'aqua' ignore most
    colour settings, and a readonly Combobox takes its colours only from `map`.
    """
    style = ttk.Style(root)
    style.theme_use("clam")
    p = PALETTE

    style.configure(
        "Santa.Treeview",
        background=p["surface"],
        fieldbackground=p["surface"],
        foreground=p["text"],
        bordercolor=p["border"],
        lightcolor=p["surface"],
        darkcolor=p["surface"],
        borderwidth=0,
        rowheight=int(fonts["body"].metrics("linespace") * 2.1),
        font=fonts["body"],
    )
    style.map(
        "Santa.Treeview",
        background=[("selected", p["red_deep"])],
        foreground=[("selected", p["text"])],
    )
    style.configure(
        "Santa.Treeview.Heading",
        background=p["surface_alt"],
        foreground=p["gold"],
        bordercolor=p["border"],
        lightcolor=p["surface_alt"],
        darkcolor=p["surface_alt"],
        relief="flat",
        padding=(SPACING["sm"], SPACING["xs"]),
        font=fonts["section"],
    )
    style.map("Santa.Treeview.Heading", background=[("active", p["surface_hover"])])
    # The heading's padding less the margin cells already have: a cell starts right
    # below its title.
    style.configure("Santa.Treeview.Cell", padding=(SPACING["sm"] - 2, 0))

    for widget in ("TCombobox", "TSpinbox"):
        style.configure(
            f"Santa.{widget}",
            fieldbackground=p["surface_alt"],
            background=p["surface_alt"],
            foreground=p["text"],
            arrowcolor=p["gold"],
            bordercolor=p["border"],
            lightcolor=p["surface_alt"],
            darkcolor=p["surface_alt"],
            insertcolor=p["gold"],
            selectbackground=p["red_deep"],
            selectforeground=p["text"],
            padding=SPACING["xs"],
        )
        style.map(
            f"Santa.{widget}",
            fieldbackground=[("readonly", p["surface_alt"]), ("disabled", p["surface"])],
            foreground=[("readonly", p["text"]), ("disabled", p["disabled"])],
            background=[("active", p["surface_hover"]), ("readonly", p["surface_alt"])],
            arrowcolor=[("disabled", p["disabled"])],
            selectbackground=[("readonly", p["surface_alt"])],
            selectforeground=[("readonly", p["text"])],
        )
    # The dropdown list of a Combobox is a plain Tk Listbox.
    root.option_add("*TCombobox*Listbox.background", p["surface_alt"])
    root.option_add("*TCombobox*Listbox.foreground", p["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", p["red_deep"])
    root.option_add("*TCombobox*Listbox.selectForeground", p["text"])
    root.option_add("*TCombobox*Listbox.font", fonts["body"])

    if "Santa.tick" not in style.element_names():
        style.element_create(
            "Santa.tick", "image", tick_image(root, False),
            ("selected", "disabled", tick_image(root, True, enabled=False)),
            ("disabled", tick_image(root, False, enabled=False)),
            ("selected", tick_image(root, True)),
            sticky="w", width=round(17 * ui_scale(root)) + SPACING["xs"],
        )  # fmt: skip
    # One on a card (surface), one straight on the window or a dialog (bg).
    for name, surface in (("Santa.TCheckbutton", p["surface"]), ("Santa.Bg.TCheckbutton", p["bg"])):
        style.configure(
            name,
            background=surface,
            foreground=p["text"],
            focuscolor=p["gold"],
            padding=2,
            font=fonts["body"],
        )
        style.map(
            name, background=[("active", surface)], foreground=[("disabled", p["text_muted"])]
        )
        style.layout(
            name,
            [("Checkbutton.padding", {"sticky": "nswe", "children": [
                ("Santa.tick", {"side": "left", "sticky": ""}),
                ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                    ("Checkbutton.label", {"sticky": "nswe"}),
                ]}),
            ]})],
        )  # fmt: skip
    style.configure(
        "Santa.Horizontal.TProgressbar",
        troughcolor=p["surface_alt"],
        background=p["gold"],
        bordercolor=p["border"],
        lightcolor=p["gold"],
        darkcolor=p["gold"],
    )
    style.configure(
        "Santa.Vertical.TScrollbar",
        background=p["surface_alt"],
        troughcolor=p["surface"],
        bordercolor=p["surface"],
        arrowcolor=p["text_muted"],
        lightcolor=p["surface_alt"],
        darkcolor=p["surface_alt"],
    )
    style.map("Santa.Vertical.TScrollbar", background=[("active", p["surface_hover"])])
