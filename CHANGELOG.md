# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.4.0] - 2026-12-28

### Added
- **Gift ideas by email**, an optional step with a switch per event (`ask_wishes` in `settings.yaml`),
  off by default: with it off the draw and its emails are the same as before. From the **Gift** step
  the organiser emails everyone to ask what they would like, may send a **reminder** later,
  and reads the replies. Whoever gives to each person finds their ideas in the draw email. Both
  emails can be sent again to anybody.
- **Replies are read from the sender's mailbox** over IMAP (`services/reply_service.py`), with the same
  app password: on request, and once more before the real send. Only emails with the request's code in
  the subject are looked at, and nothing is marked, moved or deleted. The code says who each reply
  belongs to, even from another address or from one that two people share.
- **"I don't know" in many forms** is told apart from an idea, in Spanish, Catalan and English. All
  that a person writes is kept in order and passed on in their own words, so a later change of mind
  reaches whoever gives to them, even a short "no, not that". The line that mail programs add above
  the quoted email ("On Friday, X wrote:") is left out in any language, so it never passes for an idea.
- **Checking the ideas before the draw**: the window shows what each person asked for and lets the
  organiser correct it. It never shows who gives to whom, and the log only says how many answered.
- **Ideas are not lost without a word**: if their file cannot be read (another program has it, or it is
  damaged) the app says so and does not send the draw as if nobody had asked for anything. A reply
  it cannot understand is pointed out, and the others are read all the same.
- **Ideas are locked once the draw is sent**: the history keeps the ones its emails carried, and a
  resend repeats them.
- `python main.py --send` also puts the ideas already read in the emails. It does not ask for them or
  read new replies.
- **Groups**: name a family (or any other group) in **People**, tick who is in it, and nobody in
  it can draw anybody else in it, either way. A family of 5 is one group instead of 10 restrictions.
  Groups add up with the restrictions, belong to one event (`groups` in `settings.yaml`), are copied
  with it, and follow the participants when somebody is renamed or removed. The command line respects
  them too.
- **A group that makes the draw impossible is named before drawing**: it can hold at most half of the
  people taking part.
- **Paste a list of participants**: *Paste list*, in **People**, opens a box for many people at
  once, one or several per line: the name, then the address, with spaces, a comma, a semicolon, a
  colon or a tab between them, or copied from an email with their links. The right ones are added; the wrong ones stay in the box with the
  reason (no name, no address, a malformed address, a name already taken or repeated) to be
  corrected and tried again.

### Changed
- **A simpler window**: the nine sections of the side menu are now three steps at the top, **People**,
  **Gift** and **Draw**, under the same snowy header. Each step says how it stands (ready, or what is
  missing), and a button at the bottom goes on to the next one. Everything the sections did is
  still here, except trying the draw again once the real one is sent:
  - *People* also has the pairs and groups who must not draw each other: a pair can now be edited too,
    instead of removing it and adding another. Each person's row has its own box to tick, whom they
    must not draw and a button to edit them.
  - *Gift* saves the date and the budget as they are typed, and has the ideas beside them.
  - *Draw* looks everything over before the real send, with a button to change whatever is not right,
    and then shows how each email went, with a button to resend it. The tests and the earlier draws
    (what used to be History) are beside it; the test emails stay there after sending.
  - The events open from the header, by the open event's name. The Gmail account, the language and the
    folders are together in Settings.
  - A click marks a row of any list, in its own colour, and the shortcuts act on that row: a double
    click or Enter opens it, Space ticks who takes part, Del removes it (asking first, as always, for a
    person, a group or an event) and the arrows move up and down.
- **The last question before sending says what the emails will say**: the date, the budget and the language,
  besides the event, how many emails and from which account. It warns when the ideas are turned on but nobody
  was asked for them. The language is in the last look of *Draw* too.
- **A date or a budget that is not possible waits to be corrected** instead of being lost: it stays as it was
  written, *Gift* is marked in red, neither the draw nor the request for ideas can be sent until it is right, and
  closing the window asks first. The warning says which date and budget come back if it is not corrected.
- **Settings asks before losing an account that was typed and not saved**, also when the whole window is
  closed. Changing the language keeps what was typed.
- **Without the Gmail account, the buttons to resend or to make another draw are turned off**, with the
  reason and a button that opens Settings.
- How many earlier draws are avoided depends on how many people the most restricted person can draw,
  not on how many people take part. With two families of 5 it looked back two draws, which left no
  possible one, so the rule always gave way; now it looks back one. Without groups or restrictions
  nothing changes.
- The warning that the new draw can be guessed counts those options too: it also appears, for
  example, with two families of 4.
- Version 1.3.0 cannot open settings that have groups, or an event with the ideas turned on: it rejects
  their keys. Without them the keys are not written, and settings from 1.3.0 load here as they are.

### Fixed
- In a low window, the message under the list of participants (*Saved*, or the warning that two
  people have the same address) was left out of sight. The messages have now a place of their own at
  the bottom.
- A change that could not be saved (another program had the settings open) stayed on the screen as if
  it had been. Now it is undone, and the message says so.
- Deleting an event while another program had one of its files open left it half deleted, and a new event with the
  same name could come up with the old one's draws. Now the event is gone, the window says which
  files are left, and a new event never takes them.
- A resend that went out but could not be noted in the history was shown as failed, which invited to
  send it again.

## [1.3.0] - 2026-12-24

### Added
- **No repeats from earlier draws**: whoever drew whom in the event's last draws does not meet again
  in the next one, in either direction, on top of the manual restrictions. It looks back one draw
  for up to 8 people, two from 9, three from 13... so it never takes more than about half of
  anybody's options. When no draw can avoid them all it gives way just enough — first somebody may
  give to whoever gave to them, then somebody may get the same person again — and says so in the
  window and on the command line, without names. The restrictions never give way.
- **A switch for that rule, per event**: *Do not repeat pairs from earlier draws* under Restrictions
  (`avoid_past_draws` in `settings.yaml`), on by default. A note beside it says how many draws are
  being avoided and warns when five people or fewer take part, because then the new draw can be
  guessed.
- **An event created as a copy carries on from the original** (`continues` in `settings.yaml`), so
  a new edition also avoids the pairs of the previous one.
- **The history keeps the draws the next one has to avoid** past their first year: one more year
  for each draw it looks back. The others are still deleted after a year.
- **Launchers that need no commands**: `run.bat` (Windows), `run.command` (macOS) and `run.sh`
  (Linux) open the window from the source code. They find Python 3.11 or higher — on Windows they
  offer to install it — and `scripts/launch.py` creates the `.venv` and installs the app the first
  time, after an update and when the folder was moved. A working `.venv` is never made again. They
  are also the way in where Smart App Control blocks the unsigned executable.
- **`.gitattributes`** fixes the line endings of the `.bat`, `.sh` and `.command` files, also in the
  source `.zip` of a release.

### Changed
- Version 1.2.0 cannot open the settings once an event has been copied or has the new switch turned
  off: it rejects the keys they are written with. Settings from 1.2.0 load here as they are.

## [1.2.0] - 2026-12-23

### Added
- **`--hide-draw` flag**, for an organiser who also takes part: the console shows the progress and
  the delivery summary but no assignment, so `python main.py --send --hide-draw` delivers the emails
  without the organiser learning who got whom. The assignments JSON (see `--output`) still records
  the full draw as the backup for a failed email. Mutually exclusive with `--debug`, which echoes the draw to the
  console.
- **`gift` section in `settings.yaml`**: `exchange_day`, `exchange_month`, `min_budget` and an
  optional `max_budget`, in whole euros. It is validated at load time into a `GiftDetails`: an
  impossible date, a maximum below the minimum or an unknown key (a typo would silently drop it)
  raises `ConfigError`. Left out, it defaults to 24 December and a 30 € minimum.
- **A Christmas-themed window** (`gui.py`, `python -m invisible_friend.gui`, the
  `invisible-friend-gui` script) on Tkinter + ttk, with no new dependency: participants and
  restrictions edited in separate windows, gift details with a preview, the sender account (with a
  sign-in check that sends nothing), a test draw that sends nothing, an email preview, a **test
  email** to everyone or only to the people you tick, the real send behind a confirmation, and a **guided tour** (Continue / Skip)
  on the first start, replayable from Settings. Every change is saved at once.
- **History**: every real send (window or `--send`) is archived as
  `history/<event>/YYYY-MM-DD_HH-MM-SS.json` with each person's delivery status, and records older than a
  year are deleted on start. From the window, a draw's people can get their email **again with
  the same assignment** — one person or everyone, behind a warning — at their current address; the
  result is shown only behind a warning.
- **Events**: several Secret Santas in one settings file (an `events:` list), for example one for
  Christmas and another for Epiphany, each with its own participants, restrictions, gift details,
  history (`history/<event id>/`) and last draw (`draws/<event id>.json`); the sender, the
  language and the SMTP settings are shared. The window has an **Events** section (create one
  empty or as a copy of another, open, rename, delete together with its history) and an event
  chooser at the top of the menu; the command line draws the event last opened in the window, or
  the one named with the new **`--event NAME`** flag (name or id, case-insensitive). A
  `settings.yaml` without `events` (the format until now) still loads, as a single event.
- **Who takes part**: `active: false` on a participant — the *Takes part* box in the window —
  leaves them out of that event's draw, its emails and its test email, keeping their address and
  their restrictions for the next time.
- **The Draw section in steps**: participants, sender, test draw, test email and the real send,
  each marked as done, pending or missing something, with its buttons beside it. Sending again when
  this exchange's draw already went out needs a second, explicit confirmation, because it would give
  everybody a different person.
- **Outcome of the test emails**: Participants shows whether the last test email to each address was
  accepted (kept for 90 days in `window.json`, by address, and only for the addresses in use).
- The window's banner names the open event and counts the days to the exchange, empty lists say what
  to do next, and the window grows with the display's scaling (125 %, 150 %...).
- **`--again` flag**: `--send` now works once per exchange. A second run stops without drawing
  anything, because it would give everybody a different person; `--again` starts over on purpose.
- **Shared addresses**: two people taking part with the same email are pointed out in Participants, in
  the Draw section and on the command line. It is allowed, but whoever reads it sees both results.
- **Spanish and English**: `app.language` (`es` by default) picks the language of the window and of
  the emails; all user-facing text lives in `locales/es.json` and `locales/en.json`.
- **Per-user app folders** (`paths.py`): settings, `.env`, draws, history and logs live in
  `%APPDATA%` / `%LOCALAPPDATA%\InvisibleFriend` on Windows, `~/Library/...` on macOS and the XDG
  folders on Linux; `INVISIBLE_FRIEND_HOME` overrides them.
- **Executable builds**: `build-local.ps1` / `.bat` / `.sh` run the lint and the tests, then build a
  one-file `.exe` and a one-dir `.zip` with PyInstaller; `.github/workflows/release.yml` publishes
  them as a GitHub Release whenever a push to `master` bumps the version. Icon drawn by
  `scripts/make_icon.py`. New `build` extra with PyInstaller.

### Changed
- **A valid draw is found whenever there is one.** After `max_attempts` shuffles, a systematic search
  either finds it or proves that it does not exist (`ImpossibleDrawError`); before, a list with many
  restrictions (four siblings and their partners) usually failed as impossible.
- The participant email now says when the gift is exchanged and what it should cost: the minimum
  alone, the range when `max_budget` is set, or a single amount when both are equal.
- **The settings, the `.env`, the assignments JSON (now one per event, `draws/<event>.json`) and
  the log moved to the app folders.** The
  first run from a project checkout copies its `config/settings.yaml` and `.env` there (never moving
  or overwriting anything). `--config` / `--output` still accept any path; their defaults are now
  the app folder's files, and the `.env` is no longer searched upwards from the current directory.
- The email copy moved from `email_template.py` to the language catalogues; the Spanish email is
  unchanged character for character.

### Fixed
- **A delivery that was cut short left no trace.** The draw is now archived before the first email and
  each person's outcome as it happens, and a server that closes the session badly no longer turns a
  finished delivery into an error. Before, the emails were out but the history was empty, and sending
  again gave people a second, different Secret Santa.
- **Connection problems are told apart and never hang.** The SMTP connection has a timeout; no network
  (`ServerUnreachableError`) and a refused account (`LoginRejectedError`) have their own message in
  the window. An app password pasted with non-breaking spaces is accepted.
- JSON files (the draws, the history) are written atomically, like the settings, and on macOS and
  Linux only their owner can read them.
- A file that another program holds for an instant (an antivirus) no longer costs the history
  somebody's result: the write is tried again, and what one missed goes in with the next.
- A delivery that never reaches the server no longer replaces `draws/<event>.json` with a draw nobody
  received.
- **The order of the delivery log gave the draw away.** Givers were emailed — and logged as
  `Email sent to X` — in cycle order, where each giver's receiver is simply the next name, so the
  INFO log (and the console under `--hide-draw`) revealed the whole draw. The draw is now returned,
  sent and logged in the participants' order.

## [1.1.0] - 2026-07-24

Security and robustness pass over the whole codebase. Nothing in the public API breaks.

### Added
- **`--debug` flag.** The draw (`Assignment: Alice -> Bob`) is now logged at DEBUG only, so a normal
  run never writes who was drawn for whom into `logs/invisible_friend.log`. Pass `--debug` to record
  it when you actually want to review a past draw.
- The log file **rotates** (`RotatingFileHandler`) instead of growing without bound.
- `configure_logging(debug=False)` in `utils/logger.py`, called first thing by `main()`.
- Config validation at load time, all raising `ConfigError`: duplicate participant names, malformed
  restriction pairs, restrictions naming someone who is not a participant, and non-numeric
  `max_attempts` / `smtp_port`.
- Ruff rulesets `S` (bandit), `G` (logging format), `RET` and `C4`; mypy `disallow_any_generics` and
  `strict_equality`.

### Changed
- **A simulated run no longer needs credentials.** `MAILSENDER` / `PASSWORD` are read only on the
  `--send` path, so `python main.py` works on a fresh clone with no `.env`.
- **One SMTP session for the whole batch.** `login()` used to run once per recipient, which gets the
  sender's account flagged partway through a delivery.
- The delivery log names only the recipient (`Email sent to Alice`), never their receiver.
- The draw is shuffled with `random.SystemRandom` instead of the default Mersenne Twister.
- `Person` validates emails against a regex and rejects addresses containing a line break (an SMTP
  header-injection attempt) at construction time rather than at send time.
- `Person` is now `@dataclass(eq=False)`, making the hand-written name-based `__eq__` / `__hash__`
  explicit instead of relying on dataclass not overwriting them.
- `render_body()` no longer leaks the source file's indentation into the message participants read.
- Config errors reference a participant's **position** instead of dumping the YAML entry, which
  contained their email address.
- Logging calls use lazy `%s` formatting throughout.

### Fixed
- **Duplicate participant names silently dropped someone from the draw.** Identity is the name, so a
  repeated name overwrote the earlier entry: four participants produced three assignments, with no
  error. Now rejected at config load.
- **`get_logger()` ignored its argument.** A process-wide singleton cached the first logger and
  returned it to every caller, so every module's records were attributed to whichever module happened
  to log first. Each module now gets its own logger.
- **A malformed restriction was silently ignored.** A bare string became a `frozenset` of its
  characters, so the rule never matched anyone.
- Importing the package no longer creates `logs/` as a side effect.

### Removed
- `EmailTemplate.render_html()` — dead code, wired into no send path.
- The `use_template` parameter of `send_assignment()` and its plain-text fallback body — the template
  is the only path.
- The double-wrapping of `EmailError` in `send_assignment()`, which logged every failure twice.

### Also in this release (work landed since 1.0.0)

#### Added
- **CI**: `.github/workflows/ci.yml` runs on every pull request to `master` (and on push to `master`):
  a lint/type-check job (`ruff check`, `ruff format --check`, `mypy src`) plus a test job across
  Python 3.11/3.12/3.13 (`pytest` with coverage). No secrets needed — the suite mocks SMTP and uses
  temp config.
- **Command-line interface**: `--send` (send for real; the default still only simulates),
  `--config PATH`, `--output PATH` and `--version`. Three equivalent entry points:
  `python main.py`, `python -m invisible_friend` and the `invisible-friend` console script.
- `src/invisible_friend/__main__.py` hosting `InvisibleFriendApp`, `parse_args()` and `main()`;
  the root `main.py` is now a thin launcher.
- `__version__` exposed from `invisible_friend`, read from the installed metadata so the version
  lives only in `pyproject.toml`.
- Test coverage for the four previously untested modules — `config.py`, `models.py`,
  `utils/file_handler.py` and `templates/email_template.py` — plus `tests/conftest.py` with the
  shared fixtures and `tests/test_main.py` pinning that the default run never sends email.
  The suite goes from 23 to 75 tests, ~97% coverage.
- `scripts/demo.py` (the former root-level `examples.py`).

#### Changed
- **Codebase translated to English.** Every identifier, docstring, comment, log message and console
  string is now English (`Persona`→`Person`, `ParejaValidator`→`PairValidator`,
  `generar_asignaciones`→`generate_assignments`, `ejecutar_completo`→`run`, `nombre`→`name`, …).
  **Spanish is kept only in the copy the participants receive** — the email subject and bodies in
  `templates/email_template.py` and the plain-text fallback in `email_service.py`. Breaking for
  anyone using the API or the config:
  - CLI flag `--enviar` → `--send`.
  - YAML keys `personas`/`nombre`/`restricciones` → `participants`/`name`/`restrictions`
    (`config/settings.yaml` must be migrated; the example file already is).
  - Default output file `output/asignaciones.json` → `output/assignments.json`; the saved JSON keys
    `asignaciones`/`total_personas` → `assignments`/`total_participants`.
- **Best-practice fixes folded in**: generic type parameters completed (`set[frozenset[str]]`,
  `list[Person]`, `dict[str, str]`), and a participant entry without a `name` now raises `ConfigError`
  instead of a raw `KeyError`.
- **Configuration layout**: secrets moved from `config/.env` to `.env` at the repository root
  (with `.env.example` alongside it); `config/` now holds only `settings.yaml` and its example.
  `Config` locates the file with `find_dotenv(usecwd=True)` instead of probing two hardcoded
  paths, so the app also works when launched from a subdirectory.
- **Toolchain unified on ruff + mypy**, replacing black + flake8 + isort + pylint. The whole
  codebase was reformatted by `ruff format`. Minimum Python raised to **3.11** (was 3.9).
- Test suite migrated from `unittest.TestCase` classes to idiomatic pytest (fixtures,
  `parametrize`, `tmp_path`, `monkeypatch`). The assignment tests now assert the real domain
  invariants — single cycle, no fixed points, no forbidden pair, everyone gives and receives once —
  over many runs, instead of a single weaker check.
- Exceptions raised inside an `except` block are chained with `raise ... from e`, so the original
  error is no longer lost in the traceback.
- Agent documentation (`CLAUDE.md`, `.github/copilot-instructions.md`, `.claude/skills/`) rewritten
  for this project; it had been copied from another repository and described a different app.

#### Fixed
- `.gitignore` no longer swallows the `scripts/` directory: the virtualenv pattern block contained
  `[Ss]cripts`, which matched any folder named `scripts` at any depth. `.claude/` and `.github/`
  are versioned now, and the stale `config/.env` and `invisiblefriend/` entries are gone.
- Removed a leaked API-token fixture from `.claude/skills/pr-review/evals/evals.json`.

#### Removed
- The legacy `invisiblefriend.py` script, a pre-package monolith carrying real participant names
  and emails hardcoded in the source.
- black, flake8, pylint and ipython from the `dev` extra.

## [1.0.0] - 2026-07-16

First stable release.

### Added
- `src/`-layout package `invisible_friend` with a layered design: `config` → `models` /
  `validators` → `services/secret_santa` → `templates` / `services/email_service`.
- Cyclic assignment algorithm: shuffle and build `persona[i] → persona[(i+1) % n]`, retrying up to
  `max_attempts` until no forbidden pair is violated. Guarantees that everyone gives exactly once
  and receives exactly once.
- Configurable forbidden pairs, stored as symmetric `frozenset`s so `A-B` and `B-A` are the same
  restriction.
- Email delivery over Gmail SMTP (`SMTP_SSL`, port 465) with a Spanish template in plain text and
  HTML, plus a simulation mode that reports what *would* be sent without opening a connection.
- YAML configuration (`config/settings.yaml`) for participants, restrictions and SMTP settings,
  with the credentials read from environment variables.
- Project exception hierarchy rooted at `InvisibleFriendError`, centralized UTF-8 logging to the
  console and `logs/`, and JSON persistence of the assignments to `output/`.
- pytest suite covering the validators, the assignment service and the email service.
- `pyproject.toml` with the runtime dependencies, a `dev` extra and SemVer versioning.

[Unreleased]: https://github.com/jordisancho05/InvisibleFriend/compare/v1.4.0...HEAD
[1.4.0]: https://github.com/jordisancho05/InvisibleFriend/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/jordisancho05/InvisibleFriend/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/jordisancho05/InvisibleFriend/releases/tag/v1.2.0
[1.1.0]: https://github.com/jordisancho05/InvisibleFriend/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/jordisancho05/InvisibleFriend/releases/tag/v1.0.0
