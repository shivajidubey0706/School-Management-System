"""The demo school: size, connections, labels, safe repetition and a reset that leaves other records alone."""
import io
import tempfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.db.models import Count, F
from django.test import TestCase, override_settings

from assistant.models import Conversation
from intake.models import Application, Confirmation
from office.models import AuditLog, DemoRecord, SeedMarker
from publicsite.models import Event
from .demo_school import WEEKLY, colour_lessons
from .models import (Attendance, Classroom, Exam, Fee, Grade, Guardian, Payment, Result, Student, Subject, Teacher, Timetable)

User = get_user_model()


class TimetableTests(TestCase):
    def test_colouring_never_double_books(self):
        sections = range(14)
        lessons = [(s, f"t{(s * 3 + subject) % 16}") for s in sections for subject, count in enumerate(WEEKLY["middle"].values()) for _ in range(count)]
        load = {t: sum(x == t for _, x in lessons) for _, t in lessons}
        slots = max(33, *load.values())
        result = colour_lessons(lessons, slots)
        for side in (0, 1):
            self.assertEqual(len({(lessons[i][side], slot) for i, slot in result.items()}), len(lessons))
        self.assertLess(max(result.values()), slots)


class DemoSchoolTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.folder.cleanup)
        cls.real_class = Grade.objects.create(name="Nursery Plus")
        cls.real_event = Event.objects.create(title="Real event", starts_on="2026-01-01")
        cls.run_command("seed_demo_school")

    @classmethod
    def run_command(cls, name, *args):
        out = io.StringIO()
        with override_settings(DEBUG=True, DATA_DIR=Path(cls.folder.name)):
            call_command(name, *args, stdout=out)
        return out.getvalue()

    def passwords(self):
        lines = (Path(self.folder.name) / "DEMO-LOGINS.txt").read_text(encoding="utf-8").splitlines()
        return {lines[i].split(": ")[1]: lines[i + 1].split(": ")[1] for i in range(len(lines) - 1) if "Username" in lines[i] and "Password" in lines[i + 1]}

    def test_size_and_connections(self):
        self.assertEqual((Student.objects.count(), Teacher.objects.count(), Guardian.objects.count()), (500, 30, 350))
        self.assertFalse(Student.objects.filter(guardians=None).exists())
        self.assertFalse(Guardian.objects.filter(user__school_children=None).exists())
        self.assertFalse(Classroom.objects.filter(teachers=None).exists())
        for who in ("teacher", "classroom"):
            self.assertFalse(Timetable.objects.values(who, "weekday", "starts").annotate(n=Count("pk")).filter(n__gt=1).exists())
        self.assertFalse(Fee.objects.with_totals().filter(balance_total__lt=0).exists())
        self.assertFalse(Result.objects.exclude(paper__classroom=F("student__classroom")).exists())
        self.assertGreater(Attendance.objects.count(), 30000)

    def test_everything_is_marked_as_demo(self):
        self.assertFalse(Student.objects.filter(is_demo=False).exists())
        self.assertFalse(User.objects.exclude(email__endswith=".example.test").exclude(email__endswith="@example.test").exists())
        self.assertFalse(Student.objects.exclude(phone__startswith="+91 5").exists())
        payment = Payment.objects.filter(mode="upi").first()
        self.assertTrue(payment.is_demo)
        cache.clear()
        for path in ("/", "/admissions/", "/services/apply/", "/portal/login/"):
            self.assertContains(self.client.get(path), "DEMO DATA.")
        self.client.force_login(User.objects.get(username="demo.principal"))
        self.assertContains(self.client.get("/office/"), "DEMO DATA.")
        self.assertIn("DEMO-DATA-", self.client.get("/office/students/export.csv")["Content-Disposition"])

    def test_each_role_signs_in_with_its_own_password(self):
        passwords = self.passwords()
        self.assertEqual(len(set(passwords.values())), 5)
        for name, path in (("principal", "/office/"), ("admin", "/office/"), ("teacher", "/portal/"), ("student", "/portal/"), ("parent", "/portal/")):
            with self.subTest(role=name):
                cache.clear()
                page = self.client.post("/portal/login/", {"username": f"demo.{name}", "password": passwords[f"demo.{name}"]})
                self.assertRedirects(page, path)
                self.client.post("/portal/logout/")

    def test_repeat_adds_nothing(self):
        before = DemoRecord.objects.count(), User.objects.count(), Attendance.objects.count()
        self.assertIn("already exists", self.run_command("seed_demo_school"))
        self.assertEqual((DemoRecord.objects.count(), User.objects.count(), Attendance.objects.count()), before)

    def test_lost_sign_in_file_gets_new_passwords(self):
        old = self.passwords()
        (Path(self.folder.name) / "DEMO-LOGINS.txt").unlink()
        self.run_command("seed_demo_school")
        new = self.passwords()
        self.assertNotEqual(old, new)
        self.assertTrue(User.objects.get(username="demo.parent").check_password(new["demo.parent"]))

    def test_reset_keeps_everything_else(self):
        with override_settings(DEBUG=True):
            self.assertIn("Nothing was deleted", self.run_command("reset_demo_school"))
        self.assertEqual(Student.objects.count(), 500)
        real = User.objects.create_user("real.parent", "real@family.com")
        Guardian.objects.create(user=real)
        Application.objects.create(student_name="Real", guardian="G", date_of_birth="2018-01-01", grade="Class 1", email="real@family.com", phone="1", address="x")
        Confirmation.objects.create(recipient="real@family.com", subject="x", body="x")
        Conversation.objects.create()
        extra = Fee.objects.create(student=Student.objects.first(), description="Added live", amount=10, due_date="2026-01-01")
        Payment.objects.create(fee=extra, amount=10)
        with self.settings(), _no_backup():
            self.run_command("reset_demo_school", "--yes")
        self.assertEqual([Student.objects.count(), Teacher.objects.count(), Classroom.objects.count(), Subject.objects.count(), Exam.objects.count(), Payment.objects.count(), DemoRecord.objects.count()], [0] * 7)
        self.assertEqual(list(User.objects.values_list("username", flat=True)), ["real.parent"])
        self.assertEqual([Guardian.objects.count(), Application.objects.count(), Confirmation.objects.count(), Conversation.objects.count()], [1] * 4)
        self.assertTrue(Grade.objects.filter(pk=self.real_class.pk).exists() and Event.objects.filter(pk=self.real_event.pk).exists())
        self.assertFalse(SeedMarker.objects.filter(name="demo-school").exists())
        self.assertTrue(AuditLog.objects.filter(label="Demo school removed").exists())

    def test_reseed_after_a_live_registration(self):
        Guardian.objects.create(user=User.objects.create_user("live.parent"))
        with _no_backup():
            with self.assertRaisesMessage(CommandError, "real records"):
                self.run_command("reset_demo_school", "--yes", "--reseed")
            self.assertEqual(Student.objects.count(), 500)
            with override_settings(DEMO_SCHOOL=True):
                self.run_command("reset_demo_school", "--yes", "--reseed")
        self.assertEqual((Student.objects.count(), Guardian.objects.count()), (500, 351))

    def test_reset_stops_for_a_student_added_by_hand(self):
        Student.objects.create(user=User.objects.create_user("new"), classroom=Classroom.objects.first(), admission_number="REAL-1")
        with self.assertRaisesMessage(CommandError, "added to demo sections by hand"), _no_backup():
            self.run_command("reset_demo_school", "--yes")
        self.assertEqual(Student.objects.count(), 501)


def _no_backup():
    from unittest.mock import patch
    return patch("records.management.commands.reset_demo_school.make_backup", return_value="test")


class DemoSafetyTests(TestCase):
    def test_never_mixed_with_real_records(self):
        Application.objects.create(student_name="Real", guardian="G", date_of_birth="2018-01-01", grade="Class 1", email="real@family.com", phone="1", address="x")
        with tempfile.TemporaryDirectory() as folder, override_settings(DEBUG=True, DATA_DIR=Path(folder)), self.assertRaisesMessage(CommandError, "real records"):
            call_command("seed_demo_school")
        self.assertFalse(Student.objects.exists())

    def test_public_demo_accounts_and_search_engines(self):
        """The environment sets the passwords, and a later deploy puts them back."""
        out = io.StringIO()
        with override_settings(DEMO_DATA="school", DEMO_PASSWORD="family-pass-4471", DEMO_ADMIN_PASSWORD="office-pass-9912"):
            call_command("seed_demo_school", stdout=out)
            admin, parent = User.objects.get(username="demo.admin"), User.objects.get(username="demo.parent")
            self.assertTrue(admin.is_superuser and admin.check_password("office-pass-9912") and parent.check_password("family-pass-4471"))
            parent.set_password("changed-by-visitor")
            parent.save()
            call_command("seed_demo_school", stdout=out)
            parent.refresh_from_db()
            self.assertTrue(parent.check_password("family-pass-4471"))
            self.assertNotIn("-pass-", out.getvalue())
            self.assertEqual(self.client.get("/robots.txt").content, b"User-agent: *\nDisallow: /\n")
            self.assertIn("noindex", self.client.get("/")["X-Robots-Tag"])
        self.assertNotIn("X-Robots-Tag", self.client.get("/"))
        with override_settings(DEMO_DATA="school", DEMO_PASSWORD="family-pass-4471", DEMO_ADMIN_PASSWORD="family-pass-4471"), self.assertRaises(CommandError):
            call_command("seed_demo_school", stdout=out)

    def test_server_needs_an_explicit_choice(self):
        self.assertFalse(settings.DEBUG)
        for options in ({"DEMO_DATA": "full", "DEMO_PASSWORD": "long-enough-password"}, {"DEMO_DATA": "school", "DEMO_PASSWORD": "short"}):
            with self.subTest(options=options), override_settings(**options), self.assertRaises(CommandError):
                call_command("seed_demo_school")
