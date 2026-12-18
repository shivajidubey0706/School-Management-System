import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

from publicsite.models import SchoolProfile
from .models import Confirmation

log = logging.getLogger(__name__)
UNSENT_BACKENDS = ("dummy.EmailBackend", "console.EmailBackend", "filebased.EmailBackend")


def email_configured():
    return not settings.EMAIL_BACKEND.endswith(UNSENT_BACKENDS)


def deliver(pk):
    """Send one queued email. Returns True only when the mail server accepts it."""
    if not email_configured():
        return False
    with transaction.atomic():
        if not Confirmation.objects.filter(pk=pk, delivered=False).update(delivered=True):
            return False
        item = Confirmation.objects.get(pk=pk)
        try:
            success = send_mail(item.subject, item.body, settings.DEFAULT_FROM_EMAIL, [item.recipient]) == 1
        except (OSError, ValueError):
            log.warning("Email %s could not be sent", pk)
            success = False
        if not success:
            Confirmation.objects.filter(pk=pk).update(delivered=False)
        return success


def queue_confirmation(email, subject, message):
    """Save an email and try to send it after the surrounding transaction commits."""
    item = Confirmation.objects.create(recipient=email, subject=subject,
        body=message + "\n\n" + SchoolProfile.load().full_name)
    transaction.on_commit(lambda: deliver(item.pk), robust=True)
    return item


def notify_office(subject):
    office = settings.SCHOOL_OFFICE_EMAIL
    if office and email_configured():
        try:
            send_mail(subject, "Sign in to the school administration dashboard to review the submission.",
                      settings.DEFAULT_FROM_EMAIL, [office])
        except (OSError, ValueError):
            log.warning("School office email could not be sent")
