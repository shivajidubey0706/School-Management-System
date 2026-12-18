"""Registration with a code, activation, security emails, sessions, school emails, reminders and teacher performance pages."""
import re
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from intake.models import Confirmation
from office import reminders
from office.roles import PRINCIPAL
from .accounts import CODES_PER_HOUR, MAX_ATTEMPTS, MAX_SENDS
from .models import (AccountEmail, Assignment, Attendance, Classroom, EmailCode, Exam, ExamPaper, Fee, Guardian, Payment, Result, Student, Subject, Teacher, TeachingAssignment)

User = get_user_model()
LOCMEM, DUMMY = "django.core.mail.backends.locmem.EmailBackend", "django.core.mail.backends.dummy.EmailBackend"
PASSWORD = "a-long-test-pass-91"
FORM = {"full_name": "Asha Verma", "username": "asha", "email": "asha@family.test", "phone": "9999999999", "password1": PASSWORD, "password2": PASSWORD, "privacy_consent": "on"}


@override_settings(EMAIL_BACKEND=LOCMEM)
class AccountCase(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def post(self, name, data, *args, client=None):
        with self.captureOnCommitCallbacks(execute=True):
            return (client or self.client).post(reverse(f"records:{name}", args=args), data, follow=True)

    def code(self):
        return re.search(r"Your code: (\d{6})", mail.outbox[-1].body).group(1)

    def wrong(self):
        return f"{(int(self.code()) + 1) % 10 ** 6:06d}"


class RegistrationTests(AccountCase):
    def test_account_opens_only_after_the_code(self):
        boss = User.objects.create_superuser("boss")
        page = self.post("register", FORM)
        self.assertContains(page, "Enter your code")
        self.assertFalse(User.objects.filter(username="asha").exists())
        entry, code = EmailCode.objects.get(), self.code()
        self.assertNotIn(code, f"{entry.code_hash}{entry.data}{Confirmation.objects.get().body}")
        self.assertNotIn(PASSWORD, str(entry.data))
        self.assertEqual(boss.school_notifications.count(), 0)
        self.assertContains(self.post("verify", {"code": self.wrong()}), "not valid")
        page = self.post("verify", {"code": f" {code[:3]} {code[3:]}"})
        self.assertContains(page, "Your child is not linked yet")
        user = User.objects.get(username="asha")
        self.assertTrue(user.check_password(PASSWORD))
        self.assertIsNotNone(user.school_guardian.consent_at)
        self.assertEqual(user.email_choices.verified, "asha@family.test")
        self.assertEqual(mail.outbox[-1].subject, "Your school account is ready")
        self.assertEqual(boss.school_notifications.count(), 1)
        entry.refresh_from_db()
        self.assertEqual((entry.data, entry.code_hash), ({}, ""))
        self.assertEqual(len(mail.outbox), 2)

    def test_guessing_is_limited(self):
        self.post("register", FORM)
        code, wrong = self.code(), self.wrong()
        for _ in range(MAX_ATTEMPTS):
            self.post("verify", {"code": wrong})
        self.assertContains(self.post("verify", {"code": code}), "Too many wrong codes")
        self.assertFalse(User.objects.filter(username="asha").exists())

    def test_code_expires(self):
        self.post("register", FORM)
        EmailCode.objects.update(expires=timezone.now() - timedelta(seconds=1))
        self.assertContains(self.post("verify", {"code": self.code()}), "has expired")

    def test_resend_waits_and_replaces_the_old_code(self):
        self.post("register", FORM)
        old = self.code()
        self.assertContains(self.post("verify", {"resend": "1"}), "Please wait")
        self.assertEqual(len(mail.outbox), 1)
        EmailCode.objects.update(last_sent=timezone.now() - timedelta(minutes=2))
        self.post("verify", {"resend": "1"})
        self.assertEqual(len(mail.outbox), 2)
        if old != self.code():
            self.assertContains(self.post("verify", {"code": old}), "not valid")
        for _ in range(MAX_SENDS):
            EmailCode.objects.update(last_sent=timezone.now() - timedelta(minutes=2))
            page = self.post("verify", {"resend": "1"})
        self.assertContains(page, "Too many codes")
        self.assertEqual(len(mail.outbox), MAX_SENDS)

    def test_one_address_cannot_be_flooded(self):
        for i in range(CODES_PER_HOUR + 2):
            self.post("register", {**FORM, "username": f"asha{i}"}, client=Client())
        self.assertEqual(len(mail.outbox), CODES_PER_HOUR)

    def test_code_belongs_to_one_browser(self):
        self.post("register", FORM)
        self.assertContains(self.post("verify", {"code": self.code()}, client=Client()), "Sign in")
        self.assertFalse(User.objects.filter(username="asha").exists())

    @override_settings(EMAIL_BACKEND=DUMMY)
    def test_without_email_the_office_decides(self):
        boss = User.objects.create_superuser("boss")
        page = self.post("register", FORM)
        self.assertContains(page, "no code was sent")
        user = User.objects.get(username="asha")
        self.assertFalse(user.is_active)
        self.assertContains(self.post("login", {"username": "asha", "password": PASSWORD}), "Please enter a correct username")
        self.assertIn("not confirmed", boss.school_notifications.get().body)


class ActivationTests(AccountCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user("t.rao", "rao@family.test", first_name="Vanya")
        Teacher.objects.create(user=self.user, employee_code="T7")

    def test_office_account_is_activated_by_its_owner(self):
        self.post("activate", {"number": "t7", "email": "RAO@family.test"})
        page = self.post("verify", {"code": self.code()})
        self.assertContains(page, "Choose a new password")
        self.post("set_password", {"new_password1": PASSWORD, "new_password2": PASSWORD}, *page.request["PATH_INFO"].strip("/").split("/")[-2:])
        self.assertEqual(mail.outbox[-1].subject, "Your school account is active")
        self.assertContains(self.post("login", {"username": "t.rao", "password": PASSWORD}), "Hello, Vanya")

    def test_reply_never_reveals_accounts(self):
        known = self.post("activate", {"number": "T7", "email": "rao@family.test"})
        unknown = self.post("activate", {"number": "T8", "email": "rao@family.test"}, client=Client())
        strip = lambda page: re.sub(r'value="[\w-]{64}"', "", page.content.decode())
        self.assertEqual(strip(known), strip(unknown))
        self.assertEqual(len(mail.outbox), 1)

    def test_accounts_in_use_and_blocked_accounts_are_left_alone(self):
        self.user.set_password(PASSWORD)
        self.user.save()
        self.post("activate", {"number": "T7", "email": "rao@family.test"})
        User.objects.filter(pk=self.user.pk).update(password="!x", is_active=False)
        self.post("activate", {"number": "T7", "email": "rao@family.test"}, client=Client())
        self.assertEqual(len(mail.outbox), 0)


class SecurityEmailTests(AccountCase):
    def setUp(self):
        super().setUp()
        self.user = User.objects.create_user("asha", "asha@family.test", PASSWORD, first_name="Asha")
        Guardian.objects.create(user=self.user)

    def sign_in(self, client=None):
        return self.post("login", {"username": "asha", "password": PASSWORD}, client=client)

    def test_sign_in_is_confirmed_and_a_new_browser_is_an_alert(self):
        self.sign_in()
        first = mail.outbox[-1]
        self.assertEqual((first.to, first.subject), (["asha@family.test"], "New sign-in to your school account"))
        for part in ("Account role: Parent", "School: ", "Time: "):
            self.assertIn(part, first.body)
        self.assertNotIn(PASSWORD, first.body + first.alternatives[0][0])
        self.post("logout", {})
        self.sign_in()
        self.assertEqual(mail.outbox[-1].subject, "You signed in to your school account")
        self.sign_in(Client())
        self.assertEqual(mail.outbox[-1].subject, "New sign-in to your school account")
        with override_settings(EMAIL_EVERY_LOGIN=False):
            count = len(mail.outbox)
            self.post("logout", {})
            self.sign_in()
            self.assertEqual(len(mail.outbox), count)

    def test_failed_sign_in_sends_nothing(self):
        self.post("login", {"username": "asha", "password": "wrong"})
        self.assertEqual(len(mail.outbox), 0)

    def test_password_change_and_reset_are_confirmed(self):
        self.client.force_login(self.user)
        self.post("password", {"old_password": PASSWORD, "new_password1": "another-pass-774", "new_password2": "another-pass-774"})
        self.assertEqual(mail.outbox[-1].subject, "Your password was changed")
        self.client.logout()
        self.post("forgot", {"email": "asha@family.test"})
        link = re.search(r"https?://\S+?(/portal/set-password/\S+)", mail.outbox[-1].body).group(1)
        self.assertFalse(Confirmation.objects.filter(body__contains="set-password").exists())
        page = self.client.get(link, follow=True)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(page.request["PATH_INFO"], {"new_password1": PASSWORD, "new_password2": PASSWORD})
        self.assertEqual(mail.outbox[-1].subject, "Your password was reset")
        self.assertContains(self.client.get(link, follow=True), "no longer works")

    def test_new_address_must_be_confirmed(self):
        self.client.force_login(self.user)
        mail.outbox.clear()
        self.post("profile", {"email": "new@family.test", "phone": "", "address": "", "school_updates": "on"})
        self.user.refresh_from_db()
        self.assertEqual((self.user.email, mail.outbox[-1].to), ("asha@family.test", ["new@family.test"]))
        self.post("verify", {"code": self.code()})
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "new@family.test")
        self.assertEqual((mail.outbox[-1].to, mail.outbox[-1].subject), (["asha@family.test"], "Your email address was changed"))

    def test_other_browsers_can_be_signed_out(self):
        other, stranger = Client(), Client()
        for client in (self.client, other):
            self.sign_in(client)
        stranger.force_login(User.objects.create_user("stranger"))
        self.assertContains(self.post("end_sessions", {}), "Signed out of 1 other browser.")
        self.assertEqual(self.client.get("/portal/").status_code, 200)
        self.assertRedirects(other.get("/portal/"), "/portal/login/?next=/portal/")
        self.assertEqual(stranger.get("/portal/").status_code, 200)


class SchoolEmailTests(AccountCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        cls.room = Classroom.objects.create(name="Class 5", section="A")
        cls.maths, cls.hindi = Subject.objects.create(name="Maths"), Subject.objects.create(name="Hindi")
        cls.parent = User.objects.create_user("parent", "parent@family.test", first_name="Pita")
        Guardian.objects.create(user=cls.parent)
        cls.child = Student.objects.create(user=User.objects.create_user("child", "child@family.test", first_name="Bal"), classroom=cls.room, admission_number="A1")
        cls.child.guardians.add(cls.parent)
        cls.other = Student.objects.create(user=User.objects.create_user("other", first_name="Anya"), classroom=cls.room, admission_number="A2")
        cls.head = User.objects.create_user("head", is_staff=True)
        cls.head.groups.add(Group.objects.get(name=PRINCIPAL))

    def sent(self):
        return [(m.to[0], m.subject) for m in mail.outbox]

    def test_absence_goes_to_the_parent_only(self):
        with self.captureOnCommitCallbacks(execute=True):
            Attendance.objects.create(student=self.child, date=self.today, status="A")
            Attendance.objects.create(student=self.other, date=self.today, status="A")
        self.assertEqual(self.sent(), [("parent@family.test", "Bal was marked absent")])
        self.assertIn(f"/portal/student/{self.child.pk}/attendance/", mail.outbox[0].body)
        self.assertEqual(Confirmation.objects.get().kind, "attendance")

    def test_homework_goes_to_the_family_and_respects_the_choice(self):
        def add(title):
            with self.captureOnCommitCallbacks(execute=True):
                return Assignment.objects.create(classroom=self.room, subject=self.maths, title=title, instructions="x", due_date=self.today)
        add("Sums")
        self.assertEqual(sorted(address for address, _ in self.sent()), ["child@family.test", "parent@family.test"])
        AccountEmail.objects.create(user=self.parent, school_updates=False)
        mail.outbox.clear()
        add("More sums")
        self.assertEqual([address for address, _ in self.sent()], ["child@family.test"])
        self.assertEqual(self.parent.school_notifications.count(), 2)

    def test_results_email_has_no_marks(self):
        exam = Exam.objects.create(name="Half-yearly", starts_on=self.today, ends_on=self.today)
        paper = ExamPaper.objects.create(exam=exam, classroom=self.room, subject=self.maths, date=self.today, starts="09:00", ends="10:00")
        Result.objects.create(student=self.child, paper=paper, marks=73)
        self.client.force_login(self.head)
        mail.outbox.clear()
        data = {"name": exam.name, "starts_on": self.today, "ends_on": self.today, "published": "on"}
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/office/exams/{exam.pk}/edit/", data)
            self.client.post(f"/office/exams/{exam.pk}/edit/", data)
        self.assertEqual(sorted(self.sent()), [("child@family.test", "Results published"), ("parent@family.test", "Results published")])
        self.assertNotIn("73", mail.outbox[0].body)

    def test_fee_reminder(self):
        Fee.objects.create(student=self.child, description="Old", amount=900, due_date=self.today - timedelta(days=20))
        paid = Fee.objects.create(student=self.child, description="Paid", amount=500, due_date=self.today)
        Payment.objects.create(fee=paid, amount=500)
        Fee.objects.create(student=self.child, description="Later", amount=700, due_date=self.today + timedelta(days=60))
        self.client.force_login(self.child.user)
        self.assertEqual(self.client.get("/office/fee-reminders/").status_code, 403)
        self.client.force_login(self.head)
        Confirmation.objects.all().delete()  # the sign-in emails
        self.assertContains(self.client.get("/office/fee-reminders/"), "Send 1 reminder")
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post("/office/fee-reminders/")
        self.assertEqual(sorted(address for address, _ in self.sent()), ["child@family.test", "parent@family.test"])
        self.assertIn("Rs. 900 outstanding", mail.outbox[0].body)
        self.assertContains(self.client.post("/office/fee-reminders/", follow=True), "Nobody was reminded")
        self.assertEqual(len(mail.outbox), 2)
        self.assertTrue(reminders.families_owing()[0]["recent"])

    def test_office_can_email_a_password_link(self):
        self.client.force_login(self.head)
        mail.outbox.clear()
        self.client.post(f"/office/parents/{self.parent.school_guardian.pk}/do/password-link/", {"send": "1"})
        self.assertIn("/portal/set-password/", mail.outbox[0].body)
        self.assertFalse(Confirmation.objects.filter(body__contains="set-password").exists())
        self.assertContains(self.client.post(f"/office/students/{self.other.pk}/do/password-link/", {"send": "1"}, follow=True), "has no email address")


class PerformanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.room, cls.far = Classroom.objects.create(name="Class 5", section="A"), Classroom.objects.create(name="Class 5", section="B")
        cls.maths, cls.hindi = Subject.objects.create(name="Maths"), Subject.objects.create(name="Hindi")
        cls.lead, cls.helper = User.objects.create_user("lead"), User.objects.create_user("helper")
        cls.room.teachers.add(cls.lead)
        TeachingAssignment.objects.create(teacher=cls.helper, classroom=cls.room, subject=cls.hindi)
        cls.child = Student.objects.create(user=User.objects.create_user("child", first_name="Bal"), classroom=cls.room, admission_number="A1")
        cls.away = Student.objects.create(user=User.objects.create_user("away"), classroom=cls.far, admission_number="B1")
        Result.objects.create(student=cls.child, subject=cls.maths, assessment="Test 1", marks=18, out_of=20)
        Result.objects.create(student=cls.child, subject=cls.hindi, assessment="Test 1", marks=10, out_of=20)
        Attendance.objects.create(student=cls.child, status="P")

    def test_scope(self):
        page, single = reverse("records:performance", args=[self.room.pk]), reverse("records:student_performance", args=[self.room.pk, self.child.pk])
        self.client.force_login(self.lead)
        self.assertContains(self.client.get(page), "70.0%")
        self.assertContains(self.client.get(single), "18 / 20")
        self.assertEqual(self.client.get(reverse("records:student_performance", args=[self.room.pk, self.away.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("records:performance", args=[self.far.pk])).status_code, 404)
        self.client.force_login(self.helper)
        for url in (page, single):
            answer = self.client.get(url)
            self.assertContains(answer, "Hindi")
            self.assertNotContains(answer, "Maths")
            self.assertNotContains(answer, "Attendance")
        self.client.force_login(self.child.user)
        self.assertEqual(self.client.get(page).status_code, 404)
