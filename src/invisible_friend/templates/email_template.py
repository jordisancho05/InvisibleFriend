"""Email templates for the assignments.

The identifiers are English; every line the participants read comes from the
language catalogues in ``locales/`` (Spanish by default, English too).
"""

from invisible_friend.i18n import DEFAULT_LANGUAGE, Catalog
from invisible_friend.models import GiftDetails, Wish


class EmailTemplate:
    """Templates for the Secret Santa emails."""

    @staticmethod
    def subject(language: str = DEFAULT_LANGUAGE) -> str:
        """The subject line, which never reveals the assignment."""
        return Catalog(language).text("email.subject")

    @staticmethod
    def render_body(
        name: str,
        assigned_person: str,
        gift: GiftDetails | None = None,
        language: str = DEFAULT_LANGUAGE,
        wish: Wish | None = None,
    ) -> str:
        """
        Render the plain-text email body.

        The lines are assembled one by one, so no source indentation can reach the
        participant's inbox.

        Args:
            name: Name of the recipient
            assigned_person: Name of their secret friend
            gift: Exchange date and budget; the defaults when omitted
            language: Language code of the email
            wish: What the secret friend would like; None (nobody was asked) says nothing

        Returns:
            Formatted email body
        """
        text = Catalog(language).text
        details = gift if gift is not None else GiftDetails()
        date = EmailTemplate.exchange_date(details, language)
        lines = [
            text("email.greeting", name=name),
            "",
            text("email.congrats"),
            "",
            text("email.assigned", assigned=assigned_person),
            "",
            *EmailTemplate._wish_lines(assigned_person, wish, language),
            text("email.remember"),
            f"- {text('email.prepare')}",
            f"- {text('email.exchange', date=date)}",
            f"- {EmailTemplate.budget(details, language)}",
            f"- {text('email.secret')}",
            f"- {text('email.enjoy')}",
            "",
            text("email.thanks"),
        ]
        return "\n".join(lines) + "\n"

    @staticmethod
    def _wish_lines(name: str, wish: Wish | None, language: str) -> list[str]:
        """What the secret friend asked for, in their own words, each message apart."""
        if wish is None:
            return []
        text = Catalog(language).text
        lines = [text(f"wishes.draw_{wish.state}", name=name), ""]
        for index, message in enumerate(wish.texts):
            if index:
                lines += [text("wishes.draw_later"), ""]
            lines += [f"    {line}".rstrip() for line in message.splitlines()]
            lines.append("")
        return lines

    @staticmethod
    def wishes_subject(
        reference: str, reminder: bool = False, language: str = DEFAULT_LANGUAGE
    ) -> str:
        """Subject of the email that asks for ideas, with the code that identifies the reply."""
        key = "wishes.reminder_subject" if reminder else "wishes.email_subject"
        return Catalog(language).text(key, reference=reference)

    @staticmethod
    def render_wishes_body(
        name: str,
        gift: GiftDetails | None = None,
        reminder: bool = False,
        language: str = DEFAULT_LANGUAGE,
    ) -> str:
        """The email that asks somebody what they would like, or reminds them to answer."""
        text = Catalog(language).text
        details = gift if gift is not None else GiftDetails()
        date = EmailTemplate.exchange_date(details, language)
        lines = [
            text("email.greeting", name=name),
            "",
            # Known to `replies.py`, which cuts the quoted original from a reply here.
            text("wishes.reminder_intro" if reminder else "wishes.email_intro"),
            "",
            f"- {text('wishes.email_free')}",
            f"- {text('wishes.email_unsure')}",
            f"- {text('wishes.email_change')}",
            f"- {text('wishes.email_words')}",
            f"- {text('wishes.email_subject_note')}",
            "",
            text("wishes.email_readers"),
            "",
            f"- {text('email.exchange', date=date)}",
            f"- {EmailTemplate.budget(details, language)}",
            "",
            text("email.test_thanks"),
        ]
        return "\n".join(lines) + "\n"

    @staticmethod
    def exchange_date(gift: GiftDetails, language: str = DEFAULT_LANGUAGE) -> str:
        """The exchange date as the email writes it, with the month's name."""
        catalog = Catalog(language)
        month = catalog.text(f"months.{gift.exchange_month}")
        return catalog.text("email.date", day=gift.exchange_day, month=month)

    @staticmethod
    def budget(gift: GiftDetails, language: str = DEFAULT_LANGUAGE) -> str:
        """The budget sentence: a minimum alone, a single amount or a range."""
        catalog = Catalog(language)
        if gift.max_budget is None:
            return catalog.text("email.budget_min", min=gift.min_budget)
        if gift.max_budget == gift.min_budget:
            return catalog.text("email.budget_fixed", min=gift.min_budget)
        return catalog.text("email.budget_range", min=gift.min_budget, max=gift.max_budget)

    @staticmethod
    def test_subject(language: str = DEFAULT_LANGUAGE) -> str:
        """Subject of the test email that checks every address before the draw."""
        return Catalog(language).text("email.test_subject")

    @staticmethod
    def render_test_body(name: str, language: str = DEFAULT_LANGUAGE) -> str:
        """The test email: greets the person and says no draw has been made yet."""
        text = Catalog(language).text
        lines = [
            text("email.greeting", name=name),
            "",
            text("email.test_line"),
            "",
            text("email.test_next"),
            "",
            text("email.test_thanks"),
        ]
        return "\n".join(lines) + "\n"
