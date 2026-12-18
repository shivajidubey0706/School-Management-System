"""Outgoing email: queue, delivery log and sending.

Every email gets a row in Confirmation. A row is "accepted" only after the provider said so.
Accepted does not prove that the email reached the inbox, only that the provider took it over.
Codes and private links go through `send_secret`, which never stores their content.
"""
import logging
import threading
import time
from datetime import timedelta
from email.utils import formataddr, parseaddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import close_old_connections, connection, transaction
from django.db.models import F, Q
from django.template.loader import render_to_string
from django.utils import timezone

from publicsite.models import SchoolProfile
from .models import Confirmation

log = logging.getLogger(__name__)
Status, Kind = Confirmation.Status, Confirmation.Kind
UNSENT_BACKENDS = ("dummy.EmailBackend", "console.EmailBackend")
LOCAL_BACKEND = "filebased.EmailBackend"
RESERVED = ("test", "example", "invalid", "localhost", "example.com", "example.org", "example.net")
DEMO_LOGIN_DOMAIN = "login.example.test"  # addresses of the demo sign-in accounts
RETRY_AFTER = [timedelta(minutes=1), timedelta(minutes=5)]  # then the email is marked as failed
WITHHELD = "This email held a private code or link, so its content is not kept."


def email_local():
    """Practice mode: emails are written to files on this PC and reach nobody."""
    return settings.EMAIL_BACKEND.endswith(LOCAL_BACKEND)


def email_usable():
    """True when a code can be handed to the mail backend, including practice mode."""
    return not settings.EMAIL_BACKEND.endswith(UNSENT_BACKENDS)


def email_configured():
    """True only when emails really leave this server."""
    return email_usable() and not email_local()


def email_state():
    return "ready" if email_configured() else "local" if email_local() else "off"


def reserved(address):
    domain = address.rpartition("@")[2].lower()
    return any(domain == name or domain.endswith("." + name) for name in RESERVED)


def redirected(address):
    """The real inbox that receives email for a demo sign-in account, if one is set."""
    return settings.DEMO_EMAIL_TO if address.lower().endswith("@" + DEMO_LOGIN_DOMAIN) else ""


def first_status(address):
    if not email_usable():
        return Status.HELD
    if settings.EMAIL_SKIP_RESERVED and not email_local() and reserved(address) and not redirected(address):
        return Status.SKIPPED
    return Status.WAITING


# ---- Content ----

def site(path=""):
    return settings.SITE_URL + path


def text_of(content, body=""):
    """The plain text version, which is also what the office sees in the log."""
    school = SchoolProfile.load()
    parts = [f"Dear {content['name']},"] if content.get("name") else []
    parts += content.get("lines") or ([body] if body else [])
    if content.get("code"):
        parts.append(f"Your code: {content['code']}")
    if content.get("facts"):
        parts.append("\n".join(f"{label}: {value}" for label, value in content["facts"]))
    if content.get("button"):
        parts.append(f"{content['button'][0]}: {content['button'][1]}")
    if content.get("note"):
        parts.append(content["note"])
    return "\n\n".join(str(p) for p in parts) + f"\n\n{school.full_name}"


def build(recipient, subject, content, body=""):
    school = SchoolProfile.load()
    target = redirected(recipient)
    shown = {**content, "lines": content.get("lines") or (body.removesuffix(school.full_name).strip().split("\n\n"))}
    if target:
        subject, shown["demo_for"] = f"[Demo] {subject}", recipient
    name, address = parseaddr(settings.DEFAULT_FROM_EMAIL)
    message = EmailMultiAlternatives(subject, body, formataddr((name or school.school_name, address)), [target or recipient],
                                     reply_to=[settings.EMAIL_REPLY_TO] if settings.EMAIL_REPLY_TO else None)
    message.attach_alternative(render_to_string("email/message.html", {"school": school, "mail": shown, "subject": subject, "site": settings.SITE_URL}), "text/html")
    return message


# ---- Sending ----

def submit(item, message):
    """Hand one email to the provider and write the outcome to its row."""
    message.send_key = f"school-{item.pk}-{int(item.created.timestamp())}"
    permanent, problem = False, ""
    try:
        if message.send() != 1:
            problem = "The provider did not accept the email."
    except (OSError, ValueError) as error:  # SMTP, network and provider errors are all OSError
        permanent, problem = getattr(error, "permanent", False) or isinstance(error, ValueError), str(error)[:300] or type(error).__name__
    if not problem:
        item.status = Status.LOCAL if email_local() else Status.ACCEPTED
        item.delivered, item.error, item.next_try = item.status == Status.ACCEPTED, "", None
        item.provider = settings.EMAIL_PROVIDER or settings.EMAIL_BACKEND.rsplit(".", 2)[-2][:20]
        item.provider_id = str(getattr(message, "provider_id", ""))[:200]
        item.sent_at = timezone.now() if item.delivered else None
    else:
        again = not (permanent or item.secret) and item.attempts <= len(RETRY_AFTER)
        item.status, item.error = (Status.WAITING if again else Status.FAILED), problem
        item.next_try = timezone.now() + RETRY_AFTER[item.attempts - 1] if again else None
        log.warning("Email %s could not be sent: %s", item.pk, problem)
    item.save()
    return item.status in (Status.ACCEPTED, Status.LOCAL)


def claim(rows):
    """Take an email for sending, so that no other process can send it too."""
    return rows.update(status=Status.SENDING, attempts=F("attempts") + 1, next_try=timezone.now() + timedelta(minutes=10))


def deliver(pk):
    """Send one logged email now. Returns True only when the provider accepts it."""
    if not email_usable() or not claim(Confirmation.objects.filter(pk=pk, delivered=False, secret=False).exclude(status=Status.SENDING)):
        return False
    item = Confirmation.objects.get(pk=pk)
    submit(item, build(item.recipient, item.subject, item.content, item.body))
    return item.delivered


def due():
    return Confirmation.objects.filter(status=Status.WAITING).filter(Q(next_try=None) | Q(next_try__lte=timezone.now()))


def drain():
    """Send everything that is due. Returns the number of accepted emails."""
    Confirmation.objects.filter(status=Status.SENDING, next_try__lt=timezone.now()).update(
        status=Status.FAILED, next_try=None, error="Sending was interrupted. It may have been sent, so check before trying again.")
    count = 0
    while email_usable():
        pk = due().order_by("pk").values_list("pk", flat=True).first()
        if pk is None:
            break
        if claim(due().filter(pk=pk)):
            item = Confirmation.objects.get(pk=pk)
            count += submit(item, build(item.recipient, item.subject, item.content, item.body))
    return count


worker = threading.Lock()


def work():
    """Background sender. It waits for short retries, then stops until the next email wakes it."""
    healthy = False
    try:
        while True:
            drain()
            soon = Confirmation.objects.filter(status=Status.WAITING, next_try__lte=timezone.now() + timedelta(minutes=6)).order_by("next_try").first()
            if not soon:
                healthy = True
                break
            connection.close()
            time.sleep(max(1, (soon.next_try - timezone.now()).total_seconds()))
            close_old_connections()
    except Exception:
        log.exception("The email sender stopped")
    finally:
        worker.release()
        connection.close()
    if healthy and due().exists():  # something arrived while this thread was finishing
        wake()
    connection.close()


def wake():
    if not settings.EMAIL_IN_BACKGROUND:
        drain()
    elif worker.acquire(blocking=False):
        threading.Thread(target=work, name="email-sender", daemon=True).start()


def without_waiting(task, *args):
    """Run in a thread, so the time a page takes does not reveal whether an account exists."""
    if not settings.EMAIL_IN_BACKGROUND:
        return task(*args)

    def run():
        try:
            task(*args)
        except Exception:
            log.exception("A background email task failed")
        finally:
            connection.close()
    threading.Thread(target=run, daemon=True).start()


# ---- What the rest of the site calls ----

def queue_many(rows, kind, key=""):
    """`rows` holds (address, subject, content). They are sent after the surrounding transaction commits."""
    items = [Confirmation(recipient=address, subject=" ".join(subject.split())[:150], body=text_of(content), content=content, kind=kind, subject_key=key[:60],
                          status=first_status(address)) for address, subject, content in rows if address]
    Confirmation.objects.bulk_create(items, batch_size=500)
    if any(item.status == Status.WAITING for item in items):
        transaction.on_commit(wake, robust=True)
    return items


def queue_email(address, subject, kind, key="", **content):
    return next(iter(queue_many([(address, subject, content)], kind, key)), None)


def queue_confirmation(address, subject, message):
    """Receipts and status updates for people who used a public form."""
    return queue_email(address, subject, Kind.APPLICATION, lines=message.split("\n\n"))


def send_secret(address, subject, kind, **content):
    """Send a code or private link at once. The caller learns the outcome, and the log never sees the content."""
    item = Confirmation.objects.create(recipient=address, subject=subject[:150], body=WITHHELD, kind=kind, secret=True, status=first_status(address))
    if item.status == Status.WAITING:
        claim(Confirmation.objects.filter(pk=item.pk))
        item.refresh_from_db()
        submit(item, build(address, subject, content, text_of(content)))
    return item


def notify_office(subject):
    if settings.SCHOOL_OFFICE_EMAIL and email_usable():
        queue_email(settings.SCHOOL_OFFICE_EMAIL, subject, Kind.APPLICATION, lines=["Sign in to the school administration dashboard to review the submission."], button=["Open the school office", site("/office/")])
