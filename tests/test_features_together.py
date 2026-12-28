"""The pasted list, the groups and the ideas by email in one same event.

Each one has its own tests; these check that none of them breaks another. Emails go
to a patched `smtplib.SMTP_SSL` and replies come from a mailbox in memory.
"""

import logging
import re
from datetime import datetime
from email import message_from_string, policy
from unittest.mock import MagicMock, patch

import pytest
import yaml

from invisible_friend.__main__ import InvisibleFriendApp
from invisible_friend.config import Config
from invisible_friend.gui.controller import GuiController
from invisible_friend.gui.wish_desk import WishDesk
from invisible_friend.models import Group
from invisible_friend.paths import app_paths
from tests.mailbox import FakeMailbox, reply

PASTED = """Ana   ana@example.com
Luis Juan Fernandez, luis@example.com
Marta: marta@example.com / Leo; leo@example.com
Eva\teva@example.com
Hugo hugo@example.com
"""
NORTH = ["Ana", "Luis Juan Fernandez", "Marta"]
SOUTH = ["Leo", "Eva", "Hugo"]
IDEAS = {name: f"Idea number {n}" for n, name in enumerate([*NORTH, *SOUTH], start=1)}
MONDAY = datetime(2026, 12, 7, 10, 0)


@pytest.fixture
def control(monkeypatch: pytest.MonkeyPatch) -> GuiController:
    """Six people pasted at once, in two families, with the ideas step on."""
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)
    controller = GuiController(app_paths(), lambda: MONDAY)
    assert controller.add_people(PASTED).wrong == []
    controller.add_group("North", NORTH)
    controller.add_group("South", SOUTH)
    controller.set_gift(24, 12, 30, None)
    controller.save_sender("organiser@gmail.com", "app-password")
    controller.set_ask_wishes(True)
    return controller


def _bodies(mock_smtp: MagicMock) -> dict[str, str]:
    """Address -> body of everything handed to the patched server."""
    found = {}
    for call in mock_smtp.return_value.__enter__.return_value.sendmail.call_args_list:
        body = message_from_string(call.args[2], policy=policy.default).get_body(("plain",))
        assert body is not None
        found[call.args[1]] = str(body.get_content())
    return found


def _collect_ideas(controller: GuiController) -> WishDesk:
    """Everybody is asked, everybody answers and the app reads it."""
    desk = WishDesk(controller)
    with patch("smtplib.SMTP_SSL"):
        desk.ask(list(IDEAS))
    asked = desk.current()
    assert asked is not None
    mailbox = FakeMailbox()
    for name, idea in IDEAS.items():
        mailbox.add(reply(f"Re: ({asked.reference(name)})", idea), MONDAY)
    with patch("imaplib.IMAP4_SSL", mailbox):
        desk.read()
    return desk


def _assert_right(controller: GuiController, draw: dict[str, str], bodies: dict[str, str]) -> None:
    """Everybody once, never their own family, and with the ideas of their receiver only."""
    assert set(draw) == set(draw.values()) == set(IDEAS)
    addresses = {person.name: person.email for person in controller.data.participants}
    for giver, receiver in draw.items():
        assert not any({giver, receiver} <= set(family) for family in (NORTH, SOUTH))
        assert re.findall(r"Idea number \d", bodies[addresses[giver]]) == [IDEAS[receiver]]


def test_a_pasted_list_with_families_and_ideas_goes_out_right(
    control: GuiController, caplog: pytest.LogCaptureFixture
) -> None:
    """Nobody gets their own family, and each email carries the ideas of its receiver only."""
    _collect_ideas(control)
    with caplog.at_level(logging.INFO), patch("smtplib.SMTP_SSL") as mock_smtp:
        result = control.send()

    assert (result.sent, result.failed) == (6, 0)
    record = control.current_draw()
    assert record is not None
    _assert_right(control, record.assignments, _bodies(mock_smtp))
    # Neither who gives to whom nor what they asked for.
    assert "Email sent to Ana" in caplog.text
    assert "Idea number" not in caplog.text
    for line in caplog.messages:
        assert sum(name in line for name in IDEAS) <= 1, line


def test_a_rename_and_a_removal_reach_the_group_and_the_ideas(control: GuiController) -> None:
    """The same edit keeps both: who the person is apart from, and what they asked for."""
    desk = _collect_ideas(control)

    control.update_person("Ana", "Ana Ruiz", "ana@example.com")
    control.remove_person("Hugo")

    assert [group.members for group in control.data.event.groups] == [
        ["Ana Ruiz", *NORTH[1:]],
        ["Leo", "Eva"],
    ]
    assert desk.answers("Ana Ruiz").texts() == [IDEAS["Ana"]]
    assert "Hugo" not in {row.name for row in desk.rows()}


def test_whoever_is_pasted_after_asking_is_still_to_be_asked(control: GuiController) -> None:
    """A late list does not touch the ideas already read, and the new people show as missing."""
    desk = _collect_ideas(control)

    control.add_people("Nora nora@example.com")

    assert desk.summary()["none"] == 1
    assert desk.answers("Ana").texts() == [IDEAS["Ana"]]


def test_a_copy_of_the_event_takes_the_groups_and_the_switch_but_not_the_ideas(
    control: GuiController,
) -> None:
    """A new edition starts with the same families and nobody asked yet."""
    _collect_ideas(control)

    control.create_event("Reyes", copy_from=control.data.active_event)

    event = control.data.event
    assert [(group.name, group.members) for group in event.groups] == [
        ("North", NORTH),
        ("South", SOUTH),
    ]
    assert event.ask_wishes
    assert WishDesk(control).current() is None


def test_the_steps_name_an_oversized_group_and_keep_the_ideas(control: GuiController) -> None:
    """The two features share the list of steps: each one says its own."""
    control.set_active("Leo", False)

    steps = {step.id: step for step in control.checklist()}

    assert list(steps) == ["people", "gift", "wishes", "sender"]
    assert (steps["people"].state, steps["people"].key) == ("missing", "groups.too_big")
    assert (steps["wishes"].state, steps["wishes"].key) == ("todo", "wishes.step_todo")
    assert control.tab_states()["draw"].key == "gui.tab_draw_people"
    assert not control.ready_to_email()


@pytest.mark.parametrize("single_event", [False, True])
def test_the_settings_keep_the_groups_and_the_switch(
    control: GuiController, single_event: bool
) -> None:
    """Both keys are read back, from the list of events and from the single-event layout."""
    path = app_paths().settings_file
    if single_event:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
        [event] = document.pop("events")
        document["app"].pop("active_event")
        document |= {key: event[key] for key in event if key not in ("id", "name")}
        path.write_text(yaml.safe_dump(document, allow_unicode=True), encoding="utf-8")

    config = Config(path)

    assert config.event.groups == [Group("North", NORTH), Group("South", SOUTH)]
    assert config.event.ask_wishes
    assert [person.name for person in config.participants] == list(IDEAS)


def test_the_command_line_uses_the_groups_and_the_ideas_too(control: GuiController) -> None:
    """`--send` on the settings the window saved: apart from their family, with the ideas."""
    _collect_ideas(control)
    app = InvisibleFriendApp(app_paths().settings_file, app_paths(), clock=lambda: MONDAY)

    with patch("smtplib.SMTP_SSL") as mock_smtp:
        app.run(send=True, hide_draw=True)

    record = control.current_draw()
    assert record is not None
    _assert_right(control, record.assignments, _bodies(mock_smtp))
