"""Tests for configuration loading and saving (YAML + the .env credentials)."""

import os
import stat
from pathlib import Path

import pytest
from dotenv import dotenv_values

from invisible_friend.config import Config, save_settings, write_credentials
from invisible_friend.exceptions import ConfigError
from invisible_friend.models import ConfigData, EventData, GiftDetails, Person
from invisible_friend.paths import app_paths
from invisible_friend.services.secret_santa import SecretSantaService
from invisible_friend.validators import PairValidator

MINIMAL_YAML = """
app:
  max_attempts: 50

email:
  smtp_server: "smtp.example.com"
  smtp_port: 587

participants:
  - name: "Alice"
    email: "alice@example.com"
  - name: "Bob"
    email: "bob@example.com"

restrictions:
  - ["Alice", "Bob"]
"""


@pytest.fixture
def yaml_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A temp settings.yaml with the CWD isolated from the repo's real .env."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)
    path = tmp_path / "settings.yaml"
    path.write_text(MINIMAL_YAML, encoding="utf-8")
    return path


def test_loads_env_from_the_app_folder(yaml_path: Path) -> None:
    """The credentials come from the .env in the app's configuration folder."""
    env_file = app_paths().env_file
    env_file.parent.mkdir(parents=True)
    env_file.write_text("MAILSENDER=app@example.com\n", encoding="utf-8")

    config = Config(yaml_path)

    assert config.email_sender == "app@example.com"


def test_ignores_an_env_in_the_current_directory(yaml_path: Path, tmp_path: Path) -> None:
    """A stray .env next to wherever the app runs is not read; the app folder's is."""
    (tmp_path / ".env").write_text("MAILSENDER=stray@example.com\n", encoding="utf-8")

    config = Config(yaml_path)

    with pytest.raises(ConfigError, match="MAILSENDER"):
        _ = config.email_sender


def test_defaults_to_the_app_folder_settings() -> None:
    """With no path, the settings are the app folder's settings.yaml."""
    settings = app_paths().settings_file
    settings.parent.mkdir(parents=True)
    settings.write_text(MINIMAL_YAML, encoding="utf-8")

    assert Config().config_path == settings


def test_no_env_does_not_fail(yaml_path: Path) -> None:
    """A missing .env does not break loading: only the secret is absent."""
    config = Config(yaml_path)

    assert len(config.participants) == 2
    with pytest.raises(ConfigError):
        _ = config.email_sender


def test_parses_participants_and_restrictions(yaml_path: Path) -> None:
    """Reads the participant list and the forbidden pairs from the YAML."""
    config = Config(yaml_path)

    assert [p.name for p in config.participants] == ["Alice", "Bob"]
    assert config.restrictions == [["Alice", "Bob"]]


def test_reads_app_and_email_values(yaml_path: Path) -> None:
    """Takes max_attempts and the SMTP data from the YAML."""
    config = Config(yaml_path)

    assert config.max_attempts == 50
    assert config.smtp_server == "smtp.example.com"
    assert config.smtp_port == 587


def test_applies_defaults_when_sections_are_missing(yaml_path: Path, tmp_path: Path) -> None:
    """A YAML without app/email uses the default values."""
    path = tmp_path / "settings.yaml"
    path.write_text('participants:\n  - name: "Alice"\n    email: "alice@example.com"\n', "utf-8")

    config = Config(path)

    assert config.max_attempts == 100
    assert config.smtp_server == "smtp.gmail.com"
    assert config.smtp_port == 465


def test_participant_without_name_raises_config_error(yaml_path: Path) -> None:
    """A participant entry with no 'name' fails loudly, not with a raw KeyError."""
    yaml_path.write_text('participants:\n  - email: "alice@example.com"\n', encoding="utf-8")

    with pytest.raises(ConfigError, match="name"):
        Config(yaml_path)


def test_duplicate_participant_names_raise_config_error(yaml_path: Path) -> None:
    """Two people sharing a name silently collapsed into one; now it fails loudly.

    Identity is the name, so a duplicate used to drop a participant from the
    draw with no error at all.
    """
    yaml_path.write_text(
        "participants:\n"
        '  - name: "Alice"\n'
        '    email: "alice@example.com"\n'
        '  - name: "Bob"\n'
        '    email: "bob@example.com"\n'
        '  - name: "Alice"\n'
        '    email: "alice.second@example.com"\n',
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="[Dd]uplicate"):
        Config(yaml_path)


def test_config_errors_never_include_an_email(yaml_path: Path) -> None:
    """A malformed entry must not dump the participant's address into the log."""
    yaml_path.write_text(
        'participants:\n  - email: "alice@example.com"\n',
        encoding="utf-8",
    )

    with pytest.raises(ConfigError) as error:
        Config(yaml_path)

    assert "alice@example.com" not in str(error.value)
    assert "@" not in str(error.value)


@pytest.mark.parametrize(
    "restrictions",
    [
        '  - "Alice"\n',
        '  - ["Alice"]\n',
        '  - ["Alice", "Bob", "Charlie"]\n',
        "  - []\n",
    ],
    ids=["bare string", "single name", "three names", "empty pair"],
)
def test_malformed_restriction_raises_config_error(yaml_path: Path, restrictions: str) -> None:
    """A restriction that is not a pair used to be parsed into nonsense.

    `frozenset("Alice")` becomes a set of characters, so the restriction never
    matched anyone and was silently ignored.
    """
    yaml_path.write_text(
        "participants:\n"
        '  - name: "Alice"\n'
        '    email: "alice@example.com"\n'
        '  - name: "Bob"\n'
        '    email: "bob@example.com"\n'
        f"restrictions:\n{restrictions}",
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="[Rr]estriction"):
        Config(yaml_path)


def test_restriction_naming_an_unknown_participant_raises_config_error(yaml_path: Path) -> None:
    """A typo in a restriction used to be ignored, quietly disabling the rule."""
    yaml_path.write_text(
        "participants:\n"
        '  - name: "Alice"\n'
        '    email: "alice@example.com"\n'
        '  - name: "Bob"\n'
        '    email: "bob@example.com"\n'
        'restrictions:\n  - ["Alice", "Bobby"]\n',
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match="Bobby"):
        Config(yaml_path)


@pytest.mark.parametrize(
    ("key", "section", "value"),
    [
        ("max_attempts", "app", '"cien"'),
        ("max_attempts", "app", "[1, 2]"),
        ("smtp_port", "email", '"not-a-port"'),
    ],
    ids=["max_attempts as word", "max_attempts as list", "smtp_port as word"],
)
def test_non_integer_numbers_raise_config_error(
    yaml_path: Path, key: str, section: str, value: str
) -> None:
    """A non-numeric value used to surface much later as a generic TypeError."""
    yaml_path.write_text(
        f"{section}:\n  {key}: {value}\n"
        "participants:\n"
        '  - name: "Alice"\n'
        '    email: "alice@example.com"\n'
        '  - name: "Bob"\n'
        '    email: "bob@example.com"\n',
        encoding="utf-8",
    )

    with pytest.raises(ConfigError, match=key):
        Config(yaml_path)


def test_numeric_strings_are_still_accepted(yaml_path: Path) -> None:
    """A quoted number in the YAML is a typo worth tolerating, not an error."""
    yaml_path.write_text(
        'app:\n  max_attempts: "50"\n'
        "participants:\n"
        '  - name: "Alice"\n'
        '    email: "alice@example.com"\n'
        '  - name: "Bob"\n'
        '    email: "bob@example.com"\n',
        encoding="utf-8",
    )

    assert Config(yaml_path).max_attempts == 50


def test_missing_file_raises_config_error(yaml_path: Path, tmp_path: Path) -> None:
    """A settings.yaml that does not exist fails explicitly."""
    with pytest.raises(ConfigError, match="not found"):
        Config(tmp_path / "does_not_exist.yaml")


def test_malformed_yaml_raises_config_error(yaml_path: Path) -> None:
    """A syntactically invalid YAML is translated into ConfigError."""
    yaml_path.write_text("participants: [\n  - broken", encoding="utf-8")

    with pytest.raises(ConfigError):
        Config(yaml_path)


def test_empty_yaml_raises_config_error(yaml_path: Path) -> None:
    """An empty configuration file is not usable."""
    yaml_path.write_text("", encoding="utf-8")

    with pytest.raises(ConfigError, match="[Ee]mpty"):
        Config(yaml_path)


def test_secrets_from_the_environment(yaml_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """MAILSENDER and PASSWORD are read from the environment."""
    monkeypatch.setenv("MAILSENDER", "sender@example.com")
    monkeypatch.setenv("PASSWORD", "app-password")

    config = Config(yaml_path)

    assert config.email_sender == "sender@example.com"
    assert config.email_password == "app-password"


@pytest.mark.parametrize("variable", ["MAILSENDER", "PASSWORD"])
def test_missing_secret_raises_config_error(yaml_path: Path, variable: str) -> None:
    """A secret that is not set fails loudly, not silently."""
    config = Config(yaml_path)

    with pytest.raises(ConfigError, match=variable):
        _ = config.email_sender if variable == "MAILSENDER" else config.email_password


def test_gift_defaults_when_the_section_is_missing(yaml_path: Path) -> None:
    """A settings.yaml written before the gift section keeps the previous email."""
    assert Config(yaml_path).gift == GiftDetails()


def test_parses_the_gift_section(yaml_path: Path) -> None:
    """The exchange date and both budgets come from the YAML."""
    yaml_path.write_text(
        MINIMAL_YAML
        + "gift:\n  exchange_day: 6\n  exchange_month: 1\n  min_budget: 20\n  max_budget: 40\n",
        encoding="utf-8",
    )

    assert Config(yaml_path).gift == GiftDetails(
        exchange_day=6, exchange_month=1, min_budget=20, max_budget=40
    )


def test_empty_gift_values_fall_back_to_the_defaults(yaml_path: Path) -> None:
    """A key left empty counts as not set: an empty max_budget means no maximum."""
    yaml_path.write_text(MINIMAL_YAML + "gift:\n  min_budget: 25\n  max_budget:\n", "utf-8")

    assert Config(yaml_path).gift == GiftDetails(min_budget=25, max_budget=None)


@pytest.mark.parametrize(
    ("gift", "match"),
    [
        ('  min_budget: "treinta"\n', "gift.min_budget"),
        ("  min_budget: 30€\n", "gift.min_budget"),
        ("  exchange_day: 31\n  exchange_month: 2\n", "gift"),
        ("  min_budget: 30\n  max_budget: 20\n", "gift"),
        ("  max_budge: 50\n", "max_budge"),
    ],
    ids=["budget as word", "budget with symbol", "31 February", "max below min", "typo in a key"],
)
def test_invalid_gift_section_raises_config_error(yaml_path: Path, gift: str, match: str) -> None:
    """A bad gift section stops the run before a single email is written.

    An unknown key is rejected too: a typo such as `max_budge` would otherwise
    drop the maximum from every email without a word.
    """
    yaml_path.write_text(MINIMAL_YAML + f"gift:\n{gift}", encoding="utf-8")

    with pytest.raises(ConfigError, match=match):
        Config(yaml_path)


def test_gift_must_be_a_section(yaml_path: Path) -> None:
    """`gift: 30` is not a section of keys."""
    yaml_path.write_text(MINIMAL_YAML + "gift: 30\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="gift"):
        Config(yaml_path)


def test_language_defaults_to_spanish(yaml_path: Path) -> None:
    """A settings.yaml without app.language keeps the Spanish email."""
    assert Config(yaml_path).language == "es"


def test_language_is_read_from_the_app_section(yaml_path: Path) -> None:
    """app.language picks the language of the window and the email."""
    yaml_path.write_text(MINIMAL_YAML.replace("max_attempts: 50", "language: EN"), "utf-8")

    assert Config(yaml_path).language == "en"


def test_an_unsupported_language_raises_config_error(yaml_path: Path) -> None:
    """A typo in the language must not silently send the emails in another one."""
    yaml_path.write_text(MINIMAL_YAML.replace("max_attempts: 50", "language: fr"), "utf-8")

    with pytest.raises(ConfigError, match="app.language"):
        Config(yaml_path)


def _sample_settings() -> ConfigData:
    """Two events touching every section, with characters YAML has to quote."""
    christmas = EventData(
        "navidad",
        "Navidad",
        participants=[
            Person("Begoña", "begona@example.com"),
            Person("Mary: Ann", "ann@example.com", active=False),
            Person("Martín", "martin@example.com"),
        ],
        restrictions=[["Begoña", "Martín"]],
        avoid_past_draws=False,
    )
    epiphany = EventData(
        "reyes",
        "Reyes",
        participants=[Person("Begoña", "begona@example.com"), Person("Zoe", "zoe@example.com")],
        gift=GiftDetails(exchange_day=6, exchange_month=1, min_budget=20, max_budget=40),
        continues="navidad",
    )
    return ConfigData(
        events=[christmas, epiphany], active_event="reyes", max_attempts=70, language="en"
    )


def test_saved_settings_load_back_identically(tmp_path: Path) -> None:
    """What the window saves is exactly what the command line then reads."""
    path = tmp_path / "settings.yaml"
    original = _sample_settings()

    save_settings(original, path)
    loaded = Config(path, tmp_path / "missing.env")

    assert [(e.id, e.name) for e in loaded.events] == [("navidad", "Navidad"), ("reyes", "Reyes")]
    assert loaded.event.id == "reyes", "the open event is remembered"
    for saved, read in zip(original.events, loaded.events, strict=True):
        assert [(p.name, p.email, p.active) for p in read.participants] == [
            (p.name, p.email, p.active) for p in saved.participants
        ]
        assert read.restrictions == saved.restrictions
        assert read.gift == saved.gift
        assert read.continues == saved.continues
        assert read.avoid_past_draws is saved.avoid_past_draws
    assert loaded.max_attempts == 70
    assert loaded.language == "en"


def test_a_settings_file_without_events_is_one_event(yaml_path: Path) -> None:
    """A settings.yaml from before events reads as a single event named after Christmas."""
    config = Config(yaml_path)

    assert [e.name for e in config.events] == ["Navidad"]
    assert [p.name for p in config.participants] == ["Alice", "Bob"]
    assert config.restrictions == [["Alice", "Bob"]]


EVENTS_YAML = """
app:
  active_event: reyes
events:
  - id: navidad
    name: Navidad
    participants:
      - {name: Alice, email: alice@example.com}
      - {name: Bob, email: bob@example.com, active: false}
      - {name: Charlie, email: charlie@example.com}
    restrictions:
      - [Alice, Bob]
  - id: reyes
    name: Reyes
    gift: {exchange_day: 6, exchange_month: 1}
    participants:
      - {name: Diana, email: diana@example.com}
      - {name: Eve, email: eve@example.com}
"""


def test_events_keep_their_own_people_and_gift(yaml_path: Path) -> None:
    """Each event has its own list, restrictions and exchange date; the last opened is open."""
    yaml_path.write_text(EVENTS_YAML, encoding="utf-8")

    config = Config(yaml_path)

    assert config.event.name == "Reyes"
    assert [p.name for p in config.participants] == ["Diana", "Eve"]
    assert config.gift.exchange_month == 1
    assert config.events[0].gift.exchange_month == 12


@pytest.mark.parametrize("wanted", ["navidad", "NAVIDAD", "Navidad"])
def test_an_event_is_picked_by_name_or_id(yaml_path: Path, wanted: str) -> None:
    """`--event` matches the id or the name, ignoring case."""
    yaml_path.write_text(EVENTS_YAML, encoding="utf-8")

    assert Config(yaml_path, event=wanted).event.id == "navidad"


def test_someone_not_taking_part_stays_listed_but_out_of_the_draw(yaml_path: Path) -> None:
    """`active: false` keeps the person and their restrictions, outside this draw."""
    yaml_path.write_text(EVENTS_YAML, encoding="utf-8")

    config = Config(yaml_path, event="navidad")

    assert [p.name for p in config.participants] == ["Alice", "Bob", "Charlie"]
    assert [p.name for p in config.players] == ["Alice", "Charlie"]
    assert config.restrictions == [["Alice", "Bob"]]


def test_the_example_settings_load_as_documented(tmp_path: Path) -> None:
    """config/settings.example.yaml documents the format, so it must load as it is."""
    example = Path(__file__).parent.parent / "config" / "settings.example.yaml"

    config = Config(example, tmp_path / "missing.env")

    assert [(e.id, e.name) for e in config.events] == [("navidad", "Navidad"), ("reyes", "Reyes")]
    assert config.event.id == "navidad"
    assert [p.name for p in config.players] == ["Person 1", "Person 2", "Person 3", "Person 4"]
    assert config.events[1].gift == GiftDetails(6, 1, 20, 40)


@pytest.mark.parametrize("event", ["navidad", "reyes"])
def test_every_example_event_can_be_drawn(tmp_path: Path, event: str) -> None:
    """An example whose restrictions leave no valid cycle would teach a broken setup."""
    example = Path(__file__).parent.parent / "config" / "settings.example.yaml"
    config = Config(example, tmp_path / "missing.env", event)
    service = SecretSantaService(PairValidator(config.restrictions), config.max_attempts)

    assignments = service.generate_assignments(config.players)

    assert sorted(p.name for p in assignments) == sorted(p.name for p in config.players)


def test_an_unknown_event_lists_the_ones_there_are(yaml_path: Path) -> None:
    """A typo in `--event` says which events exist instead of picking another."""
    yaml_path.write_text(EVENTS_YAML, encoding="utf-8")

    with pytest.raises(ConfigError, match="Navidad, Reyes"):
        Config(yaml_path, event="Pascua")


@pytest.mark.parametrize(
    ("events", "match"),
    [
        ("events: []\n", "non-empty"),
        ("events:\n  - {name: A}\n  - {name: a}\n", "Duplicate event name"),
        ("events:\n  - {name: A, id: ../x}\n", "lowercase"),
        ("events:\n  - {name: A, colour: red}\n", "colour"),
        ("events:\n  - {id: a}\n", "no 'name'"),
        (
            "events:\n  - name: A\n    participants:\n      - {name: X, email: x@e.com}\n"
            "    restrictions:\n      - [X, Y]\n",
            "Event 'A'",
        ),
        (
            "events:\n  - name: A\n    participants:\n"
            "      - {name: X, email: x@e.com, active: maybe}\n",
            "true or false",
        ),
        ("participants: []\nevents:\n  - {name: A}\n", "not both"),
        ("avoid_past_draws: true\nevents:\n  - {name: A}\n", "not both"),
        ("events:\n  - {name: A, avoid_past_draws: sometimes}\n", "true or false"),
        ("events:\n  - {name: A, ask_wishes: sometimes}\n", "true or false"),
        ("ask_wishes: true\nevents:\n  - {name: A}\n", "not both"),
        ("events:\n  - {name: A, continues: b}\n", "id of another event"),
        ("events:\n  - {name: A, continues: a}\n", "back to itself"),
        ("events:\n  - {name: A, continues: b}\n  - {name: B, continues: a}\n", "back to itself"),
    ],
    ids=[
        "empty list",
        "same name twice",
        "id that is a path",
        "unknown key",
        "no name",
        "error names its event",
        "active not a boolean",
        "both layouts",
        "past draws rule outside its event",
        "past draws rule not a boolean",
        "ideas switch not a boolean",
        "ideas switch outside its event",
        "continues an unknown event",
        "continues itself",
        "two events continuing each other",
    ],
)
def test_invalid_events_raise_config_error(yaml_path: Path, events: str, match: str) -> None:
    """Every mistake in the events stops the run before anything is sent."""
    yaml_path.write_text(events, encoding="utf-8")

    with pytest.raises(ConfigError, match=match):
        Config(yaml_path)


def test_saved_settings_stay_readable_by_hand(tmp_path: Path) -> None:
    """A header explains the file, accents stay as they are, pairs stay on one line."""
    path = tmp_path / "settings.yaml"

    save_settings(_sample_settings(), path)

    text = path.read_text(encoding="utf-8")
    assert text.startswith("# Invisible Friend settings")
    assert "Begoña" in text
    assert "- [Begoña, Martín]" in text
    assert not (tmp_path / "settings.yaml.tmp").exists(), "the temporary file is gone"


def test_an_empty_draw_saves_and_loads(tmp_path: Path) -> None:
    """The window starts from nothing: an empty list must round-trip too."""
    path = tmp_path / "settings.yaml"

    save_settings(ConfigData(), path)

    assert Config(path, tmp_path / "missing.env").participants == []


@pytest.fixture
def clean_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """write_credentials sets the variables; monkeypatch restores them afterwards."""
    monkeypatch.delenv("MAILSENDER", raising=False)
    monkeypatch.delenv("PASSWORD", raising=False)


@pytest.mark.usefixtures("clean_credentials")
def test_credentials_round_trip_through_the_env_file(tmp_path: Path) -> None:
    """Spaces, quotes and backslashes survive the trip through python-dotenv."""
    env_file = tmp_path / "config" / ".env"

    write_credentials(env_file, " sender@example.com ", 'abcd efgh "ij" \\kl')

    assert dotenv_values(env_file) == {
        "MAILSENDER": "sender@example.com",
        "PASSWORD": 'abcd efgh "ij" \\kl',
    }


@pytest.mark.usefixtures("clean_credentials")
def test_credentials_take_effect_in_the_running_app(tmp_path: Path) -> None:
    """load_dotenv never overwrites, so the new values must reach os.environ directly."""
    write_credentials(tmp_path / ".env", "sender@example.com", "app-password")

    assert os.environ["MAILSENDER"] == "sender@example.com"
    assert os.environ["PASSWORD"] == "app-password"


@pytest.mark.usefixtures("clean_credentials")
def test_writing_credentials_keeps_other_variables(tmp_path: Path) -> None:
    """Only the two credentials are replaced; anything else in the .env stays."""
    env_file = tmp_path / ".env"
    env_file.write_text("MAILSENDER=old@example.com\nOTHER=kept\n", encoding="utf-8")

    write_credentials(env_file, "new@example.com", "app-password")

    values = dotenv_values(env_file)
    assert values["MAILSENDER"] == "new@example.com"
    assert values["OTHER"] == "kept"


@pytest.mark.usefixtures("clean_credentials")
@pytest.mark.parametrize(
    ("sender", "password"),
    [("not-an-email", "app-password"), ("sender@example.com", "  "), ("a@b.com", "x\ny")],
    ids=["bad address", "empty password", "multi-line password"],
)
def test_invalid_credentials_are_rejected(tmp_path: Path, sender: str, password: str) -> None:
    """Nothing is written when the values could not work."""
    env_file = tmp_path / ".env"

    with pytest.raises(ConfigError):
        write_credentials(env_file, sender, password)

    assert not env_file.exists()


@pytest.mark.usefixtures("clean_credentials")
@pytest.mark.skipif(os.name == "nt", reason="POSIX file permissions")
def test_the_env_file_is_readable_by_its_owner_only(tmp_path: Path) -> None:
    """The app password is not left world-readable."""
    env_file = tmp_path / ".env"

    write_credentials(env_file, "sender@example.com", "app-password")

    assert stat.S_IMODE(env_file.stat().st_mode) == 0o600


def test_earlier_draws_are_avoided_unless_told_otherwise(yaml_path: Path) -> None:
    """On by default, also in files written before the rule; one event may turn it off."""
    yaml_path.write_text(EVENTS_YAML, encoding="utf-8")
    assert all(e.avoid_past_draws and e.continues is None for e in Config(yaml_path).events)

    yaml_path.write_text("avoid_past_draws: false\nparticipants: []\n", encoding="utf-8")
    assert not Config(yaml_path).event.avoid_past_draws


def test_asking_for_ideas_is_optional_event_by_event(tmp_path: Path) -> None:
    """Off unless turned on, and only then written: earlier versions reject unknown keys."""
    path = tmp_path / "settings.yaml"
    events = [EventData("navidad", "Navidad"), EventData("reyes", "Reyes", ask_wishes=True)]
    assert not events[0].ask_wishes

    save_settings(ConfigData(events, "navidad"), path)

    assert path.read_text(encoding="utf-8").count("ask_wishes") == 1
    assert [e.ask_wishes for e in Config(path, tmp_path / "no.env").events] == [False, True]
    path.write_text("ask_wishes: true\nparticipants: []\n", encoding="utf-8")
    assert Config(path, tmp_path / "no.env").event.ask_wishes


def test_the_default_rule_is_not_written(tmp_path: Path) -> None:
    """Version 1.2.0 rejects keys it does not know: only write them when they say something."""
    path = tmp_path / "settings.yaml"
    event = EventData("navidad", "Navidad")

    save_settings(ConfigData([event], "navidad"), path)
    text = path.read_text(encoding="utf-8")
    assert "avoid_past_draws" not in text
    assert "continues" not in text

    event.avoid_past_draws = False
    save_settings(ConfigData([event], "navidad"), path)
    assert "avoid_past_draws: false" in path.read_text(encoding="utf-8")
