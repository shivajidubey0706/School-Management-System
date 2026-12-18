import io
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from records.models import Classroom, Student
from .models import Application, Attachment, Confirmation, Enquiry, TeacherApplication
from .notifications import deliver
from .workflow import admit, change_status

LOCMEM = "django.core.mail.backends.locmem.EmailBackend"
DUMMY = "django.core.mail.backends.dummy.EmailBackend"


def picture(name="scan.png"):
    content = io.BytesIO()
    Image.new("RGB", (20, 25), "white").save(content, "PNG")
    return SimpleUploadedFile(name, content.getvalue(), "image/png")


def resume(name="resume.pdf", content=b"%PDF-1.7 test"):
    return SimpleUploadedFile(name, content, "application/pdf")


def teacher_data(**extra):
    return {"name": "Demo Candidate", "email": "candidate@example.test", "phone": "9999999999", "address": "Orai", "date_of_birth": "1990-02-03",
            "qualification": "B.Ed.", "specialization": "Physics", "experience_years": 2, "subject": "Science", "classes": "Classes 6 to 8",
            "statement": "I enjoy teaching.", "resume": resume(), "privacy_consent": "on", **extra}


class IntakeTests(TestCase):
    application = {"student_name": "Test Student", "date_of_birth": "2018-06-14", "grade": "Class 3",
                   "guardian": "Test Guardian", "phone": "+91 99999 99999", "email": "family@example.test",
                   "address": "Test address", "privacy_consent": "on"}

    def setUp(self):
        cache.clear()  # request limits are kept in the cache

    def test_submit_track_and_process(self):
        response = self.client.post(reverse("intake:apply"), self.application, follow=True)
        app = Application.objects.get()
        self.assertContains(response, app.reference)
        app.status = Application.Status.REVIEW
        app.save()
        result = self.client.post(reverse("intake:track"), {"reference": app.reference.lower(),
                                                            "email": "FAMILY@example.test"})
        self.assertContains(result, "Under review")
        self.assertNotContains(result, app.student_name)
        mismatch = self.client.post(reverse("intake:track"), {"reference": app.reference, "email": "other@example.test"})
        self.assertNotContains(mismatch, "Under review")
        self.assertContains(mismatch, "match those details")
        self.assertEqual(Client().get(reverse("intake:receipt")).status_code, 404)

    def test_server_rejects_invalid_fields(self):
        response = self.client.post(reverse("intake:apply"), {**self.application, "phone": "abc",
                                                              "date_of_birth": "2100-01-01"})
        self.assertContains(response, "7 to 15 digits")
        self.assertFalse(Application.objects.exists())

    def test_consent_is_required_and_dated(self):
        forms = [(reverse("intake:apply"), Application, self.application), ("/services/teach/", TeacherApplication, teacher_data()),
                 (reverse("intake:contact"), Enquiry, {"name": "Test", "email": "guest@example.test", "message": "Hello", "privacy_consent": "on"})]
        for url, model, data in forms:
            with self.subTest(url=url):
                refused = self.client.post(url, {**data, "privacy_consent": ""})
                self.assertContains(refused, "tick this box to continue")
                self.assertFalse(model.objects.exists())
                self.client.post(url, {**data, **({"resume": resume()} if "resume" in data else {})})
                self.assertIsNotNone(model.objects.get().consent_at)

    def test_rejects_unreadable_document(self):
        response = self.client.post(reverse("intake:apply"), {**self.application,
            "supporting_document": SimpleUploadedFile("scan.jpg", b"invalid", "image/jpeg")})
        self.assertContains(response, "valid JPG or PNG")
        self.assertFalse(Application.objects.exists())

    def test_private_attachment_permissions(self):
        response = self.client.post(reverse("intake:apply"), {**self.application, "supporting_document": picture()})
        self.assertRedirects(response, reverse("intake:receipt"), fetch_redirect_response=False)
        url = reverse("intake:document", args=[Attachment.objects.get().pk])
        self.assertEqual(self.client.get(url).status_code, 403)
        staff = get_user_model().objects.create_user(username="officer", is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(url).status_code, 403)
        staff.user_permissions.add(Permission.objects.get(codename="view_application", content_type__app_label="intake"))
        download = self.client.get(url)
        self.assertEqual(download.status_code, 200)
        self.assertTrue(download["Content-Disposition"].startswith("attachment"))
        with Image.open(io.BytesIO(download.content)) as image:
            self.assertEqual(image.format, "JPEG")

    @override_settings(EMAIL_BACKEND=LOCMEM, SCHOOL_OFFICE_EMAIL="office@example.test")
    def test_enquiry_categories_and_office_notifications(self):
        for endpoint, kind in [("contact", Enquiry.Kind.CONTACT), ("admission_enquiry", Enquiry.Kind.ADMISSION)]:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.client.post(reverse("intake:" + endpoint),
                    {"name": "Test", "email": "guest@example.test", "message": "When can I visit?", "privacy_consent": "on"}, follow=True)
            self.assertContains(response, "Enquiry received")
            self.assertTrue(Enquiry.objects.filter(kind=kind).exists())
        self.assertEqual(len(mail.outbox), 4)
        self.assertEqual([m.to[0] for m in mail.outbox], ["guest@example.test", "office@example.test"] * 2)

    @override_settings(EMAIL_BACKEND=LOCMEM)
    def test_teacher_receipt_and_student_confirmation(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("intake:teacher_apply"), teacher_data(), follow=True)
        self.assertContains(response, "Teaching application received")
        self.assertContains(response, TeacherApplication.objects.get().reference)
        self.assertEqual(mail.outbox[0].to, ["candidate@example.test"])
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("intake:apply"), self.application)
        self.assertIn(Application.objects.get().reference, mail.outbox[1].body)
        self.assertEqual(mail.outbox[1].to, [self.application["email"]])
        self.assertEqual(Confirmation.objects.filter(delivered=True).count(), 2)

    @override_settings(EMAIL_BACKEND=DUMMY)
    def test_pending_confirmation_retries_once(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post(reverse("intake:contact"), {"name": "Test", "email": "guest@example.test", "message": "Hello", "privacy_consent": "on"}, follow=True)
        self.assertContains(response, "No confirmation email has been sent")
        item = Confirmation.objects.get()
        self.assertFalse(item.delivered)
        with override_settings(EMAIL_BACKEND=LOCMEM):
            self.assertTrue(deliver(item.pk))
            self.assertFalse(deliver(item.pk))
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(EMAIL_BACKEND=LOCMEM)
    def test_refused_email_stays_pending(self):
        item = Confirmation.objects.create(recipient="guest@example.test", subject="Hi", body="Hi")
        with patch("django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=OSError), self.assertLogs("intake.notifications", "WARNING"):
            self.assertFalse(deliver(item.pk))
        item.refresh_from_db()
        self.assertFalse(item.delivered)

    def test_duplicate_open_application_is_refused(self):
        for _ in range(2):
            response = self.client.post(reverse("intake:apply"), self.application)
        self.assertContains(response, "already being reviewed")
        self.assertEqual(Application.objects.count(), 1)

    def test_correction_round_trip(self):
        self.client.post(reverse("intake:apply"), self.application)
        app = Application.objects.get()
        self.assertEqual(self.client.get(reverse("intake:correct")).status_code, 404)
        change_status(app, "correction", "Fix the address.")
        self.assertEqual(self.client.get(reverse("intake:correct")).status_code, 404)  # not verified yet
        response = self.client.post(reverse("intake:track"), {"reference": app.reference, "email": app.email})
        self.assertContains(response, "Fix the address.")
        self.client.post(reverse("intake:correct"), {**self.application, "address": "New address", "birth_certificate": picture()})
        app.refresh_from_db()
        self.assertEqual((app.status, app.address), ("review", "New address"))
        self.assertEqual(app.documents.get().kind, "birth")

    def test_admission_needs_approval_and_happens_once(self):
        room = Classroom.objects.create(name="Class 3", section="A")
        app = Application.objects.create(**{k: v for k, v in self.application.items() if k != "privacy_consent"}, gender="Female")
        with self.assertRaises(ValidationError):
            admit(app, room, "SPS-1")
        change_status(app, "approved")
        student = admit(app, room, "SPS-1")
        self.assertEqual((student.classroom, student.gender, student.guardians.count()), (room, "F", 1))
        self.assertFalse(student.user.has_usable_password())
        with self.assertRaises(ValidationError):
            admit(app, room, "SPS-2")
        self.assertEqual(Student.objects.count(), 1)


class TeacherApplicationTests(TestCase):
    url = "/services/teach/"

    def setUp(self):
        cache.clear()  # request limits are kept in the cache

    def test_resume_types(self):
        bad = [resume("cv.exe"), resume("cv.pdf", b"not a pdf"), resume("cv.docx", b"%PDF-1.7"), resume("cv.pdf", b"%PDF-" + b"x" * (5 * 1024 * 1024 + 1))]
        for file in bad:
            with self.subTest(file=file.name):
                self.client.post(self.url, teacher_data(resume=file))
                self.assertFalse(TeacherApplication.objects.exists())
        self.assertEqual(self.client.post(self.url, teacher_data(resume="")).status_code, 200)
        self.assertFalse(TeacherApplication.objects.exists())

    def test_photo_is_reencoded_and_files_stay_private(self):
        self.client.post(self.url, teacher_data(photo=picture()))
        item = TeacherApplication.objects.get()
        self.assertTrue(item.resume and item.photo)
        url = reverse("office:file", args=["recruitment", item.pk, "resume"])
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(get_user_model().objects.create_user("family"))
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(get_user_model().objects.create_superuser("boss"))
        response = self.client.get(url)
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.7 test")
        self.assertIn("attachment", response["Content-Disposition"])

    def test_minimum_age_and_duplicates(self):
        young = (timezone.localdate() - timedelta(days=365 * 10)).isoformat()
        self.assertContains(self.client.post(self.url, teacher_data(date_of_birth=young)), "at least 18")
        self.client.post(self.url, teacher_data())
        self.assertContains(self.client.post(self.url, teacher_data()), "already have an open application")
        self.assertEqual(TeacherApplication.objects.count(), 1)

    def test_tracking_shows_status_but_not_private_details(self):
        self.client.post(self.url, teacher_data())
        item = TeacherApplication.objects.get()
        item.remarks = "Internal only"
        item.interview_at = timezone.now() + timedelta(days=3)
        change_status(item, "interview", "Bring originals.")
        response = self.client.post("/services/teach/track/", {"reference": item.reference, "email": item.email})
        self.assertContains(response, "Interview scheduled")
        self.assertContains(response, "Bring originals.")
        self.assertNotContains(response, "Internal only")
        self.assertNotContains(response, item.name)
        wrong = self.client.post("/services/track/", {"reference": item.reference, "email": item.email})
        self.assertContains(wrong, "match those details")

    def test_office_is_notified(self):
        boss = get_user_model().objects.create_superuser("boss")
        self.client.post(self.url, teacher_data())
        self.assertEqual(boss.school_notifications.get().title, "New teaching application")
