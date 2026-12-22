#!/usr/bin/env bash
# =============================================================================
#  Build the Invisible Friend app locally, after the same checks the release
#  runs.
#
#  Mirrors .github/workflows/release.yml:
#    1. Checks the interpreter
#    2. Reads the version from pyproject.toml
#    3. ruff check .
#    4. pytest
#    5. One-file build -> dist/InvisibleFriend
#    6. One-dir build  -> dist/InvisibleFriend/
#    7. Zips the one-dir -> dist/InvisibleFriend-v<version>-onedir.zip
#
#  When lint or tests fail nothing is built: the release would refuse it too.
#  Needs the build tools once: pip install -e ".[dev,build]"
#
#  IMPORTANT: PyInstaller does not cross-compile. On Linux or macOS this script
#  produces a NATIVE binary for that platform, not a Windows .exe. The .exe
#  published in the releases is built on a Windows runner.
#
#  Usage:
#    ./build-local.sh                  checks, then builds both artifacts
#    ./build-local.sh --one-file       only the one-file binary
#    ./build-local.sh --skip-checks    no lint and no tests (quick iterations)
#
#  The PyInstaller flags must match PYI_COMMON in .github/workflows/release.yml,
#  build-local.ps1 and build-local.bat
# =============================================================================

set -euo pipefail

# Always run from the project root, wherever the script is called from
cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")"

APP_NAME="InvisibleFriend"
ENTRY="gui.py"
SKIP_CHECKS=0
ONE_FILE_ONLY=0

usage() {
    cat <<EOF
Usage: ./build-local.sh [--skip-checks] [--one-file]

  --skip-checks   Skip lint and tests (the release would run them)
  --one-file      Build only the binary, without the one-dir + zip
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --skip-checks) SKIP_CHECKS=1; shift ;;
        --one-file)    ONE_FILE_ONLY=1; shift ;;
        -h|--help)     usage; exit 0 ;;
        *) echo "  X   Unknown option: $1"; usage; exit 1 ;;
    esac
done

# Colours only when the output is a terminal (no garbage when redirected to a file)
if [ -t 1 ]; then
    C_CYAN=$'\033[36m'; C_GREEN=$'\033[32m'; C_YELLOW=$'\033[33m'
    C_RED=$'\033[31m'; C_GRAY=$'\033[90m'; C_OFF=$'\033[0m'
else
    C_CYAN=""; C_GREEN=""; C_YELLOW=""; C_RED=""; C_GRAY=""; C_OFF=""
fi

step_msg()  { printf '\n%s[%d/%d] %s%s\n' "$C_CYAN" "$1" "$2" "$3" "$C_OFF"; }
ok_msg()    { printf '  %sOK%s  %s\n' "$C_GREEN" "$C_OFF" "$1"; }
warn_msg()  { printf '  %s!%s   %s\n' "$C_YELLOW" "$C_OFF" "$1"; }
stop_build() {
    printf '\n  %sX%s   %s\n' "$C_RED" "$C_OFF" "$1"
    printf '      %sBuild cancelled: the release would reject these changes.%s\n' "$C_RED" "$C_OFF"
    printf '      %s(use --skip-checks to build the binary anyway)%s\n' "$C_GRAY" "$C_OFF"
    exit 1
}

# The --add-data separator is ':' on Linux/macOS and ';' on Windows (Git Bash included),
# where the binary also gets the .exe extension.
case "$(uname -s)" in
    MINGW*|MSYS*|CYGWIN*) ADD_LOCALES="src/invisible_friend/locales;invisible_friend/locales"; BIN_NAME="$APP_NAME.exe"; IS_WINDOWS=1 ;;
    *)                    ADD_LOCALES="src/invisible_friend/locales:invisible_friend/locales"; BIN_NAME="$APP_NAME"; IS_WINDOWS=0 ;;
esac

PYI_COMMON=(
    --noconfirm --clean --windowed
    --name "$APP_NAME"
    --paths src
    --add-data "$ADD_LOCALES"
    --exclude-module PyInstaller
    --exclude-module pytest
    --exclude-module setuptools
    --exclude-module numpy
    --exclude-module matplotlib
    --exclude-module pandas
    --exclude-module scipy
    --exclude-module PyQt5
    --exclude-module PyQt6
    --exclude-module PySide2
    --exclude-module PySide6
    --exclude-module IPython
    --exclude-module jupyter
    --exclude-module notebook
)

# The executable's icon. Optional, skipped if missing; regenerate with scripts/make_icon.py
[ -f "assets/icon.ico" ] && PYI_COMMON+=(--icon "assets/icon.ico")

TOTAL=5
[ "$SKIP_CHECKS" -eq 1 ] && TOTAL=$((TOTAL - 2))
[ "$ONE_FILE_ONLY" -eq 1 ] && TOTAL=$((TOTAL - 1))
STEP=0

printf '\n=== Local build: %s ===\n' "$APP_NAME"
printf '%sMirrors .github/workflows/release.yml%s\n' "$C_GRAY" "$C_OFF"

# --- 1. Interpreter -----------------------------------------------------------
STEP=$((STEP + 1))
step_msg "$STEP" "$TOTAL" "Checking the Python interpreter"

if ! command -v python >/dev/null 2>&1; then
    stop_build "python was not found in the PATH. Activate the environment: source .venv/bin/activate"
fi

PY_VERSION=$(python -c "import sys;print(sys.version.split()[0])")
PY_ARCH=$(python -c "import platform;print(platform.architecture()[0])")
printf '      Python %s %s (%s)\n' "$PY_VERSION" "$PY_ARCH" "$(uname -s)"

case "$PY_VERSION" in
    3.12*) ;;
    *) warn_msg "The release is built with Python 3.12; this binary may differ from the published one." ;;
esac

if [ "$IS_WINDOWS" -eq 0 ]; then
    warn_msg "PyInstaller does not cross-compile: this builds a $(uname -s) binary,"
    printf '      %snot the Windows .exe the releases publish.%s\n' "$C_GRAY" "$C_OFF"
    if ! python -c "import tkinter" >/dev/null 2>&1; then
        stop_build "This Python has no Tkinter. Install it first (e.g. sudo apt install python3-tk)."
    fi
fi

if ! python -m PyInstaller --version >/dev/null 2>&1; then
    printf '  %sX%s   PyInstaller is not installed. Install the build tools once:\n' "$C_RED" "$C_OFF"
    printf '        %spip install -e ".[dev,build]"%s\n' "$C_CYAN" "$C_OFF"
    exit 1
fi

VERSION=$(python -c "import tomllib,pathlib;print(tomllib.loads(pathlib.Path('pyproject.toml').read_text(encoding='utf-8'))['project']['version'])")
printf '      Project version: %s\n' "$VERSION"

# --- 2 and 3. Checks ----------------------------------------------------------
if [ "$SKIP_CHECKS" -eq 1 ]; then
    printf '\n'
    warn_msg "--skip-checks: lint and tests skipped (the release would run them)"
else
    STEP=$((STEP + 1))
    step_msg "$STEP" "$TOTAL" "Lint (ruff check .)"
    if ! python -m ruff check .; then
        stop_build "Lint failed."
    fi
    ok_msg "No lint errors"

    STEP=$((STEP + 1))
    step_msg "$STEP" "$TOTAL" "Tests (pytest)"
    if ! python -m pytest -q; then
        stop_build "Tests failed."
    fi
    ok_msg "Suite green"
fi

# Start clean, so the result never mixes leftovers of an earlier build
rm -rf dist build
[ -d dist ] && stop_build "dist/ could not be emptied: a file is in use."

# --- 4. One-file build --------------------------------------------------------
STEP=$((STEP + 1))
step_msg "$STEP" "$TOTAL" "Building the one-file binary"
if ! build_log=$(python -m PyInstaller "${PYI_COMMON[@]}" --onefile "$ENTRY" 2>&1); then
    printf '%s\n' "$build_log" | tail -n 30 | sed "s/^/      /"
    stop_build "PyInstaller failed in the one-file build."
fi
[ -f "dist/$BIN_NAME" ] || stop_build "dist/$BIN_NAME was not produced"
ok_msg "dist/$BIN_NAME ($(du -h "dist/$BIN_NAME" | cut -f1))"

# --- 5. One-dir build + zip ---------------------------------------------------
if [ "$ONE_FILE_ONLY" -eq 0 ]; then
    # Set the one-file aside: both builds use dist/ and the second would overwrite it
    keep=$(mktemp -d)
    mv "dist/$BIN_NAME" "$keep/"
    rm -rf dist build

    STEP=$((STEP + 1))
    step_msg "$STEP" "$TOTAL" "Building the one-dir binary + zip"
    if ! build_log=$(python -m PyInstaller "${PYI_COMMON[@]}" --onedir "$ENTRY" 2>&1); then
        printf '%s\n' "$build_log" | tail -n 30 | sed "s/^/      /"
        stop_build "PyInstaller failed in the one-dir build."
    fi

    zip_path="dist/$APP_NAME-v$VERSION-onedir.zip"
    if command -v zip >/dev/null 2>&1; then
        (cd "dist/$APP_NAME" && zip -qr "../../$zip_path" .)
    else
        # Without the 'zip' binary the standard library does it
        python -c "import shutil,sys; shutil.make_archive(sys.argv[1], 'zip', sys.argv[2])" \
            "dist/$APP_NAME-v$VERSION-onedir" "dist/$APP_NAME"
    fi
    ok_msg "$zip_path ($(du -h "$zip_path" | cut -f1))"

    # Put the one-file back next to the zip
    mv "$keep/$BIN_NAME" "dist/$BIN_NAME"
    rmdir "$keep"
fi

rm -rf build
rm -f "$APP_NAME.spec"

# --- Summary ------------------------------------------------------------------
printf '\n%s=== Done ===%s\n' "$C_GREEN" "$C_OFF"
du -sh dist/* | sed 's/^/  /'

printf '\nTry it with:\n'
printf '  %s./dist/%s%s\n\n' "$C_CYAN" "$BIN_NAME" "$C_OFF"
printf '%sThe app keeps its data in the per-user app folders, not next to the binary.%s\n' "$C_GRAY" "$C_OFF"
printf '%sdist/ and build/ are in .gitignore: they are never committed.%s\n\n' "$C_GRAY" "$C_OFF"
