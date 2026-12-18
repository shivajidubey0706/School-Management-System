"""Send emails that are waiting, for example after a restart. Suitable for a scheduled task."""
from django.core.management.base import BaseCommand, CommandError

from intake.models import Confirmation
from intake.notifications import drain, email_usable


class Command(BaseCommand):
    help = "Send every waiting email and print the outcome."

    def handle(self, *args, **options):
        if not email_usable():
            raise CommandError("Email is not set up. See EMAIL-SETUP.md.")
        accepted = drain()
        waiting = Confirmation.objects.filter(status=Confirmation.Status.WAITING).count()
        self.stdout.write(f"{accepted} emails accepted by the provider. {waiting} still waiting.")
