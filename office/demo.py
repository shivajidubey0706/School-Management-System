"""Keeps a list of the records that the demo school created, so a reset removes those and nothing else."""
from django.apps import apps
from django.core.cache import cache

from .models import DemoRecord, SeedMarker

MARKER = "demo-school"
# Children come before the records they depend on. Attendance, papers, events and similar rows go together with their parent.
TRACKED = ["records.Payment", "records.Fee", "records.Result", "records.Document", "records.Exam", "records.FeeStructure", "intake.Application", "intake.TeacherApplication", "intake.Enquiry",
           "records.Student", "records.Teacher", "records.Guardian", "records.StaffMember", "records.Classroom", "records.Grade", "records.Subject", "records.Notice", "records.SharedDocument",
           "publicsite.Article", "publicsite.Event", "publicsite.Testimonial", "publicsite.FAQ", "office.SeedMarker", "auth.User"]


def snapshot():
    return {label: set(apps.get_model(label)._base_manager.values_list("pk", flat=True)) for label in TRACKED}


def remember(before):
    """Store every tracked record that did not exist before. Returns how many there are."""
    rows = [DemoRecord(model=label, object_id=pk) for label, old in before.items() for pk in apps.get_model(label)._base_manager.values_list("pk", flat=True) if pk not in old]
    DemoRecord.objects.bulk_create(rows, batch_size=2000)
    return len(rows)


def tracked(label):
    return apps.get_model(label)._base_manager.filter(pk__in=DemoRecord.objects.filter(model=label).values("object_id"))


def is_demo_school():
    """True while the demo school exists. Pages then carry a clear label."""
    found = cache.get("demo-school")
    if found is None:
        found = SeedMarker.objects.filter(name=MARKER).exists()
        cache.set("demo-school", found, 30)
    return found
