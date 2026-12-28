# Common Workflows — InvisibleFriend

> Loaded by `planner` (domain-analysis Step 3) and `implementer` when a change matches one of these
> recipes. Each recipe lists the files to touch in order and the test that pins it.

## Add a YAML config key
1. `config/settings.example.yaml` → add the key with a **fake/neutral** value and a comment.
2. `config.py` → read it with a sane default, validate it (bad value → `ConfigError`) and expose it
   as a `@property`. Decide first whether it is **shared** (under `app:`/`email:`, read in
   `_parse_config()`, stored in `ConfigData`) or **per event** (read in `_build_event()`, stored in
   `EventData`, added to `_EVENT_KEYS` — unknown event keys are rejected — and to the legacy
   single-event layout's `_SINGLE_EVENT_KEYS` if it belongs there too).
3. `config.save_settings()` → write it back (`_event_document()` for a per-event key), or the
   window's next autosave drops it. `GuiController.create_event(copy_from=...)` copies per-event data.
4. Consumers read it from the `Config` object (or `GuiController.data`) — never re-open the YAML.
5. If the window edits it: a `GuiController` method (validation → `InputError(key)`) + its view.
6. `README.md` → document the key in the configuration table.
7. Test: `tests/test_config.py` → default when absent, parsed value when present, malformed →
   `ConfigError`, and the save/load round trip.
- Gotcha: real settings live in the app folder; work on the example file and on `tmp_path` copies.

## Add a secret / environment variable
1. `.env.example` → add the name with a placeholder value.
2. `config.py` → expose it as a `@property` reading `os.getenv(...)` and raising `ConfigError` when
   missing (the pattern of `email_sender` / `email_password`); `write_credentials()` if the window
   sets it.
3. Test: `tests/test_config.py` → `monkeypatch.setenv` for the happy path, `monkeypatch.delenv` +
   `pytest.raises(ConfigError)` for the missing one.
- Gotcha: the secret goes in the app folder's `.env` **only** — never in the YAML, a test or a doc.

## Change the assignment algorithm / add a restriction rule
1. `validators.py` → the rule belongs in `PairValidator` (`is_valid_pair` for a pairwise rule,
   `validate_cycle` for a whole-cycle rule). Keep restrictions **symmetric** (`frozenset`).
2. `services/secret_santa.py` → only touch it if the *search strategy* changes (shuffles up to
   `max_attempts`, then the bounded `_search_cycle()`); the rule itself stays in the validator. Keep returning the mapping in the
   participants' order.
3. Test: `tests/test_validators.py` for the rule (both directions `A-B` / `B-A`), and
   `tests/test_secret_santa.py` for the invariants over many runs. Never assert one concrete mapping.
- Gotcha: earlier draws are a *preference*, not a restriction: they go through `avoiding()` and
  `_stricter_rules()`, which give way step by step (`Overlap`). Restrictions never do.
- Gotcha: groups are expanded into pairs by `EventData.forbidden_pairs()`, only where `__main__.py` builds
  the validator. Whatever needs to know who can draw whom uses that, not `restrictions` alone.
- Gotcha: a stricter rule can make the problem unsatisfiable; assert the `AssignmentError` path too.
- Gotcha: anything that iterates givers in cycle order and shows or logs them leaks the draw.

## Change a text (window or email) / add a language
1. `src/invisible_friend/locales/es.json` **and** `en.json` → the same key, the same `{placeholders}`.
   A new language is one more `<code>.json` with `meta.name` and every key.
2. Code reads it with `Catalog(lang).text("section.key", **values)` (window: `self.t(...)`).
   Email copy is assembled in `templates/email_template.py`; the exchange date and the budget come
   from `GiftDetails`, not from the catalogue.
3. Test: `tests/test_i18n.py` already fails on a key or placeholder missing from one catalogue; add
   a rendering assertion in `tests/test_email_template.py` for email copy (fake names).
- Gotcha: the Spanish email is pinned character for character by a test; change it deliberately.
- Gotcha: Tk 8.6 cannot draw characters outside the BMP: no emoji in window texts (emails are fine).

## Add something to the window
1. Logic first: a `GuiController` method (no Tk), raising `InputError("errors.key")` for user
   mistakes, saving through `_changed()`. Network work must be callable from a worker thread.
2. Then the step or window it belongs to (`people_view`, `gift_view`, `draw_view`, `settings_dialog`...):
   a button that calls it — through `run_in_background()` for network work,
   with a `ConfirmDialog` before anything that emails people. One job at a time: while `busy`, no view
   is rebuilt, so its disabled buttons stay disabled (`app.action_buttons` are the ones to disable, and
   all come back to life afterwards: one that is dead for another reason must not be among them).
   A row of a list: `offer(row, key, on_open=button.invoke, ...)` gives it the shortcuts.
3. Texts in both catalogues; colours/fonts from `gui/theme.py` (a new text/background pair goes into
   `TEXT_PAIRS`).
4. Test: `tests/test_gui_controller.py` for the behaviour (SMTP patched); a smoke check in
   `tests/test_gui_app.py` if the widgets are non-trivial (`tests/user_input.py` clicks and presses
   keys: Tk's own `event_generate` does nothing on the hidden test window).
- Gotcha: a result shown to the organiser goes behind a warning (`TextDialog(warning=...)`).

## Add a CLI flag
1. `src/invisible_friend/__main__.py` → add the argument in `parse_args()` and thread it through
   `main()` into `InvisibleFriendApp.run(...)`. The root `main.py` is a thin launcher.
2. Document it in the README's flag table.
3. Test: `tests/test_main.py` → `parse_args([...])` yields the expected value **and** the flag
   changes the branch taken; no SMTP, no real config file.
- Gotcha: real sending stays explicit and opt-in — never add a flag whose *absence* sends, nor one
  that sends a second draw for the same exchange without `--again`.
- Gotcha: anything that prints the draw must honour `--hide-draw`; a flag that echoes it joins
  `--debug` in the mutually exclusive group.

## Build or release the executable
1. Locally: `.\build-local.ps1` (or `.bat` / `.sh`) after `pip install -e ".[dev,build]"`.
2. A new data file the app reads at runtime needs an `--add-data` in **all four** places:
   `build-local.ps1`, `build-local.bat`, `build-local.sh` and `.github/workflows/release.yml`.
3. Release: bump the version (below) and merge to `master`; the workflow publishes it.

## Bump the version (SemVer)
1. Decide the bump: **patch** (fix), **minor** (backward-compatible feat), **major** (breaking).
2. `pyproject.toml` → `version = "X.Y.Z"` (single source of truth).
3. `CHANGELOG.md` → move the `## [Unreleased]` entries under a new `## [X.Y.Z] - <date>` heading.
4. Merging that to `master` makes `release.yml` tag `vX.Y.Z` and publish the Release — **only when
   the user asks** for a release.
- Gotcha: `settings.yaml` also carries an `app.version` field; it is decorative and unused.
