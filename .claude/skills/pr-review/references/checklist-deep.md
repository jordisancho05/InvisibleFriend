# pr-review — Deep Checklist

> Used by the `pr-review` skill (step 3). Itemized review against `CLAUDE.md`. Apply **only** the
> sections matching the diff's scope. Each violation → a finding with `file:line` + the broken rule.

## Privacy & secrets (always)
- No real credential in the diff: `MAILSENDER`, `PASSWORD` or a Gmail app password in code, tests,
  docs or examples. They belong in the app folder's `.env` only.
- **No real participant's name or email.** This is the failure mode specific to this project: names
  and addresses live in the app folder's `settings.yaml` (outside the repo). A diff that adds them to
  a test fixture, a docstring, a README example or a plan is a **blocker**.
- A legacy `.env`, `config/settings.yaml`, `output/` and `logs/` stay out of the commit; check the
  diff's file list, not just the contents. Only `.env.example` and `config/settings.example.yaml`
  are versioned, with fake data.
- `.gitignore` changes: verify nothing that must stay private became visible, and — the trap that bit
  this repo once — that no broad pattern (`[Ss]cripts`, `[Ll]ib`) silently hides a project folder.

## Domain invariants (`assignment`)
- The result is still a **single cycle**: `n` participants → `n` edges, everyone gives exactly once
  and receives exactly once, no fixed points, no sub-cycles. A change that permutes differently must
  prove this holds.
- Restrictions stay **symmetric** (`frozenset`): a rule that treats `A-B` differently from `B-A` is a
  bug, not a feature.
  The only one-way pairs are those of earlier draws (`PairValidator.one_way`), and only once no draw
  avoids them both ways. They may give way; a restriction or a group never does.
- A stricter rule can make the problem unsatisfiable — the `AssignmentError` path must stay reachable
  and tested, the shuffles must remain bounded by `max_attempts` and the search by `SEARCH_LIMIT`.
  `ImpossibleDrawError` is only for a proven impossibility.
- Validation rules belong in `PairValidator`, not inlined into `SecretSantaService`.

## Config (`config`)
- New values are read through the `Config` object. An `os.getenv(...)` or a second `yaml.safe_load`
  outside `config.py` is a warning.
- Every new key the code reads is added to `config/settings.example.yaml` (or `.env.example`) **and**
  documented in the README. A key that exists only in the private file breaks the next clone.
- Missing required config fails loudly with `ConfigError`, never silently defaults to something that
  looks like it worked.

## Email (`email`)
- **Sending stays opt-in.** `simulate=True` / `send=False` remain the defaults; `--send` (or a
  confirmed send in the window) is the only path that opens a connection. A default flipped to send
  is a blocker.
- The wording lives in `locales/*.json`, assembled by `templates/email_template.py`, never in the
  service. The service handles transport only.
- A resend reuses the archived assignment; anything that redraws for a resend is a blocker.
- A draw is archived before its first email; an email with no record behind it is a blocker.
- A second draw for the same exchange needs an explicit yes (`--again`, or the window's second
  confirmation), and nothing can start while a delivery runs.
- The sender's mailbox is only read: anything that marks, moves or deletes a message, or looks at one
  without the request's code, is a blocker. So is a log line with what somebody wrote.
- A participant without an email is a logged warning plus a failure count — it must not raise or
  abort the rest of the batch.
- SMTP failures surface as `EmailError`, never as a raw `smtplib` exception escaping the service.
- **One SMTP session per batch.** A `login()` moved back inside the per-recipient loop is a blocker:
  it gets the sender's account flagged partway through a delivery.
- **No receiver above DEBUG.** A log line that pairs a giver with their receiver at INFO or higher
  writes the whole draw into the log, which persists. `Email sent to <name>` is the INFO ceiling.
- **No draw order.** Givers are sent, logged and listed in the participants' order (or sorted).
  Iterating an assignment in cycle order — where each giver's receiver is the next giver — leaks the
  whole draw through an innocent-looking sequence of `Email sent to` lines or table rows: a blocker.

## Languages
- Code is **English**: identifiers, docstrings, comments, log messages and console output. A diff
  that introduces a Spanish identifier or docstring (`Persona`, `generar_asignaciones`) is a warning.
- **User-facing text lives in `src/invisible_friend/locales/*.json`** — the window and the emails,
  Spanish (`es`, default) and English (`en`). A literal shown to a user in code is a warning; a key
  added to one catalogue but not the other, or with different placeholders, fails the tests.

## Layering & style
- Dependencies point downward only: `models` / `validators` never import a service; no service
  imports `__main__`. A new import that inverts this is a warning.
- New code logs via `get_logger(__name__)`, not `print`. The `print`s in `__main__.py` and
  `print_assignments()` are the deliberate CLI output.
- The project's own exceptions (`exceptions.py`) are raised, never a bare `Exception`, and are
  chained with `raise ... from e`.
- New public functions are type-hinted (`mypy` runs with `disallow_untyped_defs`).

## Tests
- **No network, no SMTP or IMAP, no real config files.** `smtplib.SMTP_SSL` and `imaplib.IMAP4_SSL` patched, `tmp_path` for files,
  `monkeypatch` for env and CWD; the autouse fixture points `INVISIBLE_FRIEND_HOME` at a temp folder.
  A test that reads a real `.env`, settings or app folder is a blocker — it passes on your machine
  and fails everywhere else (or, worse, emails real people).
- Window logic is tested through `GuiController` without Tk; Tk smoke tests must skip where Tk
  cannot start (the CI's Linux jobs), and fail instead under `REQUIRE_TK` (its Windows job).
- Assignment tests assert **invariants over many runs**, never one hard-coded expected mapping: the
  shuffle is random and such a test is flaky by construction.
- Changed behavior comes with a test that would have failed before. Fixtures use fake names.
- pytest style: functions and fixtures, not `unittest.TestCase`.

## Packaging & versioning
- The version lives only in `pyproject.toml`; `__version__` reads it from the installed metadata.
  A hardcoded version string anywhere else is a warning (`config/settings.yaml`'s `app.version` is
  decorative and unused — don't start relying on it).
- A new runtime dependency goes in `[project.dependencies]`, a new tool in the `dev` extra, and the
  Stack section of `.github/copilot-instructions.md` is updated.
- `CHANGELOG.md` gains an entry under `## [Unreleased]` for anything user-visible.

## Hygiene
- `ruff check .` clean and `mypy src` clean on the touched files.
- Docs describing the changed behavior are updated in the same diff (`doc-sync.md` lists the set).
- No leftover debug `print`, commented-out code, or a stale reference to a file the diff deleted.
