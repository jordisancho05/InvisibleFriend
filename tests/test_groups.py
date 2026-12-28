"""Tests for the groups (a family...) whose members never draw each other.

From the settings file to the window. The draw is random, so its tests assert the
rule over many runs, never one expected mapping. Tk tests skip where it cannot start.
"""

import json
import logging
import tkinter as tk
from collections.abc import Callable
from datetime import datetime
from itertools import combinations
from pathlib import Path
from unittest.mock import patch

import pytest
import yaml

from invisible_friend.__main__ import InvisibleFriendApp, main
from invisible_friend.config import Config, save_settings
from invisible_friend.exceptions import ConfigError, ImpossibleDrawError
from invisible_friend.gui.app import SantaApp
from invisible_friend.gui.controller import GuiController, InputError
from invisible_friend.gui.dialogs import ThemedDialog
from invisible_friend.history import DrawHistory
from invisible_friend.models import ConfigData, EventData, Group, Person
from invisible_friend.paths import app_paths
from invisible_friend.services.secret_santa import (
    GUESSABLE_OPTIONS,
    Overlap,
    draws_to_avoid,
    overlap,
)
from invisible_friend.utils.logger import PACKAGE_LOGGER

REPETITIONS = 25


@pytest.fixture(autouse=True)
def no_real_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start every test with no sender."""
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)


def _names(first: int, last: int) -> list[str]:
    return [f"P{i}" for i in range(first, last + 1)]


def _event(players: int, *groups: list[str], **values: object) -> EventData:
    """An event of P1, P2... with a group per list of names."""
    return EventData(
        id="navidad",
        name="Navidad",
        participants=[Person(name, f"{name.lower()}@example.com") for name in _names(1, players)],
        groups=[Group(f"Familia {i}", names) for i, names in enumerate(groups, start=1)],
        **values,  # type: ignore[arg-type]
    )


def _save(event: EventData) -> Path:
    """Write the event as the settings both the window and the command line read."""
    path = app_paths().settings_file
    save_settings(ConfigData(events=[event], active_event=event.id), path)
    return path


def _by_name(draw: dict[Person, Person]) -> dict[str, str]:
    return {giver.name: receiver.name for giver, receiver in draw.items()}


def _assert_apart(draw: dict[str, str], groups: list[Group]) -> None:
    for group in groups:
        for giver, receiver in draw.items():
            assert not {giver, receiver} <= set(group.members), group.name


# -- model -------------------------------------------------------------------


def test_a_group_forbids_every_pair_inside_it() -> None:
    """A family of 5 is one group instead of 10 restrictions, added to the ones there are."""
    event = _event(10, _names(1, 5), restrictions=[["P6", "P7"]])

    pairs = {frozenset(pair) for pair in event.forbidden_pairs()}

    assert pairs == {frozenset(p) for p in combinations(_names(1, 5), 2)} | {
        frozenset(("P6", "P7"))
    }
    assert event.restrictions == [["P6", "P7"]], "the groups are not written into them"


def test_the_options_count_what_the_groups_and_restrictions_leave() -> None:
    """The most restricted player's, among those who take part."""
    assert _event(6).fewest_options() == 5
    assert _event(10, _names(1, 5), _names(6, 10)).fewest_options() == 5
    assert _event(6, ["P1", "P2"], ["P1", "P3"]).fewest_options() == 3, "in two groups"
    # P1 and P2 are already in the group: the restriction takes nobody else away.
    both = _event(6, ["P1", "P2", "P3"], restrictions=[["P1", "P2"], ["P1", "P6"]])
    assert both.fewest_options() == 2
    assert EventData(id="x", name="x").fewest_options() == 0

    absent = _event(6, ["P1", "P2", "P3"])
    absent.participants[2] = Person("P3", "p3@example.com", active=False)
    assert absent.fewest_options() == 3, "P1 may draw P4, P5 and P6"


@pytest.mark.parametrize("players", range(4, 11))
def test_a_group_fits_up_to_half_of_the_players(players: int) -> None:
    """One more and nobody from outside is left to go between two members."""
    half = players // 2

    fits, too_big = _event(players, _names(1, half)), _event(players, _names(1, half + 1))

    assert fits.oversized_group() is None
    assert too_big.oversized_group() is too_big.groups[0]


def test_only_the_members_who_take_part_make_a_group_too_big() -> None:
    """Somebody who sits this draw out stays in the group and takes no place in it."""
    event = _event(6, _names(1, 4))
    assert event.oversized_group() is not None

    event.participants[0] = Person("P1", "p1@example.com", active=False)
    assert event.oversized_group() is not None, "3 of 5"
    event.participants[1] = Person("P2", "p2@example.com", active=False)

    assert event.oversized_group() is None, "2 of 4"
    assert event.playing_members(event.groups[0]) == ["P3", "P4"]
    assert event.groups[0].members == _names(1, 4)


# -- settings file -----------------------------------------------------------


def test_the_groups_survive_a_round_trip() -> None:
    """What is saved is what is read back, the restrictions untouched."""
    event = _event(8, _names(1, 4), ["P1", "P8"], restrictions=[["P5", "P6"]])

    config = Config(_save(event), app_paths().env_file)

    assert config.event.groups == event.groups
    assert config.restrictions == [["P5", "P6"]]


def test_an_event_without_groups_does_not_write_the_key() -> None:
    """Version 1.3.0 refuses an event key it does not know, so it appears only when used."""
    path = _save(_event(4))
    assert "groups" not in yaml.safe_load(path.read_text(encoding="utf-8"))["events"][0]

    _save(_event(4, ["P1", "P2"]))

    written = yaml.safe_load(path.read_text(encoding="utf-8"))["events"][0]
    assert written["groups"] == [{"name": "Familia 1", "members": ["P1", "P2"]}]


PEOPLE_YAML = """
participants:
  - {name: "P1", email: "p1@example.com"}
  - {name: "P2", email: "p2@example.com"}
  - {name: "P3", email: "p3@example.com"}
"""


def _load(tmp_path: Path, text: str) -> Config:
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8")
    return Config(path, tmp_path / ".env")


def test_the_layout_of_a_single_event_takes_groups_too(tmp_path: Path) -> None:
    """Participants at the top level, with no list of events."""
    config = _load(tmp_path, PEOPLE_YAML + "groups:\n  - {name: 'Gil', members: [P1, P2]}\n")

    assert config.event.groups == [Group("Gil", ["P1", "P2"])]


@pytest.mark.parametrize(
    ("groups", "reason"),
    [
        ("Gil", "'groups' must be a list"),
        ("[Gil]", "Group #1 must be a section"),
        ("[{name: Gil, members: [P1, P2], colour: red}]", "Unknown key.*group #1: colour"),
        ("[{members: [P1, P2]}]", "Group #1 has no 'name'"),
        ("[{name: ' ', members: [P1, P2]}]", "Group #1 has no 'name'"),
        (
            "[{name: Gil, members: [P1, P2]}, {name: gil, members: [P2, P3]}]",
            "Duplicate group name: 'gil'",
        ),
        ("[{name: Gil}]", "'Gil': 'members' must list two or more"),
        ("[{name: Gil, members: P1}]", "'Gil': 'members' must list two or more"),
        ("[{name: Gil, members: [P1]}]", "'Gil': 'members' must list two or more"),
        ("[{name: Gil, members: [P1, P9]}]", "'Gil' names 'P9', who is not a participant"),
        ("[{name: Gil, members: [P1, P1]}]", "'Gil' names 'P1' twice"),
    ],
)
def test_a_malformed_group_is_refused_at_load(tmp_path: Path, groups: str, reason: str) -> None:
    """With the reason, like any other mistake in the file."""
    with pytest.raises(ConfigError, match=reason):
        _load(tmp_path, f"{PEOPLE_YAML}groups: {groups}\n")


def test_the_example_settings_show_a_group_and_can_be_drawn() -> None:
    """The documented file loads, group included, and none of its events is impossible."""
    example = Path(__file__).parents[1] / "config" / "settings.example.yaml"

    config = Config(example, app_paths().env_file)

    assert any(event.groups for event in config.events)
    for event in config.events:
        draw = _by_name(InvisibleFriendApp(example, event=event.id).generate_assignments())
        assert set(draw) == {person.name for person in event.players}


# -- the draw ----------------------------------------------------------------


@pytest.mark.parametrize(
    "event",
    [
        _event(10, _names(1, 5)),
        _event(9, _names(1, 3), _names(4, 6), _names(7, 9)),
        _event(8, _names(1, 4), _names(5, 8)),
        _event(9, ["P1", "P2", "P3"], ["P1", "P4", "P5"], restrictions=[["P6", "P7"]]),
    ],
    ids=["one of 5", "three of 3", "two of 4", "somebody in two groups"],
)
def test_no_draw_pairs_two_members_of_a_group(event: EventData) -> None:
    """In either direction, over many draws, always in a single cycle."""
    app = InvisibleFriendApp(_save(event))

    for _ in range(REPETITIONS):
        draw = _by_name(app.generate_assignments())

        _assert_apart(draw, event.groups)
        for first, second in event.restrictions:
            assert draw[first] != second
            assert draw[second] != first
        person, seen = "P1", set()
        while person not in seen:
            seen.add(person)
            person = draw[person]
        assert len(seen) == len(event.participants)


def test_the_command_line_respects_the_groups(tmp_path: Path) -> None:
    """`python main.py`, from the settings file to the saved draw."""
    event = _event(6, _names(1, 3))
    settings, output = _save(event), tmp_path / "draw.json"

    for _ in range(REPETITIONS):
        assert main(["--config", str(settings), "--output", str(output)]) == 0
        _assert_apart(json.loads(output.read_text(encoding="utf-8"))["assignments"], event.groups)


def test_a_group_never_gives_way_to_the_earlier_draws() -> None:
    """Two families of 3: the last draw cannot be avoided, and what gives way is that rule."""
    event = _event(6, _names(1, 3), _names(4, 6))
    settings = _save(event)
    last = dict(
        zip(["P1", "P4", "P2", "P5", "P3", "P6"], ["P4", "P2", "P5", "P3", "P6", "P1"], strict=True)
    )
    DrawHistory(app_paths().event_history_dir("navidad"), lambda: datetime(2026, 12, 1)).archive(
        last, language="es"
    )
    app = InvisibleFriendApp(settings, clock=lambda: datetime(2027, 12, 1))

    for _ in range(REPETITIONS):
        draw = _by_name(app.generate_assignments())

        _assert_apart(draw, event.groups)
        assert overlap(draw, [last]) is not Overlap.NONE


def test_the_command_line_names_the_group_that_is_too_big(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Before drawing anything, instead of a bare 'no draw exists'."""
    settings = _save(_event(6, _names(1, 4)))

    with pytest.raises(
        ImpossibleDrawError, match="4 of the 6 .* 'Familia 1'.*half of them \\(3\\)"
    ):
        InvisibleFriendApp(settings).generate_assignments()
    with caplog.at_level(logging.INFO, logger=PACKAGE_LOGGER):
        assert main(["--config", str(settings)]) == 1

    assert "Familia 1" in caplog.text
    assert not app_paths().draw_file("navidad").exists()


# -- how far back a draw looks -----------------------------------------------


@pytest.mark.parametrize(
    ("event", "draws"),
    [
        (_event(10), 2),
        (_event(10, _names(1, 5), _names(6, 10)), 1),
        (_event(13, _names(1, 5), _names(6, 10), _names(11, 13)), 2),
        (_event(4, ["P1", "P2"], ["P3", "P4"]), 1),
    ],
    ids=["no groups", "5+5", "5+5+3", "2+2"],
)
def test_the_look_back_depends_on_the_options_left(event: EventData, draws: int) -> None:
    """Not on how many people play."""
    assert draws_to_avoid(event.fewest_options()) == draws


def test_two_families_of_five_leave_room_for_the_rule() -> None:
    """Looking two draws back left no possible draw: the rule gave way every single time."""
    event = _event(10, _names(1, 5), _names(6, 10))
    settings = _save(event)
    earlier = []
    for year in (2024, 2025, 2026):
        app = InvisibleFriendApp(settings, clock=lambda year=year: datetime(year, 12, 1))
        earlier.append(_by_name(app.generate_assignments()))
        app.history.archive(earlier[-1], language="es")
    app = InvisibleFriendApp(settings, clock=lambda: datetime(2027, 12, 1))

    for _ in range(REPETITIONS):
        draw = _by_name(app.generate_assignments())

        assert app.overlap is Overlap.NONE
        assert overlap(draw, earlier[-1:]) is Overlap.NONE
        _assert_apart(draw, event.groups)


# -- the window's logic ------------------------------------------------------


@pytest.fixture
def controller() -> GuiController:
    """Six fictional people, no groups yet."""
    _save(_event(6))
    return GuiController(app_paths())


def _saved_groups() -> list[Group]:
    return Config(app_paths().settings_file, app_paths().env_file).event.groups


def _refused(action: Callable[[], object]) -> InputError:
    with pytest.raises(InputError) as excinfo:
        action()
    return excinfo.value


def test_a_group_is_created_edited_and_removed(controller: GuiController) -> None:
    """Each change saved at once; the members listed as the participants are."""
    controller.add_group("  Familia   Gil ", ["P3", "P1"])
    assert _saved_groups() == [Group("Familia Gil", ["P1", "P3"])]

    controller.add_group("Primos", ["P1", "P4"])
    controller.update_group("Familia Gil", "Gil", ["P1", "P2", "P3"])
    assert _saved_groups() == [Group("Gil", ["P1", "P2", "P3"]), Group("Primos", ["P1", "P4"])]

    controller.remove_group("Gil")
    assert _saved_groups() == [Group("Primos", ["P1", "P4"])]


def test_a_mistake_in_a_group_is_explained(controller: GuiController) -> None:
    """And nothing changes."""
    controller.add_group("Gil", ["P1", "P2"])
    controller.add_group("Primos", ["P3", "P4"])
    before = _saved_groups()

    assert _refused(lambda: controller.add_group("  ", ["P1", "P2"])).key == "groups.name_required"
    assert _refused(lambda: controller.add_group("GIL", ["P5", "P6"])).key == "groups.name_taken"
    assert _refused(lambda: controller.add_group("Sol", ["P1"])).key == "groups.members_required"
    assert (
        _refused(lambda: controller.add_group("Sol", ["P1", "P1"])).key == "groups.members_required"
    )
    assert (
        _refused(lambda: controller.add_group("Sol", ["P1", "P9"])).key == "errors.unknown_person"
    )
    assert (
        _refused(lambda: controller.update_group("Gil", "primos", ["P1", "P2"])).key
        == "groups.name_taken"
    )
    assert _refused(lambda: controller.remove_group("Sol")).key == "groups.unknown"

    assert controller.data.event.groups == before
    controller.update_group("Gil", "GIL", ["P1", "P2"])  # its own name is not taken


def test_renaming_or_removing_somebody_updates_their_groups(controller: GuiController) -> None:
    """A group left with one person forbids nothing: it goes too."""
    controller.add_group("Gil", ["P1", "P2", "P3"])
    controller.add_group("Primos", ["P1", "P4"])

    controller.update_person("P1", "Ana", "p1@example.com")
    assert [g.members for g in _saved_groups()] == [["Ana", "P2", "P3"], ["Ana", "P4"]]

    controller.remove_person("Ana")
    assert _saved_groups() == [Group("Gil", ["P2", "P3"])]


def test_sitting_a_draw_out_keeps_the_place_in_the_group(controller: GuiController) -> None:
    """For the next one."""
    controller.add_group("Gil", ["P1", "P2"])

    controller.set_active("P1", False)

    assert _saved_groups() == [Group("Gil", ["P1", "P2"])]


def test_a_copied_event_has_its_own_copy_of_the_groups(controller: GuiController) -> None:
    """Editing the new edition leaves the old one as it was."""
    controller.add_group("Gil", ["P1", "P2"])
    original = controller.data.event

    copy = controller.create_event("Navidad 2027", copy_from=original.id)
    assert copy.groups == original.groups
    controller.update_person("P1", "Ana", "p1@example.com")

    assert copy.groups == [Group("Gil", ["Ana", "P2"])]
    assert original.groups == [Group("Gil", ["P1", "P2"])]
    assert controller.create_event("Amigos").groups == []


def test_the_window_draws_with_the_groups(controller: GuiController) -> None:
    """The test draw follows the same rules as the command line."""
    controller.add_group("Gil", ["P1", "P2", "P3"])

    for _ in range(REPETITIONS):
        _assert_apart(controller.run_test_draw(), controller.data.event.groups)


@pytest.mark.parametrize(
    "edit",
    [
        lambda c: c.add_group("Primos", ["P4", "P5"]),
        lambda c: c.update_group("Gil", "Gil", ["P1", "P3"]),
        lambda c: c.remove_group("Gil"),
    ],
    ids=["add", "update", "remove"],
)
def test_changing_the_groups_discards_the_test_draw(
    controller: GuiController, edit: Callable[[GuiController], object]
) -> None:
    """It was made with other rules."""
    controller.add_group("Gil", ["P1", "P2"])
    controller.run_test_draw()
    assert controller.test_draw is not None

    edit(controller)

    assert controller.test_draw is None


def test_a_group_that_is_too_big_is_named_before_drawing(controller: GuiController) -> None:
    """In the test draw, in the steps and their tabs, and with no email possible."""
    controller.save_sender("sender@gmail.com", "app-password")
    controller.add_group("Gil", ["P1", "P2", "P3"])
    assert controller.group_problem() is None
    assert controller.ready_to_email()

    controller.set_active("P6", False)

    values = {"name": "Gil", "members": 3, "players": 5, "most": 2}
    problem = controller.group_problem()
    assert problem is not None
    assert (problem.key, problem.values) == ("groups.too_big", values)
    step = controller.checklist()[0]
    assert (step.id, step.state, step.key, step.values) == (
        "people",
        "missing",
        "groups.too_big",
        values,
    )
    tab = controller.tab_states()["people"]
    assert (tab.state, tab.key) == ("missing", "gui.tab_people_group")
    assert not controller.ready_to_email()
    assert _refused(controller.run_test_draw).key == "groups.too_big"
    with patch("smtplib.SMTP_SSL") as smtp:
        assert _refused(controller.send).key == "groups.too_big"
    smtp.assert_not_called()
    assert controller.history_records() == []


def test_groups_that_are_impossible_together_are_said_to_be(controller: GuiController) -> None:
    """None is too big on its own, but P1 is left with nobody to give to."""
    controller.add_group("A", ["P1", "P2", "P3"])
    controller.add_group("B", ["P1", "P4", "P5"])
    controller.add_restriction("P1", "P6")

    assert controller.group_problem() is None
    assert _refused(controller.run_test_draw).key == "groups.draw_impossible"


def test_the_steps_count_the_groups(controller: GuiController) -> None:
    """Only when there are any: without them the text is the one it always was."""
    assert controller.checklist()[0].key == "gui.step_people_done"

    controller.add_group("Gil", ["P1", "P2"])

    step = controller.checklist()[0]
    assert (step.key, step.values["groups"]) == ("groups.step_people_done", 1)
    controller.update_person("P1", "P1", "p2@example.com")
    assert controller.checklist()[0].key == "groups.step_people_shared"


def test_the_guessable_warning_counts_the_options(controller: GuiController) -> None:
    """Two families of 4 are 8 people with 4 options each: two possible draws are left."""
    for name in ("P7", "P8", "P9"):
        controller.add_person(name, f"{name.lower()}@example.com")
    controller.set_active("P9", False)
    controller.history.archive(
        dict(zip(_names(1, 8), [*_names(2, 8), "P1"], strict=True)), language="es"
    )
    assert controller.past_draws_note() == ("gui.past_draws_count", {"count": 1})

    controller.add_group("A", _names(1, 4))
    controller.add_group("B", _names(5, 8))

    assert controller.data.event.fewest_options() == GUESSABLE_OPTIONS
    assert controller.past_draws_note() == ("groups.past_draws_few", {"count": 1})
    controller.set_active("P9", True)
    assert controller.past_draws_note() == ("gui.past_draws_count", {"count": 1})


# -- the window --------------------------------------------------------------


@pytest.fixture
def app(root: tk.Tk, monkeypatch: pytest.MonkeyPatch, controller: GuiController) -> SantaApp:
    """The People step on six people, with dialogs kept off screen."""
    monkeypatch.setattr(ThemedDialog, "present", lambda self: None)
    controller.mark_tutorial_done()
    window = SantaApp(root, controller)
    window.show("people")
    return window


@pytest.fixture
def messages(app: SantaApp, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the window would say in a message."""
    shown: list[str] = []
    monkeypatch.setattr(app, "message", lambda text, error=True: shown.append(text))
    return shown


def _texts(widget: tk.Misc) -> list[str]:
    """Every text on screen inside a widget."""
    found = [str(widget.cget("text"))] if isinstance(widget, tk.Label) else []
    for child in widget.winfo_children():
        found += _texts(child)
    return found


def _rules(app: SantaApp) -> list[str]:
    """What the list of groups and pairs says, without its buttons."""
    return [text for text in _texts(app.people.area.inner) if text != app.t("gui.edit_person")]


def _status(app: SantaApp) -> str:
    assert app.status is not None
    return str(app.status.cget("text"))


def test_the_group_window_creates_a_group(app: SantaApp) -> None:
    """Name it, tick who is in it, Save."""
    dialog = app.people.add_group()
    assert dialog is not None
    dialog.name.set("Familia Gil")
    for index in (0, 2, 3, 3):  # the last one ticked and unticked
        dialog.toggle(index)
    assert dialog.count.cget("text") == app.t("gui.chosen", chosen=2, count=6)

    dialog.submit()

    assert not dialog.winfo_exists()
    assert app.controller.data.event.groups == [Group("Familia Gil", ["P1", "P3"])]
    assert _rules(app) == ["Familia Gil", "P1, P3"]
    assert "Familia Gil" in _texts(app.people.list), "beside each of its people too"
    assert _status(app) == app.t("gui.saved")


def test_the_group_window_explains_a_mistake_and_stays_open(app: SantaApp) -> None:
    """The reason is inside the window, which waits for a fix."""
    dialog = app.people.add_group()
    assert dialog is not None
    dialog.name.set("Familia Gil")

    dialog.submit()

    assert dialog.winfo_exists()
    assert dialog.error.cget("text") == app.t("groups.members_required")
    assert app.controller.data.event.groups == []


def test_a_group_is_edited_from_the_list(app: SantaApp) -> None:
    """The window opens with the group as it is."""
    app.controller.add_group("Gil", ["P1", "P2"])
    app.refresh()
    assert list(app.people.group_buttons) == ["Gil"]

    dialog = app.people.edit_group("Gil")

    assert (dialog.name.get(), dialog.members()) == ("Gil", ["P1", "P2"])
    dialog.name.set("Familia Gil")
    dialog.toggle(4)
    dialog.submit()
    assert app.controller.data.event.groups == [Group("Familia Gil", ["P1", "P2", "P5"])]


def test_groups_and_pairs_share_the_list_without_mixing(app: SantaApp) -> None:
    """Each says what it is and has its own button: a pair goes at once, a group after asking."""
    app.controller.add_restriction("P1", "P2")
    app.controller.add_restriction("P3", "P4")
    app.controller.add_group("Gil", ["P5", "P6"])
    app.refresh()
    pairs = [app.t("gui.pair", first=a, second=b) for a, b in (("P1", "P2"), ("P3", "P4"))]
    kind = app.t("gui.pair_kind")
    assert _rules(app) == ["Gil", "P5, P6", pairs[0], kind, pairs[1], kind]

    app.people.remove_restriction("P1", "P2")
    assert app.controller.data.restrictions == [["P3", "P4"]]
    assert list(app.people.pair_buttons) == [("P3", "P4")]

    question = app.people.remove_group("Gil")
    assert len(app.controller.data.event.groups) == 1, "not before the answer"
    question.confirm()

    assert app.controller.data.event.groups == []
    assert app.controller.data.restrictions == [["P3", "P4"]]


def test_a_group_that_is_too_big_is_said_on_saving_it(app: SantaApp, messages: list[str]) -> None:
    """Beside the groups for as long as it lasts, and again instead of asking to send."""
    app.controller.save_sender("sender@gmail.com", "app-password")
    dialog = app.people.add_group()
    assert dialog is not None
    dialog.name.set("Gil")
    for index in range(4):
        dialog.toggle(index)

    dialog.submit()

    reason = app.t("groups.too_big", name="Gil", members=4, players=6, most=3)
    assert app.people.problem.cget("text") == reason
    assert app.people.problem.winfo_manager() == "pack"
    assert app.header.tabs["people"].state_text == app.t("gui.tab_people_group")
    app.show("gift")
    app.show("people")
    assert app.people.problem.cget("text") == reason, "still there on coming back"
    assert app.draw.ask_send() is None
    assert messages == [reason]

    app.people.remove_group("Gil").confirm()
    assert app.people.problem.winfo_manager() == "", "gone with the group"


def test_a_group_needs_people_first(root: tk.Tk, app: SantaApp, messages: list[str]) -> None:
    """With nobody to tick there is no window to open."""
    app.controller.create_event("Reyes")
    app.refresh()

    assert app.people.add_group() is None
    assert messages == [app.t("errors.not_enough_people")]
