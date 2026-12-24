"""Tests for scripts/launch.py, what run.bat, run.sh and run.command hand over to.

Nothing is installed and no window opens: every process it would start is recorded instead.
"""

import importlib.metadata
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parent.parent


class FakeProcesses:
    """Stands in for `subprocess.run`: records each command and fails the chosen ones."""

    def __init__(self) -> None:
        self.commands: list[list[str]] = []
        self.failing: list[str] = []

    def run(self, command, check=False, **_kwargs):
        self.commands.append(command)
        code = int(any(text in command for text in self.failing))
        if check and code:
            raise subprocess.CalledProcessError(code, command)
        return subprocess.CompletedProcess(command, code)

    def ran(self, *words: str) -> list[list[str]]:
        """The commands that hold every one of `words` as an argument."""
        return [c for c in self.commands if all(word in c for word in words)]


@pytest.fixture
def launch(tmp_path, monkeypatch) -> ModuleType:
    """The script as a module, with its environment in a temporary folder."""
    spec = importlib.util.spec_from_file_location("launch", ROOT / "scripts" / "launch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "VENV_DIR", tmp_path / ".venv")
    return module


@pytest.fixture
def processes(launch, monkeypatch) -> FakeProcesses:
    fake = FakeProcesses()
    monkeypatch.setattr(launch.subprocess, "run", fake.run)
    return fake


@pytest.fixture
def window(launch, monkeypatch) -> list[bool]:
    """Records each time the window is opened, without opening it."""
    opened: list[bool] = []
    monkeypatch.setattr(launch, "open_window", lambda: opened.append(True) or True)
    return opened


class TestPrepare:
    def test_ready_app_opens_without_installing(self, launch, processes, window):
        assert launch.main() == 0

        assert window == [True]
        assert not processes.ran("venv")
        assert not processes.ran("install")

    def test_first_run_creates_the_environment_and_installs_the_app(
        self, launch, processes, window
    ):
        processes.failing = [launch.READY_CHECK, "pass"]

        assert launch.main() == 0

        assert processes.ran(sys.executable, "venv", str(launch.VENV_DIR))
        assert not processes.ran("--clear")
        assert processes.ran("pip", "install", "--editable", str(ROOT))
        assert window == [True]

    def test_environment_whose_python_is_gone_is_made_again(self, launch, processes, window):
        launch.VENV_DIR.mkdir()
        (launch.VENV_DIR / "pyvenv.cfg").touch()
        processes.failing = [launch.READY_CHECK, "pass"]

        launch.main()

        assert processes.ran("venv", "--clear")

    def test_working_environment_is_updated_and_never_remade(self, launch, processes, window):
        """It may be a developer's, with tools that must not be lost."""
        processes.failing = [launch.READY_CHECK]

        launch.main()

        assert not processes.ran("venv")
        assert not processes.ran("ensurepip")
        assert processes.ran("pip", "install")

    def test_missing_pip_is_added(self, launch, processes, window):
        processes.failing = [launch.READY_CHECK, "import pip"]

        launch.main()

        assert processes.ran("ensurepip")
        assert not processes.ran("venv")

    def test_failed_install_is_explained_and_opens_nothing(self, launch, processes, window, capsys):
        processes.failing = [launch.READY_CHECK, "install"]

        assert launch.main() == 1

        assert window == []
        assert "Check your Internet connection" in capsys.readouterr().out


class TestIsReady:
    """The check itself, run for real by this Python."""

    @pytest.fixture(autouse=True)
    def this_python(self, launch, monkeypatch):
        monkeypatch.setattr(launch, "venv_python", lambda windowed=False: Path(sys.executable))

    def test_installed_app(self, launch):
        try:
            installed = importlib.metadata.version("invisible-friend")
        except importlib.metadata.PackageNotFoundError:
            pytest.skip("the project is not installed: pip install -e .")
        if installed != launch.project_version():
            pytest.skip("installed before the last version bump")

        assert launch.is_ready()

    def test_updated_app(self, launch, monkeypatch):
        monkeypatch.setattr(launch, "project_version", lambda: "0.0.0")

        assert not launch.is_ready()

    def test_moved_folder(self, launch, monkeypatch, tmp_path):
        version = launch.project_version()
        (tmp_path / "src" / "invisible_friend").mkdir(parents=True)
        monkeypatch.setattr(launch, "ROOT", tmp_path)
        monkeypatch.setattr(launch, "project_version", lambda: version)

        assert not launch.is_ready()


def test_no_environment_yet(launch):
    assert not launch.is_ready()


class TestOpenWindow:
    @pytest.mark.parametrize(("code", "opened"), [(0, True), (1, False)])
    def test_window_that_closes_at_once(self, launch, monkeypatch, code, opened):
        class Closed:
            def wait(self, timeout):
                return code

        monkeypatch.setattr(launch.subprocess, "Popen", lambda *_args, **_kwargs: Closed())

        assert launch.open_window() is opened

    def test_window_that_stays_open(self, launch, monkeypatch):
        class Open:
            def wait(self, timeout):
                raise subprocess.TimeoutExpired("gui.py", timeout)

        monkeypatch.setattr(launch.subprocess, "Popen", lambda *_args, **_kwargs: Open())

        assert launch.open_window()

    def test_failure_says_how_to_see_the_error(self, launch, processes, monkeypatch, capsys):
        monkeypatch.setattr(launch, "VENV_DIR", launch.ROOT / ".venv")
        monkeypatch.setattr(launch, "open_window", lambda: False)

        assert launch.main() == 1

        assert "gui.py" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["run.bat", "run.sh"])
def test_launchers_ask_for_the_python_the_project_needs(launch, name):
    pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    needed = launch.tomllib.loads(pyproject)["project"]["requires-python"].removeprefix(">=")

    script = (ROOT / name).read_text(encoding="utf-8")

    assert f"sys.version_info < ({needed.replace('.', ', ')})" in script
    assert f"Python {needed} or higher" in script
