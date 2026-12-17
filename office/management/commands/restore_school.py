"""Restore an archive made by backup_school. The current data is backed up first."""
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from .backup_school import FOLDERS, make_backup, require_sqlite


class Command(BaseCommand):
    help = "Replace the database with a backup and put its uploaded files back. Stop the website first."

    def add_arguments(self, parser):
        parser.add_argument("archive")
        parser.add_argument("--yes", action="store_true", help="Confirm that current records will be replaced.")

    def handle(self, *args, **options):
        require_sqlite()
        path = Path(options["archive"])
        if not path.exists():
            raise CommandError(f"{path} was not found.")
        if not options["yes"]:
            raise CommandError("This replaces all current records. Run again with --yes to continue.")
        with tempfile.TemporaryDirectory() as work, zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            if "school.sqlite3" not in names:
                raise CommandError("This is not a school backup.")
            uploads = []
            for name in names:
                parts = PurePosixPath(name).parts
                if name == "school.sqlite3" or name.endswith("/"):
                    continue
                if parts[0] not in FOLDERS or ".." in parts or "\\" in name or ":" in name:
                    raise CommandError("The archive contains an unexpected file. Nothing was restored.")
                uploads.append((name, parts))
            archive.extract("school.sqlite3", work)
            with closing(sqlite3.connect(Path(work) / "school.sqlite3")) as source:
                if source.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise CommandError("The database in this archive is damaged. Nothing was restored.")
                safety = make_backup()
                connection.close()
                with closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as live:
                    source.backup(live)
            for name, parts in uploads:
                target = Path(getattr(settings, FOLDERS[parts[0]])).joinpath(*parts[1:])
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(name))
        self.stdout.write(f"Restored. The previous data was saved to {safety}. Run manage.py migrate before starting the website.")
