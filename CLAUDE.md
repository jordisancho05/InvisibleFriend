# CLAUDE.md

Guidance for Claude Code (and other agents) working in this repo. `.github/copilot-instructions.md`
is kept in sync with this file.

## What this is
Secret Santa (Amigo Invisible) organiser in **Python**, with a Tkinter window and a CLI that share
one settings file. It keeps one or more **events** (Christmas, Epiphany...), each with its own
participants (who may sit a draw out), forbidden pairs and groups, gift details and history; generates the
assignment as a single cycle that avoids the pairs of the event's last draws, emails each
participant their assigned person over Gmail SMTP (with that person's gift ideas, if the event asks
for them by email and reads the replies over IMAP), and archives every real send in the event's
history, kept for a year (longer if the next draw must avoid it). Packaged app under `src/invisible_friend/`; the window is
`gui/`, the executable is built with PyInstaller.

## Always Remember
- **Never commit secrets or personal data.** The settings (`settings.yaml`: real names and emails),
  the `.env` (`MAILSENDER` / `PASSWORD`), the draws and the logs live in the **per-user app
  folders** (`paths.py`: `%APPDATA%` / `%LOCALAPPDATA%\InvisibleFriend`, `~/Library/...`, XDG on
  Linux), outside the repo. A checkout's legacy `config/settings.yaml`, `.env`, `output/` and
  `logs/` stay gitignored. Only the `*.example.*` templates are versioned, with fake names.
- **Sending email is opt-in.** The CLI simulates by default (`simulate=True` / `send=False`); only
  `--send` opens an SMTP connection and reads the credentials. The window sends only after a
  confirmation dialog. Never flip a default to send.
- **The mailbox is the user's own.** Replies are read only on request (or right before a confirmed
  send), with the folder opened read-only and `BODY.PEEK`, and only messages with the request's code
  in the subject. Never mark, move or delete one. What people wrote never goes to the log: counts only.
- **Nothing may reveal who gives to whom.** The draw is logged at **DEBUG only** (`--debug`); INFO
  may name the *recipient* of a message (`Email sent to Alice`), never their *receiver*. Givers are
  always processed, logged and listed in the **participants' order** (or alphabetically), never in
  draw order — in cycle order each giver's receiver is just the next name, so an ordered list of
  recipients is the whole draw. `--hide-draw` keeps the draw off the console (so it excludes
  `--debug`); the window shows a result only behind a warning and a second click. The ideas
  say who asked for what, never who gives to them.
- **Language split**: code is **English** — identifiers, docstrings, comments, log messages, CLI
  output, build scripts. **Every text a person reads in the window or in an email lives in
  `src/invisible_friend/locales/<code>.json`** (`es`, the default, and `en`), read through `i18n`.
  Don't put Spanish or user-facing copy in code; both catalogues must keep the same keys and
  placeholders (tested).
- **Tests never touch the outside world**: no SMTP socket, no real `.env` or settings, no real app
  folders. The autouse fixture points `INVISIBLE_FRIEND_HOME` at a temporary folder; patch
  `smtplib.SMTP_SSL` and `imaplib.IMAP4_SSL` (`tests/mailbox.py` has an in-memory one); fake names only. Tk tests skip themselves where Tk cannot start, except under
  `REQUIRE_TK` (the CI's Windows job and the release), where that is a failure.
- **Don't commit or push** unless explicitly asked.

## Stack
- **Python ≥3.11** (developed on 3.14) with **Tkinter** (stdlib; `python3-tk` on Linux)
- `PyYAML` ≥6.0 — read and write `settings.yaml`
- `python-dotenv` ≥1.0 — read the app folder's `.env`
- stdlib `smtplib` + `ssl` — Gmail SMTP over SSL (port 465); `imaplib` — the replies (port 993)
- Dev: `pytest`, `pytest-cov`, `pytest-mock`, `ruff`, `mypy`, `types-PyYAML` (the `dev` extra).
- Build: `pyinstaller` (the `build` extra), only for the executable.

## Run & Test
```powershell
python -m venv .venv; .venv\Scripts\Activate.ps1
pip install -e ".[dev]"          # editable install + dev tools
python gui.py                     # the window (also: python -m invisible_friend.gui, invisible-friend-gui)
.\run.bat                         # same, for people: finds Python, prepares .venv (also run.sh / run.command)
python main.py                    # generate → print → save JSON → SIMULATE the emails
python main.py --send             # actually send (and archive the draw)
python main.py --debug            # also record the draw itself in the log file
python main.py --send --hide-draw # send without printing who got whom (organiser who takes part)
python main.py --send --again     # a second, different draw for the same exchange (refused without it)
python main.py --event Reyes      # another event than the one last opened (name or id)
pytest                            # test suite (no network, no SMTP, no real app folders)
ruff check . ; mypy src           # lint + types
pip install -e ".[dev,build]"; .\build-local.ps1   # the executable (also .bat / .sh)
```
Settings and secrets live in the app folders (the window writes them; `config/settings.example.yaml`
and `.env.example` document them). Full commands: `.claude/skills/references/common-commands.md`.

## Architecture (`src/invisible_friend/`)
- `paths.py` — `app_paths()` → `AppPaths` (config, data, log folders per OS; `INVISIBLE_FRIEND_HOME`
  overrides all) with `settings_file`, `env_file`, `history_dir` and, per event,
  `event_history_dir(id)` (`history/<id>`), `draw_file(id)` (`draws/<id>.json`) and
  `wishes_file(id)` (`wishes/<id>.json`).
  `migrate_legacy_files()` copies a checkout's `config/settings.yaml` / `.env` once, never
  overwriting. Resolving creates nothing.
- `config.py` — `Config(config_path, env_path, event)`: loads the app folder's `.env` (env vars
  win), parses the YAML into `ConfigData` — an `events` list, or the legacy top-level
  participants / restrictions / groups / gift read as one event — and opens `event` (name or id) or
  `app.active_event`. Exposes `event` / `events` / `participants` / `players` / `restrictions` /
  `gift` (the open event's), `max_attempts` / `smtp_*` / `language` / `data`, and
  `email_sender` / `email_password` from env. Anything missing or malformed → `ConfigError`. `save_settings()` writes the YAML back (atomic, header,
  pairs and group members inline, `groups` only when there are any); `write_credentials()` writes the `.env` (atomic, owner-only, keeps other keys,
  updates `os.environ`).
- `models.py` — `Person` (name + well-formed email + `active`; hashed and compared **by name
  only**), `Assignment`, `GiftDetails` (frozen: exchange day/month, `min_budget`, optional
  `max_budget`; rejects an impossible date and a maximum below the minimum), `EventData` (id,
  name, participants, restrictions, `groups`, gift, `avoid_past_draws` (on by default), `continues` (id of the
  event it was copied from), `ask_wishes` (off by default); `players` = the active ones, `shared_addresses()` = players
  with one same email, `forbidden_pairs()` = restrictions + every pair inside a group,
  `fewest_options()` = how many the most restricted player may draw, `oversized_group()` = the one
  with more than half of the players), `Group` (name + member names), `Wish` (what somebody would
  like: `ideas` / `unsure` / `none` + their words), `ConfigData` (`earlier_events()` follows `continues`; events +
  `active_event` + the shared language / SMTP / `max_attempts`; `participants` / `restrictions` /
  `gift` delegate to the open event), `slugify()` / `unique_id()`, `is_valid_email()`.
- `exceptions.py` — `InvisibleFriendError` base + `ConfigError`, `EmailError` (with
  `ServerUnreachableError`, `LoginRejectedError`, `MailboxRefusedError`), `ValidationError`, `AssignmentError` (with
  `ImpossibleDrawError`), `AlreadySentError`, `WishesUnreadableError` (with `WishesDamagedError`).
- `validators.py` — `PairValidator`: restrictions as `set[frozenset[str]]` so `A-B` == `B-A`;
  `is_valid_pair()`, `validate_cycle()` (every edge, wrap-around included); `avoiding(both_ways,
  one_way)` = a stricter copy that also forbids earlier draws' pairs.
- `services/secret_santa.py` — `generate_assignments()`: shuffle (`SystemRandom`), build the cycle
  `person[i] → person[(i+1) % n]`, up to `max_attempts` shuffles and then a systematic
  search (bounded by `SEARCH_LIMIT`); the mapping is returned **in the participants' order**.
  `previous` draws are avoided both ways; if no draw can, it allows a swap (receiver gives to
  giver), then a repeat, never a broken restriction. `draws_to_avoid(options)` = how many to look
  back (about half of `fewest_options()`; `GUESSABLE_OPTIONS` or fewer = the draw can be guessed), `overlap()` → `Overlap` says what had to give way.
  `ImpossibleDrawError` only when it is proven that no draw exists; `AssignmentError` with <2
  participants or when the search gives up.
- `services/email_service.py` — `EmailService(..., gift, language)`: one SMTP session per batch
  (`_session()`); `send_assignments()` (with optional `wishes`), `send_test_emails()` and
  `send_wish_requests()` (the request for ideas or its reminder, marked with `WISHES_HEADER`) share
  `_send_many()` and return `(successful, failed)`, with optional `progress(done, total)`,
  `on_delivery(name, delivered)` and, for a draw or a request, `on_session()` (signed in, nothing sent yet). Only *opening* the session can fail:
  `ServerUnreachableError` / `LoginRejectedError`, with a timeout; a bad goodbye is just logged.
  `check_login()` signs in and sends nothing. INFO names only the recipient.
- `services/reply_service.py` — `ReplyService.fetch(code, since, known, progress)`: the replies to a
  request, over IMAP and read-only (all the mail and the spam, `imap_server()` = `smtp.X` → `imap.X`),
  as `(number, Reply)`; skips our own emails and automatic answers. A message that cannot be
  understood comes back empty with `files=True` (look at it in the mailbox): it never stops the rest.
- `replies.py` — text only: `reply_text()` / `clean_reply()` (without the quoted original or the
  signature; the "X wrote:" line above it is known by its shape, who + when + colon, in any
  language), `classify(text, name)` → `ideas` / `unsure` (also "no, not that", which only
  makes sense after what they wrote before) / `nothing` (just courtesy; its phrases are in the
  catalogues' `wishes` section, every language tried), `reference()` / `number_in()` (the subject's
  code, `BCDFGH-7`: one word per request, one number per person).
- `wishes.py` — `WishStore(event file)`: the `WishRound` of the coming exchange, with each person's
  `Answers` (emails sent, every reply in order, the organiser's `Correction`); `wishes_for_draw()` =
  name → `Wish`, or `None` with the switch off or nobody asked (the emails then say nothing about
  ideas); `tally()` = the counts; `prune_wishes()` deletes those older than a year. A file that
  exists but cannot be read is never taken for "nobody was asked": `WishesUnreadableError` (in
  use) or `WishesDamagedError`; only `ensure()` (asking again) starts over from a damaged one, and
  keeps it as `<id>.broken-<date>.json`.
- `templates/email_template.py` — `EmailTemplate`: `subject(lang)`, `render_body(name, assigned,
  gift, lang, wish)`, `exchange_date()`, `budget()` (minimum alone, single amount or range),
  `test_subject()` / `render_test_body()`, `wishes_subject()` / `render_wishes_body()`. All copy comes
  from the catalogues.
- `i18n.py` — `Catalog(lang).text(key, **values)` over `locales/*.json`; falls back to English, then
  to the key. `available_languages()`, `locales_folder()` (handles PyInstaller's `_MEIPASS`).
- `people_list.py` — `read_people(text, taken)` → `PeopleList(people, wrong)`: the people in a pasted
  text (address = from the `@` left to the first separator, name = all before it; a line break or
  ` / ` always separates people) and a `WrongLine` (text, catalogue key, values) for each mistake.
  `mailto:` and the same address repeated as its link are dropped.
  It never guesses a pairing, and what is pasted is never logged.
- `history.py` — `DrawHistory(event folder)`: one JSON per real send named
  `YYYY-MM-DD_HH-MM-SS.json`, with per-person `Delivery` (address, delivered, when) and the
  `GiftDetails`/language/ideas used; `archive()` before the first email, `update_deliveries()` after
  each one (and after a resend), `DrawRecord.undelivered()`; `current(gift)` = the draw already
  sent for the coming exchange; `previous(limit, earlier)` = the draws a new one avoids (one per
  exchange, newest first, `current` last), `previous_draws(data, paths, clock)` = those of the open
  event with today's names (`[]` with the rule off); `prune()` deletes records
  older than a year, except those `previous()` needs (one more year each), and `clear()` all of them
  (only files it names; it returns the ones another program would not let go); `prune_all(root)` prunes every event's folder.
- `utils/logger.py` — `configure_logging(debug, log_dir, console)`: handlers on the package logger,
  attached once; the log defaults to the app log folder; the window passes `console=False`.
  `utils/file_handler.py` — JSON save/load, `write_text_atomically(path, text)` (owner-only) and
  `delete(paths)` (returns what is left); all insist while another program holds the file.
- `__main__.py` — `InvisibleFriendApp(config_path, paths, event, clock)`: the only place that builds the draw's rules
  (`PairValidator(event.forbidden_pairs())`); refuses an oversized group by name; draws the event's players
  avoiding `previous_draws()` (`overlap` = what gave way, logged as a warning with no names);
  `deliver()` sends for real, saving and archiving the draw before the first email and each outcome
  as it happens (shared with the window); `run(send=True)` refuses a second draw for the same
  exchange (`AlreadySentError`) unless `again`;
  `parse_args()` / `main()` (`--send`, `--again`, `--debug` | `--hide-draw`, `--config`, `--event`,
  `--output`, `--version`), which adopts legacy files and prunes every history first.
- `gui/` — `controller.py` (`GuiController`: every edit, validation, autosave (an edit that cannot be
  saved is undone), what is wrong in Gift (`gift_draft`: kept as typed until it is put right; meanwhile
  neither the draw nor the request for ideas goes out), events (open,
  create or copy, rename, delete with their history), a pasted list (`add_people()`, one save), who
  takes part, groups and `group_problem()`, the switch for avoiding
  earlier draws and its note, test draw, send, test
  emails, history recipients, resend, `current_draw()`, and how each step stands: `tab_states()` (the
  line under each tab), `checklist()` (what the draw goes out with), `trials()` (the optional tests),
  `ready_to_email()`, `kept_apart()`; `window.json` keeps the tutorial
  state and how the test emails went, by address; **no Tk**, fully tested), `wish_desk.py` (`WishDesk`:
  ask, remind, read, correct, locked once the draw is sent; no Tk either), `app.py` (`SantaApp`:
  three steps, a footer with the messages and the next step, worker threads reporting through a queue)
  with `header.py` (`ChristmasHeader`: present, snow, lights, the open event and the tabs) and one
  module per step: `people_view.py` (people, pairs, groups), `gift_view.py` (date and budget, saved as
  they are typed) with `wish_view.py` (the ideas), and `draw_view.py` (checklist and send, or how each
  email went; the tests; the earlier draws). Separate windows, modal and callback-driven:
  `dialogs.py`, `events_dialog.py`, `settings_dialog.py` (account, language, folders),
  `groups_dialog.py`, `paste_dialog.py` (wrong lines stay with their reason). Pieces: `lists.py`
  (`PickList`: one marked row in the window for the double click and the keys; `RowList`, whose rows
  carry their own buttons; `ScrollArea`), `widgets.py` (`FlatButton`: Labels,
  because `tk.Button` ignores colours on macOS), `tour.py` (guided tour),
  `theme.py` (palette with WCAG-checked pairs, fonts, ttk "clam" styles).
- Root: `run.bat|sh|command` (find Python 3.11+, no logic of their own) → `scripts/launch.py`
  (standard library only: creates `.venv`, installs the app, opens the window; never remakes an
  environment that works); `main.py` / `gui.py` launchers; `build-local.ps1|bat|sh` + `.github/workflows/release.yml`
  (PyInstaller, release on version bump); `scripts/make_icon.py` → `assets/icon.ico`.

## Conventions
- Read configuration from `Config` (or the window's `GuiController`), never scattered `os.getenv`
  or a second `yaml.safe_load`. New code logs via `get_logger(__name__)`, not `print`.
- The window's logic goes in `GuiController` and is tested there; the views only map clicks to
  controller calls. Network work runs on a worker thread, one job at a time; only the Tk thread
  touches widgets, and no view is rebuilt while a job runs.
- A list's row offers its shortcuts with `offer()`, which call the row's own button (`.invoke`): what a
  dead button would not do, neither does the key. A wrong value in Gift and an account typed but not
  saved are not lost without asking first (`SantaApp.close()`, `SettingsDialog.leave()`).
- Sizes in pixels are given at 100 % and multiplied by `ui_scale()` (`label(wrap=)` and `table()`
  already do it). Colours, fonts and paddings come from `gui/theme.py`; a new (text, background) pair goes into
  `TEXT_PAIRS` and must clear 4.5:1.
- Type-hint new public functions (`mypy`: `disallow_untyped_defs`, `disallow_any_generics`). Raise
  the project's own exceptions, chained with `raise ... from e`. Log lazily (`%s`, ruff `G`).
- Config is validated at load time: duplicate names, malformed restrictions or groups, non-numeric numbers,
  an unsupported `app.language`, a bad `gift` section, a non-boolean `active` or
  `avoid_past_draws` or `ask_wishes`, and bad `events` (duplicate names or ids, an id that is not a slug, a
  `continues` that names no event or loops, unknown keys, both layouts at once, an
  unknown `--event`) all raise `ConfigError`.
- Layering points downward only: `models`/`validators` never import a service; no service imports
  `__main__`; nothing below `gui/` imports Tk.
- **Domain invariants**: a single cycle (no fixed points, no sub-cycles), everyone gives and
  receives once, symmetric restrictions, no two members of a group together; a resend reuses the archived assignment, never a new draw.
  No email of a draw goes out before that draw is in the history, and an attempt that never signs
  in changes neither the history nor the saved draw.
  Earlier draws are avoided only as far as possible: they may give way (and it is said, without
  names), the restrictions and the groups never do.
  Asking for ideas is optional and never holds up a draw; with it off nothing changes. The one
  exception is a file of ideas that cannot be read: nothing is sent as if there were none. What people
  wrote is passed on as they wrote it. Once the draw is sent its ideas are locked: the history keeps
  them and a resend repeats them.
  Only the open event's **players** (`active`) are drawn and emailed; someone left out keeps their
  restrictions and their place in the groups. Each event's history lives in `history/<id>`: the id never changes on a rename,
  and deleting the event deletes its history, its ideas and its last draw.
  Tests assert invariants over many runs, never one expected mapping.
- Version is single-sourced in `pyproject.toml` (SemVer); changes tracked in `CHANGELOG.md`. A
  version bump merged to `master` publishes a Release with the executable.
