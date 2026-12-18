import secrets

from django.conf import settings
from django.db import models
from django.db.models import Q

from config.storage import private_storage, validate_document


def tracking_code():
    return secrets.token_hex(12).upper()


class Application(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        REVIEW = "review", "Under review"
        CONTACT = "contact", "Contact requested"
        CORRECTION = "correction", "Correction requested"
        OFFER = "offer", "Place offered"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Not accepted"
        ADMITTED = "admitted", "Admitted"
        CLOSED = "closed", "Closed"

    PENDING = ("received", "review", "contact", "correction")
    ACCEPTED = ("offer", "approved", "admitted")

    reference = models.CharField(max_length=24, unique=True, default=tracking_code, editable=False)
    student_name = models.CharField(max_length=120)
    date_of_birth = models.DateField()
    gender = models.CharField(max_length=40, blank=True)
    grade = models.CharField(max_length=60)
    guardian = models.CharField(max_length=120)
    phone = models.CharField(max_length=30)
    email = models.EmailField(db_index=True)
    address = models.CharField(max_length=500)
    previous_school = models.CharField(max_length=180, blank=True)
    father_name = models.CharField(max_length=120, blank=True)
    mother_name = models.CharField(max_length=120, blank=True)
    occupation = models.CharField("guardian occupation", max_length=120, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.RECEIVED, db_index=True)
    applicant_message = models.TextField("message to applicant", max_length=1000, blank=True,
        help_text="Shown on the tracking page and included in the status email.")
    remarks = models.TextField("internal remarks", max_length=2000, blank=True, help_text="Only the school office sees this.")
    student = models.OneToOneField("records.Student", on_delete=models.SET_NULL, null=True, blank=True, editable=False,
        related_name="admission_application")
    consent_at = models.DateTimeField("privacy consent given", null=True, blank=True, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created"]
        verbose_name = "admission application"

    def __str__(self):
        return self.student_name


class Attachment(models.Model):
    class Kind(models.TextChoices):
        BIRTH = "birth", "Birth certificate"
        PHOTO = "photo", "Student photograph"
        MARKS = "marks", "Previous report card"
        TRANSFER = "transfer", "Transfer certificate"
        ADDRESS = "address", "Address proof"
        OTHER = "other", "Supporting document"

    application = models.ForeignKey(Application, on_delete=models.CASCADE, related_name="documents")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.OTHER)
    data = models.BinaryField(editable=False)
    mime = models.CharField(max_length=20, editable=False)
    verified = models.BooleanField(default=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    @property
    def extension(self):
        return ".pdf" if self.mime == "application/pdf" else ".jpg"

    def __str__(self):
        return self.get_kind_display()


class Enquiry(models.Model):
    class Kind(models.TextChoices):
        ADMISSION = "admission", "Admissions"
        CONTACT = "contact", "General contact"

    kind = models.CharField(max_length=12, choices=Kind.choices)
    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    message = models.TextField(max_length=2500)
    resolved = models.BooleanField(default=False)
    consent_at = models.DateTimeField("privacy consent given", null=True, blank=True, editable=False)
    remarks = models.TextField("internal remarks", max_length=2000, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created"]
        verbose_name = "enquiry"
        verbose_name_plural = "enquiries"

    def __str__(self):
        return self.name


class TeacherApplication(models.Model):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        REVIEW = "review", "Under review"
        SHORTLISTED = "shortlisted", "Shortlisted"
        INTERVIEW = "interview", "Interview scheduled"
        SELECTED = "selected", "Selected"
        REJECTED = "rejected", "Not selected"
        WITHDRAWN = "withdrawn", "Withdrawn"

    PENDING = ("received", "review", "shortlisted", "interview")

    reference = models.CharField(max_length=24, unique=True, default=tracking_code, editable=False)
    name = models.CharField("full name", max_length=120)
    email = models.EmailField("email address", db_index=True)
    phone = models.CharField("mobile number", max_length=30, blank=True)
    address = models.CharField(max_length=500, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    gender = models.CharField(max_length=40, blank=True)
    qualification = models.CharField("highest qualification", max_length=180)
    specialization = models.CharField(max_length=180, blank=True)
    experience_years = models.PositiveSmallIntegerField("teaching experience (years)")
    previous_school = models.CharField(max_length=180, blank=True)
    subject = models.CharField("subjects", max_length=100)
    classes = models.CharField("classes you can teach", max_length=180, blank=True)
    expected_salary = models.PositiveIntegerField("expected monthly salary (Rs.)", null=True, blank=True)
    statement = models.TextField("cover letter", max_length=2000, blank=True)
    resume = models.FileField("resume / CV", upload_to="resumes/%Y/%m/", storage=private_storage, blank=True, validators=[validate_document])
    photo = models.FileField("photograph", upload_to="applicant-photos/%Y/%m/", storage=private_storage, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.RECEIVED, db_index=True)
    consent_at = models.DateTimeField("privacy consent given", null=True, blank=True, editable=False)
    interview_at = models.DateTimeField(null=True, blank=True)
    interview_place = models.CharField(max_length=200, blank=True)
    applicant_message = models.TextField("message to applicant", max_length=1000, blank=True,
        help_text="Shown on the tracking page and included in the status email.")
    remarks = models.TextField("internal remarks", max_length=2000, blank=True, help_text="Only the school office sees this.")
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created"]
        verbose_name = "teaching application"

    def __str__(self):
        return self.name


class ApplicationEvent(models.Model):
    """History for either kind of application."""
    application = models.ForeignKey(Application, on_delete=models.CASCADE, null=True, related_name="events")
    teacher_application = models.ForeignKey(TeacherApplication, on_delete=models.CASCADE, null=True, related_name="events")
    title = models.CharField(max_length=180)
    note = models.TextField(blank=True)
    public = models.BooleanField(default=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created", "-pk"]
        constraints = [models.CheckConstraint(name="event_has_one_application", condition=
            Q(application__isnull=False, teacher_application__isnull=True) |
            Q(application__isnull=True, teacher_application__isnull=False))]

    def __str__(self):
        return self.title


class Confirmation(models.Model):
    """Outgoing email queue and delivery log. `delivered` is true only after the provider accepted the email."""
    class Kind(models.TextChoices):
        APPLICATION = "application", "Applications and enquiries"
        CODE = "code", "Verification code"
        ACCOUNT = "account", "Account"
        LOGIN = "login", "Sign-in"
        SECURITY = "security", "Password and security"
        ATTENDANCE = "attendance", "Attendance"
        HOMEWORK = "homework", "Homework"
        RESULTS = "results", "Results"
        FEES = "fees", "Fees"
        TEST = "test", "Test"

    class Status(models.TextChoices):
        WAITING = "waiting", "Waiting to be sent"
        SENDING = "sending", "Sending"
        ACCEPTED = "accepted", "Accepted by the email provider"
        LOCAL = "local", "Saved on this PC, not sent"
        FAILED = "failed", "Failed"
        HELD = "held", "Not sent: email is not set up"
        SKIPPED = "skipped", "Not sent: sample address"

    recipient = models.EmailField()
    subject = models.CharField(max_length=150)
    body = models.TextField()
    content = models.JSONField(default=dict, blank=True, editable=False)  # headings, facts and button for the designed version
    kind = models.CharField("type", max_length=12, choices=Kind.choices, default=Kind.APPLICATION)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.HELD, db_index=True)
    secret = models.BooleanField("content not kept", default=False, editable=False)  # codes and private links are never stored
    attempts = models.PositiveSmallIntegerField(default=0)
    error = models.CharField("last problem", max_length=300, blank=True)
    provider = models.CharField(max_length=20, blank=True)
    provider_id = models.CharField("provider's message number", max_length=200, blank=True)
    subject_key = models.CharField(max_length=60, blank=True, editable=False)  # what it is about, such as homework:12
    delivered = models.BooleanField("accepted", default=False)
    next_try = models.DateTimeField(null=True, blank=True, editable=False)
    sent_at = models.DateTimeField("accepted on", null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created", "-pk"]
        verbose_name = "email"
        indexes = [models.Index(fields=["status", "next_try"])]

    def __str__(self):
        return self.subject
