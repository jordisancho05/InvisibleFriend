"""Tests for the per-OS app folders and the one-off copy of the legacy files."""

import os
import stat
from pathlib import Path

import pytest

from invisible_friend.paths import (
    APP_NAME,
    APP_SLUG,
    HOME_ENV,
    AppPaths,
    app_paths,
    migrate_legacy_files,
)

HOME = Path("/home/alice")


def test_windows_keeps_the_config_roaming_and_the_data_local() -> None:
    """Settings follow the user (Roaming); draws and logs stay on the machine (Local)."""
    env = {"APPDATA": r"C:\Users\Alice\Roaming", "LOCALAPPDATA": r"C:\Users\Alice\Local"}

    paths = app_paths("win32", env, HOME)

    assert paths.config_dir == Path(env["APPDATA"]) / APP_NAME
    assert paths.data_dir == Path(env["LOCALAPPDATA"]) / APP_NAME
    assert paths.log_dir == Path(env["LOCALAPPDATA"]) / APP_NAME / "logs"


def test_windows_without_the_appdata_variables_falls_back_to_the_home() -> None:
    """A stripped environment still lands in the user's AppData."""
    paths = app_paths("win32", {}, HOME)

    assert paths.config_dir == HOME / "AppData" / "Roaming" / APP_NAME
    assert paths.data_dir == HOME / "AppData" / "Local" / APP_NAME


def test_macos_uses_application_support_and_library_logs() -> None:
    """The two folders macOS reserves for app data and app logs."""
    paths = app_paths("darwin", {}, HOME)

    assert paths.config_dir == HOME / "Library" / "Application Support" / APP_NAME
    assert paths.data_dir == paths.config_dir
    assert paths.log_dir == HOME / "Library" / "Logs" / APP_NAME


def test_linux_defaults_to_the_xdg_folders() -> None:
    """~/.config, ~/.local/share and ~/.local/state when the XDG variables are unset."""
    paths = app_paths("linux", {}, HOME)

    assert paths.config_dir == HOME / ".config" / APP_SLUG
    assert paths.data_dir == HOME / ".local" / "share" / APP_SLUG
    assert paths.log_dir == HOME / ".local" / "state" / APP_SLUG / "logs"


def test_linux_honours_the_xdg_variables() -> None:
    """A user who moved their XDG folders gets them respected."""
    env = {"XDG_CONFIG_HOME": "/cfg", "XDG_DATA_HOME": "/data", "XDG_STATE_HOME": "/state"}

    paths = app_paths("linux", env, HOME)

    assert paths.config_dir == Path("/cfg") / APP_SLUG
    assert paths.data_dir == Path("/data") / APP_SLUG
    assert paths.log_dir == Path("/state") / APP_SLUG / "logs"


def test_linux_ignores_a_relative_xdg_variable() -> None:
    """The XDG spec says a relative path is invalid and must be ignored."""
    paths = app_paths("linux", {"XDG_CONFIG_HOME": "relative/dir"}, HOME)

    assert paths.config_dir == HOME / ".config" / APP_SLUG


def test_the_home_override_puts_everything_in_one_folder(tmp_path: Path) -> None:
    """INVISIBLE_FRIEND_HOME wins on every OS: tests and portable installs use it."""
    paths = app_paths("win32", {HOME_ENV: str(tmp_path)}, HOME)

    assert paths == AppPaths(tmp_path / "config", tmp_path / "data", tmp_path / "logs")


def test_each_file_lives_in_its_folder(tmp_path: Path) -> None:
    """Settings and credentials with the config; the draws with the data."""
    paths = AppPaths(tmp_path / "c", tmp_path / "d", tmp_path / "l")

    assert paths.settings_file == tmp_path / "c" / "settings.yaml"
    assert paths.env_file == tmp_path / "c" / ".env"
    assert paths.draw_file("reyes") == tmp_path / "d" / "draws" / "reyes.json"
    assert paths.event_history_dir("reyes") == tmp_path / "d" / "history" / "reyes"
    assert paths.history_dir == tmp_path / "d" / "history"
    assert paths.wishes_file("reyes") == tmp_path / "d" / "wishes" / "reyes.json"


def test_resolving_the_folders_creates_nothing(tmp_path: Path) -> None:
    """Asking where the files go has no side effect on the disk."""
    app_paths("linux", {}, tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_the_suite_never_points_at_the_real_folders() -> None:
    """The autouse fixture redirects every test to a temporary folder."""
    assert app_paths().config_dir == Path(os.environ[HOME_ENV]) / "config"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    """A checkout with the settings and the .env where they used to live."""
    folder = tmp_path / "project"
    (folder / "config").mkdir(parents=True)
    (folder / "config" / "settings.yaml").write_text("participants: []\n", encoding="utf-8")
    (folder / ".env").write_text("MAILSENDER=sender@example.com\n", encoding="utf-8")
    return folder


@pytest.fixture
def app_folders(tmp_path: Path) -> AppPaths:
    """Empty app folders."""
    root = tmp_path / "app"
    return AppPaths(root / "config", root / "data", root / "logs")


def test_migration_copies_the_legacy_files_once(project: Path, app_folders: AppPaths) -> None:
    """Copied, not moved, and a second run has nothing left to do."""
    copied = migrate_legacy_files(app_folders, project)

    assert copied == [app_folders.settings_file, app_folders.env_file]
    assert app_folders.settings_file.read_text(encoding="utf-8") == "participants: []\n"
    assert (project / ".env").exists(), "the original stays in the project"
    assert migrate_legacy_files(app_folders, project) == []


def test_migration_never_overwrites_the_app_copy(project: Path, app_folders: AppPaths) -> None:
    """Once the app folder has its own settings, the project's are ignored."""
    app_folders.config_dir.mkdir(parents=True)
    app_folders.settings_file.write_text("participants: [kept]\n", encoding="utf-8")

    migrate_legacy_files(app_folders, project)

    assert app_folders.settings_file.read_text(encoding="utf-8") == "participants: [kept]\n"


def test_migration_without_legacy_files_does_nothing(tmp_path: Path, app_folders: AppPaths) -> None:
    """A fresh install has nothing to copy and creates no folder."""
    assert migrate_legacy_files(app_folders, tmp_path) == []
    assert not app_folders.config_dir.exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX file permissions")
def test_the_copied_env_is_readable_by_its_owner_only(project: Path, app_folders: AppPaths) -> None:
    """The credentials do not become world-readable on the way."""
    migrate_legacy_files(app_folders, project)

    assert stat.S_IMODE(app_folders.env_file.stat().st_mode) == 0o600
