"""Audit trail and sign-in analytics."""
from contextvars import ContextVar

from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_logged_in, user_login_failed
from django.db.models import BinaryField
from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver

from .middleware import acting_user
from .models import AuditLog, LoginEvent
from .roles import is_principal

audit_paused = ContextVar("audit_paused", default=False)  # set while demo data is inserted in bulk
AUDITED_APPS = {"records", "intake", "publicsite"}
SKIP_MODELS = {"confirmation", "applicationevent", "gatewayorder"}
SKIP_FIELDS = {"last_login", "updated", "created"}


def audited(sender):
    meta = sender._meta
    if audit_paused.get() or sender.__module__ == "__fake__":  # __fake__ models are used inside migrations
        return False
    if meta.app_label == "auth":
        return meta.model_name in ("user", "group")
    return meta.app_label in AUDITED_APPS and meta.model_name not in SKIP_MODELS


def write(action, instance, label=None, fields=""):
    AuditLog.objects.create(actor=acting_user(), action=action, model=str(instance._meta.verbose_name).capitalize()[:60],
                            object_id=str(instance.pk), label=(label or str(instance))[:200], fields=fields[:500])


def role_of(user):
    if user.is_superuser:
        return "Administrator"
    if is_principal(user):
        return "Principal"
    if user.is_staff:
        return "Office staff"
    if hasattr(user, "school_teacher"):
        return "Teacher"
    if hasattr(user, "school_student"):
        return "Student"
    if hasattr(user, "school_guardian"):
        return "Parent"
    return "Registered"


@receiver(pre_save)
def remember_changes(sender, instance, raw=False, **kwargs):
    if raw or not audited(sender) or not instance.pk:
        return
    names = [f.name for f in sender._meta.concrete_fields if not isinstance(f, BinaryField) and f.name not in SKIP_FIELDS]
    old = sender._base_manager.filter(pk=instance.pk).only(*names).first()
    if old:
        instance._audit_changes = [n for n in names if old.serializable_value(n) != instance.serializable_value(n)]


@receiver(post_save)
def log_save(sender, instance, created, raw=False, **kwargs):
    if raw or not audited(sender):
        return
    if created:
        write("create", instance)
        return
    changes = instance.__dict__.pop("_audit_changes", None)
    if changes:
        write("update", instance, fields=", ".join(changes))


@receiver(post_delete)
def log_delete(sender, instance, **kwargs):
    if audited(sender):
        write("delete", instance)


@receiver(user_logged_in)
def log_login(sender, request, user, **kwargs):
    LoginEvent.objects.create(user=user, role=role_of(user), success=True)


@receiver(user_login_failed)
def log_failure(sender, credentials, **kwargs):
    user = get_user_model().objects.filter(username=credentials.get("username") or "").first()
    LoginEvent.objects.create(user=user, role=role_of(user) if user else "", success=False)
