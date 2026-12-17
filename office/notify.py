"""Portal notifications. Email is queued separately in intake.notifications."""
from django.contrib.auth import get_user_model
from django.db.models import Q

from .models import Notification

MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"


def notify(users, title, body="", url=""):
    Notification.objects.bulk_create([
        Notification(recipient_id=pk, title=title[:180], body=body[:400], url=url)
        for pk in {getattr(user, "pk", user) for user in users}])


def notify_staff(permission, title, body="", url=""):
    """Notify active office accounts that are allowed to see this kind of record."""
    staff = get_user_model().objects.with_perm(permission, backend=MODEL_BACKEND).filter(is_staff=True, is_active=True)
    notify(staff.distinct(), title, body, url)


def notify_family(student, title, body="", url=""):
    people = [student.user_id, *student.guardians.filter(is_active=True).values_list("pk", flat=True)]
    notify(people, title, body, url)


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
