"""Behaviour that matters only on the public server."""
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings

from intake.models import Application, TeacherApplication
from publicsite.models import FAQ
from records.models import Grade, Student
from .media import public_media
from .security import client_ip
from .storage import DatabaseStorage, send_private

User = get_user_model()
SHOW = ("import json; from django.conf import settings as s; print(json.dumps({k: str(getattr(s, k)) for k in "
        "('DEBUG','ALLOWED_HOSTS','CSRF_TRUSTED_ORIGINS','UPLOADS','SESSION_COOKIE_SECURE','CSRF_COOKIE_SECURE','SECURE_SSL_REDIRECT')}"
        " | {'engine': s.DATABASES['default']['ENGINE'], 'static': s.STORAGES['staticfiles']['BACKEND']}))")
RENDER = {"RENDER": "true", "RENDER_EXTERNAL_HOSTNAME": "school.onrender.com", "SECRET_KEY": "x" * 50, "DATABASE_URL": "postgres://u:p@h/db"}


class SettingsTests(SimpleTestCase):
    def load(self, **extra):
        keep = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "TEMP", "TMP", "HOME", "USERPROFILE", "LD_LIBRARY_PATH")}
        with tempfile.TemporaryDirectory() as folder:
            return subprocess.run([sys.executable, "-c", SHOW], cwd=settings.BASE_DIR, capture_output=True, text=True,
                                  env={**keep, "DATA_DIR": folder, "DJANGO_SETTINGS_MODULE": "config.settings", **extra})

    def test_render_is_always_production(self):
        values = json.loads(self.load(**RENDER).stdout)
        self.assertEqual(values["DEBUG"], "False")
        self.assertEqual(values["ALLOWED_HOSTS"], "['school.onrender.com']")
        self.assertEqual(values["CSRF_TRUSTED_ORIGINS"], "['https://school.onrender.com']")
        self.assertEqual((values["UPLOADS"], values["engine"]), ("database", "django.db.backends.postgresql"))
        self.assertEqual({values[k] for k in ("SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "SECURE_SSL_REDIRECT")}, {"True"})
        self.assertIn("Manifest", values["static"])

    def test_bucket_is_used_when_configured(self):
        bucket = {"S3_BUCKET": "b", "S3_ACCESS_KEY_ID": "k", "S3_SECRET_ACCESS_KEY": "s"}
        self.assertEqual(json.loads(self.load(**RENDER, **bucket).stdout)["UPLOADS"], "s3")
        self.assertIn("S3_SECRET_ACCESS_KEY", self.load(**{**RENDER, "S3_BUCKET": "b"}).stderr)

    def test_unsafe_configuration_refuses_to_start(self):
        self.assertIn("Set DATABASE_URL", self.load(**{**RENDER, "DATABASE_URL": ""}).stderr)
        self.assertIn("Set SECRET_KEY", self.load(**{**RENDER, "SECRET_KEY": ""}).stderr)


class UploadStorageTests(TestCase):
    def test_database_storage_keeps_files_and_avoids_overwriting(self):
        store = DatabaseStorage("private")
        first = store.save("resumes/cv.pdf", ContentFile(b"%PDF-1"))
        second = store.save("resumes/cv.pdf", ContentFile(b"%PDF-2"))
        self.assertNotEqual(first, second)
        self.assertEqual((store.open(first).read(), store.size(first)), (b"%PDF-1", 6))
        with self.assertRaises(ValueError):
            store.url(first)
        self.assertFalse(DatabaseStorage("public").exists(first))
        store.delete(first)
        with self.assertRaises(FileNotFoundError):
            store.open(first)

    def test_resume_download_from_the_database(self):
        field = TeacherApplication._meta.get_field("resume")
        with patch.object(field, "storage", DatabaseStorage("private")):
            item = TeacherApplication(name="N", email="t@example.test", qualification="B.Ed.", subject="Hindi", experience_years=1)
            item.resume.save("cv.pdf", ContentFile(b"%PDF-1.7 resume"))
            response = send_private(TeacherApplication.objects.get().resume, "resume")
            self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.7 resume")
            self.assertIn("attachment", response["Content-Disposition"])
            self.assertIn("no-store", response["Cache-Control"])

    def test_public_media_never_serves_private_files(self):
        public = DatabaseStorage("public")
        public.save("school/a.png", ContentFile(b"image"))
        public.save("school/a.html", ContentFile(b"<script>"))
        DatabaseStorage("private").save("resumes/cv.pdf", ContentFile(b"%PDF"))
        request = RequestFactory().get("/media/x")
        from django.http import Http404
        with patch("config.media.default_storage", public):
            self.assertEqual(b"".join(public_media(request, "school/a.png").streaming_content), b"image")
            for name in ("school/a.html", "resumes/cv.pdf", "../private/resumes/cv.pdf", "missing.png"):
                with self.subTest(name=name), self.assertRaises(Http404):
                    public_media(request, name)


class ServerTests(TestCase):
    def test_health_check(self):
        self.assertEqual(self.client.get("/healthz", HTTP_HOST="unknown.example").content, b"ok")
        with patch("config.middleware.connection.cursor", side_effect=OperationalError), self.assertLogs("config.middleware", "ERROR"):
            self.assertEqual(self.client.get("/healthz").status_code, 503)

    def test_client_address_on_render(self):
        make = lambda value: client_ip(RequestFactory().get("/", HTTP_X_FORWARDED_FOR=value, REMOTE_ADDR="10.0.0.9"))
        with override_settings(ON_RENDER=True):
            self.assertEqual(make("8.8.4.4, 172.68.1.1, 10.1.2.3"), "8.8.4.4")
            self.assertEqual(make("1.2.3.4, 8.8.4.4, 172.68.1.1, 10.1.2.3"), "8.8.4.4")  # forged first entry
            self.assertEqual(make("8.8.4.4"), "8.8.4.4")
            self.assertEqual(make("2001:4860::1, 2400:cb00::5"), "2001:4860::1")
            self.assertEqual(make(""), "10.0.0.9")

    def admin(self, **values):
        output = io.StringIO()
        with patch.dict(os.environ, {"DJANGO_SUPERUSER_USERNAME": "", "DJANGO_SUPERUSER_PASSWORD": "", **values}):
            call_command("ensure_admin", stdout=output)
        return output.getvalue()

    def test_first_administrator_is_created_once(self):
        self.assertIn("No administrator yet", self.admin())
        with self.assertRaises(CommandError):
            self.admin(DJANGO_SUPERUSER_USERNAME="head", DJANGO_SUPERUSER_PASSWORD="12345")
        text = self.admin(DJANGO_SUPERUSER_USERNAME="head", DJANGO_SUPERUSER_PASSWORD="a-long-test-pass-91")
        self.assertNotIn("a-long-test-pass-91", text)
        self.admin(DJANGO_SUPERUSER_USERNAME="other", DJANGO_SUPERUSER_PASSWORD="another-test-pass-92")
        user = User.objects.get()
        self.assertTrue(user.username == "head" and user.check_password("a-long-test-pass-91"))

    def seed(self, folder, **values):
        with override_settings(DEBUG=False, DATA_DIR=Path(folder), **values):
            call_command("seed_school_demo", stdout=io.StringIO())

    def test_public_demo_data_is_safe(self):
        with tempfile.TemporaryDirectory() as folder:
            for _ in range(2):
                self.seed(folder, DEMO_DATA="website")
            self.assertTrue(FAQ.objects.exists() and Grade.objects.exists())
            self.assertEqual((User.objects.count(), Student.objects.count(), Application.objects.count()), (0, 0, 0))
            for _ in range(2):
                self.seed(folder, DEMO_DATA="full", DEMO_PASSWORD="")
            self.assertEqual(Student.objects.count(), 26)
            self.assertFalse(User.objects.filter(is_staff=True).exists())
            self.assertFalse(any(user.has_usable_password() for user in User.objects.all()))
            self.assertEqual(os.listdir(folder), [])
