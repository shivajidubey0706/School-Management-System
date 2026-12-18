import json
from datetime import date
from decimal import Decimal, InvalidOperation

from django import forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login as sign_in
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.views import LoginView
from django.core.paginator import Paginator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse, QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from config.security import limit_posts
from config.storage import send_private
from intake.notifications import email_configured
from office.models import Notification
from office.notify import notify_staff
from publicsite.models import SchoolProfile
from . import payments, pdfs
from .access import allowed_subjects, documents_for, family, is_class_teacher, notices_for, teaching_rooms, user_rooms
from .forms import ProfileForm, RegistrationForm
from .models import (WEEKDAYS, Assignment, Attendance, Document, ExamPaper, Fee, GatewayOrder, Guardian, Notice, Payment, Result,
                     Student, Timetable)

login = login_required(login_url='records:login')


def private(view):
    """Signed-in pages are never cached by the browser or a proxy."""
    return never_cache(login(view))


def week_grid(periods):
    """Group timetable periods by weekday, leaving out empty days."""
    days = {}
    for period in periods:
        days.setdefault(period.weekday, []).append(period)
    return [(name, days[number]) for number, name in WEEKDAYS if number in days]


def attendance_summary(rows):
    counts = rows.aggregate(total=Count('pk'), present=Count('pk', filter=Q(status='P')),
                            absent=Count('pk', filter=Q(status='A')), leave=Count('pk', filter=Q(status='L')))
    counts['percent'] = round(counts['present'] / counts['total'] * 100) if counts['total'] else None
    return counts


# ---- Everyone -------------------------------------------------------------

# One form signs in everybody. The choice only changes the wording, never what an account may open.
SIGN_IN = {
    'student': ('Student', 'cap', 'See your timetable, homework, results and attendance.', 'Your username is on the slip from the school office.'),
    'parent': ('Parent', 'users', 'Follow attendance, results, homework and fees for your child.', 'New here? Register first, and the office will link your child.'),
    'teacher': ('Teacher', 'book', 'Take attendance, enter marks and set homework for your sections.', 'Your username comes from the school office.'),
    'office': ('Principal and office', 'building', 'Manage students, staff, fees, admissions and the website.', 'For administrators and office staff.'),
}


class SignIn(LoginView):
    template_name = 'records/login.html'

    def get_context_data(self, **kwargs):
        chosen = self.request.GET.get('as')
        return super().get_context_data(roles=SIGN_IN, chosen=chosen if chosen in SIGN_IN else '', role=SIGN_IN.get(chosen), **kwargs)

    def get_default_redirect_url(self):
        """Office staff start on the dashboard. Everyone else starts in the portal."""
        user = self.request.user
        if user.is_staff and not (teaching_rooms(user).exists() or family(user).exists()):
            return reverse('office:dashboard')
        return reverse('records:home')


@private
def home(request):
    user = request.user
    children = family(user)
    rooms = teaching_rooms(user).annotate(strength=Count('students', filter=Q(students__status='active'), distinct=True))
    today = timezone.localdate()
    cards = [{'person': child, 'summary': attendance_summary(Attendance.objects.filter(student=child)),
              'due': Fee.objects.with_totals().filter(student=child, balance_total__gt=0).aggregate(s=Sum('balance_total'))['s'] or 0,
              'result': next(iter(grouped_results(child)), None)} for child in children]
    leads = rooms.filter(teachers=user, strength__gt=0)
    marked = set(Attendance.objects.filter(student__classroom__in=leads, date=today).values_list('student__classroom', flat=True))
    return render(request, 'records/home.html', {
        'ask_consent': Guardian.objects.filter(user=user, consent_at=None).exists(),
        'children': children, 'cards': cards, 'classes': rooms, 'today': today,
        'unmarked': [room for room in leads if room.pk not in marked],
        'homework': Assignment.objects.filter(classroom__in=[c.classroom_id for c in children], due_date__gte=today)
        .select_related('subject', 'classroom').order_by('due_date')[:5],
        'periods': Timetable.objects.filter(teacher=user, weekday=today.weekday()).select_related('classroom', 'subject'),
        'notices': notices_for(user, user_rooms(user))[:5], 'alerts': user.school_notifications.filter(read=False)[:5],
        'fees': Fee.objects.with_totals().filter(student__in=children, balance_total__gt=0).select_related('student__user')[:5],
    })


@private
def notice_list(request):
    page = Paginator(notices_for(request.user, user_rooms(request.user)), 15).get_page(request.GET.get('page'))
    return render(request, 'records/notices.html', {'page': page, 'documents': documents_for(request.user)})


@private
def notifications(request):
    mine = request.user.school_notifications
    if request.method == 'POST':
        count = mine.filter(read=False).update(read=True, read_at=timezone.now())
        messages.success(request, f'{count} notification{"" if count == 1 else "s"} marked as read.')
        return redirect('records:notifications')
    used = set(mine.order_by().values_list('kind', flat=True).distinct())
    show = 'unread' if request.GET.get('show') == 'unread' else ''
    kind = request.GET.get('kind', '') if request.GET.get('kind') in used else ''
    rows = mine.all()
    if show:
        rows = rows.filter(read=False)
    if kind:
        rows = rows.filter(kind=kind)
    query = urlencode({k: v for k, v in (('show', show), ('kind', kind)) if v})
    return render(request, 'records/notifications.html', {'page': Paginator(rows, 20).get_page(request.GET.get('page')), 'show': show, 'kind': kind,
        'query': query, 'kinds': [c for c in Notification.Kind.choices if c[0] in used]})


@private
def open_notification(request, pk):
    """Mark one notification as read and go to the page it is about."""
    item = get_object_or_404(request.user.school_notifications, pk=pk)
    if not item.read:
        item.read, item.read_at = True, timezone.now()
        item.save(update_fields=['read', 'read_at'])
    return redirect(item.url if url_has_allowed_host_and_scheme(item.url, None) else 'records:notifications')


@private
@require_POST
def toggle_notification(request, pk):
    item = get_object_or_404(request.user.school_notifications, pk=pk)
    item.read = not item.read
    item.read_at = timezone.now() if item.read else None
    item.save(update_fields=['read', 'read_at'])
    back = QueryDict(request.POST.get('back', '')[:100])
    query = urlencode({k: back[k] for k in ('show', 'kind') if back.get(k)})
    return redirect(reverse('records:notifications') + ('?' + query if query else ''))


@private
@require_POST
def consent(request):
    """Record the time a parent agreed. An earlier answer is kept."""
    if request.POST.get('agree') == 'yes' and Guardian.objects.filter(user=request.user, consent_at=None).update(consent_at=timezone.now()):
        messages.success(request, 'Thank you. Your consent has been recorded.')
    return redirect('records:home')


@private
def profile(request):
    form = ProfileForm(request.POST or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Your details have been updated.')
        return redirect('records:profile')
    return render(request, 'records/profile.html', {'form': form, 'record': form.record})


@never_cache
@limit_posts('register', 8)
def register(request):
    if request.user.is_authenticated:
        return redirect('records:home')
    form = RegistrationForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            user = form.save()
            notify_staff('records.change_guardian', 'New parent registration', f'{user.get_full_name()} is waiting to be linked to a child.',
                         f'/office/parents/{user.school_guardian.pk}/')
        sign_in(request, user, backend='django.contrib.auth.backends.ModelBackend')
        messages.success(request, 'Your account is ready. The school office will link your child after checking your details.')
        return redirect('records:home')
    return render(request, 'records/register.html', {'form': form})


@never_cache
@limit_posts('forgot', 5)
def forgot_password(request):
    """Email a reset link. The reply never reveals whether an account exists."""
    ready = email_configured()
    form = PasswordResetForm(request.POST or None)
    if request.method == 'POST' and ready and form.is_valid():
        try:
            form.save(request=request, use_https=request.is_secure(), email_template_name='records/password_email.txt',
                      subject_template_name='records/password_subject.txt', extra_email_context={'school': SchoolProfile.load()})
        except OSError:
            messages.error(request, 'The email could not be sent. Please contact the school office.')
        else:
            return render(request, 'records/password_message.html', {'heading': 'Check your email',
                'text': 'If an account uses that address, a link to set a new password has been sent.'})
    return render(request, 'records/forgot.html', {'form': form, 'ready': ready})


@private
def shared_document(request, pk):
    item = get_object_or_404(documents_for(request.user), pk=pk)
    return send_private(item.file, f'school-document-{item.pk}')


@private
def homework_file(request, pk):
    item = get_object_or_404(Assignment, pk=pk)
    user = request.user
    allowed = (family(user).filter(classroom=item.classroom).exists() or teaching_rooms(user).filter(pk=item.classroom_id).exists()
               or (user.is_staff and user.has_perm('records.view_assignment')))
    if not allowed:
        raise Http404
    return send_private(item.attachment, f'homework-{item.pk}')


# ---- Students and parents -------------------------------------------------

SECTIONS = {'attendance': 'Attendance', 'timetable': 'Timetable', 'exams': 'Examinations', 'results': 'Results',
            'homework': 'Homework', 'fees': 'Fees', 'documents': 'Documents'}


def grouped_results(person):
    groups = {}
    for row in Result.objects.visible().filter(student=person).select_related('subject', 'paper__exam'):
        groups.setdefault(row.assessment, []).append(row)
    output = []
    for name, rows in groups.items():
        total = sum(r.out_of for r in rows)
        percent = round(float(sum(r.marks for r in rows)) / float(total) * 100, 1) if total else 0
        output.append({'name': name, 'rows': rows, 'percent': percent, 'first': rows[0].pk})
    return output


@private
def student(request, pk, section=None):
    person = get_object_or_404(family(request.user), pk=pk)
    if section and section not in SECTIONS:
        raise Http404
    room, today = person.classroom, timezone.localdate()
    context = {'person': person, 'section': section, 'sections': SECTIONS, 'section_title': SECTIONS.get(section)}
    attendance = Attendance.objects.filter(student=person)
    homework = Assignment.objects.filter(classroom=room).select_related('subject')
    fees = Fee.objects.with_totals().filter(student=person)
    papers = ExamPaper.objects.filter(classroom=room).select_related('exam', 'subject')
    timetable = Timetable.objects.filter(classroom=room).select_related('subject', 'teacher')
    if section is None:
        context.update(summary=attendance_summary(attendance), homework=homework[:4], results=grouped_results(person)[:2],
                       papers=papers.filter(date__gte=today)[:4], due=fees.filter(balance_total__gt=0).aggregate(s=Sum('balance_total'))['s'] or 0,
                       notices=notices_for(request.user, [room])[:4], periods=timetable.filter(weekday=today.weekday()))
    elif section == 'attendance':
        context.update(summary=attendance_summary(attendance), page=Paginator(attendance, 31).get_page(request.GET.get('page')))
    elif section == 'timetable':
        context['week'] = week_grid(timetable)
    elif section == 'exams':
        context.update(upcoming=papers.filter(date__gte=today), past=papers.filter(date__lt=today).order_by('-date')[:30])
    elif section == 'results':
        context['results'] = grouped_results(person)
    elif section == 'homework':
        context['page'] = Paginator(homework, 12).get_page(request.GET.get('page'))
    elif section == 'fees':
        context.update(fees=fees, payments=Payment.objects.filter(fee__student=person).select_related('fee'),
                       due=fees.filter(balance_total__gt=0).aggregate(s=Sum('balance_total'))['s'] or 0)
    elif section == 'documents':
        context.update(documents=Document.objects.filter(student=person).defer('pdf'), shared=documents_for(request.user))
    return render(request, 'records/student.html', context)


@private
def download(request, pk):
    doc = get_object_or_404(Document, student__in=family(request.user), pk=pk)
    response = HttpResponse(bytes(doc.pdf), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="school-document-{doc.pk}.pdf"'
    response['X-Content-Type-Options'] = 'nosniff'
    return response


def build_report_card(anchor):
    """`anchor` is any result of the assessment that the card covers."""
    rows = Result.objects.visible().filter(student=anchor.student, assessment=anchor.assessment).select_related('subject')
    percent = attendance_summary(Attendance.objects.filter(student=anchor.student))['percent']
    return pdfs.report_card(anchor.student, anchor.assessment, rows, percent)


@private
def report_card(request, pk, result):
    person = get_object_or_404(family(request.user), pk=pk)
    return build_report_card(get_object_or_404(Result.objects.visible().select_related('student__user', 'student__classroom'), pk=result, student=person))


@private
def receipt(request, pk):
    return pdfs.receipt(get_object_or_404(Payment.objects.select_related('fee__student__user', 'fee__student__classroom'),
                                          pk=pk, fee__student__in=family(request.user)))


# ---- Online payments ------------------------------------------------------

@private
def pay(request, pk):
    fee = get_object_or_404(Fee.objects.select_related('student__user'), pk=pk, student__in=family(request.user))
    if fee.balance <= 0:
        messages.info(request, 'This fee is already paid.')
        return redirect('records:student_section', fee.student_id, 'fees')
    order = None
    if request.method == 'POST':
        if payments.gateway_ready():
            try:
                order = payments.create_order(fee, request.user)
            except payments.GatewayError:
                messages.error(request, 'The payment gateway did not respond. Nothing has been charged. Please try again later.')
        elif payments.demo_allowed(fee):
            with transaction.atomic():
                Payment.objects.create(fee=fee, amount=fee.balance, mode=Payment.Mode.DEMO, recorded_by=request.user)
            messages.warning(request, 'DEMO payment recorded. No money was taken.')
            return redirect('records:student_section', fee.student_id, 'fees')
    return render(request, 'records/pay.html', {'fee': fee, 'order': order, 'ready': payments.gateway_ready(),
        'demo': payments.demo_allowed(fee), 'key': settings.RAZORPAY_KEY_ID, 'paise': int(order.amount * 100) if order else 0})


@private
@require_POST
def payment_return(request):
    """The browser returns here after checkout. Trust the signature and the API, not the browser."""
    order_id, payment_id = request.POST.get('razorpay_order_id', ''), request.POST.get('razorpay_payment_id', '')
    order = get_object_or_404(GatewayOrder, order_id=order_id, fee__student__in=family(request.user))
    if not payments.signature_matches(settings.RAZORPAY_KEY_SECRET, f'{order_id}|{payment_id}'.encode(), request.POST.get('razorpay_signature', '')):
        messages.error(request, 'The payment could not be verified, so nothing has been recorded.')
    else:
        try:
            paid = payments.confirm(payments.api('GET', f'payments/{payment_id}'))
        except payments.GatewayError:
            paid = None
        if paid:
            messages.success(request, 'Payment confirmed. Your receipt is ready.')
        else:
            messages.info(request, 'The gateway has not confirmed this payment yet. It will appear here once confirmed.')
    return redirect('records:student_section', order.fee.student_id, 'fees')


@csrf_exempt
@require_POST
def payment_webhook(request):
    if not payments.signature_matches(settings.RAZORPAY_WEBHOOK_SECRET, request.body, request.headers.get('X-Razorpay-Signature', '')):
        return JsonResponse({'error': 'invalid signature'}, status=400)
    try:
        event = json.loads(request.body)
        if event.get('event') == 'payment.captured':
            payments.confirm(event['payload']['payment']['entity'])
    except (ValueError, KeyError, TypeError, InvalidOperation):
        return JsonResponse({'error': 'unexpected payload'}, status=400)
    return JsonResponse({'ok': True})


# ---- Teachers -------------------------------------------------------------

FORM_TYPES = {'attendance': (Attendance, ['student', 'date', 'status'], 'attendance'),
              'homework': (Assignment, ['subject', 'kind', 'title', 'instructions', 'due_date', 'attachment'], 'homework'),
              'results': (Result, ['student', 'subject', 'assessment', 'marks', 'out_of', 'remarks'], 'class test result')}


def get_room(request, pk):
    return get_object_or_404(teaching_rooms(request.user), pk=pk)


@private
def timetable(request):
    periods = Timetable.objects.filter(teacher=request.user).select_related('classroom', 'subject')
    return render(request, 'records/timetable.html', {'week': week_grid(periods)})


@private
def classroom(request, pk):
    room = get_room(request, pk)
    subjects = allowed_subjects(request.user, room)
    lead = is_class_teacher(request.user, room)
    tests = Result.objects.filter(student__classroom=room, paper__isnull=True, subject__in=subjects).select_related('student__user', 'subject')
    return render(request, 'records/classroom.html', {
        'room': room, 'lead': lead, 'students': room.students.filter(status='active').select_related('user'),
        'attendance': Attendance.objects.filter(student__classroom=room).select_related('student__user')[:40] if lead else [],
        'homework': Assignment.objects.filter(classroom=room, subject__in=subjects).select_related('subject')[:30],
        'results': tests.order_by('-pk')[:40], 'papers': ExamPaper.objects.filter(classroom=room, subject__in=subjects).select_related('exam', 'subject')
        .annotate(entered=Count('results')), 'week': week_grid(Timetable.objects.filter(classroom=room).select_related('subject', 'teacher')),
        'notices': notices_for(request.user, [room])[:5], 'subjects': subjects, 'today': timezone.localdate()})


@private
def register_sheet(request, pk):
    """Attendance for a whole section on one date."""
    room = get_room(request, pk)
    if not is_class_teacher(request.user, room):
        raise Http404
    today = timezone.localdate()
    try:
        day = date.fromisoformat(request.POST.get('date') or request.GET.get('date') or today.isoformat())
    except ValueError:
        day = today
    if day > today:
        messages.error(request, 'Attendance cannot be recorded for a future date.')
        day = today
    people = list(room.students.filter(status='active').select_related('user'))
    saved = {row.student_id: row for row in Attendance.objects.filter(student__in=people, date=day)}
    if request.method == 'POST':
        count = 0
        with transaction.atomic():
            for person in people:
                status = request.POST.get(f'status-{person.pk}')
                if status not in Attendance.Status.values:
                    continue
                row = saved.get(person.pk) or Attendance(student=person, date=day)
                if row.pk is None or row.status != status:
                    row.status = status
                    row.save()
                count += 1
        messages.success(request, f'Attendance saved for {count} students.')
        return redirect(f'{request.path}?date={day}')
    rows = [(person, saved[person.pk].status if person.pk in saved else '') for person in people]
    return render(request, 'records/register_sheet.html', {'room': room, 'day': day, 'today': today, 'rows': rows,
                                                           'choices': Attendance.Status.choices, 'marked': len(saved)})


@private
def marks_sheet(request, pk, paper):
    """Marks for one examination paper. Locked once the office publishes the exam."""
    room = get_room(request, pk)
    paper = get_object_or_404(ExamPaper.objects.select_related('exam', 'subject'), pk=paper, classroom=room,
                              subject__in=allowed_subjects(request.user, room))
    people = list(room.students.filter(status='active').select_related('user'))
    saved = {row.student_id: row for row in paper.results.all()}
    rows, errors = [], 0
    if request.method == 'POST':
        if paper.exam.published:
            messages.error(request, 'These results are published. Ask the school office to make a correction.')
            return redirect(request.path)
        changes = []
        for person in people:
            raw, remarks = request.POST.get(f'marks-{person.pk}', '').strip(), request.POST.get(f'remarks-{person.pk}', '').strip()[:200]
            error, row = '', saved.get(person.pk)
            if raw:
                row = row or Result(student=person, paper=paper)
                try:
                    row.marks, row.remarks = Decimal(raw), remarks
                    row.copy_paper()
                    row.full_clean()
                    changes.append((row, False))
                except InvalidOperation:
                    error = 'Enter a number.'
                except ValidationError as problem:
                    error = ' '.join(problem.messages)
            elif row:
                changes.append((row, True))
            errors += bool(error)
            rows.append((person, raw, remarks, error))
        if not errors:
            with transaction.atomic():
                for row, remove_it in changes:
                    row.delete() if remove_it else row.save()
            messages.success(request, 'Marks saved.')
            return redirect(request.path)
        messages.error(request, 'Nothing was saved. Correct the highlighted marks.')
    else:
        rows = [(p, saved[p.pk].marks if p.pk in saved else '', saved[p.pk].remarks if p.pk in saved else '', '') for p in people]
    return render(request, 'records/marks_sheet.html', {'room': room, 'paper': paper, 'rows': rows})


def scoped_record(request, pk, kind, item):
    """Find an editable record inside the teacher's own section and subjects."""
    room = get_room(request, pk)
    if kind not in FORM_TYPES or (kind == 'attendance' and not is_class_teacher(request.user, room)):
        raise Http404
    model = FORM_TYPES[kind][0]
    if item is None:
        return room, model()
    scope = {'classroom': room} if model is Assignment else {'student__classroom': room}
    if model is not Attendance:
        scope['subject__in'] = allowed_subjects(request.user, room)
    if model is Result:
        scope['paper__isnull'] = True  # examination marks go through the locked marks sheet
    return room, get_object_or_404(model, pk=item, **scope)


@private
def edit(request, pk, kind, item=None):
    room, record = scoped_record(request, pk, kind, item)
    model, fields, label = FORM_TYPES[kind]
    if model is Assignment:
        record.classroom = room
        record.created_by = record.created_by or request.user
    widgets = {name: forms.DateInput(attrs={'type': 'date'}, format='%Y-%m-%d') for name in ('date', 'due_date') if name in fields}
    if 'attachment' in fields:
        widgets['attachment'] = forms.FileInput(attrs={'accept': '.pdf,.doc,.docx'})
    form = forms.modelform_factory(model, fields=fields, widgets=widgets)(request.POST or None, request.FILES or None, instance=record)
    if 'student' in fields:
        form.fields['student'].queryset = room.students.filter(status='active').select_related('user')
    if 'subject' in fields:
        form.fields['subject'].queryset = allowed_subjects(request.user, room)
    if 'kind' in fields:
        form.fields['kind'].required = False
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Record saved.')
        return redirect('records:classroom', pk)
    return render(request, 'records/edit.html', {'form': form, 'room': room, 'kind': kind, 'label': label, 'item': item})


@login
@require_POST
def remove(request, pk, kind, item):
    _, record = scoped_record(request, pk, kind, item)
    if request.POST.get('confirm') == 'yes':
        record.delete()
        messages.success(request, 'Record deleted.')
    return redirect('records:classroom', pk)
