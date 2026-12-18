import csv
import io
import tempfile
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest import skipUnless

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from intake.models import Application, Enquiry, TeacherApplication
from publicsite.models import Article, SchoolProfile
from records.models import Classroom, Fee, FeeStructure, Grade, Guardian, Payment, Student, Subject, Teacher
from .models import AuditLog, LoginEvent, PageView, UserActivity
from .registry import MODULES
from .stats import rupees

User = get_user_model()
BROWSER = {"HTTP_USER_AGENT": "Mozilla/5.0 (Windows NT 10.0) Chrome/130"}


class OfficeCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.boss = User.objects.create_superuser("boss", password="test-only-password")
        cls.clerk = User.objects.create_user("clerk", is_staff=True)
        cls.clerk.user_permissions.add(*Permission.objects.filter(content_type__app_label="intake", content_type__model="application"))
        cls.grade = Grade.objects.create(name="Class 2")
        cls.room = Classroom.objects.create(grade=cls.grade, section="A")
        cls.student = Student.objects.create(user=User.objects.create_user("pupil", first_name="Asha"), classroom=cls.room, admission_number="S1")

    def setUp(self):
        cache.clear()  # request limits are kept in the cache
        self.client.force_login(self.boss)

    def url(self, name, *args):
        return reverse(f"office:{name}", args=args)

    def apply(self, **extra):
        data = dict(student_name="Ravi", date_of_birth="2017-01-01", grade="Class 2", guardian="Guardian", phone="9999999999", email="r@example.test", address="Orai")
        return Application.objects.create(**{**data, **extra})


class AccessTests(OfficeCase):
    def test_every_module_opens_for_an_administrator(self):
        for module in MODULES:
            with self.subTest(module=module.slug):
                self.assertEqual(self.client.get(self.url("list", module.slug), follow=True).status_code, 200)
                if module.can_add:
                    self.assertEqual(self.client.get(self.url("add", module.slug)).status_code, 200)
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 200)
        self.assertEqual(self.client.get(self.url("analytics")).status_code, 200)

    def test_roles_limit_modules_and_actions(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 302)
        self.client.force_login(self.student.user)
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 403)
        self.client.force_login(self.clerk)
        page = self.client.get(self.url("dashboard"))
        self.assertContains(page, "Admission applications")
        self.assertNotContains(page, "Fees collected")
        self.assertEqual(self.client.get(self.url("list", "admissions")).status_code, 200)
        for slug in ("students", "fees", "users", "roles", "audit", "sign-ins"):
            with self.subTest(slug=slug):
                self.assertEqual(self.client.get(self.url("list", slug)).status_code, 403)
        for name in ("analytics",):
            self.assertEqual(self.client.get(self.url(name)).status_code, 403)
        item = self.apply(status="approved")
        data = {"admission_number": "S9", "classroom": self.room.pk}
        self.assertEqual(self.client.post(self.url("action", "admissions", item.pk, "admit"), data).status_code, 403)

    def test_staff_cannot_take_over_an_administrator(self):
        self.clerk.user_permissions.add(*Permission.objects.filter(content_type__app_label="records", content_type__model="guardian"))
        guardian = Guardian.objects.create(user=self.boss)
        self.client.force_login(self.clerk)
        self.assertEqual(self.client.post(self.url("action", "parents", guardian.pk, "password-link")).status_code, 403)
        self.client.post(self.url("edit", "parents", guardian.pk), {"full_name": "X", "username": "hijack", "email": "x@example.test", "phone": ""})
        self.boss.refresh_from_db()
        self.assertEqual(self.boss.username, "boss")

    def test_administrator_cannot_lock_themselves_out(self):
        self.client.post(self.url("edit", "users", self.boss.pk), {"username": "boss", "is_active": "on"})
        self.boss.refresh_from_db()
        self.assertTrue(self.boss.is_superuser)


class CrudTests(OfficeCase):
    def test_add_edit_search_sort_and_delete(self):
        data = {"name": "Chemistry", "code": "CH", "description": ""}
        self.client.post(self.url("add", "subjects"), data)
        subject = Subject.objects.get(name="Chemistry")
        self.client.post(self.url("edit", "subjects", subject.pk), {**data, "code": "CHEM"})
        subject.refresh_from_db()
        self.assertEqual(subject.code, "CHEM")
        self.assertContains(self.client.get(self.url("list", "subjects"), {"q": "chem", "sort": "-name"}), "Chemistry")
        self.assertContains(self.client.get(self.url("list", "subjects"), {"q": "zzz"}), "No matching records")
        self.assertEqual(self.client.get(self.url("list", "subjects"), {"sort": "user__password", "page": "999"}).status_code, 200)
        self.assertEqual(self.client.get(self.url("delete", "subjects", subject.pk)).status_code, 405)
        self.client.post(self.url("delete", "subjects", subject.pk))
        self.assertFalse(Subject.objects.filter(pk=subject.pk).exists())
        self.assertEqual(list(AuditLog.objects.filter(model="Subject").values_list("action", flat=True)), ["delete", "update", "create"])

    def test_person_gets_account_without_password(self):
        self.client.post(self.url("add", "teachers"), {"full_name": "Neha Rao", "email": "", "username": "", "active": "on", "employee_code": "T1",
            "experience_years": 3, "joined_on": "2026-01-01"})
        teacher = Teacher.objects.get(employee_code="T1")
        self.assertEqual((teacher.user.username, teacher.user.has_usable_password(), teacher.user.is_staff), ("neha.rao", False, False))
        page = self.client.post(self.url("action", "teachers", teacher.pk, "password-link"))
        self.assertContains(page, "/portal/set-password/")
        self.client.post(self.url("delete", "teachers", teacher.pk))
        teacher.user.refresh_from_db()
        self.assertFalse(teacher.user.is_active)

    def test_record_in_use_is_not_deleted(self):
        response = self.client.post(self.url("delete", "sections", self.room.pk), follow=True)
        self.assertContains(response, "cannot be deleted")
        self.assertTrue(Classroom.objects.filter(pk=self.room.pk).exists())

    def test_filters(self):
        for status in ("received", "review", "rejected", "approved"):
            self.apply(student_name=f"Child {status}", status=status)
        page = self.client.get(self.url("list", "admissions"), {"status": "open"})
        self.assertContains(page, "Child review")
        self.assertNotContains(page, "Child approved")
        for years in (2, 12):
            TeacherApplication.objects.create(name=f"Years {years}", email="t@example.test", qualification="B.Ed.", subject="Hindi", experience_years=years)
        page = self.client.get(self.url("list", "recruitment"), {"experience": "11-60", "qualification": "B.Ed."})
        self.assertContains(page, "Years 12")
        self.assertNotContains(page, "Years 2<")
        self.assertEqual(self.client.get(self.url("list", "recruitment"), {"experience": "junk", "from": "junk"}).status_code, 200)

    def test_exports(self):
        Enquiry.objects.create(kind="contact", name="=HYPERLINK(1)", email="e@example.test", message="Hi")
        response = self.client.get(self.url("export", "enquiries", "csv"))
        rows = list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual((rows[0][0], rows[1][0]), ("From", "'=HYPERLINK(1)"))
        self.assertTrue(self.client.get(self.url("export", "enquiries", "pdf")).content.startswith(b"%PDF"))

    def test_school_profile_controls_website(self):
        page = self.client.get(self.url("edit_single", "school-profile"))
        data = {k: v for k, v in page.context["form"].initial.items() if v not in (None, False)}
        data.update(tagline="A new tagline", vision="Our own vision", principal_photo="", logo="")
        data.pop("admissions_open", None)
        self.client.post(self.url("edit_single", "school-profile"), data)
        self.assertEqual(SchoolProfile.objects.count(), 1)
        self.assertContains(self.client.get("/vision/"), "Our own vision")
        self.assertContains(self.client.get("/services/apply/"), "Admissions are closed")


class WorkflowTests(OfficeCase):
    def test_admission_review_to_student(self):
        item = self.apply()
        act = lambda name, **data: self.client.post(self.url("action", "admissions", item.pk, name), data, follow=True)
        self.assertContains(act("decide", status="correction", message=""), "Tell the applicant")
        act("remarks", remarks="Call on Monday")
        act("decide", status="approved", message="Welcome")
        act("admit", admission_number="S2", classroom=self.room.pk)
        item.refresh_from_db()
        self.assertEqual((item.status, item.student.admission_number, item.remarks), ("admitted", "S2", "Call on Monday"))
        self.assertContains(act("decide", status="rejected"), "can no longer change")
        public = self.client.post("/services/track/", {"reference": item.reference, "email": item.email})
        self.assertNotContains(public, "Call on Monday")

    def test_recruitment_interview(self):
        item = TeacherApplication.objects.create(name="N", email="t@example.test", qualification="B.Ed.", subject="Hindi", experience_years=1)
        url = self.url("action", "recruitment", item.pk, "decide")
        self.assertContains(self.client.post(url, {"status": "interview"}, follow=True), "Choose the interview date")
        when = (timezone.localtime() + timedelta(days=2)).strftime("%Y-%m-%dT%H:%M")
        self.client.post(url, {"status": "interview", "interview_at": when, "interview_place": "Office"})
        item.refresh_from_db()
        self.assertEqual((item.status, item.interview_place, item.events.count()), ("interview", "Office", 1))

    def test_charging_a_class_never_duplicates(self):
        structure = FeeStructure.objects.create(name="Tuition", grade=self.grade, amount=500)
        for _ in range(2):
            self.client.post(self.url("action", "fee-structure", structure.pk, "charge"), {"label": "July tuition", "due_date": "2026-07-10"})
        fee = Fee.objects.get()
        self.assertEqual((fee.student, fee.amount), (self.student, 500))
        self.client.post(self.url("add", "payments"), {"fee": fee.pk, "amount": "500", "received": "2026-07-01", "mode": "cash"})
        self.assertEqual(Payment.objects.get().recorded_by, self.boss)
        response = self.client.post(self.url("add", "payments"), {"fee": fee.pk, "amount": "1", "received": "2026-07-01", "mode": "demo"})
        self.assertEqual((response.status_code, Payment.objects.count()), (200, 1))
        self.assertEqual(self.student.user.school_notifications.count(), 2)

    def test_role_form_cannot_grant_account_permissions(self):
        blocked = Permission.objects.get(codename="change_user")
        self.client.post(self.url("add", "roles"), {"name": "Sneaky", "permissions": [blocked.pk]})
        self.assertFalse(Group.objects.filter(name="Sneaky", permissions=blocked).exists())


class AnalyticsTests(OfficeCase):
    def test_visitors_are_anonymous_and_unique(self):
        self.client.logout()
        for path in ("/", "/about/"):
            self.client.get(path, **BROWSER, HTTP_REFERER="https://search.example/?q=private")
        self.client.get("/", HTTP_USER_AGENT="Googlebot")
        self.client.get("/portal/login/", **BROWSER)
        self.assertEqual(PageView.objects.count(), 2)
        self.assertEqual(PageView.objects.values("visitor").distinct().count(), 1)
        self.assertEqual(set(PageView.objects.values_list("referrer", "device")), {("search.example", "Desktop")})
        self.assertNotIn(self.client.cookies["sps_visitor"].value, PageView.objects.values_list("visitor", flat=True))

    def test_report_with_recorded_visits(self):
        self.client.logout()
        self.client.get("/about/", **BROWSER)
        self.client.force_login(self.boss)
        page = self.client.get(self.url("analytics"))
        self.assertContains(page, "/about/")
        self.assertEqual(page.context["visitor_charts"][0]["series"][0]["values"][-1], 1)

    def test_do_not_track(self):
        self.client.logout()
        response = self.client.get("/", **BROWSER, HTTP_DNT="1")
        self.assertNotIn("sps_visitor", response.cookies)
        self.assertEqual(PageView.objects.get().visitor, "")

    def test_logins_are_counted(self):
        self.client.logout()
        self.client.post("/portal/login/", {"username": "boss", "password": "wrong"})
        self.client.post("/portal/login/", {"username": "boss", "password": "test-only-password"})
        self.client.get("/portal/")
        self.assertEqual(list(LoginEvent.objects.filter(user=self.boss).order_by("-pk").values_list("success", flat=True))[:2], [True, False])
        self.assertTrue(UserActivity.objects.filter(user=self.boss).exists())

    def test_indian_digit_grouping(self):
        self.assertEqual([rupees(v) for v in (0, 999, 1000, 123456, 12345678)], ["₹0", "₹999", "₹1,000", "₹1,23,456", "₹1,23,45,678"])

    def test_lockout_after_repeated_failures(self):
        self.client.logout()
        for _ in range(12):
            response = self.client.post("/portal/login/", {"username": "boss", "password": "wrong"})
        self.assertIn(response.status_code, (403, 429))
        self.assertNotEqual(self.client.post("/portal/login/", {"username": "boss", "password": "test-only-password"}).status_code, 302)


class CommandTests(TransactionTestCase):
    def counts(self):
        return [m.objects.count() for m in (User, Student, Fee, Payment, Application, Article, TeacherApplication)]

    def test_seed_is_idempotent_and_removable(self):
        with tempfile.TemporaryDirectory() as folder, override_settings(DEBUG=True, DATA_DIR=Path(folder)):
            call_command("seed_school_demo", stdout=io.StringIO())
            before = self.counts()
            Article.objects.filter(category="Sample").first().delete()
            call_command("seed_school_demo", stdout=io.StringIO())
            before[5] -= 1
            self.assertEqual(self.counts(), before)
            self.assertFalse(Payment.objects.exclude(mode="demo").exists())
            text = (Path(folder) / "demo-access.txt").read_text()
            password = text.split("password: ")[1].split()[0]
            self.assertTrue(User.objects.get(username="sps.demo.parent").check_password(password))
            with self.assertRaises(CommandError):
                call_command("remove_demo_data", "--yes")  # no real administrator yet
            User.objects.create_superuser("real.admin")
            real = TeacherApplication.objects.create(name="Real", email="real@example.com", qualification="B.Ed.", subject="Hindi", experience_years=1)
            call_command("remove_demo_data", "--yes", stdout=io.StringIO())
            self.assertEqual((User.objects.count(), Student.objects.count(), Application.objects.count()), (1, 0, 0))
            self.assertEqual(TeacherApplication.objects.get(), real)
            call_command("seed_school_demo", stdout=io.StringIO())
            self.assertEqual(Student.objects.count(), 0)

    def test_seed_refuses_production(self):
        with override_settings(DEBUG=False), self.assertRaises(CommandError):
            call_command("seed_school_demo")

    @skipUnless(connection.vendor == "sqlite", "Archives are for the local SQLite database")
    def test_restore_rejects_unsafe_archives(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("school.sqlite3", "x")
                archive.writestr("media/../../evil.txt", "x")
            with self.assertRaisesMessage(CommandError, "unexpected file"):
                call_command("restore_school", str(path), "--yes")
