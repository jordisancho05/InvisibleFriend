"""Tests for what the app understands of a reply: whose it is, its words and its meaning.

Every message is made up.
"""

from email.message import EmailMessage

import pytest

from invisible_friend.i18n import Catalog
from invisible_friend.replies import (
    MAX_LENGTH,
    classify,
    clean_reply,
    has_files,
    html_to_text,
    number_in,
    reference,
    reply_text,
)

UNSURE = [
    "No sé",
    "NO SE",
    "no lo se",
    "Ns",
    "ns/nc",
    "No tengo claro qué quiero que me regalen",
    "no tengo claro un regalo para mi",
    "No tengo muy claro lo que quiero, la verdad",
    "Hola! Pues la verdad es que no tengo ni idea jaja. Un abrazo, Alice",
    "Todavía no lo sé, ya te diré",
    "ni yo mismo lo sé",
    "Me da igual, lo que sea",
    "Sorpréndeme!",
    "Cualquier cosa me hace ilusión",
    "No se me ocurre nada ahora mismo",
    "Estoy en blanco",
    "Lo que queráis, de verdad",
    "No necesito nada",
    "Aún no lo he pensado",
    "Vale, no sé",
    "La veritat és que no sé què demanar",
    "I don't know",
    "I'm not sure yet",
    "Haven't decided yet, thanks",
    "Surprise me!",
    "I really can't think of anything right now",
    # They say nothing alone, but they change what was asked for before.
    "No, eso no",
    "Ya no",
    "Eso no, gracias",
    "Al final no",
    "No, thanks, not that",
    # An emoji does not solve a doubt.
    "Ni idea 🐒",
    "No sé 🤷\u200d♂️",
]
IDEAS = [
    "Una bufanda",
    "No sé, quizá una bufanda",
    "Un libro, lo que sea de aventuras",
    "nada de ropa, por favor",
    "al final no quiero la bufanda, cámbiamela por una novela",
    "Un vale para un spa",
    "Un vale regalo",
    "Sorpréndeme con algo de cocina",
    "https://example.com/zapatos",
    "té",
    "unas zapatillas talla 42",
    "una sorpresa de chocolate",
    "Whatever colour, a scarf",
    "a book please",
    # Very short, or without words.
    "Un puf",
    "Me gusta el te",
    "🎧",
    "Quiero 📚, gracias",
    "Vale ☕",
    "🇯🇵",
    "茶",
]
NOTHING = [
    "",
    "ok",
    "Vale, gracias",
    "Gracias!",
    "Recibido",
    "Ok thanks",
    "👍",
    "👍🏽",
    "Gracias ❤️😊🎄",
    "Un abrazo. Alice",
    "Muchas gracias y feliz Navidad, A.",
    "...",
]


@pytest.mark.parametrize("text", UNSURE)
def test_not_knowing_is_recognised_however_it_is_said(text: str) -> None:
    """ "No sé" is only one of the ways: nobody has to write a fixed word."""
    assert classify(text, "Alice") == "unsure"


@pytest.mark.parametrize("text", IDEAS)
def test_any_mention_of_a_gift_is_an_idea(text: str) -> None:
    """A doubt with an idea in it is an idea: "I don't know, maybe a scarf"."""
    assert classify(text, "Alice") == "ideas"


@pytest.mark.parametrize("text", NOTHING)
def test_courtesy_is_neither(text: str) -> None:
    """ "Ok, thanks" is not a gift, and it does not say that they do not know."""
    assert classify(text, "Alice") == "nothing"


def test_the_reference_travels_in_the_subject() -> None:
    """The code tells whose reply it is, whatever the mail program adds around it."""
    subject = f"RE: Fwd: Ideas ({reference('BCDFGH', 12)})"

    assert number_in(subject, "BCDFGH") == 12
    assert number_in(subject.lower(), "BCDFGH") == 12
    assert number_in(subject, "ZZZZZZ") is None
    assert number_in("Ideas (BCDFGH)", "BCDFGH") is None


@pytest.mark.parametrize(
    "original",
    [
        "El vie, 11 dic 2026 a las 10:00, Santa (<santa@example.com>) escribió:\n> Hola\n> Ideas",
        "El vie, 11 dic 2026 a las 10:00, Santa\n(<santa@example.com>)\nescribió:\n\n> Hola",
        "On Fri, Dec 11, 2026 at 10:00 AM Santa <santa@example.com> wrote:\n> Hello",
        "________________________________\nDe: Santa\nEnviado: viernes\nPara: Alice\nAsunto: Ideas",
        "De: Santa <santa@example.com>\nEnviado el: viernes\nPara: Alice\nAsunto: Ideas\n\nHola",
        "-----Mensaje original-----\nHola",
        "Enviado desde mi iPhone",
        "-- \nAlice\n600 000 000",
    ],
    ids=["gmail", "wrapped", "english", "outlook", "headers", "original", "phone", "signature"],
)
def test_only_what_they_wrote_is_kept(original: str) -> None:
    """Quotes and signatures would look like ideas, and would tire whoever reads them."""
    assert clean_reply(f"Una bufanda roja\ny un libro\n\n{original}") == (
        "Una bufanda roja\ny un libro"
    )


def test_an_answer_below_the_quote_is_kept() -> None:
    """Some people answer under the original."""
    text = "El vie, 11 dic 2026 a las 10:00, Santa escribió:\n> ¿Qué quieres?\n\nUna bufanda"

    assert clean_reply(text) == "Una bufanda"


@pytest.mark.parametrize("language", ["es", "en"])
@pytest.mark.parametrize("key", ["wishes.email_intro", "wishes.reminder_intro"])
def test_our_own_email_quoted_without_marks_is_left_out(language: str, key: str) -> None:
    """Our text names ideas, sizes and colours: it must never count as theirs."""
    original = Catalog(language).text(key)

    assert clean_reply(f"No sé\n\n{original}\n- más cosas") == "No sé"


def test_a_sentence_that_looks_like_a_header_is_not_cut() -> None:
    """ "De: ..." alone is something people write."""
    assert clean_reply("De: ropa, nada\nUn libro") == "De: ropa, nada\nUn libro"


def test_an_endless_reply_is_cut() -> None:
    """A pasted web page does not fill the draw's email."""
    assert len(clean_reply("bufanda " * 5000)) <= MAX_LENGTH + 1


def test_html_keeps_the_words_and_the_links() -> None:
    """Without its address, "these shoes" says nothing."""
    text = html_to_text(
        "<style>p {color: red}</style><p>Estas <a href='https://example.com/z'>zapatillas</a></p>"
        "<ul><li>Talla&nbsp;42</li></ul><div class='gmail_quote'><div>Hola</div> quieres</div>"
    )

    assert clean_reply(text) == "Estas zapatillas <https://example.com/z>\n\n- Talla 42"


def test_the_plain_text_comes_first_and_html_is_the_fallback() -> None:
    """Both versions say the same; a program that only sends HTML is understood too."""
    both = EmailMessage()
    both.set_content("Una bufanda")
    both.add_alternative("<p>Una bufanda</p>", subtype="html")
    only_html = EmailMessage()
    only_html.set_content("<p>Un libro</p>", subtype="html")

    assert reply_text(both) == "Una bufanda"
    assert reply_text(only_html) == "Un libro"


def test_files_are_noticed_and_never_read_as_words() -> None:
    """The app does not pass pictures on, but it says that there are some."""
    message = EmailMessage()
    message.set_content("Como esta")
    message.add_attachment(b"\x89PNG", maintype="image", subtype="png", filename="foto.png")
    message.add_attachment("not for the email", filename="notas.txt")
    plain = EmailMessage()
    plain.set_content("Una bufanda")

    assert reply_text(message) == "Como esta"
    assert has_files(message)
    assert not has_files(plain)


def test_an_unknown_charset_does_not_lose_the_reply() -> None:
    """Some letters may be lost, not the whole answer."""
    message = EmailMessage()
    message["Content-Type"] = 'text/plain; charset="made-up"'
    message.set_payload("Una bufanda")

    assert reply_text(message) == "Una bufanda"


@pytest.mark.parametrize(
    "html",
    [
        "<p>Un libro</p><![ x ]>",
        "<![if !mso]><p>Un libro</p><![endif]>",
        "<!--[if mso]><p>Para Outlook</p><![endif]--><p>Un libro</p>",
        "<!--[if !mso]><!--><p>Un libro</p><!--<![endif]-->",
    ],
)
def test_the_marks_outlook_leaves_are_not_text(html: str) -> None:
    """The parser fails on some; and the end of a comment has to stay where it is."""
    assert html_to_text(html).strip() == "Un libro"
