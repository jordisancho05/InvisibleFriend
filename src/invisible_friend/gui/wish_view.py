"""The ideas panel: who was asked what they would like, and what they answered.

Only widgets: the work is `WishDesk`'s. It borrows the main window's pieces (the
progress bar, the background jobs) instead of repeating them.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import TYPE_CHECKING

from invisible_friend.exceptions import WishesDamagedError, WishesUnreadableError
from invisible_friend.gui.controller import BatchResult, mask_email
from invisible_friend.gui.dialogs import ConfirmDialog, RecipientsDialog, ThemedDialog
from invisible_friend.gui.lists import Column, RowList
from invisible_friend.gui.theme import PALETTE, SPACING, Fonts
from invisible_friend.gui.widgets import FlatButton, label, paragraph
from invisible_friend.gui.wish_desk import WishDesk, WishRow
from invisible_friend.i18n import Catalog
from invisible_friend.wishes import Answers

if TYPE_CHECKING:
    from invisible_friend.gui.app import SantaApp


class WishDialog(ThemedDialog):
    """What one person wrote, and the text whoever gives to them will read."""

    def __init__(
        self,
        parent: tk.Misc,
        fonts: Fonts,
        catalog: Catalog,
        name: str,
        answers: Answers,
        on_save: Callable[[str], bool] | None,
        on_restore: Callable[[], bool] | None,
    ) -> None:
        """
        Build the dialog and show it.

        Args:
            name: Whose ideas they are
            answers: Their messages and the organiser's correction
            on_save: Called with the corrected text, says whether it could be kept; None once
                the ideas are locked
            on_restore: Called to drop the correction, the same way; None once they are locked
        """
        super().__init__(parent, fonts, catalog, catalog.text("wishes.dialog_title", name=name))
        self.on_save = on_save
        self.on_restore = on_restore
        self.before = "\n\n".join(answers.texts())

        self._title("wishes.dialog_wrote")
        wrote = "\n\n".join(
            self.t(
                "wishes.dialog_message", day=message.when.day, month=message.when.month,
                hour=message.when.hour, minute=message.when.minute,
            )
            + "\n"
            + (message.text or self.t("wishes.dialog_only_files"))
            for message in answers.messages
        )  # fmt: skip
        self.wrote = self._text_box(wrote or self.t("wishes.dialog_nothing"), 7, "surface")
        self.wrote.configure(state="disabled")
        if any(message.files for message in answers.messages):
            label(self.body, self.t("wishes.dialog_files"), fonts, "small", "gold", wrap=460).pack(
                fill="x", pady=(SPACING["xs"], 0)
            )

        self._title("wishes.dialog_reads")
        self.text = self._text_box(self.before, 6, "surface_alt")
        if on_save is None or on_restore is None:
            self.text.configure(state="disabled")
            label(self.body, self.t("wishes.locked"), fonts, "small", "text_muted", wrap=460).pack(
                fill="x", pady=(SPACING["xs"], 0)
            )
            self.buttons((self.t("gui.close"), self.close, "secondary"))
        else:
            label(
                self.body, self.t("wishes.dialog_note"), fonts, "small", "text_muted", wrap=460
            ).pack(fill="x", pady=(SPACING["xs"], 0))
            specs: list[tuple[str, Callable[[], object], str]] = [
                (self.t("gui.cancel"), self.close, "secondary"),
                (self.t("gui.save"), self.save, "success"),
            ]
            if answers.correction is not None:
                specs.insert(1, (self.t("wishes.restore"), self.restore, "secondary"))
            self.buttons(*specs)
        self.present()
        self.text.focus_set()

    def _title(self, key: str) -> None:
        label(self.body, self.t(key), self.fonts, "section", "gold").pack(
            fill="x", pady=(SPACING["sm"], SPACING["xs"])
        )

    def _text_box(self, text: str, height: int, surface: str) -> tk.Text:
        """A text area with its scrollbar: some people write a lot."""
        frame = tk.Frame(self.body, bg=PALETTE["border"], padx=1, pady=1)
        frame.pack(fill="both", expand=True)
        box = tk.Text(
            frame, width=58, height=height, wrap="word", font=self.fonts["body"],
            bg=PALETTE[surface], fg=PALETTE["text"], insertbackground=PALETTE["gold"],
            selectbackground=PALETTE["red_deep"], selectforeground=PALETTE["text"],
            relief="flat", padx=SPACING["md"], pady=SPACING["sm"], undo=True,
        )  # fmt: skip
        scrollbar = ttk.Scrollbar(
            frame, orient="vertical", command=box.yview, style="Santa.Vertical.TScrollbar"
        )
        box.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        box.pack(side="left", fill="both", expand=True)
        box.insert("1.0", text)
        box.edit_reset()  # undoing never empties the box
        return box

    def save(self) -> None:
        """Keep the new wording; the same text is no correction. If it fails, it stays here."""
        text = self.text.get("1.0", "end").strip()
        if self.on_save is None or text == self.before.strip() or self.on_save(text):
            self.close()

    def restore(self) -> None:
        if self.on_restore is None or self.on_restore():
            self.close()


# How each state is coloured: who still has to answer stays in the background.
STATE_COLOURS = {"ideas": "green_text", "unsure": "gold", "none": "text_muted", "empty": "gold"}


class WishView:
    """The ideas beside the gift's details, and the reading of replies right before the draw."""

    def __init__(self, app: SantaApp) -> None:
        self.app = app
        self.desk = WishDesk(app.controller)
        self.rows: list[WishRow] = []
        self.parent: tk.Frame | None = None
        self.switch: tk.BooleanVar | None = None
        self.buttons: dict[str, FlatButton] = {}  # "ask", "remind" and "read", those on screen
        self.see: dict[str, FlatButton] = {}  # the button of each person

    # -- the panel -----------------------------------------------------------

    def refresh(self) -> None:
        """Draw the panel again where it was."""
        if self.parent is not None and self.parent.winfo_exists():
            for child in self.parent.winfo_children():
                child.destroy()
            self.build(self.parent)

    def build(self, parent: tk.Frame) -> None:
        """The switch, which is all there is while it is off; then the people."""
        app = self.app
        self.parent = parent
        self.rows, self.buttons, self.see = [], {}, {}
        event = app.controller.data.event
        locked = self.desk.locked()

        label(parent, app.t("wishes.title"), app.fonts, "title", "gold").pack(fill="x")
        self.switch = tk.BooleanVar(parent, value=event.ask_wishes)
        switch = ttk.Checkbutton(
            parent, text=app.t("wishes.switch"), variable=self.switch, command=self.toggle,
            style="Santa.Bg.TCheckbutton",
        )  # fmt: skip
        switch.pack(anchor="w", pady=SPACING["xs"])
        if locked:
            switch.state(["disabled"])  # type: ignore[no-untyped-call]
        if not event.ask_wishes:
            self._note(parent, "locked_off" if locked else "switch_off")
            return

        asked, notes, problem = False, "", ""
        try:
            self.rows = self.desk.rows()
            asked, notes = self.desk.current() is not None, self._notes()
        except WishesUnreadableError as e:
            problem = app.explain(e)
            if isinstance(e, WishesDamagedError):
                self.rows = self.desk.rows_of(None)  # asking again is the way out
        note = "locked" if locked else "switch_asked" if asked else "switch_on"
        self._note(parent, note)
        if not locked:
            self._toolbar(parent, asked)
        if problem:
            paragraph(parent, problem, app.fonts, "body", "red_text").pack(fill="x")
        else:
            self._people(parent, notes if asked else "")

    def _note(self, parent: tk.Frame, key: str) -> None:
        """What there is to know at this point, under the switch."""
        paragraph(parent, self.app.t(f"wishes.{key}"), self.app.fonts, "body", "text_muted").pack(
            fill="x", pady=(0, SPACING["md"])
        )

    def _toolbar(self, parent: tk.Frame, asked: bool) -> None:
        """What can be done now, with the next thing to do in green."""
        app = self.app
        bar = tk.Frame(parent, bg=PALETTE["bg"])
        bar.pack(fill="x", pady=(0, SPACING["md"]))
        if asked:
            specs = [
                ("read", "wishes.read", self.read, "success"),
                ("remind", "wishes.remind", self.pick_reminder, "secondary"),
                ("ask", "wishes.ask_again", self.pick_ask, "secondary"),
            ]
        else:
            specs = [("ask", "wishes.ask", self.pick_ask, "success")]
        for name, key, command, kind in specs:
            button = app.button(bar, app.t(key), command, kind)
            button.pack(side="left", padx=(0, SPACING["sm"]))
            self.buttons[name] = button
            if self.rows:
                app.action_buttons.append(button)
            else:
                button.set_enabled(False)

    def _people(self, parent: tk.Frame, notes: str) -> None:
        app = self.app
        if notes:
            # Before the list: in a small window it is the list that gives way.
            paragraph(parent, notes, app.fonts, "small", "text_muted").pack(
                side="bottom", fill="x", pady=(SPACING["sm"], 0)
            )
        people = RowList(
            parent,
            app.fonts,
            [
                Column(app.t("gui.col_name"), 4),
                Column(app.t("wishes.col_state"), 4),
                Column(app.t("wishes.col_ideas"), 8),
                Column(app.t("wishes.col_mail"), 4),
                Column(),
            ],
        )
        people.pack(fill="both", expand=True)
        for found in self.rows:
            row = people.add_row()
            for column, (text, role, colour) in enumerate(
                (
                    (found.name, "section", "text"),
                    (self._state_text(found), "body", STATE_COLOURS[found.state]),
                    (found.excerpt, "body", "text"),
                    (self._mail_text(found), "small", "text_muted"),
                )
            ):
                paragraph(row.cell(column), text, app.fonts, role, colour, row.surface).pack(
                    fill="x"
                )
            button = FlatButton(
                row.cell(4), app.t("wishes.see"), self._opener(found.name), app.fonts,
                surface=row.surface, size="small",
            )  # fmt: skip
            button.pack()
            self.see[found.name] = button
            app.action_buttons.append(button)
            people.offer(row, found.name, on_open=button.invoke)
        if not self.rows:
            people.hint(app.t("wishes.empty"))

    def _opener(self, name: str) -> Callable[[], object]:
        return lambda: self.open_person(name)

    def _notes(self) -> str:
        """The counts, and when the replies were last read."""
        app, read = self.app, self.desk.last_read()
        counts = app.t("wishes.summary", **self.desk.summary())
        if read is None:
            return f"{counts}\n{app.t('wishes.never_read')}"
        when = app.t(
            "wishes.last_read", day=read.day, month=read.month, hour=read.hour, minute=read.minute
        )
        return f"{counts}\n{when}"

    def _state_text(self, row: WishRow) -> str:
        state = self.app.t(f"wishes.state_{row.state}")
        return self.app.t("wishes.files_mark", state=state) if row.files else state

    def _mail_text(self, row: WishRow) -> str:
        return self.app.t(row.mail, **row.mail_values)

    def toggle(self) -> None:
        """The switch: the whole step is optional, event by event."""
        if self.switch is not None:
            ask = self.switch.get()
            if self.app.busy:
                self.switch.set(not ask)  # nothing changes while emails are going out
                return
            if not self.app.attempt(lambda: self.app.controller.set_ask_wishes(ask)):
                self.switch.set(not ask)

    # -- one person ----------------------------------------------------------

    def open_person(self, name: str) -> WishDialog | None:
        """Read somebody's answers whole, and put them right if something is wrong."""
        app = self.app
        if app.busy:
            return None
        locked = self.desk.locked()
        try:
            answers = self.desk.answers(name)
        except WishesUnreadableError as e:
            app.message(app.explain(e))
            return None

        def save(text: str) -> bool:
            kept = app.attempt(lambda: self.desk.correct(name, text), saved=False)
            if kept:
                app.say(app.t("wishes.corrected"))
            return kept

        def restore() -> bool:
            kept = app.attempt(lambda: self.desk.restore(name), saved=False)
            if kept:
                app.say(app.t("wishes.restored"))
            return kept

        return WishDialog(
            app.root, app.fonts, app.catalog, name, answers,
            None if locked else save, None if locked else restore,
        )  # fmt: skip

    # -- emails --------------------------------------------------------------

    def pick_ask(self) -> RecipientsDialog | None:
        """Who gets the first email; ticking somebody who has it resends it."""
        return self._pick("ask", {i for i, row in enumerate(self.rows) if not row.asked})

    def pick_reminder(self) -> RecipientsDialog | None:
        """Who gets the optional second email."""
        waiting = {"none", "empty"}
        return self._pick(
            "remind", {i for i, row in enumerate(self.rows) if row.asked and row.state in waiting}
        )

    def _pick(self, kind: str, ticked: set[int]) -> RecipientsDialog | None:
        app = self.app
        if not app.controller.has_credentials():
            app.message(app.t("errors.no_sender"))
            return None
        app.gift.flush()
        problem = app.controller.gift_problem()
        if problem is not None:  # the email says the date, and the budget
            app.message(app.explain(problem))
            return None

        def start(names: list[str]) -> None:
            report = app.start_progress("wishes.sending", len(names))
            app.run_in_background(
                "wishes_asked", lambda: self.desk.ask(names, kind == "remind", report)
            )

        return RecipientsDialog(
            app.root, app.fonts, app.catalog, app.t(f"wishes.pick_{kind}_title"),
            app.t(
                f"wishes.pick_{kind}",
                event=app.controller.data.event.name,
                sender=mask_email(app.controller.sender() or ""),
            ),
            [(row.name, row.email, self._mail_text(row)) for row in self.rows],
            app.t(f"wishes.yes_{kind}"), start,
            last_column=app.t("wishes.col_mail"), ticked=ticked,
        )  # fmt: skip

    # -- replies -------------------------------------------------------------

    def _reading(self) -> Callable[[int, int], None]:
        report = self.app.start_progress("wishes.reading_count", 1)
        self.app.say(self.app.t("wishes.reading"))  # how many there are is not known yet
        return report

    def read(self) -> None:
        """Bring the new replies from the mailbox."""
        report = self._reading()
        self.app.run_in_background("wishes_read", lambda: self.desk.read(report))

    def read_before_send(self) -> None:
        """
        Bring the last replies, then ask to confirm the real delivery.

        Not being able to read them does not stop the draw, whatever the reason: the
        organiser is told, and decides whether the ones already there will do.
        """
        report = self._reading()

        def work() -> Exception | None:
            try:
                self.desk.read(report)
            except Exception as e:  # noqa: BLE001 - the question that follows says it
                return e
            return None

        self.app.run_in_background("wishes_before_send", work)

    # -- results -------------------------------------------------------------

    def finish(self, kind: str, payload: object) -> ConfirmDialog | None:
        """What a background job of this view brought back."""
        app = self.app
        app.refresh()
        if kind == "wishes_asked" and isinstance(payload, BatchResult):
            if payload.failed:
                app.report(app.t("wishes.sent_partial", names=", ".join(payload.failed)))
            else:
                app.report(app.t("wishes.sent_ok", count=payload.sent), ok=True)
        elif kind == "wishes_read" and isinstance(payload, list):
            names = ", ".join(payload)
            app.say(app.t("wishes.read_new" if names else "wishes.read_nothing", names=names))
        elif kind == "wishes_before_send":
            try:
                note = app.t("wishes.send_summary", **self.desk.summary())
            except WishesUnreadableError as e:
                app.message(app.explain(e))  # the draw would go out without anybody's ideas
                return None
            if isinstance(payload, Exception):
                reason = app.explain(payload)
                note += "\n\n" + app.t("wishes.send_not_read", reason=reason)
            return app.draw.confirm_send(note)
        return None
