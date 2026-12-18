"""Describes every dashboard module. One set of views serves them all."""
from dataclasses import dataclass, field

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db.models import Count, Q

from assistant.models import Conversation
from intake.models import Application, Confirmation, Enquiry, TeacherApplication
from publicsite.models import FAQ, Article, ContactDetails, Event, GalleryPhoto, SchoolProfile, Testimonial
from records import models as r
from records.forms import DocumentForm
from . import forms as f
from .models import AuditLog, LoginEvent, Notification

User = get_user_model()


ICONS = {
    "students": "cap", "teachers": "users", "parents": "user", "staff": "briefcase", "classes": "layers", "sections": "building", "subjects": "book",
    "allocations": "link", "attendance": "check", "exams": "clipboard", "papers": "file", "results": "chart", "timetable": "clock", "homework": "book",
    "assignments": "file", "fee-structure": "layers", "fees": "rupee", "payments": "receipt", "online-payments": "card", "admissions": "inbox",
    "recruitment": "briefcase", "enquiries": "chat", "announcements": "megaphone", "shared-documents": "file", "slides": "image", "news": "globe",
    "events": "calendar", "gallery": "image", "facilities": "building", "student-life": "trophy", "faculty": "users", "content": "layers", "faqs": "help",
    "testimonials": "star", "school-profile": "sliders", "contact-details": "phone", "chat-history": "chat", "emails": "mail", "users": "user",
    "roles": "shield", "student-documents": "file", "notifications": "bell", "sign-ins": "key", "audit": "history",
}


@dataclass
class Module:
    slug: str
    model: type
    title: str
    group: str
    columns: list  # (label, attribute or callable, optional order_by field)
    search: list = field(default_factory=list)
    filters: list = field(default_factory=list)  # model field paths with choices, booleans or relations
    date_field: str = ""
    form: type = None
    fields: list = None
    related: list = field(default_factory=list)
    queryset: callable = None
    can_add: bool = True
    can_edit: bool = True
    can_delete: bool = True
    single: bool = False  # one settings record rather than a list
    superuser: bool = False
    help: str = ""
    noun: str = ""
    headings: dict = field(default_factory=dict)  # field name: heading shown above it in the form

    def perm(self, action):
        meta = self.model._meta
        return f"{meta.app_label}.{action}_{meta.model_name}"

    def allows(self, user, action):
        if not (user.is_active and user.is_staff) or (self.superuser and not user.is_superuser):
            return False
        switch = {"add": self.can_add, "change": self.can_edit, "delete": self.can_delete}.get(action, True)
        return switch and user.has_perm(self.perm(action))

    def rows(self):
        rows = self.queryset() if self.queryset else self.model._default_manager.all()
        return rows.select_related(*self.related) if self.related else rows

    @property
    def icon(self):
        return ICONS.get(self.slug, "file")

    @property
    def singular(self):
        return self.noun or str(self.model._meta.verbose_name)


def website_entries(slug, title, page, form, noun, help="", label="Title"):
    """One page of the website as its own module. Permissions are those of website content."""
    return Module(slug, Article, title, WEBSITE,
        [(label, "title", "title"), ("Category", "category", "category"), ("Date", "date", "date"), ("Published", "published", "published"), ("Updated", "updated", "updated")],
        search=["title", "text", "category"], filters=["published"], form=form, noun=noun, help=help, queryset=lambda: Article.objects.filter(page=page))


def person(path="user"):
    return [f"{path}__first_name", f"{path}__last_name", f"{path}__email", f"{path}__username"]


def linked_children(guardian):
    return ", ".join(str(child) for child in guardian.user.school_children.all()) or "None linked"


def teacher_load(teacher):
    rooms = {str(room) for room in teacher.user.assigned_classrooms.all()} | {str(a.classroom) for a in teacher.user.teaching.all()}
    return ", ".join(sorted(rooms)) or "Not assigned"


def account_role(user):
    from .signals import role_of
    return role_of(user)


PEOPLE, ACADEMIC, FINANCE, REQUESTS, WEBSITE, SYSTEM = "People", "Academics", "Finance", "Applications", "Website", "System"

MODULES = [
    Module("students", r.Student, "Students", PEOPLE,
        [("Student", str, "user__first_name"), ("Admission no.", "admission_number", "admission_number"), ("Section", "classroom", "classroom__name"),
         ("Roll", "roll_number", "roll_number"), ("Status", "get_status_display", "status"), ("Admitted", "admitted_on", "admitted_on")],
        search=person() + ["admission_number", "classroom__name", "phone"], filters=["classroom__grade", "classroom", "status", "gender"],
        date_field="admitted_on", form=f.StudentForm, related=["user", "classroom"]),
    Module("teachers", r.Teacher, "Teachers", PEOPLE,
        [("Teacher", str, "user__first_name"), ("Code", "employee_code", "employee_code"), ("Qualification", "qualification", "qualification"),
         ("Experience", "experience_years", "experience_years"), ("Sections", teacher_load), ("Joined", "joined_on", "joined_on")],
        search=person() + ["employee_code", "qualification", "specialization"], filters=["user__is_active"], date_field="joined_on",
        form=f.TeacherForm, related=["user"], queryset=lambda: r.Teacher.objects.prefetch_related("user__assigned_classrooms", "user__teaching__classroom")),
    Module("parents", r.Guardian, "Parents", PEOPLE,
        [("Parent", str, "user__first_name"), ("Email", "user.email", "user__email"), ("Phone", "phone", "phone"), ("Children", linked_children),
         ("Registered", "created", "created")],
        search=person() + ["phone", "user__school_children__admission_number", "user__school_children__user__first_name"],
        filters=["user__is_active"], date_field="created", form=f.GuardianForm, related=["user"],
        queryset=lambda: r.Guardian.objects.prefetch_related("user__school_children__user")),
    Module("staff", r.StaffMember, "Staff", PEOPLE,
        [("Name", "name", "name"), ("Code", "employee_code", "employee_code"), ("Designation", "designation", "designation"),
         ("Department", "department", "department"), ("Active", "active", "active")],
        search=["name", "employee_code", "designation", "department", "email"], filters=["active"], date_field="joined_on"),
    Module("classes", r.Grade, "Classes", ACADEMIC,
        [("Class", "name", "name"), ("Order", "order", "order"), ("Sections", "section_count", "section_count"), ("On website", "show_on_website", "show_on_website")],
        search=["name", "description"], filters=["show_on_website"], queryset=lambda: r.Grade.objects.annotate(section_count=Count("sections"))),
    Module("sections", r.Classroom, "Sections", ACADEMIC,
        [("Section", str, "name"), ("Class", "grade", "grade__order"), ("Students", "strength", "strength"), ("Capacity", "capacity", "capacity"),
         ("Class teachers", lambda room: ", ".join(u.get_full_name() or u.username for u in room.teachers.all()) or "None")],
        search=["name", "section", "teachers__first_name"], filters=["grade"], form=f.ClassroomForm, related=["grade"],
        queryset=lambda: r.Classroom.objects.prefetch_related("teachers").annotate(strength=Count("students", filter=Q(students__status="active"), distinct=True))),
    Module("subjects", r.Subject, "Subjects", ACADEMIC, [("Subject", "name", "name"), ("Code", "code", "code")], search=["name", "code"]),
    Module("allocations", r.TeachingAssignment, "Subject allocations", ACADEMIC,
        [("Teacher", lambda a: a.teacher.get_full_name() or a.teacher.username, "teacher__first_name"), ("Section", "classroom", "classroom__name"), ("Subject", "subject", "subject__name")],
        search=person("teacher") + ["subject__name", "classroom__name"], filters=["classroom", "subject"], form=f.AllocationForm,
        related=["teacher", "classroom", "subject"], help="Give a subject teacher access to one subject in one section."),
    Module("attendance", r.Attendance, "Attendance", ACADEMIC,
        [("Student", "student", "student__user__first_name"), ("Section", "student.classroom", "student__classroom__name"), ("Date", "date", "date"), ("Status", "get_status_display", "status")],
        search=person("student__user") + ["student__admission_number"], filters=["student__classroom", "status"], date_field="date",
        related=["student__user", "student__classroom"]),
    Module("exams", r.Exam, "Examinations", ACADEMIC,
        [("Examination", "name", "name"), ("Starts", "starts_on", "starts_on"), ("Ends", "ends_on", "ends_on"), ("Papers", "paper_count", "paper_count"), ("Results published", "published", "published")],
        search=["name"], filters=["published"], date_field="starts_on", queryset=lambda: r.Exam.objects.annotate(paper_count=Count("papers")),
        help="Create the examination, add its papers, then publish results when marks are complete."),
    Module("papers", r.ExamPaper, "Exam papers", ACADEMIC,
        [("Examination", "exam", "exam__name"), ("Section", "classroom", "classroom__name"), ("Subject", "subject", "subject__name"), ("Date", "date", "date"), ("Starts", "starts", "starts"), ("Max marks", "max_marks", "max_marks")],
        search=["exam__name", "subject__name", "classroom__name"], filters=["exam", "classroom", "subject"], date_field="date", related=["exam", "classroom", "subject"]),
    Module("results", r.Result, "Results", ACADEMIC,
        [("Student", "student", "student__user__first_name"), ("Assessment", "assessment", "assessment"), ("Subject", "subject", "subject__name"), ("Marks", "marks", "marks"), ("Out of", "out_of", "out_of"), ("Grade", "grade")],
        search=person("student__user") + ["student__admission_number", "assessment"], filters=["paper__exam", "student__classroom", "subject"],
        form=f.ResultForm, related=["student__user", "subject"]),
    Module("student-documents", r.Document, "Student documents", ACADEMIC,
        [("Title", "title", "title"), ("Student", "student", "student__user__first_name"), ("Admission no.", "student.admission_number", "student__admission_number")],
        search=["title", "student__admission_number"] + person("student__user"), filters=["student__classroom"], form=DocumentForm, related=["student__user"],
        queryset=lambda: r.Document.objects.defer("pdf"), noun="student document", help="PDF files for one student, such as a certificate. Only that student and linked parents can open them."),
    Module("timetable", r.Timetable, "Timetable", ACADEMIC,
        [("Section", "classroom", "classroom__name"), ("Day", "get_weekday_display", "weekday"), ("Starts", "starts", "starts"), ("Ends", "ends", "ends"), ("Subject", "subject", "subject__name"),
         ("Teacher", lambda p: (p.teacher.get_full_name() or p.teacher.username) if p.teacher else "", "teacher__first_name")],
        search=["classroom__name", "subject__name", "teacher__first_name"], filters=["classroom", "weekday", "subject"], form=f.TimetableForm, related=["classroom", "subject", "teacher"]),
    Module("homework", r.Assignment, "Homework", ACADEMIC,
        [("Title", "title", "title"), ("Section", "classroom", "classroom__name"), ("Subject", "subject", "subject__name"), ("Due", "due_date", "due_date")],
        search=["title", "instructions", "classroom__name"], filters=["classroom", "subject"], date_field="due_date", form=f.HomeworkForm, related=["classroom", "subject"],
        queryset=lambda: r.Assignment.objects.filter(kind="homework")),
    Module("assignments", r.Assignment, "Assignments", ACADEMIC,
        [("Title", "title", "title"), ("Section", "classroom", "classroom__name"), ("Subject", "subject", "subject__name"), ("Due", "due_date", "due_date"), ("File", lambda a: "Yes" if a.attachment else "No")],
        search=["title", "instructions", "classroom__name"], filters=["classroom", "subject"], date_field="due_date", form=f.AssignmentForm, related=["classroom", "subject"],
        queryset=lambda: r.Assignment.objects.filter(kind="assignment")),
    Module("fee-structure", r.FeeStructure, "Fee structure", FINANCE,
        [("Fee", "name", "name"), ("Class", lambda s: s.grade or "All classes", "grade__order"), ("Amount (Rs.)", "amount", "amount"), ("Frequency", "get_frequency_display", "frequency"), ("Active", "active", "active"), ("On website", "show_on_website", "show_on_website")],
        search=["name", "grade__name"], filters=["grade", "frequency", "active"], related=["grade"], help="Open a fee to charge it to every active student of its class."),
    Module("fees", r.Fee, "Student fees", FINANCE,
        [("Student", "student", "student__user__first_name"), ("Fee", "description", "description"), ("Amount (Rs.)", "amount", "amount"), ("Paid (Rs.)", "paid", "paid_total"), ("Balance (Rs.)", "balance", "balance_total"), ("Due", "due_date", "due_date"), ("Status", "get_status_display")],
        search=person("student__user") + ["student__admission_number", "description"], filters=["state", "student__classroom"], date_field="due_date",
        related=["student__user"], queryset=lambda: r.Fee.objects.with_totals()),
    Module("payments", r.Payment, "Payments", FINANCE,
        [("Receipt", "reference", "reference"), ("Student", "fee.student", "fee__student__user__first_name"), ("Fee", "fee.description", "fee__description"), ("Amount (Rs.)", "amount", "amount"), ("Mode", "get_mode_display", "mode"), ("Received", "received", "received")],
        search=["reference", "transaction_id", "fee__student__admission_number"] + person("fee__student__user"), filters=["mode"], date_field="received",
        form=f.PaymentForm, related=["fee__student__user"], help="Record only money the school has actually received."),
    Module("online-payments", r.GatewayOrder, "Online payment attempts", FINANCE,
        [("Order", "order_id", "order_id"), ("Student", "fee.student", "fee__student__user__first_name"), ("Amount (Rs.)", "amount", "amount"), ("Status", "get_status_display", "status"), ("Started", "created", "created")],
        search=["order_id", "gateway_payment_id"], filters=["status"], date_field="created", related=["fee__student__user"], can_add=False, can_edit=False, can_delete=False),
    Module("admissions", Application, "Admissions", REQUESTS,
        [("Student", "student_name", "student_name"), ("Class", "grade", "grade"), ("Guardian", "guardian", "guardian"), ("Reference", "reference", "reference"), ("Status", "get_status_display", "status"), ("Received", "created", "created")],
        search=["student_name", "guardian", "email", "reference", "phone", "grade"], filters=["status"], date_field="created", form=f.AdmissionForm),
    Module("recruitment", TeacherApplication, "Teacher recruitment", REQUESTS,
        [("Applicant", "name", "name"), ("Subjects", "subject", "subject"), ("Qualification", "qualification", "qualification"), ("Experience", "experience_years", "experience_years"), ("Status", "get_status_display", "status"), ("Received", "created", "created")],
        search=["name", "email", "reference", "subject", "qualification", "specialization", "phone"], filters=["status", "qualification", "experience"], date_field="created",
        fields=["name", "email", "phone", "address", "date_of_birth", "gender", "qualification", "specialization", "experience_years", "previous_school", "subject", "classes", "expected_salary", "statement"]),
    Module("enquiries", Enquiry, "Enquiries", REQUESTS,
        [("From", "name", "name"), ("Email", "email", "email"), ("Type", "get_kind_display", "kind"), ("Resolved", "resolved", "resolved"), ("Received", "created", "created")],
        search=["name", "email", "message", "phone"], filters=["kind", "resolved"], date_field="created"),
    Module("announcements", r.Notice, "Announcements", WEBSITE,
        [("Title", "title", "title"), ("Section", lambda n: n.classroom or "Whole school", "classroom__name"), ("Audience", "get_audience_display", "audience"), ("Important", "important", "important"), ("Publish from", "published", "published")],
        search=["title", "body"], filters=["audience", "important", "classroom"], date_field="published", related=["classroom"], help="Announcements appear in the portal. Use Website content, page School bulletin, for public news."),
    Module("shared-documents", r.SharedDocument, "Portal documents", WEBSITE,
        [("Title", "title", "title"), ("Audience", "get_audience_display", "audience"), ("Added", "created", "created")], search=["title"], filters=["audience"], date_field="created"),
    Module("slides", Article, "Homepage slides", WEBSITE,
        [("Headline", "title", "title"), ("Order", "priority", "priority"), ("Published", "published", "published"), ("Updated", "updated", "updated")],
        search=["title", "text"], filters=["published"], form=f.SlideForm, noun="homepage slide", queryset=lambda: Article.objects.filter(page="home", category__iexact="banner"), help="The large photographs at the top of the homepage. Built-in photographs show until you publish a slide."),
    website_entries("news", "News", "news", f.NewsForm, "news item", "Public news. Use Announcements for messages inside the portal."),
    Module("events", Event, "Events", WEBSITE,
        [("Event", "title", "title"), ("Category", "category", "category"), ("Date", "starts_on", "starts_on"), ("Venue", "venue", "venue"), ("Published", "published", "published")],
        search=["title", "description", "venue", "category"], filters=["published"], date_field="starts_on"),
    Module("gallery", GalleryPhoto, "Gallery", WEBSITE,
        [("Photo", "title", "title"), ("Album", "category", "category"), ("Date", "date", "date"), ("Published", "published", "published")],
        search=["title", "category", "text"], filters=["published"], date_field="date", form=f.GalleryForm),
    website_entries("facilities", "Facilities", "facilities", f.FacilityForm, "facility"),
    website_entries("student-life", "Student life", "student-life", f.ActivityForm, "activity"),
    website_entries("faculty", "Faculty profiles", "faculty", f.FacultyForm, "faculty profile", "Public profiles on the website. Login accounts are under Teachers.", "Name"),
    Module("content", Article, "All website content", WEBSITE,
        [("Title", "title", "title"), ("Page", "get_page_display", "page"), ("Category", "category", "category"), ("Published", "published", "published"), ("Updated", "updated", "updated")],
        search=["title", "text", "category"], filters=["page", "published"], queryset=lambda: Article.objects.exclude(page="gallery"),
        fields=["page", "title", "category", "text", "date", "priority", "image", "image_description", "document", "video_url", "published"],
        help="Articles for every page of the website, in one list."),
    Module("faqs", FAQ, "FAQs and chatbot", WEBSITE,
        [("Question", "question", "question"), ("Order", "order", "order"), ("On website", "show_on_website", "show_on_website"), ("In chatbot", "use_in_chatbot", "use_in_chatbot")],
        search=["question", "answer", "keywords"], filters=["show_on_website", "use_in_chatbot"], help="The chatbot answers from these entries and from published website content."),
    Module("testimonials", Testimonial, "Testimonials", WEBSITE,
        [("Name", "name", "name"), ("Relation", "relation", "relation"), ("Sample", "is_sample", "is_sample"), ("Published", "published", "published")], search=["name", "quote"], filters=["published"]),
    Module("school-profile", SchoolProfile, "School profile", WEBSITE, [], single=True, can_add=False, can_delete=False,
        headings={"school_name": "Name and branding", "announcement": "Announcement bar", "tagline": "Homepage and about the school",
                  "principal_name": "Principal", "school_timings": "Timings and admissions", "privacy_officer": "Privacy policy", "show_sample_notice": "Sample content"}),
    Module("contact-details", ContactDetails, "Contact details", WEBSITE, [], single=True, can_add=False, can_delete=False),
    Module("chat-history", Conversation, "Chatbot history", SYSTEM,
        [("Conversation", str), ("Messages", "message_count", "message_count"), ("Last message", "updated", "updated")], search=["messages__text"], date_field="created",
        queryset=lambda: Conversation.objects.annotate(message_count=Count("messages", distinct=True)), can_add=False, can_edit=False),
    Module("notifications", Notification, "Notification history", SYSTEM,
        [("Sent to", lambda n: n.recipient.get_full_name() or n.recipient.username, "recipient__first_name"), ("Notification", "title", "title"), ("Type", "get_kind_display", "kind"),
         ("Read", "read", "read"), ("Read on", "read_at", "read_at"), ("Sent", "created", "created")],
        search=person("recipient") + ["title", "body"], filters=["kind", "read"], date_field="created", related=["recipient"], can_add=False, can_edit=False, can_delete=False,
        help="Shown in the portal after sign-in. Emails have their own list under Email log."),
    Module("emails", Confirmation, "Email log", SYSTEM,
        [("To", "recipient", "recipient"), ("Subject", "subject", "subject"), ("Type", "get_kind_display", "kind"), ("Outcome", "get_status_display", "status"), ("Problem", "error"), ("Written", "created", "created")],
        search=["recipient", "subject"], filters=["status", "kind"], date_field="created", can_add=False, can_edit=False,
        help="Accepted means that the email provider took the message. It does not prove that it reached the inbox."),
    Module("users", User, "Users", SYSTEM,
        [("Username", "username", "username"), ("Name", "get_full_name", "first_name"), ("Email", "email", "email"), ("Role", account_role), ("Active", "is_active", "is_active"), ("Last login", "last_login", "last_login"), ("Registered", "date_joined", "date_joined")],
        search=["username", "first_name", "last_name", "email"], filters=["is_active", "is_staff", "groups"], date_field="date_joined", form=f.UserForm, superuser=True,
        queryset=lambda: User.objects.select_related("school_teacher", "school_student", "school_guardian"), can_delete=False,
        help="Accounts are deactivated rather than deleted, so school records keep their history."),
    Module("roles", Group, "Roles and permissions", SYSTEM, noun="role", columns=[("Role", "name", "name"), ("Members", "members", "members")], search=["name"], form=f.RoleForm, superuser=True,
        queryset=lambda: Group.objects.annotate(members=Count("user", distinct=True))),
    Module("sign-ins", LoginEvent, "Sign-in history", SYSTEM,
        [("Account", lambda e: e.user or "Unknown account", "user__username"), ("Role", "role", "role"), ("Successful", "success", "success"), ("Time", "created", "created")],
        search=["user__username", "user__first_name", "role"], filters=["success"], date_field="created", related=["user"], can_add=False, can_edit=False, can_delete=False),
    Module("audit", AuditLog, "Audit log", SYSTEM,
        [("Time", "created", "created"), ("By", lambda e: e.actor or "System or public form", "actor__username"), ("Action", "get_action_display", "action"), ("Type", "model", "model"), ("Record", "label", "label"), ("Changed fields", "fields")],
        search=["label", "model", "actor__username", "fields"], filters=["action"], date_field="created", related=["actor"], can_add=False, can_edit=False, can_delete=False),
]
BY_SLUG = {module.slug: module for module in MODULES}


def visible_menu(user):
    """Sidebar groups limited to what this account may view."""
    groups = {}
    for module in MODULES:
        if module.allows(user, "view"):
            groups.setdefault(module.group, []).append(module)
    return groups
