"""Starter office roles. Each is created once, then belongs to the school: edits and deletions are kept."""
from django.contrib.auth.models import Group, Permission
from django.db import connections

PRINCIPAL = "Principal"
# Each entry is app: models with full access. "view" lists extra models that can only be read.
ROLES = {
    "Admissions office": {"intake": ["application", "attachment", "enquiry", "teacherapplication", "confirmation"],
                          "records": ["student", "guardian"], "view": ["classroom", "grade"]},
    "Accounts office": {"records": ["feestructure", "fee", "payment"], "view": ["student", "guardian", "gatewayorder", "grade", "classroom"]},
    "Academic office": {"records": ["grade", "classroom", "subject", "teachingassignment", "attendance", "exam", "exampaper", "result", "timetable",
                                    "assignment", "notice", "shareddocument", "document"], "view": ["student", "teacher", "guardian"]},
    "Website editor": {"publicsite": ["article", "galleryphoto", "event", "faq", "testimonial", "schoolprofile", "contactdetails"],
                       "view": ["conversation"]},
    PRINCIPAL: {"records": ["student", "teacher", "guardian", "staffmember", "grade", "classroom", "subject", "teachingassignment", "attendance", "exam", "exampaper",
                            "result", "timetable", "assignment", "notice", "shareddocument", "document", "feestructure", "fee", "payment"],
                "intake": ["application", "attachment", "enquiry", "teacherapplication"],
                "publicsite": ["article", "galleryphoto", "event", "faq", "testimonial", "schoolprofile", "contactdetails"],
                "view": ["gatewayorder", "conversation", "confirmation", "auditlog", "loginevent", "notification"],
                # Deleting these would erase history, so it stays with the full administrator. The principal can block access or change the status.
                "keep": ["student", "teacher", "guardian", "staffmember", "payment", "application", "teacherapplication"]},
}
# The only permissions outside the school apps that a role may hold. All of them are read-only.
OVERSIGHT = ["view_auditlog", "view_loginevent", "view_notification"]


def permissions_for(spec):
    wanted = Permission.objects.none()
    for app, models in spec.items():
        if app == "view":
            wanted |= Permission.objects.filter(codename__in=[f"view_{m}" for m in models], content_type__app_label__in=["records", "intake", "assistant", "office"])
        elif app != "keep":
            wanted |= Permission.objects.filter(content_type__app_label=app, content_type__model__in=models)
    return wanted.exclude(codename__in=[f"delete_{m}" for m in spec.get("keep", [])])


def create_roles(using="default", **kwargs):
    """Runs after every migrate. A role that already exists, or that the school deleted, is left alone."""
    from .models import SeedMarker
    if using != "default" or not {Group._meta.db_table, SeedMarker._meta.db_table} <= set(connections[using].introspection.table_names()):
        return
    done = set(SeedMarker.objects.values_list("name", flat=True))
    for name, spec in ROLES.items():
        marker = f"role: {name}"
        if marker in done:
            continue
        # Earlier versions created the first four roles together under one marker.
        if name == PRINCIPAL or "roles" not in done:
            group, created = Group.objects.get_or_create(name=name)
            if created:
                group.permissions.set(permissions_for(spec))
        SeedMarker.objects.create(name=marker)


def is_principal(user):
    return user.is_staff and user.groups.filter(name=PRINCIPAL).exists()
