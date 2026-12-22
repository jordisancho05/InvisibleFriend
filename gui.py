"""Launcher for the window from the project root.

Equivalent to `python -m invisible_friend.gui` and the `invisible-friend-gui`
script (on Windows, `pythonw gui.py` opens it without a console):

    python gui.py
"""

import sys

from invisible_friend.gui.app import main

if __name__ == "__main__":
    sys.exit(main())
