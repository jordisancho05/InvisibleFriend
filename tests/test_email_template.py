"""Tests for EmailTemplate: the text the participants receive.

The identifiers are English; the asserted copy stays in Spanish, because that
is what the participants actually read.
"""

import pytest

from invisible_friend.models import GiftDetails, Wish
from invisible_friend.templates.email_template import EmailTemplate


def test_body_names_the_recipient_and_their_secret_friend() -> None:
    """The message greets the recipient and reveals who they gift to."""
    body = EmailTemplate.render_body("Alice", "Bob")

    assert "Alice" in body
    assert "Bob" in body


def test_body_is_in_spanish() -> None:
    """The user-facing copy stays in Spanish."""
    body = EmailTemplate.render_body("Alice", "Bob")

    assert "Hola" in body
    assert "Tu amigo invisible es" in body


def test_body_says_when_the_gift_is_exchanged() -> None:
    """Every participant learns the date from the email itself."""
    body = EmailTemplate.render_body("Alice", "Bob")

    assert "El regalo se entrega el día 24 de diciembre" in body


def test_body_states_the_minimum_budget() -> None:
    """The minimum spend is in the email, so nobody has to ask the organiser."""
    body = EmailTemplate.render_body("Alice", "Bob")

    assert "El presupuesto mínimo es de 30 €" in body


def test_body_uses_the_configured_exchange_date() -> None:
    """Day and month come from the gift details, not from the template."""
    gift = GiftDetails(exchange_day=6, exchange_month=1)

    body = EmailTemplate.render_body("Alice", "Bob", gift)

    assert "El regalo se entrega el día 6 de enero" in body


@pytest.mark.parametrize(("month", "name"), [(1, "enero"), (8, "agosto"), (12, "diciembre")])
def test_months_are_written_in_spanish(month: int, name: str) -> None:
    """The month number becomes the Spanish name the participants read."""
    gift = GiftDetails(exchange_day=1, exchange_month=month)

    assert f"el día 1 de {name}" in EmailTemplate.render_body("Alice", "Bob", gift)


def test_body_states_a_budget_range_when_there_is_a_maximum() -> None:
    """With a maximum the email gives the range instead of the minimum alone."""
    gift = GiftDetails(min_budget=30, max_budget=50)

    body = EmailTemplate.render_body("Alice", "Bob", gift)

    assert "El presupuesto del regalo es de entre 30 € y 50 €" in body
    assert "presupuesto mínimo" not in body


def test_equal_minimum_and_maximum_is_a_fixed_budget() -> None:
    """Minimum == maximum reads as one amount, not as a range from 30 to 30."""
    gift = GiftDetails(min_budget=30, max_budget=30)

    assert "El presupuesto del regalo es de 30 €" in EmailTemplate.render_body("Alice", "Bob", gift)


def test_subject_mentions_the_secret_friend_theme() -> None:
    """The subject identifies the email without revealing the assignment."""
    assert "Amigo Invisible" in EmailTemplate.subject()
    assert "Secret Santa" in EmailTemplate.subject("en")


def test_the_spanish_body_is_exactly_the_one_participants_already_know() -> None:
    """Moving the copy into the catalogues must not change a single character."""
    assert EmailTemplate.render_body("Alice", "Bob") == (
        "Hola Alice,\n"
        "\n"
        "¡Felicidades! 🎉\n"
        "\n"
        "Tu amigo invisible es: Bob\n"
        "\n"
        "Recuerda:\n"
        "- Prepara un regalo especial\n"
        "- El regalo se entrega el día 24 de diciembre\n"
        "- El presupuesto mínimo es de 30 €\n"
        "- Mantén el secreto hasta el final\n"
        "- ¡Que disfrutes! 🎁\n"
        "\n"
        "¡Gracias por participar!\n"
    )


def test_the_english_body_names_both_people() -> None:
    """In English the email still greets the recipient and names who they gift to."""
    body = EmailTemplate.render_body("Alice", "Bob", language="en")

    assert body.startswith("Hi Alice,\n")
    assert "You are the Secret Santa for: Bob" in body
    assert "Hola" not in body


def test_the_english_body_writes_dates_and_money_the_english_way() -> None:
    """Month before day, and the euro sign before the amount."""
    gift = GiftDetails(exchange_day=24, exchange_month=12, min_budget=30, max_budget=50)

    body = EmailTemplate.render_body("Alice", "Bob", gift, "en")

    assert "The gifts are exchanged on December 24" in body
    assert "The gift budget is between €30 and €50" in body


def test_the_english_minimum_only_budget() -> None:
    """Without a maximum, the English email states the minimum alone."""
    assert EmailTemplate.budget(GiftDetails(), "en") == "The minimum budget is €30"


def test_body_has_no_leading_indentation() -> None:
    """No line starts with whitespace: the source indentation is not the email's."""
    body = EmailTemplate.render_body("Alice", "Bob")

    indented = [line for line in body.splitlines() if line != line.lstrip()]

    assert indented == [], f"these lines reach the participant indented: {indented}"


def test_the_ideas_go_right_after_the_name_in_their_own_words() -> None:
    """Every message, in order: a change of mind only makes sense after what it changes."""
    wish = Wish("ideas", ("Una bufanda\n\n- roja", "Al final mejor una novela"))

    body = EmailTemplate.render_body("Alice", "Bob", wish=wish)

    assert (
        "Tu amigo invisible es: Bob\n"
        "\n"
        "Esto es lo que ha pedido Bob:\n"
        "\n"
        "    Una bufanda\n"
        "\n"
        "    - roja\n"
        "\n"
        "Después escribió:\n"
        "\n"
        "    Al final mejor una novela\n"
        "\n"
        "Recuerda:\n"
    ) in body


def test_not_knowing_and_not_answering_are_told_apart() -> None:
    """One left it to the giver; from the other nothing was heard."""
    unsure = EmailTemplate.render_body("Alice", "Bob", wish=Wish("unsure", ("Ni idea",)))
    silent = EmailTemplate.render_body("Alice", "Bob", wish=Wish("none"), language="en")

    assert "Bob no tiene claro qué pedir" in unsure
    assert "    Ni idea\n" in unsure
    assert "Bob" in silent.split("Your Secret Santa")[-1]
    assert silent != EmailTemplate.render_body("Alice", "Bob", language="en")


@pytest.mark.parametrize("language", ["es", "en"])
def test_the_request_and_the_reminder_ask_to_reply(language: str) -> None:
    """Two emails that can be told apart, with the code in the subject and the exchange."""
    subjects = [
        EmailTemplate.wishes_subject("BCDFGH-7", reminder, language) for reminder in (False, True)
    ]
    bodies = [
        EmailTemplate.render_wishes_body("Alice", GiftDetails(6, 1, 20, 40), reminder, language)
        for reminder in (False, True)
    ]

    assert len(set(subjects)) == len(set(bodies)) == 2
    assert all("(BCDFGH-7)" in subject for subject in subjects)
    for body in bodies:
        assert "Alice" in body
        assert "20" in body and "40" in body
        assert "{" not in body
        assert "wishes." not in body and "email." not in body


def test_the_html_variant_is_gone() -> None:
    """render_html was dead code; the email is plain text only."""
    assert not hasattr(EmailTemplate, "render_html")
