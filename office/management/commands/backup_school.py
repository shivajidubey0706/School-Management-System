"""Copy the database and uploaded files into one zip archive."""
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

FOLDERS = {"media": "MEDIA_ROOT", "private-media": "PRIVATE_MEDIA_ROOT"}


def require_sqlite():
    if connection.vendor != "sqlite":
        raise CommandError("This command is for the local SQLite database. Back up PostgreSQL with pg_dump or from the hosting dashboard. See DEPLOY-RENDER.md.")


def make_backup(target=None):
    require_sqlite()
    folder = settings.DATA_DIR / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = Path(target) if target else folder / f"school-{timezone.localtime():%Y%m%d-%H%M%S}.zip"
    if target.exists():
        raise CommandError(f"{target} already exists. Choose another name.")
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / "school.sqlite3"
        # SQLite's own backup is consistent even while the website is running.
        with closing(sqlite3.connect(settings.DATABASES["default"]["NAME"])) as source, closing(sqlite3.connect(copy)) as output:
            source.backup(output)
            if output.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise CommandError("The database copy failed its integrity check. No backup was made.")
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(copy, "school.sqlite3")
            for name, setting in FOLDERS.items():
                root = Path(getattr(settings, setting))
                for file in root.rglob("*") if root.exists() else []:
                    if file.is_file():
                        archive.write(file, f"{name}/{file.relative_to(root).as_posix()}")
    return target


class Command(BaseCommand):
    help = "Back up the database and uploads. The archive holds private records, so store it safely."

    def add_arguments(self, parser):
        parser.add_argument("--output", help="Full path of the zip file to create.")
        parser.add_argument("--before-update", action="store_true", help="Back up only when the database has records and is about to be changed by migrate.")

    def handle(self, *args, **options):
        if options["before_update"]:
            executor = MigrationExecutor(connection)
            if not executor.loader.applied_migrations or not executor.migration_plan(executor.loader.graph.leaf_nodes()):
                return
        self.stdout.write(f"Backup saved to {make_backup(options['output'])}")
