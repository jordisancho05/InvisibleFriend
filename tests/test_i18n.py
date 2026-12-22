"""Tests for the language catalogues behind the window and the email."""

import sys
from pathlib import Path

import pytest

from invisible_friend.i18n import (
    DEFAULT_LANGUAGE,
    Catalog,
    _catalogue,
    available_languages,
    keys,
    locales_folder,
    placeholders,
)


def test_spanish_and_english_are_shipped() -> None:
    """Each catalogue names its language in that language."""
    assert available_languages() == {"en": "English", "es": "Español"}


def test_spanish_is_the_default_language() -> None:
    """The app and the email start in Spanish."""
    assert DEFAULT_LANGUAGE == "es"


def test_every_catalogue_defines_the_same_keys() -> None:
    """A text missing in one language would silently show up in the other one."""
    by_language = {code: keys(code) for code in available_languages()}

    assert by_language["es"] == by_language["en"]


@pytest.mark.parametrize("code", ["es", "en"])
def test_no_text_is_empty(code: str) -> None:
    """An empty string would render as a blank widget or a blank email line."""
    empty = [
        f"{section}.{name}"
        for section, entries in _catalogue(code).items()
        for name, text in entries.items()
        if not text.strip()
    ]

    assert empty == []


def test_translations_expect_the_same_placeholders() -> None:
    """'{name}' in one language and '{nombre}' in the other would crash at runtime."""
    mismatched = [
        key
        for key in keys("es")
        if placeholders(Catalog("es").text(key)) != placeholders(Catalog("en").text(key))
    ]

    assert mismatched == []


def test_text_fills_in_its_placeholders() -> None:
    """Values go into the {placeholders}."""
    assert Catalog("es").text("email.greeting", name="Alice") == "Hola Alice,"
    assert Catalog("en").text("email.greeting", name="Alice") == "Hi Alice,"


def test_an_unknown_language_falls_back_to_english() -> None:
    """A hand-edited language code cannot leave the app without text."""
    assert Catalog("xx").text("email.greeting", name="Alice") == "Hi Alice,"


def test_a_missing_key_shows_up_as_the_key() -> None:
    """Visible and greppable, rather than a blank widget."""
    assert Catalog("es").text("gui.no_such_text") == "gui.no_such_text"


def test_a_value_with_braces_is_not_reformatted() -> None:
    """A name like 'Ana {la mayor}' must reach the email as written."""
    assert Catalog("es").text("email.greeting", name="Ana {la mayor}") == "Hola Ana {la mayor},"


@pytest.mark.parametrize(("code", "december"), [("es", "diciembre"), ("en", "December")])
def test_months_are_named_in_each_language(code: str, december: str) -> None:
    """The twelve months exist in every catalogue."""
    catalog = Catalog(code)

    assert catalog.text("months.12") == december
    assert all(catalog.text(f"months.{n}") != f"months.{n}" for n in range(1, 13))


def test_the_catalogues_are_found_inside_a_built_executable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """PyInstaller unpacks data files to sys._MEIPASS; the build puts them there."""
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    assert locales_folder() == tmp_path / "invisible_friend" / "locales"


def test_from_source_the_catalogues_sit_in_the_package() -> None:
    """Outside an executable they are read from the installed package."""
    assert (locales_folder() / "es.json").is_file()
