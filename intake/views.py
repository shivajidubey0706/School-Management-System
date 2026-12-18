from django.contrib.auth.decorators import permission_required
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.text import slugify
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods

from config.security import limit_posts
from config.storage import send_private
from office.notify import notify_staff
from publicsite.models import SchoolProfile
from .forms import ApplicationForm, EnquiryForm, TeacherApplicationForm, TrackForm
from .models import Application, Attachment, Enquiry, TeacherApplication
from .notifications import email_configured, notify_office, queue_confirmation
from .workflow import add_event


def office_url(slug, item):
    return reverse("office:detail", args=[slug, item.pk])


def show_form(request, form, **context):
    return render(request, "intake/form.html", {"form": form, **context})


def finish(request, **receipt):
    request.session["intake_receipt"] = receipt
    return redirect("intake:receipt")


@never_cache
@require_http_methods(["GET", "POST"])
@limit_posts("admission", 15)
def apply(request):
    school = SchoolProfile.load()
    if not school.admissions_open:
        return render(request, "intake/closed.html", {"title": "Admissions are closed"})
    form = ApplicationForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            application = form.save()
            form.save_documents(application)
            add_event(application, "Application received", public=True)
            queue_confirmation(application.email, "Admission application received", f"Your admission application was registered successfully. Your tracking reference is {application.reference}. Use this reference and your email on the application tracking page. The school office will review your application.")
            notify_staff("intake.view_application", "New admission application", f"{application.student_name} · {application.grade}", office_url("admissions", application))
            transaction.on_commit(lambda: notify_office("New school application"))
        return finish(request, kind="application", reference=application.reference)
    return show_form(request, form, title="Apply for admission", action="Submit application", crumb="admissions",
        intro="Submit student and guardian details to the admissions office. Keep your reference to follow the application.",
        sections={"grade": "Student", "guardian": "Parent or guardian", "birth_certificate": "Documents", "privacy_consent": "Privacy"})


@never_cache
@require_http_methods(["GET", "POST"])
@limit_posts("enquiry", 15)
def enquiry(request, kind):
    user = request.user if request.user.is_authenticated else None
    initial = {"name": user.get_full_name(), "email": user.email} if user else None
    form = EnquiryForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        entry = form.save(commit=False)
        entry.kind = kind
        entry.user = user
        with transaction.atomic():
            entry.save()
            queue_confirmation(entry.email, "School enquiry received", "Your message was received successfully. The school office will review your enquiry.")
            notify_staff("intake.view_enquiry", "New enquiry", f"From {entry.name}", office_url("enquiries", entry))
            transaction.on_commit(lambda: notify_office("New school enquiry"))
        return finish(request, kind="enquiry")
    return show_form(request, form, crumb="contact",
        title="Admission enquiry" if kind == Enquiry.Kind.ADMISSION else "Contact the school office",
        intro="Leave your question and an email address where the school office can reach you.", action="Send enquiry")


@never_cache
@require_http_methods(["GET", "POST"])
@limit_posts("teaching", 10)
def teacher_apply(request):
    form = TeacherApplicationForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            application = form.save()
            add_event(application, "Application received", public=True)
            queue_confirmation(application.email, "Teaching application received",
                f"Your teaching application was registered successfully and is awaiting review. Your tracking reference is {application.reference}. Use this reference and your email on the application tracking page.")
            notify_staff("intake.view_teacherapplication", "New teaching application", f"{application.name} · {application.subject}", office_url("recruitment", application))
            transaction.on_commit(lambda: notify_office("New teaching application"))
        return finish(request, kind="teaching", reference=application.reference)
    return show_form(request, form, title="Apply to teach", action="Submit teaching application", crumb="careers",
        intro="Tell the school office about your qualifications and teaching experience.",
        sections={"name": "About you", "qualification": "Qualifications and experience", "statement": "Cover letter and files", "privacy_consent": "Privacy"})


@never_cache
@require_GET
def receipt(request):
    saved = request.session.get("intake_receipt")
    if not saved:
        raise Http404
    return render(request, "intake/receipt.html", {"receipt": saved, "title": "Submission received", "email_ready": email_configured()})


def tracker(request, model, session_key, **context):
    form = TrackForm(request.POST or None)
    application = None
    if request.method == "POST" and form.is_valid():
        application = model.objects.filter(reference=form.cleaned_data["reference"], email__iexact=form.cleaned_data["email"]).first()
        if application:
            request.session[session_key] = application.pk
        else:
            form.add_error(None, "We couldn’t match those details. Check your reference and guardian email." if model is Application
                           else "We couldn’t match those details. Check your reference and email.")
    return show_form(request, form, application=application, action="Check status",
        history=application.events.filter(public=True) if application else [], **context)


@never_cache
@require_http_methods(["GET", "POST"])
@limit_posts("track", 30)
def track(request):
    return tracker(request, Application, "tracked_application", title="Track an application", crumb="admissions",
        intro="Use the reference provided after submission to check the latest status.", other=("intake:teacher_track", "Track a teaching application instead"))


@never_cache
@require_http_methods(["GET", "POST"])
@limit_posts("track", 30)
def teacher_track(request):
    return tracker(request, TeacherApplication, "tracked_teaching", title="Track a teaching application", crumb="careers",
        intro="Use the reference from your receipt and the email address on your application.", other=("intake:track", "Track an admission application instead"))


@never_cache
@require_http_methods(["GET", "POST"])
@limit_posts("admission", 15)
def correct(request):
    """Let a verified applicant answer a correction request."""
    application = get_object_or_404(Application, pk=request.session.get("tracked_application"), status=Application.Status.CORRECTION)
    form = ApplicationForm(request.POST or None, request.FILES or None, instance=application)
    form.fields.pop("email")  # the email identifies the applicant and cannot be changed here
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            item = form.save(commit=False)
            item.status = Application.Status.REVIEW
            item.save()
            form.save_documents(item)
            add_event(item, "Corrections submitted", public=True)
            notify_staff("intake.view_application", "Corrections submitted", item.student_name, office_url("admissions", item))
        return finish(request, kind="correction")
    return show_form(request, form, title="Update your application", intro=application.applicant_message, crumb="admissions",
        action="Submit corrections", sections={"grade": "Student", "guardian": "Parent or guardian", "birth_certificate": "Add documents"})


@never_cache
@require_GET
@permission_required("intake.view_application", raise_exception=True)
def document(request, pk):
    if not request.user.is_staff:
        raise Http404
    item = get_object_or_404(Attachment, pk=pk)
    response = HttpResponse(bytes(item.data), content_type=item.mime)
    response["Content-Disposition"] = f'attachment; filename="{slugify(item.get_kind_display())}-{item.pk}{item.extension}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@require_GET
@permission_required("intake.view_teacherapplication", raise_exception=True)
def applicant_file(request, pk, kind):
    if not request.user.is_staff or kind not in ("resume", "photo"):
        raise Http404
    item = get_object_or_404(TeacherApplication, pk=pk)
    return send_private(getattr(item, kind), f"{slugify(item.name) or 'applicant'}-{kind}")
