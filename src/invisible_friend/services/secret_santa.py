"""Core service that generates the Secret Santa assignments."""

import random
from collections.abc import Iterator, Mapping, Sequence
from enum import Enum

from invisible_friend.exceptions import AssignmentError, ImpossibleDrawError
from invisible_friend.models import Person
from invisible_friend.utils.logger import get_logger
from invisible_friend.validators import PairValidator

logger = get_logger(__name__)

# The draw is the secret this app exists to protect, so it is not drawn from the
# default Mersenne Twister, whose state is reconstructible from its output.
_rng = random.SystemRandom()

# Dead ends the systematic search may meet before giving up (about a second).
SEARCH_LIMIT = 50_000

# When somebody has this many people to choose from or fewer, avoiding the last draw
# leaves next to nothing (two possible draws at most among 5 players, or between two
# families of 4): whoever remembers it can work out the new one.
GUESSABLE_OPTIONS = 4


class Overlap(Enum):
    """How much a draw repeats the earlier ones it had to avoid."""

    NONE = "none"
    SWAPPED = "swapped"  # somebody gives to the person who gave to them
    REPEATED = "repeated"  # somebody gives to the same person again


def draws_to_avoid(options: int) -> int:
    """
    How many earlier draws a new one should not repeat.

    Each of them takes up to two people away from everybody (the one they gave
    to and the one who gave to them), so this is as many as fit in half of the
    `options`: how many people the most restricted player may be paired with
    (`EventData.fewest_options()`; everybody else when nothing is forbidden). That
    is 1 below 8 options, 2 from 8, 3 from 12... Avoiding more would leave so few
    that the draw could be guessed, or none at all.
    """
    return max(1, options // 4)


def overlap(draw: Mapping[str, str], previous: Sequence[Mapping[str, str]]) -> Overlap:
    """Compare a draw (giver name -> receiver name) with the earlier ones."""
    if any(old.get(giver) == receiver for old in previous for giver, receiver in draw.items()):
        return Overlap.REPEATED
    if any(old.get(receiver) == giver for old in previous for giver, receiver in draw.items()):
        return Overlap.SWAPPED
    return Overlap.NONE


class SecretSantaService:
    """Generates valid Secret Santa assignments."""

    def __init__(self, validator: PairValidator, max_attempts: int = 100) -> None:
        """
        Initialize the service.

        Args:
            validator: Pair validator
            max_attempts: Shuffles to try before searching systematically
        """
        self.validator = validator
        self.max_attempts = max_attempts

    def generate_assignments(
        self, participants: list[Person], previous: Sequence[Mapping[str, str]] = ()
    ) -> dict[Person, Person]:
        """
        Generate a valid cycle of assignments.

        Each person has exactly one secret friend and is the secret friend of exactly one.
        It forms a cycle: person[i] -> person[(i+1) % n].

        Shuffling finds one at once unless there are many restrictions; when it
        does not, a systematic search either finds one or proves there is none.

        The pairs of the `previous` draws are avoided both ways, like restrictions.
        Unlike them they give way when there is no other draw (always with four
        people or fewer): see `_stricter_rules`. `overlap()` tells whether they had to.

        Args:
            participants: List of participants
            previous: Earlier draws to avoid (giver name -> receiver name), the most
                important one first

        Returns:
            Dict {person: secret_friend}

        Raises:
            ImpossibleDrawError: If the restrictions leave no valid cycle
            AssignmentError: With fewer than two participants, or in the rare case
                where the search gives up without an answer
        """
        if len(participants) < 2:
            raise AssignmentError("At least 2 participants are required")

        logger.info(
            "Generating assignments for %s participants, avoiding %s earlier draw(s)",
            len(participants),
            len(previous),
        )

        ordered = self._draw_cycle(participants, previous)
        cycle = {person: ordered[(i + 1) % len(ordered)] for i, person in enumerate(ordered)}
        # Hand the draw back in the participants' own order, never in the
        # cycle's: in cycle order each giver's receiver is simply the next
        # giver, so anything that lists the givers in turn (the "Email sent
        # to X" log lines, a list on screen) would reveal the whole draw.
        return {person: cycle[person] for person in participants}

    def _draw_cycle(
        self, participants: list[Person], previous: Sequence[Mapping[str, str]]
    ) -> list[Person]:
        """A cycle that keeps the strictest rules any cycle can keep."""
        for validator in self._stricter_rules(previous):
            try:
                return self._find_cycle(participants, validator)
            except AssignmentError:
                logger.info("No draw avoids that much of the earlier ones: giving up a part")
        try:
            return self._find_cycle(participants, self.validator)
        except AssignmentError as e:
            logger.error("%s", e)
            raise

    def _find_cycle(self, participants: list[Person], validator: PairValidator) -> list[Person]:
        return self._shuffle_cycle(participants, validator) or self._search_cycle(
            participants, validator
        )

    def _stricter_rules(self, previous: Sequence[Mapping[str, str]]) -> Iterator[PairValidator]:
        """
        The rules to try before the restrictions alone, from the strictest one.

        First nobody meets anybody from the earlier draws again. Then people may
        swap places (the receiver gives to their giver), and only if that is not
        enough somebody may get the same person again. Each step gives up the
        draws at the end of `previous` first.
        """
        for strict in range(len(previous), 0, -1):
            yield self.validator.avoiding(previous[:strict], previous[strict:])
        for kept in range(len(previous), 0, -1):
            yield self.validator.avoiding((), previous[:kept])

    def _shuffle_cycle(
        self, participants: list[Person], validator: PairValidator
    ) -> list[Person] | None:
        """A valid cycle found by shuffling (every one is equally likely), or None."""
        for attempt in range(self.max_attempts):
            shuffled = participants.copy()
            _rng.shuffle(shuffled)
            if validator.validate_cycle(shuffled):
                logger.info("Assignments generated successfully on attempt %s", attempt + 1)
                return shuffled
        return None

    def _search_cycle(self, participants: list[Person], validator: PairValidator) -> list[Person]:
        """
        Build a valid cycle person by person, going back at each dead end.

        Everyone who could come next is tried in random order, so any valid cycle
        can come out. Sets of people are bitmasks (bit i = participants[i]).

        Raises:
            ImpossibleDrawError: If every possibility was discarded
            AssignmentError: If SEARCH_LIMIT is reached first
        """
        logger.info("Shuffling was not enough with these restrictions: searching")
        size = len(participants)
        # Whom each person may give to, and who may give to them: the same people
        # unless some pair is forbidden in one direction only.
        gives = [
            sum(
                1 << i
                for i, other in enumerate(participants)
                if validator.is_valid_pair(person, other)
            )
            for person in participants
        ]
        gets = [sum(1 << j for j in range(size) if gives[j] >> i & 1) for i in range(size)]
        groups = self._forbidden_groups([gives[i] | gets[i] for i in range(size)])
        # Start from the most restricted person: impossible draws show up sooner.
        start = min(range(size), key=lambda i: gives[i].bit_count() + gets[i].bit_count())
        path = [start]
        dead_ends: set[tuple[int, int]] = set()

        def members(group: int) -> list[int]:
            return [i for i in range(size) if group >> i & 1]

        def fits(current: int, left: int) -> bool:
            """Quick reasons why the path cannot be completed, before trying anybody."""
            # Whoever is left sits between a giver and a receiver: two different people.
            for i in members(left):
                givers = gets[i] & (left | 1 << current)
                receivers = gives[i] & (left | 1 << start)
                if not givers or not receivers:
                    return False
                if size > 2 and (givers | receivers).bit_count() < 2:
                    return False
            # People who all exclude each other need somebody else between every two.
            for group in groups:
                ends = (group >> current & 1) + (group >> start & 1)
                if (group & left).bit_count() > (left.bit_count() - ends + 1) // 2:
                    return False
            return True

        def extend(current: int, left: int) -> bool:
            """Complete the path from `current` through everybody in `left` to the start."""
            if not left:
                return bool(gives[current] >> start & 1)
            if (current, left) in dead_ends:
                return False
            if len(dead_ends) >= SEARCH_LIMIT:
                raise AssignmentError(
                    "Gave up looking for valid assignments: there are too many restrictions"
                )
            if fits(current, left):
                options = members(gives[current] & left)
                _rng.shuffle(options)
                for option in options:
                    path.append(option)
                    if extend(option, left & ~(1 << option)):
                        return True
                    path.pop()
            dead_ends.add((current, left))
            return False

        if not extend(start, (1 << size) - 1 & ~(1 << start)):
            raise ImpossibleDrawError("No valid assignments exist with these restrictions")
        logger.info("Assignments found by searching")
        return [participants[i] for i in path]

    @staticmethod
    def _forbidden_groups(allowed: list[int]) -> set[int]:
        """Sets of people who all exclude each other (siblings...), one grown from each person."""
        size = len(allowed)
        forbidden = [((1 << size) - 1) & ~allowed[i] & ~(1 << i) for i in range(size)]
        groups = set()
        for first in range(size):
            group, candidates = 1 << first, forbidden[first]
            while candidates:
                closest = max(
                    (i for i in range(size) if candidates >> i & 1),
                    key=lambda i: (forbidden[i] & candidates).bit_count(),
                )
                group |= 1 << closest
                candidates &= forbidden[closest]
            if group.bit_count() > 1:
                groups.add(group)
        return groups

    def get_formatted_assignments(self, assignments: dict[Person, Person]) -> dict[str, str]:
        """
        Convert assignments to a name -> name mapping.

        Args:
            assignments: Assignments dict

        Returns:
            Dict of names
        """
        return {giver.name: receiver.name for giver, receiver in assignments.items()}

    def print_assignments(self, assignments: dict[Person, Person]) -> None:
        """
        Print the assignments in a readable format.

        Args:
            assignments: Assignments dict
        """
        logger.info("=== SECRET SANTA ASSIGNMENTS ===")
        for giver, receiver in assignments.items():
            print(f"  {giver.name} (email: {giver.email}) -> {receiver.name}")
            # DEBUG on purpose: this is the draw itself, so it only reaches the
            # log file when the run is explicitly started with --debug.
            logger.debug("Assignment: %s -> %s", giver.name, receiver.name)
