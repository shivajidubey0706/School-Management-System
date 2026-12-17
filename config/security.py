import ipaddress
import time
from functools import wraps

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render


# Render's public traffic arrives through Cloudflare. Source: https://www.cloudflare.com/ips/
CLOUDFLARE = [ipaddress.ip_network(block) for block in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18", "108.162.192.0/18",
    "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17", "162.158.0.0/15", "104.16.0.0/13",
    "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22", "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32",
    "2405:b500::/32", "2405:8100::/32", "2a06:98c0::/29", "2c0f:f248::/32")]


def behind_cloudflare(request):
    """Walk back from our own proxy. Each proxy appends its peer, so a forged entry is always further left."""
    last = request.META.get("REMOTE_ADDR", "")
    for entry in reversed(request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")):
        try:
            address = ipaddress.ip_address(entry.strip())
        except ValueError:
            break
        last = str(address)
        if not (address.is_private or any(address in block for block in CLOUDFLARE)):
            break
    return last


def client_ip(request):
    """The proxy appends the real peer last, so earlier (spoofable) entries are ignored."""
    if settings.ON_RENDER:
        return behind_cloudflare(request)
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
