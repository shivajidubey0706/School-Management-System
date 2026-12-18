import hashlib
import hmac
import logging
import secrets
from contextvars import ContextVar
from urllib.parse import urlsplit

from django.conf import settings
from django.core.cache import cache
from django.db import DatabaseError
from django.utils import timezone

from records.accounts import remember_browser
from .models import PageView, UserActivity

log = logging.getLogger(__name__)
current_actor = ContextVar("current_actor", default=None)
VISITOR_COOKIE = "sps_visitor"
BOTS = ("bot", "crawl", "spider", "slurp", "preview", "python", "curl", "wget", "headlesschrome", "monitor")


def actor(get_response):
    """Expose the signed-in user to the audit log."""
    def middleware(request):
        token = current_actor.set(request)
        try:
            return remember_browser(request, get_response(request))
        finally:
            current_actor.reset(token)
    return middleware


def acting_user():
    request = current_actor.get()
    user = getattr(request, "user", None)
    return user if user is not None and user.is_authenticated else None


def device_type(agent):
    agent = agent.lower()
    if "ipad" in agent or "tablet" in agent or ("android" in agent and "mobile" not in agent):
        return "Tablet"
    return "Mobile" if "mobi" in agent else "Desktop"


def analytics(get_response):
    """Count anonymous public page views separately from signed-in users."""
    def middleware(request):
        response = get_response(request)
        try:
            record(request, response)
        except DatabaseError:
            log.exception("Analytics could not be saved")
        return response
    return middleware


def record(request, response):
    today = timezone.localdate()
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        if cache.add(f"active:{user.pk}:{today}", 1, 86400):
            UserActivity.objects.get_or_create(user=user, date=today)
        return
    match = request.resolver_match
    if (request.method != "GET" or response.status_code != 200 or not match
            or match.namespace not in ("publicsite", "intake")
            or not response.get("Content-Type", "").startswith("text/html")):
        return
    agent = request.META.get("HTTP_USER_AGENT", "")
    if not agent or any(word in agent.lower() for word in BOTS):
        return
    visitor = ""
    # Browsers that ask not to be tracked are counted as a page view only.
    if request.META.get("HTTP_DNT") != "1" and request.META.get("HTTP_SEC_GPC") != "1":
        token = request.COOKIES.get(VISITOR_COOKIE, "")
        if not 20 <= len(token) <= 60:
            token = secrets.token_urlsafe(24)
            response.set_cookie(VISITOR_COOKIE, token, max_age=180 * 86400, httponly=True, samesite="Lax",
                                secure=not settings.DEBUG)
        visitor = hmac.new(settings.SECRET_KEY.encode(), token.encode(), hashlib.sha256).hexdigest()[:32]
    referrer = urlsplit(request.META.get("HTTP_REFERER", "")).hostname or ""
    if referrer == request.get_host().split(":")[0]:
        referrer = ""
    PageView.objects.create(path=request.path[:200], date=today, visitor=visitor, device=device_type(agent),
                            referrer=referrer[:120])
