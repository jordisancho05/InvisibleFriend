"""Tests for the store of what people would like, one file per event."""

import json
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from invisible_friend.exceptions import (
    InvisibleFriendError,
    WishesDamagedError,
    WishesUnreadableError,
)
from invisible_friend.history import Delivery
from invisible_friend.models import ConfigData, EventData, GiftDetails, Person, Wish
from invisible_friend.paths import app_paths
from invisible_friend.replies import Reply, number_in
from invisible_friend.utils import file_handler
from invisible_friend.utils.file_handler import FileHandler
from invisible_friend.wishes import WishStore, prune_wishes, tally, wishes_for_draw

GIFT = GiftDetails(24, 12)
NOW = datetime(2026, 12, 7, 10, 0)


class Clock:
    """A clock the test moves by hand."""

    def __init__(self, now: datetime = NOW) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store(tmp_path: Path, clock: Clock) -> WishStore:
    """Alice and Bob, already asked."""
    store = WishStore(tmp_path / "wishes" / "navidad.json", clock)
    store.note_sent(GIFT, {name: _sent(name) for name in ("Alice", "Bob")})
    return store


def _sent(name: str, delivered: bool = True, when: datetime = NOW) -> Delivery:
    return Delivery(f"{name.lower()}@example.com", delivered, when)


def _answer(store: WishStore, name: str, *texts: str) -> list[str]:
    found = store.current(GIFT)
    assert found is not None
    number = found.people[name].number
    known = len(found.people[name].messages)
    return store.add_replies(
        GIFT, [(number, Reply(f"{name}-{known + i}", NOW, text)) for i, text in enumerate(texts)]
    )


def _wish(store: WishStore, name: str) -> Wish:
    found = store.current(GIFT)
    assert found is not None
    return found.wish(name)


def test_nothing_is_written_until_somebody_is_asked(tmp_path: Path) -> None:
    """Looking leaves no trace."""
    store = WishStore(tmp_path / "wishes" / "navidad.json")

    assert store.current(GIFT) is None
    assert list(tmp_path.iterdir()) == []


def test_everybody_has_their_own_code_and_keeps_it(store: WishStore) -> None:
    """A resend or a reminder must not leave the answers to the first email without owner."""
    before = store.current(GIFT)
    assert before is not None

    after = store.ensure(GIFT, ["Bob", "Charlie", "Alice"])

    assert after.reference("Alice") == before.reference("Alice")
    assert after.reference("Bob") == before.reference("Bob")
    assert len({after.reference(name) for name in after.people}) == 3
    assert number_in(f"Re: Ideas ({after.reference('Charlie')})", after.code) == 3


def test_every_message_is_kept_in_order(store: WishStore) -> None:
    """A change of mind is read after what it changes, by a person: nothing is guessed."""
    assert _answer(store, "Alice", "Una bufanda") == ["Alice"]
    assert _answer(store, "Alice", "Al final la bufanda no, mejor una novela") == ["Alice"]

    assert _wish(store, "Alice") == Wish(
        "ideas", ("Una bufanda", "Al final la bufanda no, mejor una novela")
    )


def test_a_reply_already_kept_is_not_repeated(store: WishStore) -> None:
    """The mailbox still has it the next time it is read."""
    number = store.ensure(GIFT, ["Alice"]).people["Alice"].number
    reply = Reply("<one@example.com>", NOW, "Un libro")

    assert store.add_replies(GIFT, [(number, reply), (number, reply)]) == ["Alice"]
    assert store.add_replies(GIFT, [(number, reply)]) == []
    assert _wish(store, "Alice").texts == ("Un libro",)


def test_a_doubt_keeps_their_words(store: WishStore) -> None:
    """If the app took an idea for a doubt, whoever gives still reads it."""
    _answer(store, "Alice", "No tengo claro qué quiero que me regalen")
    _answer(store, "Bob", "ok, gracias")

    assert _wish(store, "Alice") == Wish("unsure", ("No tengo claro qué quiero que me regalen",))
    assert _wish(store, "Bob") == Wish("none")
    assert _wish(store, "Nobody") == Wish("none")


def test_an_idea_after_a_doubt_counts(store: WishStore) -> None:
    """And the thanks in between are left out."""
    _answer(store, "Alice", "No sé", "gracias!", "Vale, un libro de cocina")

    assert _wish(store, "Alice") == Wish("ideas", ("No sé", "Vale, un libro de cocina"))


@pytest.mark.parametrize("second", ["No, eso no", "Ya no", "Eso no, gracias", "Al final no"])
def test_taking_an_idea_back_is_read_too(store: WishStore, second: str) -> None:
    """Without the second message, whoever gives would buy the scarf nobody wants."""
    _answer(store, "Alice", "Una bufanda", second)

    assert _wish(store, "Alice") == Wish("ideas", ("Una bufanda", second))


def test_a_correction_replaces_what_was_there_and_later_replies_are_added(
    store: WishStore,
) -> None:
    """The organiser's version does not swallow what comes afterwards."""
    _answer(store, "Alice", "Una vufanda", "roga")

    store.correct(GIFT, "Alice", "  Una bufanda roja\n")
    assert _wish(store, "Alice").texts == ("Una bufanda roja",)

    _answer(store, "Alice", "Y un libro")
    assert _wish(store, "Alice").texts == ("Una bufanda roja", "Y un libro")

    store.correct(GIFT, "Alice", None)
    assert _wish(store, "Alice").texts == ("Una vufanda", "roga", "Y un libro")


def test_an_empty_correction_says_nothing(store: WishStore) -> None:
    """A reply that was not about gifts can be taken out."""
    _answer(store, "Alice", "¿Quién organiza la cena?")

    store.correct(GIFT, "Alice", "  ")

    assert _wish(store, "Alice") == Wish("none")


def test_ideas_can_be_written_for_somebody_who_was_not_asked(store: WishStore) -> None:
    """The grandfather who told it on the phone."""
    store.correct(GIFT, "Charlie", "Unas zapatillas")

    assert _wish(store, "Charlie") == Wish("ideas", ("Unas zapatillas",))


def test_a_renamed_person_keeps_their_ideas(store: WishStore) -> None:
    """Also those that arrive later: the code is theirs."""
    _answer(store, "Alice", "Un libro")

    store.rename("Alice", "Alicia")
    store.rename("Nobody", "Somebody")
    _answer(store, "Alicia", "Y té")

    found = store.current(GIFT)
    assert found is not None
    assert list(found.people) == ["Alicia", "Bob"]
    assert _wish(store, "Alicia").texts == ("Un libro", "Y té")


def test_the_answers_of_somebody_removed_go_to_nobody(store: WishStore) -> None:
    """Their number is never given to the next person, or their reply would change owner."""
    found = store.current(GIFT)
    assert found is not None
    number = found.people["Bob"].number

    store.remove("Bob")
    after = store.ensure(GIFT, ["Charlie"])

    assert after.people["Charlie"].number != number
    assert store.add_replies(GIFT, [(number, Reply("late", NOW, "Un reloj"))]) == []


def test_last_years_ideas_never_reach_this_years_draw(store: WishStore, clock: Clock) -> None:
    """Asking again starts afresh, with another code."""
    _answer(store, "Alice", "Una bufanda")
    old = store.current(GIFT)
    assert old is not None
    clock.now = datetime(2026, 12, 24)
    assert store.current(GIFT) is not None, "the day of the exchange still counts"

    clock.now = datetime(2027, 12, 7)

    assert store.current(GIFT) is None
    assert store.add_replies(GIFT, [(old.people["Alice"].number, Reply("x", NOW, "Té"))]) == []
    fresh = store.ensure(GIFT, ["Alice"])
    assert fresh.code != old.code
    assert fresh.wish("Alice") == Wish("none")


def test_the_last_email_is_the_one_to_the_current_address(store: WishStore) -> None:
    """An email to an old address proves nothing about the new one."""
    later = datetime(2026, 12, 14, 9, 0)
    store.note_sent(GIFT, {"Alice": _sent("Alice", False, later)}, reminder=True)

    found = store.current(GIFT)

    assert found is not None
    last = found.people["Alice"].last_email("alice@example.com")
    assert last is not None and (last.when, last.delivered) == (later, False)
    assert found.people["Alice"].last_email("new@example.com") is None
    bob = found.people["Bob"].last_email("bob@example.com")
    assert bob is not None and bob.when == NOW


DAMAGED = ["", "not json", "[]", '{"code": "X"}', '{"people": {"A": 1}}']


@pytest.mark.parametrize("content", DAMAGED)
def test_a_damaged_file_is_said_and_only_asking_again_replaces_it(
    store: WishStore, content: str
) -> None:
    """Taking it for "nobody was asked" would send the draw without anybody's ideas."""
    store.path.write_text(content, encoding="utf-8")

    with pytest.raises(WishesDamagedError):
        store.current(GIFT)
    with pytest.raises(WishesDamagedError):
        store.correct(GIFT, "Alice", "Un libro")
    store.rename("Alice", "Alicia")  # the list of participants does not depend on it
    store.remove("Bob")
    assert store.path.read_text(encoding="utf-8") == content

    assert store.ensure(GIFT, ["Alice"]).people["Alice"].number == 1
    assert store.current(GIFT) is not None
    broken = store.path.with_name("navidad.broken-2026-12-07_10-00-00.json")
    assert broken.read_text(encoding="utf-8") == content


@pytest.mark.parametrize(
    "action",
    [
        lambda store: store.current(GIFT),
        lambda store: store.ensure(GIFT, ["Charlie"]),
        lambda store: store.note_sent(GIFT, {"Alice": _sent("Alice")}),
        lambda store: store.add_replies(GIFT, [(1, Reply("x", NOW, "Un reloj"))]),
        lambda store: store.correct(GIFT, "Bob", "Un libro"),
        lambda store: store.rename("Alice", "Alicia"),
        lambda store: store.remove("Alice"),
    ],
    ids=["look", "ask", "sent", "replies", "correct", "rename", "remove"],
)
def test_a_file_in_use_never_loses_the_ideas(
    store: WishStore, action: Callable[[WishStore], object], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An antivirus has it for a moment: an error, and everything as it was."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    _answer(store, "Alice", "Una bufanda")
    before = store.path.read_bytes()

    with (
        patch.object(Path, "read_text", side_effect=PermissionError(13, "in use")),
        pytest.raises(WishesUnreadableError) as excinfo,
    ):
        action(store)

    assert not isinstance(excinfo.value, WishesDamagedError)
    assert store.path.read_bytes() == before
    assert list(store.path.parent.iterdir()) == [store.path]


def test_deleting_the_event_forgets_the_damaged_files_too(store: WishStore) -> None:
    """They may hold people's words; those of another event stay."""
    other = store.path.with_name("navidad-2.json")
    other.write_text("{}", encoding="utf-8")
    store.path.write_text("not json", encoding="utf-8")
    store.ensure(GIFT, ["Alice"])
    assert len(list(store.path.parent.iterdir())) == 3

    store.delete()

    assert list(store.path.parent.iterdir()) == [other]


def test_everything_survives_closing_the_app(store: WishStore, clock: Clock) -> None:
    """What was read, sent and corrected is there the next time."""
    number = store.ensure(GIFT, ["Alice"]).people["Alice"].number
    store.add_replies(GIFT, [(number, Reply("a", NOW, "Té «verde»\ny café", files=True))])
    store.correct(GIFT, "Bob", "Un libro")

    assert WishStore(store.path, clock).current(GIFT) == store.current(GIFT)
    assert "«verde»" in json.loads(store.path.read_text("utf-8"))["people"]["Alice"]["messages"][
        0]["text"]  # fmt: skip


def _data(ask: bool = True) -> ConfigData:
    people = [Person(name, f"{name.lower()}@example.com") for name in ("Alice", "Bob")]
    people.append(Person("Charlie", "charlie@example.com", active=False))
    event = EventData("navidad", "Navidad", people, gift=GIFT, ask_wishes=ask)
    return ConfigData(events=[event], active_event="navidad")


def test_the_draw_gets_the_ideas_of_who_takes_part(clock: Clock) -> None:
    """Whoever has not said is there too, to be told as such."""
    store = WishStore(app_paths().wishes_file("navidad"), clock)
    assert wishes_for_draw(_data(), app_paths(), clock) is None, "nobody was asked"
    store.ensure(GIFT, ["Alice", "Charlie"])
    _answer(store, "Alice", "Un libro")

    assert wishes_for_draw(_data(), app_paths(), clock) == {
        "Alice": Wish("ideas", ("Un libro",)),
        "Bob": Wish("none"),
    }
    assert wishes_for_draw(_data(ask=False), app_paths(), clock) is None, "the step is off"


def test_no_draw_goes_out_as_if_nobody_had_asked_for_anything(clock: Clock) -> None:
    """With the step off the ideas do not matter, and neither does their file."""
    path = app_paths().wishes_file("navidad")
    WishStore(path, clock).ensure(GIFT, ["Alice"])
    path.write_text("not json", encoding="utf-8")

    with pytest.raises(WishesDamagedError):
        wishes_for_draw(_data(), app_paths(), clock)
    assert wishes_for_draw(_data(ask=False), app_paths(), clock) is None


def test_the_tally_only_counts() -> None:
    """All that a log or a notice may say."""
    wishes = [Wish("ideas", ("Té",)), Wish("ideas", ("Un libro",)), Wish("unsure"), Wish("none")]

    assert tally(wishes) == {"ideas": 2, "unsure": 1, "none": 1}


def test_ideas_are_forgotten_after_a_year(store: WishStore, clock: Clock) -> None:
    """Like the draws of the history; other files are left alone."""
    paths = app_paths()
    prune_wishes(paths, clock)  # no folder yet: nothing to do
    old = WishStore(paths.wishes_file("navidad"), clock)
    old.ensure(GIFT, ["Alice"])
    clock.now = datetime(2027, 12, 6)
    recent = WishStore(paths.wishes_file("reyes"), clock)
    recent.ensure(GIFT, ["Alice"])
    notes = paths.wishes_file("notes").with_suffix(".txt")
    notes.write_text("mine", encoding="utf-8")

    prune_wishes(paths, clock)
    assert old.path.is_file(), "not a year yet"

    clock.now = datetime(2027, 12, 8)
    prune_wishes(paths, clock)

    assert not old.path.exists()
    assert recent.path.is_file()
    assert notes.is_file()


def test_damaged_ideas_are_forgotten_after_a_year_too(clock: Clock) -> None:
    """Going by their last change; what cannot be read never stops the app from starting."""
    paths = app_paths()
    store = WishStore(paths.wishes_file("navidad"), clock)
    store.ensure(GIFT, ["Alice"])
    old = paths.wishes_file("reyes.broken-2025-12-01_10-00-00")
    recent = paths.wishes_file("reyes")
    for path, when in ((old, datetime(2025, 12, 1)), (recent, datetime(2026, 1, 20))):
        path.write_text("not json", encoding="utf-8")
        os.utime(path, (when.timestamp(), when.timestamp()))

    prune_wishes(paths, clock)

    assert sorted(store.path.parent.iterdir()) == sorted([store.path, recent])

    clock.now = datetime(2028, 1, 1)
    with patch.object(FileHandler, "load_json", side_effect=InvisibleFriendError("in use")):
        prune_wishes(paths, clock)
    assert store.path.is_file()


@pytest.mark.parametrize("change", ["rename", "remove"])
def test_a_change_in_the_people_can_be_undone(store: WishStore, change: str) -> None:
    """The ideas change first: if the list of people cannot be saved, they go back."""
    _answer(store, "Alice", "Un libro")
    before = store.current(GIFT)

    found = store.rename("Alice", "Alicia") if change == "rename" else store.remove("Alice")
    assert store.current(GIFT) != before
    assert found == before
    assert found is not None
    store.put_back(found)

    assert store.current(GIFT) == before


def test_somebody_nobody_asked_leaves_nothing_to_undo(store: WishStore) -> None:
    """Nothing was written, so there is nothing to put back."""
    assert store.rename("Charlie", "Carlos") is None
    assert store.remove("Charlie") is None


def test_deleting_the_ideas_says_what_is_left(
    store: WishStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A damaged copy goes too, and a file in use is told instead of forgotten."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    broken = store.path.with_name("navidad.broken-2026-12-01.json")
    broken.write_text("{", encoding="utf-8")
    other = store.path.with_name("reyes.json")
    other.write_text("{}", encoding="utf-8")
    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path == store.path:
            raise PermissionError(13, "in use", str(path))
        unlink(path, missing_ok=missing_ok)

    with patch.object(Path, "unlink", refuse):
        assert store.delete() == [store.path]

    assert not broken.exists()
    assert other.exists(), "the ideas of another event are not touched"
    assert store.delete() == []
    assert not store.path.exists()
