"""Create the full demo school once. Running it again changes nothing except a missing sign-in file."""
import secrets

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from intake.models import Application, TeacherApplication
from office.demo import MARKER, remember, snapshot
from office.models import AuditLog, SeedMarker
from office.signals import audit_paused
from records.demo_school import DemoSchool
from records.models import Guardian, Student, Teacher

User = get_user_model()
RESERVED = ".test"


def refuse_real_records():
    if settings.DEMO_SCHOOL:  # the separate demo folder, where people registered live during a demo are expected
        return
    real = {"students": Student.objects.filter(is_demo=False), "teachers": Teacher.objects.filter(is_demo=False), "parents": Guardian.objects.filter(is_demo=False),
            "admission applications": Application.objects.exclude(email__endswith=RESERVED), "teaching applications": TeacherApplication.objects.exclude(email__endswith=RESERVED)}
    found = [f"{rows.count()} {name}" for name, rows in real.items() if rows.exists()]
    if found:
        raise CommandError(f"This database holds real records ({', '.join(found)}), so no demo school was added. Use Start-Demo.cmd, which keeps the demo in its own folder.")


class Command(BaseCommand):
    help = "Create a fictional school with 500 students, 30 teachers and 350 parents. It refuses to run next to real records."

    def handle(self, *args, **options):
        self.public = not settings.DEBUG
        if self.public and (settings.DEMO_DATA != "school" or len(settings.DEMO_PASSWORD) < 12):
            raise CommandError("On a server, set DEMO_DATA=school and a DEMO_PASSWORD of at least 12 characters.")
        extra = settings.DEMO_ADMIN_PASSWORD
        if self.public and extra and (len(extra) < 12 or extra == settings.DEMO_PASSWORD):
            raise CommandError("DEMO_ADMIN_PASSWORD needs at least 12 characters and must differ from DEMO_PASSWORD.")
        self.file = settings.DATA_DIR / "DEMO-LOGINS.txt"
        if SeedMarker.objects.filter(name=MARKER).exists():
            self.stdout.write("The demo school already exists. Nothing was added.")
            if self.public:
                self.restore_passwords()
            elif not self.file.exists():
                self.renew_passwords()
            return
        refuse_real_records()
        names = [name for name, _ in DemoSchool.LOGINS if not (self.public and name == "demo.admin" and not extra)]
        passwords = {name: self.server_password(name) if self.public else secrets.token_urlsafe(9) for name in names}
        token = audit_paused.set(True)
        try:
            with transaction.atomic():
                before = snapshot()
                DemoSchool(passwords, with_admin="demo.admin" in names).build()
                count = remember(before)
                SeedMarker.objects.create(name=MARKER)
                AuditLog.objects.create(action="action", model="Demo data", label=f"Demo school created with {count} main records")
        finally:
            audit_paused.reset(token)
        if not self.public:
            self.write_file(passwords)
            self.stdout.write(f"Demo sign-in details are in {self.file}")
        self.stdout.write(f"Demo school created: {Student.objects.filter(is_demo=True).count()} students, {Teacher.objects.filter(is_demo=True).count()} teachers, {Guardian.objects.filter(is_demo=True).count()} parents.")

    def server_password(self, name):
        return settings.DEMO_ADMIN_PASSWORD if name == "demo.admin" else settings.DEMO_PASSWORD

    def restore_passwords(self):
        """Each deploy puts back the passwords from the environment, in case a visitor changed one."""
        for user in User.objects.filter(username__in=[name for name, _ in DemoSchool.LOGINS]):
            password = self.server_password(user.username)
            if password and not user.check_password(password):
                user.set_password(password)
                user.save(update_fields=["password"])
                self.stdout.write(f"The password of {user.username} was set again.")

    def renew_passwords(self):
        passwords = {}
        for name, _ in DemoSchool.LOGINS:
            user = User.objects.filter(username=name).first()
            if user:
                passwords[name] = secrets.token_urlsafe(9)
                user.set_password(passwords[name])
                user.save(update_fields=["password"])
        self.write_file(passwords)
        self.stdout.write(f"The sign-in file was missing, so the demo accounts have new passwords. See {self.file}")

    def write_file(self, passwords):
        lines = ["DEMO SCHOOL SIGN-IN DETAILS", "Fictional people. This file stays on this PC and is never added to Git.", "", "Sign in at /portal/login/", ""]
        for name, role in DemoSchool.LOGINS:
            if name in passwords:
                lines += [f"{role}", f"  Username: {name}", f"  Password: {passwords[name]}", ""]
        people = {row.username: row for row in User.objects.filter(username__in=passwords)}
        child = Student.objects.filter(user__username="demo.student").select_related("classroom").first()
        if child and "demo.parent" in people:
            lines += [f"The parent is linked to {' and '.join(str(s) for s in people['demo.parent'].school_children.all())}. The student is {child}, {child.classroom}. The teacher leads the same section.", ""]
        dormant = User.objects.filter(username__startswith="demo.t", password__startswith="!").order_by("username").first()
        if dormant:
            lines += ["To show account activation, use /portal/activate/ with:", f"  Username: {dormant.username}", f"  Email: {dormant.email}", ""]
        self.file.write_text("\n".join(lines), encoding="utf-8")
