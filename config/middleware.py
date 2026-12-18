import logging

from django.conf import settings
from django.db import DatabaseError, connection
from django.http import HttpResponse

log = logging.getLogger(__name__)
POLICY = "; ".join([
    "default-src 'self'", "img-src 'self' data:", "style-src 'self' 'unsafe-inline'",
    "script-src 'self' https://*.razorpay.com", "connect-src 'self' https://*.razorpay.com",
    "frame-src https://*.razorpay.com", "object-src 'none'", "base-uri 'self'", "form-action 'self' https://*.razorpay.com",
    "frame-ancestors 'none'",
])


def health_check(get_response):
    """Answer the hosting platform before host, HTTPS and session handling."""
    def middleware(request):
        if request.path != "/healthz":
            return get_response(request)
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except DatabaseError:
            log.error("Health check: the database cannot be reached")
            return HttpResponse("database unavailable", status=503, content_type="text/plain")
        return HttpResponse("ok", content_type="text/plain")
    return middleware


def security_headers(get_response):
    def middleware(request):
        response = get_response(request)
        response.setdefault("Content-Security-Policy", POLICY)
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if settings.DEMO_DATA == "school" or settings.DEMO_SCHOOL:
            response["X-Robots-Tag"] = "noindex, nofollow"  # a fictional school must not appear in search results
        return response
    return middleware
