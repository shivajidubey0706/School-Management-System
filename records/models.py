import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Case, DecimalField, F, OuterRef, Q, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from config.storage import private_storage, validate_document

USER = settings.AUTH_USER_MODEL
MONEY = DecimalField(max_digits=10, decimal_places=2)
WEEKDAYS = list(enumerate(['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']))


class Gender(models.TextChoices):
    FEMALE = 'F', 'Female'
    MALE = 'M', 'Male'
    OTHER = 'O', 'Other'


class Grade(models.Model):
    """A class level such as Class 8. A Classroom is one section of a Grade."""
    name = models.CharField(max_length=80, unique=True)
    order = models.PositiveSmallIntegerField(default=0, help_text='Lower numbers are listed first.')
    description = models.TextField(blank=True, help_text='Curriculum summary shown on the website.')
    show_on_website = models.BooleanField(default=False)

    class Meta:
        ordering = ['order', 'name']
        verbose_name = 'class'
        verbose_name_plural = 'classes'

    def __str__(self):
        return self.name


class Classroom(models.Model):
    grade = models.ForeignKey(Grade, on_delete=models.PROTECT, related_name='sections', null=True, verbose_name='class')
    name = models.CharField(max_length=80, editable=False)  # mirrors grade.name; kept for existing records
    section = models.CharField(max_length=25)
    capacity = models.PositiveSmallIntegerField(default=40)
    teachers = models.ManyToManyField(USER, blank=True, related_name='assigned_classrooms', verbose_name='class teachers',
        help_text='Class teachers take attendance and manage every subject in this section.')

    class Meta:
        ordering = ['name', 'section']
        unique_together = ('name', 'section')
        verbose_name = 'section'

    def save(self, *args, **kwargs):
        if self.grade_id:
            self.name = self.grade.name
        else:
            self.grade, _ = Grade.objects.get_or_create(name=self.name)
        super().save(*args, **kwargs)

    def clean(self):
        if self.grade_id and Classroom.objects.filter(name=self.grade.name, section=self.section).exclude(pk=self.pk).exists():
            raise ValidationError({'section': 'This class already has a section with that name.'})

    def __str__(self):
        return f'{self.name} · {self.section}'


class Subject(models.Model):
    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=20, blank=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Student(models.Model):
    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        LEFT = 'left', 'Left school'
        ALUMNI = 'alumni', 'Completed'

    user = models.OneToOneField(USER, on_delete=models.PROTECT, related_name='school_student')
    guardians = models.ManyToManyField(USER, related_name='school_children', blank=True, verbose_name='linked parents')
    classroom = models.ForeignKey(Classroom, on_delete=models.PROTECT, related_name='students', verbose_name='section')
    admission_number = models.CharField(max_length=40, unique=True)
    roll_number = models.PositiveSmallIntegerField(blank=True, null=True)
    birth_date = models.DateField(blank=True, null=True)
    gender = models.CharField(max_length=1, choices=Gender.choices, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    address = models.CharField(max_length=500, blank=True)
    blood_group = models.CharField(max_length=5, blank=True)
    admitted_on = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    is_demo = models.BooleanField(default=False, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['classroom', 'roll_number', 'admission_number']

    def __str__(self):
        return self.user.get_full_name() or self.user.get_username()


class AccountEmail(models.Model):
    """What an account holder has confirmed and chosen about email."""
    user = models.OneToOneField(USER, on_delete=models.CASCADE, related_name='email_choices')
    verified = models.EmailField('confirmed address', blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    school_updates = models.BooleanField('Email me about attendance, homework, results and fees', default=True)

    def __str__(self):
        return f'{self.user}'


class EmailCode(models.Model):
    """A one-time code sent by email. Only a keyed hash of the code is stored."""
    class Purpose(models.TextChoices):
        REGISTER = 'register', 'Registration'
        ACTIVATE = 'activate', 'Account activation'
        CHANGE = 'change', 'Change of email'

    purpose = models.CharField(max_length=10, choices=Purpose.choices)
    user = models.ForeignKey(USER, on_delete=models.CASCADE, null=True, related_name='+')
    email = models.EmailField()
    code_hash = models.CharField(max_length=64, blank=True)
    data = models.JSONField(default=dict)  # a registration waits here until the address is confirmed. The password is already hashed.
    expires = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    sends = models.PositiveSmallIntegerField(default=0)
    last_sent = models.DateTimeField(null=True, blank=True)
    used_at = models.DateTimeField(null=True, blank=True)
    created = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.get_purpose_display()} · {self.created:%d %b %Y}'


class Teacher(models.Model):
    user = models.OneToOneField(USER, on_delete=models.PROTECT, related_name='school_teacher')
    employee_code = models.CharField(max_length=40, unique=True)
    phone = models.CharField(max_length=30, blank=True)
    qualification = models.CharField(max_length=180, blank=True)
    specialization = models.CharField(max_length=180, blank=True)
    experience_years = models.PositiveSmallIntegerField(default=0)
    address = models.CharField(max_length=500, blank=True)
    joined_on = models.DateField(default=timezone.localdate)
    is_demo = models.BooleanField(default=False, editable=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['employee_code']

    def __str__(self):
        return self.user.get_full_name() or self.user.get_username()


class Guardian(models.Model):
    user = models.OneToOneField(USER, on_delete=models.PROTECT, related_name='school_guardian')
    phone = models.CharField(max_length=30, blank=True)
    occupation = models.CharField(max_length=120, blank=True)
    address = models.CharField(max_length=500, blank=True)
    consent_at = models.DateTimeField('privacy consent given', null=True, blank=True, editable=False)
    is_demo = models.BooleanField(default=False, editable=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['user__first_name', 'pk']
        verbose_name = 'parent'

    def __str__(self):
        return self.user.get_full_name() or self.user.get_username()


class StaffMember(models.Model):
    """Non-teaching staff. Login accounts and permissions are managed separately."""
    name = models.CharField(max_length=120)
    employee_code = models.CharField(max_length=40, unique=True)
    designation = models.CharField(max_length=120)
    department = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    joined_on = models.DateField(default=timezone.localdate)
    active = models.BooleanField(default=True)
    is_demo = models.BooleanField(default=False, editable=False)
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class TeachingAssignment(models.Model):
    """Lets a subject teacher manage one subject in one section."""
    teacher = models.ForeignKey(USER, on_delete=models.CASCADE, related_name='teaching')
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name='teaching', verbose_name='section')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name='teaching')

    class Meta:
        ordering = ['classroom', 'subject']
        unique_together = ('teacher', 'classroom', 'subject')
        verbose_name = 'subject allocation'

    def __str__(self):
        return f'{self.teacher.get_full_name() or self.teacher} · {self.subject} · {self.classroom}'


class Attendance(models.Model):
    class Status(models.TextChoices):
        PRESENT = 'P', 'Present'
        ABSENT = 'A', 'Absent'
        LEAVE = 'L', 'On leave'

    student = models.ForeignKey(Student, on_delete=models.CASCADE)
    date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=1, choices=Status.choices)

    class Meta:
        unique_together = ('student', 'date')
        ordering = ['-date']
        verbose_name_plural = 'attendance'
        indexes = [models.Index(fields=['date', 'status'])]

    def clean(self):
        if self.date and self.date > timezone.localdate():
            raise ValidationError({'date': 'Attendance cannot be recorded for a future date.'})

    def __str__(self):
        return f'{self.student} · {self.date}'


class Assignment(models.Model):
    class Kind(models.TextChoices):
        HOMEWORK = 'homework', 'Homework'
        ASSIGNMENT = 'assignment', 'Assignment'

    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, verbose_name='section')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.HOMEWORK)
    title = models.CharField(max_length=180)
    instructions = models.TextField(max_length=6000)
    due_date = models.DateField()
    attachment = models.FileField(upload_to='homework/%Y/%m/', storage=private_storage, blank=True,
        validators=[validate_document], help_text='Optional PDF or Word file, up to 5 MB.')
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, editable=False, related_name='+')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-due_date']
        verbose_name = 'homework'
        verbose_name_plural = 'homework and assignments'

    def __str__(self):
        return self.title


class Exam(models.Model):
    name = models.CharField(max_length=100, unique=True, help_text='Include the session, for example Half-yearly 2026-27.')
    starts_on = models.DateField()
    ends_on = models.DateField()
    published = models.BooleanField('results published', default=False,
        help_text='Families see marks only after this is ticked. Teachers can no longer change marks once published.')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-starts_on']
        verbose_name = 'examination'

    def clean(self):
        if self.starts_on and self.ends_on and self.ends_on < self.starts_on:
            raise ValidationError({'ends_on': 'The end date must not be before the start date.'})

    def __str__(self):
        return self.name


class ExamPaper(models.Model):
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name='papers', verbose_name='examination')
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, related_name='papers', verbose_name='section')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT, related_name='papers')
    date = models.DateField()
    starts = models.TimeField()
    ends = models.TimeField()
    room = models.CharField(max_length=40, blank=True)
    max_marks = models.DecimalField(max_digits=6, decimal_places=2, default=100, validators=[MinValueValidator(1)])
    pass_marks = models.DecimalField(max_digits=6, decimal_places=2, default=33, validators=[MinValueValidator(0)])

    class Meta:
        ordering = ['date', 'starts']
        unique_together = ('exam', 'classroom', 'subject')

    def clean(self):
        if self.starts and self.ends and self.ends <= self.starts:
            raise ValidationError({'ends': 'Choose a time after the start.'})
        if self.max_marks is not None and self.pass_marks is not None and self.pass_marks > self.max_marks:
            raise ValidationError({'pass_marks': 'Pass marks cannot exceed maximum marks.'})

    def __str__(self):
        return f'{self.exam} · {self.subject} · {self.classroom}'


def letter_grade(percent):
    for floor, grade in ((90, 'A+'), (80, 'A'), (70, 'B+'), (60, 'B'), (50, 'C'), (33, 'D')):
        if percent >= floor:
            return grade
    return 'E'


class ResultQuerySet(models.QuerySet):
    def visible(self):
        """Marks that families may see: class tests, and papers of published exams."""
        return self.filter(Q(paper__isnull=True) | Q(paper__exam__published=True))


class Result(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE)
    paper = models.ForeignKey(ExamPaper, on_delete=models.PROTECT, null=True, blank=True, related_name='results',
        help_text='Leave empty for a class test outside the examination schedule.')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    assessment = models.CharField(max_length=100)
    marks = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(0)])
    out_of = models.DecimalField(max_digits=6, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    remarks = models.CharField(max_length=200, blank=True)
    objects = ResultQuerySet.as_manager()

    class Meta:
        unique_together = ('student', 'subject', 'assessment')
        ordering = ['assessment', 'student', 'subject']

    @property
    def percent(self):
        return round(float(self.marks) / float(self.out_of) * 100, 1) if self.out_of else 0

    @property
    def grade(self):
        return letter_grade(self.percent)

    def copy_paper(self):
        if self.paper_id:
            self.assessment = self.paper.exam.name
            self.subject = self.paper.subject
            self.out_of = self.paper.max_marks

    def save(self, *args, **kwargs):
        self.copy_paper()
        super().save(*args, **kwargs)

    def clean(self):
        self.copy_paper()
        if self.paper_id and self.student_id and self.student.classroom_id != self.paper.classroom_id:
            raise ValidationError('This student is not in the section that sits this paper.')
        if self.marks is not None and self.out_of is not None and self.marks > self.out_of:
            raise ValidationError({'marks': 'Marks must be within the assessment total.'})

    def __str__(self):
        return f'{self.student} · {self.assessment} · {self.subject}'


class Timetable(models.Model):
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, verbose_name='section')
    subject = models.ForeignKey(Subject, on_delete=models.PROTECT)
    weekday = models.PositiveSmallIntegerField(choices=WEEKDAYS, validators=[MaxValueValidator(6)])
    starts = models.TimeField()
    ends = models.TimeField()
    teacher = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, blank=True, related_name='timetable')
    room = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ['weekday', 'starts']
        unique_together = ('classroom', 'weekday', 'starts')
        verbose_name = 'timetable period'

    def clean(self):
        if not self.starts or not self.ends:
            return
        if self.ends <= self.starts:
            raise ValidationError({'ends': 'Choose a time after the start.'})
        if self.weekday is None:
            return
        overlap = Timetable.objects.filter(weekday=self.weekday, starts__lt=self.ends, ends__gt=self.starts).exclude(pk=self.pk)
        if self.classroom_id and overlap.filter(classroom=self.classroom_id).exists():
            raise ValidationError('This section already has a period at that time.')
        if self.teacher_id and overlap.filter(teacher=self.teacher_id).exists():
            raise ValidationError({'teacher': 'This teacher already has a period at that time.'})

    def __str__(self):
        return f'{self.classroom} · {self.get_weekday_display()} {self.starts} · {self.subject}'


class Audience(models.TextChoices):
    EVERYONE = 'all', 'Everyone in the portal'
    TEACHERS = 'teachers', 'Teachers only'
    FAMILIES = 'families', 'Students and parents only'


class Notice(models.Model):
    classroom = models.ForeignKey(Classroom, on_delete=models.CASCADE, null=True, blank=True, verbose_name='section',
        help_text='Leave blank for all portal users.')
    title = models.CharField(max_length=180)
    body = models.TextField(max_length=6000)
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.EVERYONE)
    important = models.BooleanField(default=False, help_text='Also sends a portal notification to the audience, unless it is scheduled for later.')
    published = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ['-published']
        verbose_name = 'announcement'

    def __str__(self):
        return self.title


class SharedDocument(models.Model):
    """Circulars, syllabi and templates offered for download in the portal."""
    title = models.CharField(max_length=180)
    audience = models.CharField(max_length=10, choices=Audience.choices, default=Audience.EVERYONE)
    file = models.FileField(upload_to='shared/%Y/%m/', storage=private_storage, validators=[validate_document],
        help_text='PDF or Word file, up to 5 MB.')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created']

    def __str__(self):
        return self.title


class FeeStructure(models.Model):
    class Frequency(models.TextChoices):
        ONCE = 'once', 'One time'
        MONTHLY = 'monthly', 'Monthly'
        QUARTERLY = 'quarterly', 'Quarterly'
        YEARLY = 'yearly', 'Yearly'

    name = models.CharField(max_length=120)
    grade = models.ForeignKey(Grade, on_delete=models.CASCADE, null=True, blank=True, related_name='fee_structures',
        verbose_name='class', help_text='Leave empty to apply to every class.')
    amount = models.DecimalField(max_digits=9, decimal_places=2, validators=[MinValueValidator(1)])
    frequency = models.CharField(max_length=10, choices=Frequency.choices, default=Frequency.MONTHLY)
    active = models.BooleanField(default=True)
    show_on_website = models.BooleanField(default=False, help_text='Publish on the public fees page and to the chatbot.')

    class Meta:
        ordering = ['grade', 'name']
        constraints = [models.UniqueConstraint(fields=['name', 'grade'], name='unique_fee_name_per_class')]

    def __str__(self):
        return f'{self.name} · {self.grade or "All classes"}'


class FeeQuerySet(models.QuerySet):
    def with_totals(self):
        """Annotate paid and balance in one query, plus a state usable in filters."""
        paid = Payment.objects.filter(fee=OuterRef('pk')).order_by().values('fee').annotate(total=Sum('amount')).values('total')
        return self.annotate(
            paid_total=Coalesce(Subquery(paid, output_field=MONEY), Value(Decimal('0')), output_field=MONEY),
        ).annotate(balance_total=F('amount') - F('paid_total')).annotate(state=Case(
            When(balance_total__lte=0, then=Value('paid')),
            When(due_date__lt=timezone.localdate(), then=Value('overdue')),
            When(paid_total__gt=0, then=Value('partial')),
            default=Value('pending'), output_field=models.CharField()))


class Fee(models.Model):
    STATES = [('paid', 'Paid'), ('partial', 'Part paid'), ('pending', 'Pending'), ('overdue', 'Overdue')]

    student = models.ForeignKey(Student, on_delete=models.CASCADE)
    description = models.CharField(max_length=180)
    amount = models.DecimalField(max_digits=9, decimal_places=2, validators=[MinValueValidator(0)])
    due_date = models.DateField()
    structure = models.ForeignKey(FeeStructure, on_delete=models.SET_NULL, null=True, blank=True, editable=False, related_name='fees')
    created = models.DateTimeField(auto_now_add=True)
    objects = FeeQuerySet.as_manager()

    class Meta:
        ordering = ['-due_date']
        constraints = [models.UniqueConstraint(fields=['student', 'structure', 'due_date'], name='one_charge_per_structure_and_date')]

    @property
    def paid(self):
        if hasattr(self, 'paid_total'):
            return self.paid_total
        return self.payment_set.aggregate(total=Sum('amount'))['total'] or Decimal('0')

    @property
    def balance(self):
        return max(self.amount - self.paid, Decimal('0'))

    @property
    def status(self):
        if self.balance <= 0:
            return 'paid'
        if self.due_date < timezone.localdate():
            return 'overdue'
        return 'partial' if self.paid else 'pending'

    def get_status_display(self):
        return dict(self.STATES)[self.status]

    def clean(self):
        if self.pk and self.amount is not None and self.amount < self.paid:
            raise ValidationError({'amount': 'The amount cannot be lower than what has already been paid.'})

    def __str__(self):
        return f'{self.student} — {self.description}'


def receipt_number():
    from publicsite.models import SchoolProfile
    return f'{SchoolProfile.load().number_prefix}-{timezone.localdate():%Y%m}-{secrets.token_hex(4).upper()}'


class Payment(models.Model):
    """Money the school has actually received, or a clearly flagged demo entry."""
    class Mode(models.TextChoices):
        CASH = 'cash', 'Cash'
        UPI = 'upi', 'UPI'
        CARD = 'card', 'Card machine'
        BANK = 'bank', 'Bank transfer'
        CHEQUE = 'cheque', 'Cheque'
        GATEWAY = 'gateway', 'Online payment gateway'
        DEMO = 'demo', 'DEMO - no money received'

    fee = models.ForeignKey(Fee, on_delete=models.PROTECT)
    reference = models.CharField('receipt number', max_length=90, unique=True, default=receipt_number)
    amount = models.DecimalField(max_digits=9, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    received = models.DateField(default=timezone.localdate)
    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.CASH)
    transaction_id = models.CharField(max_length=90, blank=True, help_text='UPI, bank or cheque number if there is one.')
    recorded_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, editable=False, related_name='+')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-received', '-pk']

    @property
    def is_demo(self):
        return self.mode == self.Mode.DEMO or self.fee.student.is_demo

    def clean(self):
        if self.received and self.received > timezone.localdate():
            raise ValidationError({'received': 'The payment date cannot be in the future.'})
        if self.fee_id and self.amount is not None:
            others = self.fee.payment_set.exclude(pk=self.pk).aggregate(total=Sum('amount'))['total'] or Decimal('0')
            if self.amount > self.fee.amount - others:
                raise ValidationError({'amount': f'Only Rs. {max(self.fee.amount - others, Decimal("0"))} is outstanding on this fee.'})

    def __str__(self):
        return self.reference


class GatewayOrder(models.Model):
    """An online checkout attempt. A Payment is created only after the gateway confirms it."""
    class Status(models.TextChoices):
        CREATED = 'created', 'Awaiting payment'
        PAID = 'paid', 'Confirmed by gateway'
        REVIEW = 'review', 'Needs office review'

    fee = models.ForeignKey(Fee, on_delete=models.PROTECT, related_name='orders')
    order_id = models.CharField(max_length=60, unique=True)
    amount = models.DecimalField(max_digits=9, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CREATED)
    gateway_payment_id = models.CharField(max_length=60, blank=True)
    created_by = models.ForeignKey(USER, on_delete=models.SET_NULL, null=True, related_name='+')
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, null=True, blank=True, related_name='order')
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created']
        verbose_name = 'online payment attempt'

    def __str__(self):
        return self.order_id


class Document(models.Model):
    student = models.ForeignKey(Student, on_delete=models.CASCADE)
    title = models.CharField(max_length=180)
    pdf = models.BinaryField(editable=False)

    class Meta:
        verbose_name = 'student document'

    def __str__(self):
        return self.title
