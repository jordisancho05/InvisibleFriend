"""User-facing text: the window and the email the participants receive.

Every string a person reads lives in ``locales/<code>.json``, keyed in English
(``section.name``). The code holds no Spanish or English copy, so adding a
language means dropping in one more file. Lookup falls back to English and then
to the key itself: a missing string shows up as ``gui.some_key``, visible and
greppable, instead of as a blank widget.

The command line and the logs stay in English and do not use this module.
"""

import json
import string
import sys
from functools import cache
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path

from invisible_friend.utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_LANGUAGE = "es"
FALLBACK_LANGUAGE = "en"


def locales_folder() -> Traversable:
    """Where the catalogues are: inside the package, or inside the built executable.

    PyInstaller unpacks the data files to ``sys._MEIPASS``; the build scripts put
    the catalogues at ``invisible_friend/locales`` there.
    """
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        return Path(bundle) / "invisible_friend" / "locales"
    return resources.files("invisible_friend") / "locales"


@cache
def _catalogue(code: str) -> dict[str, dict[str, str]]:
    """The raw catalogue for one language code, or an empty one."""
    path = locales_folder() / f"{code}.json"
    try:
        data: dict[str, dict[str, str]] = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return data


@cache
def available_languages() -> dict[str, str]:
    """Language code -> the language's own name, for every catalogue shipped."""
    folder = locales_folder()
    names: dict[str, str] = {}
    for entry in sorted(folder.iterdir(), key=lambda item: item.name):
        if entry.name.endswith(".json"):
            code = entry.name.removesuffix(".json")
            names[code] = _catalogue(code).get("meta", {}).get("name", code)
    return names


def keys(code: str) -> set[str]:
    """Every ``section.name`` key a catalogue defines (the coverage tests compare them)."""
    return {
        f"{section}.{name}" for section, entries in _catalogue(code).items() for name in entries
    }


def placeholders(text: str) -> set[str]:
    """The ``{names}`` a text expects to be filled in."""
    return {field for _, field, _, _ in string.Formatter().parse(text) if field}


class Catalog:
    """The texts of one language."""

    def __init__(self, language: str = DEFAULT_LANGUAGE) -> None:
        """
        Initialize the catalogue.

        Args:
            language: Language code; an unknown one falls back to English
        """
        self.language = language if language in available_languages() else FALLBACK_LANGUAGE

    def text(self, key: str, **values: object) -> str:
        """
        Return the text for ``key``, with its ``{placeholders}`` filled in.

        Args:
            key: ``section.name``
            values: Values for the placeholders

        Returns:
            The text in this language, else in English, else the key itself
        """
        section, _, name = key.partition(".")
        for code in (self.language, FALLBACK_LANGUAGE):
            value = _catalogue(code).get(section, {}).get(name)
            if isinstance(value, str) and value:
                return value.format(**values) if values else value
        logger.warning("Missing text for %r", key)
        return key

    def date(self, day: int, month: int) -> str:
        """A day of the year with the month's name: "6 de enero", "January 6"."""
        return self.text("email.date", day=day, month=self.text(f"months.{month}"))
