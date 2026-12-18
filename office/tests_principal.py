import io
import tempfile
from datetime import timedelta
from pathlib import Path

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from publicsite.models import Event, SchoolProfile
from records.models import (Assignment, Attendance, Classroom, Document, Exam, ExamPaper, Fee, Grade, Guardian, Payment, Student, Subject, Teacher)
from .models import AuditLog, Notification, SeedMarker
from .registry import MODULES
from .reports import REPORTS
from .roles import PRINCIPAL, create_roles

User = get_user_model()
ACCOUNT_MODULES = {"users", "roles"}


class PrincipalCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.boss = User.objects.create_superuser("boss")
        cls.head = User.objects.create_user("head", first_name="Meera", is_staff=True)
        cls.head.groups.add(Group.objects.get(name=PRINCIPAL))
        cls.grade = Grade.objects.create(name="Class 5")
        cls.room = Classroom.objects.create(grade=cls.grade, section="A")
        cls.empty_room = Classroom.objects.create(grade=cls.grade, section="B")
        cls.subject = Subject.objects.create(name="Maths")
        cls.parent = User.objects.create_user("parent", first_name="Pita")
        Guardian.objects.create(user=cls.parent)
        cls.pupils = [Student.objects.create(user=User.objects.create_user(f"pupil{i}", first_name=f"Pupil{i}"), classroom=cls.room, admission_number=f"A{i}") for i in range(2)]
        cls.pupils[0].guardians.add(cls.parent)
        for back in range(1, 5):
            for i, pupil in enumerate(cls.pupils):
                Attendance.objects.create(student=pupil, date=cls.today - timedelta(days=back), status="A" if i == 0 and back > 2 else "P")
        cls.exam = Exam.objects.create(name="Half-yearly", starts_on=cls.today, ends_on=cls.today)
        cls.paper = ExamPaper.objects.create(exam=cls.exam, classroom=cls.room, subject=cls.subject, date=cls.today, starts="09:00", ends="11:00", max_marks=50, pass_marks=20)
        cls.paper.results.create(student=cls.pupils[0], marks=10)
        cls.paper.results.create(student=cls.pupils[1], marks=40)
        fee = Fee.objects.create(student=cls.pupils[0], description="Tuition", amount=1000, due_date=cls.today - timedelta(days=1))
        Payment.objects.create(fee=fee, amount=400)

    def setUp(self):
        self.client.force_login(self.head)

    def url(self, name, *args):
        return reverse(f"office:{name}", args=args)


class PrincipalAccessTests(PrincipalCase):
    def test_every_school_module_opens(self):
        for module in MODULES:
            with self.subTest(module=module.slug):
                expected = 403 if module.slug in ACCOUNT_MODULES else 200
                self.assertEqual(self.client.get(self.url("list", module.slug), follow=True).status_code, expected)
                if module.can_add:
                    self.assertEqual(self.client.get(self.url("add", module.slug)).status_code, expected)

    def test_create_and_edit_people(self):
        self.client.post(self.url("add", "teachers"), {"full_name": "Neha Rao", "active": "on", "employee_code": "T1", "experience_years": 3, "joined_on": "2026-01-01"})
        teacher = Teacher.objects.get(employee_code="T1")
        self.client.post(self.url("add", "students"), {"full_name": "Ravi Das", "active": "on", "admission_number": "A9", "classroom": self.room.pk,
            "admitted_on": "2026-04-01", "status": "active", "guardians": [self.parent.pk]})
        student = Student.objects.get(admission_number="A9")
        self.assertEqual(student.guardians.get(), self.parent)
        self.client.post(self.url("edit", "students", student.pk), {"full_name": "Ravi Das", "username": student.user.username, "active": "on", "admission_number": "A9",
            "classroom": self.empty_room.pk, "admitted_on": "2026-04-01", "status": "left"})
        student.refresh_from_db()
        self.assertEqual((student.classroom, student.status), (self.empty_room, "left"))
        self.assertContains(self.client.post(self.url("action", "teachers", teacher.pk, "password-link")), "/portal/set-password/")
        self.assertEqual(AuditLog.objects.filter(actor=self.head, model="Student", action="create").count(), 1)

    def test_people_and_payments_cannot_be_erased(self):
        for slug, item in (("students", self.pupils[1]), ("parents", self.parent.school_guardian), ("payments", Payment.objects.get())):
            with self.subTest(slug=slug):
                self.assertEqual(self.client.post(self.url("delete", slug, item.pk)).status_code, 403)
                self.assertTrue(type(item).objects.filter(pk=item.pk).exists())

    def test_cannot_gain_administrator_access(self):
        teacher = Teacher.objects.create(user=self.boss, employee_code="T0")
        self.assertEqual(self.client.post(self.url("action", "teachers", teacher.pk, "password-link")).status_code, 403)
        self.client.post(self.url("edit", "teachers", teacher.pk), {"full_name": "X", "username": "stolen", "email": "x@example.test", "employee_code": "T0",
            "experience_years": 1, "joined_on": "2026-01-01"})
        self.boss.refresh_from_db()
        self.assertEqual((self.boss.username, self.boss.is_active), ("boss", True))
        self.client.post(self.url("edit", "users", self.head.pk), {"username": "head", "is_active": "on", "is_staff": "on", "is_superuser": "on"})
        self.head.refresh_from_db()
        self.assertFalse(self.head.is_superuser)
        for path in ("/admin/auth/user/", "/admin/auth/group/", f"/admin/records/student/{self.pupils[0].pk}/delete/"):
            self.assertEqual(self.client.get(path).status_code, 403)

    def test_office_access_is_needed_as_well_as_the_role(self):
        User.objects.filter(pk=self.head.pk).update(is_staff=False)
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 403)
        User.objects.filter(pk=self.head.pk).update(is_staff=True, is_active=False)
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 302)

    def test_saving_the_role_keeps_its_oversight_permissions(self):
        group = Group.objects.get(name=PRINCIPAL)
        self.client.force_login(self.boss)
        form = self.client.get(self.url("edit", "roles", group.pk)).context["form"]
        before = set(group.permissions.values_list("codename", flat=True))
        self.assertLessEqual({p.pk for p in group.permissions.all()}, set(form.fields["permissions"].queryset.values_list("pk", flat=True)))
        self.client.post(self.url("edit", "roles", group.pk), {"name": group.name, "permissions": [p.pk for p in group.permissions.all()]})
        self.assertEqual(set(group.permissions.values_list("codename", flat=True)), before)
        self.assertIn("view_auditlog", before)


class RoleSetupTests(TestCase):
    def test_roles_are_created_once_and_stay_as_the_school_left_them(self):
        group = Group.objects.get(name=PRINCIPAL)
        group.permissions.clear()
        Group.objects.get(name="Website editor").delete()
        create_roles()
        self.assertFalse(group.permissions.exists())
        self.assertFalse(Group.objects.filter(name="Website editor").exists())

    def test_an_older_installation_gains_only_the_principal(self):
        Group.objects.all().delete()
        SeedMarker.objects.filter(name__startswith="role: ").delete()
        SeedMarker.objects.create(name="roles")
        create_roles()
        self.assertEqual(list(Group.objects.values_list("name", flat=True)), [PRINCIPAL])


class DashboardTests(PrincipalCase):
    def test_school_today(self):
        Event.objects.create(title="Sports day", starts_on=self.today + timedelta(days=3), published=True)
        Event.objects.create(title="Secret plan", starts_on=self.today + timedelta(days=3), published=False)
        page = self.client.get(self.url("dashboard"))
        self.assertContains(page, "Principal's dashboard")
        self.assertEqual([e.title for e in page.context["lead"]["events"]], ["Sports day"])
        self.assertContains(page, "1 section still to mark")
        row = next(r for r in page.context["lead"]["rows"] if r["room"] == self.room)
        self.assertEqual((row["strength"], row["month"], row["marks"], row["overdue"], row["taken"]), (2, 75.0, None, "₹600", False))
        Attendance.objects.create(student=self.pupils[0], date=self.today, status="A")
        Exam.objects.update(published=True)
        page = self.client.get(self.url("dashboard"))
        row = next(r for r in page.context["lead"]["rows"] if r["room"] == self.room)
        self.assertEqual((row["today"], row["marks"]), ("0 of 1", 50.0))
        self.assertEqual(page.context["lead"]["absent_count"], 1)

    def test_school_wide_figures_need_every_permission(self):
        clerk = User.objects.create_user("clerk", is_staff=True)
        clerk.groups.add(Group.objects.get(name="Accounts office"))
        self.client.force_login(clerk)
        page = self.client.get(self.url("dashboard"))
        self.assertIsNone(page.context["lead"])
        self.assertNotContains(page, "Section by section")


class ReportTests(PrincipalCase):
    def rows(self, name, **params):
        return self.client.get(self.url("school_report", name), params).context["rows"]

    def test_every_report_opens_and_exports(self):
        self.assertEqual(self.client.get(self.url("reports")).status_code, 200)
        for name in REPORTS:
            with self.subTest(report=name):
                self.assertEqual(self.client.get(self.url("school_report", name)).status_code, 200)
                self.assertTrue(self.client.get(self.url("report_export", name, "pdf")).content.startswith(b"%PDF"))
                self.assertIn("text/csv", self.client.get(self.url("report_export", name, "csv"))["Content-Type"])
                junk = {"from": "x", "to": "9", "section": "9999999999999999999999", "exam": "-1"}
                self.assertEqual(self.client.get(self.url("school_report", name), junk).status_code, 200)
        self.assertEqual(self.client.get("/office/reports/nothing/").status_code, 404)
        self.assertEqual(AuditLog.objects.filter(model="Report").count(), len(REPORTS) * 2)

    def test_figures(self):
        self.assertEqual(self.rows("attendance")[0], ["Class 5 · A", "2", "4", "75.0%", "2", "0"])
        self.assertEqual(self.rows("low-attendance"), [["Pupil0", "A0", "Class 5 · A", "4", "2", "50.0%"]])
        self.assertEqual(self.rows("exams"), [["Class 5 · A", "Maths", "2", "50.0%", "40 of 50", "1", "50.0%"]])
        fees = self.rows("fees", **{"from": self.today - timedelta(days=5), "to": self.today})
        self.assertEqual(fees[0], ["Class 5 · A", "₹1,000", "₹400", "₹0", "₹600", "₹600", "40.0%"])
        self.assertEqual(len(self.rows("attendance", section=self.empty_room.pk)), 1)

    def test_permissions(self):
        clerk = User.objects.create_user("clerk", is_staff=True)
        self.client.force_login(clerk)
        self.assertEqual(self.client.get(self.url("reports")).status_code, 403)
        clerk.user_permissions.add(Permission.objects.get(codename="view_application"))
        self.assertEqual(self.client.get(self.url("school_report", "admissions")).status_code, 200)
        for name in set(REPORTS) - {"admissions"}:
            with self.subTest(report=name):
                self.assertEqual(self.client.get(self.url("school_report", name)).status_code, 403)
                self.assertEqual(self.client.get(self.url("report_export", name, "csv")).status_code, 403)
        for user in (self.parent, self.pupils[0].user):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url("reports")).status_code, 403)


class OfficeExtrasTests(PrincipalCase):
    def test_student_document_upload_and_privacy(self):
        data = {"student": self.pupils[0].pk, "title": "Transfer certificate"}
        bad = self.client.post(self.url("add", "student-documents"), {**data, "upload": SimpleUploadedFile("a.pdf", b"not a pdf")})
        self.assertContains(bad, "Choose a PDF")
        self.client.post(self.url("add", "student-documents"), {**data, "upload": SimpleUploadedFile("a.pdf", b"%PDF-1.7 x")})
        item = Document.objects.get()
        self.assertEqual(self.client.get(self.url("document", item.pk)).content, b"%PDF-1.7 x")
        self.assertEqual(self.parent.school_notifications.get(title="New document").read, False)
        self.client.force_login(self.parent)
        self.assertEqual(self.client.get(self.url("document", item.pk)).status_code, 403)
        self.assertEqual(self.client.get(reverse("records:download", args=[item.pk])).status_code, 200)
        self.client.force_login(self.pupils[1].user)
        self.assertEqual(self.client.get(reverse("records:download", args=[item.pk])).status_code, 404)

    def test_scheduled_announcement_says_that_nothing_is_sent(self):
        later = (timezone.localtime() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        page = self.client.post(self.url("add", "announcements"), {"title": "Later", "body": "x", "audience": "all", "important": "on", "published": later}, follow=True)
        self.assertContains(page, "no notification is sent for scheduled announcements")
        self.assertFalse(Notification.objects.filter(title="Later").exists())

    def test_number_prefix(self):
        SchoolProfile.objects.create(number_prefix="DPS")
        from .views import next_admission_number
        self.assertEqual(next_admission_number(), f"DPS-{self.today.year}-0001")
        fee = Fee.objects.create(student=self.pupils[1], description="Books", amount=10, due_date=self.today)
        self.assertTrue(Payment.objects.create(fee=fee, amount=10).reference.startswith("DPS-"))

    def test_backup_before_update_is_skipped_when_nothing_is_pending(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(DATA_DIR=Path(folder)):
            call_command("backup_school", "--before-update", stdout=io.StringIO())
            self.assertFalse((Path(folder) / "backups").exists())
