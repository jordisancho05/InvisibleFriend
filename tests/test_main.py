"""Tests for the CLI entry point.

The critical thing here is that real delivery is **opt-in**: the default run
must never touch the network.
"""

import json
import logging
import os
import smtplib
import subprocess
import sys
from collections.abc import Callable
from datetime import datetime
from email import message_from_string, policy
from pathlib import Path
from unittest.mock import patch

import pytest

import invisible_friend
from invisible_friend.__main__ import InvisibleFriendApp, main, parse_args
from invisible_friend.exceptions import (
    AlreadySentError,
    InvisibleFriendError,
    LoginRejectedError,
)
from invisible_friend.history import Delivery, DrawHistory, DrawRecord
from invisible_friend.models import GiftDetails, Wish
from invisible_friend.paths import app_paths
from invisible_friend.services.secret_santa import Overlap, overlap
from invisible_friend.utils.logger import PACKAGE_LOGGER
from invisible_friend.wishes import WishStore

MINIMAL_YAML = """
participants:
  - name: "Alice"
    email: "alice@example.com"
  - name: "Bob"
    email: "bob@example.com"
  - name: "Charlie"
    email: "charlie@example.com"
"""


@pytest.fixture
def project_without_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A fresh checkout: a settings.yaml but no .env and no secrets in the environment."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)
    path = tmp_path / "settings.yaml"
    path.write_text(MINIMAL_YAML, encoding="utf-8")
    return path


def test_a_simulated_run_needs_no_credentials(project_without_secrets: Path) -> None:
    """The default run never opens a socket, so it must not demand a .env.

    Requiring credentials for a dry run pushes people into putting real ones in
    place just to try the app.
    """
    output = project_without_secrets.parent / "out.json"

    code = main(["--config", str(project_without_secrets), "--output", str(output)])

    assert code == 0
    assert output.exists()


def test_a_real_send_without_credentials_fails(project_without_secrets: Path) -> None:
    """--send does need the secrets, and says so instead of crashing."""
    code = main(
        [
            "--send",
            "--config",
            str(project_without_secrets),
            "--output",
            str(project_without_secrets.parent / "out.json"),
        ]
    )

    assert code == 1


@pytest.fixture
def environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Fake project: its own settings.yaml and dummy secrets."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MAILSENDER", "sender@example.com")
    monkeypatch.setenv("PASSWORD", "app-password")
    path = tmp_path / "settings.yaml"
    path.write_text(MINIMAL_YAML, encoding="utf-8")
    return path


def test_default_simulates(environment: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With no flags, the emails are simulated: simulate=True."""
    calls: list[bool] = []

    def fake_send(
        self: object,
        assignments: dict[str, str],
        emails: dict[str, str],
        simulate: bool = False,
    ) -> tuple[int, int]:
        calls.append(simulate)
        return (0, 0)

    monkeypatch.setattr(
        "invisible_friend.services.email_service.EmailService.send_assignments",
        fake_send,
    )

    app = InvisibleFriendApp(environment)
    app.run()

    assert calls == [True]


def test_send_flag_enables_delivery(environment: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With send=True a real delivery is requested: simulate=False."""
    calls: list[bool] = []

    def fake_send(
        self: object,
        assignments: dict[str, str],
        emails: dict[str, str],
        simulate: bool = False,
        progress: object = None,
        on_delivery: object = None,
        on_session: Callable[[], None] = lambda: None,
        wishes: object = None,
    ) -> tuple[int, int]:
        calls.append(simulate)
        on_session()
        return (3, 0)

    monkeypatch.setattr(
        "invisible_friend.services.email_service.EmailService.send_assignments",
        fake_send,
    )

    app = InvisibleFriendApp(environment)
    app.run(send=True)

    assert calls == [False]


def test_parse_args_defaults_to_not_sending() -> None:
    """The default of --send is False: it must be requested explicitly."""
    args = parse_args([])

    assert args.send is False
    assert args.again is False
    assert args.debug is False
    assert args.hide_draw is False
    assert args.config == app_paths().settings_file
    assert args.output is None, "resolved per event once the event is known"
    assert args.event is None


def test_debug_flag_turns_on_debug_logging(
    environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--debug is what puts the assignment detail in the log file."""
    monkeypatch.setattr(
        "invisible_friend.services.email_service.EmailService.send_assignments",
        lambda self, assignments, emails, simulate=False: (0, 0),
    )

    main(["--debug", "--config", str(environment), "--output", str(environment.parent / "o.json")])

    assert logging.getLogger(PACKAGE_LOGGER).level == logging.DEBUG


def test_without_debug_the_log_stays_at_info(
    environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The normal run records INFO, which never names a receiver."""
    monkeypatch.setattr(
        "invisible_friend.services.email_service.EmailService.send_assignments",
        lambda self, assignments, emails, simulate=False: (0, 0),
    )

    main(["--config", str(environment), "--output", str(environment.parent / "o.json")])

    assert logging.getLogger(PACKAGE_LOGGER).level == logging.INFO


def test_the_draw_is_printed_by_default(
    environment: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --hide-draw the console still shows every giver next to their receiver."""
    output = environment.parent / "out.json"

    assert main(["--config", str(environment), "--output", str(output)]) == 0

    draw = json.loads(output.read_text(encoding="utf-8"))["assignments"]
    console = capsys.readouterr().out.splitlines()
    for giver, receiver in draw.items():
        assert any(giver in line and receiver in line for line in console)


@pytest.mark.parametrize("send", [False, True], ids=["simulated", "sent"])
def test_hide_draw_keeps_the_draw_off_the_console(
    environment: Path, capsys: pytest.CaptureFixture[str], send: bool
) -> None:
    """An organiser who also takes part can run it without learning who got whom.

    The JSON still records the whole draw: it is the backup if an email fails.
    """
    output = environment.parent / "out.json"
    argv = ["--hide-draw", "--config", str(environment), "--output", str(output)]

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        code = main(["--send", *argv] if send else argv)

    assert code == 0
    assert mock_smtp.called is send
    draw = json.loads(output.read_text(encoding="utf-8"))["assignments"]
    assert len(draw) == 3, "the JSON still holds the full draw"
    console = capsys.readouterr().out.splitlines()
    for giver, receiver in draw.items():
        assert not any(giver in line and receiver in line for line in console), (
            f"{giver} and their receiver shared a console line"
        )


def test_hide_draw_cannot_be_combined_with_debug(capsys: pytest.CaptureFixture[str]) -> None:
    """--debug echoes the draw to the console, which is exactly what --hide-draw prevents."""
    with pytest.raises(SystemExit):
        parse_args(["--hide-draw", "--debug"])

    assert "not allowed with" in capsys.readouterr().err


def test_the_configured_gift_details_reach_the_email(environment: Path) -> None:
    """The date and budget in settings.yaml are what the participants read."""
    environment.write_text(
        MINIMAL_YAML
        + "gift:\n  exchange_day: 6\n  exchange_month: 1\n  min_budget: 20\n  max_budget: 40\n",
        encoding="utf-8",
    )
    output = environment.parent / "out.json"

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        code = main(["--send", "--config", str(environment), "--output", str(output)])

    assert code == 0
    connection = mock_smtp.return_value.__enter__.return_value
    raw = connection.sendmail.call_args_list[0].args[2]
    body = message_from_string(raw, policy=policy.default).get_content()
    assert "El regalo se entrega el día 6 de enero" in body
    assert "entre 20 € y 40 €" in body


def test_running_as_a_module_still_logs_the_flow(tmp_path: Path) -> None:
    """`python -m invisible_friend` executes this file under the name "__main__".

    A logger called "__main__" is not a child of the package logger, so its
    records reach no handler and the whole flow disappears from the log. Only a
    real subprocess can catch that, since importing the module names it
    `invisible_friend.__main__` and hides the problem.
    """
    config = tmp_path / "settings.yaml"
    config.write_text(MINIMAL_YAML, encoding="utf-8")
    environment = {k: v for k, v in os.environ.items() if k not in ("MAILSENDER", "PASSWORD")}
    # The child must run the code under test: an editable install made from another
    # checkout (a git worktree, say) would otherwise hand it that checkout's package.
    source = str(Path(invisible_friend.__file__).resolve().parents[1])
    environment["PYTHONPATH"] = os.pathsep.join(
        path for path in (source, environment.get("PYTHONPATH")) if path
    )

    result = subprocess.run(  # noqa: S603 - fixed argv: this interpreter and tmp_path paths
        [
            sys.executable,
            "-m",
            "invisible_friend",
            "--config",
            str(config),
            "--output",
            str(tmp_path / "out.json"),
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env=environment,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    log = (app_paths().log_dir / "invisible_friend.log").read_text(encoding="utf-8")
    assert "STARTING FULL SECRET SANTA FLOW" in log
    assert "Initializing Invisible Friend application" in log


def test_parse_args_accepts_the_flags() -> None:
    """--send, --hide-draw, --config and --output are parsed as expected."""
    args = parse_args(["--send", "--hide-draw", "--config", "other.yaml", "--output", "out.json"])

    assert args.send is True
    assert args.hide_draw is True
    assert args.config == Path("other.yaml")
    assert args.output == Path("out.json")


def test_old_spanish_flag_no_longer_exists(environment: Path) -> None:
    """The former Spanish send flag is gone: argparse rejects it."""
    with pytest.raises(SystemExit):
        parse_args(["--enviar"])


def test_main_uses_the_given_config_path(
    environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--config wins: the app is built with that YAML."""
    monkeypatch.setattr(
        "invisible_friend.services.email_service.EmailService.send_assignments",
        lambda self, assignments, emails, simulate=False: (0, 0),
    )

    code = main(["--config", str(environment), "--output", str(environment.parent / "out.json")])

    assert code == 0
    assert (environment.parent / "out.json").exists()


def test_main_returns_1_when_config_fails(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A missing YAML exits with code 1, with no raw traceback."""
    monkeypatch.chdir(tmp_path)

    assert main(["--config", str(tmp_path / "does_not_exist.yaml")]) == 1


def test_saves_the_assignments_to_the_output(
    environment: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The assignments JSON is written to the requested path."""
    monkeypatch.setattr(
        "invisible_friend.services.email_service.EmailService.send_assignments",
        lambda self, assignments, emails, simulate=False: (0, 0),
    )
    destination = environment.parent / "result.json"

    app = InvisibleFriendApp(environment)
    app.run(output_path=destination)

    assert destination.exists()


def test_the_first_run_copies_the_project_files_into_the_app_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run from a checkout with config/settings.yaml: it is adopted, and used."""
    project = tmp_path / "project"
    (project / "config").mkdir(parents=True)
    (project / "config" / "settings.yaml").write_text(MINIMAL_YAML, encoding="utf-8")
    monkeypatch.chdir(project)
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)

    code = main([])

    assert code == 0
    assert app_paths().settings_file.read_text(encoding="utf-8") == MINIMAL_YAML
    assert (project / "config" / "settings.yaml").exists(), "copied, not moved"


def test_a_real_send_is_archived_in_the_history(environment: Path) -> None:
    """Every draw that went out leaves a dated record in the app data folder."""
    with patch("smtplib.SMTP_SSL"):
        code = main(
            ["--send", "--config", str(environment), "--output", str(environment.parent / "o.json")]
        )

    assert code == 0
    records = DrawHistory(app_paths().event_history_dir("navidad")).records()
    assert len(records) == 1
    assert (records[0].sent, records[0].failed) == (3, 0)
    assert sorted(records[0].assignments) == ["Alice", "Bob", "Charlie"]


def test_a_simulated_run_leaves_no_history(environment: Path) -> None:
    """A simulation reached nobody, so it is not part of the history."""
    main(["--config", str(environment), "--output", str(environment.parent / "o.json")])

    assert DrawHistory(app_paths().event_history_dir("navidad")).records() == []


def test_draws_older_than_a_year_are_pruned_on_start(environment: Path) -> None:
    """Each run forgets the draws made more than a year ago."""
    history_dir = app_paths().history_dir
    history_dir.mkdir(parents=True)
    old = history_dir / "2001-12-20_18-00-00.json"
    old.write_text('{"assignments": {}}', encoding="utf-8")

    main(["--config", str(environment), "--output", str(environment.parent / "o.json")])

    assert not old.exists()


def test_the_email_language_follows_the_settings(environment: Path) -> None:
    """app.language: en sends the English email, from the command line too."""
    environment.write_text("app:\n  language: en\n" + MINIMAL_YAML, encoding="utf-8")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        main(
            ["--send", "--config", str(environment), "--output", str(environment.parent / "o.json")]
        )

    raw = mock_smtp.return_value.__enter__.return_value.sendmail.call_args_list[0].args[2]
    message = message_from_string(raw, policy=policy.default)
    assert "Secret Santa" in str(message["Subject"])
    assert message.get_content().startswith("Hi ")


def test_the_delivery_log_does_not_follow_the_draw(
    environment: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The "Email sent to" lines come in the settings' order, whatever the draw was."""
    with caplog.at_level(logging.INFO, logger=PACKAGE_LOGGER), patch("smtplib.SMTP_SSL"):
        main(
            [
                "--send",
                "--hide-draw",
                "--config",
                str(environment),
                "--output",
                str(environment.parent / "o.json"),
            ]
        )

    sent = [
        r.getMessage().removeprefix("Email sent to ")
        for r in caplog.records
        if r.getMessage().startswith("Email sent to ")
    ]
    assert sent == ["Alice", "Bob", "Charlie"]


def _run(environment: Path, *flags: str) -> int:
    output = str(environment.parent / "o.json")
    return main([*flags, "--config", str(environment), "--output", output])


def test_the_ideas_go_out_from_the_command_line_too(
    environment: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The same draw as from the window. The log counts the ideas: no names, no words."""
    environment.write_text("ask_wishes: true\n" + MINIMAL_YAML, encoding="utf-8")
    store = WishStore(app_paths().wishes_file("navidad"))
    store.correct(GiftDetails(), "Bob", "Una bufanda")
    store.correct(GiftDetails(), "Charlie", "No lo tengo claro")

    with caplog.at_level(logging.DEBUG, logger=PACKAGE_LOGGER):
        assert _run(environment) == 0
        with patch("smtplib.SMTP_SSL") as mock_smtp:
            assert _run(environment, "--send", "--hide-draw") == 0

    calls = mock_smtp.return_value.__enter__.return_value.sendmail.call_args_list
    bodies = {
        call.args[1]: message_from_string(call.args[2], policy=policy.default).get_content()
        for call in calls
    }
    record = DrawHistory(app_paths().event_history_dir("navidad")).records()[0]
    giver = next(name for name, receiver in record.assignments.items() if receiver == "Bob")
    assert [to for to, body in bodies.items() if "Una bufanda" in body] == [
        f"{giver.lower()}@example.com"
    ]
    assert record.wishes == {
        "Alice": Wish("none"),
        "Bob": Wish("ideas", ("Una bufanda",)),
        "Charlie": Wish("unsure", ("No lo tengo claro",)),
    }
    assert "1 people with ideas, 1 not sure, 1 without" in caplog.text
    assert "bufanda" not in caplog.text


def test_nothing_is_sent_with_the_ideas_unreadable(environment: Path) -> None:
    """The same as in the window: no draw goes out as if nobody had asked for anything."""
    environment.write_text("ask_wishes: true\n" + MINIMAL_YAML, encoding="utf-8")
    path = app_paths().wishes_file("navidad")
    WishStore(path).correct(GiftDetails(), "Bob", "Una bufanda")
    path.write_text("not json", encoding="utf-8")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        assert _run(environment, "--send") == 1

    mock_smtp.return_value.__enter__.return_value.sendmail.assert_not_called()
    assert DrawHistory(app_paths().event_history_dir("navidad")).records() == []


def test_with_nobody_asked_the_emails_say_nothing_about_ideas(
    environment: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The step is on, but it was skipped this time."""
    environment.write_text("ask_wishes: true\n" + MINIMAL_YAML, encoding="utf-8")

    with caplog.at_level(logging.INFO, logger=PACKAGE_LOGGER), patch("smtplib.SMTP_SSL"):
        assert _run(environment, "--send") == 0

    assert "Nobody has been asked for ideas" in caplog.text
    assert DrawHistory(app_paths().event_history_dir("navidad")).records()[0].wishes is None


def test_old_ideas_are_pruned_on_start(environment: Path) -> None:
    """People's words are not kept longer than the draws."""
    store = WishStore(app_paths().wishes_file("navidad"), lambda: datetime(2001, 12, 1))
    store.ensure(GiftDetails(), ["Alice"])

    _run(environment)

    assert not store.path.exists()


EVENTS_YAML = """
events:
  - name: Navidad
    participants:
      - {name: Alice, email: alice@example.com}
      - {name: Bob, email: bob@example.com, active: false}
      - {name: Charlie, email: charlie@example.com}
      - {name: Diana, email: diana@example.com}
  - name: Reyes
    gift: {exchange_day: 6, exchange_month: 1}
    participants:
      - {name: Eve, email: eve@example.com}
      - {name: Frank, email: frank@example.com}
"""


def test_the_event_flag_picks_the_event_and_keeps_its_history_apart(environment: Path) -> None:
    """`--event reyes` emails Reyes' people and archives under Reyes only."""
    environment.write_text(EVENTS_YAML, encoding="utf-8")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        code = main(["--send", "--event", "reyes", "--config", str(environment)])

    assert code == 0
    recipients = [
        c.args[1] for c in mock_smtp.return_value.__enter__.return_value.sendmail.call_args_list
    ]
    assert sorted(recipients) == ["eve@example.com", "frank@example.com"]
    assert len(DrawHistory(app_paths().event_history_dir("reyes")).records()) == 1
    assert DrawHistory(app_paths().event_history_dir("navidad")).records() == []
    assert app_paths().draw_file("reyes").is_file()


def test_someone_not_taking_part_gets_no_email(environment: Path) -> None:
    """Bob sits this one out: three emails, none to him, and he is not in the draw."""
    environment.write_text(EVENTS_YAML, encoding="utf-8")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        main(["--send", "--event", "Navidad", "--config", str(environment)])

    recipients = [
        c.args[1] for c in mock_smtp.return_value.__enter__.return_value.sendmail.call_args_list
    ]
    assert "bob@example.com" not in recipients
    assert len(recipients) == 3
    draw = DrawHistory(app_paths().event_history_dir("navidad")).records()[0].assignments
    assert "Bob" not in draw and "Bob" not in draw.values()


def test_an_unknown_event_fails_without_sending(environment: Path) -> None:
    """A typo in --event is a controlled error, and nobody is emailed."""
    environment.write_text(EVENTS_YAML, encoding="utf-8")

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        code = main(["--send", "--event", "pascua", "--config", str(environment)])

    assert code == 1
    mock_smtp.assert_not_called()


def _run_until_the_second_email(environment: Path) -> InvisibleFriendApp:
    """A real delivery killed while the second email is going out."""
    app = InvisibleFriendApp(environment)
    with patch("smtplib.SMTP_SSL") as mock_smtp:
        connection = mock_smtp.return_value.__enter__.return_value
        connection.sendmail.side_effect = [None, KeyboardInterrupt()]
        with pytest.raises(KeyboardInterrupt):
            app.run(send=True)
    return app


def test_a_delivery_cut_short_keeps_its_draw_and_who_got_it(environment: Path) -> None:
    """The person who already has an email must not end up with a second, different draw."""
    app = _run_until_the_second_email(environment)

    records = app.history.records()
    assert len(records) == 1
    names = list(records[0].assignments)
    assert records[0].sent == 1
    assert records[0].deliveries[names[0]].delivered
    assert records[0].undelivered() == sorted(names[1:])


def test_a_rejected_login_leaves_no_history(environment: Path) -> None:
    """Nobody was written to, so there is no draw to remember: sending again is safe."""
    app = InvisibleFriendApp(environment)

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        connection = mock_smtp.return_value.__enter__.return_value
        connection.login.side_effect = smtplib.SMTPAuthenticationError(535, b"no")
        with pytest.raises(LoginRejectedError):
            app.run(send=True)

    assert app.history.records() == []


def test_a_history_that_stops_writing_does_not_stop_the_emails(environment: Path) -> None:
    """Once the draw is on disk, everybody still gets their email."""
    app = InvisibleFriendApp(environment)

    with (
        patch("smtplib.SMTP_SSL") as mock_smtp,
        patch.object(app.history, "update_deliveries", side_effect=InvisibleFriendError("full")),
    ):
        app.run(send=True)

    connection = mock_smtp.return_value.__enter__.return_value
    assert connection.sendmail.call_count == len(app.config.players)
    assert len(app.history.records()) == 1


def test_a_second_send_for_the_same_exchange_is_refused(
    environment: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Running --send twice must not give everybody a second, different person."""
    argv = ["--send", "--config", str(environment)]
    with patch("smtplib.SMTP_SSL"):
        assert main(argv) == 0
    saved = app_paths().draw_file("navidad").read_text(encoding="utf-8")
    capsys.readouterr()

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        code = main(argv)

    assert code == 1
    mock_smtp.assert_not_called()
    assert len(DrawHistory(app_paths().event_history_dir("navidad")).records()) == 1
    assert app_paths().draw_file("navidad").read_text(encoding="utf-8") == saved
    console = capsys.readouterr().out
    assert "already sent" in console and "--again" in console
    assert "->" not in console, "no new draw was made, let alone shown"


def test_again_sends_a_new_draw_on_purpose(environment: Path) -> None:
    """The way out for whoever really wants to start over."""
    argv = ["--send", "--config", str(environment)]
    with patch("smtplib.SMTP_SSL"):
        main(argv)
        code = main([*argv, "--again"])

    assert code == 0
    assert len(DrawHistory(app_paths().event_history_dir("navidad")).records()) == 2


def test_simulating_after_a_send_is_still_allowed(environment: Path) -> None:
    """Only a real delivery can contradict the draw people already have."""
    with patch("smtplib.SMTP_SSL"):
        main(["--send", "--config", str(environment)])

    assert main(["--config", str(environment), "--output", str(environment.parent / "o.json")]) == 0


def test_again_needs_send(capsys: pytest.CaptureFixture[str]) -> None:
    """Alone it would do nothing, so it says so."""
    with pytest.raises(SystemExit):
        parse_args(["--again"])

    assert "--send" in capsys.readouterr().err


def test_an_attempt_that_never_connects_keeps_the_saved_draw(environment: Path) -> None:
    """The JSON holds the draw people received, not one that never left the computer."""
    app = InvisibleFriendApp(environment)
    with patch("smtplib.SMTP_SSL"):
        app.run(send=True)
    received = app_paths().draw_file("navidad").read_bytes()

    with (
        patch("smtplib.SMTP_SSL", side_effect=OSError("no network")),
        patch.object(app, "generate_assignments", return_value={}) as other_draw,
        pytest.raises(InvisibleFriendError),
    ):
        app.run(send=True, again=True)

    other_draw.assert_called_once()
    assert app_paths().draw_file("navidad").read_bytes() == received


@pytest.mark.parametrize("failing", [1, 2, 3], ids=["first", "middle", "last"])
def test_an_outcome_the_history_missed_is_written_later(environment: Path, failing: int) -> None:
    """A file held for an instant by an antivirus must not lose that person's result."""
    app = InvisibleFriendApp(environment)
    real, calls = app.history.update_deliveries, 0

    def flaky(record: DrawRecord, updates: dict[str, Delivery]) -> DrawRecord:
        nonlocal calls
        calls += 1
        if calls == failing:
            raise InvisibleFriendError("in use")
        return real(record, updates)

    with patch("smtplib.SMTP_SSL"), patch.object(app.history, "update_deliveries", flaky):
        app.run(send=True)

    record = app.history.records()[0]
    assert (record.sent, record.failed) == (3, 0)
    assert record.undelivered() == []


def test_people_sharing_an_address_are_pointed_out(
    environment: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Allowed (a family mailbox), but a pasted address would leak somebody's result."""
    environment.write_text(MINIMAL_YAML.replace("bob@", "Alice@"), encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger=PACKAGE_LOGGER):
        assert main(["--config", str(environment)]) == 0

    assert any("Alice and Bob share one email address" in r.getMessage() for r in caplog.records)


def test_the_refusal_is_one_of_the_projects_errors(environment: Path) -> None:
    """So the callers that handle InvisibleFriendError handle it too."""
    app = InvisibleFriendApp(environment)
    with patch("smtplib.SMTP_SSL"):
        app.run(send=True)

        with pytest.raises(AlreadySentError):
            app.run(send=True)


def _yearly_draws(environment: Path, yaml: str, years: int) -> list[dict[str, str]]:
    """What a real send draws each December, one year after another, oldest first."""
    environment.write_text(yaml, encoding="utf-8")
    draws = []
    for year in range(2026, 2026 + years):
        app = InvisibleFriendApp(environment, clock=lambda year=year: datetime(year, 12, 1))
        app.history.prune()
        with patch("smtplib.SMTP_SSL"):
            app.run(send=True)
        draws.append(dict(app.history.records()[0].assignments))
    return draws


def _yaml(people: int) -> str:
    lines = [f"  - {{name: P{i}, email: p{i}@example.com}}\n" for i in range(people)]
    return "participants:\n" + "".join(lines)


def test_whoever_met_last_year_does_not_meet_this_year(environment: Path) -> None:
    """Seven people avoid the draw before, in both directions, every year."""
    draws = _yearly_draws(environment, _yaml(7), years=8)

    for before, after in zip(draws, draws[1:], strict=False):
        assert overlap(after, [before]) is Overlap.NONE


def test_a_bigger_group_also_avoids_the_year_before_last(environment: Path) -> None:
    """Nine people look two draws back, although records last a year on their own."""
    draws = _yearly_draws(environment, _yaml(9), years=6)

    for i in range(2, len(draws)):
        assert overlap(draws[i], draws[i - 2 : i]) is Overlap.NONE


def test_with_the_rule_off_a_pair_may_repeat(environment: Path) -> None:
    """Two people whose only draw is the same one: allowed, and nothing to warn about."""
    environment.write_text("avoid_past_draws: false\n" + _yaml(3), encoding="utf-8")
    app = InvisibleFriendApp(environment)
    with patch("smtplib.SMTP_SSL"):
        app.run(send=True)
    last = app.history.records()[0].assignments

    kinds = {
        overlap({a.name: b.name for a, b in app.generate_assignments().items()}, [last])
        for _ in range(60)
    }

    assert kinds == {Overlap.REPEATED, Overlap.SWAPPED}
    assert app.overlap is Overlap.NONE


def test_giving_the_rule_up_is_said_without_naming_anybody(
    environment: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Three people can only swap places; who does is part of the secret."""
    with caplog.at_level(logging.INFO, logger=PACKAGE_LOGGER):
        _yearly_draws(environment, MINIMAL_YAML, years=2)

    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "earlier draw" in warnings[0]
    assert not any(name in warnings[0] for name in ("Alice", "Bob", "Charlie"))
