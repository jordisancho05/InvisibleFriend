"""The third step: look everything over, send the draw and look after what was sent.

Nothing here shows who gives to whom except `reveal_draw`, behind a warning and a
second click. People are always listed as the controller hands them out.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import TYPE_CHECKING

from invisible_friend.exceptions import InvisibleFriendError, WishesUnreadableError
from invisible_friend.gui.controller import BatchResult, SendResult, Step, mask_email
from invisible_friend.gui.dialogs import ConfirmDialog, RecipientsDialog, TextDialog, ThemedDialog
from invisible_friend.gui.header import STATE_MARKS, present_picture
from invisible_friend.gui.lists import Column, PickList, Row, RowList, ScrollArea
from invisible_friend.gui.theme import PALETTE, SPACING, ui_scale
from invisible_friend.gui.widgets import FlatButton, card, label, paragraph, split
from invisible_friend.history import DrawRecord
from invisible_friend.services.secret_santa import Overlap

if TYPE_CHECKING:
    from invisible_friend.gui.app import SantaApp

STATUS_COLOURS = {"sent": "green_text", "failed": "red_text", "unknown": "gold"}


class RecordDialog(ThemedDialog):
    """An earlier draw: how each email went, and sending it again as it was."""

    def __init__(self, app: SantaApp, record: DrawRecord) -> None:
        super().__init__(app.root, app.fonts, app.catalog, app.draw.when(record))
        self.view = app.draw
        self.record = record
        label(self.body, self.view.when(record), app.fonts, "title", "gold").pack(fill="x")
        label(self.body, self.view.outcome(record), app.fonts, "body", "text_muted").pack(
            fill="x", pady=(0, SPACING["md"])
        )
        self.people, self.resend = self.view.recipient_list(self.body, record, self.resend_one)
        scale = ui_scale(app.root)
        self.account = self.view.missing_account(self.body, self.add_account)
        rows = min(max(len(self.people), 3), 7)
        self.people.area.canvas.configure(width=round(660 * scale), height=round(40 * scale) * rows)
        self.people.pack(fill="both", expand=True)
        self.actions = self.buttons(
            (app.t("gui.close"), self.close, "secondary"),
            (app.t("gui.show_draw"), self.reveal, "secondary"),
        )
        self.everybody = FlatButton(
            self.actions, app.t("gui.resend_all"), self.resend_all, app.fonts
        )
        self.everybody.pack(
            side="right", padx=(SPACING["sm"], 0), before=self.actions.pack_slaves()[0]
        )
        if self.account is not None:
            for button in (self.everybody, *self.resend.values()):
                button.set_enabled(False)
        self.present()

    def add_account(self) -> None:
        """Make way for the settings: with the account there, the draw can be opened again."""
        self.close()
        self.view.app.open_settings()

    def reveal(self) -> TextDialog:
        return self.view.reveal_draw(self.record.assignments)

    def resend_one(self, name: str) -> ConfirmDialog:
        return self.view.ask_resend_one(self.record, name, self.close)

    def resend_all(self) -> ConfirmDialog:
        return self.view.ask_resend_all(self.record, self.close)


class DrawView:
    """Before sending, the last look; afterwards, how it went. And the earlier draws."""

    def __init__(self, app: SantaApp) -> None:
        self.app = app
        self.records: list[DrawRecord] = []
        self.checks: dict[str, FlatButton] = {}  # the button of each thing to look over
        self.trials: dict[str, FlatButton] = {}  # the ones that send no draw
        self.earlier: list[FlatButton] = []  # one per draw of `records`
        self.resend: dict[str, FlatButton] = {}  # one per person of the draw just sent
        self.send_button: FlatButton | None = None
        self.account: FlatButton | None = None  # to add it, when sending again needs it

    def build(self, parent: tk.Frame) -> None:
        """Draw the view: what to do before sending, or how what was sent went."""
        self.checks, self.trials, self.earlier, self.resend = {}, {}, [], {}
        self.account = None
        sent = self.app.controller.current_draw()
        left, right = split(parent, 5, 3)
        side = ScrollArea(right)
        side.pack(fill="both", expand=True)
        if sent is None:
            self._ready(left)
            self._trials(side.inner)
        else:
            self._sent(left, sent)
            self._test_emails(side.inner)
            self._repeat(side.inner)
        self._earlier(side.inner, sent)

    # -- before sending ------------------------------------------------------

    def _ready(self, parent: tk.Frame) -> None:
        app = self.app
        area = ScrollArea(parent)
        area.pack(fill="both", expand=True)
        steps = app.controller.checklist()
        ready = app.controller.ready_to_email()

        top = tk.Frame(area.inner, bg=PALETTE["bg"])
        top.pack(fill="x", pady=(0, SPACING["lg"]))
        present_picture(top, 116).pack(side="left", anchor="n", padx=(0, SPACING["xl"]))
        words = tk.Frame(top, bg=PALETTE["bg"])
        words.pack(side="left", fill="x", expand=True)
        title = "gui.draw_ready" if ready else "gui.draw_not_ready"
        paragraph(words, app.t(title), app.fonts, "title", "gold").pack(fill="x")
        paragraph(words, app.t("gui.draw_help"), app.fonts, "body", "text").pack(
            fill="x", pady=(SPACING["xs"], SPACING["md"])
        )
        count = len(app.controller.data.event.players)
        text = app.t("gui.send_draw", count=count) if ready else app.t("gui.send_draw_blocked")
        self.send_button = self._delivery(words, text, self.ask_send, "success", "big")
        self.send_button.pack(anchor="w")

        rows = card(area.inner)
        rows.configure(pady=SPACING["xs"])
        rows.pack(fill="x")
        for number, step in enumerate(steps):
            if number:
                tk.Frame(rows, bg=PALETTE["border"], height=1).pack(fill="x")
            self._check(rows, step)

    def _delivery(
        self, parent: tk.Misc, text: str, command: Callable[[], object], kind: str, size: str
    ) -> FlatButton:
        """A button that makes the real draw: dead until everything needed is there."""
        button = self.app.button(parent, text, command, kind, size)
        if self.app.controller.ready_to_email():
            self.app.action_buttons.append(button)
        else:
            button.set_enabled(False)
        return button

    def _check(self, parent: tk.Frame, step: Step) -> None:
        """One thing the draw goes out with: how it stands and where to change it."""
        app = self.app
        row = tk.Frame(parent, bg=PALETTE["surface"])
        row.pack(fill="x", pady=SPACING["sm"])
        symbol, colour = STATE_MARKS[step.state]
        mark = label(row, symbol, app.fonts, "section", colour, "surface")
        mark.configure(width=2, anchor="n")
        mark.pack(side="left", anchor="n", padx=(0, SPACING["sm"]))
        missing = step.state == "missing"
        button = FlatButton(
            row, app.t("gui.step_complete" if missing else "gui.step_change"),
            self._place_of(step.id), app.fonts, "gold" if missing else "secondary",
            "surface", "small",
        )  # fmt: skip
        button.pack(side="right", padx=(SPACING["md"], 0))
        self.checks[step.id] = button
        app.action_buttons.append(button)
        paragraph(
            row, app.t(f"gui.step_{step.id}"), app.fonts, "section", "text", "surface"
        ).pack(fill="x")  # fmt: skip
        paragraph(
            row, app.t(step.key, **step.values), app.fonts, "small",
            "red_text" if missing else "text_muted", "surface",
        ).pack(fill="x")  # fmt: skip

    def _place_of(self, step: str) -> Callable[[], object]:
        """Where something of the list is changed."""
        if step == "sender":
            return self.app.open_settings
        view = "people" if step == "people" else "gift"
        return lambda: self.app.show(view)

    # -- trying it out -------------------------------------------------------

    def _trials(self, parent: tk.Frame) -> None:
        """The optional tests: neither of them sends a draw."""
        app = self.app
        steps = {step.id: step for step in app.controller.trials()}
        panel = card(parent)
        panel.pack(fill="x", padx=(0, SPACING["xs"]))
        paragraph(panel, app.t("gui.try_title"), app.fonts, "title", "gold", "surface").pack(
            fill="x"
        )
        self._trial_name(panel, steps["test_draw"])
        self._trial(
            panel, steps["test_draw"],
            ("draw", "gui.test_draw", self.test_draw),
            ("result", "gui.show_result", self.show_test_result),
            ("email", "gui.show_email", self.show_email_preview),
        )  # fmt: skip
        for name in ("result", "email"):
            self.trials[name].set_enabled(app.controller.test_draw is not None)
        app.action_buttons.append(self.trials["draw"])
        self._trial_name(panel, steps["test_email"])
        self._trial_email(panel, steps["test_email"])

    def _test_emails(self, parent: tk.Frame) -> None:
        """The test email once the draw is sent: a corrected address is worth trying."""
        app = self.app
        step = next(step for step in app.controller.trials() if step.id == "test_email")
        panel = card(parent)
        panel.pack(fill="x", padx=(0, SPACING["xs"]), pady=(0, SPACING["md"]))
        paragraph(
            panel, app.t("gui.step_test_email"), app.fonts, "title", "gold", "surface"
        ).pack(fill="x")  # fmt: skip
        self._trial_email(panel, step)

    def _trial_email(self, parent: tk.Frame, step: Step) -> None:
        self._trial(
            parent, step,
            ("all", "gui.test_email_all", self.ask_test_emails),
            ("some", "gui.test_email_some", self.pick_test_emails),
        )  # fmt: skip
        self.app.action_buttons += [self.trials["all"], self.trials["some"]]

    def _trial_name(self, parent: tk.Frame, step: Step) -> None:
        app = self.app
        paragraph(
            parent, app.t(f"gui.step_{step.id}"), app.fonts, "section", "text", "surface"
        ).pack(fill="x", pady=(SPACING["md"], 0))  # fmt: skip

    def _trial(
        self, parent: tk.Frame, step: Step, *buttons: tuple[str, str, Callable[[], object]]
    ) -> None:
        """How a test went and its buttons, each a (name in `trials`, text, action)."""
        app = self.app
        colour = {"done": "green_text", "missing": "red_text"}.get(step.state, "text_muted")
        paragraph(
            parent, app.t(step.key, **step.values), app.fonts, "small", colour, "surface"
        ).pack(fill="x", pady=(0, SPACING["sm"]))  # fmt: skip
        row = tk.Frame(parent, bg=PALETTE["surface"])
        row.pack(fill="x")
        for name, key, action in buttons:
            button = self.trials[name] = app.button(row, app.t(key), action, size="small")
            button.pack(side="left", padx=(0, SPACING["sm"]))

    def test_draw(self) -> None:
        try:
            self.app.controller.run_test_draw()
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.app.message(self.app.explain(e))
            return
        self.app.refresh()
        self.app.say(self.app.t("gui.test_ready"))

    def show_test_result(self) -> TextDialog | None:
        if not self.app.controller.test_draw:
            self.app.message(self.app.t("errors.no_test_draw"))
            return None
        return self.reveal_draw(self.app.controller.test_draw)

    def reveal_draw(self, draw: dict[str, str]) -> TextDialog:
        """Who gives to whom, only after a warning and a second click."""
        app = self.app
        text = "\n".join(f"{giver}   →   {receiver}" for giver, receiver in draw.items())
        return TextDialog(
            app.root, app.fonts, app.catalog, app.t("gui.result_title"), text,
            warning=app.t("gui.result_warning"),
        )  # fmt: skip

    def show_email_preview(self) -> TextDialog | None:
        app = self.app
        try:
            subject, body = app.controller.preview_email()
        except InvisibleFriendError as e:
            app.message(app.explain(e))
            return None
        return TextDialog(
            app.root, app.fonts, app.catalog, app.t("gui.email_preview_title"), body,
            heading=app.t("gui.email_preview_subject", subject=subject),
        )  # fmt: skip

    def _can_test_emails(self) -> bool:
        """Whether a test email has a sender and somebody to reach; says so when not."""
        app = self.app
        if not app.controller.has_credentials():
            app.message(app.t("errors.no_sender"))
            return False
        if not app.controller.data.event.players:
            app.message(app.t("errors.no_participants"))
            return False
        return True

    def ask_test_emails(self) -> ConfirmDialog | None:
        """The test email to everyone taking part, after a confirmation."""
        app = self.app
        if not self._can_test_emails():
            return None
        event = app.controller.data.event
        return ConfirmDialog(
            app.root, app.fonts, app.catalog, app.t("gui.confirm_test_title"),
            app.t(
                "gui.confirm_test",
                event=event.name,
                count=len(event.players),
                sender=mask_email(app.controller.sender() or ""),
            ),
            app.t("gui.yes_test"), self.start_test_emails, "success",
        )  # fmt: skip

    def pick_test_emails(self) -> RecipientsDialog | None:
        """The test email to some people only: the window to tick them is the confirmation."""
        app = self.app
        if not self._can_test_emails():
            return None
        event = app.controller.data.event
        return RecipientsDialog(
            app.root, app.fonts, app.catalog, app.t("gui.pick_test_title"),
            app.t(
                "gui.pick_test",
                event=event.name,
                sender=mask_email(app.controller.sender() or ""),
            ),
            [
                (person.name, person.email, self._check_text(person.email))
                for person in event.players
            ],
            app.t("gui.yes_test"), self.start_test_emails,
        )  # fmt: skip

    def _check_text(self, address: str) -> str:
        """How the last test email to an address went, in a few characters."""
        check = self.app.controller.address_checks().get(address)
        if check is None:
            return self.app.t("gui.check_none")
        key = "gui.check_ok" if check.delivered else "gui.check_failed"
        return self.app.t(key, day=check.when.day, month=check.when.month)

    def start_test_emails(self, names: list[str] | None = None) -> None:
        """Send the test email to those people, or to everyone taking part."""
        controller = self.app.controller
        total = len(controller.data.event.players) if names is None else len(names)
        report = self.app.start_progress("gui.sending_test", total)
        self.app.run_in_background("tested", lambda: controller.send_test_emails(report, names))

    # -- the real delivery ---------------------------------------------------

    def ask_send(self) -> ConfirmDialog | None:
        """Everything that is asked before a real draw."""
        app, controller = self.app, self.app.controller
        event = controller.data.event
        if not controller.has_credentials():
            app.message(app.t("errors.no_sender"))
            return None
        if len(event.players) < 2:
            app.message(app.t("errors.not_enough_people"))
            return None
        app.gift.flush()
        problem = controller.group_problem() or controller.gift_problem()
        if problem is not None:
            app.message(app.explain(problem))
            return None
        sent = controller.current_draw()
        if sent is not None:
            return self._confirm_again(sent)
        if app.wishes.desk.to_read():
            app.wishes.read_before_send()  # it asks to confirm afterwards
            return None
        return self.confirm_send()

    def confirm_send(self, note: str = "") -> ConfirmDialog | None:
        """The last question before the real delivery; `note` is added to it."""
        return self._confirm(
            "gui.confirm_send_title", "gui.confirm_send", "gui.yes_send", "success", note
        )

    def _confirm_again(self, sent: DrawRecord) -> ConfirmDialog | None:
        """The same for a second draw, which contradicts the first: everybody gets another one."""
        return self._confirm(
            "gui.confirm_again_title", "gui.confirm_again", "gui.yes_again", "primary",
            day=sent.created.day, month=sent.created.month,
        )  # fmt: skip

    def _confirm(
        self, title: str, question: str, yes: str, kind: str, note: str = "", **values: object
    ) -> ConfirmDialog | None:
        """Ask before a real delivery, with everything the emails will say in view."""
        app, controller = self.app, self.app.controller
        event = controller.data.event
        try:
            unasked = event.ask_wishes and app.wishes.desk.current() is None
        except WishesUnreadableError as e:
            app.message(app.explain(e))  # it would go out without anybody's ideas
            return None
        text = app.t(
            question,
            event=event.name,
            count=len(event.players),
            sender=mask_email(controller.sender() or ""),
            gift=controller.gift_text(),
            language=controller.language_name(),
            **values,
        )
        notes = [note, app.t("wishes.send_not_asked") if unasked else ""]
        return ConfirmDialog(
            app.root, app.fonts, app.catalog, app.t(title),
            "\n\n".join([text, *filter(None, notes)]), app.t(yes), self.start_send, kind,
        )  # fmt: skip

    def start_send(self) -> None:
        controller = self.app.controller
        report = self.app.start_progress("gui.sending", len(controller.data.event.players))

        def deliver() -> SendResult:
            return controller.send(report)

        self.app.run_in_background("sent", deliver)

    # -- after sending -------------------------------------------------------

    def _sent(self, parent: tk.Frame, record: DrawRecord) -> None:
        """How the draw of the coming exchange went, person by person."""
        app = self.app
        paragraph(parent, app.t("gui.sent_title"), app.fonts, "title", "gold").pack(fill="x")
        when = app.catalog.date(record.created.day, record.created.month)
        pending = record.undelivered()
        text = app.t("gui.sent_when", date=when, count=len(record.assignments))
        paragraph(parent, text, app.fonts, "body", "text").pack(fill="x")
        if pending:
            paragraph(
                parent, app.t("gui.sent_missing", names=", ".join(pending)), app.fonts, "body",
                "red_text",
            ).pack(fill="x")  # fmt: skip
        bar = tk.Frame(parent, bg=PALETTE["bg"])
        bar.pack(fill="x", pady=SPACING["md"])
        everybody = app.button(
            bar, app.t("gui.resend_all"), lambda: self.ask_resend_all(record)
        )  # fmt: skip
        everybody.pack(side="left")
        app.button(
            bar, app.t("gui.show_draw"), lambda: self.reveal_draw(record.assignments)
        ).pack(side="left", padx=SPACING["sm"])  # fmt: skip
        self.account = self.missing_account(parent, app.open_settings)
        people, self.resend = self.recipient_list(
            parent, record, lambda name: self.ask_resend_one(record, name)
        )
        for button in (everybody, *self.resend.values()):
            if self.account is None:
                app.action_buttons.append(button)
            else:
                button.set_enabled(False)
        people.pack(fill="both", expand=True)

    def missing_account(self, parent: tk.Frame, on_add: Callable[[], object]) -> FlatButton | None:
        """Why nothing can be sent again, with a button to fix it; None with an account."""
        app = self.app
        if app.controller.has_credentials():
            return None
        row = tk.Frame(parent, bg=PALETTE["bg"])
        row.pack(fill="x", pady=(0, SPACING["md"]))
        button = app.button(row, app.t("gui.add_account"), on_add, "gold", "small")
        button.pack(side="right", padx=(SPACING["md"], 0))
        paragraph(row, app.t("gui.resend_blocked"), app.fonts, "body", "red_text").pack(fill="x")
        return button

    def recipient_list(
        self, parent: tk.Frame, record: DrawRecord, on_resend: Callable[[str], object]
    ) -> tuple[RowList, dict[str, FlatButton]]:
        """The people of a draw: address, how their email went and a button to repeat it."""
        app = self.app
        people = RowList(
            parent,
            app.fonts,
            [
                Column(app.t("gui.col_name"), 4),
                Column(app.t("gui.col_email"), 6),
                Column(app.t("gui.col_status"), 3),
                Column(),
            ],
        )
        buttons = {}
        for person in app.controller.recipients(record):
            row = people.add_row()
            for column, (text, role, colour) in enumerate(
                (
                    (person.name, "section", "text"),
                    (person.email, "body", "text"),
                    (
                        app.t(f"gui.status_{person.status}"),
                        "body",
                        STATUS_COLOURS[person.status],
                    ),
                )
            ):
                paragraph(row.cell(column), text, app.fonts, role, colour, row.surface).pack(
                    fill="x"
                )
            button = FlatButton(
                row.cell(3), app.t("gui.resend_one"), self._resender(on_resend, person.name),
                app.fonts, "gold" if person.status == "failed" else "secondary", row.surface,
                "small",
            )  # fmt: skip
            button.pack()
            buttons[person.name] = button
        return people, buttons

    @staticmethod
    def _resender(on_resend: Callable[[str], object], name: str) -> Callable[[], object]:
        return lambda: on_resend(name)

    def _repeat(self, parent: tk.Frame) -> None:
        """Another draw for the same exchange: rarely what is needed, so out of the way."""
        app = self.app
        panel = card(parent)
        panel.pack(fill="x", padx=(0, SPACING["xs"]))
        paragraph(panel, app.t("gui.again_title"), app.fonts, "title", "gold", "surface").pack(
            fill="x"
        )
        paragraph(panel, app.t("gui.again_help"), app.fonts, "body", "text_muted", "surface").pack(
            fill="x", pady=(SPACING["xs"], SPACING["md"])
        )
        self.send_button = self._delivery(
            panel, app.t("gui.send_again"), self.ask_send, "secondary", "normal"
        )
        self.send_button.pack(anchor="w")
        # The ideas are the ones already sent: only the rest can be in the way.
        missing = [
            app.t(step.key, **step.values)
            for step in app.controller.checklist()
            if step.state == "missing" and step.id != "wishes"
        ]
        if missing:
            paragraph(
                panel, "\n".join(missing), app.fonts, "small", "red_text", "surface"
            ).pack(fill="x", pady=(SPACING["sm"], 0))  # fmt: skip

    # -- earlier draws -------------------------------------------------------

    def _earlier(self, parent: tk.Frame, current: DrawRecord | None) -> None:
        """The draws of other exchanges, and the first ones of this when it was repeated."""
        app = self.app
        self.records = [
            record
            for record in app.controller.history_records()
            if current is None or record.created != current.created
        ]
        panel = card(parent)
        panel.pack(fill="x", padx=(0, SPACING["xs"]), pady=(SPACING["md"], 0))
        paragraph(panel, app.t("gui.history_title"), app.fonts, "title", "gold", "surface").pack(
            fill="x"
        )
        help_key = "gui.history_help" if self.records else "gui.history_empty"
        paragraph(panel, app.t(help_key), app.fonts, "small", "text_muted", "surface").pack(
            fill="x", pady=(SPACING["xs"], 0)
        )
        draws = PickList(panel)
        if self.records:
            draws.pack(fill="x", pady=(SPACING["sm"], 0))
        for record in self.records:
            row = tk.Frame(draws, bg=PALETTE["surface"], padx=SPACING["xs"], pady=SPACING["xs"])
            row.pack(fill="x", pady=(SPACING["xs"], 0))
            button = FlatButton(
                row, app.t("gui.view_draw"), self._opener(record), app.fonts, surface="surface",
                size="small",
            )  # fmt: skip
            button.pack(side="right", anchor="n", padx=(SPACING["sm"], 0))
            app.action_buttons.append(button)
            self.earlier.append(button)
            draws.offer(Row("surface", row), record.path.name, on_open=button.invoke)
            paragraph(row, self.when(record), app.fonts, "section", "text", "surface").pack(
                fill="x"
            )
            paragraph(row, self.outcome(record), app.fonts, "small", "text_muted", "surface").pack(
                fill="x"
            )

    def _opener(self, record: DrawRecord) -> Callable[[], object]:
        return lambda: self.open_record(record)

    def open_record(self, record: DrawRecord) -> RecordDialog:
        return RecordDialog(self.app, record)

    def when(self, record: DrawRecord) -> str:
        """The moment of a draw, as its name."""
        made = record.created
        return self.app.t(
            "gui.draw_when",
            date=self.app.catalog.date(made.day, made.month),
            year=made.year, hour=made.hour, minute=made.minute,
        )  # fmt: skip

    def outcome(self, record: DrawRecord) -> str:
        """How many emails went out, and how many did not."""
        pending = len(record.undelivered())
        key = "gui.draw_outcome_failed" if pending else "gui.draw_outcome"
        return self.app.t(key, sent=len(record.assignments) - pending, failed=pending)

    # -- sending a draw again as it was --------------------------------------

    def ask_resend_one(
        self, record: DrawRecord, name: str, before: Callable[[], object] | None = None
    ) -> ConfirmDialog:
        """Repeat one person's email; `before` runs once it is confirmed."""
        app = self.app
        person = next(p for p in app.controller.recipients(record) if p.name == name)
        return ConfirmDialog(
            app.root, app.fonts, app.catalog, app.t("gui.confirm_resend_one_title"),
            app.t("gui.confirm_resend_one", name=person.name, email=person.email or "-"),
            app.t("gui.yes_resend"), lambda: self.start_resend(record, [name], before), "success",
        )  # fmt: skip

    def ask_resend_all(
        self, record: DrawRecord, before: Callable[[], object] | None = None
    ) -> ConfirmDialog:
        """Repeat every email of a draw; `before` runs once it is confirmed."""
        app = self.app
        return ConfirmDialog(
            app.root, app.fonts, app.catalog, app.t("gui.confirm_resend_all_title"),
            app.t("gui.confirm_resend_all", count=len(record.assignments)),
            app.t("gui.yes_resend"), lambda: self.start_resend(record, None, before), "success",
        )  # fmt: skip

    def start_resend(
        self,
        record: DrawRecord,
        names: list[str] | None,
        before: Callable[[], object] | None = None,
    ) -> None:
        if before is not None:
            before()  # the window of the draw makes way for the progress bar
        controller = self.app.controller
        total = len(record.assignments) if names is None else len(names)
        report = self.app.start_progress("gui.resending", total)
        self.app.run_in_background("resent", lambda: controller.resend(record, names, report))

    # -- results -------------------------------------------------------------

    def finish(self, kind: str, payload: object) -> None:
        """What a background job of this view brought back."""
        app = self.app
        app.refresh()  # the steps and the statuses now say how it went
        if kind == "sent" and isinstance(payload, SendResult):
            if payload.failed:
                text = app.t("gui.sent_partial", sent=payload.sent, failed=payload.failed)
            else:
                text = app.t("gui.sent_ok", sent=payload.sent)
            if payload.overlap is not Overlap.NONE:
                text += "\n\n" + app.t(f"gui.sent_{payload.overlap.value}")
            app.report(text, ok=not payload.failed)
        elif kind == "tested" and isinstance(payload, BatchResult):
            if payload.failed:
                app.report(app.t("gui.test_partial", names=", ".join(payload.failed)))
            else:
                app.report(app.t("gui.test_ok", count=payload.sent), ok=True)
        elif kind == "resent" and isinstance(payload, BatchResult):
            problems = payload.failed + payload.missing
            if problems:
                app.report(
                    app.t("gui.resent_partial", sent=payload.sent, names=", ".join(problems))
                )
            else:
                app.report(app.t("gui.resent_ok", count=payload.sent), ok=True)
