"""The window with what all the events share: the Gmail account, the language, the folders."""

from __future__ import annotations

import os
import subprocess
import sys
import tkinter as tk
import webbrowser
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from typing import TYPE_CHECKING

from invisible_friend.gui.controller import InputError, mask_email
from invisible_friend.gui.dialogs import ThemedDialog
from invisible_friend.gui.theme import PALETTE, SPACING
from invisible_friend.gui.widgets import FlatButton, card, entry, label
from invisible_friend.i18n import available_languages

if TYPE_CHECKING:
    from invisible_friend.gui.app import SantaApp

APP_PASSWORDS_URL = "https://myaccount.google.com/apppasswords"
WRAP = 560


class SettingsDialog(ThemedDialog):
    """Settings; the account is saved with its button, the language as soon as it is chosen."""

    def __init__(self, app: SantaApp) -> None:
        super().__init__(app.root, app.fonts, app.catalog, app.t("gui.settings_title"))
        self.app = app
        self._account()
        self._language()
        self._folders()
        row = self.buttons((app.t("gui.close"), self.close, "secondary"))
        self.tutorial_button = FlatButton(
            row, f"★  {app.t('gui.show_tutorial')}", self.start_tour, app.fonts, "gold"
        )
        self.tutorial_button.pack(side="left")
        self.present()

    def _section(self, key: str) -> tk.Frame:
        panel = card(self.body)
        panel.pack(fill="x", pady=(0, SPACING["md"]))
        self._heading(panel, key).pack(fill="x")
        return panel

    def _heading(self, parent: tk.Misc, key: str) -> tk.Label:
        return label(parent, self.t(key), self.fonts, "title", "gold", "surface")

    # -- the account ---------------------------------------------------------

    def _account(self) -> None:
        controller = self.app.controller
        panel = self._section("gui.sender_title")
        label(
            panel, self.t("gui.sender_help"), self.fonts, "small", "text_muted", "surface", WRAP
        ).pack(fill="x")  # fmt: skip
        self.link = label(
            panel, self.t("gui.app_password_link"), self.fonts, "small", "gold", "surface"
        )
        self.link.configure(cursor="hand2")
        self.link.pack(anchor="w", pady=(0, SPACING["sm"]))
        self.link.bind("<Button-1>", lambda _event: webbrowser.open(APP_PASSWORDS_URL))

        form = tk.Frame(panel, bg=PALETTE["surface"])
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        self.address = tk.StringVar(form, value=controller.sender() or "")
        self.password = tk.StringVar(form, value=os.environ.get("PASSWORD", ""))
        self.show_password = tk.BooleanVar(form, value=False)
        self.address_entry = entry(form, self.address, self.fonts)
        self.password_entry = entry(form, self.password, self.fonts, show="•")
        for row, (key, field) in enumerate(
            (("gui.field_sender", self.address_entry), ("gui.field_password", self.password_entry))
        ):
            label(form, self.t(key), self.fonts, "section", "text", "surface").grid(
                row=row, column=0, sticky="w", padx=(0, SPACING["lg"])
            )
            field.grid(row=row, column=1, sticky="we", pady=SPACING["xs"])
        ttk.Checkbutton(
            form, text=self.t("gui.show_password"), variable=self.show_password,
            style="Santa.TCheckbutton",
            command=lambda: self.password_entry.configure(
                show="" if self.show_password.get() else "•"
            ),
        ).grid(row=1, column=2, sticky="w", padx=(SPACING["md"], 0))  # fmt: skip

        bar = tk.Frame(panel, bg=PALETTE["surface"])
        bar.pack(fill="x", pady=(SPACING["sm"], 0))
        self.save_button = FlatButton(
            bar, self.t("gui.save"), self.save_account, self.fonts, "success", "surface"
        )
        self.save_button.pack(side="left")
        self.check_button = FlatButton(
            bar, self.t("gui.check_account"), self.check_account, self.fonts, surface="surface"
        )
        self.check_button.pack(side="left", padx=(SPACING["sm"], 0))
        self.status = label(panel, "", self.fonts, "body", "text_muted", "surface", WRAP)
        self.status.pack(fill="x", pady=(SPACING["sm"], 0))
        if controller.has_credentials():
            sender = mask_email(controller.sender() or "")
            self.say(self.t("gui.sender_configured", sender=sender), "text_muted")
        else:
            self.say(self.t("gui.sender_missing"), "gold")

    def say(self, text: str, colour: str = "green_text") -> None:
        """How the account stands, under its form."""
        self.status.configure(text=text, fg=PALETTE[colour])

    def save_account(self) -> bool:
        """Keep what is written; False when something is wrong with it."""
        app = self.app
        try:
            app.controller.save_sender(self.address.get(), self.password.get())
        except Exception as e:  # noqa: BLE001 - shown to the user
            self.say(app.explain(e), "red_text")
            return False
        app.refresh()
        self.say(self.t("gui.sender_saved"))
        return True

    def check_account(self) -> None:
        """Sign in with what is on screen, saving it first, and send nothing."""
        controller = self.app.controller
        known = (controller.sender() or "", os.environ.get("PASSWORD", ""))
        saved = controller.has_credentials() and known == (self.address.get(), self.password.get())
        if not saved and not self.save_account():
            return
        self.say(self.t("gui.checking"), "text_muted")
        self.app.run_in_background("checked", controller.check_account)

    def set_enabled(self, enabled: bool) -> None:
        """Nothing changes here while the account is being checked; it can be closed."""
        for button in (self.save_button, self.check_button, self.tutorial_button):
            button.set_enabled(enabled)
        self.language_box.configure(state="readonly" if enabled else "disabled")

    # -- the rest ------------------------------------------------------------

    def _language(self) -> None:
        languages = available_languages()
        panel = card(self.body)
        panel.pack(fill="x", pady=(0, SPACING["md"]))
        self._heading(panel, "gui.field_language").pack(side="left")
        self.language = tk.StringVar(panel, value=languages[self.app.controller.data.language])
        self.language_box = ttk.Combobox(
            panel, textvariable=self.language, values=list(languages.values()),
            state="readonly", width=16, style="Santa.TCombobox", font=self.fonts["body"],
        )  # fmt: skip
        self.language_box.pack(side="right", padx=(SPACING["lg"], 0))
        self.language_box.bind("<<ComboboxSelected>>", lambda _event: self.change_language())

    def change_language(self) -> None:
        """Turn the window into another language, this dialog included."""
        code = {name: code for code, name in available_languages().items()}[self.language.get()]
        if code == self.app.controller.data.language:
            return
        try:
            self.app.change_language(code)
        except InputError as e:
            self.app.message(self.app.explain(e))
            return
        self.close()
        self.app.open_settings()

    def _folders(self) -> None:
        panel = self._section("gui.folders")
        paths = self.app.controller.paths
        grid = tk.Frame(panel, bg=PALETTE["surface"])
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)
        for row, (key, folder) in enumerate(
            (
                ("gui.folder_config", paths.config_dir),
                ("gui.folder_data", paths.data_dir),
                ("gui.folder_logs", paths.log_dir),
            )
        ):
            label(grid, self.t(key), self.fonts, "body", "text", "surface").grid(
                row=row, column=0, sticky="w", padx=(0, SPACING["md"])
            )
            label(
                grid, str(folder), self.fonts, "small", "text_muted", "surface", WRAP - 200
            ).grid(row=row, column=1, sticky="we")  # fmt: skip
            FlatButton(
                grid, self.t("gui.open_folder"), self._opener(folder), self.fonts,
                surface="surface", size="small",
            ).grid(row=row, column=2, padx=(SPACING["md"], 0), pady=(SPACING["xs"], 0))  # fmt: skip

    def _opener(self, folder: Path) -> Callable[[], None]:
        return lambda: open_folder(folder)

    def start_tour(self) -> None:
        self.close()
        self.app.start_tour()


def open_folder(folder: Path) -> None:
    """Open a folder in the system's file manager, creating it first."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(folder)  # noqa: S606 - opens our own app folder in Explorer
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(folder)])  # noqa: S603, S607 - fixed argv
    else:
        subprocess.Popen(["xdg-open", str(folder)])  # noqa: S603, S607 - fixed argv
