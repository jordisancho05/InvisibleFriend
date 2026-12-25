"""Tests for the lists made of widgets: rows, boxes to tick, tags and scrolling.

They need a display and skip themselves without one, like `test_gui_app.py`.
"""

import tkinter as tk
from collections.abc import Iterator

import pytest

from invisible_friend.gui.lists import (
    Column,
    RowList,
    ScrollArea,
    Tags,
    TickBox,
    restore_positions,
    scroll_positions,
)
from invisible_friend.gui.theme import Fonts, apply_ttk_styles, tick_image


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
