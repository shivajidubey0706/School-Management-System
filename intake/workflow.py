"""Status changes and admission, shared by the dashboard and the tests."""
import re

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from records.models import Guardian, Student
from .models import Application, ApplicationEvent, TeacherApplication
from .notifications import queue_confirmation


def link(item):
    return {"application": item} if isinstance(item, Application) else {"teacher_application": item}


def add_event(item, title, note="", public=False, actor=None):
    return ApplicationEvent.objects.create(title=title, note=note, public=public, actor=actor, **link(item))


@transaction.atomic
def change_status(item, status, message="", actor=None):
    """Record a decision, update the tracker and email the applicant."""
    item.status = status
    item.applicant_message = message
    item.save()
    label = item.get_status_display()
    add_event(item, f"Status: {label}", message, public=True, actor=actor)
    teaching = isinstance(item, TeacherApplication)
    body = f"The status of your {'teaching' if teaching else 'admission'} application {item.reference} is now: {label}."
    if teaching and status == TeacherApplication.Status.INTERVIEW and item.interview_at:
        body += f"\n\nInterview: {timezone.localtime(item.interview_at):%d %B %Y, %I:%M %p}"
        if item.interview_place:
            body += f"\nPlace: {item.interview_place}"
    if message:
        body += f"\n\nMessage from the school office:\n{message}"
    queue_confirmation(item.email, "Update on your application", body + "\n\nUse your reference and email on the application tracking page for details.")


def new_username(base):
    """A readable, unused username."""
    User = get_user_model()
    base = re.sub(r"[^a-z0-9]+", ".", base.lower()).strip(".")[:100] or "user"
    name, number = base, 1
    while User.objects.filter(username=name).exists():
        number += 1
        name = f"{base}{number}"
    return name


def create_account(full_name, email="", username=""):
    """Create an account that cannot sign in until its owner sets a password by link."""
    first, _, last = full_name.strip().partition(" ")
    return get_user_model().objects.create_user(username or new_username(full_name), email=email, password=None,
                                                first_name=first[:150], last_name=last[:150])


@transaction.atomic
def admit(application, classroom, admission_number, guardian=None, actor=None):
    """Convert an approved application into a student record with a linked parent."""
    application = Application.objects.select_for_update().get(pk=application.pk)
    if application.student_id:
        raise ValidationError("This application already has a student record.")
    if application.status not in (Application.Status.APPROVED, Application.Status.OFFER):
        raise ValidationError("Approve the application before creating a student record.")
    if Student.objects.filter(admission_number=admission_number).exists():
        raise ValidationError("That admission number is already in use.")
    gender = {"female": "F", "girl": "F", "male": "M", "boy": "M"}.get(application.gender.strip().lower(), "")
    student = Student.objects.create(
        user=create_account(application.student_name, username=new_username(admission_number)),
        classroom=classroom, admission_number=admission_number, birth_date=application.date_of_birth,
        gender=gender, address=application.address)
    if guardian is None:
        guardian = create_account(application.guardian, application.email)
    Guardian.objects.get_or_create(user=guardian, defaults={
        "phone": application.phone, "address": application.address, "occupation": application.occupation})
    student.guardians.add(guardian)
    application.student = student
    change_status(application, Application.Status.ADMITTED,
                  "Your child has been admitted. The school office will share portal access.", actor)
    return student
