# InvisibleFriend — Architecture

> Detailed architecture. Day-to-day rules live in `CLAUDE.md` (repo root).

Secret Santa (Amigo Invisible) organiser in Python: a Tkinter window and a CLI over the same
settings. It keeps separate events (Christmas, Epiphany...), each with its participants (who may
sit a draw out), forbidden pairs, gift details and history; generates a valid assignment as a
single cycle, emails each participant their assigned person over Gmail SMTP and archives every real
send in the event's history for a year (longer if the next draw must avoid it). Sending is **opt-in**: the CLI simulates by default, the window asks first.

## Package map (`src/invisible_friend/`)
- `__init__.py` — exposes `__version__`, read from the installed metadata.
- `paths.py` — `app_paths(platform, environ, home)` → `AppPaths(config_dir, data_dir, log_dir)`
  with `settings_file`, `env_file`, `history_dir` (the root) and, per event,
  `event_history_dir(id)` (`history/<id>`), `draw_file(id)` (`draws/<id>.json`) and
  `wishes_file(id)` (`wishes/<id>.json`).
  Windows: config in `%APPDATA%\InvisibleFriend`, data and logs in `%LOCALAPPDATA%\InvisibleFriend`;
  macOS: `~/Library/Application Support/InvisibleFriend` + `~/Library/Logs/InvisibleFriend`; Linux:
  XDG (`~/.config`, `~/.local/share`, `~/.local/state`, absolute values only) under
  `invisible-friend`. `INVISIBLE_FRIEND_HOME` replaces all three with `config/`, `data/`, `logs/`.
  Resolving creates nothing. `migrate_legacy_files(paths, project_dir)` copies a checkout's
  `config/settings.yaml` and `.env` into the app folder once — never moving, never overwriting —
  and `restrict_to_owner()` makes a file 0600 on POSIX (everything `FileHandler` writes, too).
- `config.py` — `Config(config_path, env_path, event)` (paths default to the app folder). Loads
  the `.env` with `load_dotenv` (variables already set win), parses the YAML into `ConfigData` and
  validates it at load time. The file holds an `events` list (each `id`, `name`, `participants`,
  `restrictions`, `groups`, `gift`, `avoid_past_draws`, `ask_wishes`, `continues`); a legacy file with those keys (all but
  `continues`) at the top level is read as one
  event named after Christmas in its language. The open event is `event` (name or id,
  case-insensitive), else `app.active_event`, else the first. Duplicate names, malformed
  restrictions, malformed `groups` (a repeated name, fewer than two members, somebody who is not a
  participant, an unknown key), non-numeric numbers, an unsupported `app.language`, a `gift` section with an
  unknown key, an impossible date or max < min, a non-boolean `active`, `avoid_past_draws` or `ask_wishes`, duplicate event names or
  ids, an id that is not a slug, a `continues` that names no event or leads back to itself, both layouts at once and an unknown `event` all raise
  `ConfigError` (event errors name their event). Properties: `event`, `events`,
  `participants`, `players`, `restrictions`, `gift` (the open event's), `max_attempts`,
  `smtp_server`, `smtp_port`, `language`, `data`, plus `email_sender` / `email_password` from
  the environment. `save_settings(data, path)` regenerates the YAML (fixed header, pairs inline, atomic);
  It writes every event with its id, and only what differs from the default in `active: false` (someone sitting a draw out), `avoid_past_draws: false`, `ask_wishes: true`, `continues` and `groups` (1.3.0 rejects an event key it does not know).
  `write_credentials(env_path, sender, password)` rewrites the `.env` (quoted values, other keys kept,
  owner-only, atomic) and puts the values into `os.environ` so the running app uses them at once.
- `models.py` — `Person` (validates a non-empty name and a well-formed email, hashed/compared **by
  name only**; `active=False` keeps them listed but out of the draw), `Assignment`, `GiftDetails`
  (frozen; 24/12, 30 € minimum and no maximum by default; rejects an impossible date — 29 February
  allowed — a minimum below 1 and max < min), `EventData` (id, name, participants, restrictions,
  `groups`, gift, `avoid_past_draws`, `ask_wishes`, `continues` = id of the event it was copied from; `players` = the active people, `shared_addresses()` = the players who get their email at one
  same address, `forbidden_pairs()` = the restrictions plus every pair inside a group, `fewest_options()` =
  how many people the most restricted player may be paired with, `oversized_group()` = the group with more
  than half of the players, which leaves no possible draw), `Group` (name, members by name), `Wish` (state
  `ideas` / `unsure` / `none` and the person's own words, as their giver
  reads them), `ConfigData` (events, `active_event`, `earlier_events()` = the ids the open one
  carries on from, closest first, and the shared
  `max_attempts`, SMTP and `language`; `event` plus `participants` / `restrictions` / `gift`
  read and write the open event), `slugify()` / `unique_id()` (ids that name folders:
  `EVENT_ID_PATTERN`) and `is_valid_email()`.
- `exceptions.py` — `InvisibleFriendError` base + `ConfigError`, `EmailError`, `ValidationError`,
  `AssignmentError`, `AlreadySentError`.
- `validators.py` — `PairValidator`: restrictions as a `set[frozenset[str]]` (bidirectional);
  `is_valid_pair(giver, receiver)`, `validate_cycle()` (every `i → i+1` edge, wrap-around included).
  `avoiding(both_ways, one_way)` returns a stricter copy that also forbids the pairs of earlier
  draws, the `one_way` ones only in the direction they had.
- `services/secret_santa.py` — `generate_assignments()`: shuffle with `SystemRandom`, build the cycle
  `person[i] → person[(i+1) % n]`, up to `max_attempts` shuffles; then `_search_cycle()` builds it
  person by person with backtracking, in random order and bounded by `SEARCH_LIMIT`. The mapping is returned **in the
  participants' order**: in cycle order each giver's receiver is the next giver, so any ordered list
  of givers (log lines, a table) would give the draw away. `ImpossibleDrawError` when the
  search proves that there is none; plain `AssignmentError` with < 2 people or when it gives up.
  The `previous` draws are avoided through `_stricter_rules()`: both ways first, then letting people
  swap places, then letting them repeat; the restrictions alone come last. `draws_to_avoid(options)`
  = `max(1, options // 4)`, with `EventData.fewest_options()`; `GUESSABLE_OPTIONS` = up to how many options
  whoever remembers the last draw can work out the new one; `overlap(draw, previous)` → `Overlap` says what gave way.
- `services/email_service.py` — `EmailService(server, port, sender, password, gift, language)`.
  `_session()` yields one authenticated `SMTP_SSL` (with `SMTP_TIMEOUT`) reused by the whole batch. `_send_many()` drives
  `send_assignments()`, `send_test_emails()` and `send_wish_requests()` (the request for ideas or its
  reminder, with `WISHES_HEADER` so that its copies are not taken for replies): per person it sends (or simulates), counts and
  calls `on_delivery(name, delivered)` and `progress(done, total)`; `on_session()` runs once signed
  in, before the first email; a missing address is a warning and
  a failure, an SMTP failure of one person never stops the rest, a session that cannot open raises
  `ServerUnreachableError`, `LoginRejectedError` or `EmailError`, and one that closes badly only logs. `check_login()` signs in and out, sending nothing. INFO names only the recipient.
- `services/reply_service.py` — `ReplyService(server, address, password)`: `fetch(code, since, known,
  progress)` opens the sender's mailbox over IMAP (`imap_server()`: `smtp.X` → `imap.X`, port 993, the
  same app password), looks read-only into the folder with all the mail (or the inbox) and the spam,
  and returns `(number, Reply)` for each new message whose subject has the request's code, oldest
  first. It leaves out our own emails and automatic answers, and marks nothing as read (`BODY.PEEK`).
  An account with IMAP off raises `MailboxRefusedError`. Headers are taken as written (only the
  subject is decoded), and a message that cannot be understood comes back empty with `files=True`.
- `replies.py` — pure text: `reply_text(message)` (plain or HTML) through `clean_reply()`, which drops
  the quoted original, the "wrote:" line (known by its shape right above the quote, since it comes in
  the language of whoever answers) and the signature; `classify(text, name)` → `ideas`,
  `unsure` (also "no, not that", kept because it changes what came before) or `nothing` (an "ok,
  thanks"), with the phrases of the catalogues' `wishes` section in
  every language; `reference(code, number)` / `number_in(subject, code)`.
- `wishes.py` — `WishStore(path, clock)`, one JSON per event: `current(gift)` is the `WishRound` of the
  coming exchange (last year's does not count), `ensure()` numbers people, `note_sent()`,
  `add_replies()` (each message once), `correct()`, `rename()`, `remove()`, `delete()`. `Answers.wish()`
  is what the giver reads: every message in order, or the organiser's `Correction` plus what came
  after it. `wishes_for_draw(data, paths, clock)` → name → `Wish`, or `None` (switch off, or nobody
  asked): the emails then say nothing about ideas. `tally()` counts; `prune_wishes()` after a year.
  A file in use raises `WishesUnreadableError` and a damaged one `WishesDamagedError`, everywhere but
  in `ensure()`: asking again puts the damaged one aside (`<id>.broken-<date>.json`) and starts over.
- `templates/email_template.py` — `subject(lang)`, `render_body(name, assigned, gift, lang, wish)`,
  `exchange_date(gift, lang)`, `budget(gift, lang)` (minimum alone, single amount or range),
  `test_subject(lang)` / `render_test_body(name, lang)`, `wishes_subject()` /
  `render_wishes_body()`. Lines are assembled one by one; all copy
  comes from the catalogues.
- `i18n.py` + `locales/{es,en}.json` — every text the window or an email shows, keyed
  `section.name` (`email`, `months`, `gui`, `errors`, `tour`, `wishes`...). `Catalog(lang).text(key, **values)`
  falls back to English, then to the key. `locales_folder()` reads from PyInstaller's `_MEIPASS`
  inside the executable. Spanish is the default.
- `history.py` — `DrawHistory(directory, clock)`, one per event folder: `archive()` writes one JSON
  per real send, named
  `YYYY-MM-DD_HH-MM-SS[-n].json`, with the assignment, counts, language, `GiftDetails`, the ideas (`wishes`, only if
  the emails carried them) and a
  `Delivery(email, delivered, when)` per giver; `update_deliveries()` merges one
  outcome (or a resend) and recounts; `undelivered()` lists who is still waiting;
  `current(gift)` is the draw already sent for the coming exchange, if any;
  `records()` reads them newest first (skipping damaged files); `previous(limit, earlier)` is what a
  new draw must avoid: the last `limit` draws whose exchange is over (one per exchange, also from
  the histories in `earlier`) and, last, the one already sent for the coming exchange.
  `previous_draws(data, paths, clock)` gives those of the open event as name → name, following
  `continues` and matching renamed people by address, or `[]` with `avoid_past_draws` off.
  `prune()` deletes the ones older than one calendar year, except those `previous()` still needs
  (up to one more year per draw it looks back), and `clear()` all of them (an event was deleted; the folder goes once
  empty), returning the files another program would not let go. `prune_all(root, clock)` prunes the root and every event folder under it. Only files
  matching its own name pattern are touched.
- `utils/logger.py` — `get_logger(name)` per module; `configure_logging(debug, log_dir, console)`
  attaches a UTF-8 console handler (unless `console=False`, the window's choice) and a rotating
  `invisible_friend.log` in the app log folder (0700), both at INFO or DEBUG. Importing configures nothing.
- `utils/file_handler.py` — `save_json` / `load_json` / `save_assignments` (UTF-8,
  `ensure_ascii=False`) and `write_text_atomically(path, text)` (owner-only temp file + `os.replace`,
  tried again `REPLACE_ATTEMPTS` times, like reading, while another program holds the file).
  `delete(paths)` insists in the same way and returns what is left.

## Entry points
- `__main__.py` — `InvisibleFriendApp(config_path, paths, event, clock)` wires `Config` → `PairValidator`
  → `SecretSantaService` → `DrawHistory` (the event's folder) and draws the event's `players` avoiding `previous_draws()`; `overlap` keeps what had to give way (a WARNING with no names). `run(send, output_path, hide_draw, again)`: refuse a
  second draw for the same exchange (`AlreadySentError`, unless `again`) → generate → print (skipped
  under `hide_draw`) → save JSON and simulate, or `deliver()` for real. `deliver(assignments, progress,
  output_path)` takes the ideas from `wishes_for_draw()`, saves the JSON and archives the draw once signed in and before the first email, then
  notes each outcome as it happens (always all of them so far, so a failed write is made up for), so a delivery cut short can be resent — shared with the window.
  `parse_args()`: `--send`, `--again` (only with it), `--debug` | `--hide-draw` (mutually exclusive), `--config`, `--event`,
  `--output` (defaults: the app folder's files, `draws/<event>.json`), `--version`. `main()`
  configures logging, adopts legacy files, prunes every history and the old ideas, and runs; it returns 0, or 1 after a controlled failure.
- `gui/controller.py` — `GuiController(paths, clock)`: loads the settings (a broken file is copied
  aside as `settings.broken-<stamp>.yaml` and the window starts empty), validates and autosaves every
  edit (participants and whether they take part, restrictions and groups with cascading renames/removals,
  gift, language, sender; one that cannot be saved is undone, in the ideas too), keeps what is wrong in
  Gift as it was typed (`gift_draft`, one per event and only in memory; `gift_problem()` holds up the draw
  and the request for ideas, `unsaved_gifts()` the closing), manages the events (`event_summaries()`, `switch_event()`,
  `create_event(name, copy_from)` — a deep copy that `continues` the original —, `rename_event()` keeping the id, and
  `delete_event()` with its history, ideas and last draw, returning the files that are left; never the
  last one; a new event never takes an id that still has files), switches the rule about
  earlier draws (`set_avoid_past_draws()`, `past_draws_note()`) and the step for ideas
  (`set_ask_wishes()`), says which group leaves no possible draw (`group_problem()`), runs
  the test draw (never sent, never archived), the email preview, the real send (a NEW draw through
  `InvisibleFriendApp.deliver`), the test email (`send_test_emails(progress, names)`:
  every player, or only the named ones; an empty list is refused, never "everyone"), the history `recipients()` (sorted,
  current address first) and `resend()` (same assignment, the draw's gift, ideas and language, current
  address), and keeps `window.json` (tutorial seen; `address_checks()`: how the last test email to each
  address went, for 90 days). `tab_states()` is the line under each of the three tabs, `checklist()`
  what the draw goes out with (people, gift, ideas, account), `trials()` how the two optional tests
  went, `ready_to_email()` whether nothing needed is missing, `kept_apart()` whom each person must not
  draw and why. `current_draw()` finds the draw already sent for the coming exchange, `shares_address_with()` who
  else gets their email at somebody's address, and `days_left()` counts to it.
  Any edit that changes who can draw whom clears the test draw (`_draw_changed()`). Errors the user can fix are `InputError(key)`.
  No Tk anywhere.
- `gui/wish_desk.py` — `WishDesk(controller)`, the logic of the ideas without Tk: `rows()`,
  `summary()`, `ask(names, reminder)` (also resends), `read()`, `correct()` / `restore()`; once the draw
  is sent `locked()` refuses them all. `gui/wish_view.py` has their panel, in the Gift step, and one person's dialog. Before a
  real send the window reads the replies once more, and goes on with those it has if it cannot.
- `gui/app.py` — `SantaApp`: the header, one of the three steps at a time (`people`, `gift`, `draw`) and
  the footer (messages, progress and the way to the next step); network work on a daemon thread that
  reports through a queue polled with `after()`. `main()` (the `invisible-friend-gui` script, `gui.py`,
  `python -m invisible_friend.gui`) enables DPI awareness on Windows, logs to file only, adopts legacy
  files and opens the window. `close()` asks first when a wrong value in Gift or an account typed in
  Settings would be lost.
- `gui/header.py` — `ChristmasHeader`: the present, the snow and the lights, drawn behind the open
  event's button, Settings and the three tabs.
- The steps, each a class with `build(parent)` that the app calls on every `show()` / `refresh()`:
  `gui/people_view.py` (people, pairs, groups and the earlier-draws switch), `gui/gift_view.py` (date
  and budget; `flush()` saves what was typed last) and `gui/draw_view.py` (before sending: checklist,
  tests and the send; afterwards: each delivery, resends and the test emails; always: the earlier draws,
  `RecordDialog`). `missing_account()` is the line shown instead of letting a resend fail.
- Separate windows, modal, callback-driven `Toplevel`s: `gui/dialogs.py`, `gui/events_dialog.py`
  (`EventsDialog`), `gui/settings_dialog.py` (`SettingsDialog`: account, language, folders),
  `gui/groups_dialog.py` (`GroupDialog`), `gui/paste_dialog.py`. One may open over another.
- `gui/lists.py` (`PickList`: at most one marked row in each window, which the double click, Enter,
  Space, Del and the arrows act on (`enable_shortcuts()`), marked again after a redraw
  (`picked_keys()` / `restore_picked()`); `RowList`: a `PickList` with columns, whose rows are ordinary
  widgets, so each carries its own buttons; `ScrollArea`: a bar only when needed), `gui/tour.py` (guided tour, Continue / Skip), `gui/widgets.py`
  (`FlatButton`, `card()`, `split()`, `paragraph()`, `table()`, `empty_hint()`, the window icon),
  `gui/theme.py` (`PALETTE`, `TEXT_PAIRS` checked at WCAG AA, `Fonts`, ttk "clam" styles, the ticked box).
- Root: `run.bat|sh|command` find Python 3.11+ and call `scripts/launch.py`, which prepares `.venv`
  and opens the window; `main.py` and `gui.py` launchers; `build-local.ps1|bat|sh` and
  `.github/workflows/release.yml` build the PyInstaller executable (`--add-data` for the locales,
  icon `assets/icon.ico` from `scripts/make_icon.py`) and release it when the version changes.

## Layering
`paths` → `utils` → `i18n` → `models` + `validators` → `config` → `services` + `templates` +
`history` → `__main__` → `gui/controller` → `gui/app` (+ the steps, dialogs, lists, tour, widgets, theme). Dependencies
point **downward only**; nothing below `gui/` imports Tk.

## Privacy model
- Personal data (names, emails, credentials, draws) lives in the app folders, outside the repo.
- The ideas are people's own words: they live in the data folder, never in the settings or the log, and
  the window never says beside them who gives to whom.
- The draw is DEBUG-only in the log; INFO names recipients, never receivers, and never in draw
  order. The window reveals a draw only behind a warning and a second click; history lists people
  alphabetically with their delivery status, never their receiver.
