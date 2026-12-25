"""The window to paste many participants at once.

The right ones go in; the wrong ones stay in the box, one per line, with the reason
under it, to be corrected there and tried again.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk

from invisible_friend.gui.controller import InputError
from invisible_friend.gui.dialogs import ThemedDialog
from invisible_friend.gui.theme import PALETTE, SPACING, Fonts
from invisible_friend.gui.widgets import label
from invisible_friend.i18n import Catalog
from invisible_friend.people_list import PeopleList, WrongLine

WRAP = 520
ROWS = 10  # of the box when the window opens
ROWS_WITH_REASONS = 6  # then, so that both lists fit on a small screen


class PasteDialog(ThemedDialog):
    """A box for the list. Enter adds a line, as in any text: only the button submits."""

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        on_submit: Callable[[str], PeopleList],
    ) -> None:
        """
        Build the dialog and show it.

        Args:
            on_submit: Called with the pasted text; adds whoever it can and returns
                what it read. An `InputError` means that nobody was added
        """
        super().__init__(parent, fonts, catalog, catalog.text("paste.title"))
        self.on_submit = on_submit
        label(self.body, self.t("paste.help"), fonts, "body", wrap=WRAP).pack(fill="x")
        label(self.body, self.t("paste.example"), fonts, "small", "text_muted", wrap=WRAP).pack(
            fill="x", pady=(SPACING["sm"], SPACING["md"])
        )
        holder, self.text = self._text_box(self.body, height=ROWS)
        holder.pack(fill="x")
        self.text.configure(undo=True)
        # A tab typed here is of little use; without this, the keyboard could not
        # leave the box to reach the buttons.
        self.text.bind("<Tab>", self._leave_box)

        # Shown only when there is something to say.
        self.result = tk.Frame(self.body, bg=PALETTE["bg"])
        self.summary = label(self.result, "", fonts, "section", wrap=WRAP)
        self.summary.pack(fill="x", pady=(SPACING["md"], SPACING["xs"]))
        self.reasons_holder, self.reasons = self._text_box(self.result, height=1)
        self.reasons.configure(fg=PALETTE["red_text"], state="disabled", takefocus=0)

        self._row = self.buttons(
            # "Close" and not "Cancel": whoever was already added stays added.
            (self.t("gui.close"), self.close, "secondary"),
            (self.t("paste.add"), self.submit, "success"),
        )
        self.present()
        self.text.focus_set()

    def _text_box(self, parent: tk.Misc, height: int) -> tuple[tk.Frame, tk.Text]:
        """A themed multi-line box, inside the frame that holds it and its scroll bar."""
        holder = tk.Frame(parent, bg=PALETTE["bg"])
        box = tk.Text(
            holder,
            width=58,
            height=height,
            wrap="word",
            font=self.fonts["body"],
            bg=PALETTE["surface"],
            fg=PALETTE["text"],
            insertbackground=PALETTE["gold"],
            relief="flat",
            padx=SPACING["md"],
            pady=SPACING["sm"],
            highlightthickness=1,
            highlightbackground=PALETTE["border"],
            highlightcolor=PALETTE["gold"],
        )
        bar = ttk.Scrollbar(
            holder, orient="vertical", command=box.yview, style="Santa.Vertical.TScrollbar"
        )
        box.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        return holder, box

    def _leave_box(self, _event: tk.Event[tk.Misc]) -> str:
        following = self.text.tk_focusNext()
        if following is not None:
            following.focus_set()
        return "break"

    def submit(self) -> None:
        """Add the right ones; close if that was everyone, or show what is left to correct."""
        try:
            pasted = self.on_submit(self.text.get("1.0", "end-1c"))
        except InputError as e:
            self._show(self.t(e.key, **e.values), "red_text", [])
            return
        if not pasted.wrong:
            self.close()
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", "\n".join(line.text for line in pasted.wrong))
        self.text.edit_reset()  # undoing would bring back the people already added
        self.text.mark_set("insert", "1.end")
        self.text.see("1.0")
        self.text.focus_set()
        summary = self.t("paste.left", count=len(pasted.wrong))
        if pasted.people:
            summary = f"{self.t('paste.added', count=len(pasted.people))} {summary}"
        self._show(summary, "text", pasted.wrong)

    def _show(self, summary: str, colour: str, wrong: list[WrongLine]) -> None:
        """What happened and, for each line left in the box, what is wrong with it."""
        self.summary.configure(text=summary, fg=PALETTE[colour])
        self.reasons.configure(state="normal")
        self.reasons.delete("1.0", "end")
        self.reasons.insert(
            "1.0",
            "\n".join(
                self.t("paste.line", line=number, reason=self.t(line.key, **line.values))
                for number, line in enumerate(wrong, start=1)
            ),
        )
        self.reasons.configure(state="disabled")
        if wrong:
            self.text.configure(height=ROWS_WITH_REASONS)
            self.reasons.configure(height=min(len(wrong), ROWS_WITH_REASONS))
            self.reasons_holder.pack(fill="x")
        else:
            self.reasons_holder.pack_forget()
        self.result.pack(fill="x", before=self._row)
