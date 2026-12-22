"""Email templates for the assignments.

The identifiers are English; every line the participants read comes from the
language catalogues in ``locales/`` (Spanish by default, English too).
"""

from invisible_friend.i18n import DEFAULT_LANGUAGE, Catalog
from invisible_friend.models import GiftDetails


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
