"""Tests for SecretSantaService.

The service shuffles at random, so these tests pin **invariants** over many
runs, never one concrete expected mapping.
"""

import itertools
import logging
import random

import pytest

from invisible_friend.exceptions import AssignmentError, ImpossibleDrawError
from invisible_friend.models import Person
from invisible_friend.services import secret_santa
from invisible_friend.services.secret_santa import (
    GUESSABLE_OPTIONS,
    Overlap,
    SecretSantaService,
    draws_to_avoid,
    overlap,
)
from invisible_friend.utils.logger import PACKAGE_LOGGER
from invisible_friend.validators import PairValidator

REPETITIONS = 25


def test_the_draw_uses_a_system_random_source() -> None:
    """The draw is a secret, so it is not drawn from the Mersenne Twister."""
    assert isinstance(secret_santa._rng, random.SystemRandom)


def test_no_receiver_is_logged_at_info_level(
    service: SecretSantaService,
    participants: list[Person],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A normal run must not record who was drawn for whom.

    The log file outlives the run, so INFO is the level that decides whether
    the whole draw ends up on disk.
    """
    with caplog.at_level(logging.INFO, logger=PACKAGE_LOGGER):
        assignments = service.generate_assignments(participants)
        service.print_assignments(assignments)

    logged = "\n".join(record.getMessage() for record in caplog.records)
    for person in participants:
        assert person.name not in logged, f"{person.name} reached the log at INFO level"


def test_the_assignment_detail_is_logged_at_debug_level(
    service: SecretSantaService,
    participants: list[Person],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Under --debug the detail is still there, so a draw can be reviewed."""
    with caplog.at_level(logging.DEBUG, logger=PACKAGE_LOGGER):
        assignments = service.generate_assignments(participants)
        service.print_assignments(assignments)

    logged = "\n".join(record.getMessage() for record in caplog.records)
    for giver, receiver in assignments.items():
        assert f"{giver.name} -> {receiver.name}" in logged


def test_everyone_gives_and_receives_exactly_once(
    service: SecretSantaService, participants: list[Person]
) -> None:
    """n participants produce n edges, with no repeated giver or receiver."""
    for _ in range(REPETITIONS):
        assignments = service.generate_assignments(participants)

        assert len(assignments) == len(participants)
        assert set(assignments.keys()) == set(participants)
        assert sorted(p.name for p in assignments.values()) == sorted(p.name for p in participants)


def test_nobody_is_assigned_to_themselves(
    service: SecretSantaService, participants: list[Person]
) -> None:
    """There are no fixed points in the permutation."""
    for _ in range(REPETITIONS):
        assignments = service.generate_assignments(participants)

        for giver, receiver in assignments.items():
            assert giver != receiver


def test_no_assignment_violates_the_restrictions(
    service: SecretSantaService, validator: PairValidator, participants: list[Person]
) -> None:
    """No generated edge is a forbidden pair."""
    for _ in range(REPETITIONS):
        assignments = service.generate_assignments(participants)

        for giver, receiver in assignments.items():
            assert validator.is_valid_pair(giver, receiver)


def test_the_result_is_a_single_cycle(
    service: SecretSantaService, participants: list[Person]
) -> None:
    """Following n hops from anyone returns to the start having seen everyone.

    This rules out the permutation splitting into sub-cycles (e.g. two pairs
    gifting each other and ignoring the rest).
    """
    for _ in range(REPETITIONS):
        assignments = service.generate_assignments(participants)

        start = participants[0]
        visited = []
        current = start
        for _hop in range(len(participants)):
            current = assignments[current]
            visited.append(current)

        assert current == start, "the walk does not return to the starting point"
        assert len(set(visited)) == len(participants), "there are sub-cycles"


def test_fewer_than_two_participants_raises_assignment_error(
    service: SecretSantaService,
) -> None:
    """With a single person there is no possible secret friend."""
    with pytest.raises(AssignmentError, match="[Aa]t least 2"):
        service.generate_assignments([Person("Alice", "alice@example.com")])


def test_empty_list_raises_assignment_error(service: SecretSantaService) -> None:
    """With no participants there is nothing to assign either."""
    with pytest.raises(AssignmentError):
        service.generate_assignments([])


def test_unsatisfiable_restrictions_raise_assignment_error() -> None:
    """If the restrictions make the problem impossible, it fails instead of hanging."""
    two = [Person("Alice", "alice@example.com"), Person("Bob", "bob@example.com")]
    validator = PairValidator([["Alice", "Bob"]])
    service = SecretSantaService(validator, max_attempts=20)

    with pytest.raises(ImpossibleDrawError):
        service.generate_assignments(two)


def test_get_formatted_assignments_returns_names(
    service: SecretSantaService, participants: list[Person]
) -> None:
    """The formatted version maps name → name, ready for JSON and email."""
    assignments = service.generate_assignments(participants)

    formatted = service.get_formatted_assignments(assignments)

    assert set(formatted) == {p.name for p in participants}
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in formatted.items())


def test_print_assignments_shows_every_pair(
    service: SecretSantaService,
    participants: list[Person],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The console output includes one line per participant."""
    assignments = service.generate_assignments(participants)

    service.print_assignments(assignments)

    output = capsys.readouterr().out
    for person in participants:
        assert person.name in output


def test_the_draw_comes_back_in_the_participants_order(
    service: SecretSantaService, participants: list[Person]
) -> None:
    """Never in cycle order, where each giver's receiver is just the next giver.

    The delivery log writes "Email sent to X" giver by giver; in cycle order those
    lines alone would give the whole draw away, even under --hide-draw.
    """
    for _ in range(REPETITIONS):
        assignments = service.generate_assignments(participants)

        assert list(assignments) == participants


def _people(count: int) -> list[Person]:
    return [Person(f"P{i}", f"p{i}@example.com") for i in range(count)]


def _all_pairs(ids: range) -> list[list[str]]:
    """Everybody in `ids` excludes everybody else in it, like brothers and sisters."""
    return [[f"P{a}", f"P{b}"] for a, b in itertools.combinations(ids, 2)]


@pytest.mark.parametrize(
    ("count", "restrictions"),
    [
        (8, _all_pairs(range(4)) + [[f"P{i}", f"P{i + 4}"] for i in range(4)]),
        (20, _all_pairs(range(10))),
        (20, _all_pairs(range(10)) + _all_pairs(range(10, 20))),
    ],
    ids=["4 siblings and their partners", "10 siblings among 20", "two families of 10"],
)
def test_a_possible_draw_is_always_found(count: int, restrictions: list[list[str]]) -> None:
    """Shuffling almost never hits these, and they used to be reported as impossible."""
    validator = PairValidator(restrictions)
    service = SecretSantaService(validator)
    people = _people(count)

    for _ in range(REPETITIONS):
        assignments = service.generate_assignments(people)

        assert list(assignments) == people
        assert sorted(p.name for p in assignments.values()) == sorted(p.name for p in people)
        assert all(validator.is_valid_pair(a, b) for a, b in assignments.items())


def test_too_many_siblings_are_proven_impossible() -> None:
    """9 of 16 exclude each other: two of them would always end up together."""
    service = SecretSantaService(PairValidator(_all_pairs(range(9))))

    with pytest.raises(ImpossibleDrawError):
        service.generate_assignments(_people(16))


def test_the_search_agrees_with_trying_every_order() -> None:
    """On small random cases: it finds a draw exactly when there is one."""
    rng = random.Random(2026)  # noqa: S311 - reproducible test cases
    for _ in range(150):
        people = _people(rng.randint(2, 6))
        restrictions = [
            [a.name, b.name] for a, b in itertools.combinations(people, 2) if rng.random() < 0.5
        ]
        validator = PairValidator(restrictions)
        possible = any(
            validator.validate_cycle([people[0], *rest])
            for rest in itertools.permutations(people[1:])
        )
        service = SecretSantaService(validator, max_attempts=0)  # straight to the search

        try:
            assignments = service.generate_assignments(people)
        except ImpossibleDrawError:
            assert not possible, restrictions
        else:
            assert possible, restrictions
            assert all(validator.is_valid_pair(a, b) for a, b in assignments.items())


def test_giving_up_is_not_called_impossible(monkeypatch: pytest.MonkeyPatch) -> None:
    """When the search runs out of patience it does not claim there is no draw."""
    monkeypatch.setattr(secret_santa, "SEARCH_LIMIT", 0)
    service = SecretSantaService(PairValidator([["P0", "P1"]]), max_attempts=0)

    with pytest.raises(AssignmentError) as excinfo:
        service.generate_assignments(_people(5))

    assert not isinstance(excinfo.value, ImpossibleDrawError)


def test_the_search_logs_nobody(caplog: pytest.LogCaptureFixture) -> None:
    """Not even the order in which people were tried."""
    service = SecretSantaService(PairValidator([["P0", "P1"]]), max_attempts=0)

    with caplog.at_level(logging.DEBUG, logger=PACKAGE_LOGGER):
        service.generate_assignments(_people(6))

    assert not any(f"P{i}" in record.getMessage() for record in caplog.records for i in range(6))


def _cycle(*ids: int) -> dict[str, str]:
    """An earlier draw in which each person gave to the next one."""
    return {f"P{a}": f"P{b}" for a, b in zip(ids, (*ids[1:], ids[0]), strict=True)}


def _names(service: SecretSantaService, count: int, previous: list[dict[str, str]]) -> dict:
    return service.get_formatted_assignments(service.generate_assignments(_people(count), previous))


@pytest.mark.parametrize(
    ("players", "draws"), [(2, 1), (5, 1), (8, 1), (9, 2), (12, 2), (13, 3), (17, 4)]
)
def test_more_players_look_further_back(players: int, draws: int) -> None:
    """Each draw takes two options from everybody: together, no more than half of them."""
    assert draws_to_avoid(players - 1) == draws
    if players >= 5:
        assert 2 * draws <= (players - 1) / 2


@pytest.mark.parametrize("max_attempts", [100, 0], ids=["shuffling", "searching"])
def test_earlier_pairs_do_not_meet_again(max_attempts: int) -> None:
    """Neither the same way nor the other way round."""
    service = SecretSantaService(PairValidator([["P0", "P2"]]), max_attempts)
    previous = [_cycle(*range(9)), _cycle(0, 3, 6, 1, 4, 7, 2, 5, 8)]

    for _ in range(REPETITIONS):
        draw = _names(service, 9, previous)

        assert overlap(draw, previous) is Overlap.NONE
        assert draw["P0"] != "P2"
        assert draw["P2"] != "P0"


def test_four_people_can_only_swap_places() -> None:
    """No draw avoids every pair, so the receiver gives to their giver: never a repeat."""
    service = SecretSantaService(PairValidator([]))
    previous = [_cycle(0, 1, 2, 3)]

    for _ in range(REPETITIONS):
        assert overlap(_names(service, 4, previous), previous) is Overlap.SWAPPED


def test_the_restrictions_never_give_way() -> None:
    """With them only two draws exist, both already made: one repeats, no restriction breaks."""
    service = SecretSantaService(PairValidator([["P0", "P2"], ["P1", "P3"]]))
    previous = [_cycle(0, 1, 2, 3), _cycle(3, 2, 1, 0)]

    for _ in range(REPETITIONS):
        draw = _names(service, 4, previous)

        assert overlap(draw, previous) is Overlap.REPEATED
        assert draw["P0"] != "P2"
        assert draw["P1"] != "P3"


def test_the_most_important_draw_is_given_up_last() -> None:
    """Six people cannot avoid three draws: the first of the list is still avoided."""
    service = SecretSantaService(PairValidator([]))
    first = _cycle(0, 1, 2, 3, 4, 5)
    previous = [first, _cycle(0, 1, 2, 3, 5, 4), _cycle(0, 1, 2, 4, 3, 5)]

    for _ in range(REPETITIONS):
        draw = _names(service, 6, previous)

        assert overlap(draw, [first]) is Overlap.NONE
        assert overlap(draw, previous) is not Overlap.NONE


def test_an_impossible_draw_is_still_impossible_with_earlier_ones() -> None:
    """Giving up the earlier draws does not hide that the restrictions are to blame."""
    service = SecretSantaService(PairValidator([["P0", "P1"]]))

    with pytest.raises(ImpossibleDrawError):
        service.generate_assignments(_people(2), [_cycle(0, 1)])


def test_people_who_left_do_not_matter() -> None:
    """An earlier draw may name people who no longer take part."""
    service = SecretSantaService(PairValidator([]))

    draw = _names(service, 5, [{"P0": "Zoe", "Zoe": "P1", "P1": "P0"}])

    assert draw["P0"] != "P1"
    assert draw["P1"] != "P0"


def test_the_search_agrees_with_trying_every_order_one_way() -> None:
    """The same, when some pairs are forbidden in one direction only."""
    rng = random.Random(2027)  # noqa: S311 - reproducible test cases
    for _ in range(150):
        people = _people(rng.randint(2, 6))
        one_way = {
            (a.name, b.name) for a, b in itertools.permutations(people, 2) if rng.random() < 0.45
        }
        validator = PairValidator([])
        validator.one_way = one_way
        possible = any(
            validator.validate_cycle([people[0], *rest])
            for rest in itertools.permutations(people[1:])
        )
        service = SecretSantaService(validator, max_attempts=0)

        try:
            assignments = service.generate_assignments(people)
        except ImpossibleDrawError:
            assert not possible, one_way
        else:
            assert possible, one_way
            assert all(validator.is_valid_pair(a, b) for a, b in assignments.items())


@pytest.mark.parametrize("players", range(3, 8))
def test_a_small_group_can_guess_the_next_draw(players: int) -> None:
    """GUESSABLE_OPTIONS is where avoiding the last draw leaves two possible ones or fewer."""
    previous = _cycle(*range(players))
    levels: dict[Overlap, int] = dict.fromkeys(Overlap, 0)
    for rest in itertools.permutations(range(1, players)):
        levels[overlap(_cycle(0, *rest), [previous])] += 1

    possible = levels[Overlap.NONE] or levels[Overlap.SWAPPED]

    assert (possible <= 2) == (players - 1 <= GUESSABLE_OPTIONS)
