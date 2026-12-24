#!/usr/bin/env bash
# =============================================================================
#  Open Invisible Friend on Linux or macOS: ./run.sh (or bash run.sh)
#
#  Finds Python 3.11 or higher and says how to install it when there is none;
#  then scripts/launch.py prepares the app the first time and opens the window.
#  On macOS, run.command does the same with a double click. Windows: run.bat
#
#  Kept to what bash 3.2 understands: it is the one macOS ships.
# =============================================================================

set -u

fail() {
    # A terminal opened by a double click would close before anyone reads it
    if [ -t 0 ]; then
        echo
        read -r -p "Press Enter to close... " _
    fi
    exit 1
}

# Everything the app needs from Python. Linux packages Tkinter and venv apart.
suits() {
    "$1" -c 'import sys, ensurepip, tkinter, venv; sys.exit(sys.version_info < (3, 11))' \
        >/dev/null 2>&1
}

find_python() {
    local name path
    for name in python3 python3.14 python3.13 python3.12 python3.11 python \
        /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
        /opt/homebrew/bin/python3 /usr/local/bin/python3; do
        path="$(command -v "$name")" || continue
        # macOS's own is too old, and without the developer tools it opens an installer
        if [ "$(uname -s)" = "Darwin" ] && [ "$path" = "/usr/bin/python3" ]; then
            continue
        fi
        if suits "$path"; then
            echo "$path"
            return 0
        fi
    done
    return 1
}

how_to_install() {
    echo
    echo "  X   Invisible Friend needs Python 3.11 or higher, with Tkinter and venv."
    if [ "$(uname -s)" = "Darwin" ]; then
        echo "      Install it from https://www.python.org/downloads/ and try again."
    elif command -v apt >/dev/null; then
        echo "      Install it and try again:  sudo apt install python3 python3-venv python3-tk"
    elif command -v dnf >/dev/null; then
        echo "      Install it and try again:  sudo dnf install python3 python3-tkinter"
    elif command -v pacman >/dev/null; then
        echo "      Install it and try again:  sudo pacman -S python tk"
    elif command -v zypper >/dev/null; then
        echo "      Install it and try again:  sudo zypper install python3 python3-tk"
    else
        echo "      Install it with your system's package manager and try again."
    fi
}

cd "$(dirname "${BASH_SOURCE[0]}")" || fail

if [ ! -f scripts/launch.py ]; then
    echo "  X   Some files are missing. Extract the whole .zip to a folder and try again."
    fail
fi

if ! python="$(find_python)"; then
    how_to_install
    fail
fi

"$python" scripts/launch.py || fail
