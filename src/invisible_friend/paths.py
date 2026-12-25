"""Where the application keeps its files, per operating system.

Configuration (``settings.yaml`` plus the ``.env`` holding the sender's
credentials), data (the latest draw and the dated history) and logs live in the
standard per-user folders, the way installed programs do:

- Windows: configuration in ``%APPDATA%\\InvisibleFriend`` (roaming), data and
  logs in ``%LOCALAPPDATA%\\InvisibleFriend``.
- macOS: ``~/Library/Application Support/InvisibleFriend``, logs in
  ``~/Library/Logs/InvisibleFriend``.
- Linux and other Unix systems: the XDG base directories (``~/.config``,
  ``~/.local/share`` and ``~/.local/state`` by default), under ``invisible-friend``.

``INVISIBLE_FRIEND_HOME`` replaces all of them with one folder holding
``config/``, ``data/`` and ``logs/``: the test suite points it at a temporary
directory, and it also allows a portable install.

Resolving a path never creates anything: whoever writes a file creates its
parent folder first.
"""

import os
import shutil
import stat
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

APP_NAME = "InvisibleFriend"
APP_SLUG = "invisible-friend"
HOME_ENV = "INVISIBLE_FRIEND_HOME"

SETTINGS_FILENAME = "settings.yaml"
ENV_FILENAME = ".env"

# Where a checkout kept these files before the app folders existed, relative to
# the project folder.
LEGACY_SETTINGS = Path("config") / SETTINGS_FILENAME
LEGACY_ENV = Path(ENV_FILENAME)


@dataclass(frozen=True)
class AppPaths:
    """The three folders the app uses, and the files inside them."""

    config_dir: Path
    data_dir: Path
    log_dir: Path

    @property
    def settings_file(self) -> Path:
        """Participants, restrictions, gift details and language."""
        return self.config_dir / SETTINGS_FILENAME

    @property
    def env_file(self) -> Path:
        """The sender's Gmail address and app password."""
        return self.config_dir / ENV_FILENAME

    @property
    def history_dir(self) -> Path:
        """The history root: one folder per event, one dated JSON per real send."""
        return self.data_dir / "history"

    def event_history_dir(self, event_id: str) -> Path:
        """One event's history folder."""
        return self.history_dir / event_id

    def draw_file(self, event_id: str) -> Path:
        """The JSON an event's last run wrote, simulated or not."""
        return self.data_dir / "draws" / f"{event_id}.json"

    def wishes_file(self, event_id: str) -> Path:
        """The JSON with what an event's people asked for."""
        return self.data_dir / "wishes" / f"{event_id}.json"


def _absolute(value: str | None) -> Path | None:
    """An XDG variable counts only when it holds an absolute path, as the spec says.

    XDG paths are POSIX paths, so they are judged as such whatever OS runs the
    check (on Windows "/cfg" has no drive and would not count as absolute).
    """
    if value and PurePosixPath(value).is_absolute():
        return Path(value)
    return None


def app_paths(
    platform: str | None = None,
    environ: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> AppPaths:
    """
    Resolve the app folders for this user and operating system.

    Args:
        platform: The ``sys.platform`` value to resolve for (the running one by default)
        environ: The environment to read (``os.environ`` by default)
        home: The user's home folder (``Path.home()`` by default)

    Returns:
        The configuration, data and log folders
    """
    env = os.environ if environ is None else environ
    override = env.get(HOME_ENV)
    if override:
        root = Path(override)
        return AppPaths(root / "config", root / "data", root / "logs")

    system = sys.platform if platform is None else platform
    user_home = Path.home() if home is None else home

    if system == "win32":
        roaming = Path(env.get("APPDATA") or user_home / "AppData" / "Roaming") / APP_NAME
        local = Path(env.get("LOCALAPPDATA") or user_home / "AppData" / "Local") / APP_NAME
        return AppPaths(roaming, local, local / "logs")

    if system == "darwin":
        support = user_home / "Library" / "Application Support" / APP_NAME
        return AppPaths(support, support, user_home / "Library" / "Logs" / APP_NAME)

    config = _absolute(env.get("XDG_CONFIG_HOME")) or user_home / ".config"
    data = _absolute(env.get("XDG_DATA_HOME")) or user_home / ".local" / "share"
    state = _absolute(env.get("XDG_STATE_HOME")) or user_home / ".local" / "state"
    return AppPaths(config / APP_SLUG, data / APP_SLUG, state / APP_SLUG / "logs")


def restrict_to_owner(path: Path) -> None:
    """Make a file readable and writable by its owner only.

    A no-op on Windows, where the per-user AppData folder already keeps other
    accounts out.
    """
    if os.name != "nt":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def migrate_legacy_files(paths: AppPaths, project_dir: Path) -> list[Path]:
    """
    Copy the files a checkout kept in the project folder into the app folder, once.

    ``config/settings.yaml`` and ``.env`` used to live in the project folder. When
    the app folder has no copy of one yet and ``project_dir`` has it, it is copied:
    never moved, and never over a file that already exists.

    Args:
        paths: The app folders
        project_dir: The folder to look in, normally the current directory

    Returns:
        The files written in the app folder
    """
    copied: list[Path] = []
    pairs = (
        (project_dir / LEGACY_SETTINGS, paths.settings_file),
        (project_dir / LEGACY_ENV, paths.env_file),
    )
    for legacy, target in pairs:
        if target.exists() or not legacy.is_file():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(legacy, target)
        if target == paths.env_file:
            restrict_to_owner(target)
        copied.append(target)
    return copied
