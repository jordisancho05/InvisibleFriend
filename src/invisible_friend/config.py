"""Centralized configuration manager.

The settings (``settings.yaml``) and the sender's credentials (``.env``) live in
the app's configuration folder (see ``paths.py``). The command line reads them;
the window reads them and writes them back with ``save_settings()`` and
``write_credentials()``.
"""

import os
from dataclasses import fields
from pathlib import Path
from typing import Any

import yaml
from dotenv import dotenv_values, load_dotenv

from invisible_friend.exceptions import ConfigError, ValidationError
from invisible_friend.i18n import DEFAULT_LANGUAGE, Catalog, available_languages
from invisible_friend.models import (
    EVENT_ID_PATTERN,
    ConfigData,
    EventData,
    GiftDetails,
    Group,
    Person,
    is_valid_email,
    slugify,
    unique_id,
)
from invisible_friend.paths import app_paths
from invisible_friend.utils.file_handler import FileHandler

# The keys of the `gift` section are exactly the fields of GiftDetails.
_GIFT_KEYS = tuple(f.name for f in fields(GiftDetails))
# What one event holds; the same keys at the top level make the single-event layout.
_SINGLE_EVENT_KEYS = (
    "participants",
    "restrictions",
    "groups",
    "gift",
    "avoid_past_draws",
    "ask_wishes",
)
_EVENT_KEYS = ("id", "name", "continues", *_SINGLE_EVENT_KEYS)
# The keys of each entry of `groups` are exactly the fields of Group.
_GROUP_KEYS = tuple(f.name for f in fields(Group))


class Config:
    """Manages the project configuration from YAML and environment variables."""

    def __init__(
        self,
        config_path: Path | None = None,
        env_path: Path | None = None,
        event: str | None = None,
    ) -> None:
        """
        Initialize the configuration.

        Args:
            config_path: Path to the YAML configuration file (the app folder's by default)
            env_path: Path to the .env with the credentials (the app folder's by default)
            event: Name or id of the event to open; by default the one last opened
        """
        folders = app_paths()
        self.config_path = config_path or folders.settings_file
        self.env_path = env_path or folders.env_file
        self._requested_event = event
        self._config: ConfigData = ConfigData()
        self._load_environment()
        self._load_config()

    def _load_environment(self) -> None:
        """Load the secrets from the .env in the app's configuration folder.

        Variables already present in the environment take precedence and are not
        overwritten. A missing .env is not an error: it just means the secrets
        must come from the environment.
        """
        if self.env_path.is_file():
            load_dotenv(self.env_path)

    def _load_config(self) -> None:
        """Load the configuration from YAML."""
        if not self.config_path.exists():
            raise ConfigError(
                f"Configuration file not found: {self.config_path}. Create it from the app "
                "window (invisible-friend-gui) or copy config/settings.example.yaml there."
            )

        try:
            with open(self.config_path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
                self._parse_config(data)
        except yaml.YAMLError as e:
            raise ConfigError(f"Error parsing YAML: {e}") from e
        except ConfigError:
            raise
        except Exception as e:
            raise ConfigError(f"Error loading configuration: {e}") from e

    def _parse_config(self, data: dict[str, Any]) -> None:
        """Parse the YAML data into ConfigData."""
        if not data:
            raise ConfigError("Empty configuration file")

        # App settings.
        app_config = data.get("app", {})
        self._config.max_attempts = self._as_int(
            app_config.get("max_attempts", 100), "app.max_attempts"
        )
        self._config.language = self._parse_language(app_config.get("language"))

        # SMTP settings.
        email_config = data.get("email", {})
        self._config.smtp_server = str(email_config.get("smtp_server", "smtp.gmail.com"))
        self._config.smtp_port = self._as_int(email_config.get("smtp_port", 465), "email.smtp_port")

        # Events. The single-draw layout (top-level participants / restrictions /
        # gift) is read as one event, so a settings.yaml written before events
        # existed keeps working; the next save writes it as `events`.
        events_raw = data.get("events")
        if events_raw is not None and any(key in data for key in _SINGLE_EVENT_KEYS):
            raise ConfigError(
                "Use either an 'events' list or a single event's keys at the top level "
                f"({', '.join(_SINGLE_EVENT_KEYS)}), not both"
            )
        if events_raw is None:
            name = Catalog(self._config.language).text("events.default_name")
            events = [self._build_event(slugify(name), name, data, prefix="")]
        else:
            events = self._parse_events(events_raw)
        self._config.events = events
        self._config.active_event = self._pick_event(
            events, app_config.get("active_event"), self._requested_event
        )

    def _parse_events(self, raw: Any) -> list[EventData]:
        """Validate the `events` list: unique names and ids, a valid body each."""
        if not isinstance(raw, list) or not raw:
            raise ConfigError("'events' must be a non-empty list of events")
        events: list[EventData] = []
        ids: set[str] = set()
        names: set[str] = set()
        for position, entry in enumerate(raw, start=1):
            if not isinstance(entry, dict):
                raise ConfigError(f"Event #{position} must be a section with a 'name'")
            unknown = sorted(str(key) for key in entry if key not in _EVENT_KEYS)
            if unknown:
                raise ConfigError(f"Unknown key(s) in event #{position}: {', '.join(unknown)}")
            name = " ".join(str(entry.get("name") or "").split())
            if not name:
                raise ConfigError(f"Event #{position} has no 'name'")
            if name.casefold() in names:
                raise ConfigError(f"Duplicate event name: {name!r}")
            names.add(name.casefold())
            raw_id = entry.get("id")
            event_id = unique_id(name, ids) if raw_id in (None, "") else str(raw_id)
            # The id names the event's history folder: nothing but a plain slug.
            if not EVENT_ID_PATTERN.fullmatch(event_id):
                raise ConfigError(
                    f"Event {name!r}: 'id' must be lowercase letters, digits and dashes, "
                    f"got {raw_id!r}"
                )
            if event_id in ids:
                raise ConfigError(f"Duplicate event id: {event_id!r}")
            ids.add(event_id)
            event = self._build_event(event_id, name, entry, prefix=f"Event {name!r}: ")
            if entry.get("continues") not in (None, ""):
                event.continues = str(entry["continues"])
            events.append(event)
        self._check_continued_events(events)
        return events

    @staticmethod
    def _check_continued_events(events: list[EventData]) -> None:
        """`continues` must name another event of the list, never going round in circles."""
        continues = {event.id: event.continues for event in events}
        for event in events:
            if event.continues is not None and event.continues not in continues:
                raise ConfigError(
                    f"Event {event.name!r}: 'continues' must be the id of another event, "
                    f"got {event.continues!r}"
                )
        for event in events:
            seen = {event.id}
            previous = event.continues
            while previous is not None:
                if previous in seen:
                    raise ConfigError(f"Event {event.name!r}: 'continues' leads back to itself")
                seen.add(previous)
                previous = continues[previous]

    def _build_event(
        self, event_id: str, name: str, section: dict[str, Any], prefix: str
    ) -> EventData:
        """One event's gift, people, restrictions, groups and switches; errors say which event."""
        try:
            gift = self._build_gift(section.get("gift"))
            participants_data = section.get("participants", [])
            if not isinstance(participants_data, list):
                raise ConfigError("'participants' must be a list of entries")
            participants = [
                self._build_person(entry, position)
                for position, entry in enumerate(participants_data, start=1)
            ]
            self._reject_duplicate_names(participants)
            restrictions = self._parse_restrictions(section.get("restrictions", []), participants)
            groups = self._parse_groups(section.get("groups", []), participants)
            avoid_past_draws = section.get("avoid_past_draws", True)
            if not isinstance(avoid_past_draws, bool):
                raise ConfigError("'avoid_past_draws' must be true or false")
            ask_wishes = section.get("ask_wishes", False)
            if not isinstance(ask_wishes, bool):
                raise ConfigError("'ask_wishes' must be true or false")
        except ConfigError as e:
            if prefix:
                raise ConfigError(f"{prefix}{e}") from e
            raise
        return EventData(
            event_id,
            name,
            participants,
            restrictions,
            gift,
            avoid_past_draws=avoid_past_draws,
            ask_wishes=ask_wishes,
            groups=groups,
        )

    @staticmethod
    def _pick_event(events: list[EventData], saved: Any, requested: str | None) -> str:
        """The event to open: the one asked for, else the one last opened, else the first."""
        if requested:
            wanted = requested.strip().casefold()
            for event in events:
                if wanted in (event.id, event.name.casefold()):
                    return event.id
            names = ", ".join(event.name for event in events)
            raise ConfigError(f"No event called {requested!r}. Events: {names}")
        if isinstance(saved, str) and saved in {event.id for event in events}:
            return saved
        return events[0].id

    @staticmethod
    def _as_int(value: Any, key: str) -> int:
        """Coerce a YAML value to int, failing at load time instead of at use time."""
        if isinstance(value, bool) or not isinstance(value, int | str):
            raise ConfigError(f"'{key}' must be a whole number, got a {type(value).__name__}")
        try:
            return int(value)
        except ValueError as e:
            raise ConfigError(f"'{key}' must be a whole number, got: {value!r}") from e

    @staticmethod
    def _parse_language(raw: Any) -> str:
        """The language of the window and of the email; Spanish when left out."""
        if raw is None:
            return DEFAULT_LANGUAGE
        code = str(raw).strip().lower()
        if code not in available_languages():
            supported = ", ".join(available_languages())
            raise ConfigError(f"'app.language' must be one of {supported}, got {raw!r}")
        return code

    @staticmethod
    def _build_gift(raw: Any) -> GiftDetails:
        """Build the gift details, falling back to the defaults for anything left out.

        A key left empty counts as left out, so `max_budget:` with no value means
        "no maximum". An unknown key is rejected rather than ignored: a typo such
        as `max_budge` would otherwise drop the maximum from every email.
        """
        if raw is None:
            return GiftDetails()
        if not isinstance(raw, dict):
            raise ConfigError(f"'gift' must be a section with the keys {', '.join(_GIFT_KEYS)}")
        unknown = sorted(str(key) for key in raw if key not in _GIFT_KEYS)
        if unknown:
            raise ConfigError(f"Unknown key(s) in 'gift': {', '.join(unknown)}")
        values = {
            key: Config._as_int(raw[key], f"gift.{key}")
            for key in _GIFT_KEYS
            if raw.get(key) is not None
        }
        try:
            return GiftDetails(**values)
        except ValidationError as e:
            raise ConfigError(f"Invalid 'gift' section: {e}") from e

    @staticmethod
    def _build_person(entry: Any, position: int) -> Person:
        """Build a Person from a YAML entry, failing loudly on a missing name.

        The errors reference the entry's position rather than its contents: the
        entry holds an email address and these messages reach the log.
        """
        if not isinstance(entry, dict):
            raise ConfigError(f"Participant #{position} must be an entry with a 'name'")
        if "name" not in entry:
            raise ConfigError(f"Participant #{position} has no 'name'")
        active = entry.get("active", True)
        if not isinstance(active, bool):
            raise ConfigError(f"Participant #{position}: 'active' must be true or false")
        try:
            return Person(name=entry["name"], email=entry.get("email", ""), active=active)
        except ValidationError as e:
            raise ConfigError(f"Participant #{position}: {e}") from e

    @staticmethod
    def _reject_duplicate_names(participants: list[Person]) -> None:
        """Reject repeated names.

        Participants are identified by name, so a duplicate would silently
        overwrite the other one and drop them from the draw.
        """
        seen: set[str] = set()
        for person in participants:
            if person.name in seen:
                raise ConfigError(
                    f"Duplicate participant name: {person.name!r}. "
                    "Names identify participants, so they must be unique."
                )
            seen.add(person.name)

    @staticmethod
    def _parse_restrictions(raw: Any, participants: list[Person]) -> list[list[str]]:
        """Validate the forbidden pairs.

        A malformed pair used to be accepted and then turned into nonsense by
        `frozenset()` (a bare string became a set of its characters), leaving a
        restriction that could never match.
        """
        if not isinstance(raw, list):
            raise ConfigError("'restrictions' must be a list of pairs")

        known = {person.name for person in participants}
        restrictions: list[list[str]] = []

        for position, pair in enumerate(raw, start=1):
            if not isinstance(pair, list | tuple) or len(pair) != 2:
                raise ConfigError(
                    f"Restriction #{position} must be a pair of two participant names"
                )
            if not all(isinstance(name, str) and name for name in pair):
                raise ConfigError(
                    f"Restriction #{position} must be a pair of two participant names"
                )
            for name in pair:
                if name not in known:
                    raise ConfigError(
                        f"Restriction #{position} names {name!r}, who is not a participant"
                    )
            restrictions.append([pair[0], pair[1]])

        return restrictions

    @staticmethod
    def _parse_groups(raw: Any, participants: list[Person]) -> list[Group]:
        """Validate the groups: a unique name and two or more different participants each."""
        if not isinstance(raw, list):
            raise ConfigError("'groups' must be a list of groups")

        known = {person.name for person in participants}
        groups: list[Group] = []
        names: set[str] = set()

        for position, entry in enumerate(raw, start=1):
            if not isinstance(entry, dict):
                raise ConfigError(
                    f"Group #{position} must be a section with the keys {', '.join(_GROUP_KEYS)}"
                )
            unknown = sorted(str(key) for key in entry if key not in _GROUP_KEYS)
            if unknown:
                raise ConfigError(f"Unknown key(s) in group #{position}: {', '.join(unknown)}")
            name = " ".join(str(entry.get("name") or "").split())
            if not name:
                raise ConfigError(f"Group #{position} has no 'name'")
            if name.casefold() in names:
                raise ConfigError(f"Duplicate group name: {name!r}")
            names.add(name.casefold())
            members = entry.get("members")
            if not isinstance(members, list) or len(members) < 2:
                raise ConfigError(f"Group {name!r}: 'members' must list two or more participants")
            seen: set[str] = set()
            for member in members:
                if not isinstance(member, str) or member not in known:
                    raise ConfigError(f"Group {name!r} names {member!r}, who is not a participant")
                if member in seen:
                    raise ConfigError(f"Group {name!r} names {member!r} twice")
                seen.add(member)
            groups.append(Group(name, list(members)))

        return groups

    @property
    def event(self) -> EventData:
        """Return the open event."""
        return self._config.event

    @property
    def events(self) -> list[EventData]:
        """Return every event."""
        return self._config.events

    @property
    def participants(self) -> list[Person]:
        """Return the open event's participants, taking part or not."""
        return self._config.participants

    @property
    def players(self) -> list[Person]:
        """Return the open event's participants who take part: the draw uses these."""
        return self._config.event.players

    @property
    def restrictions(self) -> list[list[str]]:
        """Return the restrictions (forbidden pairs)."""
        return self._config.restrictions

    @property
    def max_attempts(self) -> int:
        """Return the maximum number of attempts."""
        return self._config.max_attempts

    @property
    def smtp_server(self) -> str:
        """Return the SMTP server."""
        return self._config.smtp_server

    @property
    def smtp_port(self) -> int:
        """Return the SMTP port."""
        return self._config.smtp_port

    @property
    def gift(self) -> GiftDetails:
        """Return when the gifts are exchanged and their budget."""
        return self._config.gift

    @property
    def language(self) -> str:
        """Return the language code of the window and the email."""
        return self._config.language

    @property
    def data(self) -> ConfigData:
        """Return the parsed settings, which the window edits and saves back."""
        return self._config

    @property
    def email_sender(self) -> str:
        """Return the sender email from the environment."""
        email = os.getenv("MAILSENDER")
        if not email:
            raise ConfigError("Environment variable MAILSENDER not set")
        return email

    @property
    def email_password(self) -> str:
        """Return the sender password from the environment."""
        password = os.getenv("PASSWORD")
        if not password:
            raise ConfigError("Environment variable PASSWORD not set")
        return password


_SETTINGS_HEADER = (
    "# Invisible Friend settings: participants, restrictions, gift details and language.\n"
    "# Written by the app window and read by the command line. Every key is documented\n"
    "# in config/settings.example.yaml in the project.\n"
)

_ENV_HEADER = "# Gmail account the Invisible Friend emails are sent from. Keep this file private.\n"


class _SettingsDumper(yaml.SafeDumper):
    """Block style everywhere except the lists of names, which read best inline."""


class _Names(list[str]):
    """A restriction or the members of a group, dumped as ``[Alice, Bob]``."""


def _represent_names(dumper: yaml.SafeDumper, names: _Names) -> yaml.Node:
    return dumper.represent_sequence("tag:yaml.org,2002:seq", names, flow_style=True)


_SettingsDumper.add_representer(_Names, _represent_names)


def _event_document(event: EventData) -> dict[str, Any]:
    """
    One event as YAML.

    `active`, `continues`, `avoid_past_draws`, `ask_wishes` and `groups` are written only
    when they are not the default: a version of the app that does not know one of them
    still opens the settings of whoever does not use it.
    """
    return {
        "id": event.id,
        "name": event.name,
        **({"continues": event.continues} if event.continues else {}),
        "gift": {
            "exchange_day": event.gift.exchange_day,
            "exchange_month": event.gift.exchange_month,
            "min_budget": event.gift.min_budget,
            "max_budget": event.gift.max_budget,
        },
        "participants": [
            {"name": p.name, "email": p.email, **({} if p.active else {"active": False})}
            for p in event.participants
        ],
        "restrictions": [_Names(pair) for pair in event.restrictions],
        **(
            {"groups": [{"name": g.name, "members": _Names(g.members)} for g in event.groups]}
            if event.groups
            else {}
        ),
        **({} if event.avoid_past_draws else {"avoid_past_draws": False}),
        **({"ask_wishes": True} if event.ask_wishes else {}),
    }


def save_settings(data: ConfigData, path: Path) -> None:
    """
    Write the settings back to YAML, atomically.

    The file is regenerated, so comments a person added by hand are replaced by
    a fixed header. `Config` reads back exactly what this writes.

    Args:
        data: The settings to save
        path: Destination file (the app folder's settings.yaml)

    Raises:
        InvisibleFriendError: If the file cannot be written
    """
    document = {
        "app": {
            "language": data.language,
            "max_attempts": data.max_attempts,
            "active_event": data.active_event,
        },
        "email": {"smtp_server": data.smtp_server, "smtp_port": data.smtp_port},
        "events": [_event_document(event) for event in data.events],
    }
    text = yaml.dump(
        document,
        Dumper=_SettingsDumper,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )
    FileHandler.write_text_atomically(path, _SETTINGS_HEADER + text)


def _quote_env(value: str) -> str:
    """Double-quote a .env value, escaping what python-dotenv unescapes."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_credentials(env_path: Path, sender: str, password: str) -> None:
    """
    Save the sender's address and app password to the .env, readable by its owner only.

    Any other variable already in the file is kept. The new values also go into
    this process's environment, so the running app uses them at once:
    `load_dotenv` never overwrites a variable that is already set.

    Args:
        env_path: The .env to write (the app folder's)
        sender: Gmail address the emails are sent from
        password: Its app password

    Raises:
        ConfigError: If the address is malformed or the password empty or multi-line
        InvisibleFriendError: If the file cannot be written
    """
    sender = sender.strip()
    # Copied from a web page, the gaps of an app password can be non-breaking
    # spaces, which SMTP cannot send.
    password = password.replace("\xa0", " ").strip()
    if not is_valid_email(sender):
        raise ConfigError("MAILSENDER must be a valid email address")
    if not password or "\n" in password or "\r" in password:
        raise ConfigError("PASSWORD cannot be empty or contain a line break")

    existing = dotenv_values(env_path) if env_path.is_file() else {}
    values = {key: value for key, value in existing.items() if value is not None}
    values["MAILSENDER"] = sender
    values["PASSWORD"] = password
    body = "".join(f"{key}={_quote_env(value)}\n" for key, value in values.items())
    FileHandler.write_text_atomically(env_path, _ENV_HEADER + body)

    os.environ["MAILSENDER"] = sender
    os.environ["PASSWORD"] = password
