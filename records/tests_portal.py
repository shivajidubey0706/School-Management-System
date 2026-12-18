import hashlib
import hmac
import json
from datetime import time, timedelta
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from .models import (Assignment, Attendance, Classroom, Exam, ExamPaper, Fee, GatewayOrder, Guardian, Notice, Payment, Result, SharedDocument,
                     Student, Subject, Teacher, TeachingAssignment, Timetable)

User = get_user_model()
RAZORPAY = {"RAZORPAY_KEY_ID": "rzp_test", "RAZORPAY_KEY_SECRET": "secret", "RAZORPAY_WEBHOOK_SECRET": "hook"}


def sign(secret, body):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


class PortalCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.today = timezone.localdate()
        make = User.objects.create_user
        cls.lead, cls.tutor, cls.parent, cls.child, cls.other = [make(n) for n in ("lead", "tutor", "parent", "child", "other")]
        cls.room = Classroom.objects.create(name="Class 5", section="A")
        cls.second = Classroom.objects.create(name="Class 5", section="B")
        cls.room.teachers.add(cls.lead)
        cls.maths, cls.hindi = Subject.objects.create(name="Maths"), Subject.objects.create(name="Hindi")
        TeachingAssignment.objects.create(teacher=cls.tutor, classroom=cls.room, subject=cls.maths)
        Teacher.objects.create(user=cls.tutor, employee_code="T1")
        Guardian.objects.create(user=cls.parent)
        cls.student = Student.objects.create(user=cls.child, classroom=cls.room, admission_number="A1")
        cls.student.guardians.add(cls.parent)
        cls.stranger = Student.objects.create(user=cls.other, classroom=cls.second, admission_number="A2")
        cls.exam = Exam.objects.create(name="Half-yearly", starts_on=cls.today, ends_on=cls.today)
        paper = dict(exam=cls.exam, classroom=cls.room, date=cls.today, starts=time(9), ends=time(11))
        cls.paper = ExamPaper.objects.create(subject=cls.maths, max_marks=50, pass_marks=17, **paper)
        cls.hindi_paper = ExamPaper.objects.create(subject=cls.hindi, **paper)
        cls.fee = Fee.objects.create(student=cls.student, description="Tuition", amount=1000, due_date=cls.today + timedelta(days=5))
        cls.other_fee = Fee.objects.create(student=cls.stranger, description="Tuition", amount=1000, due_date=cls.today)

    def section(self, name, student=None):
        return reverse("records:student_section", args=[(student or self.student).pk, name])


class FamilyTests(PortalCase):
    def test_every_section_opens_and_is_scoped(self):
        for user in (self.child, self.parent):
            self.client.force_login(user)
            for name in ("attendance", "timetable", "exams", "results", "homework", "fees", "documents"):
                with self.subTest(user=user, section=name):
                    self.assertEqual(self.client.get(self.section(name)).status_code, 200)
                    self.assertEqual(self.client.get(self.section(name, self.stranger)).status_code, 404)

    def test_marks_stay_hidden_until_published(self):
        mark = Result.objects.create(student=self.student, paper=self.paper, marks=40)
        self.client.force_login(self.parent)
        report = reverse("records:report_card", args=[self.student.pk, mark.pk])
        self.assertNotContains(self.client.get(self.section("results")), "Half-yearly")
        self.assertEqual(self.client.get(report).status_code, 404)
        Exam.objects.filter(pk=self.exam.pk).update(published=True)
        self.assertContains(self.client.get(self.section("results")), "Half-yearly")
        response = self.client.get(report)
        self.assertTrue(response.content.startswith(b"%PDF"))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(report).status_code, 404)

    def test_registration_gives_no_access_to_children(self):
        Student.objects.filter(pk=self.student.pk).update(phone="9999999999")
        boss = User.objects.create_superuser("boss")
        data = {"full_name": "New Parent", "email": "child@example.test", "phone": "9999999999", "username": "newparent",
                "password1": "a-long-test-pass-91", "password2": "a-long-test-pass-91"}
        page = self.client.get(reverse("records:register"))
        fields = {name: data.get(name, "Test") for name in page.context["form"].fields}
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend"):
            self.client.post(reverse("records:register"), fields)
        User.objects.filter(username="newparent").update(is_active=True)
        self.client.force_login(User.objects.get(username="newparent"))
        self.assertTrue(Guardian.objects.filter(user__email="child@example.test").exists())
        self.assertContains(self.client.get("/portal/"), "not linked yet")
        self.assertEqual(self.client.get(reverse("records:student", args=[self.student.pk])).status_code, 404)
        self.assertEqual(boss.school_notifications.count(), 1)

    def test_announcement_audience(self):
        Notice.objects.create(title="For teachers", body="x", audience="teachers")
        Notice.objects.create(title="For families", body="x", audience="families")
        Notice.objects.create(title="Other section", body="x", classroom=self.second)
        Notice.objects.create(title="Tomorrow", body="x", published=timezone.now() + timedelta(days=1))
        self.client.force_login(self.parent)
        page = self.client.get(reverse("records:notices"))
        self.assertContains(page, "For families")
        for hidden in ("For teachers", "Other section", "Tomorrow"):
            self.assertNotContains(page, hidden)

    def test_private_downloads(self):
        work = Assignment(classroom=self.room, subject=self.maths, title="Sheet", instructions="x", due_date=self.today)
        work.attachment.save("sheet.pdf", ContentFile(b"%PDF-1.7"))
        document = SharedDocument(title="Staff rules", audience="teachers")
        document.file.save("rules.pdf", ContentFile(b"%PDF-1.7"))
        homework, shared = reverse("records:homework_file", args=[work.pk]), reverse("records:shared_document", args=[document.pk])
        self.assertEqual(self.client.get(homework).status_code, 302)
        for user, expected in ((self.parent, (200, 404)), (self.other, (404, 404)), (self.tutor, (200, 200))):
            self.client.force_login(user)
            with self.subTest(user=user):
                self.assertEqual((self.client.get(homework).status_code, self.client.get(shared).status_code), expected)

    def test_profile_cannot_change_protected_fields(self):
        self.client.force_login(self.child)
        page = self.client.get(reverse("records:profile"))
        fields = {name: "" for name in page.context["form"].fields}
        fields.update(phone="8888888888", email="child@example.test", admission_number="HACK", is_staff="1", classroom=self.second.pk)
        self.client.post(reverse("records:profile"), fields)
        self.student.refresh_from_db()
        self.child.refresh_from_db()
        self.assertEqual((self.student.phone, self.student.admission_number, self.student.classroom), ("8888888888", "A1", self.room))
        self.assertFalse(self.child.is_staff)


class TeacherTests(PortalCase):
    def test_subject_teacher_is_limited_to_allocated_subject(self):
        self.client.force_login(self.tutor)
        base = [self.room.pk]
        self.assertEqual(self.client.get(reverse("records:classroom", args=base)).status_code, 200)
        self.assertEqual(self.client.get(reverse("records:register_sheet", args=base)).status_code, 404)
        self.assertEqual(self.client.get(reverse("records:marks_sheet", args=[self.room.pk, self.hindi_paper.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("records:classroom", args=[self.second.pk])).status_code, 404)
        self.client.post(reverse("records:add", args=[self.room.pk, "homework"]), {"subject": self.hindi.pk, "title": "No", "instructions": "x", "due_date": self.today})
        self.assertFalse(Assignment.objects.exists())

    def test_attendance_sheet_updates_instead_of_duplicating(self):
        self.client.force_login(self.lead)
        url = reverse("records:register_sheet", args=[self.room.pk])
        for status in ("P", "A"):
            self.client.post(url, {"date": self.today, f"status-{self.student.pk}": status, f"status-{self.stranger.pk}": "P"})
        self.assertEqual(Attendance.objects.get().status, "A")
        self.client.post(url, {"date": self.today + timedelta(days=2), f"status-{self.student.pk}": "P"})
        self.assertFalse(Attendance.objects.filter(date__gt=self.today).exists())

    def test_marks_sheet_validates_saves_and_locks(self):
        self.client.force_login(self.tutor)
        url, field = reverse("records:marks_sheet", args=[self.room.pk, self.paper.pk]), f"marks-{self.student.pk}"
        for bad in ("51", "-1", "abc", "NaN"):
            with self.subTest(marks=bad):
                self.assertContains(self.client.post(url, {field: bad}), "Nothing was saved")
        self.client.post(url, {field: "41.5"})
        row = Result.objects.get()
        self.assertEqual((row.marks, row.out_of, row.subject, row.assessment), (Decimal("41.5"), 50, self.maths, "Half-yearly"))
        Exam.objects.filter(pk=self.exam.pk).update(published=True)
        self.client.post(url, {field: "50"})
        row.refresh_from_db()
        self.assertEqual(row.marks, Decimal("41.5"))
        self.assertEqual(self.client.get(reverse("records:edit", args=[self.room.pk, "results", row.pk])).status_code, 404)

    def test_timetable_refuses_overlaps(self):
        Timetable.objects.create(classroom=self.room, subject=self.maths, weekday=0, starts=time(9), ends=time(10), teacher=self.tutor)
        clash = Timetable(classroom=self.second, subject=self.maths, weekday=0, starts=time(9, 30), ends=time(10, 30), teacher=self.tutor)
        with self.assertRaises(ValidationError):
            clash.full_clean()


class AccountTests(PortalCase):
    def test_set_password_link_works_once(self):
        args = [urlsafe_base64_encode(force_bytes(self.parent.pk)), default_token_generator.make_token(self.parent)]
        url = reverse("records:set_password", args=args)
        form = self.client.get(url, follow=True)
        self.client.post(form.request["PATH_INFO"], {"new_password1": "a-long-test-pass-91", "new_password2": "a-long-test-pass-91"})
        self.parent.refresh_from_db()
        self.assertTrue(self.parent.check_password("a-long-test-pass-91"))
        self.client.session.flush()
        self.assertContains(self.client.get(url, follow=True), "no longer works")

    def test_forgot_password(self):
        User.objects.filter(pk=self.parent.pk).update(email="parent@example.test", password="pbkdf2_sha256$1$a$b")
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend"):
            self.assertContains(self.client.get(reverse("records:forgot")), "Email is not set up")
        with override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend"):
            known = self.client.post(reverse("records:forgot"), {"email": "parent@example.test"})
            unknown = self.client.post(reverse("records:forgot"), {"email": "nobody@example.test"})
        self.assertEqual(known.content, unknown.content)
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/portal/set-password/", mail.outbox[0].body)

    def test_external_redirect_is_ignored(self):
        self.parent.set_password("test-only-password")
        self.parent.save()
        response = self.client.post("/portal/login/", {"username": "parent", "password": "test-only-password", "next": "https://evil.example"})
        self.assertRedirects(response, "/portal/")


class PaymentTests(PortalCase):
    def test_balance_and_overpayment(self):
        Payment.objects.create(fee=self.fee, amount=400)
        fee = Fee.objects.with_totals().get(pk=self.fee.pk)
        self.assertEqual((fee.balance, fee.state), (Decimal("600"), "partial"))
        with self.assertRaises(ValidationError):
            Payment(fee=self.fee, amount=601).full_clean()

    def test_demo_payment_only_for_demo_students(self):
        self.client.force_login(self.parent)
        url = reverse("records:pay", args=[self.fee.pk])
        self.assertContains(self.client.post(url), "not available yet")
        self.assertFalse(Payment.objects.exists())
        Student.objects.filter(pk=self.student.pk).update(is_demo=True)
        self.client.post(url)
        payment = Payment.objects.get()
        self.assertEqual(payment.mode, "demo")
        self.assertEqual(self.client.get(reverse("records:pay", args=[self.other_fee.pk])).status_code, 404)
        self.assertTrue(self.client.get(reverse("records:receipt", args=[payment.pk])).content.startswith(b"%PDF"))
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("records:receipt", args=[payment.pk])).status_code, 404)

    @override_settings(**RAZORPAY)
    def test_return_needs_signature_and_gateway_confirmation(self):
        order = GatewayOrder.objects.create(fee=self.fee, order_id="order_1", amount=1000, created_by=self.parent)
        self.client.force_login(self.parent)
        url, data = reverse("records:payment_return"), {"razorpay_order_id": "order_1", "razorpay_payment_id": "pay_1", "razorpay_signature": "forged"}
        with patch("records.payments.api") as api:
            self.client.post(url, data)
            api.assert_not_called()
            self.assertFalse(Payment.objects.exists())
            data["razorpay_signature"] = sign("secret", b"order_1|pay_1")
            entity = {"id": "pay_1", "order_id": "order_1", "status": "authorized", "amount": 100000, "currency": "INR"}
            api.return_value = entity
            self.client.post(url, data)
            self.assertFalse(Payment.objects.exists())
            api.return_value = {**entity, "status": "captured"}
            self.client.post(url, data)
            self.client.post(url, data)
        payment = Payment.objects.get()
        self.assertEqual((payment.mode, payment.amount), ("gateway", Decimal("1000")))
        order.refresh_from_db()
        self.assertEqual(order.status, "paid")

    @override_settings(**RAZORPAY)
    def test_webhook(self):
        GatewayOrder.objects.create(fee=self.fee, order_id="order_2", amount=1000)
        entity = {"id": "pay_2", "order_id": "order_2", "status": "captured", "amount": 100, "currency": "INR"}

        def send(entity, secret="hook"):
            body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": entity}}}).encode()
            return self.client.post(reverse("records:payment_webhook"), body, content_type="application/json", headers={"X-Razorpay-Signature": sign(secret, body)})
        self.assertEqual(send(entity, "wrong").status_code, 400)
        send(entity)  # wrong amount
        self.assertFalse(Payment.objects.exists())
        GatewayOrder.objects.update(status="created")
        for _ in range(2):
            self.assertEqual(send({**entity, "amount": 100000}).status_code, 200)
        self.assertEqual(Payment.objects.count(), 1)

    def test_webhook_is_closed_without_a_secret(self):
        body = b"{}"
        response = self.client.post(reverse("records:payment_webhook"), body, content_type="application/json", headers={"X-Razorpay-Signature": sign("", body)})
        self.assertEqual(response.status_code, 400)
