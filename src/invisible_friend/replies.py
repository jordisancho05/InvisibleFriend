"""Understanding the replies to the email that asks for gift ideas.

Pure text work, with no mailbox and no files: what somebody actually wrote in a
reply (without the quoted original, the "wrote:" line or the phone's signature),
and whether it holds ideas or just says that they do not know.

The phrases that mean "I don't know" live in the language catalogues, one list
per language, and every list is tried whatever the language of the window: people
answer in their own. A phrase nobody foresaw does no harm: the words are always
kept, and whoever gives to that person reads them as they were written.
"""

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from functools import cache
from html.parser import HTMLParser

from invisible_friend.i18n import Catalog, available_languages

# In the subject, one word for the whole request and a number for each person, so a
# reply is matched to whoever got that email even if it comes from another address or
# from a mailbox that two of them share.
CODE_LETTERS = "BCDFGHJKLMNPQRSTVWXZ"  # without vowels it can never spell a word
CODE_LENGTH = 6

# Longer than any list of ideas; a pasted web page is cut here.
MAX_LENGTH = 4000

# The line a mail program puts before the quoted original: "El vie, 12 dic 2026 a las
# 10:00, Santa (<santa@example.com>) escribió:". It can be wrapped over a few lines, and it
# comes in the language of whoever answers. Right above the quote its shape gives it away in
# any language: it says who and when, and ends in a colon.
_WHO = re.compile(r"[^\s<>()@]{1,64}@[^\s<>()@]{1,255}")
_YEAR = re.compile(r"(?<!\d)(?:20\d\d|\d{1,4}([./-])\d{1,2}\1\d{1,4})(?!\d)")
_TIME = re.compile(r"(?<!\d)\d{1,2}[:.]\d\d(?!\d)")
_STARTS_WITH_WHO = re.compile(rf"\s*[<(]*{_WHO.pattern}")
_HEAD_LINES = 4
_LINE_WIDTH = 70  # mail programs wrap a bit further; a line shorter than this ended there
# Without marks in the quote there is only the wording to go by.
_WROTE_START = re.compile(r"\s*(?:el|en|on|le|em|am|il|a|missatge de)\b.*\d", re.IGNORECASE)
_WROTE_END = re.compile(
    r"\b(?:escribió|escribio|va escriure|ha escrit|del dia .*|wrote|a écrit|escreveu|schrieb"
    r"|ha scritto)\s*:\s*$",
    re.IGNORECASE,
)
# Outlook quotes without marks, under a rule or a block of headers. In a language that is
# not here, the block is known by the code in its subject.
_ORIGINAL = re.compile(
    r"\s*(?:_{10,}|-{2,}\s*(?:mensaje original|mensaje reenviado|missatge original"
    r"|original message|forwarded message)\s*-{2,})\s*$",
    re.IGNORECASE,
)
_HEADER_FROM = re.compile(r"\s*\*?(?:de|from)\s*:", re.IGNORECASE)
_HEADER_OTHER = re.compile(
    r"\s*\*?(?:enviado(?: el)?|enviat|sent|fecha|date|para|per a|to|asunto|assumpte|subject)\s*:",
    re.IGNORECASE,
)
_HEADER_ANY = re.compile(r"\s*\*?[^\W\d_][^:：]{0,24}[:：]")
_CODE = re.compile(rf"\b[{CODE_LETTERS}]{{{CODE_LENGTH}}}-\d{{1,6}}\b")
_SIGNATURE = re.compile(
    r"\s*(?:enviado desde|enviat des d|sent from|obtener outlook|obtén outlook|get outlook)\b.*",
    re.IGNORECASE,
)

# The line mail programs put above a signature: with a space at the end, which nobody types.
_SIGNATURE_LINE = "-- "

_BLOCKS = {"p", "div", "tr", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6"}
_SKIPPED = {"head", "style", "script", "title", "blockquote"}


@dataclass(frozen=True)
class Reply:
    """One answer to the email that asks for ideas."""

    id: str  # the message's own id, so that no answer is ever read twice
    when: datetime
    text: str
    files: bool = False


def reference(code: str, number: int) -> str:
    """What the subject carries to know whose answer it is: "BCDFGH-7"."""
    return f"{code}-{number}"


def number_in(subject: str, code: str) -> int | None:
    """The number of the person a reply's subject belongs to, if it carries the code."""
    match = re.search(rf"\b{re.escape(code)}-(\d{{1,6}})\b", subject, re.IGNORECASE)
    return int(match.group(1)) if match else None


class _HtmlText(HTMLParser):
    """The visible text of an HTML reply, without what it quotes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.pieces: list[str] = []
        self._skipping: str | None = None  # the tag whose content is being left out
        self._depth = 0
        self._link = ""
        self._link_from = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._skipping:
            self._depth += tag == self._skipping
            return
        values = {name: value or "" for name, value in attrs}
        quoted = "gmail_quote" in values.get("class", "") or values.get("id") == "divRplyFwdMsg"
        if tag in _SKIPPED or (tag == "div" and quoted):
            self._skipping, self._depth = tag, 1
        elif tag == "br" or tag in _BLOCKS:
            self.pieces.append("\n")
        elif tag == "li":
            self.pieces.append("\n- ")
        elif tag == "a":
            self._link, self._link_from = values.get("href", ""), len(self.pieces)

    def handle_endtag(self, tag: str) -> None:
        if self._skipping:
            self._depth -= tag == self._skipping
            if not self._depth:
                self._skipping = None
        elif tag in _BLOCKS:
            self.pieces.append("\n")
        elif tag == "a" and self._link.startswith("http"):
            # "These shoes" says nothing without the address behind it.
            if self._link not in "".join(self.pieces[self._link_from :]):
                self.pieces.append(f" <{self._link}>")
            self._link = ""

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.pieces.append(re.sub(r"\s+", " ", data))


# Outlook's "<![if !mso]>" marks and the like. The parser fails on the ones it does not
# know. The end of a comment ("<![endif]-->") is left alone: without it, everything after
# would be part of the comment.
_MARKS = re.compile(r"<!\[[^<>]*(?<!--)>")


def html_to_text(html: str) -> str:
    """The text a person reads in an HTML message, leaving out quoted messages."""
    parser = _HtmlText()
    parser.feed(_MARKS.sub("", html))
    parser.close()
    return "".join(parser.pieces)


def reply_text(message: EmailMessage) -> str:
    """What the sender of a reply wrote in it; empty when there is nothing but files."""
    for kind, convert in (("text/plain", str), ("text/html", html_to_text)):
        parts = [
            convert(_content(part))
            for part in message.walk()
            if part.get_content_type() == kind
            and not part.get_filename()
            and part.get_content_disposition() != "attachment"
        ]
        text = clean_reply(_whole_characters("\n".join(parts)))
        if text:
            return text
    return ""


def has_files(message: EmailMessage) -> bool:
    """Whether the reply carries pictures or files, which the app does not pass on."""
    return any(
        part.get_content_disposition() == "attachment" or part.get_content_maintype() == "image"
        for part in message.walk()
    )


def _content(part: EmailMessage) -> str:
    """A text part, decoded as well as possible: a wrong charset loses letters, not the reply."""
    try:
        return str(part.get_content())
    except (LookupError, ValueError, KeyError):
        payload = part.get_payload(decode=True)
        return payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""


def _whole_characters(text: str) -> str:
    """The same text with a mark where half a character came: it could not be saved or sent."""
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def clean_reply(text: str) -> str:
    """Leave only what the person wrote: no quoted original, no signature of the phone."""
    lines = [
        line if line == _SIGNATURE_LINE else line.rstrip()
        for line in text.replace("\xa0", " ")
        .replace("\u200b", "")
        .replace("\r\n", "\n")
        .replace("\r", "\n")
        .split("\n")
    ]
    lines = _without_quotes(lines)
    for index, line in enumerate(lines):
        if line in (_SIGNATURE_LINE, "--", "—"):
            if line == _SIGNATURE_LINE or any(above.strip() for above in lines[:index]):
                lines = lines[:index]  # a signature starts here
                break
            lines[index] = ""  # a line drawn before their ideas: what follows is theirs
    kept = "\n".join(line for line in lines if not _SIGNATURE.fullmatch(line))
    kept = re.sub(r"\n{3,}", "\n\n", kept).strip()
    return kept if len(kept) <= MAX_LENGTH else f"{kept[:MAX_LENGTH].rstrip()}…"


def _without_quotes(lines: list[str]) -> list[str]:
    """Drop the quoted original, wherever it is: people also answer below it."""
    kept: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        if _starts_original(lines, index):
            del kept[_head_from(_without_greeting(kept)) :]
            break
        if line.lstrip().startswith(">"):
            if index == 0 or not lines[index - 1].lstrip().startswith(">"):
                del kept[_head_from(kept) :]
            index += 1
            continue
        if _WROTE_END.search(line):
            start = _wrote_from(kept, line)
            if start is not None:
                del kept[start:]
                following = next((later for later in lines[index + 1 :] if later.strip()), "")
                if not following.lstrip().startswith(">"):
                    break  # quoted without marks: everything below is the original
                index += 1
                continue
        kept.append(line)
        index += 1
    return kept


def _head_from(kept: list[str]) -> int:
    """
    Where the "On Friday, X wrote:" at the end of `kept` starts; its length without one.

    To be called where a quote starts: only there is a line of that shape not somebody's own.
    """
    end = len(kept)
    while end and not kept[end - 1].strip():
        end -= 1
    if not end or not _readable(kept[end - 1]).endswith((":", "：")):
        return len(kept)
    found = None
    for start in range(end - 1, max(end - _HEAD_LINES, 0) - 1, -1):
        head = _readable(" ".join(kept[start:end]))
        above = kept[start - 1].strip() if start else ""
        wrapped = above and len(above) + len(kept[start].split()[0]) >= _LINE_WIDTH
        year, time = _YEAR.search(head), _TIME.search(head)
        if _WHO.search(head) and (year or time):
            # A long name leaves the address for the next line.
            return start - 1 if wrapped and _STARTS_WITH_WHO.match(kept[start]) else start
        if found is None and year and time:
            found = start  # some programs leave the address out; if not, it is just above
        if not above or (found is not None and not wrapped):
            break
    return len(kept) if found is None else found


def _readable(line: str) -> str:
    """A line without the invisible marks that right-to-left languages put around names."""
    return "".join(char for char in line if unicodedata.category(char) != "Cf").strip()


def _without_greeting(kept: list[str]) -> list[str]:
    """The lines without the greeting of our own email, which goes right before its text."""
    end = len(kept)
    while end and not kept[end - 1].strip():
        end -= 1
    return kept[: end - 1] if end and _greetings().fullmatch(kept[end - 1].strip()) else kept


def _wrote_from(before: list[str], line: str) -> int | None:
    """Where in `before` the "On Friday, X wrote:" that ends in `line` starts, if it is one."""
    if _WROTE_START.match(line):
        return len(before)
    for back in (1, 2):
        if len(before) >= back and _WROTE_START.match(before[-back]):
            return len(before) - back
    return None


def _starts_original(lines: list[str], index: int) -> bool:
    """Whether the original message, quoted without marks, starts at this line."""
    line = lines[index]
    if _ORIGINAL.fullmatch(line):
        return True
    if _HEADER_FROM.match(line):
        nearby = lines[index + 1 : index + 6]
        if sum(1 for other in nearby if _HEADER_OTHER.match(other)) >= 2:
            return True
    if _HEADER_ANY.match(line) and _WHO.search(line):
        nearby = lines[index + 1 : index + 7]
        if any(_HEADER_ANY.match(other) and _CODE.search(other) for other in nearby):
            return True
    flat = " ".join(line.split()).casefold()
    return len(flat) >= _OPENING and any(
        opening.startswith(flat[:_OPENING]) for opening in _openings()
    )


# How much of a line has to match our own email for it to be recognised as quoted: mail
# programs wrap the lines, each at its own width.
_OPENING = 30


@cache
def _openings() -> tuple[str, ...]:
    """The first sentence of the emails that ask for ideas, in every language."""
    return tuple(
        " ".join(Catalog(code).text(key).split()).casefold()
        for code in available_languages()
        for key in ("wishes.email_intro", "wishes.reminder_intro")
    )


@cache
def _greetings() -> re.Pattern[str]:
    """How our emails greet anybody, in every language."""
    return re.compile(
        "|".join(
            ".+".join(map(re.escape, Catalog(code).text("email.greeting", name="\n").split("\n")))
            for code in available_languages()
        )
    )


# Gifts written like a word that says nothing: "té", also without its accent after an
# article ("me gusta el te"), and "un puf", which alone is only a sigh.
_GIFT = re.compile(r"\bté\b|\b(?:un|el|del)\s+(?:te|puf)\b", re.IGNORECASE)

# A picture can be the whole answer: headphones, a book, a cup of coffee...
_EMOJI = re.compile("[\u2300-\u23ff\u2600-\u27bf\U0001f1e6-\U0001faff]")
# ...but not a thumb up, a face, a heart or Christmas decorations (nor what only changes
# another one: skin tones, the signs of man and woman).
_COURTESY_EMOJI = re.compile(
    "[\u2603\u2640\u2642\u2705\u2713\u2714\u2728\u2744\u2763\u2764\u26c4"
    "\U0001f381\U0001f384\U0001f385\U0001f389\U0001f38a\U0001f3fb-\U0001f3ff"
    "\U0001f44b-\U0001f44d\U0001f44f\U0001f493-\U0001f49f\U0001f4aa\U0001f5a4"
    "\U0001f600-\U0001f644\U0001f646-\U0001f64f\U0001f90d\U0001f90e\U0001f910-\U0001f917"
    "\U0001f919-\U0001f91e\U0001f920-\U0001f92f\U0001f932\U0001f937\U0001f970-\U0001f97a"
    "\U0001f9e1\U0001fae0-\U0001fae8\U0001faf6]"
)


def plain_words(text: str) -> str:
    """Lowercase words without accents or punctuation: 'No SÉ!!' -> 'no se'."""
    flat = unicodedata.normalize("NFKD", text.casefold())
    flat = "".join(char for char in flat if not unicodedata.combining(char))
    flat = re.sub(r"(.)\1{2,}", r"\1", flat)  # "nooo seee"
    return " ".join(re.findall(r"[^\W_]+", flat))


@cache
def _unsure_pattern() -> re.Pattern[str]:
    """Every catalogue's ways of saying "I don't know"; a `*` stands for up to two words."""
    phrases = {
        phrase.strip()
        for code in available_languages()
        for phrase in Catalog(code).text("wishes.phrases_unsure").split("|")
        if phrase.strip()
    }
    # The longest first: "no se me ocurre nada" before "no se".
    ordered = sorted(phrases, key=lambda phrase: (-len(phrase), phrase))
    return re.compile(
        r"\b(?:" + "|".join(p.replace("* ", r"(?:\w+ ){0,2}") for p in ordered) + r")\b"
    )


@cache
def _courtesies() -> frozenset[str]:
    """Whole messages that only say "got it": "vale" alone, but not "un vale para un spa"."""
    return frozenset(
        phrase.strip()
        for code in available_languages()
        for phrase in Catalog(code).text("wishes.phrases_courtesy").split("|")
    )


@cache
def _word_list(key: str) -> frozenset[str]:
    """The words of a list of the catalogues, in every language."""
    return frozenset(
        word for code in available_languages() for word in Catalog(code).text(key).split()
    )


def _is_courtesy(words: str, own: set[str]) -> bool:
    """Whether a message only greets, thanks or says "got it"; `own` is the writer's name."""
    return words in _courtesies() or all(
        word in own or word in _word_list("wishes.words_courtesy") or _is_letter(word)
        for word in words.split()
    )


def _is_letter(word: str) -> bool:
    """A lone letter says nothing: an initial, "y", "a"... In Japanese or Chinese it may."""
    return len(word) == 1 and word.isascii() and word.isalpha()


def classify(text: str, name: str = "") -> str:
    """
    What a message holds.

    Args:
        text: The message, already clean
        name: Who wrote it: a signature is not an idea

    Returns:
        "ideas" when it mentions anything at all; "unsure" when it does not say what they
        would like, be it a doubt ("no idea") or words that depend on what they wrote
        before ("not that one"); and "nothing" when it is empty or only courtesy ("ok,
        thanks"), the one kind that nobody needs to read
    """
    if _GIFT.search(unicodedata.normalize("NFC", text)):
        return "ideas"
    words, own = plain_words(text), set(plain_words(name).split())
    rest, doubts = _unsure_pattern().subn(" ", words)
    if not doubts and _EMOJI.search(_COURTESY_EMOJI.sub("", text)):
        return "ideas"
    if _is_courtesy(words, own):
        return "nothing"
    ignored = _word_list("wishes.words_filler") | own
    if any(word not in ignored and not _is_letter(word) for word in rest.split()):
        return "ideas"
    return "unsure"
