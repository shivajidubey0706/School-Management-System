"""Private uploads live outside MEDIA_ROOT, so no URL ever serves them directly."""
import io
import zipfile
from pathlib import Path

from urllib.parse import quote

from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.core.files.storage import FileSystemStorage, Storage, storages
from django.utils.deconstruct import deconstructible
from django.http import FileResponse, Http404
from PIL import Image, ImageOps

CONTENT_TYPES = {
    ".pdf": "application/pdf", ".doc": "application/msword", ".jpg": "image/jpeg",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def private_storage():
    return storages["private"]


class PrivateDiskStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=settings.PRIVATE_MEDIA_ROOT, base_url=None)

    def url(self, name):
        raise ValueError("Private files have no public address.")


@deconstructible
class DatabaseStorage(Storage):
    """Keep uploads in the database, for servers whose disk is wiped at every restart."""
    def __init__(self, area="private"):
        self.area = area

    @property
    def rows(self):
        return apps.get_model("office", "StoredFile").objects.filter(area=self.area)

    def _open(self, name, mode="rb"):
        content = self.rows.filter(name=name).values_list("content", flat=True).first()
        if content is None:
            raise FileNotFoundError(name)
        return ContentFile(bytes(content), name=name)

    def _save(self, name, content):
        content.seek(0)
        data = content.read()
        apps.get_model("office", "StoredFile").objects.create(area=self.area, name=name, content=data, size=len(data))
        return name

    def delete(self, name):
        self.rows.filter(name=name).delete()

    def exists(self, name):
        return self.rows.filter(name=name).exists()

    def size(self, name):
        size = self.rows.filter(name=name).values_list("size", flat=True).first()
        if size is None:
            raise FileNotFoundError(name)
        return size

    def url(self, name):
        if self.area != "public":
            raise ValueError("Private files have no public address.")
        return settings.MEDIA_URL + quote(name)


def send_private(field, name):
    """Download an authorised private file. Callers must check permissions first."""
    if not field:
        raise Http404
    try:
        handle = field.open("rb")
    except FileNotFoundError:
        raise Http404
    suffix = Path(field.name).suffix.lower()
    response = FileResponse(handle, as_attachment=True, filename=name + suffix,
                            content_type=CONTENT_TYPES.get(suffix, "application/octet-stream"))
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response


def validate_document(upload, limit_mb=5):
    """Check the real contents, not only the extension, of a PDF or Word upload."""
    if getattr(upload, "_committed", False):  # already stored and checked
        return upload
    suffix = Path(upload.name).suffix.lower()
    if suffix not in {".pdf", ".doc", ".docx"}:
        raise ValidationError("Choose a PDF, DOC or DOCX file.")
    if upload.size > limit_mb * 1024 * 1024:
        raise ValidationError(f"Choose a file smaller than {limit_mb} MB.")
    upload.seek(0)
    head = upload.read(8)
    valid = False
    if suffix == ".pdf":
        valid = head.startswith(b"%PDF-")
    elif suffix == ".doc":
        valid = head == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
    else:
        try:
            upload.seek(0)
            with zipfile.ZipFile(upload) as archive:
                names = archive.namelist()
            valid = "word/document.xml" in names and not any(n.endswith("vbaProject.bin") for n in names)
        except zipfile.BadZipFile:
            valid = False
    upload.seek(0)
    if not valid:
        raise ValidationError("This file is not a readable PDF or Word document.")
    return upload


def clean_image(upload, side=1800, limit_mb=8):
    """Re-encode an image as JPEG. This shrinks it and strips location metadata."""
    if upload.size > limit_mb * 1024 * 1024:
        raise ValidationError(f"Choose an image smaller than {limit_mb} MB.")
    try:
        upload.seek(0)
        with Image.open(upload) as image:
            if image.format not in ("JPEG", "PNG", "WEBP") or image.width * image.height > 40_000_000:
                raise ValueError
            result = ImageOps.exif_transpose(image)
            if result.mode in ("RGBA", "LA", "P"):
                result = result.convert("RGBA")
                flat = Image.new("RGB", result.size, "white")
                flat.paste(result, mask=result.getchannel("A"))
                result = flat
            result = result.convert("RGB")
            result.thumbnail((side, side))
            output = io.BytesIO()
            result.save(output, format="JPEG", quality=82, optimize=True, progressive=True)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError("Choose a valid JPG, PNG or WebP image.")
    return ContentFile(output.getvalue(), name=Path(upload.name).stem[:40] + ".jpg")


def clean_logo(upload, side=512):
    """Re-encode a logo as PNG, keeping its transparent background."""
    try:
        upload.seek(0)
        with Image.open(upload) as image:
            if image.format not in ("JPEG", "PNG", "WEBP") or image.width * image.height > 40_000_000:
                raise ValueError
            result = ImageOps.exif_transpose(image).convert("RGBA")
            result.thumbnail((side, side))
            output = io.BytesIO()
            result.save(output, format="PNG", optimize=True)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError("Choose a valid JPG, PNG or WebP image.")
    return ContentFile(output.getvalue(), name=Path(upload.name).stem[:40] + ".png")
