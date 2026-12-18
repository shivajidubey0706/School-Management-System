"""Remove the fictional records created by seed_school_demo, and nothing else."""
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q

from intake.models import Application, Confirmation, Enquiry, TeacherApplication
from office.models import SeedMarker
from publicsite.models import Article, Event, Testimonial
from records.models import (Classroom, Exam, Fee, FeeStructure, GatewayOrder, Grade, Guardian, Notice, Payment, Result, SharedDocument,
                            StaffMember, Student, Teacher)

# example.test is a reserved domain, so no real applicant can use it.
DEMO_EMAIL = "@example.test"


class Command(BaseCommand):
    help = "Delete DEMO records. Back up first with: manage.py backup_school"

    def add_arguments(self, parser):
        parser.add_argument("--yes", action="store_true", help="Confirm the deletion.")

    def handle(self, *args, **options):
        User = get_user_model()
        students = Student.objects.filter(is_demo=True)
        rooms = Classroom.objects.filter(name__startswith="Demo Class")
        if Student.objects.filter(classroom__in=rooms, is_demo=False).exists():
            raise CommandError("A real student is enrolled in a demo section. Move that student to another section first.")
        if Payment.objects.filter(fee__student__in=students).exclude(mode="demo").exists():
            raise CommandError("A demo student has a payment that is not marked DEMO. Check it in the office before removing demo data.")
        admins = User.objects.filter(is_superuser=True, is_active=True).exclude(username__startswith="sps.demo.")
        if options["yes"] and not admins.exists():
            raise CommandError("Create a real administrator first with: manage.py createsuperuser")
        people = Teacher.objects.filter(is_demo=True), Guardian.objects.filter(is_demo=True), StaffMember.objects.filter(is_demo=True)
        targets = [GatewayOrder.objects.filter(fee__student__in=students), Payment.objects.filter(fee__student__in=students), Fee.objects.filter(student__in=students),
            Result.objects.filter(student__in=students), Exam.objects.filter(name__startswith="Demo "), FeeStructure.objects.filter(name__startswith="Demo "),
            Application.objects.filter(email__endswith=DEMO_EMAIL), TeacherApplication.objects.filter(email__endswith=DEMO_EMAIL), Enquiry.objects.filter(email__endswith=DEMO_EMAIL),
            Confirmation.objects.filter(recipient__endswith=DEMO_EMAIL), students, *people, rooms, Grade.objects.filter(name__startswith="Demo Class"),
            Notice.objects.filter(Q(title__startswith="Demo: ")), SharedDocument.objects.filter(title__startswith="Demo: "),
            Article.objects.filter(category__in=["Demo", "Demo contact", "Sample"]), Event.objects.filter(description__endswith="Sample event."),
            Testimonial.objects.filter(is_sample=True), User.objects.filter(username__startswith="sps.demo.")]
        if not options["yes"]:
            for rows in targets:
                self.stdout.write(f"{rows.count():5}  {rows.model._meta.verbose_name_plural}")
            self.stdout.write("Nothing was deleted. Run again with --yes to delete these records.")
            return
        with transaction.atomic():
            for rows in targets:
                rows.delete()
            for name in ["cohort", "accounts", "principal", "website", "showcase", "people", "academics", "finance", "requests"]:
                SeedMarker.objects.get_or_create(name=name)  # so the next start does not add them again
        self.stdout.write("Demo records removed. Sample website wording stays under School profile until you edit it.")
