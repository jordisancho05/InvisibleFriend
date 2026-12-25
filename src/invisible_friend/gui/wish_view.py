"""The Ideas view: who was asked what they would like, and what they answered.

Only widgets: the work is `WishDesk`'s. It borrows the main window's pieces (the
heading, the progress bar, the background jobs) instead of repeating them.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from tkinter import ttk
from typing import TYPE_CHECKING

from invisible_friend.exceptions import WishesDamagedError, WishesUnreadableError
from invisible_friend.gui.controller import BatchResult, mask_email
from invisible_friend.gui.dialogs import ConfirmDialog, RecipientsDialog, ThemedDialog
from invisible_friend.gui.theme import PALETTE, SPACING, Fonts
from invisible_friend.gui.widgets import card, empty_hint, label, table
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
        on_save: Callable[[str], object] | None,
        on_restore: Callable[[], object] | None,
    ) -> None:
        """
        Build the dialog and show it.

        Args:
            name: Whose ideas they are
            answers: Their messages and the organiser's correction
            on_save: Called with the corrected text; None once the ideas are locked
            on_restore: Called to drop the correction; None once they are locked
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
                (self.t("gui.save"), self.save, "primary"),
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
        """Keep the new wording; the same text is no correction."""
        text = self.text.get("1.0", "end").strip()
        self.close()
        if self.on_save is not None and text != self.before.strip():
            self.on_save(text)

    def restore(self) -> None:
        self.close()
        if self.on_restore is not None:
            self.on_restore()


class WishView:
    """The Ideas view, and the reading of replies right before the draw is sent."""

    def __init__(self, app: SantaApp) -> None:
        self.app = app
        self.desk = WishDesk(app.controller)
        self.rows: list[WishRow] = []
        self.switch: tk.BooleanVar | None = None
        self.tree: ttk.Treeview | None = None

    # -- the view ------------------------------------------------------------

    def build(self, parent: tk.Frame) -> None:
        """The switch, which is all there is while it is off; then the people."""
        app = self.app
        app.heading(parent, "wishes.title", "wishes.help")
        event = app.controller.data.event
        locked = self.desk.locked()

        option = card(parent)
        option.configure(pady=SPACING["sm"])
        option.pack(fill="x", pady=(0, SPACING["md"]))
        self.switch = tk.BooleanVar(option, value=event.ask_wishes)
        ttk.Checkbutton(
            option, text=app.t("wishes.switch"), variable=self.switch, command=self.toggle,
            style="Santa.TCheckbutton",
        ).pack(fill="x")  # fmt: skip
        note = "locked" if locked and event.ask_wishes else f"switch_{_on(event.ask_wishes)}"
        label(
            option, app.t(f"wishes.{note}"), app.fonts, "small", "text_muted", "surface", wrap=600
        ).pack(fill="x")

        self.tree = None
        self.rows = []
        asked, notes = False, ""
        problem: WishesUnreadableError | None = None
        if event.ask_wishes:
            try:
                self.rows = self.desk.rows()
                asked, notes = self.desk.current() is not None, self._notes()
            except WishesUnreadableError as e:
                problem = e
                if isinstance(e, WishesDamagedError):
                    self.rows = self.desk.rows_of(None)  # asking again is the way out
            self._toolbar(parent, locked, asked, problem is None)
        # Above the table: in a small window it is the table that gives way.
        app.progress = ttk.Progressbar(
            parent, style="Santa.Horizontal.TProgressbar", mode="determinate", length=420
        )
        app.status = label(parent, "", app.fonts, "body", "green_text", wrap=640)
        app.status.pack(fill="x")
        if problem is not None:
            label(parent, app.explain(problem), app.fonts, "body", "red_text", wrap=640).pack(
                fill="x", pady=(0, SPACING["sm"])
            )
        elif event.ask_wishes:
            self._people(parent, notes)

    def _toolbar(self, parent: tk.Frame, locked: bool, asked: bool, readable: bool) -> None:
        app = self.app
        bar = app.toolbar(parent)
        for key, command, kind, ready in (
            ("ask", self.pick_ask, "secondary" if asked else "primary", True),
            ("remind", self.pick_reminder, "secondary", asked),
            ("read", self.read, "gold" if asked else "secondary", asked),
        ):
            button = app.button(bar, app.t(f"wishes.{key}"), command, kind)
            button.pack(side="left", padx=(0, SPACING["sm"]))
            if ready and self.rows and not locked:
                app.action_buttons.append(button)
            else:
                button.set_enabled(False)
        see = app.button(bar, app.t("wishes.see"), self.open_person)
        see.pack(side="left")
        see.set_enabled(bool(self.rows) and readable)

    def _people(self, parent: tk.Frame, notes: str) -> None:
        app = self.app
        label(parent, notes, app.fonts, "small", "text_muted", wrap=640).pack(
            fill="x", pady=(0, SPACING["sm"])
        )
        self.tree = table(
            parent,
            [
                ("name", app.t("gui.col_name"), 110),
                ("state", app.t("wishes.col_state"), 215),
                ("ideas", app.t("wishes.col_ideas"), 215),
                ("mail", app.t("wishes.col_mail"), 145),
            ],
            height=6,
        )
        for index, row in enumerate(self.rows):
            self.tree.insert(
                "", "end", iid=str(index),
                values=(row.name, self._state_text(row), row.excerpt, self._mail_text(row)),
                tags=("odd" if index % 2 else "even",),
            )  # fmt: skip
        self.tree.bind("<Double-1>", self._double_click)
        if not self.rows:
            empty_hint(self.tree, app.t("wishes.empty"), app.fonts)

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
            self.app.attempt(lambda: self.app.controller.set_ask_wishes(ask))

    # -- one person ----------------------------------------------------------

    def _double_click(self, event: tk.Event[ttk.Treeview]) -> None:
        if self.tree is not None and self.tree.identify_row(event.y):
            self.open_person()

    def open_person(self) -> WishDialog | None:
        """Read somebody's answers whole, and put them right if something is wrong."""
        app = self.app
        if app.busy:
            return None
        index = app.selected_index(self.tree) if self.tree is not None else None
        if index is None:
            app.message(app.t("gui.select_person_first"))
            return None
        name = self.rows[index].name
        locked = self.desk.locked()
        try:
            answers = self.desk.answers(name)
        except WishesUnreadableError as e:
            app.message(app.explain(e))
            return None

        def save(text: str) -> None:
            if app.attempt(lambda: self.desk.correct(name, text), saved=False):
                app.say(app.t("wishes.corrected"))

        def restore() -> None:
            if app.attempt(lambda: self.desk.restore(name), saved=False):
                app.say(app.t("wishes.restored"))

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
            return app.confirm_send(note)
        return None


def _on(value: bool) -> str:
    return "on" if value else "off"
