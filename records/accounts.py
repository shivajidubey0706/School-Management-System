"""Email codes, account activation and the security emails that follow sign-in and password changes."""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.signals import user_logged_in
from django.core import signing
from django.db import transaction
from django.db.models import F
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone

from intake.models import Confirmation
from intake.notifications import Status, queue_email, send_secret, site, without_waiting
from publicsite.models import SchoolProfile
from .models import AccountEmail, EmailCode, Guardian

User = get_user_model()
Kind = Confirmation.Kind
CODE_MINUTES, MAX_ATTEMPTS, MAX_SENDS, RESEND_SECONDS = 10, 5, 4, 60
CODES_PER_HOUR = 6  # for one address, across all purposes
DEVICE_COOKIE = "sps_browsers"


# ---- Codes ----

def hash_code(entry, code):
    """Keyed with the server's secret, so a copy of the database is not enough to recover a code."""
    return hmac.new(settings.SECRET_KEY.encode(), f"email-code:{entry.pk}:{entry.email}:{code}".encode(), hashlib.sha256).hexdigest()


TEXTS = {
    EmailCode.Purpose.REGISTER: ("Confirm your email address", "Use this code to finish creating your parent account."),
    EmailCode.Purpose.ACTIVATE: ("Activate your school account", "Use this code to activate your account and choose a password."),
    EmailCode.Purpose.CHANGE: ("Confirm your new email address", "Use this code to confirm this address for your school account."),
}


def start_code(purpose, email, user=None, data=None):
    return EmailCode.objects.create(purpose=purpose, email=email, user=user, data=data or {}, expires=timezone.now() + timedelta(minutes=CODE_MINUTES))


def send_code(entry, name=""):
    """Create a fresh code and send it. Returns (sent, message for the person)."""
    now = timezone.now()
    if entry.last_sent and (now - entry.last_sent).total_seconds() < RESEND_SECONDS:
        return False, f"Please wait {RESEND_SECONDS - int((now - entry.last_sent).total_seconds())} seconds before asking for another code."
    recent = sum(EmailCode.objects.filter(email__iexact=entry.email, created__gt=now - timedelta(hours=1)).values_list("sends", flat=True))
    if entry.sends >= MAX_SENDS or recent >= CODES_PER_HOUR:
        return False, "Too many codes were requested for this address. Please try again in an hour."
    code = f"{secrets.randbelow(10 ** 6):06d}"
    entry.code_hash, entry.attempts, entry.expires = hash_code(entry, code), 0, now + timedelta(minutes=CODE_MINUTES)
    entry.sends, entry.last_sent = entry.sends + 1, now
    entry.save()
    heading, line = TEXTS[entry.purpose]
    item = send_secret(entry.email, f"{heading}: your code", Kind.CODE, heading=heading, name=name, lines=[line], code=code,
                        note=f"The code works for {CODE_MINUTES} minutes and only once. If you did not ask for it, ignore this email.")
    if item.status == Status.ACCEPTED:
        return True, f"We sent a 6-digit code to {entry.email}. It can take a minute to arrive."
    if item.status == Status.LOCAL:
        return True, "Practice mode: the email with your code was saved in the test-emails folder on this PC. Nothing was sent."
    entry.code_hash, entry.last_sent = "", None
    entry.save()
    return False, {Status.HELD: "Email is not set up on this website, so no code was sent.",
                   Status.SKIPPED: "This is a sample address that cannot receive email, so no code was sent."}.get(
                       item.status, "The code could not be sent. Please try again in a minute.")


def check_code(entry, code):
    """Returns an error message, or an empty string when the code is right. A right code works once."""
    if entry.used_at or not entry.code_hash:
        return "This code is not valid. Check the digits, or ask for a new code."
    if entry.expires < timezone.now():
        return "This code has expired. Ask for a new one."
    # Counting first, in one statement, stops parallel requests from getting extra guesses.
    if not EmailCode.objects.filter(pk=entry.pk, used_at=None, attempts__lt=MAX_ATTEMPTS).update(attempts=F("attempts") + 1):
        return "Too many wrong codes. Ask for a new one."
    if not hmac.compare_digest(hash_code(entry, code), entry.code_hash):
        return "This code is not valid. Check the digits, or ask for a new code."
    if not EmailCode.objects.filter(pk=entry.pk, used_at=None).update(used_at=timezone.now(), code_hash="", data={}):
        return "This code was already used."
    return ""


# ---- Accounts ----

def confirm_email(user, email):
    AccountEmail.objects.update_or_create(user=user, defaults={"verified": email, "verified_at": timezone.now()})


@transaction.atomic
def create_parent(data, email, active, verified):
    """Turn a registration into an account. `data['password']` is already hashed."""
    user = User.objects.create(username=data["username"], email=email, first_name=data["first_name"], last_name=data["last_name"],
                               password=data["password"], is_active=active)
    Guardian.objects.create(user=user, phone=data["phone"], consent_at=timezone.now())
    if verified:
        confirm_email(user, email)
    return user


def find_dormant(number, email):
    """An account that the office created and nobody has used yet, matched by its number and recorded email."""
    for path in ("username__iexact", "school_student__admission_number__iexact", "school_teacher__employee_code__iexact"):
        user = User.objects.filter(**{path: number}, email__iexact=email, is_active=True).first()
        if user:
            return None if user.has_usable_password() else user
    return None


def send_reset(user, address, link):
    send_secret(address, "Reset your school portal password", Kind.SECURITY, heading="Reset your password", name=person_name(user),
                lines=["Someone asked to reset the password for your account. Choose a new password with the button below."],
                facts=[["Username", user.get_username()]], button=["Choose a new password", link],
                note="The link works once and expires in 3 days. If you did not ask for this, ignore this email. Your password stays the same.")


def send_invitation(user, link):
    """The office emails a private link, so a new account holder can choose a password."""
    return send_secret(user.email, "Your school portal account", Kind.ACCOUNT, heading="Your school portal account", name=person_name(user),
                       lines=["The school office has prepared an account for you. Choose your own password with the button below."],
                       facts=[["Username", user.get_username()]], button=["Choose a password", link],
                       note="The link works once and expires in 3 days. Do not forward this email, because anyone with the link can open the account.")


class ResetForm(PasswordResetForm):
    """Django's checks and tokens, with the school's email design and delivery log."""

    def send_mail(self, subject_template_name, email_template_name, context, from_email, to_email, html_email_template_name=None):
        without_waiting(send_reset, context["user"], to_email, site(reverse("records:set_password", args=[context["uid"], context["token"]])))


# ---- Emails about the account ----

def person_name(user):
    return user.get_full_name() or user.get_username()


BROWSERS = [("Edg", "Edge"), ("OPR", "Opera"), ("SamsungBrowser", "Samsung Internet"), ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("Safari", "Safari")]
SYSTEMS = [("Android", "Android"), ("iPhone", "iPhone"), ("iPad", "iPad"), ("Windows", "Windows"), ("Mac OS", "Mac"), ("Linux", "Linux")]


def browser_of(request):
    agent = request.META.get("HTTP_USER_AGENT", "") if request else ""
    browser = next((name for mark, name in BROWSERS if mark in agent), "Unknown browser")
    return f"{browser} on {next((name for mark, name in SYSTEMS if mark in agent), 'an unknown device')}"


def now_text():
    return f"{timezone.localtime():%d %B %Y, %I:%M %p} (India time)"


def reset_button():
    return ["Reset your password", site(reverse("records:forgot"))]


def send_welcome(user, role, waiting=""):
    queue_email(user.email, "Your school account is ready", Kind.ACCOUNT, heading="Your account is ready", name=person_name(user),
                lines=["Your email address is confirmed and your account is active.", *([waiting] if waiting else [])],
                facts=[["School", SchoolProfile.load().school_name], ["Username", user.username], ["Account", role]],
                button=["Open the portal", site("/portal/")])


def send_security(user, subject, line, request=None, address=""):
    queue_email(address or user.email, subject, Kind.SECURITY, heading=subject, name=person_name(user), lines=[line],
                facts=[["Time", now_text()], ["Device", browser_of(request)]], button=reset_button(),
                note="If this was not you, reset your password now and tell the school office.")


def known_browsers(request):
    try:
        return [int(pk) for pk in signing.loads(request.COOKIES.get(DEVICE_COOKIE, ""), salt="browsers")]
    except (signing.BadSignature, TypeError, ValueError):
        return []


@receiver(user_logged_in)
def email_sign_in(sender, request, user, **kwargs):
    """One email for each sign-in. From a browser this account has not used before, it is worded as a security alert."""
    from office.signals import role_of
    if not hasattr(request, "COOKIES"):
        return
    known = known_browsers(request)
    request.browser_accounts = [user.pk, *[pk for pk in known if pk != user.pk]][:10]
    fresh = user.pk not in known
    if not user.email or getattr(request, "quiet_sign_in", False) or not (fresh or settings.EMAIL_EVERY_LOGIN):
        return
    subject, heading, line = ("New sign-in to your school account", "New sign-in from a new browser", "Your account was opened from a browser that has not been used with it before.") if fresh else (
        "You signed in to your school account", "Sign-in confirmed", "You signed in successfully.")
    queue_email(user.email, subject, Kind.LOGIN, heading=heading, name=person_name(user), lines=[line], button=reset_button(),
                facts=[["School", SchoolProfile.load().school_name], ["Account role", role_of(user)], ["Username", user.username], ["Time", now_text()], ["Device", browser_of(request)]],
                note="If this was not you, reset your password now and tell the school office.")


def remember_browser(request, response):
    accounts = getattr(request, "browser_accounts", None)
    if accounts:
        response.set_cookie(DEVICE_COOKIE, signing.dumps(accounts, salt="browsers"), max_age=365 * 86400, httponly=True, samesite="Lax", secure=not settings.DEBUG)
    return response


def end_other_sessions(request):
    """Sign this account out everywhere except in the current browser."""
    from django.contrib.sessions.models import Session
    ended = 0
    for session in Session.objects.filter(expire_date__gt=timezone.now()).exclude(session_key=request.session.session_key):
        if session.get_decoded().get("_auth_user_id") == str(request.user.pk):
            session.delete()
            ended += 1
    return ended
