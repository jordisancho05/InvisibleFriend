# GitHub Copilot Instructions — InvisibleFriend

> This file is kept in sync with `CLAUDE.md` (repo root). See it for the full picture.

Secret Santa (Amigo Invisible) organiser in **Python**: a Tkinter window and a CLI sharing one
settings file. It keeps separate **events** (Christmas, Epiphany...), each with its own
participants (who may sit a draw out), restrictions, groups, gift details and history; it generates the
assignment as a single cycle that avoids the pairs of the event's last draws, emails each participant
their assigned person over Gmail SMTP (with that person's gift ideas, if the event asks for them by
email and reads the replies over IMAP) and archives every real send for a year (longer if the next
draw must avoid it). Packaged app under
`src/invisible_friend/`; the executable is built with PyInstaller.

## Always Remember
- **Never commit secrets or personal data.** Settings, `.env`, draws and logs live in the per-user
  app folders (`paths.py`), outside the repo; a checkout's legacy `config/settings.yaml`, `.env`,
  `output/`, `logs/` stay gitignored. Only the `*.example.*` templates (fake names) are versioned.
- **Sending email is opt-in**: the CLI simulates unless `--send`; the window sends only after a
  confirmation. Only a real send reads the credentials.
- **The mailbox is the user's own**: replies are read on request or right before a confirmed send,
  read-only, and only those with the request's code; never mark, move or delete one. What people wrote
  never goes to the log.
- **Nothing may reveal who gives to whom**: the draw is DEBUG-only (`--debug`); INFO names a
  message's recipient, never their receiver; givers are logged and listed in the participants'
  order, never in draw order. `--hide-draw` keeps it off the console (excludes `--debug`). The ideas
  say who asked for what, never who gives to them.
- **Language split**: code is **English**. Every text the window or an email shows lives in
  `locales/<code>.json` (`es` default, `en`), read through `i18n`; both keep the same keys.
- **Tests never touch the outside world**: no SMTP socket, no real `.env` / settings / app folders
  (`INVISIBLE_FRIEND_HOME` points at a temp folder). Patch `smtplib.SMTP_SSL` and
  `imaplib.IMAP4_SSL` (`tests/mailbox.py`), fake names only.
- **Don't commit or push** unless explicitly asked.

## Stack
- **Python ≥3.11** (developed on 3.14) with **Tkinter**
- `PyYAML` ≥6.0 — read and write `settings.yaml`
- `python-dotenv` ≥1.0 — read the app folder's `.env`
- stdlib `smtplib` + `ssl` — Gmail SMTP over SSL (port 465); `imaplib` — the replies (port 993)
- Dev: `pytest`, `pytest-cov`, `pytest-mock`, `ruff`, `mypy`, `types-PyYAML` (the `dev` extra).
- Build: `pyinstaller` (the `build` extra).

## Run & Test
```powershell
pip install -e ".[dev]"          # editable install + dev tools
python gui.py                     # the window
.\run.bat                         # same, for people: finds Python, prepares .venv (also run.sh / run.command)
python main.py                    # generate → print → save JSON → SIMULATE the emails
python main.py --send             # actually send (and archive the draw)
python main.py --debug            # also record the draw itself in the log file
python main.py --send --hide-draw # send without printing who got whom
python main.py --send --again     # a second, different draw for the same exchange
python main.py --event Reyes      # another event than the one last opened
pytest                            # test suite (no network, no SMTP)
ruff check . ; mypy src           # lint + types
.\build-local.ps1                 # the executable (needs the build extra)
```

## Architecture (`src/invisible_friend/`)
- `paths.py` — per-OS app folders (`app_paths()`, `INVISIBLE_FRIEND_HOME`), one-off legacy copy.
- `config.py` — `Config`: app folder `.env` + YAML → `ConfigData` (events, the open one,
  `language`; a legacy single-event file still loads);
  `save_settings()` / `write_credentials()`; anything malformed → `ConfigError`.
- `models.py` — `Person` (equality/hash **by name**, `active`), `Assignment`, `GiftDetails`,
  `Group`, `EventData` (`players`, `groups`, `forbidden_pairs()`, `fewest_options()`,
  `oversized_group()`, `shared_addresses()`, `avoid_past_draws`, `continues`, `ask_wishes`),
  `Wish`, `ConfigData`,
  `is_valid_email()`.
- `exceptions.py` — `InvisibleFriendError` + `ConfigError` / `EmailError` / `ValidationError` /
  `AssignmentError` and their subclasses, `AlreadySentError`, `WishesUnreadableError`.
- `validators.py` — `PairValidator`: symmetric restrictions, `validate_cycle()` (wrap-around too),
  `avoiding()` (a stricter copy, for earlier draws).
- `services/secret_santa.py` — shuffle + cycle up to `max_attempts`, then a bounded systematic
  search (`ImpossibleDrawError` only when proven); returned in the participants' order. `previous`
  draws are avoided both ways, then allow swaps, then repeats (`Overlap`); restrictions and
  groups never yield. `draws_to_avoid(options)` looks back by the most restricted player's options.
- `services/email_service.py` — one SMTP session per batch: `send_assignments()`,
  `send_test_emails()`, `send_wish_requests()` (progress, `on_delivery`, `on_session`),
  `check_login()`; opening the
  session raises `ServerUnreachableError` / `LoginRejectedError`.
- `services/reply_service.py` — `ReplyService.fetch()`: the replies to a request for ideas, over IMAP;
  one that cannot be understood never stops the rest.
- `replies.py` — what a reply really says, and `classify()`: ideas, "I don't know" or nothing.
- `wishes.py` — `WishStore` (`wishes/<id>.json`: who was asked, replies, corrections),
  `wishes_for_draw()` (`None` = the emails say nothing about ideas), `prune_wishes()`. A file that
  cannot be read is an error, never "nobody was asked".
- `templates/email_template.py` + `i18n.py` + `locales/` — email copy and window texts, ES/EN.
- `people_list.py` — `read_people()`: the people in a pasted text, and what is wrong with the rest;
  it never guesses a pairing and never logs the text.
- `history.py` — `DrawHistory`: dated records per event (`history/<id>`) with per-person
  delivery, resend updates, `current(gift)`, `previous()` / `previous_draws()` (what a new draw
  avoids), pruned after a year unless the next draw needs them.
- `utils/` — `configure_logging(debug, log_dir, console)`; `FileHandler` (JSON, atomic owner-only writes, `delete()`).
- `__main__.py` — `InvisibleFriendApp` (`deliver()` archives before the first email, then each outcome;
  a second draw for the same exchange needs `--again`) + CLI. Builds the draw's rules from
  `forbidden_pairs()` and refuses an oversized group by name.
- `gui/` — `controller.py` and `wish_desk.py` (all logic, no Tk; `tab_states()`, `checklist()` and
  `trials()` say how each step stands; an edit that cannot be saved is undone; a wrong value in Gift
  waits as `gift_draft` and holds up the draw and the request for ideas), `app.py` (three steps, footer, worker threads), `header.py`
  (snow, open event, tabs), the steps `people_view.py`, `gift_view.py` + `wish_view.py` and
  `draw_view.py`, the separate windows `dialogs.py`, `events_dialog.py`, `settings_dialog.py`,
  `groups_dialog.py`, `paste_dialog.py`, and `lists.py` (`PickList`: the marked row and its
  shortcuts), `tour.py`, `widgets.py`, `theme.py`.

## Conventions
- Read config from `Config` / `GuiController`, not scattered `os.getenv`. New code logs via
  `get_logger(__name__)`, not `print`. Type-hint new public functions (`disallow_untyped_defs`).
- Window logic lives in `GuiController` (tested without Tk); colours and fonts come from `theme.py`.
  A row's shortcuts call its own button. A wrong value in Gift or an unsaved account asks before being lost.
- Raise the project's own exceptions, chained with `raise ... from e`. Layering points downward only.
- **Domain invariants**: single cycle, no fixed points, everyone gives and receives once, symmetric
  restrictions, no two members of a group together; earlier draws may give way (said without names), restrictions and groups never; a resend reuses the archived draw
  and its ideas, which are locked once it is sent. Asking for ideas is optional and never holds up a draw. Only the open event's active people are drawn
  and emailed. Assert invariants over many runs.
