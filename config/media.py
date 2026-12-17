"""Serve published website images and documents when they are not on the local disk."""
import mimetypes
from pathlib import Path

from django.core.files.storage import default_storage
from django.http import FileResponse, Http404
from django.views.decorators.http import require_safe

INLINE = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}


@require_safe
def public_media(request, name):
    suffix = Path(name).suffix.lower()
    if suffix not in INLINE:
        raise Http404
    try:
        handle = default_storage.open(name, "rb")
    except FileNotFoundError:
        raise Http404
    response = FileResponse(handle, content_type=mimetypes.guess_type("x" + suffix)[0] or "application/octet-stream")
    response["Cache-Control"] = "public, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response
