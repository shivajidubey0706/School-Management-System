"""Remind families about unpaid fees. Suitable for a weekly scheduled task."""
from django.core.management.base import BaseCommand
from django.test.utils import override_settings

from intake.notifications import email_state
from office import reminders


class Command(BaseCommand):
    help = "Send portal and email reminders for fees that are overdue or due within 7 days. Nobody is reminded twice within 7 days."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Send. Without this, only the numbers are shown.")

    def handle(self, *args, **options):
        rows = reminders.families_owing()
        waiting = sum(not row["recent"] for row in rows)
        if not options["yes"]:
            self.stdout.write(f"{len(rows)} students have fees due. {waiting} would be reminded. Email: {email_state()}. Run again with --yes to send.")
            return
        with override_settings(EMAIL_IN_BACKGROUND=False):  # finish sending before this command ends
            self.stdout.write(f"Reminders sent for {reminders.send(rows)} students. Email: {email_state()}.")
