"""Absence and homework notifications. They follow the record, so it does not matter which screen saved it."""
from datetime import timedelta

from django.db.models.signals import post_delete, post_save, pre_save
from django.dispatch import receiver
from django.utils import timezone

from records.models import Assignment, Attendance, Student
from .models import Notification
from .notify import notify_parents, notify_section
from .signals import audit_paused

ABSENCE_WINDOW = timedelta(days=7)  # older registers are history being typed in, not news


def quiet(raw=False):
    return raw or audit_paused.get()


@receiver(pre_save, sender=Attendance)
@receiver(pre_save, sender=Assignment)
def remember_old(sender, instance, raw=False, **kwargs):
    instance._before = None if quiet(raw) or not instance.pk else sender.objects.filter(pk=instance.pk).first()


def directly_deleted(sender, origin):
    """False when the row goes because its student, section or subject is being deleted."""
    return getattr(origin, "model", type(origin)) is sender


# ---- Absence ----

def absence_key(student_id, day):
    return f"absence:{student_id}:{day}"


def withdraw_absence(student_id, day, text):
    """Correct an absence, but only if the parents were told about it."""
    key = absence_key(student_id, day)
    student = Student.objects.filter(pk=student_id).first()
    if student and Notification.objects.filter(subject_key=key).exists():
        notify_parents(student, f"Attendance corrected for {student}", f"{day:%d %b %Y}: {text}", key=key)


@receiver(post_save, sender=Attendance)
def attendance_saved(sender, instance, raw=False, **kwargs):
    if quiet(raw):
        return
    instance.date = Attendance._meta.get_field("date").to_python(instance.date)
    old, absent = instance._before, instance.status == Attendance.Status.ABSENT
    if old and (old.student_id, old.date, old.status) == (instance.student_id, instance.date, instance.status):
        return
    if old and old.status == Attendance.Status.ABSENT:
        same_day = (old.student_id, old.date) == (instance.student_id, instance.date)
        withdraw_absence(old.student_id, old.date, f"now marked {instance.get_status_display().lower()}." if same_day else "no longer marked absent.")
    if absent and instance.student.status == Student.Status.ACTIVE and timezone.localdate() - instance.date <= ABSENCE_WINDOW:
        notify_parents(instance.student, f"{instance.student} was marked absent", f"{instance.date:%A, %d %b %Y}. Contact the school office if this is not right.",
                       key=absence_key(instance.student_id, instance.date))


@receiver(post_delete, sender=Attendance)
def attendance_deleted(sender, instance, origin=None, **kwargs):
    if not quiet() and instance.status == Attendance.Status.ABSENT and directly_deleted(sender, origin):
        withdraw_absence(instance.student_id, instance.date, "the absence was removed.")


# ---- Homework ----

def homework_line(item):
    return f"{item.subject}: {item.title}. Due {item.due_date:%d %b %Y}."


@receiver(post_save, sender=Assignment)
def homework_saved(sender, instance, raw=False, **kwargs):
    if quiet(raw):
        return
    instance.due_date = Assignment._meta.get_field("due_date").to_python(instance.due_date)
    old, today, key = instance._before, timezone.localdate(), f"homework:{instance.pk}"
    kind = instance.get_kind_display().lower()
    if old and old.classroom_id != instance.classroom_id:
        if old.due_date >= today:
            notify_section(old.classroom, f"{old.get_kind_display()} withdrawn", homework_line(old), key=key)
        old = None
    if instance.due_date < today and (old is None or old.due_date < today):
        return  # a record of past work
    if old is None:
        notify_section(instance.classroom, f"New {kind}", homework_line(instance), key=key)
        return
    changes = [label for label, changed in (
        ("due date", old.due_date != instance.due_date), ("title", old.title != instance.title), ("subject", old.subject_id != instance.subject_id),
        ("instructions", old.instructions != instance.instructions), ("file", old.attachment.name != instance.attachment.name)) if changed]
    if changes:
        notify_section(instance.classroom, f"{instance.get_kind_display()} updated", f"{homework_line(instance)} Changed: {', '.join(changes)}.", key=key)


@receiver(post_delete, sender=Assignment)
def homework_deleted(sender, instance, origin=None, **kwargs):
    if not quiet() and instance.due_date >= timezone.localdate() and directly_deleted(sender, origin):
        notify_section(instance.classroom, f"{instance.get_kind_display()} withdrawn", homework_line(instance), key=f"homework:{instance.pk}")
