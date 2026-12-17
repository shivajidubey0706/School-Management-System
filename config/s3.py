"""S3-compatible file storage (Cloudflare R2, Backblaze B2, AWS S3). Imported only when a bucket is configured."""
from urllib.parse import quote

from botocore.config import Config
from django.conf import settings
from storages.backends.s3 import S3Storage


class PublicS3Storage(S3Storage):
    """The bucket stays private. Website images are served by this site under /media/."""
    def __init__(self, **options):
        # Checksums only when required: some S3-compatible services reject the newer defaults.
        options.setdefault("client_config", Config(signature_version="s3v4", connect_timeout=5, read_timeout=30, retries={"max_attempts": 3},
            request_checksum_calculation="when_required", response_checksum_validation="when_required"))
        super().__init__(default_acl=None, file_overwrite=False, **options)

    def url(self, name, *args, **kwargs):
        return settings.MEDIA_URL + quote(name)


class PrivateS3Storage(PublicS3Storage):
    def url(self, name, *args, **kwargs):
        raise ValueError("Private files have no public address.")
