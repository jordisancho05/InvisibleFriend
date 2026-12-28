# Common Commands — InvisibleFriend

> Python project. Commands assume Windows + PowerShell (adjust the venv activate path on other OSes).

## Environment
```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"                   # editable install + dev tools (pytest, ruff, mypy, ...)
pip install -e ".[dev,build]"             # + PyInstaller, to build the executable
```

## Configure (real data lives in the app folders, outside the repo)
```powershell
python gui.py                              # the window writes settings.yaml and the .env for you
```
- By hand: copy `config\settings.example.yaml` and `.env.example` into the app config folder
  (`%APPDATA%\InvisibleFriend` on Windows) as `settings.yaml` and `.env`.
- Running once from a checkout that still has `config\settings.yaml` / `.env` copies them there.
- `PASSWORD` must be a Gmail **app password**, not the account password.
- `$env:INVISIBLE_FRIEND_HOME = "C:\some\folder"` puts every app folder under one directory.

## Run
```powershell
python gui.py                              # the window
python -m invisible_friend.gui             # same
.\run.bat                                  # same, preparing Python and .venv if needed (run.sh / run.command)
python main.py                             # generate → print → save JSON → SIMULATE the emails
python main.py --send                      # actually send over SMTP and archive the draw
python main.py --debug                     # also record the draw itself in the log file
python main.py --send --hide-draw          # send without printing who got whom
python main.py --send --again              # a second, different draw for the same exchange
python main.py --event Reyes               # another event than the one last opened
python main.py --config other.yaml --output out.json
python main.py --help                      # all flags
# equivalent entry points:
python -m invisible_friend
invisible-friend                           # console script (after pip install -e .)
invisible-friend-gui                       # window script (no console on Windows)
```
- The default CLI run **does not send email**: `--send` is the only path that opens an SMTP
  connection, and the only one that reads `MAILSENDER` / `PASSWORD`. A dry run needs no `.env`.
- `--send` stops when this exchange's draw already went out (`AlreadySentError`): resend it from the
  window's Draw step, or add `--again` to give everybody a different person.
- The JSON (`draws/<event>.json`), the history (`history/<event>/`, one file per real send,
  pruned after a year unless the next draw must avoid it) and the rotating `invisible_friend.log` live in the app data/log folders.
- Without `--event` the CLI draws the event last opened in the window (`app.active_event`), or
  the first; only that event's people with `active` (the default) are drawn and emailed.
- The CLI sends the ideas already read in the window (`wishes/<event>.json`), but neither asks for them
  nor reads new replies.
- **The log never records who was drawn for whom unless you pass `--debug`**, and recipients are
  logged in the participants' order, never in draw order.
- **Taking part yourself?** `--send --hide-draw` keeps the draw off the console too. The JSON still
  records it (the backup for a failed email), so leave it unopened. `--hide-draw` and `--debug` are
  mutually exclusive: `--debug` echoes the draw to the console.

## Test
```powershell
pytest                                     # whole suite
pytest tests/test_secret_santa.py          # one file
pytest tests/test_gui_controller.py        # the window's logic (no display needed)
pytest -k email                            # by keyword
pytest -q                                  # quiet
pytest --cov=invisible_friend --cov-report=term-missing   # coverage (opt-in, not in addopts)
```
- **No SMTP or IMAP, no real data in tests**: `smtplib.SMTP_SSL` and `imaplib.IMAP4_SSL` are mocked and the autouse fixture points
  `INVISIBLE_FRIEND_HOME` at a temporary folder. A test that opens a socket is a bug.
- Randomness: `SecretSantaService` shuffles, so assert **invariants** (it's a cycle, no forbidden
  pair, everyone appears once) — never a fixed expected mapping.
- The tests that use the `root` fixture (`tests/test_gui_app.py`, part of `tests/test_groups.py`) need a
  display; they skip themselves where Tk cannot start (the CI's Linux jobs).
  With `REQUIRE_TK=1` (the CI's Windows job, the release) that is a failure instead.

## Lint / format / types
```powershell
ruff check .                               # lint
ruff check . --fix                         # autofix
ruff format .                              # format
mypy src                                   # static types
```

## Build the executable
```powershell
.\build-local.ps1                          # lint + tests, then dist\InvisibleFriend.exe + onedir .zip
.\build-local.ps1 -OneFileOnly             # only the .exe
.\build-local.ps1 -SkipChecks              # no lint/tests (quick iterations)
python scripts\make_icon.py                # redraw assets\icon.ico
```
- `build-local.bat` (cmd) and `build-local.sh` (Linux/macOS/Git Bash) do the same; on Linux/macOS
  the result is a native binary, not a `.exe`.

## Version bump (SemVer) and release
```powershell
# edit the version in pyproject.toml and move CHANGELOG's [Unreleased] under it, then merge to master
```
- Version is single-sourced in `pyproject.toml`. When a push to `master` changes it,
  `.github/workflows/release.yml` builds the executable and publishes the `vX.Y.Z` Release (tag
  included). It can also be run by hand from the Actions tab.
