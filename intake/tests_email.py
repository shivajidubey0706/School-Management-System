"""Email queue, delivery log and the Resend and Brevo backends. The providers are played by a local web server."""
import json
import threading
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings
from django.utils import timezone

from config.mail import BrevoBackend, ResendBackend
from .models import Confirmation
from .notifications import WITHHELD, deliver, drain, email_state, queue_email, send_secret

LOCMEM, DUMMY = "django.core.mail.backends.locmem.EmailBackend", "django.core.mail.backends.dummy.EmailBackend"
Status, Kind = Confirmation.Status, Confirmation.Kind


class Provider(BaseHTTPRequestHandler):
    answers, calls = [], []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Provider.calls.append((dict(self.headers), body))
        status, answer = Provider.answers.pop(0)
        self.send_response(status)
        self.end_headers()
        self.wfile.write(answer if isinstance(answer, bytes) else json.dumps(answer).encode())

    def log_message(self, *args):
        pass


class ProviderTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.server = HTTPServer(("127.0.0.1", 0), Provider)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.address = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        super().tearDownClass()

    def send(self, name, *answers):
        Provider.answers, Provider.calls = list(answers), []
        backend = {"resend": ResendBackend, "brevo": BrevoBackend}[name]
        settings = {"EMAIL_BACKEND": f"config.mail.{backend.__name__}", "EMAIL_PROVIDER": name, "RESEND_API_KEY": "re_key", "BREVO_API_KEY": "brevo_key",
                    "DEFAULT_FROM_EMAIL": "Office <office@school.test>", "EMAIL_REPLY_TO": "reply@school.test"}
        with override_settings(**settings), patch.object(backend, "url", self.address), self.captureOnCommitCallbacks(execute=True):
            item = queue_email("parent@family.test", "Fees due", Kind.FEES, lines=["Rs. 100 <b>due</b>"], button=["Open", "https://school.test/x"])
        item.refresh_from_db()
        return item

    def test_resend_accepts(self):
        item = self.send("resend", (200, {"id": "msg_1"}))
        self.assertEqual((item.status, item.delivered, item.provider, item.provider_id), (Status.ACCEPTED, True, "resend", "msg_1"))
        headers, body = Provider.calls[0]
        self.assertEqual(headers["Authorization"], "Bearer re_key")
        self.assertIn("Idempotency-Key", {key.title(): value for key, value in headers.items()})
        self.assertEqual((body["from"], body["to"], body["reply_to"]), ("Office <office@school.test>", ["parent@family.test"], ["reply@school.test"]))
        self.assertIn("&lt;b&gt;due&lt;/b&gt;", body["html"])
        self.assertIn("Rs. 100", body["text"])

    def test_brevo_accepts(self):
        item = self.send("brevo", (201, {"messageId": "<1@brevo>"}))
        self.assertEqual((item.status, item.provider_id), (Status.ACCEPTED, "<1@brevo>"))
        headers, body = Provider.calls[0]
        self.assertEqual({key.lower(): value for key, value in headers.items()}["api-key"], "brevo_key")
        self.assertEqual((body["sender"], body["to"]), ({"email": "office@school.test", "name": "Office"}, [{"email": "parent@family.test"}]))

    def test_refusal_is_final_and_explained(self):
        item = self.send("resend", (403, {"message": "The domain is not verified."}))
        self.assertEqual((item.status, item.delivered, item.sent_at), (Status.FAILED, False, None))
        self.assertIn("domain is not verified", item.error)
        self.assertNotIn("re_key", item.error)

    def test_busy_provider_is_tried_again(self):
        item = self.send("resend", (429, {"message": "Too many requests"}))
        self.assertEqual((item.status, item.attempts), (Status.WAITING, 1))
        self.assertGreater(item.next_try, timezone.now())

    def test_unclear_answers_never_count_as_accepted(self):
        for answer in ((200, {}), (200, b"not json"), (200, [])):
            with self.subTest(answer=answer):
                self.assertFalse(self.send("brevo", answer).delivered)


@override_settings(EMAIL_BACKEND=LOCMEM)
class QueueTests(TestCase):
    def queue(self, address="parent@family.test"):
        with self.captureOnCommitCallbacks(execute=True):
            item = queue_email(address, "Hello", Kind.ACCOUNT, lines=["Text"])
        item.refresh_from_db()
        return item

    def test_retries_stop_after_three_attempts(self):
        with patch("django.core.mail.backends.locmem.EmailBackend.send_messages", side_effect=OSError("no route")):
            item = self.queue()
            for expected in (Status.WAITING, Status.FAILED):
                Confirmation.objects.update(next_try=timezone.now() - timedelta(seconds=1))
                drain()
                item.refresh_from_db()
                self.assertEqual(item.status, expected)
            drain()
        item.refresh_from_db()
        self.assertEqual((item.attempts, item.error), (3, "no route"))

    def test_nothing_is_claimed_without_a_provider(self):
        with override_settings(EMAIL_BACKEND=DUMMY):
            item = self.queue()
            self.assertEqual((item.status, item.delivered, email_state()), (Status.HELD, False, "off"))
            self.assertFalse(deliver(item.pk))
        drain()  # old messages are not sent in bulk when a provider is added later
        self.assertEqual(len(mail.outbox), 0)
        self.assertTrue(deliver(item.pk))

    @override_settings(EMAIL_SKIP_RESERVED=True)
    def test_sample_addresses_are_never_submitted(self):
        self.assertEqual(self.queue("someone@example.test").status, Status.SKIPPED)
        self.assertEqual(self.queue("parent@login.example.test").status, Status.SKIPPED)
        with override_settings(DEMO_EMAIL_TO="presenter@real-inbox.com"):
            self.assertEqual(self.queue("parent@login.example.test").status, Status.ACCEPTED)
            self.assertEqual(self.queue("someone@example.test").status, Status.SKIPPED)
        self.assertEqual((mail.outbox[0].to, mail.outbox[0].subject), (["presenter@real-inbox.com"], "[Demo] Hello"))
        self.assertIn("about fictional people", mail.outbox[0].alternatives[0][0])

    def test_practice_mode_is_not_called_sent(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder, override_settings(EMAIL_BACKEND="django.core.mail.backends.filebased.EmailBackend", EMAIL_FILE_PATH=folder):
            item = self.queue()
            self.assertEqual((item.status, item.delivered, email_state()), (Status.LOCAL, False, "local"))

    def test_secrets_are_not_stored(self):
        item = send_secret("parent@family.test", "Your code", Kind.CODE, code="482913")
        self.assertIn("482913", mail.outbox[0].body)
        self.assertEqual((item.body, item.content, item.status), (WITHHELD, {}, Status.ACCEPTED))
        Confirmation.objects.update(delivered=False, status=Status.FAILED)
        self.assertFalse(deliver(item.pk))

    def test_interrupted_email_is_reported_not_resent(self):
        item = Confirmation.objects.create(recipient="a@family.test", subject="x", body="x", status=Status.SENDING, next_try=timezone.now() - timedelta(minutes=1))
        drain()
        item.refresh_from_db()
        self.assertEqual((item.status, len(mail.outbox)), (Status.FAILED, 0))

    def test_header_injection_is_removed(self):
        with self.captureOnCommitCallbacks(execute=True):
            queue_email("parent@family.test", "Hi\nBcc: x@evil.test", Kind.ACCOUNT, lines=["Text"])
        self.assertEqual(mail.outbox[0].subject, "Hi Bcc: x@evil.test")

    def test_email_page(self):
        boss = get_user_model().objects.create_superuser("boss", "boss@family.test")
        clerk = get_user_model().objects.create_user("clerk", is_staff=True)
        self.client.force_login(clerk)
        self.assertEqual(self.client.get("/office/email/").status_code, 403)
        self.client.force_login(boss)
        Confirmation.objects.all().delete()  # the sign-in email
        with self.captureOnCommitCallbacks(execute=True):
            page = self.client.post("/office/email/", {"address": "boss@family.test"}, follow=True)
        self.assertContains(page, "accepted by the email provider")
        self.assertEqual(len(mail.outbox), 1)
        with override_settings(EMAIL_BACKEND=DUMMY, EMAIL_MISSING=["RESEND_API_KEY"], RESEND_API_KEY="re_very_secret"):
            page = self.client.get("/office/email/")
            self.assertContains(page, "No email leaves this website")
            self.assertContains(page, "RESEND_API_KEY")
            self.assertNotContains(page, "re_very_secret")
