from django.apps import AppConfig, apps
from django.db.models.signals import post_migrate


class OfficeConfig(AppConfig):
    name = "office"

    def ready(self):
        from . import alerts, signals  # noqa: F401
        from .roles import create_roles
        # The assistant app is the last one whose permissions a role needs.
        post_migrate.connect(create_roles, sender=apps.get_app_config("assistant"), dispatch_uid="office.roles")
