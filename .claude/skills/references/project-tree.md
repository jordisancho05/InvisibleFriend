# InvisibleFriend — Project Structure

> Structure reference. The authoritative guide (stack, run, conventions, gotchas) lives in `CLAUDE.md`
> (root). Detailed architecture lives in `project-architecture.md`.

## Directory tree
```text
Pinvisiblefriend/
├── pyproject.toml            # Metadata + version (SemVer) + deps/extras (dev, build) + tool config
├── main.py                   # CLI launcher: `python main.py [--send [--again]] [--debug | --hide-draw] [--config P] [--event E] [--output P]`
├── gui.py                    # Window launcher: `python gui.py` (`pythonw gui.py`: no console)
├── run.bat / .sh / .command  # For people: find Python 3.11+ and hand over to scripts/launch.py
├── build-local.ps1 / .bat / .sh  # Lint + tests, then PyInstaller one-file .exe + one-dir .zip
├── CHANGELOG.md              # Keep a Changelog format
├── README.md                 # User-facing docs
├── CLAUDE.md                 # Agent guide; mirrored by .github/copilot-instructions.md
├── LICENSE / NOTICE.md       # MIT + third-party attributions
├── .env.example              # Template for the app folder's .env
├── assets/
│   └── icon.ico              # Executable icon, drawn by scripts/make_icon.py
├── config/
│   └── settings.example.yaml # Template with fake names (the real one lives in the app folder)
├── src/
│   └── invisible_friend/
│       ├── __init__.py       # __version__ from installed metadata
│       ├── __main__.py       # InvisibleFriendApp (+ deliver) + parse_args() + main()
│       ├── paths.py          # Per-OS app folders, INVISIBLE_FRIEND_HOME, legacy copy
│       ├── config.py         # Config: app .env + YAML (events) → ConfigData; save_settings, write_credentials
│       ├── models.py         # Person / Assignment / GiftDetails / EventData / ConfigData, slugify, is_valid_email
│       ├── exceptions.py     # InvisibleFriendError and its subclasses
│       ├── validators.py     # PairValidator (symmetric frozenset restrictions)
│       ├── i18n.py           # Catalog: window + email texts, fallback to English
│       ├── people_list.py    # read_people(): people in a pasted text + what is wrong with the rest
│       ├── history.py        # DrawHistory: dated records per event, per-person delivery, yearly prune
│       ├── replies.py        # What a reply says: cleaning, ideas or "I don't know", the subject's code
│       ├── wishes.py         # WishStore: who was asked for ideas, replies, corrections
│       ├── locales/
│       │   ├── es.json       # Spanish texts (default)
│       │   └── en.json       # English texts
│       ├── services/
│       │   ├── secret_santa.py   # SecretSantaService: cycle + retries, participants' order
│       │   ├── email_service.py  # EmailService: one SMTP session per batch, test emails, login check
│       │   └── reply_service.py  # ReplyService: the replies with ideas, over IMAP, read-only
│       ├── templates/
│       │   └── email_template.py # EmailTemplate: assignment and test emails from the catalogues
│       ├── gui/
│       │   ├── controller.py # GuiController: all the window's logic, no Tk
│       │   ├── wish_desk.py  # WishDesk: the logic of the ideas, no Tk
│       │   ├── app.py        # SantaApp: the three steps, footer, worker threads; main()
│       │   ├── header.py     # ChristmasHeader: snow, lights, the open event, the tabs
│       │   ├── people_view.py # Step 1: people, pairs, groups, the earlier-draws switch
│       │   ├── gift_view.py  # Step 2: date and budget, beside the ideas
│       │   ├── wish_view.py  # The ideas panel and one person's dialog
│       │   ├── draw_view.py  # Step 3: checklist, tests, send, deliveries, earlier draws
│       │   ├── dialogs.py    # Person / pair / event / recipients / confirm / message / text
│       │   ├── events_dialog.py    # The list of events: open, create, rename, delete
│       │   ├── settings_dialog.py  # Gmail account, language, folders, the tour again
│       │   ├── groups_dialog.py  # Create or edit a group (a family...)
│       │   ├── paste_dialog.py # The box to paste a list of participants
│       │   ├── tour.py       # Guided tour (Continue / Skip)
│       │   ├── lists.py      # PickList / RowList (rows with buttons and shortcuts), ScrollArea
│       │   ├── widgets.py    # FlatButton, card, split, paragraph, table, window icon
│       │   ├── theme.py      # Palette (WCAG-checked), fonts, ttk styles
│       │   └── __main__.py   # python -m invisible_friend.gui
│       └── utils/
│           ├── logger.py         # get_logger() + configure_logging(debug, log_dir, console)
│           └── file_handler.py   # FileHandler: JSON save/load, atomic writes, delete
├── tests/
│   ├── conftest.py           # Fixtures; autouse: INVISIBLE_FRIEND_HOME → temp folder
│   ├── test_paths.py / test_history.py / test_i18n.py
│   ├── test_config.py / test_models.py / test_validators.py / test_secret_santa.py
│   ├── test_email_service.py / test_email_template.py / test_file_handler.py / test_logger.py
│   ├── mailbox.py            # An in-memory IMAP mailbox for the tests
│   ├── user_input.py         # Clicks and keys on widgets, with the test window out of sight
│   ├── test_replies.py / test_reply_service.py / test_wishes.py / test_wish_desk.py
│   ├── test_main.py          # Pins that the default run never sends email
│   ├── test_groups.py        # Groups, from the settings file to the window
│   ├── test_gui_controller.py  # The window's logic, no display needed
│   ├── test_gui_app.py       # Tk smoke tests (skipped without a display)
│   ├── test_people_list.py / test_paste_dialog.py  # Pasting a list: reading it; adding it, window
│   ├── test_gui_lists.py     # Rows, boxes to tick, tags and scrolling (needs a display too)
│   ├── test_gui_theme.py     # Every text/background pair clears WCAG AA (4.5:1)
│   ├── test_launch.py        # scripts/launch.py, installing nothing and opening no window
│   └── test_version.py
├── scripts/
│   ├── demo.py               # Demonstration script (not production code)
│   ├── launch.py             # Prepares .venv and opens the window; called by run.bat / .sh / .command
│   └── make_icon.py          # Draws assets/icon.ico with no third-party library
├── .github/
│   ├── copilot-instructions.md
│   └── workflows/
│       ├── ci.yml            # Lint, format, types, tests on 3.11-3.13 (Linux) and 3.12 (Windows: the window's too)
│       └── release.yml       # On a version bump: build the .exe/.zip and publish a Release
├── .plan/                    # Plans (planner→implementer)
├── .venv/                    # Virtual environment — gitignored
└── .claude/skills/{caveman,planner,implementer,pr-review,references}/
```

## Notes
- **Two names, one project**: the source package is `invisible_friend` (underscore, under `src/`);
  the distribution is `invisible-friend` (hyphen, in `pyproject.toml`). Don't mix them in imports.
- **Runtime data lives outside the repo**, in the per-user app folders (`paths.py`): `settings.yaml`
  and `.env` in the config folder; `draws/<event>.json`, `history/<event>/`, `wishes/<event>.json` and `logs/` in the
  data/log folders. A checkout's legacy `config/settings.yaml`, `.env`, `output/` and `logs/` are gitignored
  and copied into the app folder on the first run.
- `build/`, `dist/` and `*.spec` (PyInstaller) are gitignored.
- Entry points: `python main.py` / `python -m invisible_friend` / `invisible-friend` (CLI, simulates
  by default) and `python gui.py` / `python -m invisible_friend.gui` / `invisible-friend-gui` (window).
- The venv is `.venv/` (gitignored). Don't reintroduce broad ignore patterns like `[Ss]cripts` — they
  would silently hide `scripts/`.
