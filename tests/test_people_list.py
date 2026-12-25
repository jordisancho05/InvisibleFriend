"""Tests for reading people out of a pasted text. All the names and addresses are fictional."""

import time

import pytest

from invisible_friend.i18n import Catalog
from invisible_friend.people_list import PeopleList, read_people


def added(result: PeopleList) -> list[tuple[str, str]]:
    return [(person.name, person.email) for person in result.people]


def left(result: PeopleList) -> list[tuple[str, str]]:
    """What stays in the box, with the reason."""
    return [(line.text, line.key) for line in result.wrong]


@pytest.mark.parametrize(
    "separator",
    [" ", "     ", ",", ", ", " , ", ";", " ; ", ":", ": ", "\t", "\t\t", " \t ", ",;: ", "\u00a0"],
)
def test_any_separator_goes_between_name_and_address(separator: str) -> None:
    """Spaces, comma, semicolon, tab or colon, as many as there are."""
    result = read_people(f"Ana{separator}ana@example.com")

    assert added(result) == [("Ana", "ana@example.com")]
    assert result.wrong == []


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("Luis Juan Fernandez luis@example.com", "Luis Juan Fernandez"),
        ("marta Gomez    marta@example.com", "marta Gomez"),
        ("  Mary   Ann   ann@example.com  ", "Mary Ann"),
        ("Gil, Ana; ana@example.com", "Gil Ana"),
        ("Ana (mum) ana@example.com", "Ana (mum)"),
        ("Ana/Luis home@example.com", "Ana/Luis"),
        ("Ana-Maria O'Neil ana@example.com", "Ana-Maria O'Neil"),
        ("2.0 Bob bob@example.com", "2.0 Bob"),
    ],
)
def test_everything_left_of_the_address_is_the_name(text: str, name: str) -> None:
    """Names of several words, tidied up like the ones typed by hand."""
    assert [person.name for person in read_people(text).people] == [name]


@pytest.mark.parametrize(
    "text",
    [
        "Ana <ana@example.com>",
        '"Ana" <ana@example.com>;',
        '"Ana","ana@example.com"',
        "Ana (ana@example.com)",
        "Ana - ana@example.com",
        "- Ana ana@example.com",
        "• Ana: ana@example.com,",
        "1. Ana ana@example.com",
        "1) Ana ana@example.com",
        "| Ana | ana@example.com |",
        "Ana\u200e ana@example.com\u200b",
        "\ufeffAna ana@example.com",
        "Ana ana@example.com <mailto:ana@example.com>",
        "Ana mailto:ana@example.com",
        "Ana <MAILTO:ana@example.com>",
        "Ana ana@example.com <ana@example.com>",
        "Ana ana@example.com (Ana@Example.com)",
    ],
)
def test_the_marks_of_other_programs_are_dropped(text: str) -> None:
    """Mail programs, numbered lists, tables and invisible characters of chats."""
    result = read_people(text)

    assert added(result) == [("Ana", "ana@example.com")]
    assert result.wrong == []


@pytest.mark.parametrize(
    "text",
    [
        "Ana ana@example.com\nLuis Juan luis@example.com\nmarta marta@example.com",
        "Ana ana@example.com\r\n\r\n \r\nLuis Juan luis@example.com\r\nmarta marta@example.com\r\n",
        "Ana   ana@example.com / Luis Juan luis@example.com / marta    marta@example.com",
        "Ana ana@example.com/Luis Juan luis@example.com/marta marta@example.com",
        "Ana ana@example.com Luis Juan luis@example.com marta marta@example.com",
        "Ana, ana@example.com, Luis Juan, luis@example.com; marta: marta@example.com;",
        '"Ana" <ana@example.com>, "Luis Juan" <luis@example.com>, marta <marta@example.com>',
        "1. Ana ana@example.com 2. Luis Juan luis@example.com 3. marta marta@example.com",
        "Ana ana@example.com <mailto:ana@example.com>, Luis Juan luis@example.com"
        " <mailto:luis@example.com>; marta marta@example.com <mailto:marta@example.com>",
    ],
    ids=[
        "lines",
        "blank lines",
        "slashes",
        "tight slashes",
        "spaces",
        "commas",
        "mail",
        "numbers",
        "links",
    ],
)
def test_several_people_at_once(text: str) -> None:
    """One per line or many on the same line, in the order they were written."""
    result = read_people(text)

    assert added(result) == [
        ("Ana", "ana@example.com"),
        ("Luis Juan", "luis@example.com"),
        ("marta", "marta@example.com"),
    ]
    assert result.wrong == []


@pytest.mark.parametrize(
    ("text", "key", "shown"),
    [
        ("ana@example.com", "paste.no_name", "ana@example.com"),
        ("ana@example.com Ana", "paste.no_name", "ana@example.com"),
        ("Luis Juan", "paste.no_address", "Luis Juan"),
        ("Ana ana@example", "paste.bad_address", "ana@example"),
        ("Ana ana@", "paste.bad_address", "ana@"),
        ("Ana @example.com", "paste.bad_address", "@example.com"),
        ("Ana ana@ example.com", "paste.bad_address", "ana@ example.com"),
        ("Ana ana@example .com", "paste.bad_address", "ana@example .com"),
        ("Ana ana@@example.com", "paste.bad_address", "ana@@example.com"),
        (
            "Ana ana@example.comluis@example.com",
            "paste.bad_address",
            "ana@example.comluis@example.com",
        ),
        ("Ana ana@example (work)", "paste.bad_address", "ana@example"),
        ("ALICE other@example.com", "paste.name_taken", "ALICE"),
    ],
)
def test_a_wrong_line_stays_whole_with_its_reason(text: str, key: str, shown: str) -> None:
    """In one piece, so that it can be corrected where it is."""
    result = read_people(text, taken=["Alice"])

    assert result.people == []
    assert left(result) == [(text, key)]
    assert list(result.wrong[0].values.values()) == [shown]


def test_the_right_ones_are_read_around_the_wrong_ones() -> None:
    """One mistake does not hold the others back."""
    result = read_people(
        "Ana ana@example.com\n"
        "Luis\n"
        "Marta marta@example, Eva eva@example.com\n"
        "Leo leo@example.com / Nora / noa@example.com"
    )

    assert [person.name for person in result.people] == ["Ana", "Eva", "Leo"]
    assert left(result) == [
        ("Luis", "paste.no_address"),
        ("Marta marta@example", "paste.bad_address"),
        ("Nora", "paste.no_address"),
        ("noa@example.com", "paste.no_name"),
    ]


def test_nobody_gets_the_address_of_someone_else() -> None:
    """Written address first, 'Ana' stands right before the address of Luis: nothing is guessed."""
    text = "ana@example.com Ana, luis@example.com Luis"

    result = read_people(text)

    assert result.people == []
    assert left(result) == [(text, "paste.no_name")]


def test_of_a_name_written_twice_the_first_one_is_good() -> None:
    """Upper and lower case are the same name, as when adding one by one."""
    result = read_people("Ana ana@example.com\nANA other@example.com")

    assert added(result) == [("Ana", "ana@example.com")]
    assert left(result) == [("ANA other@example.com", "paste.name_repeated")]


def test_a_wrong_line_does_not_use_up_its_name() -> None:
    """The mistake and its correction pasted together: the good one is added."""
    result = read_people("Ana ana@example\nAna ana@example.com")

    assert added(result) == [("Ana", "ana@example.com")]
    assert left(result) == [("Ana ana@example", "paste.bad_address")]


def test_two_people_may_share_an_address() -> None:
    """A family with one mailbox: allowed, the window warns about it."""
    result = read_people("Ana home@example.com\nLuis home@example.com")

    assert [person.name for person in result.people] == ["Ana", "Luis"]


@pytest.mark.parametrize("text", ["", "  \n\t\n", "-----\n , ; /"])
def test_a_text_with_nobody_in_it(text: str) -> None:
    """Blank lines and rules are neither people nor mistakes."""
    assert read_people(text) == PeopleList([], [])


def test_what_stays_reads_the_same_the_next_time() -> None:
    """Pressing the button again without correcting anything changes nothing."""
    first = read_people(
        "Ana ana@example, Luis / , ;eva@example.com;\nLeo leo@ example.com\nAlice a@example.com",
        taken=["Alice"],
    )

    again = read_people("\n".join(line.text for line in first.wrong), taken=["Alice"])

    assert len(first.wrong) == 4
    assert again == first


@pytest.mark.parametrize("language", ["es", "en"])
def test_every_reason_has_its_text(language: str) -> None:
    """The window shows the reason in the user's language, naming what is wrong."""
    result = read_people("Ana\nana@example.com\nEva eva@example\nAlice a@example.com", ["Alice"])
    result.wrong.extend(read_people("Leo l@example.com\nLeo l@example.com").wrong)

    texts = [Catalog(language).text(line.key, **line.values) for line in result.wrong]

    assert len(set(texts)) == 5
    assert not any(text.startswith("paste.") or "{" in text for text in texts)


@pytest.mark.parametrize("piece", ["a", "@", "a@", "a@ ", "/", " ", "a@b . "])
def test_a_huge_text_pasted_by_mistake_does_not_hang_the_window(piece: str) -> None:
    """The time grows with the length, not with its square."""
    start = time.perf_counter()

    read_people(piece * 20_000)

    assert time.perf_counter() - start < 5
