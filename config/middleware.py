POLICY = "; ".join([
    "default-src 'self'", "img-src 'self' data:", "style-src 'self' 'unsafe-inline'",
    "script-src 'self' https://*.razorpay.com", "connect-src 'self' https://*.razorpay.com",
    "frame-src https://*.razorpay.com", "object-src 'none'", "base-uri 'self'", "form-action 'self' https://*.razorpay.com",
    "frame-ancestors 'none'",
])


def security_headers(get_response):
    def middleware(request):
        response = get_response(request)
        response.setdefault("Content-Security-Policy", POLICY)
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        return response
    return middleware
