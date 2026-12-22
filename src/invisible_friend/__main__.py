"""Application entry point.

    python -m invisible_friend            # simulate the delivery (default)
    python -m invisible_friend --send     # actually send the emails
    python -m invisible_friend --debug    # also record the draw in the log
    python -m invisible_friend --send --hide-draw  # send without printing the draw

Real delivery is always explicit: without `--send` no SMTP connection is opened,
and no credential is read. The settings, the credentials, the draws and the log
live in the app folders (see `paths.py`); the first run from a project checkout
copies its `config/settings.yaml` and `.env` there.
"""

import argparse
import os
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from invisible_friend import __version__
from invisible_friend.config import Config
from invisible_friend.exceptions import InvisibleFriendError
from invisible_friend.history import Delivery, DrawHistory, DrawRecord, prune_all
from invisible_friend.models import Person
from invisible_friend.paths import AppPaths, app_paths, migrate_legacy_files
from invisible_friend.services.email_service import EmailService
from invisible_friend.services.secret_santa import SecretSantaService
from invisible_friend.utils.file_handler import FileHandler
from invisible_friend.utils.logger import configure_logging, get_logger
from invisible_friend.validators import PairValidator

# Named explicitly rather than with __name__: `python -m invisible_friend` runs
# this file as "__main__", which is not a child of the package logger, so its
# records would reach no handler and the whole flow would vanish from the log.
logger = get_logger("invisible_friend.__main__")


class InvisibleFriendApp:
    """Orchestrates the full flow: generate, show, save and deliver."""

    def __init__(
        self,
        config_path: Path | None = None,
        paths: AppPaths | None = None,
        event: str | None = None,
    ) -> None:
        """
        Initialize the application.

        Args:
            config_path: Path to the YAML configuration (the app folder's by default)
            paths: The app folders (resolved for this user and OS by default)
            event: Name or id of the event to draw; by default the one last opened
        """
        logger.info("Initializing Invisible Friend application")
        self.paths = paths or app_paths()
        self.config = Config(config_path or self.paths.settings_file, self.paths.env_file, event)
        self.validator = PairValidator(self.config.restrictions)
        self.secret_santa_service = SecretSantaService(self.validator, self.config.max_attempts)
        self.history = DrawHistory(self.paths.event_history_dir(self.config.event.id))
        logger.info(
            "Event: %s (%s of %s participants take part)",
            self.config.event.name,
            len(self.config.players),
            len(self.config.participants),
        )

    def _build_email_service(self, simulate: bool) -> EmailService:
        """
        Build the email service for this run.

        The credentials are read here and nowhere else, so a simulated run works
        with no `.env` at all — it never opens a connection, so it has no business
        demanding a password.

        Args:
            simulate: If True, no credential is read from the environment

        Returns:
            An EmailService, without credentials when simulating
        """
        sender, password = (
            ("", "")
            if simulate
            else (
                self.config.email_sender,
                self.config.email_password,
            )
        )
        return EmailService(
            self.config.smtp_server,
            self.config.smtp_port,
            sender,
            password,
            gift=self.config.gift,
            language=self.config.language,
        )

    def generate_assignments(self) -> dict[Person, Person]:
        """
        Generate the Secret Santa assignments.

        Returns:
            Assignments dict
        """
        try:
            # Only the people taking part this time; the others keep their place
            # (and their restrictions) in the list for the next draw.
            return self.secret_santa_service.generate_assignments(self.config.players)
        except InvisibleFriendError as e:
            logger.error("Error generating assignments: %s", e)
            raise

    def show_assignments(self, assignments: dict[Person, Person]) -> None:
        """
        Print the assignments to the console.

        Args:
            assignments: Assignments dict
        """
        self.secret_santa_service.print_assignments(assignments)

    def save_assignments(self, assignments: dict[Person, Person], path: Path | None = None) -> None:
        """
        Save the assignments to a JSON file.

        Args:
            assignments: Assignments dict
            path: Where to save (the app data folder's assignments.json by default)
        """
        destination = path or self.paths.draw_file(self.config.event.id)
        formatted = self.secret_santa_service.get_formatted_assignments(assignments)
        FileHandler.save_assignments(destination, formatted)
        logger.info("Assignments saved to %s", destination)

    def send_emails(
        self, assignments: dict[Person, Person], simulate: bool = True
    ) -> tuple[int, int]:
        """
        Send the assignment emails.

        Args:
            assignments: Assignments dict
            simulate: If True, only simulate without sending

        Returns:
            Tuple (successful, failed)
        """
        formatted = self.secret_santa_service.get_formatted_assignments(assignments)
        emails = {p.name: p.email for p in self.config.participants}
        email_service = self._build_email_service(simulate)

        return email_service.send_assignments(formatted, emails, simulate=simulate)

    def deliver(
        self,
        assignments: dict[Person, Person],
        progress: Callable[[int, int], None] | None = None,
    ) -> tuple[int, int, Path]:
        """
        Really send the emails, keeping the draw in the history.

        The command line and the window both deliver through here, so a draw that
        went out is always archived the same way: once signed in and before the
        first email, then person by person. If the delivery is cut short, the
        history still says who already has theirs, so the rest can be resent the
        same draw instead of everybody getting a second, different one.

        Args:
            assignments: Assignments dict
            progress: Called with (done, total) after each recipient

        Returns:
            Tuple (successful, failed, history record)

        Raises:
            ConfigError: If the sender's credentials are missing
            EmailError: If the SMTP session cannot be opened at all (nothing was
                sent and nothing is archived)
            InvisibleFriendError: If the draw cannot be archived (nothing was sent)
        """
        formatted = self.secret_santa_service.get_formatted_assignments(assignments)
        emails = {p.name: p.email for p in self.config.participants}
        email_service = self._build_email_service(simulate=False)
        records: list[DrawRecord] = []  # the record as last saved, once there is one

        def archive() -> None:
            records.append(
                self.history.archive(
                    formatted, language=self.config.language, gift=self.config.gift
                )
            )
            logger.info("Draw archived to %s", records[-1].path)

        def note(name: str, delivered: bool) -> None:
            now = datetime.now().replace(microsecond=0)
            delivery = Delivery(emails.get(name, ""), delivered, now)
            try:
                records[-1] = self.history.update_deliveries(records[-1], {name: delivery})
            except InvisibleFriendError:
                # The draw itself is safe on disk; stopping now would leave the
                # rest of the people without their email.
                logger.warning("Could not note in the history how the email to %s went", name)

        successful, failed = email_service.send_assignments(
            formatted, emails, progress=progress, on_delivery=note, on_session=archive
        )
        return successful, failed, records[-1].path

    def run(
        self, send: bool = False, output_path: Path | None = None, hide_draw: bool = False
    ) -> None:
        """
        Run the full application flow.

        Args:
            send: If True, actually send the emails; otherwise only simulate
            output_path: Where to save the assignments JSON (the app data folder's by default)
            hide_draw: If True, do not print who was drawn for whom. The JSON at
                `output_path` still records it, as the backup for a failed email
        """
        logger.info("=" * 50)
        logger.info("STARTING FULL SECRET SANTA FLOW")
        logger.info("=" * 50)

        logger.info("STEP 1: Generating assignments...")
        assignments = self.generate_assignments()

        if hide_draw:
            # For an organiser who also takes part: the console says how big the
            # draw is, never what it is.
            logger.info(
                "STEP 2: Draw hidden (--hide-draw): %s assignments not shown", len(assignments)
            )
        else:
            logger.info("STEP 2: Showing assignments...")
            self.show_assignments(assignments)

        logger.info("STEP 3: Saving assignments...")
        self.save_assignments(assignments, output_path)

        logger.info("STEP 4: %s emails...", "Sending" if send else "Simulating")
        if send:
            successful, failed, _ = self.deliver(assignments)
        else:
            successful, failed = self.send_emails(assignments, simulate=True)
        print(f"\n✓ Emails {'sent' if send else 'simulated'}: {successful}")
        if failed > 0:
            print(f"✗ Failed emails: {failed}")

        logger.info("=" * 50)
        logger.info("FLOW COMPLETED SUCCESSFULLY")
        logger.info("=" * 50)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """
    Define and parse the command-line arguments.

    Args:
        argv: Arguments to parse (None = sys.argv)

    Returns:
        Namespace with send, debug, hide_draw, config and output
    """
    folders = app_paths()
    parser = argparse.ArgumentParser(
        prog="invisible-friend",
        description="Generate the Secret Santa assignments and deliver them by email.",
    )
    parser.add_argument(
        "--send",
        action="store_true",
        help="actually send the emails (by default it only simulates)",
    )
    # --debug echoes the draw to the console as well as the log file, so it cannot
    # be combined with the flag whose whole job is keeping the draw off the console.
    privacy = parser.add_mutually_exclusive_group()
    privacy.add_argument(
        "--debug",
        action="store_true",
        help="record the draw itself in the log file (off by default, so a normal run "
        "logs only that a message went out, never who was drawn for whom)",
    )
    privacy.add_argument(
        "--hide-draw",
        action="store_true",
        help="do not print who was drawn for whom, for an organiser who also takes part "
        "(the --output JSON still records the draw)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=folders.settings_file,
        help=f"path to the participants YAML (default: {folders.settings_file})",
    )
    parser.add_argument(
        "--event",
        help="name or id of the event to draw (default: the one last opened in the window, "
        "or the first)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help=f"where to save the assignments JSON (default: {folders.data_dir / 'draws'}"
        f"{os.sep}<event>.json)",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser.parse_args(argv)


def adopt_legacy_files(folders: AppPaths) -> None:
    """Copy a checkout's config/settings.yaml and .env into the app folder, the first time."""
    for copied in migrate_legacy_files(folders, Path.cwd()):
        logger.info("Copied %s from the project folder to %s", copied.name, copied.parent)
        print(f"Copied {copied.name} to {copied.parent}")


def main(argv: list[str] | None = None) -> int:
    """
    Run the application from the command line.

    Args:
        argv: Arguments to parse (None = sys.argv)

    Returns:
        0 on success, 1 on a controlled failure
    """
    args = parse_args(argv)
    folders = app_paths()
    # First thing, so even a failure while loading the config is logged at the
    # level the user asked for.
    configure_logging(debug=args.debug, log_dir=folders.log_dir)
    try:
        adopt_legacy_files(folders)
        prune_all(folders.history_dir)
        app = InvisibleFriendApp(args.config, folders, args.event)
        app.run(send=args.send, output_path=args.output, hide_draw=args.hide_draw)
    except InvisibleFriendError as e:
        logger.error("Error: %s", e)
        print(f"❌ Error: {e}")
        return 1
    except Exception as e:  # noqa: BLE001 - last-resort CLI safety net
        logger.exception("Fatal error: %s", e)
        print(f"❌ Fatal error: {e}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
