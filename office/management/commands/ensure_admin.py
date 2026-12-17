"""Create the first administrator from environment variables. An existing account is never changed."""
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Create an administrator from DJANGO_SUPERUSER_USERNAME, _EMAIL and _PASSWORD when the site has none."

    def handle(self, *args, **options):
        User = get_user_model()
        if User.objects.filter(is_superuser=True, is_active=True).exists():
            self.stdout.write("An administrator already exists. Nothing was changed.")
            return
        username, password = os.environ.get("DJANGO_SUPERUSER_USERNAME", "").strip(), os.environ.get("DJANGO_SUPERUSER_PASSWORD", "")
        if not username or not password:
            self.stdout.write("No administrator yet. Set DJANGO_SUPERUSER_USERNAME and DJANGO_SUPERUSER_PASSWORD, then deploy again.")
            return
        if User.objects.filter(username=username).exists():
            raise CommandError("That username belongs to another account. Choose a different DJANGO_SUPERUSER_USERNAME.")
        email = os.environ.get("DJANGO_SUPERUSER_EMAIL", "").strip()
        try:
            validate_password(password, User(username=username, email=email))
        except ValidationError as error:
            raise CommandError("DJANGO_SUPERUSER_PASSWORD is too weak. " + " ".join(error.messages))
        User.objects.create_superuser(username, email, password)
        self.stdout.write("Administrator created. Delete DJANGO_SUPERUSER_PASSWORD from the environment now.")
