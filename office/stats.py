"""Dashboard figures. Everything here is counted from saved records."""
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncDate, TruncMonth
from django.utils import timezone

from intake.models import Application, Enquiry, TeacherApplication
from records.models import Attendance, Fee, Guardian, Payment, StaffMember, Student, Teacher
from .models import LoginEvent, PageView, UserActivity

User = get_user_model()


def rupees(value):
    """Format with Indian digit grouping, for example 12,34,567."""
    whole = str(int(value or 0))
    head, tail = whole[:-3], whole[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return "₹" + ",".join(parts + [tail])


def last_months(count=12):
    today = timezone.localdate()
    index = today.year * 12 + today.month - 1
    return [date(i // 12, i % 12 + 1, 1) for i in range(index - count + 1, index + 1)]


def monthly(queryset, field, value=None):
    """Totals for each of the last 12 months, including months with nothing."""
    months = last_months()
    is_date = queryset.model._meta.get_field(field).get_internal_type() == "DateField"
    start = months[0] if is_date else timezone.make_aware(timezone.datetime(months[0].year, months[0].month, 1))
    rows = (queryset.filter(**{f"{field}__gte": start}).annotate(bucket=TruncMonth(field)).order_by().values("bucket")
            .annotate(n=value or Count("pk", distinct=True)))
    found = {(row["bucket"].year, row["bucket"].month): row["n"] for row in rows}
    return [float(found.get((m.year, m.month)) or 0) for m in months]


def chart(title, kind, labels, series, unit="", note="", url="", axis="Period"):
    return {"title": title, "axis": axis, "kind": kind, "labels": labels, "series": [{"name": n, "values": v} for n, v in series],
            "unit": unit, "note": note, "url": url}


def month_labels():
    return [f"{m:%b %y}" for m in last_months()]


def student_growth():
    months = last_months()
    new = monthly(Student.objects.all(), "admitted_on")
    total = Student.objects.filter(admitted_on__lt=months[0]).count()
    values = []
    for count in new:
        total += count
        values.append(total)
    return values


def attendance_days(limit=14):
    rows = list(Attendance.objects.order_by("-date").values("date").annotate(total=Count("pk"), present=Count("pk", filter=Q(status="P")))[:limit])
    rows.reverse()
    return [f"{r['date']:%d %b}" for r in rows], [round(r["present"] / r["total"] * 100, 1) for r in rows]


def tile(label, value, url="", note=""):
    return {"label": label, "value": value, "url": url, "note": note}


def dashboard(user):
    """Tiles and charts for the modules this account may view."""
    can = lambda codename: user.has_perm(codename)
    today = timezone.localdate()
    people, requests, finance, charts = [], [], [], []
    months = month_labels()
    if can("records.view_student"):
        people.append(tile("Active students", Student.objects.filter(status="active").count(), "/office/students/?status=active"))
    if can("records.view_teacher"):
        people.append(tile("Teachers", Teacher.objects.filter(user__is_active=True).count(), "/office/teachers/"))
    if can("records.view_staffmember"):
        people.append(tile("Other staff", StaffMember.objects.filter(active=True).count(), "/office/staff/"))
    if can("records.view_guardian"):
        people.append(tile("Parents", Guardian.objects.count(), "/office/parents/"))
    if can("intake.view_application"):
        counts = Application.objects.aggregate(total=Count("pk"), pending=Count("pk", filter=Q(status__in=Application.PENDING)),
            approved=Count("pk", filter=Q(status__in=Application.ACCEPTED)), rejected=Count("pk", filter=Q(status="rejected")))
        requests += [tile("Admission applications", counts["total"], "/office/admissions/"), tile("Pending", counts["pending"], "/office/admissions/?status=open"),
                     tile("Approved", counts["approved"], "/office/admissions/?status=accepted", "Offered, approved or admitted"), tile("Rejected", counts["rejected"], "/office/admissions/?status=rejected")]
        charts.append(chart("Admission applications", "bar", months, [("Applications", monthly(Application.objects.all(), "created"))]))
    if can("intake.view_teacherapplication"):
        requests += [tile("Teaching applications", TeacherApplication.objects.count(), "/office/recruitment/"),
                     tile("Teaching pending", TeacherApplication.objects.filter(status__in=TeacherApplication.PENDING).count(), "/office/recruitment/?status=open")]
    if can("intake.view_enquiry"):
        requests.append(tile("Enquiries", Enquiry.objects.count(), "/office/enquiries/", f"{Enquiry.objects.filter(resolved=False).count()} open"))
    if can("records.view_student"):
        charts.append(chart("Student growth", "line", months, [("Students admitted to date", student_growth())], note="Running total by admission date"))
    if can("records.view_attendance"):
        day = Attendance.objects.filter(date=today).aggregate(total=Count("pk"), present=Count("pk", filter=Q(status="P")))
        people.append(tile("Attendance today", f"{round(day['present'] / day['total'] * 100)}%" if day["total"] else "Not marked",
                           f"/office/attendance/?from={today}&to={today}", f"{day['present']} of {day['total']} marked present" if day["total"] else ""))
        people.append(tile("Attendance records", Attendance.objects.count(), "/office/attendance/"))
        labels, values = attendance_days()
        charts.append(chart("Attendance", "line", labels, [("Present", values)], unit="%", note="Last 14 marked school days"))
    if can("records.view_fee"):
        real = Payment.objects.exclude(mode="demo").aggregate(s=Sum("amount"))["s"] or 0
        demo = Payment.objects.filter(mode="demo").aggregate(s=Sum("amount"))["s"] or 0
        owing = Fee.objects.with_totals().filter(balance_total__gt=0)
        pending = owing.aggregate(s=Sum("balance_total"))["s"] or 0
        late = owing.filter(due_date__lt=today).aggregate(s=Sum("balance_total"))["s"] or 0
        finance = [tile("Fees collected", rupees(real), "/office/payments/", f"Plus {rupees(demo)} in demo payments" if demo else ""),
                   tile("Fees pending", rupees(pending), "/office/fees/?state=open", f"{rupees(late)} overdue")]
        charts.append(chart("Fee collection", "bar", months, [("Received", monthly(Payment.objects.exclude(mode="demo"), "received", Sum("amount"))),
            ("Demo payments", monthly(Payment.objects.filter(mode="demo"), "received", Sum("amount")))], unit="₹"))
    if user.is_superuser:
        charts.append(chart("User registrations", "bar", months, [("New accounts", monthly(User.objects.all(), "date_joined"))]))
    if can("intake.view_enquiry"):
        charts.append(chart("Enquiries", "bar", months, [("Enquiries", monthly(Enquiry.objects.all(), "created"))]))
    return {"groups": [("People", people), ("Applications and enquiries", requests), ("Finance", finance)], "charts": charts}


def attention(user):
    """Work that is waiting, limited to what this account may view."""
    can = user.has_perm
    items = []

    def add(allowed, count, one, many, url, icon):
        if allowed and (number := count()):
            items.append({"count": number, "label": one if number == 1 else many, "url": url, "icon": icon})
    add(can("intake.view_application"), Application.objects.filter(status__in=Application.PENDING).count,
        "admission application to review", "admission applications to review", "/office/admissions/?status=open", "inbox")
    add(can("intake.view_teacherapplication"), TeacherApplication.objects.filter(status__in=TeacherApplication.PENDING).count,
        "teaching application to review", "teaching applications to review", "/office/recruitment/?status=open", "briefcase")
    add(can("intake.view_enquiry"), Enquiry.objects.filter(resolved=False).count, "enquiry to answer", "enquiries to answer", "/office/enquiries/?resolved=0", "chat")
    add(can("records.view_fee"), Fee.objects.with_totals().filter(balance_total__gt=0, due_date__lt=timezone.localdate()).count,
        "overdue fee", "overdue fees", "/office/fees/?state=overdue", "rupee")
    add(can("records.view_guardian"), Guardian.objects.filter(user__school_children__isnull=True).count,
        "parent not linked to a child", "parents not linked to a child", "/office/parents/", "users")
    return items


# (label, module, icon). Each appears only to accounts that may add that record.
SHORTCUTS = [("Add student", "students", "cap"), ("Add teacher", "teachers", "users"), ("Record payment", "payments", "receipt"), ("Post announcement", "announcements", "megaphone"),
             ("Publish news", "news", "globe"), ("Add event", "events", "calendar"), ("Add gallery photo", "gallery", "image")]


def usage_tiles():
    today = timezone.localdate()
    month = today.replace(day=1)
    logins = LoginEvent.objects.filter(success=True)
    views = PageView.objects.all()
    known = views.exclude(visitor="")
    return {
        "logins": [
            tile("Registered users", User.objects.count()), tile("Successful logins", logins.count(), "/office/sign-ins/?success=1"),
            tile("Users who have signed in", logins.values("user").distinct().count()), tile("Logins today", logins.filter(created__date=today).count()),
            tile("Logins this month", logins.filter(created__date__gte=month).count()),
            tile("Failed attempts", LoginEvent.objects.filter(success=False).count(), "/office/sign-ins/?success=0"),
            tile("Daily active users", UserActivity.objects.filter(date=today).count(), note="Signed in and used the portal today"),
            tile("Monthly active users", UserActivity.objects.filter(date__gte=month).values("user").distinct().count())],
        "visitors": [
            tile("Page views", views.count()), tile("Unique visitors", known.values("visitor").distinct().count(), note="Anonymous browsers"),
            tile("Visitors today", known.filter(date=today).values("visitor").distinct().count()),
            tile("Visitors this month", known.filter(date__gte=month).values("visitor").distinct().count())],
    }


def daily(queryset, field, value, days=30):
    """Totals for each of the last `days` days, including empty ones."""
    start = timezone.localdate() - timedelta(days=days - 1)
    is_date = queryset.model._meta.get_field(field).get_internal_type() == "DateField"
    rows = queryset.annotate(bucket=F(field) if is_date else TruncDate(field)).filter(bucket__gte=start).order_by().values("bucket").annotate(n=value)
    found = {row["bucket"]: row["n"] for row in rows}
    dates = [start + timedelta(days=i) for i in range(days)]
    return [f"{d:%d %b}" for d in dates], [found.get(d, 0) for d in dates]


def analytics():
    views, known = PageView.objects.all(), PageView.objects.exclude(visitor="")
    logins = LoginEvent.objects.filter(success=True)
    months = month_labels()
    labels, visitors = daily(known, "date", Count("visitor", distinct=True))
    _, sign_ins = daily(logins, "created", Count("pk"))
    top = lambda field, rows=views, n=10: list(rows.order_by().values_list(field).annotate(n=Count("pk")).order_by("-n")[:n])
    return {
        **usage_tiles(),
        "visitor_charts": [chart("Daily visitors", "line", labels, [("Visitors", visitors)], note="Last 30 days"),
                           chart("Monthly visitors", "bar", months, [("Visitors", monthly(known, "date", Count("visitor", distinct=True)))])],
        "login_charts": [chart("Daily logins", "line", labels, [("Logins", sign_ins)], note="Last 30 days"),
                         chart("Monthly logins", "bar", months, [("Logins", monthly(logins, "created"))])],
        "pages": top("path"), "devices": top("device"), "referrers": top("referrer", views.exclude(referrer="")),
        "roles": top("role", logins), "recent": User.objects.filter(last_login__isnull=False).order_by("-last_login")[:10],
    }
