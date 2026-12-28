"""The guided tour: walks through the window step by step.

A floating card in the bottom-right corner explains each step while the window
opens it behind the card. "Continue" goes to the next step and "Skip
tutorial" ends it; either way the controller remembers that the tour was seen,
so it only opens by itself on the first start (Settings can replay it).
"""

from __future__ import annotations

import tkinter as tk
from typing import TYPE_CHECKING

from invisible_friend.exceptions import InvisibleFriendError
from invisible_friend.gui.theme import PALETTE, SPACING
from invisible_friend.gui.widgets import FlatButton, label
from invisible_friend.utils.logger import get_logger

if TYPE_CHECKING:
    from invisible_friend.gui.app import SantaApp

logger = get_logger(__name__)

# (step to open, catalogue key prefix); None keeps the one on screen.
STEPS: tuple[tuple[str | None, str], ...] = (
    (None, "welcome"),
    ("people", "people"),
    ("gift", "gift"),
    ("draw", "draw"),
    (None, "events"),
    (None, "settings"),
    ("people", "done"),
)


class GuidedTour:
    """One run of the tour over a `SantaApp`."""

    def __init__(self, app: SantaApp) -> None:
        self.app = app
        self.index = 0
        self.card: tk.Frame | None = None

    @property
    def active(self) -> bool:
        """Whether the card is on screen."""
        return self.card is not None

    def start(self) -> None:
        """Begin at the welcome step."""
        self.index = 0
        self.refresh()

    def refresh(self) -> None:
        """Open what the step explains and draw its card (again, e.g. in a new language)."""
        view, key = STEPS[self.index]
        if view is not None:
            self.app.show(view)
        if self.card is not None:
            self.card.destroy()

        t = self.app.t
        fonts = self.app.fonts
        card = tk.Frame(
            self.app.root,
            bg=PALETTE["surface"],
            padx=SPACING["lg"],
            pady=SPACING["lg"],
            highlightthickness=2,
            highlightbackground=PALETTE["gold"],
        )
        step = t("tour.step", n=self.index + 1, total=len(STEPS))
        label(card, step, fonts, "small", "text_muted", "surface").pack(fill="x")
        label(card, t(f"tour.{key}_title"), fonts, "title", "gold", "surface").pack(
            fill="x", pady=(SPACING["xs"], 0)
        )
        label(card, t(f"tour.{key}_body"), fonts, "body", "text", "surface", wrap=380).pack(
            fill="x", pady=(SPACING["sm"], 0)
        )
        row = tk.Frame(card, bg=PALETTE["surface"])
        row.pack(fill="x", pady=(SPACING["md"], 0))
        last = self.index == len(STEPS) - 1
        FlatButton(
            row, t("tour.finish" if last else "tour.continue"), self.next, fonts, "gold", "surface"
        ).pack(side="right")
        if not last:
            FlatButton(row, t("tour.skip"), self.finish, fonts, "secondary", "surface").pack(
                side="right", padx=(0, SPACING["sm"])
            )
        above = -self.app.footer.winfo_reqheight() - SPACING["sm"]
        card.place(relx=1.0, rely=1.0, x=-SPACING["xl"], y=above, anchor="se")
        card.lift()
        self.card = card

    def next(self) -> None:
        """Go to the next step, or finish after the last one."""
        if self.index >= len(STEPS) - 1:
            self.finish()
            return
        self.index += 1
        self.refresh()

    def finish(self) -> None:
        """Close the card and remember the tour was seen (finished or skipped)."""
        if self.card is not None:
            self.card.destroy()
            self.card = None
        self.app.tour = None
        try:
            self.app.controller.mark_tutorial_done()
        except InvisibleFriendError as e:
            # Nothing to bother anybody with: the tour opens once more next time.
            logger.warning("Could not note that the tour was seen: %s", e)
