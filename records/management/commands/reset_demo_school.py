"""Remove the records that seed_demo_school created, and nothing else. Real records are never deleted."""
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import ProtectedError, RestrictedError

from config.storage import private_storage
from intake.models import Confirmation, TeacherApplication
from office.demo import MARKER, TRACKED, tracked
from office.management.commands.backup_school import make_backup
from office.models import AuditLog, DemoRecord, SeedMarker
from office.signals import audit_paused
from records.management.commands.seed_demo_school import refuse_real_records
from records.models import Assignment, Fee, GatewayOrder, Payment, Result, SharedDocument, Student


class Command(BaseCommand):
    help = "Delete only the demo school. Without --yes it shows what would be removed."

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Confirm the removal. A backup is made first on SQLite.")
        parser.add_argument("--reseed", action="store_true", help="Create a fresh demo school afterwards.")

    def handle(self, *args, **options):
        if not SeedMarker.objects.filter(name=MARKER).exists():
            raise CommandError("There is no demo school in this database.")
        if not options["yes"]:
            for label in TRACKED:
                count = tracked(label).count()
                if count:
                    self.stdout.write(f"{count:6}  {label.split('.')[1]}")
            self.stdout.write("Nothing was deleted. Run again with --yes to delete these records and everything attached to them.")
            return
        if options["reseed"]:
            refuse_real_records()  # before anything is deleted
        people = tracked("records.Student")
        guests = Student.objects.filter(classroom__in=tracked("records.Classroom")).exclude(pk__in=people.values("pk"))
        if guests.exists():
            raise CommandError(f"{guests.count()} students were added to demo sections by hand, starting with {guests.first()}. Move or delete them in the office first. Nothing was deleted.")
        if connection.vendor == "sqlite":
            self.stdout.write(f"Backup saved to {make_backup()}")
        files = [row.resume.name for row in tracked("intake.TeacherApplication") if row.resume] + [row.file.name for row in tracked("records.SharedDocument") if row.file]
        files += [name for name in Assignment.objects.filter(classroom__in=tracked("records.Classroom")).exclude(attachment="").values_list("attachment", flat=True)]
        token = audit_paused.set(True)
        try:
            with transaction.atomic():
                # Payments, fees and marks added live for fictional students belong to the demo as well.
                fees = Fee.objects.filter(student__in=people)
                for rows in (GatewayOrder.objects.filter(fee__in=fees), Payment.objects.filter(fee__in=fees), fees, Result.objects.filter(student__in=people),
                             Confirmation.objects.filter(recipient__endswith=".example.test"), Confirmation.objects.filter(recipient__endswith="@example.test")):
                    rows.delete()
                for label in TRACKED:
                    tracked(label).delete()
                DemoRecord.objects.all().delete()
                SeedMarker.objects.filter(name=MARKER).delete()
                AuditLog.objects.create(action="action", model="Demo data", label="Demo school removed")
        except (ProtectedError, RestrictedError) as error:
            blockers = getattr(error, "protected_objects", None) or getattr(error, "restricted_objects", [])
            names = sorted({f"{b._meta.verbose_name} “{b}”" for b in list(blockers)[:5]})
            raise CommandError(f"Records added by hand still use the demo school: {', '.join(names)}. Nothing was deleted. Remove them in the office first.")
        finally:
            audit_paused.reset(token)
        for name in files:
            private_storage().delete(name)
        cache.delete("demo-school")
        self.stdout.write("The demo school was removed. School profile wording stays until you edit it.")
        if options["reseed"]:
            call_command("seed_demo_school", stdout=self.stdout)
