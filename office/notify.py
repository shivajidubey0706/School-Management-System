"""Portal notifications. They are shown after sign-in and are not sent by email, SMS or WhatsApp.

Email is separate: see intake.notifications.
"""
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from .models import Notification

MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"


def send(targets, title, body="", kind="general", key=""):
    """`targets` maps each recipient's id to the page that the notification opens."""
    title, body, now = title[:180], body[:400], timezone.now()
    if key:
        # A repeated change refreshes the unread notification instead of adding another one.
        waiting = Notification.objects.filter(recipient__in=targets, subject_key=key, title=title, read=False)
        fresh = set(waiting.values_list("recipient", flat=True))
        waiting.update(body=body, created=now)
        targets = {pk: url for pk, url in targets.items() if pk not in fresh}
    Notification.objects.bulk_create([
        Notification(recipient_id=pk, title=title, body=body, url=url, kind=kind, subject_key=key, created=now) for pk, url in targets.items()])


def notify(users, title, body="", url="", kind="general", key=""):
    send({getattr(user, "pk", user): url for user in users}, title, body, kind, key)


def notify_staff(permission, title, body="", url=""):
    """Notify active office accounts that are allowed to see this kind of record."""
    staff = get_user_model().objects.with_perm(permission, backend=MODEL_BACKEND).filter(is_staff=True, is_active=True)
    notify(staff.distinct(), title, body, url, "office")


def portal_page(student, section):
    return reverse("records:student_section", args=[student.pk, section])


def notify_parents(student, title, body="", section="attendance", kind="attendance", key=""):
    notify(student.guardians.filter(is_active=True), title, body, portal_page(student, section), kind, key)


def notify_family(student, title, body="", url="", kind="general", key=""):
    people = [student.user_id, *student.guardians.filter(is_active=True).values_list("pk", flat=True)]
    notify(people, title, body, url, kind, key)


def notify_section(room, title, body="", section="homework", kind="homework", key=""):
    """Every active student of a section and their parents. A parent of two classmates gets one notification."""
    targets = {}
    for student in room.students.filter(status="active").select_related("user").prefetch_related("guardians"):
        for person in (student.user, *student.guardians.all()):
            if person.is_active:
                targets.setdefault(person.pk, portal_page(student, section))
    send(targets, title, body, kind, key)


def audience_users(notice):
    """Active portal users who can see an announcement."""
    users = get_user_model().objects.filter(is_active=True)
    room = notice.classroom
    if room:
        teachers = Q(assigned_classrooms=room) | Q(teaching__classroom=room)
        families = Q(school_student__classroom=room) | Q(school_children__classroom=room)
    else:
        teachers = Q(school_teacher__isnull=False) | Q(assigned_classrooms__isnull=False)
        families = Q(school_student__isnull=False) | Q(school_guardian__isnull=False)
    scope = {"all": teachers | families, "teachers": teachers, "families": families}[notice.audience]
    return users.filter(scope).distinct()
