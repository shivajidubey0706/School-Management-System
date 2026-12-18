from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.urls import reverse
from django.utils import timezone

from office.models import Notification
from .models import Assignment, Attendance, Document, Guardian, Payment, Result, Student
from .tests_portal import PortalCase

User = get_user_model()


class AbsenceTests(PortalCase):
    def mark(self, status, day=None):
        self.client.force_login(self.lead)
        self.client.post(reverse("records:register_sheet", args=[self.room.pk]), {"date": day or self.today, f"status-{self.student.pk}": status})

    def titles(self, user=None):
        return list((user or self.parent).school_notifications.order_by("pk").values_list("title", flat=True))

    def test_parent_is_told_once_and_then_corrected(self):
        self.mark("P")
        self.assertEqual(self.titles(), [])
        self.mark("A")
        self.mark("A")
        self.assertEqual(self.titles(), ["child was marked absent"])
        item = self.parent.school_notifications.get()
        self.assertEqual((item.kind, item.url), ("attendance", self.section("attendance")))
        self.mark("P")
        self.assertEqual(self.titles(), ["child was marked absent", "Attendance corrected for child"])
        self.assertIn("now marked present", self.parent.school_notifications.first().body)
        self.assertEqual(Notification.objects.exclude(recipient=self.parent).count(), 0)

    def test_old_registers_and_leave_are_quiet(self):
        self.mark("A", self.today - timedelta(days=20))
        self.mark("P", self.today - timedelta(days=20))
        self.mark("L")
        self.assertEqual(self.titles(), [])

    def test_inactive_parent_and_former_student(self):
        User.objects.filter(pk=self.parent.pk).update(is_active=False)
        self.mark("A")
        self.assertEqual(self.titles(), [])
        User.objects.filter(pk=self.parent.pk).update(is_active=True)
        Student.objects.filter(pk=self.student.pk).update(status="left")
        Attendance.objects.create(student=Student.objects.get(pk=self.student.pk), date=self.today - timedelta(days=1), status="A")
        self.assertEqual(self.titles(), [])

    def test_removed_absence_is_corrected_but_a_removed_student_is_not(self):
        row = Attendance.objects.create(student=self.student, date=self.today, status="A")
        row.delete()
        self.assertEqual(len(self.titles()), 2)
        Attendance.objects.create(student=self.student, date=self.today, status="A")
        self.fee.delete()
        before = len(self.titles())
        self.student.delete()
        self.assertEqual(len(self.titles()), before)


class HomeworkTests(PortalCase):
    def post(self, item=None, **extra):
        self.client.force_login(self.tutor)
        data = {"subject": self.maths.pk, "kind": "homework", "title": "Fractions", "instructions": "Page 4", "due_date": self.today + timedelta(days=2), **extra}
        url = reverse("records:edit", args=[self.room.pk, "homework", item.pk]) if item else reverse("records:add", args=[self.room.pk, "homework"])
        return self.client.post(url, data)

    def test_new_changed_and_withdrawn(self):
        self.post()
        item = Assignment.objects.get()
        for user in (self.parent, self.child):
            self.assertEqual(user.school_notifications.get().title, "New homework")
        self.assertFalse(self.other.school_notifications.exists())
        self.assertFalse(self.tutor.school_notifications.exists())
        self.post(item)
        self.assertEqual(self.parent.school_notifications.count(), 1)  # saved without a change
        self.post(item, due_date=self.today + timedelta(days=4))
        self.post(item, due_date=self.today + timedelta(days=5), instructions="Page 5")
        rows = self.parent.school_notifications.filter(title="Homework updated")
        self.assertEqual(rows.count(), 1)  # the unread one is refreshed
        self.assertIn("Changed: due date, instructions", rows.get().body)
        self.client.post(reverse("records:delete", args=[self.room.pk, "homework", item.pk]), {"confirm": "yes"})
        self.assertTrue(self.parent.school_notifications.filter(title="Homework withdrawn").exists())

    def test_parent_of_two_classmates_gets_one(self):
        twin = Student.objects.create(user=User.objects.create_user("twin"), classroom=self.room, admission_number="A7")
        twin.guardians.add(self.parent)
        self.post()
        self.assertEqual(self.parent.school_notifications.count(), 1)

    def test_past_homework_is_quiet(self):
        self.post(due_date=self.today - timedelta(days=3))
        self.assertEqual(Assignment.objects.count(), 1)
        self.assertFalse(Notification.objects.exists())


class NotificationPageTests(PortalCase):
    def setUp(self):
        self.item = Notification.objects.create(recipient=self.parent, title="New homework", kind="homework", url=self.section("homework"))
        self.fee_item = Notification.objects.create(recipient=self.parent, title="New fee added", kind="fees")
        self.client.force_login(self.parent)
        self.page = reverse("records:notifications")

    def test_opening_marks_one_as_read(self):
        self.assertRedirects(self.client.get(reverse("records:open_notification", args=[self.item.pk])), self.section("homework"))
        self.item.refresh_from_db()
        self.fee_item.refresh_from_db()
        self.assertTrue(self.item.read and self.item.read_at)
        self.assertFalse(self.fee_item.read)

    def test_filters_toggle_and_mark_all(self):
        self.assertNotContains(self.client.get(self.page, {"kind": "fees"}), "New homework")
        toggle = reverse("records:toggle_notification", args=[self.item.pk])
        self.assertRedirects(self.client.post(toggle, {"back": "show=unread&next=https://evil.example"}), self.page + "?show=unread")
        self.assertNotContains(self.client.get(self.page, {"show": "unread"}), "New homework")
        self.client.post(toggle)
        self.item.refresh_from_db()
        self.assertEqual((self.item.read, self.item.read_at), (False, None))
        self.client.post(self.page)
        self.assertFalse(self.parent.school_notifications.filter(read=False).exists())
        self.assertEqual(self.parent.school_notifications.count(), 2)  # history is kept
        self.assertEqual(self.client.get(toggle).status_code, 405)

    def test_other_people_and_outside_links(self):
        self.client.force_login(self.other)
        for name in ("open_notification", "toggle_notification"):
            self.assertEqual(self.client.post(reverse(f"records:{name}", args=[self.item.pk])).status_code, 404)
        self.client.force_login(self.parent)
        Notification.objects.filter(pk=self.item.pk).update(url="https://evil.example/")
        self.assertRedirects(self.client.get(reverse("records:open_notification", args=[self.item.pk])), self.page)


class FamilyPrivacyTests(PortalCase):
    def test_no_page_shows_another_family(self):
        """Every address that takes a record number, tried with another child's record."""
        Student.objects.filter(pk=self.stranger.pk).update(is_demo=True)
        mark = Result.objects.create(student=self.stranger, subject=self.maths, assessment="Test", marks=5, out_of=10)
        payment = Payment.objects.create(fee=self.other_fee, amount=10)
        document = Document.objects.create(student=self.stranger, title="Private", pdf=b"%PDF-1.7")
        work = Assignment(classroom=self.second, subject=self.maths, title="Sheet", instructions="x", due_date=self.today)
        work.attachment.save("sheet.pdf", ContentFile(b"%PDF-1.7"))
        child = self.stranger.pk
        addresses = [("student", [child]), *(("student_section", [child, s]) for s in ("attendance", "timetable", "exams", "results", "homework", "fees", "documents")),
                     ("report_card", [child, mark.pk]), ("report_card", [self.student.pk, mark.pk]), ("receipt", [payment.pk]), ("pay", [self.other_fee.pk]),
                     ("download", [document.pk]), ("homework_file", [work.pk]), ("classroom", [self.second.pk]), ("register_sheet", [self.second.pk])]
        for user in (self.parent, self.child):
            self.client.force_login(user)
            for name, args in addresses:
                with self.subTest(user=user, page=name, args=args):
                    self.assertEqual(self.client.get(reverse(f"records:{name}", args=args)).status_code, 404)
            self.client.post(reverse("records:pay", args=[self.other_fee.pk]))
        self.assertEqual(Payment.objects.count(), 1)
        self.client.logout()
        for name, args in addresses:
            self.assertEqual(self.client.get(reverse(f"records:{name}", args=args)).status_code, 302)

    def test_access_ends_when_the_office_unlinks_or_blocks(self):
        self.client.force_login(self.parent)
        page = reverse("records:student", args=[self.student.pk])
        self.assertEqual(self.client.get(page).status_code, 200)
        self.student.guardians.remove(self.parent)
        self.assertEqual(self.client.get(page).status_code, 404)
        self.student.guardians.add(self.parent)
        User.objects.filter(pk=self.parent.pk).update(is_active=False)
        self.assertEqual(self.client.get(page).status_code, 302)

    def test_sessions(self):
        self.parent.set_password("test-only-password-1")
        self.parent.save()
        elsewhere = self.client_class()
        for client in (self.client, elsewhere):
            client.get("/portal/login/")
            client.post("/portal/login/", {"username": "parent", "password": "test-only-password-1"})
            self.assertEqual(client.get("/portal/").status_code, 200)
        response = self.client.get("/portal/")
        self.assertIn("no-store", response["Cache-Control"])
        self.assertTrue(self.client.cookies["sessionid"]["httponly"])
        self.client.post(reverse("records:password"), {"old_password": "test-only-password-1", "new_password1": "another-long-pass-22", "new_password2": "another-long-pass-22"})
        self.assertEqual(self.client.get("/portal/").status_code, 200)
        self.assertEqual(elsewhere.get("/portal/").status_code, 302)  # other devices are signed out
        old = self.client.cookies["sessionid"].value
        self.assertEqual(self.client.get(reverse("records:logout")).status_code, 405)
        self.client.post(reverse("records:logout"))
        self.client.cookies["sessionid"] = old
        self.assertEqual(self.client.get("/portal/").status_code, 302)  # a signed-out session cannot be reused

    def test_consent(self):
        self.client.force_login(self.parent)
        self.assertContains(self.client.get("/portal/"), "I have read it and agree")
        self.client.post(reverse("records:consent"))
        self.assertIsNone(Guardian.objects.get(user=self.parent).consent_at)
        self.client.post(reverse("records:consent"), {"agree": "yes"})
        given = Guardian.objects.get(user=self.parent).consent_at
        self.assertIsNotNone(given)
        self.assertNotContains(self.client.get("/portal/"), "I have read it and agree")
        self.client.post(reverse("records:consent"), {"agree": "yes"})
        self.assertEqual(Guardian.objects.get(user=self.parent).consent_at, given)
        self.client.force_login(self.child)
        self.assertNotContains(self.client.get("/portal/"), "I have read it and agree")

    def test_registration_needs_consent(self):
        self.client.logout()
        data = {"full_name": "New Parent", "email": "n@example.test", "phone": "9999999999", "username": "newparent",
                "password1": "a-long-test-pass-91", "password2": "a-long-test-pass-91"}
        self.assertContains(self.client.post(reverse("records:register"), data), "tick this box to continue")
        with self.settings(EMAIL_BACKEND="django.core.mail.backends.dummy.EmailBackend"):
            self.client.post(reverse("records:register"), {**data, "privacy_consent": "on"})
        self.assertIsNotNone(Guardian.objects.get(user__username="newparent").consent_at)
