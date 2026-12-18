from django.conf import settings
from django.db import models
from django.utils import timezone

USER = settings.AUTH_USER_MODEL


class Notification(models.Model):
    """A message inside the portal. The email log is kept separately in intake.Confirmation."""
    class Kind(models.TextChoices):
        ATTENDANCE = "attendance", "Attendance"
        HOMEWORK = "homework", "Homework"
        RESULTS = "results", "Results"
        FEES = "fees", "Fees"
        NOTICE = "notice", "Announcements"
        OFFICE = "office", "School office"
        GENERAL = "general", "General"

    recipient = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="school_notifications")
    kind = models.CharField("type", max_length=12, choices=Kind.choices, default=Kind.GENERAL)
    title = models.CharField(max_length=180)
    body = models.CharField(max_length=400, blank=True)
    url = models.CharField(max_length=200, blank=True)
    read = models.BooleanField(default=False)
    read_at = models.DateTimeField("read on", null=True, blank=True)
    subject_key = models.CharField(max_length=60, blank=True, editable=False, db_index=True)  # what it is about, such as homework:12
    created = models.DateTimeField("sent", default=timezone.now)

    class Meta:
        ordering = ["-created", "-pk"]
        indexes = [models.Index(fields=["recipient", "read"])]

    def __str__(self):
        return self.title


class AuditLog(models.Model):
    """Who changed which record. Field names are stored, never field values."""
    class Action(models.TextChoices):
        CREATE = "create", "Created"
        UPDATE = "update", "Updated"
        DELETE = "delete", "Deleted"
        ACTION = "action", "Action"

    actor = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name="+")
    action = models.CharField(max_length=8, choices=Action.choices)
    model = models.CharField("record type", max_length=60)
    object_id = models.CharField(max_length=40, blank=True)
    label = models.CharField("record", max_length=200)
    fields = models.CharField("changed fields", max_length=500, blank=True)
    created = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created", "-pk"]
        verbose_name = "audit entry"
        verbose_name_plural = "audit log"

    def __str__(self):
        return f"{self.get_action_display()} {self.model}: {self.label}"


class LoginEvent(models.Model):
    """Sign-in attempts. A failed attempt keeps an account link only when the username exists."""
    user = models.ForeignKey(USER, on_delete=models.CASCADE, null=True, related_name="login_events")
    role = models.CharField(max_length=20, blank=True)
    success = models.BooleanField()
    created = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created", "-pk"]
        verbose_name = "sign-in"

    def __str__(self):
        return f"{self.user or 'Unknown account'} · {'signed in' if self.success else 'failed'}"


class UserActivity(models.Model):
    """One row per signed-in user per day, for daily and monthly active users."""
    user = models.ForeignKey(USER, on_delete=models.CASCADE, related_name="+")
    date = models.DateField(default=timezone.localdate, db_index=True)

    class Meta:
        unique_together = ("user", "date")


class PageView(models.Model):
    """Anonymous public page views. No IP address, user agent string or account is stored."""
    path = models.CharField(max_length=200)
    date = models.DateField(default=timezone.localdate)
    visitor = models.CharField(max_length=32, blank=True)
    device = models.CharField(max_length=10)
    referrer = models.CharField(max_length=120, blank=True)

    class Meta:
        indexes = [models.Index(fields=["date", "visitor"])]


class SeedMarker(models.Model):
    """Remembers finished demo stages, so deleted demo rows are not recreated."""
    name = models.CharField(max_length=60, unique=True)
    created = models.DateTimeField(auto_now_add=True)


class DemoRecord(models.Model):
    """One record that the demo school created. A reset deletes only what is listed here."""
    model = models.CharField(max_length=60)
    object_id = models.BigIntegerField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["model", "object_id"], name="unique_demo_record")]

    def __str__(self):
        return f"{self.model} {self.object_id}"


class StoredFile(models.Model):
    """One uploaded file, used only when uploads are kept in the database."""
    area = models.CharField(max_length=10)
    name = models.CharField(max_length=255)
    content = models.BinaryField(editable=False)
    size = models.PositiveIntegerField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["area", "name"], name="unique_stored_file")]

    def __str__(self):
        return self.name
