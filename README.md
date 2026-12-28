# 🎁 Invisible Friend - Secret Santa organiser

Organise a **Secret Santa** (Amigo Invisible): list the people, mark who must not draw whom, make
the draw and email everyone the person they give a gift to. Keep several events apart (Christmas,
Epiphany...), each with its own people. Use the Christmas-themed window or the command line; both
share the same settings.

## 🌟 Features

✅ **Christmas window** - Three steps (people, gift, draw) under a snowy header, each saying what it still needs, with a guided tour
✅ **Paste a list** - Add everybody at once from a chat, a spreadsheet or an email; what is wrong stays there with the reason
✅ **Events** - Several Secret Santas (Christmas, Epiphany...), each with its own people, restrictions, groups, gift and history
✅ **Who takes part** - Leave someone out of one draw without deleting them or their restrictions
✅ **Fair, valid draw** - One single cycle: everyone gives once and receives once, nobody draws themselves
✅ **Restrictions** - Forbidden pairs, both ways (couples, siblings...); if a valid draw exists, it is found
✅ **Groups** - Name a family once and nobody in it draws anybody else in it: 5 people are one group instead of 10 restrictions
✅ **No repeats from past draws** - Whoever drew whom last time does not meet again in the next draw, either way; can be turned off per event
✅ **Gift details** - Exchange date and budget (minimum, optional maximum) in every email
✅ **Gift ideas by email** - Optional: ask everyone what they would like, the app reads the replies and whoever gives to each person sees them in the draw email
✅ **Spanish or English** - The window and the emails, Spanish by default
✅ **Test before sending** - A test draw that sends nothing, an email preview, and a test email to everyone or to the people you pick
✅ **History** - Every real draw kept for at least a year: who got their email, resend to one person or to all with the *same* draw
✅ **Explicit sending** - The command line simulates by default; only `--send` opens a connection
✅ **Private by design** - Nothing that reveals who gives to whom reaches the log, the console or a list
✅ **One-click executable** - Build scripts and an automatic GitHub Release with the `.exe`

---

## 📥 Download and run

The first start opens a **guided tour** of the window. Skip it whenever you like; Settings replays
it.

### Windows: the executable

Download the latest release from GitHub → **Releases**:

- `InvisibleFriend-vX.Y.Z.exe` — a single executable: download and run.
- `InvisibleFriend-vX.Y.Z-onedir.zip` — a folder; starts faster (unzip and run the `.exe` inside).

The executable is not signed, so a Windows 11 with **Smart App Control** on blocks it, with no
exception for a single program. Use the launcher below there.

### Windows, macOS and Linux: the launcher

No commands and nothing to set up by hand: it opens the same window from the source code.

1. Download **Source code (zip)** from the same release and extract **all** of it to a folder.
2. Open the launcher for your system:

| System | Open | If Python 3.11 or higher is missing |
|--------|------|-------------------------------------|
| Windows | `run.bat`, with a double click | It offers to install it, only for your user |
| macOS | `run.command`, with a double click | It says where to download it |
| Linux | `./run.sh`, in a terminal | It shows the command that installs it |

The first time it prepares the app in a `.venv` folder next to it, which needs Internet and may
take a minute. After that it opens straight away, and it prepares itself again if you update the
app or move the folder.

> **Blocked because it was downloaded?** Allow it only if you trust where you got it. On Windows,
> before extracting: right click on the `.zip` → **Properties** → **Unblock**. On macOS: **System
> Settings** → **Privacy & Security** → **Open Anyway**, or run `bash run.sh` in a terminal.

---

## 🪟 The window

```bash
python gui.py                    # from the project root
python -m invisible_friend.gui   # as a module
invisible-friend-gui             # script installed by pip (no console window on Windows)
```

Everything is in three steps, always in sight at the top. Each one says how it stands: ready, or what
is missing.

| Step | What it is for |
|------|----------------|
| **1. People** | The event's people: name, email and a box to tick for whether they **take part** this time. Add them one by one or [paste a whole list](#pasting-a-list); *Edit* changes or removes someone. Shows whom each person must not draw and how the last test email to them went. Beside it, who must not draw each other (both ways): **pairs**, or whole **groups** such as a family (*Edit* changes or removes either), and the switch *Do not repeat pairs from other draws* |
| **2. Gift** | Exchange day and month, minimum and optional maximum budget, with the lines the email will carry. Something that is not possible (a 31 February, a maximum below the minimum) stays as you wrote it, in red, and the draw cannot be sent until you correct it. Beside it, [the ideas](#asking-for-gift-ideas): optional, with a switch per event |
| **3. Draw** | A last look at everything, with a button to change whatever is not right, and the real send. Before it, if you like, a test draw (sends nothing; result behind a warning, email preview) and a test email (to everyone or to the people you tick). Once sent, it shows each person's delivery, and resends to one person or to everyone the **same** Secret Santa; the test emails are still there. The earlier draws are here too: they delete themselves after a year, except the ones the next draw still has to avoid |

Two more windows open from the header:

- The button with the **event's name** lists your events, separate Secret Santas such as Christmas and
  Epiphany: create one empty or as a copy of another, open, rename, delete (with its draws).
- **Settings** has what they all share: the Gmail account and its app password (*Check account* signs
  in without sending anything), the language, the folders where your data lives and the tour again.
  Remember to press *Save* after typing the account; if you forget, it asks before closing.

In any list, a click marks a row and the shortcuts act on it:

| Shortcut | What it does |
|----------|--------------|
| Double click or Enter | Opens the row: edit a person, a group or a pair, see somebody's ideas, open an event or an earlier draw |
| Space | Ticks or unticks whether that person takes part |
| Del | Removes the person, the group, the pair or the event (it asks first, except for a pair) |
| ↑ ↓ | Marks the row above or below |

The three steps always work on the event that the header names. Every
change is saved at once. A real send always makes a **new** draw (the test draw may have been
seen) and asks for confirmation first, with the event, the date, the budget, the sender and the language of
the emails. If a draw was already sent for this
exchange it warns you: a second one would give everybody a different person. It also points out two
people with the same email address, because whoever reads it would see both results.

The draw is saved in the history before the first email goes out. If the delivery is cut short
(the connection drops, the computer turns off), **do not make another draw**: open Draw, see who is
missing and press *Resend* next to their name. Resending needs the Gmail account in Settings, like
everything that sends emails.

### Pasting a list

*Paste list*, in People, adds many people at once. Write or paste one per line: first the name,
which may have several words, and then the address. Between the two there may be spaces, a comma, a
semicolon, a colon or a tab:

```text
Ana   ana@example.com
Luis Juan Fernandez, luis@example.com
Marta Gomez: marta@example.com / Leo; leo@example.com
```

Several people may share a line, as in the last one; ` / ` always separates people. The numbers or
bullets of a list, quotes and `Ana <ana@example.com>` are understood too.

The right ones are added when you press *Add*. The wrong ones stay in the box, each with its reason:
no name, no address, an address that is not valid, or a name that is already in the event or twice
in the list. Correct them and press *Add* again. Two people may have the same address, with the usual
warning.

### Groups

A group is a name ("Smith family") and a list of people: nobody in it can draw anybody else in it.
Create one with *Add group*, in **People**; *Edit* changes it or removes it.

- Groups and single pairs add up, and a person can be in several groups.
- They belong to the event. An event created as a copy of another gets its own copy of them.
- Renaming or removing a participant updates their groups. Someone who does not take part this time
  keeps their place in the group.
- **A group can hold at most half of the people taking part**: with more there is no possible draw,
  and the window (or the command line) says which group it is before drawing.

### Not repeating earlier draws

If Alice gave to Bob last Christmas, this Christmas neither Alice gives to Bob nor Bob to Alice. It
works like an automatic restriction, taken from the event's history (only draws that were really
sent count), and it is on by default. The checkbox in **People** turns it off for the open event.

- **How far back it looks** depends on how many people the most restricted person can draw, so that
  it never takes more than about half of anybody's options: the last draw below 8 options, the last
  two from 8, the last three from 12, and so on. With no groups or restrictions, that is two draws
  from 9 people and three from 13. A draw already sent for the coming exchange is avoided too.
- **When it cannot be done**, it gives way just enough and tells you, without saying who: first it
  lets somebody give to the person who gave to them, and only then lets somebody get the same person
  again. Your own restrictions and groups never give way.
- **Small groups**: with 3 or 4 people the only draw left is the last one turned around, and with 5
  there are two at most, so whoever remembers the last draw can work out the new one. The same goes
  for more people when somebody has only 4 options or fewer, as in two families of 4. The window
  warns you; turn the rule off if you prefer the surprise.
- **Events**: each one looks at its own history. An event created as a *copy* of another carries on
  from it, so *Christmas 2027* copied from *Christmas 2026* avoids its pairs; deleting the original
  deletes its history, and with it what the copy avoided. Someone renamed is recognised by their
  email address.

### Asking for gift ideas

An optional step, off by default. With it off, the draw and its emails are exactly the same as
always. Turn it on in **Gift**, about a week before the draw:

1. **Ask for ideas** emails everyone the question. They just reply, in their own words: several
   things, links, sizes, or what they do *not* want.
2. **Send reminder** is a second email, only if you want it. The people who have not answered are already
   ticked. Both emails can be sent again to whoever did not get them.
3. **Read replies** fetches the answers and shows what each person wrote. Nothing is read by itself:
   only when you press the button, and once more right before the real send.
4. **Send the draw** as usual, from the third step. Each email says what the person you give to has asked for.

- **Changing their mind**: everything a person writes is kept in order, so *"not the scarf after all,
  a novel instead"* reaches whoever gives to them right after the scarf.
- **"I don't know"** is recognised in many forms (*no idea*, *surprise me*, *no lo tengo claro*...),
  in Spanish, Catalan and English. Their words go in the email too, in case they did say something.
- **Checking for mistakes**: *See* opens one person's replies and lets you put them in
  better words. It shows who asked for what, never who gives to whom.
- **Nobody holds up the draw**: it can be sent with answers missing, and whoever gives to somebody who
  did not answer is told so.
- **After the draw the ideas are locked.** They can no longer be changed, and resending an email
  repeats it with the same ideas.
- **Photos and files are not passed on**: the app tells you who sent some, or something it could not
  read, so that you can describe them.

The replies are matched by the code in the subject (`BCDFGH-7`), so they are recognised even from
another address or from one that two people share, as long as nobody changes the subject. The app reads
them over IMAP with the same app password that sends the emails (`smtp.gmail.com` →
`imap.gmail.com`). It only looks at emails with that code, and it does not mark, move or delete
anything. Personal Gmail accounts allow it already; in a work or school account its administrator may
have to turn IMAP on.

---

## 📂 Where your data lives

Settings, credentials, draws and logs live in the standard per-user folders, never next to the
program:

| OS | Settings and sender (`settings.yaml`, `.env`) | Draws, history and logs |
|----|-----------------------------------------------|-------------------------|
| Windows | `%APPDATA%\InvisibleFriend` | `%LOCALAPPDATA%\InvisibleFriend` |
| macOS | `~/Library/Application Support/InvisibleFriend` | same; logs in `~/Library/Logs/InvisibleFriend` |
| Linux | `~/.config/invisible-friend` | `~/.local/share/invisible-friend`, logs in `~/.local/state/invisible-friend` |

- Each event keeps its own history: one file per real send, named down to the second
  (`history/navidad/2026-12-20_18-42-07.json`), deleted once it is more than a year old (checked
  on every start). The draws the next one has to avoid stay longer: one more year for each draw it
  looks back, two in all for a group of up to 8. Its last draw is saved as `draws/navidad.json`.
- The gift ideas people send are in `wishes/navidad.json`, and in the history of the draw that
  carried them. That file is deleted a year after it was started, or with its event. If it gets
  damaged, the app says so and sends no draw without the ideas: ask for them again (the damaged
  file stays beside it as `navidad.broken-<date>.json`) or turn the step off.
- `INVISIBLE_FRIEND_HOME=<folder>` puts everything in one folder instead (a portable install; the
  tests use it).
- **Coming from an older version?** The first run from the project folder copies your
  `config/settings.yaml` and `.env` there. They are copied, never moved, and an existing file is
  never overwritten.

---

## 🚀 Install from source

To develop the app or use its command line; just to open the window, the launcher above does it all.

Requires **Python 3.11 or higher** with Tkinter (on Linux: `sudo apt install python3-tk`).

```bash
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -e ".[dev]"        # the app and the dev tools
python gui.py                  # set everything up from the window
```

> The project uses **src-layout**, so it must be installed (`pip install -e .`) for
> `import invisible_friend` to work. The tests don't need it: `pythonpath` is set in `pyproject.toml`.

### 🔑 The sender (`.env`)

The window writes it for you, from Settings. By hand it holds:

| Variable | Description |
|----------|-------------|
| `MAILSENDER` | Gmail account the emails are sent from |
| `PASSWORD` | **App password** for that account, not the regular password. It also reads the replies with gift ideas |

App passwords are created at
[myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords) (two-step
verification required). On macOS and Linux the file is readable by its owner only.

### ⚙️ The settings (`settings.yaml`)

The window writes it; `config/settings.example.yaml` documents every key:

| Key | Description | Default |
|-----|-------------|---------|
| `app.language` | Language of the window and the emails: `es` or `en` | `es` |
| `app.max_attempts` | Shuffles to try before searching for a valid cycle step by step | `100` |
| `email.smtp_server` | SMTP server | `smtp.gmail.com` |
| `email.smtp_port` | SMTP port (SSL) | `465` |
| `app.active_event` | The event drawn when the command line gets no `--event` | the first event |
| `events` | The events, each with the keys below | one event |
| `events[].name` / `id` | Unique name; `id` (optional, made from the name) names its history folder | — |
| `events[].participants` | List of `{name, email}`; `active: false` leaves someone out of this draw | — |
| `events[].restrictions` | Pairs `[A, B]` that must not touch | `[]` |
| `events[].groups` | List of `{name, members}`: nobody in a group draws anybody else in it | none |
| `events[].avoid_past_draws` | `false` lets the pairs of earlier draws come out again | `true` |
| `events[].ask_wishes` | `true` adds the step that asks everyone for gift ideas by email | `false` |
| `events[].continues` | `id` of the event this one was copied from: its draws are avoided too | — |
| `events[].gift.exchange_day` | Day the gifts are exchanged | `24` |
| `events[].gift.exchange_month` | Month of the exchange, as a number | `12` |
| `events[].gift.min_budget` | Minimum budget per gift, in whole euros | `30` |
| `events[].gift.max_budget` | Optional maximum budget, in whole euros | empty (no maximum) |

Restrictions are **bidirectional**: `["Alice", "Bob"]` prevents both Alice giving to Bob and the
other way around. A group needs a unique name and at least two members, all of them participants of
the event. In `gift`, an empty value keeps the default; an impossible date, a maximum below
the minimum or an unknown key stops the run before anything is sent. A file from before events
(top-level `participants`, `restrictions`, `groups` and `gift`) still works: it is read as one event.

---

## 💻 Command line

```bash
python main.py                    # draw → print → save JSON → SIMULATE the emails
python main.py --send             # really send
python main.py --send --hide-draw # send without printing who got whom
python main.py --send --again     # a second, different draw for the same exchange
python main.py --event Reyes      # another event than the one last opened
python main.py --debug            # also record the draw itself in the log file
```

| Flag | Description | Default |
|------|-------------|---------|
| `--send` | Actually sends the emails (and archives the draw in the history) | disabled (simulates) |
| `--again` | With `--send`: make and send a new draw even if this exchange's already went out | disabled (refuses) |
| `--debug` | Also records the draw itself in the log file | disabled |
| `--hide-draw` | Does not print who was drawn for whom. Cannot be combined with `--debug` | disabled |
| `--config PATH` | Path to the settings YAML | the app folder's `settings.yaml` |
| `--event NAME` | The event to draw, by name or id (case-insensitive) | the one last opened in the window |
| `--output PATH` | Where to save the assignments JSON | `draws/<event>.json` in the app data folder |
| `--version` | Show the version | — |

`--send` works once per exchange: a second draw would give everybody a different person, so it stops
and says so. To send the *same* draw again, use the Draw step of the window; `--again` is for really
starting over. If two people share an email address, it warns you.

If the event asks for gift ideas, the emails carry the ones already read in the window: the command
line neither asks for them nor reads new replies.

Only the people taking part in the event are drawn and emailed. The emails go out in the
language set in `app.language`; the command line's own messages are English. Equivalent entry points: `python -m invisible_friend` and the `invisible-friend` script.

### 🤫 What never gives the draw away

- The log (`invisible_friend.log`) records **that** each email went out (`Email sent to Alice`),
  never to whom it pointed. Only `--debug` writes the draw itself.
- Emails go out — and are logged and listed — in the participants' order, never in draw order.
  In draw order each person's receiver would simply be the next name.
- The window shows a result only behind a warning and a second click.
- The Gift step says what each person asked for, never who gives to them. What people write does
  not go to the log, only how many answered.
- On macOS and Linux only your user can read the files the app writes. On Windows they are in your
  user's AppData folder.

---

## 🛠️ Build the executable

Install the build tools once, then run the script for your shell. It runs the lint and the tests
first, exactly like the release, and builds nothing if they fail:

```bash
pip install -e ".[dev,build]"
```
```powershell
.\build-local.ps1                # PowerShell
```
```bat
build-local.bat                  :: cmd.exe
```
```bash
./build-local.sh                 # Linux / macOS / Git Bash
```

| Option | What it does |
|--------|--------------|
| *(none)* | Checks, then builds `dist\InvisibleFriend.exe` **and** `dist\InvisibleFriend-vX.Y.Z-onedir.zip` |
| `-OneFileOnly` / `--one-file` | Only the `.exe`, about half the time |
| `-SkipChecks` / `--skip-checks` | No lint or tests (quick iterations) |

> On Linux and macOS PyInstaller builds a **native binary for that platform**, not a Windows
> `.exe`: there is no cross-compilation. The published `.exe` always comes from a Windows runner.

The icon is `assets/icon.ico`, drawn by `scripts/make_icon.py` (run it again to change it).

### 📦 Releases

`.github/workflows/release.yml` runs on every push to `master`. When that push **changed the
version** in `pyproject.toml` (and its tag does not exist yet), it runs the lint and the tests on
Windows, builds the `.exe` and the `.zip` with PyInstaller, creates the `vX.Y.Z` tag and publishes
the GitHub Release. If the version did not change, it finishes green without publishing anything.
It can also be started by hand from the Actions tab.

---

## 🧪 Tests

```bash
pytest                                                # whole suite
pytest --cov=invisible_friend --cov-report=term-missing
ruff check . ; ruff format --check . ; mypy src       # lint, formatting, types
```

No test opens a socket, reads your `.env` or touches your app folders: SMTP and IMAP are patched,
`INVISIBLE_FRIEND_HOME` points every test at a temporary folder, and the data is fake. The window's
tests need a display; without one they are skipped. The CI runs them on Windows, where `REQUIRE_TK=1`
turns that skip into a failure.

---

## 🏗️ Architecture

| Module | Responsibility |
|--------|----------------|
| **paths** | The per-OS app folders and the one-off copy of a project's old files |
| **Config** | Load and validate `settings.yaml` (its events) and the `.env`; `save_settings()` / `write_credentials()` |
| **PairValidator** | Allowed / forbidden pairs, both ways; `avoiding()` adds those of earlier draws |
| **SecretSantaService** | A valid single cycle that avoids earlier draws, returned in the participants' order |
| **EmailService** | One SMTP session per batch: assignments, test emails, requests for ideas, account check |
| **ReplyService** | Reads the replies with gift ideas over IMAP, changing nothing in the mailbox |
| **replies** | What somebody wrote in a reply (no quoted text or signature), and whether it is an idea or an "I don't know" |
| **WishStore** | Who was asked for ideas, what they answered and the organiser's corrections, per event |
| **EmailTemplate** | The email body, built from the language catalogues in `locales/` |
| **people_list** | Reads the names and addresses in a pasted text, and says what is wrong with the rest |
| **i18n** | Spanish and English texts for the window and the emails |
| **DrawHistory** | One dated record per real send and event, per-person delivery, pruned after a year (later if the next draw has to avoid it) |
| **InvisibleFriendApp** | The command line's flow; `deliver()` sends and archives for both front ends |
| **gui** | `controller` and `wish_desk` (all the logic, no Tk) + `app` and `header`, the steps (`people_view`, `gift_view` with `wish_view`, `draw_view`), the separate windows (`dialogs`, `events_dialog`, `settings_dialog`, `groups_dialog`, `paste_dialog`), `tour`, `lists`, `widgets`, `theme` |

All failures derive from `InvisibleFriendError` (`ConfigError`, `ValidationError`,
`AssignmentError`, `EmailError` and their subclasses), so they can be caught at once.

---

## 📝 License

MIT — see [LICENSE](LICENSE). Third-party attributions (PyYAML, python-dotenv) in
[NOTICE.md](NOTICE.md).
