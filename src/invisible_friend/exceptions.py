"""Custom exceptions for Invisible Friend."""


class InvisibleFriendError(Exception):
    """Base exception for the Invisible Friend project."""

    pass


class ConfigError(InvisibleFriendError):
    """Configuration error."""

    pass


class EmailError(InvisibleFriendError):
    """Error while sending an email."""

    pass


class ServerUnreachableError(EmailError):
    """No conversation with the mail server: no network, a wrong address, a timeout."""

    pass


class LoginRejectedError(EmailError):
    """The mail server refused the sender's address or password."""

    pass


class MailboxRefusedError(EmailError):
    """The mail server does not let the sender's account be read over IMAP."""

    pass


class ValidationError(InvisibleFriendError):
    """Validation error."""

    pass


class AssignmentError(InvisibleFriendError):
    """Error while generating the assignments."""

    pass


class ImpossibleDrawError(AssignmentError):
    """The restrictions leave no valid draw at all: proven, not just not found."""

    pass


class AlreadySentError(InvisibleFriendError):
    """This exchange's draw already went out: a second one would contradict it."""

    pass


class WishesUnreadableError(InvisibleFriendError):
    """The file with the gift ideas is there but cannot be read: maybe only for now."""

    pass


class WishesDamagedError(WishesUnreadableError):
    """The file with the gift ideas can be read, but what it says makes no sense."""

    pass
