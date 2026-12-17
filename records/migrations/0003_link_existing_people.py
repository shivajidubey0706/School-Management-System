from django.conf import settings
from django.db import migrations


def link(apps, schema_editor):
    """Give existing sections a class, and existing teachers and parents a profile."""
    Grade, Classroom = apps.get_model('records', 'Grade'), apps.get_model('records', 'Classroom')
    Student, Teacher, Guardian = (apps.get_model('records', n) for n in ('Student', 'Teacher', 'Guardian'))
    for room in Classroom.objects.all():
        room.grade, _ = Grade.objects.get_or_create(name=room.name)
        room.save(update_fields=['grade'])
        for user in room.teachers.all():
            Teacher.objects.get_or_create(user=user, defaults={
                'employee_code': f'SPS-T{user.pk:04d}', 'is_demo': user.username.startswith('sps.demo.')})
    for student in Student.objects.select_related('user'):
        if student.admission_number.startswith('SPS-DEMO-'):
            student.is_demo = True
            student.save(update_fields=['is_demo'])
        for user in student.guardians.all():
            Guardian.objects.get_or_create(user=user, defaults={'is_demo': user.username.startswith('sps.demo.')})


class Migration(migrations.Migration):
    dependencies = [('records', '0002_school_system'), migrations.swappable_dependency(settings.AUTH_USER_MODEL)]
    operations = [migrations.RunPython(link, migrations.RunPython.noop)]
