"""Email providers that are reached over HTTPS.

Render's free plan blocks the SMTP ports, so the web APIs are the way to send from there.
Each backend leaves the provider's own message number on the message as `provider_id`.
"""
import json
import urllib.error
import urllib.request
from email.utils import parseaddr

from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend


class MailError(OSError):
    """A send that the provider did not accept. `permanent` means that trying again cannot help."""

    def __init__(self, text, permanent=False):
        super().__init__(text)
        self.permanent = permanent


def html_of(message):
    return next((part[0] for part in getattr(message, "alternatives", []) if part[1] == "text/html"), "")


class ApiBackend(BaseEmailBackend):
    name = url = ""

    def headers(self, message):
        raise NotImplementedError

    def payload(self, message):
        raise NotImplementedError

    def send_messages(self, messages):
        count = 0
        for message in messages or []:
            try:
                message.provider_id = self.post(message)
                count += 1
            except MailError:
                if not self.fail_silently:
                    raise
        return count

    def post(self, message):
        request = urllib.request.Request(self.url, method="POST", data=json.dumps(self.payload(message)).encode(), headers={
            "Content-Type": "application/json", "Accept": "application/json", "User-Agent": "school-portal/1.0", **self.headers(message)})
        try:
            with urllib.request.urlopen(request, timeout=settings.EMAIL_TIMEOUT) as response:
                answer = json.load(response)
        except urllib.error.HTTPError as error:
            raise MailError(f"{self.name} refused the email ({error.code}): {self.reason(error)}", permanent=error.code not in (408, 409, 425, 429) and error.code < 500) from None
        except (OSError, ValueError) as error:
            raise MailError(f"{self.name} could not be reached ({type(error).__name__}).") from None
        number = answer.get(self.id_field) if isinstance(answer, dict) else None
        if not number:
            raise MailError(f"{self.name} replied without a message number, so the email is not counted as accepted.", permanent=True)
        return str(number)

    @staticmethod
    def reason(error):
        try:
            return str(json.loads(error.read(4000)).get("message", ""))[:250] or "no reason given"
        except (OSError, ValueError, AttributeError):
            return "no reason given"


class ResendBackend(ApiBackend):
    name, url, id_field = "Resend", "https://api.resend.com/emails", "id"

    def headers(self, message):
        headers = {"Authorization": f"Bearer {settings.RESEND_API_KEY}"}
        key = getattr(message, "send_key", "")
        return {**headers, "Idempotency-Key": key} if key else headers

    def payload(self, message):
        body = {"from": message.from_email, "to": list(message.to), "subject": message.subject, "text": message.body}
        if html_of(message):
            body["html"] = html_of(message)
        if message.reply_to:
            body["reply_to"] = list(message.reply_to)
        return body


class BrevoBackend(ApiBackend):
    name, url, id_field = "Brevo", "https://api.brevo.com/v3/smtp/email", "messageId"

    def headers(self, message):
        return {"api-key": settings.BREVO_API_KEY}

    def payload(self, message):
        name, address = parseaddr(message.from_email)
        body = {"sender": {"email": address, **({"name": name} if name else {})}, "to": [{"email": to} for to in message.to], "subject": message.subject,
                "textContent": message.body}
        if html_of(message):
            body["htmlContent"] = html_of(message)
        if message.reply_to:
            body["replyTo"] = {"email": parseaddr(message.reply_to[0])[1]}
        return body
