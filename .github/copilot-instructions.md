# GitHub Copilot Instructions — InvisibleFriend

> This file is kept in sync with `CLAUDE.md` (repo root). See it for the full picture.

Secret Santa (Amigo Invisible) organiser in **Python**: a Tkinter window and a CLI sharing one
settings file. It keeps separate **events** (Christmas, Epiphany...), each with its own
participants (who may sit a draw out), restrictions, groups, gift details and history; it generates the
assignment as a single cycle that avoids the pairs of the event's last draws, emails each participant
their assigned person over Gmail SMTP and archives every real send for a year (longer if the next
draw must avoid it). Packaged app under
`src/invisible_friend/`; the executable is built with PyInstaller.

## Always Remember
- **Never commit secrets or personal data.** Settings, `.env`, draws and logs live in the per-user
  app folders (`paths.py`), outside the repo; a checkout's legacy `config/settings.yaml`, `.env`,
  `output/`, `logs/` stay gitignored. Only the `*.example.*` templates (fake names) are versioned.
- **Sending email is opt-in**: the CLI simulates unless `--send`; the window sends only after a
  confirmation. Only a real send reads the credentials.
- **Nothing may reveal who gives to whom**: the draw is DEBUG-only (`--debug`); INFO names a
  message's recipient, never their receiver; givers are logged and listed in the participants'
  order, never in draw order. `--hide-draw` keeps it off the console (excludes `--debug`).
- **Language split**: code is **English**. Every text the window or an email shows lives in
  `locales/<code>.json` (`es` default, `en`), read through `i18n`; both keep the same keys.
- **Tests never touch the outside world**: no SMTP socket, no real `.env` / settings / app folders
  (`INVISIBLE_FRIEND_HOME` points at a temp folder). Patch `smtplib.SMTP_SSL`, fake names only.
- **Don't commit or push** unless explicitly asked.

## Stack
- **Python ≥3.11** (developed on 3.14) with **Tkinter**
- `PyYAML` ≥6.0 — read and write `settings.yaml`
- `python-dotenv` ≥1.0 — read the app folder's `.env`
- stdlib `smtplib` + `ssl` — Gmail SMTP over SSL (port 465)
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
  `oversized_group()`, `shared_addresses()`, `avoid_past_draws`, `continues`), `ConfigData`,
  `is_valid_email()`.
- `exceptions.py` — `InvisibleFriendError` + `ConfigError` / `EmailError` / `ValidationError` /
  `AssignmentError` and their subclasses, `AlreadySentError`.
- `validators.py` — `PairValidator`: symmetric restrictions, `validate_cycle()` (wrap-around too),
  `avoiding()` (a stricter copy, for earlier draws).
- `services/secret_santa.py` — shuffle + cycle up to `max_attempts`, then a bounded systematic
  search (`ImpossibleDrawError` only when proven); returned in the participants' order. `previous`
  draws are avoided both ways, then allow swaps, then repeats (`Overlap`); restrictions and
  groups never yield. `draws_to_avoid(options)` looks back by the most restricted player's options.
- `services/email_service.py` — one SMTP session per batch: `send_assignments()`,
  `send_test_emails()` (progress, `on_delivery`, `on_session`), `check_login()`; opening the
  session raises `ServerUnreachableError` / `LoginRejectedError`.
- `templates/email_template.py` + `i18n.py` + `locales/` — email copy and window texts, ES/EN.
- `history.py` — `DrawHistory`: dated records per event (`history/<id>`) with per-person
  delivery, resend updates, `current(gift)`, `previous()` / `previous_draws()` (what a new draw
  avoids), pruned after a year unless the next draw needs them.
- `utils/` — `configure_logging(debug, log_dir, console)`; `FileHandler` (JSON, atomic owner-only writes).
- `__main__.py` — `InvisibleFriendApp` (`deliver()` archives before the first email, then each outcome;
  a second draw for the same exchange needs `--again`) + CLI. Builds the draw's rules from
  `forbidden_pairs()` and refuses an oversized group by name.
- `gui/` — `controller.py` (all logic, no Tk), `app.py`, `dialogs.py`, `groups_dialog.py`, `tour.py`,
  `widgets.py`, `theme.py`.

## Conventions
- Read config from `Config` / `GuiController`, not scattered `os.getenv`. New code logs via
  `get_logger(__name__)`, not `print`. Type-hint new public functions (`disallow_untyped_defs`).
- Window logic lives in `GuiController` (tested without Tk); colours and fonts come from `theme.py`.
- Raise the project's own exceptions, chained with `raise ... from e`. Layering points downward only.
- **Domain invariants**: single cycle, no fixed points, everyone gives and receives once, symmetric
  restrictions, no two members of a group together; earlier draws may give way (said without names), restrictions and groups never; a resend reuses the archived draw. Only the open event's active people are drawn
  and emailed. Assert invariants over many runs.
