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
from invisible_friend.templates.email_template import EmailTemplate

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
    "Això no",
    "Tant me fa",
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


ADDRESS = "organiser.invisible@example.com"
# What each program puts above the quote, wrapped where it wraps it.
HEADS = {
    "catalan": f"Missatge de l'adreça <{ADDRESS}> del dia dv., 11 de\ndes. 2026 a les 3:00:",
    "catalan, with a name": f"Missatge de Santa 05 <{ADDRESS}> del dia dv., 11 de\n"
    "des. 2026 a les 3:00:",
    "catalan, with a long name": "Missatge de Associació de Veïns del Barri de Dalt de la Vila\n"
    f"<{ADDRESS}> del dia dv., 11 de des. 2026 a\nles 3:00:",
    "name cut": "Missatge de Maria del Carme Fernández de la Torre i Montserrat <\n"
    f"{ADDRESS}> del dia dv., 11 de des. 2026 a les 3:00:",
    "galician": f"O ven, 11 dec 2026 ás 3:00, Santa (<{ADDRESS}>) escribiu:",
    "basque": f"Santa (<{ADDRESS}>) erabiltzaileak hau idatzi du (2026 abe. 11(a),\nor. (3:00)):",
    "french": f"Le ven. 11 déc. 2026 à 03:00, Santa <{ADDRESS}> a écrit :",
    "german": f"Am Fr., 11. Dez. 2026 um 03:00 Uhr schrieb Santa <{ADDRESS}>:",
    "italian": f"Il giorno ven 11 dic 2026 alle ore 03:00 Santa <{ADDRESS}> ha\nscritto:",
    "portuguese": f"Santa <{ADDRESS}> escreveu (sexta, 11/12/2026 à(s) 03:00):",
    "russian": f"пт, 11 дек. 2026 г. в 03:00, Santa <{ADDRESS}>:",
    "chinese": f"Santa <{ADDRESS}> 于2026年12月11日周五 03:00写道：",
    "arabic": "\u202bفي الجمعة، 11 ديسمبر 2026 في 3:00 ص تمت كتابة ما يلي بواسطة\n"
    f"\u202aSanta\u202c\u200f <\u202a{ADDRESS}\u202c\u200f>:\u202c",
    "without the address": "11/12/26 03:00 tarihinde Santa yazdı:",
}


@pytest.mark.parametrize("gap", ["\n\n", "\n"], ids=["blank line", "together"])
@pytest.mark.parametrize("head", HEADS.values(), ids=HEADS)
def test_the_line_above_the_quote_is_known_in_any_language(head: str, gap: str) -> None:
    """It comes in the language of whoever answers, and it made "no idea" look like an idea."""
    quote = "\n\n> Hola Bob,\n>\n> Dentro de poco haremos el sorteo\n"

    text = clean_reply(f"Ni idea, la verdad{gap}{head}{quote}")

    assert text == "Ni idea, la verdad"
    assert classify(text, "Bob") == "unsure"
    assert clean_reply(f"{head}{quote}\nUna bufanda") == "Una bufanda", "answered below"


@pytest.mark.parametrize("head", HEADS.values(), ids=HEADS)
def test_the_line_above_our_own_email_is_known_without_marks_too(head: str) -> None:
    """Some programs copy the original as it is: its greeting and that line go with it."""
    original = EmailTemplate.render_wishes_body("Bob")

    assert clean_reply(f"Una bufanda\n\n{head}\n\n{original}") == "Una bufanda"


@pytest.mark.parametrize(
    "theirs",
    [
        "Una bufanda",
        "Una bufanda\nUn libro",
        "Pregunta a mi hermana, ana@example.com\nUna bufanda",
        "Una bufanda azul, unos guantes a juego, o si no una novela de misterio larga",
    ],
)
@pytest.mark.parametrize("head", ["without the address", "german", "catalan"])
def test_what_they_wrote_right_above_that_line_is_never_lost(theirs: str, head: str) -> None:
    """Better a line too many than an idea lost."""
    assert clean_reply(f"{theirs}\n{HEADS[head]}\n> Hola") == theirs


@pytest.mark.parametrize(
    "text",
    [
        "Talla 42:",
        "Una novela, por ejemplo la edición de 2026 de esta colección:",
        "Entradas para el concierto de las 21:30:",
    ],
)
def test_an_answer_that_ends_in_a_colon_is_not_that_line(text: str) -> None:
    """Some people answer between the lines of the original."""
    assert clean_reply(f"{text}\n> ¿Qué te gustaría?\nGracias") == f"{text}\nGracias"


@pytest.mark.parametrize(
    "names",
    [
        ("De", "Data", "A", "Tema"),
        ("Von", "Gesendet", "An", "Betreff"),
        ("De ", "Envoyé ", "À ", "Objet "),
        ("Da", "Inviato", "A", "Oggetto"),
    ],
    ids=["catalan", "german", "french", "italian"],
)
def test_a_block_of_headers_is_known_by_the_code_of_the_request(names: tuple[str, ...]) -> None:
    """Outlook quotes under them, without marks and in the language of whoever answers."""
    values = (f"Santa <{ADDRESS}>", "11 12 2026 3:00", "Bob", f"Ideas ({reference('BCDFGH', 2)})")
    block = "\n".join(f"{name}: {value}" for name, value in zip(names, values, strict=True))

    assert clean_reply(f"Una bufanda\n\n{block}\n\nHola Bob,") == "Una bufanda"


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


@pytest.mark.parametrize(
    ("text", "kept"),
    [
        ("Un libro\n-- \nAlice\n600 000 000", "Un libro"),
        ("Un libro\n--\nAlice", "Un libro"),
        ("Un libro\n\u2014\nAlice", "Un libro"),
        ("--\nUn libro\nY té", "Un libro\nY té"),
        ("\u2014\n\nUn libro", "Un libro"),
        ("-- \nAlice\n600 000 000", ""),
    ],
    ids=[
        "signature",
        "signature without its space",
        "signature under a dash",
        "a line drawn before the ideas",
        "a dash before the ideas",
        "nothing but the signature",
    ],
)
def test_a_line_of_dashes_cuts_the_signature_and_never_the_ideas(text: str, kept: str) -> None:
    """Only the exact mark of a signature cuts with nothing above it."""
    assert clean_reply(text) == kept
