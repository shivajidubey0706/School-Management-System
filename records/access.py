"""Record scopes. Every portal view starts from one of these querysets."""
from django.db.models import Q
from django.utils import timezone

from .models import Audience, Classroom, Notice, SharedDocument, Student, Subject


def family(user):
    """The student's own record, or the children linked to a parent."""
    return Student.objects.filter(Q(user=user) | Q(guardians=user)).distinct().select_related('user', 'classroom')


def teaching_rooms(user):
    return Classroom.objects.filter(Q(teachers=user) | Q(teaching__teacher=user)).distinct()


def is_class_teacher(user, room):
    return room.teachers.filter(pk=user.pk).exists()


def allowed_subjects(user, room):
    """Class teachers manage every subject. Subject teachers manage only what is allocated."""
    if is_class_teacher(user, room):
        return Subject.objects.all()
    return Subject.objects.filter(teaching__teacher=user, teaching__classroom=room).distinct()


def audiences(user):
    allowed = [Audience.EVERYONE]
    if hasattr(user, 'school_teacher') or teaching_rooms(user).exists():
        allowed.append(Audience.TEACHERS)
    if family(user).exists() or hasattr(user, 'school_guardian'):
        allowed.append(Audience.FAMILIES)
    return allowed


def notices_for(user, rooms):
    return Notice.objects.filter(Q(classroom__in=rooms) | Q(classroom__isnull=True), audience__in=audiences(user),
                                 published__lte=timezone.now()).select_related('classroom')


def user_rooms(user):
    """Every section this user teaches, studies in, or has a child in."""
    return Classroom.objects.filter(Q(teachers=user) | Q(teaching__teacher=user) | Q(students__user=user)
                                    | Q(students__guardians=user)).distinct()


def documents_for(user):
    return SharedDocument.objects.filter(audience__in=audiences(user))
