"""The second step: when the presents are exchanged, how much to spend and what people want."""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import TYPE_CHECKING

from invisible_friend.gui.controller import InputError
from invisible_friend.gui.lists import ScrollArea, ignore_wheel
from invisible_friend.gui.theme import PALETTE, SPACING
from invisible_friend.gui.widgets import card, label, paragraph, split
from invisible_friend.i18n import Catalog
from invisible_friend.templates.email_template import EmailTemplate

if TYPE_CHECKING:
    from invisible_friend.gui.app import SantaApp

SAVE_DELAY_MS = 500  # after the last key: what is half written is not saved, nor complained about


class GiftView:
    """The date and the budget, saved as they are typed, beside the ideas of each person."""

    def __init__(self, app: SantaApp) -> None:
        self.app = app
        self._pending: str | None = None
        self._fields: list[ttk.Widget] = []

    def build(self, parent: tk.Frame) -> None:
        """Draw the view."""
        left, right = split(parent, 3, 5)
        self._form(left)
        self.app.wishes.build(right)

    def _form(self, parent: tk.Frame) -> None:
        app = self.app
        gift = app.controller.data.gift
        self.months = [app.t(f"months.{number}") for number in range(1, 13)]
        area = ScrollArea(parent)
        area.pack(fill="both", expand=True)
        panel = card(area.inner)
        panel.pack(fill="x")
        label(panel, app.t("gui.gift_title"), app.fonts, "title", "gold", "surface").pack(
            fill="x", pady=(0, SPACING["sm"])
        )

        self.day = tk.StringVar(panel, value=str(gift.exchange_day))
        self.month = tk.StringVar(panel, value=self.months[gift.exchange_month - 1])
        self.minimum = tk.StringVar(panel, value=str(gift.min_budget))
        self.maximum = tk.StringVar(
            panel, value="" if gift.max_budget is None else str(gift.max_budget)
        )
        self.no_max = tk.BooleanVar(panel, value=gift.max_budget is None)

        form = tk.Frame(panel, bg=PALETTE["surface"])
        form.pack(fill="x")
        form.columnconfigure((0, 1), weight=1, uniform="field")
        self.max_box = self._spinbox(form, self.maximum, 100000)
        month_box = ttk.Combobox(
            form, textvariable=self.month, values=self.months, state="readonly", width=11,
            style="Santa.TCombobox", font=app.fonts["body"],
        )  # fmt: skip
        for index, (key, field) in enumerate(
            (
                ("gui.field_day", self._spinbox(form, self.day, 31)),
                ("gui.field_month", month_box),
                ("gui.field_min", self._spinbox(form, self.minimum, 100000)),
                ("gui.field_max", self.max_box),
            )
        ):
            row, column = 2 * (index // 2), index % 2
            padx = (0, SPACING["md"]) if column == 0 else 0
            label(form, app.t(key), app.fonts, "section", "text", "surface").grid(
                row=row, column=column, sticky="w", padx=padx
            )
            field.grid(
                row=row + 1, column=column, sticky="ew", padx=padx,
                pady=(SPACING["xs"], SPACING["md"]),
            )  # fmt: skip
            ignore_wheel(field)
        no_max = ttk.Checkbutton(
            form, text=app.t("gui.no_max"), variable=self.no_max, style="Santa.TCheckbutton",
            command=self._sync_max_box,
        )  # fmt: skip
        no_max.grid(row=4, column=1, sticky="w")
        self._fields = [child for child in form.winfo_children() if isinstance(child, ttk.Widget)]
        self._sync_max_box()

        self.problem = paragraph(panel, "", app.fonts, "body", "red_text", "surface")
        self.problem.pack(fill="x", pady=(SPACING["sm"], 0))
        tk.Frame(panel, bg=PALETTE["border"], height=1).pack(fill="x", pady=SPACING["md"])
        label(panel, app.t("gui.gift_preview"), app.fonts, "section", "gold", "surface").pack(
            fill="x"
        )
        self.preview = paragraph(panel, "", app.fonts, "body", "text", "surface")
        self.preview.pack(fill="x", pady=(SPACING["xs"], 0))
        self._refresh_preview()
        for variable in (self.day, self.month, self.minimum, self.maximum, self.no_max):
            variable.trace_add("write", self._changed)

    def _spinbox(self, parent: tk.Frame, variable: tk.StringVar, top: int) -> ttk.Spinbox:
        return ttk.Spinbox(
            parent, from_=1, to=top, textvariable=variable, width=8, style="Santa.TSpinbox",
            font=self.app.fonts["body"],
        )  # fmt: skip

    def _sync_max_box(self) -> None:
        self.max_box.configure(state="disabled" if self.no_max.get() else "normal")

    def set_enabled(self, enabled: bool) -> None:
        """Lock the fields while something is being sent or read."""
        for field in self._fields:
            if field.winfo_exists():
                field.state(["!disabled" if enabled else "disabled"])  # type: ignore[no-untyped-call]
        if enabled and self._fields and self.max_box.winfo_exists():
            self._sync_max_box()

    def _refresh_preview(self) -> None:
        gift = self.app.controller.data.gift
        language = self.app.controller.data.language
        date = EmailTemplate.exchange_date(gift, language)
        lines = (
            Catalog(language).text("email.exchange", date=date),
            EmailTemplate.budget(gift, language),
        )
        self.preview.configure(text="\n".join(f"•  {line}" for line in lines))

    # -- saving --------------------------------------------------------------

    def _changed(self, *_trace: str) -> None:
        self._forget_pending()
        self._pending = self.app.root.after(SAVE_DELAY_MS, self.flush)

    def _forget_pending(self) -> None:
        if self._pending is not None:
            self.app.root.after_cancel(self._pending)
            self._pending = None

    def flush(self) -> str:
        """
        Save what was typed last, if anything; without it, do nothing.

        Returns:
            str: What is wrong with it, or "" (saved, or nothing to save)
        """
        if self._pending is None:
            return ""
        self._forget_pending()
        app, gift = self.app, self.app.controller.data.gift
        maximum = None if self.no_max.get() else self.maximum.get().strip() or None
        typed = (
            self.day.get().strip(), self.months.index(self.month.get()) + 1,
            self.minimum.get().strip(), maximum,
        )  # fmt: skip
        saved = (
            str(gift.exchange_day), gift.exchange_month, str(gift.min_budget),
            None if gift.max_budget is None else str(gift.max_budget),
        )  # fmt: skip
        problem = ""
        if typed != saved:
            try:
                app.controller.set_gift(*typed)
            except InputError as e:
                problem = app.t(e.key, **e.values)
            except Exception as e:  # noqa: BLE001 - shown to the user
                problem = app.explain(e)
            else:
                self._refresh_preview()
                app.refresh_header()  # the days left may have changed
                if typed[:2] != saved[:2]:
                    app.wishes.refresh()  # another date may be another exchange
                app.say(app.t("gui.saved"))
        self.problem.configure(text=problem)
        return problem
