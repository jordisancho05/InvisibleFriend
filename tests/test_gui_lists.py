"""Tests for the lists made of widgets: rows, boxes to tick, tags and scrolling.

They need a display and skip themselves without one, like `test_gui_app.py`.
"""

import tkinter as tk
from collections.abc import Callable, Iterator

import pytest

from invisible_friend.gui.lists import (
    Column,
    PickList,
    RowList,
    ScrollArea,
    Tags,
    TickBox,
    enable_shortcuts,
    picked_keys,
    restore_picked,
    restore_positions,
    scroll_positions,
)
from invisible_friend.gui.theme import PALETTE, Fonts, apply_ttk_styles, tick_image
from invisible_friend.gui.widgets import FlatButton
from tests.user_input import click, double_click, press


@pytest.fixture
def window(root: tk.Tk) -> Iterator[tk.Toplevel]:
    """A small window that is really laid out, but cannot be seen."""
    apply_ttk_styles(root, Fonts(root))
    window = tk.Toplevel(root)
    window.overrideredirect(True)
    window.attributes("-alpha", 0.0)
    window.geometry("400x200+0+0")
    yield window
    window.destroy()


def _filled(window: tk.Toplevel, lines: int) -> ScrollArea:
    area = ScrollArea(window)
    area.pack(fill="both", expand=True)
    for number in range(lines):
        tk.Label(area.inner, text=f"Line {number}").pack()
    window.update()
    return area


def test_a_box_changes_only_when_its_owner_says_so(root: tk.Tk) -> None:
    """A click asks; whether it could be saved decides what the box shows."""
    asked: list[bool] = []
    box = TickBox(root, True, lambda: asked.append(True))

    box.invoke()

    assert asked == [True]
    assert box.ticked
    before = str(box.cget("image"))
    box.set_ticked(False)
    assert not box.ticked
    assert str(box.cget("image")) != before


def test_each_state_of_a_box_has_its_picture(root: tk.Tk) -> None:
    """Four of them, drawn once each and told apart."""
    names = [tick_image(root, on, enabled) for on in (True, False) for enabled in (True, False)]

    assert len(set(names)) == 4
    assert names == [
        tick_image(root, on, enabled) for on in (True, False) for enabled in (True, False)
    ]
    assert all(int(root.tk.call("image", "width", name)) > 0 for name in names)


def test_a_list_hands_out_striped_rows(window: tk.Toplevel) -> None:
    """Each cell takes any widget; the heading of a column is over it."""
    listed = RowList(window, Fonts(window), [Column("Name", 1), Column("Email", 2), Column()])
    listed.pack(fill="both", expand=True)

    rows = [listed.add_row() for _ in range(3)]
    cells = [tk.Label(rows[0].cell(column), text="x") for column in range(3)]
    for cell in cells:
        cell.pack()
    window.update()

    assert len(listed) == 3
    assert rows[0].surface == rows[2].surface != rows[1].surface
    first, second, _last = listed._head.winfo_children()
    assert abs(second.winfo_rootx() - cells[1].master.winfo_rootx()) <= 1
    assert first.winfo_rootx() < second.winfo_rootx()


def test_the_bar_is_there_only_when_something_does_not_fit(window: tk.Toplevel) -> None:
    """And what fits does not move under the wheel."""
    area = _filled(window, 2)
    assert not area.overflows
    assert not area.bar.winfo_manager()
    area.scroll(5)
    assert area.canvas.yview()[0] == 0

    for number in range(60):
        tk.Label(area.inner, text=f"More {number}").pack()
    window.update()

    assert area.overflows
    assert area.bar.winfo_manager()
    area.scroll(5)
    assert area.canvas.yview()[0] > 0


def test_a_list_drawn_again_stays_where_it_was(window: tk.Toplevel) -> None:
    """After an edit nobody has to look for the row they were on."""
    area = _filled(window, 80)
    area.scroll(20)
    positions = scroll_positions(window)
    assert positions[0] > 0
    area.destroy()

    again = _filled(window, 80)
    assert again.canvas.yview()[0] == 0
    restore_positions(window, positions)
    again.inner.event_generate("<Configure>")
    window.update()

    assert again.canvas.yview()[0] == pytest.approx(positions[0], abs=0.02)


def test_what_is_reached_with_the_keyboard_comes_into_sight(window: tk.Toplevel) -> None:
    """Tab goes down to a button that is below: the list follows, and comes back."""
    area = _filled(window, 80)
    lines = area.inner.winfo_children()

    def in_sight(widget: tk.Misc) -> bool:
        top = widget.winfo_rooty() - area.canvas.winfo_rooty()
        return top >= -1 and top + widget.winfo_height() <= area.canvas.winfo_height() + 1

    for line in (lines[70], lines[0]):
        assert not in_sight(line) or line is lines[0]
        area.reveal(line)
        window.update()
        assert in_sight(line)


def test_tags_go_on_to_another_line_when_they_do_not_fit(window: tk.Toplevel) -> None:
    """The row grows instead of cutting a name off."""
    tags = Tags(window, ["Alice", "Bob", "Charlie", "The Smiths"], Fonts(window))
    tags.pack()

    tags._arrange(1000)
    one_line = int(tags.cget("height"))
    tags._arrange(80)

    assert int(tags.cget("height")) >= 3 * one_line
    assert tags.texts == ["Alice", "Bob", "Charlie", "The Smiths"]


def test_a_tag_longer_than_the_line_says_that_it_goes_on(window: tk.Toplevel) -> None:
    """The name of a group can be a long one; with room again, it is whole again."""
    name = "The people from the office upstairs"
    tags = Tags(window, ["Bob", name], Fonts(window))
    shown = tags._tags[1]

    tags._arrange(90)
    assert str(shown.cget("text")).endswith("…")
    assert shown.winfo_reqwidth() <= 90

    tags._arrange(1000)
    assert shown.cget("text") == name


class People:
    """A list with a box, a name and a button in each row, which writes down what is done to it."""

    def __init__(self, window: tk.Toplevel, *names: str) -> None:
        self.done: list[tuple[str, str]] = []
        fonts = Fonts(window)
        self.list = RowList(window, fonts, [Column(), Column("Name", 1), Column()])
        self.list.pack(fill="both", expand=True)
        self.names: dict[str, tk.Label] = {}
        self.boxes: dict[str, TickBox] = {}
        self.buttons: dict[str, FlatButton] = {}
        for name in names:
            row = self.list.add_row()
            self.boxes[name] = TickBox(
                row.cell(0), True, self._note("box", name), surface=row.surface
            )
            self.names[name] = tk.Label(row.cell(1), text=name, bg=PALETTE[row.surface])
            self.buttons[name] = FlatButton(
                row.cell(2), "Remove", self._note("button", name), fonts, surface=row.surface
            )
            for widget in (self.boxes[name], self.names[name], self.buttons[name]):
                widget.pack()
            self.list.offer(
                row, name, self._note("open", name), self._note("tick", name),
                self._note("remove", name),
            )  # fmt: skip
        window.update()

    def _note(self, what: str, name: str) -> Callable[[], None]:
        return lambda: self.done.append((what, name))


@pytest.fixture
def people(root: tk.Tk, window: tk.Toplevel) -> People:
    """Three rows, with the shortcuts on, as in the window."""
    enable_shortcuts(root)
    return People(window, "Alice", "Bob", "Charlie")


def test_a_click_marks_the_row_the_keys_act_on(people: People) -> None:
    """In its own colour, the only one of the list."""
    first, second, _ = people.list.rows
    click(people.names["Alice"])
    assert picked_keys(people.list) == ["Alice"]
    assert str(people.names["Alice"].cget("bg")) == PALETTE["surface_hover"]

    click(people.names["Bob"])

    assert people.list.picked is second
    assert str(people.names["Alice"].cget("bg")) == PALETTE[first.surface] == PALETTE["surface"]
    assert str(people.names["Bob"].cget("bg")) == PALETTE["surface_hover"]
    assert people.done == [], "marking it does nothing to it"


def test_the_buttons_of_a_marked_row_keep_their_colour(people: People) -> None:
    """The colour of a button says what it does."""
    button = people.buttons["Bob"]
    before = str(button.cget("bg"))

    people.list.pick_key("Bob")
    assert str(button.cget("bg")) == before
    assert str(button.cget("highlightbackground")) == PALETTE["surface_hover"]

    people.list.pick(people.list.rows[0])
    assert str(button.cget("highlightbackground")) == PALETTE["stripe"]


def test_a_double_click_opens_a_row(people: People) -> None:
    """Anywhere on it but on its box and its button, which have their own job."""
    double_click(people.names["Bob"])
    assert people.done == [("open", "Bob")]

    people.done.clear()
    double_click(people.boxes["Bob"])
    double_click(people.buttons["Bob"])
    assert ("open", "Bob") not in people.done


def test_the_keys_act_on_the_marked_row(people: People) -> None:
    """Enter opens it, Space ticks it and Del removes it; the arrows go to another one."""
    click(people.names["Alice"])

    press(people.list, "Return", "space", "Down", "space", "Down", "Down", "Delete", "Up")

    assert people.done == [
        ("open", "Alice"), ("tick", "Alice"), ("tick", "Bob"), ("remove", "Charlie"),
    ]  # fmt: skip
    assert picked_keys(people.list) == ["Bob"]


def test_the_keys_do_nothing_with_no_row_marked(people: People) -> None:
    """Del never picks somebody by itself."""
    press(people.list, "Delete", "space", "Return")

    assert people.done == []
    press(people.list, "Down")
    assert picked_keys(people.list) == ["Alice"], "the arrows begin with the first one"


def test_enter_and_space_are_for_the_button_that_has_the_focus(people: People) -> None:
    """Not for its row as well: one key would do two things."""
    people.list.pick_key("Bob")

    press(people.buttons["Bob"], "Return", "space")
    assert people.done == [("button", "Bob"), ("button", "Bob")]

    people.done.clear()
    press(people.boxes["Bob"], "space")
    assert people.done == [("box", "Bob")]


def test_the_keys_work_when_nothing_has_the_focus(people: People, window: tk.Toplevel) -> None:
    """As after a list is drawn again: they arrive at the window itself."""
    press(window, "Delete")
    assert people.done == []

    people.list.pick_key("Bob")
    press(window, "space")

    assert people.done == [("tick", "Bob")]


def test_a_key_written_in_a_field_is_not_for_the_list(people: People, window: tk.Toplevel) -> None:
    """Deleting a letter must not delete a person."""
    people.list.pick_key("Bob")
    entry = tk.Entry(window)
    entry.pack()

    press(entry, "Delete", "space", "Return")

    assert people.done == []


def test_only_one_row_of_the_window_is_marked(people: People, window: tk.Toplevel) -> None:
    """With two lists in sight, it is clear which one Del would act on."""
    other = PickList(window)
    other.pack()
    row = RowList(other, Fonts(window), [Column("Name", 1)]).add_row()
    other.offer(row, "Family")

    people.list.pick_key("Alice")
    other.pick(row)
    assert people.list.picked is None
    assert str(people.names["Alice"].cget("bg")) == PALETTE["surface"]

    people.list.pick_key("Alice")
    assert other.picked is None


def test_a_row_allows_only_what_it_offers(people: People) -> None:
    """A draw of the history can be opened, not deleted."""
    row = people.list.rows[0]
    people.list.offer(row, "Alice", on_open=row.on_open)

    people.list.pick(row)
    press(people.list, "Delete", "space", "Return")

    assert people.done == [("open", "Alice")]
    assert len(people.list.rows) == 3


def test_the_marked_row_is_marked_again_when_the_list_is_drawn_again(
    root: tk.Tk, window: tk.Toplevel
) -> None:
    """By who it is about, not by its place; and somebody who is gone leaves nobody marked."""
    enable_shortcuts(root)
    before = People(window, "Alice", "Bob", "Charlie")
    before.list.pick_key("Bob")
    kept = picked_keys(window)
    before.list.destroy()

    again = People(window, "Bob", "Charlie")
    restore_picked(window, kept)
    assert picked_keys(window) == ["Bob"]
    again.list.destroy()

    People(window, "Alice", "Charlie")
    restore_picked(window, kept)
    assert picked_keys(window) == [""]


def test_the_arrows_bring_the_row_into_sight(root: tk.Tk, window: tk.Toplevel) -> None:
    """In a long list the marked row is never one that cannot be seen."""
    enable_shortcuts(root)
    people = People(window, *(f"Person {number}" for number in range(40)))
    people.list.pick_key("Person 0")
    area = people.list.area
    assert area.canvas.yview()[0] == 0

    press(people.list, *["Down"] * 39)
    window.update()

    assert picked_keys(window) == ["Person 39"]
    assert area.canvas.yview()[1] == pytest.approx(1, abs=0.05)
