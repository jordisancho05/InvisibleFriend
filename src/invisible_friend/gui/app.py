"""The Secret Santa window: a Christmas-night front end for `GuiController`.

Run it with ``invisible-friend-gui``, ``python -m invisible_friend.gui`` or
``python gui.py``. Three steps under a banner: the people, the gift and the draw,
each in its own module; the events and the settings open in windows of their own.
Every action goes through the controller; this module only holds the frame and what
the steps share. Network work (checking the account, sending) runs on a worker
thread that reports back through a queue, so the window never freezes.
"""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk

from invisible_friend.exceptions import (
    EmailError,
    LoginRejectedError,
    MailboxRefusedError,
    ServerUnreachableError,
    WishesUnreadableError,
)
from invisible_friend.gui.controller import GuiController, InputError, ideas_problem
from invisible_friend.gui.dialogs import ConfirmDialog, MessageDialog, ThemedDialog
from invisible_friend.gui.draw_view import DrawView
from invisible_friend.gui.events_dialog import EventsDialog
from invisible_friend.gui.gift_view import GiftView
from invisible_friend.gui.header import ChristmasHeader
from invisible_friend.gui.lists import (
    enable_scrolling,
    enable_shortcuts,
    picked_keys,
    restore_picked,
    restore_positions,
    scroll_positions,
)
from invisible_friend.gui.people_view import PeopleView
from invisible_friend.gui.settings_dialog import SettingsDialog, TypedAccount
from invisible_friend.gui.theme import PALETTE, SPACING, Fonts, apply_ttk_styles, ui_scale
from invisible_friend.gui.tour import GuidedTour
from invisible_friend.gui.widgets import FlatButton, gift_icon, paragraph
from invisible_friend.gui.wish_view import WishView
from invisible_friend.i18n import Catalog
from invisible_friend.paths import app_paths, migrate_legacy_files
from invisible_friend.utils.logger import configure_logging, get_logger

logger = get_logger(__name__)

VIEWS = ("people", "gift", "draw")  # the steps, in order
POLL_MS = 100


class SantaApp:
    """The main window: the banner with the steps, one step at a time and the footer."""

    def __init__(self, root: tk.Tk, controller: GuiController) -> None:
        self.root = root
        self.controller = controller
        self.fonts = Fonts(root)
        apply_ttk_styles(root, self.fonts)
        enable_scrolling(root)
        enable_shortcuts(root)
        self.catalog = Catalog(controller.data.language)
        self.icon = gift_icon(root)
        root.iconphoto(True, self.icon)
        root.configure(bg=PALETTE["bg"])
        root.minsize(*window_size(root, 980, 640))
        root.protocol("WM_DELETE_WINDOW", self.close)

        self.view = VIEWS[0]
        self.busy = False
        self.job = ""  # the kind of the work running, or of the last one
        self.jobs: queue.Queue[tuple[str, object]] = queue.Queue()
        self.progress_key = "gui.sending"
        self.action_buttons: list[FlatButton] = []  # dead while something is being sent
        self.outdated = False  # an edit that could not be drawn yet
        self.tour: GuidedTour | None = None
        self.settings: SettingsDialog | None = None
        self.wait_notice: ThemedDialog | None = None
        self.close_question: ConfirmDialog | None = None
        self.people = PeopleView(self)
        self.gift = GiftView(self)
        self.wishes = WishView(self)
        self.draw = DrawView(self)
        self.steps: dict[str, PeopleView | GiftView | DrawView] = {
            "people": self.people,
            "gift": self.gift,
            "draw": self.draw,
        }

        self.frame = tk.Frame(root, bg=PALETTE["bg"])
        self.build()
        if controller.load_problem:
            error, backup = controller.load_problem
            self.message(self.t("errors.load_failed", error=error, backup=backup))
        elif controller.tutorial_pending():
            root.after(500, self.start_tour)

    def t(self, key: str, **values: object) -> str:
        return self.catalog.text(key, **values)

    # -- frame ---------------------------------------------------------------

    def build(self) -> None:
        """(Re)build the banner, the footer and the current step, e.g. in another language."""
        self.frame.destroy()
        self.frame = tk.Frame(self.root, bg=PALETTE["bg"])
        self.frame.pack(fill="both", expand=True)
        self.root.title(self.t("gui.app_title"))
        self.header = ChristmasHeader(
            self.frame, self.fonts, self.t("gui.app_title"),
            [(view, f"{n}. {self.t(f'gui.nav_{view}')}") for n, view in enumerate(VIEWS, 1)],
            self.show, self.open_events, self.t("gui.settings_title"), self.open_settings,
        )  # fmt: skip
        self.header.pack(fill="x")
        self._footer()
        self.content = tk.Frame(self.frame, bg=PALETTE["bg"])
        self.content.pack(fill="both", expand=True, padx=SPACING["xl"], pady=SPACING["lg"])
        self.show(self.view)

    def _footer(self) -> None:
        """How the last thing went on the left, the way to the next step on the right."""
        self.footer = footer = tk.Frame(self.frame, bg=PALETTE["bg"])
        footer.pack(side="bottom", fill="x")
        tk.Frame(footer, bg=PALETTE["border"], height=1).pack(fill="x")
        inner = tk.Frame(footer, bg=PALETTE["bg"])
        inner.pack(fill="x", padx=SPACING["xl"], pady=SPACING["md"])
        self.next_button = FlatButton(inner, "", self.next_step, self.fonts, "success")
        # The last step has no button, but the footer keeps its height.
        height = self.next_button.winfo_reqheight()
        tk.Frame(inner, bg=PALETTE["bg"], width=0, height=height).pack(side="left")
        self.progress = ttk.Progressbar(
            inner, style="Santa.Horizontal.TProgressbar", mode="determinate"
        )
        self.status = paragraph(inner, "", self.fonts, "body", "text_muted")
        self.status.pack(fill="x", expand=True)

    def _next(self) -> str | None:
        """The step after the one on screen."""
        index = VIEWS.index(self.view) + 1
        return VIEWS[index] if index < len(VIEWS) else None

    def next_step(self) -> None:
        following = self._next()
        if following is not None:
            self.show(following)

    def show(self, view: str) -> None:
        """Switch to one of the VIEWS (ignored while an email job runs).

        The view on screen is not rebuilt either: its buttons would come back
        enabled, and a second delivery could start on top of the first.
        """
        if self.busy:
            self.outdated = self.outdated or view == self.view
            return
        unsaved = self.gift.flush()
        same = view == self.view
        positions = scroll_positions(self.content) if same else []
        picked = picked_keys(self.content) if same else []
        self.view = view
        self.refresh_header()
        for name, tab in self.header.tabs.items():
            tab.set_active(name == view)
        for child in self.content.winfo_children():
            child.destroy()
        self.progress.pack_forget()
        self.status.configure(text=self.t("gui.autosave"), fg=PALETTE["text_muted"])
        self.action_buttons = []
        self.outdated = False
        self.steps[view].build(self.content)
        restore_picked(self.content, picked)
        restore_positions(self.content, positions)
        following = self._next()
        if following is None:
            self.next_button.pack_forget()
        else:
            step = self.t(f"gui.nav_{following}")
            self.next_button.configure(text=f"{self.t('gui.next_step', step=step)}  →")
            self.next_button.pack(side="right", padx=(SPACING["lg"], 0), before=self.status)
        if unsaved:
            self.say(unsaved, ok=False)

    def refresh(self) -> None:
        self.show(self.view)

    def refresh_header(self) -> None:
        """The banner names the open event, counts the days and says how each step stands."""
        days = self.controller.days_left()
        key = {0: "gui.header_today", 1: "gui.header_tomorrow"}.get(days, "gui.header_days")
        self.header.set_event(self.controller.data.event.name, self.t(key, days=days))
        for view, step in self.controller.tab_states().items():
            self.header.tabs[view].set_state(step.state, self.t(step.key, **step.values))

    def close(self) -> None:
        """
        Close the window, asking first when something written would be lost.

        While emails are going out, say why it has to wait.
        """
        if self.busy:
            if self.wait_notice is None or not self.wait_notice.winfo_exists():
                self.wait_notice = MessageDialog(
                    self.root, self.fonts, self.catalog, self.t("errors.busy")
                )
            return
        if self.settings is not None and self.settings.winfo_exists() and self.settings.unsaved():
            self.settings.leave(self.close)
            return
        self.gift.flush()
        lost = self.controller.unsaved_gifts()
        if not lost:
            self.root.destroy()
        elif self.close_question is None or not self.close_question.winfo_exists():
            several = len(self.controller.data.events) > 1
            problems = "\n\n".join(
                f"«{event}»: {self.explain(problem)}" if several else self.explain(problem)
                for event, problem in lost
            )
            self.close_question = ConfirmDialog(
                self.root, self.fonts, self.catalog, self.t("gui.close_gift_title"),
                self.t("gui.close_gift", problems=problems), self.t("gui.close_anyway"),
                self.root.destroy, "danger", cancel=self.t("gui.back_to_fix"),
            )  # fmt: skip

    # -- windows -------------------------------------------------------------

    def open_events(self) -> EventsDialog | None:
        """The list of events, to open, create, rename or delete one."""
        if self.busy:
            return None
        self.keep_gift()  # what was just typed belongs to the event still open
        return EventsDialog(self)

    def open_settings(self, typed: TypedAccount | None = None) -> SettingsDialog | None:
        """The account (as it was being `typed`, if it was), the language and the folders."""
        if self.busy:
            return None
        self.keep_gift()
        self.settings = SettingsDialog(self, typed)
        return self.settings

    def keep_gift(self) -> None:
        """Save what is written in Gift before going on, or say that it cannot be."""
        unsaved = self.gift.flush()
        if unsaved:
            self.say(unsaved, ok=False)

    def start_tour(self) -> None:
        """Open the guided tour (by itself on the first start, or from the settings)."""
        if self.busy or self.tour is not None:
            return
        self.tour = GuidedTour(self)
        self.tour.start()

    def change_language(self, code: str) -> None:
        """Speak another language from now on, in the window and in the emails."""
        self.controller.set_language(code)
        self.catalog = Catalog(code)
        self.build()
        if self.tour is not None:
            self.tour.refresh()

    # -- shared pieces -------------------------------------------------------

    def button(
        self,
        parent: tk.Misc,
        text: str,
        command: Callable[[], object],
        kind: str = "secondary",
        size: str = "normal",
    ) -> FlatButton:
        """A button that knows whether it is on a card."""
        surface = "surface" if parent.cget("bg") == PALETTE["surface"] else "bg"
        return FlatButton(parent, text, command, self.fonts, kind, surface, size)

    def say(self, text: str, ok: bool = True) -> None:
        """Show how something went, in the footer."""
        self.status.configure(text=text, fg=PALETTE["green_text" if ok else "red_text"])

    def message(self, text: str, error: bool = True) -> None:
        MessageDialog(self.root, self.fonts, self.catalog, text, error)

    def report(self, text: str, ok: bool = False) -> None:
        """The outcome of a batch, both in the footer and in a message window."""
        self.say(text, ok=ok)
        self.message(text, error=not ok)

    def explain(self, error: Exception) -> str:
        """The user's-language reason for a failure."""
        if isinstance(error, InputError):
            return self.t(error.key, **error.values)
        if isinstance(error, LoginRejectedError):
            return self.t("errors.login_rejected")
        if isinstance(error, ServerUnreachableError):
            return self.t("errors.offline")
        if isinstance(error, MailboxRefusedError):
            return self.t("wishes.error_mailbox")
        if isinstance(error, WishesUnreadableError):
            return self.t(ideas_problem(error))
        if isinstance(error, EmailError):
            return self.t("gui.send_failed", error=error)
        logger.exception("Unexpected error in the window", exc_info=error)
        return self.t("errors.unexpected", error=error)

    def attempt(self, action: Callable[[], object], saved: bool = True) -> bool:
        """Run an edit, refresh the view and report; False when it was rejected."""
        try:
            action()
        except Exception as e:  # noqa: BLE001 - every failure is shown, never swallowed
            self.message(self.explain(e))
            return False
        self.refresh()
        if saved:
            self.say(self.t("gui.saved"))
        return True

    # -- background work -----------------------------------------------------

    def start_progress(self, key: str, total: int) -> Callable[[int, int], None]:
        """Show the progress bar for a batch; the returned callback feeds it from the worker."""
        self.progress_key = key
        self.progress.configure(maximum=total, value=0)
        self.progress.pack(fill="x", pady=(0, SPACING["xs"]), before=self.status)
        self.say(self.t(key, done=0, total=total))
        return lambda done, of: self.jobs.put(("progress", (done, of)))

    def set_busy(self, busy: bool) -> None:
        """While emails go out (or the account is checked) nothing else can start."""
        if busy:
            self.gift.flush()
        self.busy = busy
        if not busy and self.wait_notice is not None:
            if self.wait_notice.winfo_exists():
                self.wait_notice.close()
            self.wait_notice = None
        banner = [self.header.event_button, self.header.settings_button]
        for button in [*self.action_buttons, self.next_button, *banner]:
            if button.winfo_exists():
                button.set_enabled(not busy)
        self.gift.set_enabled(not busy)
        if self.settings is not None and self.settings.winfo_exists():
            self.settings.set_enabled(not busy)
        self.root.configure(cursor="watch" if busy else "")
        if not busy and self.outdated:
            self.refresh()

    def run_in_background(self, kind: str, work: Callable[[], object]) -> None:
        """Run network work on a thread, one at a time; its result comes back by the queue."""
        if self.busy:
            return
        self.set_busy(True)
        self.job = kind

        def worker() -> None:
            try:
                self.jobs.put((kind, work()))
            except Exception as e:  # noqa: BLE001 - handed to the window thread
                self.jobs.put(("error", e))

        threading.Thread(target=worker, name=f"santa-{kind}", daemon=True).start()
        self.root.after(POLL_MS, self.poll)

    def poll(self) -> None:
        """Apply what the worker reported; keep polling until it is done."""
        while True:
            try:
                kind, payload = self.jobs.get_nowait()
            except queue.Empty:
                self.root.after(POLL_MS, self.poll)
                return
            if kind == "progress" and isinstance(payload, tuple):
                done, total = payload
                self.progress.configure(value=done, maximum=max(total, 1))
                self.say(self.t(self.progress_key, done=done, total=total))
                continue
            self.set_busy(False)
            self.finish(kind, payload)
            return

    def finish(self, kind: str, payload: object) -> None:
        """Say how the work that was running went."""
        if kind == "error" and isinstance(payload, Exception):
            if self.job == "checked" and isinstance(payload, EmailError):
                known = isinstance(payload, (LoginRejectedError, ServerUnreachableError))
                text = self.explain(payload) if known else ""
                self._say_account(text or self.t("gui.account_failed", error=payload), ok=False)
                return
            self.refresh()  # part of a delivery may have gone out
            self.say(self.explain(payload), ok=False)
            self.message(self.explain(payload))
        elif kind == "checked":
            self._say_account(self.t("gui.account_ok"), ok=True)
        elif kind.startswith("wishes_"):
            self.wishes.finish(kind, payload)
        else:
            self.draw.finish(kind, payload)

    def _say_account(self, text: str, ok: bool) -> None:
        """How checking the account went: in the settings, or here once they are closed."""
        if self.settings is not None and self.settings.winfo_exists():
            self.settings.say(text, "green_text" if ok else "red_text")
        else:
            self.say(text, ok)


def enable_high_dpi() -> None:
    """Crisp text on scaled Windows displays (125 %, 150 %...) instead of a blurry bitmap."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def window_size(root: tk.Misc, width: int, height: int) -> tuple[int, int]:
    """A size given at 100 % scaling, in this display's pixels and never bigger than it."""
    scale = ui_scale(root)
    room = root.winfo_screenheight() - round(90 * scale)  # the title bar and the taskbar
    return min(round(width * scale), root.winfo_screenwidth()), min(round(height * scale), room)


def main() -> int:
    """Open the window. Returns the process exit code."""
    enable_high_dpi()
    folders = app_paths()
    configure_logging(log_dir=folders.log_dir, console=False)
    for copied in migrate_legacy_files(folders, Path.cwd()):
        logger.info("Copied %s from the project folder to %s", copied.name, copied.parent)
    try:
        root = tk.Tk()
    except tk.TclError as e:
        logger.error("Cannot open the window: %s", e)
        if sys.stderr is not None:
            print(f"Cannot open the window: {e}", file=sys.stderr)
        return 1
    controller = GuiController(folders)
    width, height = window_size(root, 1120, 780)
    x = max((root.winfo_screenwidth() - width) // 2, 0)
    y = max((root.winfo_screenheight() - height) // 3, 0)
    root.geometry(f"{width}x{height}+{x}+{y}")
    SantaApp(root, controller)
    logger.info("Window opened")
    root.mainloop()
    return 0
