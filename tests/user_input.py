"""What somebody does with the mouse and the keyboard, for the tests of the window.

Tk only delivers a click to a window that can be seen, and a key to the one that has the
focus of the whole desktop: a test must not depend on either, nor get in the way of whoever
is working on it. So these run what each thing is bound to, tag by tag, as Tk would.
"""

import re
import tkinter as tk


def click(widget: tk.Misc) -> None:
    """Press and release the mouse on a widget."""
    _do(widget, "<Button-1>")
    _do(widget, "<ButtonRelease-1>")


def double_click(widget: tk.Misc) -> None:
    """Two clicks in a row; the first one may leave the widget gone."""
    click(widget)
    _do(widget, "<Double-Button-1>", "<Button-1>")
    _do(widget, "<Double-ButtonRelease-1>", "<ButtonRelease-1>")


def press(widget: tk.Misc, *keys: str) -> None:
    """Press some keys, by their Tk names, while a widget has the focus."""
    for key in keys:
        _do(widget, f"<{key}>", key=key)


def _do(widget: tk.Misc, *events: str, key: str = "??") -> None:
    """Run, for each tag of a widget, the first of those events that it is bound to."""
    if not widget.winfo_exists():
        return
    values = {"%K": key, "%W": str(widget), "%%": "%"}
    for tag in widget.bindtags():
        bound = (str(widget.tk.call("bind", tag, event)) for event in events)
        script = next(filter(None, bound), "")
        if not script:
            continue
        script = re.sub("%.", lambda found: values.get(found.group(), "0"), script)
        # A binding that ends in "break" keeps the event from the tags after it.
        stopped = widget.tk.eval(f"set stop 1; foreach once 1 {{{script}\nset stop 0}}; set stop")
        if int(stopped) or not widget.winfo_exists():
            break
