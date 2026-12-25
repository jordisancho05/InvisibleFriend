"""Read people out of pasted text: "Ana ana@example.com", one or many per line.

The rule is the one a person would follow: find the @, go left up to the first
separator and that is the address; everything further left is the name. It only
reads: nothing is saved, and nothing pasted is ever logged.
"""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace

from invisible_friend.models import Person, is_valid_email

# What may stand between a name and an address, or around either of them: spaces,
# tabs, commas, semicolons and colons, plus what other programs add ("Ana"
# <ana@example.com>, table bars).
_SEPARATORS = r"\s,;:<>\"|"

# An address, right or wrong: the run of characters around an @. A gap beside its
# @ or before a ".com" is taken in too, so that "ana@ example.com" is reported
# whole instead of leaving "example.com" behind as somebody's name. It starts at the
# start of a word only (the lookbehind): trying every letter would take minutes on a
# huge text pasted by mistake.
_ADDRESS = re.compile(
    rf"(?<![^{_SEPARATORS}()@])[^{_SEPARATORS}()@]*+(?:@[^{_SEPARATORS}()@/]*+)++"
    rf"(?:(?<=@)\s++[^{_SEPARATORS}()@/]++(?!@)|\s++\.\w[^{_SEPARATORS}()@/]*+)*+"
)

# People on one line are separated by " / ". A slash inside a word is part of a
# name ("Ana/Luis"), except right after an address, which cannot contain one.
_SLASH_AFTER_ADDRESS = re.compile(r"(@[^\s/@]*+)/")
_BETWEEN_PEOPLE = re.compile(r"(?<!\S)/|/(?!\S)")

# Characters nobody sees that come along when copying from a chat or a web page:
# soft hyphen, zero-width space, direction marks, byte order mark.
_INVISIBLE = re.compile("[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060\u2066-\u2069\ufeff]")

# Copying a link brings it along: "Ana ana@example.com <mailto:ana@example.com>".
_MAILTO = re.compile(r"\bmailto:", re.IGNORECASE)

# "1. Ana", "2) Luis": the numbering of a list is not part of the name.
_NUMBERING = re.compile(r"\d+ ?[.)-] ?(?=[^\W\d])")
_BULLETS = " -–—•*·"


@dataclass(frozen=True)
class WrongLine:
    """Something pasted that is not a new person, and the catalogue text that says why."""

    text: str
    key: str
    values: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class PeopleList:
    """What a pasted text contains: people ready to be added, and what needs correcting."""

    people: list[Person]
    wrong: list[WrongLine]


def read_people(text: str, taken: Iterable[str] = ()) -> PeopleList:
    """
    Read the people in a pasted text.

    Args:
        text: One or several people per line, each one a name and an address
        taken: Names already in use. As everywhere in the window, "ana" and "Ana"
            are the same name

    Returns:
        The people who can be added and, apart, what is wrong, both in the order
        they were written. Of a name written twice, the first one is good
    """
    in_use = {name.casefold() for name in taken}
    pasted: set[str] = set()
    people: list[Person] = []
    wrong: list[WrongLine] = []
    for part in _parts(text):
        start = 0
        after_mistake = False
        previous = ""
        for match in _ADDRESS.finditer(part):
            name, address = _tidy_name(part[start : match.start()]), match.group()
            if not name and address.casefold() == previous:
                start = match.end()  # the same address again: the link of the one before
                continue
            previous = address.casefold()
            problem = _problem(name, address, in_use, pasted)
            if problem is None:
                people.append(Person(name, address))
                pasted.add(name.casefold())
            else:
                key, values = problem
                wrong.append(WrongLine(_tidy_line(part[start : match.end()]), key, values))
            after_mistake = problem is not None
            start = match.end()
            if not name:
                # "ana@example.com Ana, luis@example.com Luis" is written the other way
                # round: reading on would give Ana the address of Luis. No guessing.
                break
        rest = part[start:]
        if not any(character.isalnum() for character in rest):
            continue  # nothing, or just the punctuation that closes the line
        if after_mistake:
            # "ana@example .com" and the like: one mistake, so it stays in one piece.
            wrong[-1] = replace(wrong[-1], text=_tidy_line(wrong[-1].text + rest))
        else:
            rest = _tidy_line(rest)
            wrong.append(WrongLine(rest, "paste.no_address", {"name": rest}))
    return PeopleList(people, wrong)


def _parts(text: str) -> Iterator[str]:
    """The lines, split again where a slash separates people."""
    for line in _MAILTO.sub("", _INVISIBLE.sub("", text)).splitlines():
        yield from _BETWEEN_PEOPLE.split(_SLASH_AFTER_ADDRESS.sub(r"\1 / ", line))


def _problem(
    name: str, address: str, in_use: set[str], pasted: set[str]
) -> tuple[str, dict[str, object]] | None:
    """Why this person cannot be added, as a catalogue key and its values; None if they can."""
    if not name:
        return "paste.no_name", {"email": address}
    if not is_valid_email(address):
        return "paste.bad_address", {"email": address}
    if name.casefold() in in_use:
        return "paste.name_taken", {"name": name}
    if name.casefold() in pasted:
        return "paste.name_repeated", {"name": name}
    return None


def _tidy_name(text: str) -> str:
    """The name alone: single spaces, no separators, bullets, numbering or stray brackets."""
    name = " ".join(re.sub(f"[{_SEPARATORS}]", " ", text).split())
    # Only the brackets that belong to the address: "Ana (mum)" keeps hers.
    name = name.lstrip(")" + _BULLETS).rstrip("(" + _BULLETS)
    return _NUMBERING.sub("", name, count=1) if _NUMBERING.match(name) else name


def _tidy_line(text: str) -> str:
    """What stays in the box to be corrected, without the separators around it."""
    return text.strip(" \t,;:|")
