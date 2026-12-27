"""Tests for DrawHistory: dated records of the draws that were sent, and how long they last."""

from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest

from invisible_friend.history import (
    Delivery,
    DrawHistory,
    previous_draws,
    prune_all,
    years_before,
)
from invisible_friend.models import ConfigData, EventData, GiftDetails, Person, Wish
from invisible_friend.paths import app_paths
from invisible_friend.utils import file_handler

DRAW = {"Alice": "Bob", "Bob": "Charlie", "Charlie": "Alice"}


class Clock:
    """A clock the test moves by hand."""

    def __init__(self, moment: datetime) -> None:
        self.moment = moment

    def __call__(self) -> datetime:
        return self.moment


def test_a_record_is_named_after_the_second_it_was_made(tmp_path: Path) -> None:
    """Year, month, day, hours, minutes and seconds: never just the year."""
    history = DrawHistory(tmp_path, Clock(datetime(2026, 12, 20, 18, 42, 7, 999)))

    path = history.archive(DRAW, sent=3, failed=0, language="es").path

    assert path.name == "2026-12-20_18-42-07.json"


def test_two_draws_in_the_same_second_do_not_overwrite_each_other(tmp_path: Path) -> None:
    """The second one gets a suffix instead of replacing the first."""
    history = DrawHistory(tmp_path, Clock(datetime(2026, 12, 20, 18, 42, 7)))

    first = history.archive(DRAW, sent=3, failed=0, language="es").path
    second = history.archive(DRAW, sent=3, failed=0, language="es").path

    assert first.name == "2026-12-20_18-42-07.json"
    assert second.name == "2026-12-20_18-42-07-2.json"


def test_records_come_back_newest_first_with_their_data(tmp_path: Path) -> None:
    """What was archived is what is read back."""
    clock = Clock(datetime(2025, 12, 20, 10, 0, 0))
    history = DrawHistory(tmp_path, clock)
    history.archive(DRAW, sent=3, failed=0, language="es")
    clock.moment = datetime(2026, 12, 20, 10, 0, 0)
    history.archive({"Alice": "Charlie", "Charlie": "Alice"}, sent=1, failed=1, language="en")

    records = history.records()

    assert [r.created for r in records] == [datetime(2026, 12, 20, 10), datetime(2025, 12, 20, 10)]
    assert (records[0].sent, records[0].failed, records[0].language) == (1, 1, "en")
    assert records[1].assignments == DRAW


def test_prune_removes_the_draws_older_than_a_year(tmp_path: Path) -> None:
    """Last Christmas stays; the one before, which the next draw does not avoid, goes."""
    clock = Clock(datetime(2024, 12, 20, 12, 0, 0))
    history = DrawHistory(tmp_path, clock)
    old = history.archive(DRAW, sent=3, failed=0, language="es").path
    clock.moment = datetime(2025, 12, 20, 12, 0, 0)
    recent = history.archive(DRAW, sent=3, failed=0, language="es").path
    clock.moment = datetime(2026, 11, 23, 9, 0, 0)

    assert history.prune() == [old]
    assert not old.exists()
    assert recent.exists()


def test_a_draw_exactly_one_year_old_is_kept(tmp_path: Path) -> None:
    """More than a year means strictly older than the same moment last year."""
    clock = Clock(datetime(2025, 12, 20, 12, 0, 0))
    history = DrawHistory(tmp_path, clock)
    record = history.archive(DRAW, sent=3, failed=0, language="es").path
    clock.moment = datetime(2026, 12, 20, 12, 0, 0)

    assert history.prune() == []
    assert record.exists()


def test_prune_never_touches_files_it_did_not_write(tmp_path: Path) -> None:
    """Only names with a full timestamp are history records."""
    (tmp_path / "notes.txt").write_text("keep me", encoding="utf-8")
    (tmp_path / "2019-01-01.json").write_text("{}", encoding="utf-8")
    history = DrawHistory(tmp_path, Clock(datetime(2026, 1, 1)))

    assert history.prune() == []
    assert (tmp_path / "notes.txt").exists()
    assert (tmp_path / "2019-01-01.json").exists()


def test_a_damaged_record_is_skipped(tmp_path: Path) -> None:
    """One broken file must not hide the rest of the history."""
    (tmp_path / "2026-12-20_18-42-07.json").write_text("not json", encoding="utf-8")
    (tmp_path / "2026-12-21_18-42-07.json").write_text('{"assignments": []}', encoding="utf-8")
    history = DrawHistory(tmp_path, Clock(datetime(2026, 12, 22)))
    history.archive(DRAW, sent=3, failed=0, language="es")

    assert [r.assignments for r in history.records()] == [DRAW]


def test_a_missing_history_folder_is_an_empty_history(tmp_path: Path) -> None:
    """Before the first draw there is no folder, and that is fine."""
    history = DrawHistory(tmp_path / "missing")

    assert history.records() == []
    assert history.prune() == []


def test_prune_all_cleans_every_event_folder(tmp_path: Path) -> None:
    """Each event keeps its own folder; all of them, and the root, are pruned."""
    clock = Clock(datetime(2023, 12, 20, 12, 0, 0))
    old = [
        DrawHistory(folder, clock).archive(DRAW, sent=3, failed=0, language="es").path
        for folder in (tmp_path, tmp_path / "navidad", tmp_path / "reyes")
    ]
    clock.moment = datetime(2026, 1, 6, 12, 0, 0)
    history = DrawHistory(tmp_path / "reyes", clock)
    recent = history.archive(DRAW, sent=3, failed=0, language="es").path

    removed = prune_all(tmp_path, clock)

    assert sorted(removed) == sorted(old)
    assert not any(path.exists() for path in old)
    assert recent.exists()


def test_clear_deletes_every_record_and_the_empty_folder(tmp_path: Path) -> None:
    """Deleting an event leaves nothing of its history behind."""
    clock = Clock(datetime(2026, 1, 6, 12, 0, 0))
    history = DrawHistory(tmp_path / "reyes", clock)
    history.archive(DRAW, sent=3, failed=0, language="es")
    history.archive(DRAW, sent=3, failed=0, language="es")

    history.clear()

    assert not (tmp_path / "reyes").exists()


def test_clear_keeps_a_file_it_did_not_write(tmp_path: Path) -> None:
    """Only its own records go, so the folder stays for the file somebody put there."""
    folder = tmp_path / "reyes"
    history = DrawHistory(folder, Clock(datetime(2026, 1, 6)))
    history.archive(DRAW, sent=3, failed=0, language="es")
    (folder / "notes.txt").write_text("keep me", encoding="utf-8")

    history.clear()

    assert [path.name for path in folder.iterdir()] == ["notes.txt"]


def test_years_before_the_leap_day_is_the_28th() -> None:
    """29 February has no counterpart in the previous year."""
    assert years_before(datetime(2028, 2, 29, 8, 30)) == datetime(2027, 2, 28, 8, 30)


def _deliveries(moment: datetime, failed: tuple[str, ...] = ()) -> dict[str, Delivery]:
    return {
        name: Delivery(f"{name.lower()}@example.com", name not in failed, moment) for name in DRAW
    }


def test_a_record_keeps_how_each_email_went_and_what_it_said(tmp_path: Path) -> None:
    """Per-person delivery plus the gift details: what a resend needs."""
    moment = datetime(2026, 12, 20, 18, 0, 0)
    history = DrawHistory(tmp_path, Clock(moment))
    gift = GiftDetails(exchange_day=24, exchange_month=12, min_budget=30, max_budget=50)

    history.archive(
        DRAW, sent=2, failed=1, language="es", deliveries=_deliveries(moment, ("Bob",)), gift=gift
    )

    record = history.records()[0]
    assert record.deliveries["Bob"] == Delivery("bob@example.com", False, moment)
    assert record.deliveries["Alice"].delivered
    assert record.gift == gift


def test_a_resend_updates_the_person_and_recounts_the_totals(tmp_path: Path) -> None:
    """Bob's second attempt worked: the record now says everyone got it."""
    moment = datetime(2026, 12, 20, 18, 0, 0)
    history = DrawHistory(tmp_path, Clock(moment))
    history.archive(DRAW, sent=2, failed=1, language="es", deliveries=_deliveries(moment, ("Bob",)))
    later = datetime(2026, 12, 20, 19, 0, 0)

    updated = history.update_deliveries(
        history.records()[0], {"Bob": Delivery("bob.fixed@example.com", True, later)}
    )

    reread = history.records()[0]
    assert (updated.sent, updated.failed) == (3, 0)
    assert (reread.sent, reread.failed) == (3, 0)
    assert reread.deliveries["Bob"] == Delivery("bob.fixed@example.com", True, later)
    assert reread.assignments == DRAW, "a resend never changes who gives to whom"


def test_a_record_keeps_the_ideas_its_emails_carried(tmp_path: Path) -> None:
    """A resend repeats them; noting how it went must not lose them."""
    moment = datetime(2026, 12, 20, 18, 0, 0)
    history = DrawHistory(tmp_path, Clock(moment))
    wishes = {"Alice": Wish("ideas", ("Té", "y café")), "Bob": Wish("unsure", ("Ni idea",))}

    record = history.archive(DRAW, language="es", wishes=wishes)
    history.update_deliveries(record, {"Bob": Delivery("bob@example.com", True, moment)})

    assert history.records()[0].wishes == wishes


def test_a_draw_without_ideas_does_not_mention_them(tmp_path: Path) -> None:
    """None (nobody was asked) is not the same as nobody having answered."""
    history = DrawHistory(tmp_path, Clock(datetime(2026, 12, 20)))

    plain = history.archive(DRAW, language="es")
    asked = history.archive(DRAW, language="es", wishes={})

    assert "wishes" not in plain.path.read_text(encoding="utf-8")
    assert {r.path: r.wishes for r in history.records()} == {plain.path: None, asked.path: {}}


def test_a_record_without_delivery_details_still_loads(tmp_path: Path) -> None:
    """Records written before per-person tracking show an unknown status, not an error."""
    (tmp_path / "2026-12-20_18-00-00.json").write_text(
        '{"assignments": {"Alice": "Bob", "Bob": "Alice"}, "sent": 2, "failed": 0}', "utf-8"
    )

    record = DrawHistory(tmp_path, Clock(datetime(2026, 12, 21))).records()[0]

    assert record.deliveries == {}
    assert record.gift is None


def test_a_delivery_cut_short_says_who_is_still_waiting(tmp_path: Path) -> None:
    """Alice got hers, Bob's bounced and Charlie was never tried: two are waiting."""
    moment = datetime(2026, 12, 20, 18, 0, 0)
    history = DrawHistory(tmp_path, Clock(moment))
    record = history.archive(DRAW, language="es")
    assert record.undelivered() == ["Alice", "Bob", "Charlie"]

    for name, delivered in (("Alice", True), ("Bob", False)):
        record = history.update_deliveries(
            record, {name: Delivery(f"{name.lower()}@example.com", delivered, moment)}
        )

    reread = history.records()[0]
    assert reread.undelivered() == ["Bob", "Charlie"]
    assert (reread.sent, reread.failed) == (1, 1), "never tried is not the same as failed"


def test_the_current_draw_is_the_last_one_since_the_exchange(tmp_path: Path) -> None:
    """Last year's draw does not count, and this year's stops counting once it is over."""
    clock = Clock(datetime(2025, 12, 20))
    history = DrawHistory(tmp_path, clock)
    gift = GiftDetails(exchange_day=24, exchange_month=12)
    history.archive(DRAW, language="es")

    clock.moment = datetime(2026, 12, 10)
    assert history.current(gift) is None

    sent = history.archive(DRAW, language="es")
    clock.moment = datetime(2026, 12, 24, 23)
    assert history.current(gift) == sent

    clock.moment = datetime(2026, 12, 25)
    assert history.current(gift) is None


def _archive(history: DrawHistory, clock: Clock, *moments: datetime) -> list[Path]:
    paths = []
    for moment in moments:
        clock.moment = moment
        paths.append(history.archive(DRAW, language="es").path)
    return paths


def test_prune_keeps_the_draw_the_next_one_has_to_avoid(tmp_path: Path) -> None:
    """Drawn on the 1st, next year on the 20th: over a year old, but still needed."""
    clock = Clock(datetime(2025, 12, 1))
    history = DrawHistory(tmp_path, clock)
    (last_year,) = _archive(history, clock, datetime(2025, 12, 1))

    clock.moment = datetime(2026, 12, 20)
    assert history.prune() == []

    clock.moment = datetime(2027, 12, 2)
    assert history.prune() == [last_year], "nobody drew again: it does not stay for ever"


def test_prune_forgets_a_draw_that_was_replaced(tmp_path: Path) -> None:
    """Drawn twice for one Christmas: only the second one counts for the next."""
    clock = Clock(datetime(2025, 12, 1))
    history = DrawHistory(tmp_path, clock)
    replaced, _valid = _archive(history, clock, datetime(2025, 12, 1), datetime(2025, 12, 3))

    clock.moment = datetime(2026, 12, 20)

    assert history.prune() == [replaced]


def test_prune_keeps_more_draws_for_a_bigger_group(tmp_path: Path) -> None:
    """Nine people avoid the last two draws, so both of them stay."""
    clock = Clock(datetime(2023, 12, 1))
    history = DrawHistory(tmp_path, clock)
    big = {f"P{i}": f"P{(i + 1) % 9}" for i in range(9)}
    paths = []
    for year in (2023, 2024, 2025):
        clock.moment = datetime(year, 12, 1)
        paths.append(history.archive(big, language="es").path)

    clock.moment = datetime(2026, 12, 10)

    assert history.prune() == [paths[0]]


def test_the_previous_draws_are_the_last_ones_whose_exchange_is_over(tmp_path: Path) -> None:
    """Newest first, one per exchange, and the one being replaced at the end."""
    clock = Clock(datetime(2024, 12, 1))
    history = DrawHistory(tmp_path, clock)
    first, _replaced, second, current = _archive(
        history,
        clock,
        datetime(2024, 12, 1),
        datetime(2025, 12, 1),
        datetime(2025, 12, 5),
        datetime(2026, 12, 1),
    )

    assert [r.path for r in history.previous(2)] == [second, first, current]
    assert [r.path for r in history.previous(1)] == [second, current]
    clock.moment = datetime(2026, 12, 25)
    assert [r.path for r in history.previous(1)] == [current]


def test_a_copied_event_carries_on_from_the_original(tmp_path: Path) -> None:
    """Only from what the original had sent before the copy's own first draw."""
    clock = Clock(datetime(2025, 12, 1))
    original = DrawHistory(tmp_path / "navidad-2025", clock)
    (inherited,) = _archive(original, clock, datetime(2025, 12, 1))
    copy = DrawHistory(tmp_path / "navidad-2026", clock)

    clock.moment = datetime(2026, 12, 1)
    assert [r.path for r in copy.previous(2, [original])] == [inherited]

    (own,) = _archive(copy, clock, datetime(2026, 12, 1))
    _archive(original, clock, datetime(2026, 12, 10))
    clock.moment = datetime(2027, 12, 1)
    assert [r.path for r in copy.previous(2, [original])] == [own, inherited]


def _event(event_id: str, names: str, **values: str | bool | None) -> EventData:
    people = [Person(name, f"{name.lower()}@example.com") for name in names.split()]
    return EventData(event_id, event_id, people, **values)  # type: ignore[arg-type]


def test_the_open_event_avoids_its_own_draws_only() -> None:
    """Epiphany knows nothing of Christmas, unless it was made as its copy."""
    paths, clock = app_paths(), Clock(datetime(2025, 12, 1))
    DrawHistory(paths.event_history_dir("navidad"), clock).archive(DRAW, language="es")
    clock.moment = datetime(2026, 12, 1)
    names = "Alice Bob Charlie"

    def avoided(active: str, **values: str | bool | None) -> list[dict[str, str]]:
        events = [_event("navidad", names), _event("reyes", names, **values)]
        return previous_draws(ConfigData(events, active), paths, clock)

    assert avoided("navidad") == [DRAW]
    assert avoided("reyes") == []
    assert avoided("reyes", continues="navidad") == [DRAW]
    assert avoided("reyes", continues="navidad", avoid_past_draws=False) == []


def test_somebody_renamed_is_found_by_their_address() -> None:
    """Bob is Bobby now, with the same mailbox: he still cannot get Charlie again."""
    paths, moment = app_paths(), datetime(2025, 12, 1)
    clock = Clock(moment)
    DrawHistory(paths.event_history_dir("navidad"), clock).archive(
        DRAW, language="es", deliveries=_deliveries(moment)
    )
    clock.moment = datetime(2026, 12, 1)
    event = _event("navidad", "Alice Charlie")
    event.participants.append(Person("Bobby", "BOB@example.com"))

    assert previous_draws(ConfigData([event], "navidad"), paths, clock) == [
        {"Alice": "Bobby", "Bobby": "Charlie", "Charlie": "Alice"}
    ]


def test_a_shared_mailbox_does_not_rename_anybody() -> None:
    """Two new names at Bob's old address: nobody can tell which one he is."""
    paths, moment = app_paths(), datetime(2025, 12, 1)
    clock = Clock(moment)
    record = DrawHistory(paths.event_history_dir("navidad"), clock).archive(
        DRAW, language="es", deliveries=_deliveries(moment)
    )
    people = [Person("Zoe", "bob@example.com"), Person("Yan", "bob@example.com")]

    assert record.with_current_names(people) == DRAW


def test_clear_says_which_records_it_could_not_delete(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A record in use is told to the organiser: it says who gave to whom."""
    monkeypatch.setattr(file_handler, "REPLACE_WAIT", 0)
    clock = Clock(datetime(2025, 1, 6))
    history = DrawHistory(tmp_path / "reyes", clock)
    held = history.archive(DRAW, sent=3, failed=0, language="es").path
    clock.moment = datetime(2026, 1, 6)
    other = history.archive(DRAW, sent=3, failed=0, language="es").path
    unlink = Path.unlink

    def refuse(path: Path, missing_ok: bool = False) -> None:
        if path == held:
            raise PermissionError(13, "in use", str(path))
        unlink(path, missing_ok=missing_ok)

    with patch.object(Path, "unlink", refuse):
        assert history.clear() == [held]

    assert held.exists()
    assert not other.exists()
    assert history.clear() == [], "and it goes once nobody holds it"
    assert not held.parent.exists()
