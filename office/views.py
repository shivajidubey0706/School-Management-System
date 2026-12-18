import csv
from datetime import date
from functools import wraps
from pathlib import Path

from django import forms as django_forms
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import FieldDoesNotExist, PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import models, transaction
from django.db.models import ProtectedError, Q, RestrictedError
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlencode, urlsafe_base64_encode
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from config.storage import send_private
from intake.models import Application, Attachment, Confirmation, TeacherApplication
from intake.notifications import Status, deliver, email_configured, email_state, email_usable, queue_email, wake
from intake.workflow import add_event, admit, change_status
from publicsite.models import SchoolProfile
from records import pdfs
from records import accounts
from records.models import Classroom, Document, Exam, ExamPaper, Fee, FeeStructure, Notice, Payment, Result, Student
from records.views import build_report_card
from . import reminders, reports, stats
from .demo import is_demo_school
from .forms import AdmitForm, ChargeForm, DecisionForm, RemarksForm, TestEmailForm
from .models import AuditLog
from .roles import is_principal
from .notify import audience_users, family_rows, notify, notify_family, portal_page, send_rows
from .registry import BY_SLUG, visible_menu
from .signals import write

PAGE_SIZE = 20
EXPORT_LIMIT = 5000
EXPERIENCE = [("0-2", "0 to 2 years"), ("3-5", "3 to 5 years"), ("6-10", "6 to 10 years"), ("11-60", "More than 10 years")]
# Shortcuts that group several stored values, used by the dashboard tiles.
GROUPED = {("admissions", "status", "open"): Application.PENDING, ("admissions", "status", "accepted"): Application.ACCEPTED,
           ("recruitment", "status", "open"): TeacherApplication.PENDING, ("fees", "state", "open"): ("pending", "partial", "overdue")}
GROUP_LABELS = {("admissions", "status"): [("open", "All pending"), ("accepted", "All approved")],
                ("recruitment", "status"): [("open", "All pending")], ("fees", "state"): [("open", "All unpaid")]}


def office(view):
    """Only active accounts with school office access may enter."""
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), reverse("records:login"))
        if not (request.user.is_active and request.user.is_staff):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return never_cache(wrapped)


def get_module(request, slug, action="view"):
    module = BY_SLUG.get(slug)
    if not module:
        raise Http404
    if not module.allows(request.user, action):
        raise PermissionDenied
    return module


def page(request, template, module=None, **context):
    return render(request, template, {"menu": visible_menu(request.user), "module": module, "report_menu": reports.allowed_reports(request.user), **context})


def value_of(item, accessor):
    if callable(accessor):
        return accessor(item)
    for part in accessor.split("."):
        item = getattr(item, part, None)
        if callable(item) and not isinstance(item, models.Model):
            item = item()
        if item is None:
            return ""
    return item


def sentence(text):
    """Capitalise the first letter only, so CV and Rs. keep their form."""
    text = str(text)
    return text[:1].upper() + text[1:]


def plain(value):
    if value is True or value is False:
        return "Yes" if value else "No"
    if isinstance(value, timezone.datetime):
        return timezone.localtime(value).strftime("%d %b %Y, %H:%M")
    if hasattr(value, "strftime"):
        return value.strftime("%d %b %Y" if isinstance(value, date) else "%H:%M")
    return "" if value is None else str(value)


# ---- Lists ----------------------------------------------------------------

def model_field(model, path):
    """Follow a lookup such as student__classroom to its model field."""
    found = None
    for part in path.split("__"):
        found = model._meta.get_field(part)
        if found.is_relation:
            model = found.related_model
    return found


def build_filters(module, params):
    output = []
    for path in module.filters:
        if path == "state":
            label, choices = "Status", Fee.STATES
        elif path == "experience":
            label, choices = "Experience", EXPERIENCE
        elif path == "qualification":
            label = "Qualification"
            choices = [(v, v) for v in module.model.objects.order_by("qualification").values_list("qualification", flat=True).distinct()[:60]]
        else:
            field = model_field(module.model, path)
            label = sentence(field.verbose_name)
            if field.is_relation:
                choices = [(str(item.pk), str(item)) for item in field.related_model._default_manager.all()[:300]]
            elif field.choices:
                choices = [(str(k), v) for k, v in field.choices]
            else:
                choices = [("1", "Yes"), ("0", "No")]
        choices = GROUP_LABELS.get((module.slug, path), []) + list(choices)
        output.append({"name": path, "label": label, "choices": choices, "value": params.get(path, "")})
    return output


def parse_day(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def filtered_rows(module, params):
    rows = module.rows()
    query = params.get("q", "").strip()[:100]
    for word in query.split()[:6]:
        clause = Q()
        for path in module.search:
            clause |= Q(**{f"{path}__icontains": word})
        rows = rows.filter(clause)
    for path in module.filters:
        value = params.get(path, "")
        if not value:
            continue
        grouped = GROUPED.get((module.slug, path, value))
        try:
            if grouped:
                rows = rows.filter(**{f"{path}__in": grouped})
            elif path == "experience":
                low, high = value.split("-")
                rows = rows.filter(experience_years__range=(int(low), int(high)))
            else:
                rows = rows.filter(**{path: value})
        except (ValueError, ValidationError):
            rows = rows.none()
    if module.date_field:
        stamp = isinstance(model_field(module.model, module.date_field), models.DateTimeField)
        suffix = "__date" if stamp else ""
        start, end = parse_day(params.get("from")), parse_day(params.get("to"))
        if start:
            rows = rows.filter(**{f"{module.date_field}{suffix}__gte": start})
        if end:
            rows = rows.filter(**{f"{module.date_field}{suffix}__lte": end})
    sort = params.get("sort", "")
    allowed = {column[2] for column in module.columns if len(column) > 2}
    if sort.lstrip("-") in allowed:
        rows = rows.order_by(sort, "pk")
    elif not rows.ordered:  # grouped counts drop the model's default order
        rows = rows.order_by(*module.model._meta.ordering, "pk")
    # Searches across related rows can repeat a record.
    return rows.distinct() if query and any("__" in path for path in module.search) else rows


@office
def listing(request, slug):
    module = get_module(request, slug)
    if module.single:
        return redirect("office:edit_single", slug)
    params = request.GET
    current = Paginator(filtered_rows(module, params), PAGE_SIZE).get_page(params.get("page"))
    base = {k: v for k, v in params.items() if v and k not in ("page", "sort")}
    headers = []
    for column in module.columns:
        order = column[2] if len(column) > 2 else ""
        active = params.get("sort", "").lstrip("-") == order and order
        descending = bool(active) and params.get("sort", "").startswith("-")
        headers.append({"label": column[0], "active": active, "descending": descending,
                        "url": "?" + urlencode({**base, "sort": order if not active or descending else "-" + order}) if order else ""})
    rows = [{"pk": item.pk, "cells": [plain(value_of(item, column[1])) for column in module.columns]} for item in current]
    keep = {k: v for k, v in params.items() if v and k != "page"}
    return page(request, "office/list.html", module, title=module.title, page=current, headers=headers, rows=rows,
                filters=build_filters(module, params), params=params, query=urlencode(keep), filtered=bool(base),
                can_add=module.allows(request.user, "add"), can_edit=module.allows(request.user, "change"), can_delete=module.allows(request.user, "delete"))


def safe_cell(value):
    """Stop spreadsheet programs from running text that looks like a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r") and not value[1:].replace(".", "").isdigit() else value


@office
def export(request, slug, kind):
    module = get_module(request, slug)
    if module.single or kind not in ("csv", "pdf"):
        raise Http404
    headers = [column[0] for column in module.columns]
    rows = [[plain(value_of(item, column[1])) for column in module.columns] for item in filtered_rows(module, request.GET)[:EXPORT_LIMIT]]
    AuditLog.objects.create(actor=request.user, action="action", model=module.title, label=f"Exported {len(rows)} rows as {kind.upper()}")
    return pdfs.list_report(module.title, headers, rows) if kind == "pdf" else csv_file(slug, headers, rows)


def csv_file(name, headers, rows):
    response = HttpResponse("\ufeff", content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{"DEMO-DATA-" if is_demo_school() else ""}{name}-{timezone.localdate()}.csv"'
    writer = csv.writer(response)
    writer.writerow(headers)
    writer.writerows([safe_cell(cell) for cell in row] for row in rows)
    return response


# ---- One record -----------------------------------------------------------

def find(module, pk):
    return get_object_or_404(module.rows(), pk=pk)


def details_of(module, item):
    """Readable label and value pairs for the record page."""
    rows, files = [], []
    if hasattr(item, "user") and isinstance(item.user, models.Model) and module.group == "People":
        rows += [("Name", item.user.get_full_name()), ("Username", item.user.username), ("Email", item.user.email),
                 ("Portal access", "Allowed" if item.user.is_active else "Blocked")]
    for field in item._meta.concrete_fields:
        if field.primary_key or isinstance(field, models.BinaryField) or field.name in ("password", "user", "is_demo", "content", "subject_key", "next_try", "applicant_message", "remarks" if module.slug in ("admissions", "recruitment") else ""):
            continue
        value = getattr(item, field.name)
        label = sentence(field.verbose_name)
        if isinstance(field, models.FileField):
            if value:
                private = not isinstance(field, models.ImageField) and field.name != "document"
                url = reverse("office:file", args=[module.slug, item.pk, field.name]) if private else value.url
                files.append({"label": label, "url": url, "image": isinstance(field, models.ImageField)})
            continue
        if field.choices:
            value = dict(field.flatchoices).get(value, value)
        rows.append((label, plain(value)))
    for field in item._meta.many_to_many:
        if field.name == "user_permissions":
            continue
        rows.append((sentence(field.verbose_name), ", ".join(
            (u.get_full_name() or u.username) if hasattr(u, "username") else getattr(u, "name", str(u)) for u in getattr(item, field.name).all()) or "None"))
    return rows, files


def account_of(module, item):
    return item if module.slug == "users" else item.user if module.slug in ("students", "teachers", "parents") else None


def may_issue_link(actor, account):
    """Only a full administrator may hand out access to an office account."""
    return actor.is_superuser or not (account.is_staff or account.is_superuser)


@office
def detail(request, slug, pk):
    module = get_module(request, slug)
    item = find(module, pk)
    rows, files = details_of(module, item)
    context = {"item": item, "details": rows, "files": files, "title": str(item), "can_edit": module.allows(request.user, "change"),
               "can_delete": module.allows(request.user, "delete"), "account": account_of(module, item)}
    if context["account"]:
        context["can_link"] = context["can_edit"] and may_issue_link(request.user, context["account"])
    if slug in ("admissions", "recruitment"):
        context.update(decision=DecisionForm(item=item), remarks=RemarksForm(initial={"remarks": item.remarks}),
                       events=item.events.select_related("actor"), email_ready=email_configured())
        if slug == "admissions":
            context["documents"] = item.documents.defer("data")
            if item.status in ("approved", "offer") and not item.student_id and request.user.has_perm("records.add_student"):
                context["admit_form"] = AdmitForm(initial={"admission_number": next_admission_number()})
    elif slug == "students":
        context["student_fees"] = Fee.objects.with_totals().filter(student=item) if request.user.has_perm("records.view_fee") else None
    elif slug == "fee-structure" and request.user.has_perm("records.add_fee"):
        context["charge_form"] = ChargeForm(initial={"label": item.name, "due_date": timezone.localdate()})
    elif slug == "fees":
        context["fee_payments"] = item.payment_set.all()
    elif slug == "exams":
        papers = item.papers.select_related("classroom", "subject").annotate(entered=models.Count("results", distinct=True),
            strength=models.Count("classroom__students", filter=Q(classroom__students__status="active"), distinct=True))
        context["papers"] = papers
    elif slug == "student-documents":
        files.append({"label": "document", "url": reverse("office:document", args=[item.pk])})
    elif slug == "chat-history":
        context["chat"] = item.messages.all()
    return page(request, "office/detail.html", module, **context)


def next_admission_number():
    start = f"{SchoolProfile.load().number_prefix}-{timezone.localdate().year}-"
    number = Student.objects.filter(admission_number__startswith=start).count() + 1
    while Student.objects.filter(admission_number=f"{start}{number:04d}").exists():
        number += 1
    return f"{start}{number:04d}"


def polish(form):
    """Use native date and time pickers, mark long text areas and load long lists in one query."""
    for field in form.fields.values():
        if isinstance(field, django_forms.ModelChoiceField) and not isinstance(field, django_forms.ModelMultipleChoiceField):
            if field.queryset.model is Student:
                field.queryset = field.queryset.select_related("user", "classroom").order_by("user__first_name", "user__last_name", "pk")
                field.label_from_instance = lambda s: f"{s}, {s.classroom} ({s.admission_number})"
            elif field.queryset.model is ExamPaper:
                field.queryset = field.queryset.select_related("exam", "classroom", "subject")
        if isinstance(field, django_forms.DateTimeField):
            field.widget = django_forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
        elif isinstance(field, django_forms.DateField):
            field.widget = django_forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
        elif isinstance(field, django_forms.TimeField):
            field.widget = django_forms.TimeInput(attrs={"type": "time"}, format="%H:%M")
        elif isinstance(field, django_forms.FileField) and not isinstance(field, django_forms.ImageField):
            field.widget = django_forms.FileInput()  # private files have no URL to link to
        if isinstance(field.widget, django_forms.Textarea):
            field.widget.attrs["rows"] = 5
        if isinstance(field.widget, (django_forms.SelectMultiple,)) and not isinstance(field.widget, django_forms.CheckboxSelectMultiple):
            field.widget.attrs["size"] = 7
            field.help_text = (field.help_text + " Hold Ctrl to choose more than one.").strip()
    return form


def family_list(students):
    return students.select_related("user").prefetch_related("guardians")


def after_save(request, module, item, created):
    """Side effects that belong to the office workflow rather than to the model."""
    if module.slug == "announcements" and item.important and (created or "important" in request.changed_fields):
        if item.published <= timezone.now():
            people = audience_users(item)
            notify(people, item.title, item.body[:200], reverse("records:notices"), "notice")
            messages.info(request, f"Portal notification sent to {people.count()} people.")
        else:
            messages.warning(request, "This announcement will appear at its publish time, but no notification is sent for scheduled announcements.")
    elif module.slug == "student-documents" and created:
        notify_family(item.student, "New document", item.title, reverse("records:student_section", args=[item.student_id, "documents"]))
    elif module.slug == "fees" and created:
        notify_family(item.student, "New fee added", f"{item.description}: Rs. {item.amount}, due {item.due_date:%d %b %Y}", reverse("records:student_section", args=[item.student_id, "fees"]), "fees")
    elif module.slug == "payments" and created:
        item.recorded_by = request.user
        item.save(update_fields=["recorded_by"])
        notify_family(item.fee.student, "Payment recorded", f"Rs. {item.amount} for {item.fee.description}", reverse("records:student_section", args=[item.fee.student_id, "fees"]), "fees")
    elif module.slug == "exams" and item.published and "published" in request.changed_fields:
        students = family_list(Student.objects.filter(pk__in=Result.objects.filter(paper__exam=item).order_by().values("student")))
        rows = [row for student in students for row in family_rows(student, "Results published", f"The results of {student} for {item.name} are ready.", portal_page(student, "results"))]
        send_rows(rows, "results")
        messages.info(request, f"Results published. {len(rows)} portal notifications sent.")


@office
def edit(request, slug, pk=None):
    module = get_module(request, slug, "change" if pk or BY_SLUG.get(slug) and BY_SLUG[slug].single else "add")
    if module.single:
        item = module.model.objects.first() or module.model()
    else:
        item = find(module, pk) if pk else module.model()
    if module.slug == "payments" and pk and item.mode in (Payment.Mode.GATEWAY, Payment.Mode.DEMO):
        messages.error(request, "Gateway and demo payments are created by the payment flow and cannot be edited.")
        return redirect("office:detail", slug, pk)
    form_class = module.form or django_forms.modelform_factory(module.model, fields=module.fields or "__all__")
    initial = {name: request.GET[name] for name in ("fee", "student", "exam", "classroom") if name in request.GET} if not item.pk else None
    form = polish(form_class(request.POST or None, request.FILES or None, instance=item, initial=initial))
    if hasattr(form, "restrict"):
        form.restrict(request.user)
    if request.method == "POST" and form.is_valid():
        request.changed_fields = form.changed_data
        created = item.pk is None
        with transaction.atomic():
            saved = form.save()
            after_save(request, module, saved, created)
        messages.success(request, f"{sentence(module.singular)} saved.")
        if "_another" in request.POST:
            return redirect("office:add", slug)
        return redirect("office:edit_single", slug) if module.single else redirect("office:detail", slug, saved.pk)
    return page(request, "office/form.html", module, form=form, item=item if item.pk else None,
                title=module.title if module.single else f"{'Edit' if item.pk else 'Add'} {module.singular}")


@office
@require_POST
def delete(request, slug, pk):
    module = get_module(request, slug, "delete")
    item = find(module, pk)
    label, account = str(item), account_of(module, item)
    try:
        with transaction.atomic():
            item.delete()
            if account is not None:
                # The login is blocked, not removed, so the audit trail still names a person.
                account.is_active = account.is_staff
                account.save(update_fields=["is_active"])
    except (ProtectedError, RestrictedError) as error:
        blockers = getattr(error, "protected_objects", None) or getattr(error, "restricted_objects", [])
        kinds = sorted({str(b._meta.verbose_name_plural) for b in blockers})
        messages.error(request, f"{label} cannot be deleted because it is used by existing {', '.join(kinds)}. Remove or reassign those first.")
        return redirect("office:detail", slug, pk)
    messages.success(request, f"{label} deleted.")
    return redirect("office:list", slug)


@office
def private_file(request, slug, pk, name):
    module = get_module(request, slug)
    item = find(module, pk)
    try:
        field = item._meta.get_field(name)
    except FieldDoesNotExist:
        raise Http404
    if not isinstance(field, models.FileField):
        raise Http404
    stored = getattr(item, name)
    return send_private(stored, Path(stored.name or "file").stem)


# ---- Actions --------------------------------------------------------------

@office
@require_POST
def action(request, slug, pk, name):
    handler = ACTIONS.get((slug, name)) or ACTIONS.get(("*", name))
    if not handler:
        raise Http404
    module = get_module(request, slug, "change" if slug != "emails" else "view")
    item = find(module, pk)
    return handler(request, module, item) or redirect("office:detail", slug, pk)


def form_errors(request, form):
    for field, errors in form.errors.items():
        label = form.fields[field].label or field.replace("_", " ").capitalize() if field in form.fields else ""
        messages.error(request, f"{label}: {errors[0]}" if label else errors[0])


def decide(request, module, item):
    form = DecisionForm(request.POST, item=item)
    if not form.is_valid():
        return form_errors(request, form)
    data = form.cleaned_data
    if getattr(item, "student_id", None):
        messages.error(request, "This application already has a student record, so its status can no longer change.")
        return None
    if isinstance(item, TeacherApplication):
        item.interview_at, item.interview_place = data["interview_at"], data["interview_place"]
    change_status(item, data["status"], data["message"], request.user)
    messages.success(request, "Status updated and email queued." if email_configured() else "Status updated. Email is not configured, so the applicant has not been emailed.")


def save_remarks(request, module, item):
    form = RemarksForm(request.POST)
    if form.is_valid():
        item.remarks = form.cleaned_data["remarks"]
        item.save()
        add_event(item, "Internal remarks updated", item.remarks, actor=request.user)
        messages.success(request, "Remarks saved.")


def verify_document(request, module, item):
    document = get_object_or_404(Attachment.objects.defer("data"), pk=request.POST.get("document"), application=item)
    document.verified = not document.verified
    document.save(update_fields=["verified"])
    add_event(item, f"{document} {'verified' if document.verified else 'marked not verified'}", actor=request.user)


def admit_student(request, module, item):
    if not request.user.has_perm("records.add_student"):
        raise PermissionDenied
    form = AdmitForm(request.POST)
    if not form.is_valid():
        return form_errors(request, form)
    data = form.cleaned_data
    try:
        student = admit(item, data["classroom"], data["admission_number"], data["guardian"], request.user)
    except ValidationError as error:
        messages.error(request, error.messages[0])
        return None
    messages.success(request, "Student record created. Create a password link below to give the family portal access.")
    return redirect("office:detail", "students", student.pk)


def password_link(request, module, item):
    account = account_of(module, item)
    if account is None or not may_issue_link(request.user, account):
        raise PermissionDenied
    if not account.is_active:
        messages.error(request, "Portal access is blocked for this account. Allow access first.")
        return None
    if request.POST.get("send") and not account.email:
        messages.error(request, "This account has no email address. Add one first, or share a private link.")
        return None
    link = request.build_absolute_uri(reverse("records:set_password", args=[urlsafe_base64_encode(force_bytes(account.pk)), default_token_generator.make_token(account)]))
    write("action", account, label=f"Password link {'emailed to' if request.POST.get('send') else 'created for'} {account.username}")
    if request.POST.get("send"):
        sent = accounts.send_invitation(account, link)
        (messages.success if sent.status in (Status.ACCEPTED, Status.LOCAL) else messages.error)(request, f"Password link for {account.email}: {sent.get_status_display().lower()}. {sent.error}")
        return None
    return page(request, "office/password_link.html", module, title="Password link", link=link, account=account, item=item)


def charge_class(request, module, item):
    """Create one fee for every active student the structure covers, skipping repeats."""
    if not request.user.has_perm("records.add_fee"):
        raise PermissionDenied
    form = ChargeForm(request.POST)
    if not form.is_valid():
        return form_errors(request, form)
    students = Student.objects.filter(status=Student.Status.ACTIVE)
    if item.grade_id:
        students = students.filter(classroom__grade=item.grade_id)
    created, rows = 0, []
    with transaction.atomic():
        for student in family_list(students):
            fee, new = Fee.objects.get_or_create(student=student, structure=item, due_date=form.cleaned_data["due_date"],
                                                 defaults={"description": form.cleaned_data["label"], "amount": item.amount})
            if new:
                created += 1
                rows += family_rows(student, "New fee added", f"{fee.description} for {student}: Rs. {fee.amount}, due {fee.due_date:%d %b %Y}.", portal_page(student, "fees"))
        send_rows(rows, "fees")
    messages.success(request, f"{created} fees created. {students.count() - created} students already had this charge for that date.")


def retry_email(request, module, item):
    if not email_usable():
        messages.error(request, "Email is not set up. Open Email delivery to see which settings are missing.")
    elif item.secret:
        messages.error(request, "This email held a code or private link, which is never stored. The person can ask for a new one.")
    elif deliver(item.pk):
        messages.success(request, "The email provider accepted the email.")
    else:
        item.refresh_from_db()
        messages.warning(request, f"{item.get_status_display()}. {item.error}")


def toggle_resolved(request, module, item):
    item.resolved = not item.resolved
    item.save()
    messages.success(request, "Enquiry marked resolved." if item.resolved else "Enquiry reopened.")


ACTIONS = {("admissions", "decide"): decide, ("recruitment", "decide"): decide, ("admissions", "remarks"): save_remarks,
           ("recruitment", "remarks"): save_remarks, ("admissions", "verify"): verify_document, ("admissions", "admit"): admit_student,
           ("*", "password-link"): password_link, ("fee-structure", "charge"): charge_class, ("emails", "retry"): retry_email,
           ("enquiries", "resolve"): toggle_resolved}


@office
def print_receipt(request, pk):
    get_module(request, "payments")
    return pdfs.receipt(get_object_or_404(Payment, pk=pk))


@office
def print_document(request, pk):
    get_module(request, "student-documents")
    item = get_object_or_404(Document, pk=pk)
    response = HttpResponse(bytes(item.pdf), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="school-document-{item.pk}.pdf"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@office
def print_report(request, pk):
    module = get_module(request, "results")
    return build_report_card(find(module, pk))


# ---- Overview -------------------------------------------------------------

@office
def dashboard(request):
    data = stats.dashboard(request.user)
    recent = AuditLog.objects.select_related("actor")[:12] if request.user.has_perm("office.view_auditlog") else []
    return page(request, "office/dashboard.html", title="Overview", active="dashboard", recent=recent, principal=is_principal(request.user), lead=reports.leadership(request.user),
                usage=stats.usage_tiles() if request.user.is_superuser else None, email_state=email_state(), attention=stats.attention(request.user),
                shortcuts=[s for s in stats.SHORTCUTS if BY_SLUG[s[1]].allows(request.user, "add")], **data)


# ---- Reports --------------------------------------------------------------

@office
def report_list(request):
    allowed = reports.allowed_reports(request.user)
    if not allowed:
        raise PermissionDenied
    return page(request, "office/reports.html", title="Reports", active="reports", reports=allowed)


@office
def report(request, name, kind=""):
    item = reports.REPORTS.get(name)
    if not item or kind not in ("", "csv", "pdf"):
        raise Http404
    if not item.allows(request.user):
        raise PermissionDenied
    start, end = parse_day(request.GET.get("from")) or reports.default_start(item.span), parse_day(request.GET.get("to")) or timezone.localdate()
    if start > end:
        messages.error(request, "The start date is after the end date, so the dates have been swapped.")
        start, end = end, start
    pick = lambda rows, value: rows.filter(pk=value).first() if value.isdecimal() and len(value) < 12 else None
    room = pick(Classroom.objects.all(), request.GET.get("section", "")) if item.by_section else None
    exams = Exam.objects.all() if item.by_exam else Exam.objects.none()
    exam = pick(exams, request.GET.get("exam", "")) or exams.filter(papers__results__isnull=False).first() or exams.first()
    columns, rows, graph = item.build(start, end, room, exam)
    rows = [[str(cell) for cell in row] for row in rows]
    heading = f"{item.title}: {exam}" if item.by_exam and exam else f"{item.title}, {start:%d %b %Y} to {end:%d %b %Y}"
    if room:
        heading += f", {room}"
    if kind:
        AuditLog.objects.create(actor=request.user, action="action", model="Report", label=f"Exported {heading} as {kind.upper()}"[:200])
        return pdfs.list_report(heading, columns, rows) if kind == "pdf" else csv_file(f"report-{name}", columns, rows)
    return page(request, "office/report.html", title=item.title, active="reports", report=item, columns=columns, rows=rows, charts=[graph] if graph and graph["labels"] else [],
                start=start, end=end, room=room, exam=exam, exams=exams, rooms=Classroom.objects.all() if item.by_section else [], query=request.GET.urlencode())


# ---- Email and reminders --------------------------------------------------

@office
def email_delivery(request):
    """What is set up, what the provider accepted, and a real test."""
    if not request.user.has_perm("intake.view_confirmation"):
        raise PermissionDenied
    if request.method == "POST":
        if not request.user.is_superuser:
            raise PermissionDenied
        if "retry" in request.POST:
            count = Confirmation.objects.filter(status=Status.FAILED, secret=False).update(status=Status.WAITING, attempts=0, next_try=None) if email_usable() else 0
            wake()
            messages.info(request, f"{count} failed emails are being tried again.")
            return redirect("office:email")
        form = TestEmailForm(request.POST)
        if form.is_valid():
            item = queue_email(form.cleaned_data["address"], "Test email from the school website", Confirmation.Kind.TEST, heading="Email is working",
                               lines=["An administrator sent this test from the school website. If you can read it, school emails reach this inbox."])
            if item.status == Status.WAITING:
                deliver(item.pk)
                item.refresh_from_db()
            (messages.success if item.status == Status.ACCEPTED else messages.warning)(request, f"Test email: {item.get_status_display().lower()}. {item.error}")
            return redirect("office:email")
    else:
        form = TestEmailForm(initial={"address": request.user.email})
    counts = {row["status"]: row["n"] for row in Confirmation.objects.order_by().values("status").annotate(n=models.Count("pk"))}
    return page(request, "office/email.html", title="Email delivery", active="email", form=form, state=email_state(), provider=settings.EMAIL_PROVIDER, missing=settings.EMAIL_MISSING,
                sender=settings.DEFAULT_FROM_EMAIL, demo_to=settings.DEMO_EMAIL_TO, site_url=settings.SITE_URL, failed=counts.get(Status.FAILED, 0),
                counts=[(value, label, counts.get(value, 0)) for value, label in Status.choices if value != Status.SENDING],
                latest=Confirmation.objects.order_by("-created", "-pk")[:8])


@office
def fee_reminders(request):
    if not request.user.has_perm("records.change_fee"):
        raise PermissionDenied
    rows = reminders.families_owing()
    if request.method == "POST":
        sent = reminders.send(rows)
        write_note(request, f"Fee reminders sent for {sent} students")
        messages.success(request, f"Reminders sent for {sent} students in the portal{' and by email' if email_configured() else '. Email is not set up, so no emails were sent'}.") if sent else messages.info(
            request, "Nobody was reminded. Every family was already reminded in the last 7 days.")
        return redirect("office:fee_reminders")
    return page(request, "office/fee_reminders.html", title="Fee reminders", active="reminders", rows=Paginator(rows, PAGE_SIZE).get_page(request.GET.get("page")), total=sum(row["owing"] for row in rows),
                ready=sum(not row["recent"] for row in rows), ahead=reminders.AHEAD.days, pause=reminders.PAUSE.days, state=email_state())


def write_note(request, label):
    AuditLog.objects.create(actor=request.user, action="action", model="Fees", label=label)


@office
def analytics(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    return page(request, "office/analytics.html", title="Visitors and logins", active="analytics", **stats.analytics())
