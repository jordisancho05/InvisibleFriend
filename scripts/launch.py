"""Open the window, preparing the app the first time.

`run.bat`, `run.sh` and `run.command` find a suitable Python and hand over to this script, so the
three behave the same. It uses the standard library only: nothing is installed yet when it runs.

    python scripts/launch.py
"""

import os
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VENV_DIR = ROOT / ".venv"

# Seconds a window that fails to start has to say so; one that lasts longer is open.
STARTUP_SECONDS = 2

# Run by the environment's own Python from ROOT, with the project's version as its argument. It
# fails when a dependency is missing, when the app was updated since it was installed (it may need
# other dependencies) and when the folder was moved or copied (the install points at the old one).
READY_CHECK = """
import importlib.metadata, os, sys
import dotenv, yaml
import invisible_friend
installed = os.path.dirname(invisible_friend.__file__)
same_folder = os.path.samefile(installed, os.path.join("src", "invisible_friend"))
same_version = importlib.metadata.version("invisible-friend") == sys.argv[1]
sys.exit(not (same_folder and same_version))
"""


def venv_python(windowed: bool = False) -> Path:
    """The environment's interpreter; `windowed` is the one without a console, on Windows."""
    if os.name == "nt":
        return VENV_DIR / "Scripts" / ("pythonw.exe" if windowed else "python.exe")
    return VENV_DIR / "bin" / "python"


def project_version() -> str:
    """The version in `pyproject.toml`, its single source of truth."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return str(pyproject["project"]["version"])


def _succeeds(code: str, *args: str) -> bool:
    """Whether the environment's Python runs `code` without failing."""
    try:
        result = subprocess.run(
            [str(venv_python()), "-c", code, *args], cwd=ROOT, capture_output=True, check=False
        )
    except OSError:
        return False
    return result.returncode == 0


def is_ready() -> bool:
    """Whether this folder's app, in its current version, is installed in the environment."""
    return _succeeds(READY_CHECK, project_version())


def prepare() -> None:
    """Create the environment if it is missing or broken, and install the app in it."""
    if not _succeeds("pass"):
        # An environment whose Python no longer starts (it was uninstalled) is made again.
        clear = ["--clear"] if (VENV_DIR / "pyvenv.cfg").is_file() else []
        subprocess.run([sys.executable, "-m", "venv", *clear, str(VENV_DIR)], check=True)
    python = str(venv_python())
    if not _succeeds("import pip"):
        subprocess.run([python, "-m", "ensurepip"], check=True)
    pip_install = [python, "-m", "pip", "install", "--quiet", "--disable-pip-version-check"]
    subprocess.run([*pip_install, "--editable", str(ROOT)], cwd=ROOT, check=True)


def open_window() -> bool:
    """Start the window on its own, so it outlives the console. False if it closes with an error."""
    process = subprocess.Popen(
        [str(venv_python(windowed=True)), "gui.py"],
        cwd=ROOT,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        return process.wait(timeout=STARTUP_SECONDS) == 0
    except subprocess.TimeoutExpired:
        return True


def main() -> int:
    """Prepare whatever is missing and open the window."""
    try:
        if not is_ready():
            print("Preparing the app. It is done once, needs Internet and may take a minute...")
            sys.stdout.flush()
            prepare()
    except (OSError, subprocess.CalledProcessError) as e:
        # A step that failed has printed its own error; its long command line would only bury it.
        reason = "." if isinstance(e, subprocess.CalledProcessError) else f": {e}"
        print(f"\n  X   The app could not be prepared{reason}")
        print("      Check your Internet connection and try again.")
        return 1

    print("Opening the window...")
    if not open_window():
        print("\n  X   The window closed with an error. To see it, run from this folder:")
        print(f"      {venv_python().relative_to(ROOT)} gui.py")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
