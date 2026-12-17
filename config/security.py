import time
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render


def client_ip(request):
    """The proxy appends the real peer last, so earlier (spoofable) entries are ignored."""
    if settings.BEHIND_PROXY:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[-1].strip()
        if forwarded:
            return forwarded
    return request.META.get("REMOTE_ADDR", "")


def over_limit(name, key, limit, seconds):
    """Count one use. Returns True when the limit for this window is already used up."""
    cache_key = f"limit:{name}:{key}".replace(" ", "_")
    now = time.time()
    count, expires = cache.get(cache_key) or (0, now + seconds)
    if expires <= now:
        count, expires = 0, now + seconds
    # Keep the original expiry. cache.incr would restart the window on the file cache.
    cache.set(cache_key, (count + 1, expires), max(1, int(expires - now)))
    return count + 1 > limit


def limit_posts(name, limit=20, seconds=3600, json=False):
    """Limit form submissions per client address."""
    def decorate(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if request.method == "POST" and over_limit(name, client_ip(request), limit, seconds):
                message = "Too many requests from this connection. Please wait a while and try again."
                if json:
                    return JsonResponse({"error": message}, status=429)
                return render(request, "429.html", {"title": "Please wait", "message": message}, status=429)
            return view(request, *args, **kwargs)
        return wrapped
    return decorate
