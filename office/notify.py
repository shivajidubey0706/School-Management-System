"""Portal notifications, shown after sign-in. Attendance, homework, results and fees are also emailed.

The email log in intake.notifications records what the provider accepted. Nothing is sent by SMS or WhatsApp.
"""
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from intake.models import Confirmation
from intake.notifications import Status, queue_many, site, text_of
from .models import Notification

MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"


EMAILED = {"attendance", "homework", "results", "fees"}


def email_rows(rows, kind, key=""):
    """Email `rows` of (user id, title, body, url) to active people with an address who have not opted out."""
    if kind not in EMAILED or not rows:
        return
    User, people = get_user_model(), {}
    ids = [row[0] for row in rows]
    for start in range(0, len(ids), 500):  # SQLite limits the number of values in one query
        people.update(User.objects.filter(pk__in=ids[start:start + 500], is_active=True).exclude(email="").exclude(email_choices__school_updates=False).in_bulk())
    emails = []
    for pk, title, body, url in rows:
        user = people.get(pk)
        if user is None:
            continue
        content = {"heading": title, "name": user.get_full_name() or user.username, "lines": [body], "button": ["Open the portal", site(url)], "choice": True}
        # A second change before the first email has left replaces its text.
        if key and Confirmation.objects.filter(recipient=user.email, subject_key=key, subject=title[:150], status=Status.WAITING, attempts=0).update(content=content, body=text_of(content)):
            continue
        emails.append((user.email, title, content))
    queue_many(emails, kind, key)


def send_rows(rows, kind="general", key=""):
    """One portal notification per row of (user id, title, body, url), plus email where that applies."""
    now = timezone.now()
    Notification.objects.bulk_create([Notification(recipient_id=pk, title=title[:180], body=body[:400], url=url, kind=kind, subject_key=key, created=now)
                                      for pk, title, body, url in rows], batch_size=500)
    email_rows(rows, kind, key)


def send(targets, title, body="", kind="general", key=""):
    """`targets` maps each recipient's id to the page that the notification opens."""
    title, body, now = title[:180], body[:400], timezone.now()
    email_rows([(pk, title, body, url) for pk, url in targets.items()], kind, key)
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


def family_rows(student, title, body, url):
    """Rows for `send_rows`. Fetch students with their user and guardians first."""
    people = {person.pk: person for person in (student.user, *student.guardians.all()) if person.is_active}
    return [(pk, title, body, url) for pk in people]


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
