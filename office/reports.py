"""School reports. Every figure is counted from saved records when the page opens."""
from dataclasses import dataclass
from datetime import date, timedelta

from django.db.models import Avg, Count, F, Max, Q, Sum
from django.utils import timezone

from intake.models import Application
from publicsite.models import Event
from records.models import Assignment, Attendance, Classroom, Exam, Fee, Payment, Result, Student, Teacher, Timetable
from .stats import chart, rupees, tile

LOW_ATTENDANCE = 75
PRESENT, ABSENT, LEAVE = (Count("pk", filter=Q(status=s)) for s in "PAL")


def percent(part, whole):
    return round(float(part or 0) / float(whole) * 100, 1) if whole else None


def show(value, unit="%"):
    return "Not recorded" if value is None else f"{value}{unit}"


def in_section(rows, path, room):
    return rows.filter(**{path: room}) if room else rows


def sections(room):
    rows = Classroom.objects.select_related("grade").annotate(strength=Count("students", filter=Q(students__status="active"))).order_by("grade__order", "name", "section", "pk")
    return rows.filter(pk=room.pk) if room else rows


# ---- Reports --------------------------------------------------------------
# Each returns column headings, rows and an optional chart.

def attendance_by_section(start, end, room, exam):
    marks = Attendance.objects.filter(date__range=(start, end))
    counted = {row["student__classroom"]: row for row in marks.order_by().values("student__classroom").annotate(
        total=Count("pk"), present=PRESENT, absent=ABSENT, leave=LEAVE, days=Count("date", distinct=True))}
    rows, labels, values = [], [], []
    for item in sections(room):
        row = counted.get(item.pk, {"total": 0, "present": 0, "absent": 0, "leave": 0, "days": 0})
        rate = percent(row["present"], row["total"])
        rows.append([item, item.strength, row["days"], show(rate), row["absent"], row["leave"]])
        if rate is not None:
            labels.append(str(item))
            values.append(rate)
    return (["Section", "Students", "Days marked", "Attendance", "Absences", "On leave"], rows,
            chart("Attendance by section", "bar", labels, [("Present", values)], unit="%", axis="Section"))


def low_attendance(start, end, room, exam):
    marks = in_section(Attendance.objects.filter(date__range=(start, end), student__status="active"), "student__classroom", room)
    counted = {row["student"]: row for row in marks.order_by().values("student").annotate(total=Count("pk"), present=PRESENT, absent=ABSENT)}
    low = {pk: percent(row["present"], row["total"]) for pk, row in counted.items() if row["present"] * 100 < LOW_ATTENDANCE * row["total"]}
    people = Student.objects.filter(pk__in=low).select_related("user", "classroom")
    rows = [[p, p.admission_number, p.classroom, counted[p.pk]["total"], counted[p.pk]["absent"], f"{low[p.pk]}%"] for p in sorted(people, key=lambda p: low[p.pk])]
    return ["Student", "Admission no.", "Section", "Days marked", "Absences", "Attendance"], rows, None


def exam_performance(start, end, room, exam):
    columns = ["Section", "Subject", "Marks entered", "Average", "Highest", "Passed", "Pass rate"]
    if not exam:
        return columns, [], None
    papers = in_section(exam.papers.all(), "classroom", room).select_related("classroom", "subject").annotate(
        entered=Count("results", distinct=True), average=Avg("results__marks"), best=Max("results__marks"),
        passed=Count("results", filter=Q(results__marks__gte=F("pass_marks")), distinct=True)).order_by("classroom__name", "classroom__section", "subject__name")
    rows, subjects = [], {}
    for p in papers:
        average = percent(p.average, p.max_marks) if p.entered else None
        rows.append([p.classroom, p.subject, p.entered, show(average), f"{p.best.normalize():f} of {p.max_marks.normalize():f}" if p.entered else "Not recorded",
                     p.passed, show(percent(p.passed, p.entered))])
        if average is not None:
            subjects.setdefault(str(p.subject), []).append((average, p.entered))
    values = [round(sum(a * n for a, n in found) / sum(n for _, n in found), 1) for found in subjects.values()]
    return columns, rows, chart("Average marks by subject", "bar", list(subjects), [("Average", values)], unit="%", axis="Subject")


def fees_by_section(start, end, room, exam):
    today = timezone.localdate()
    fees = in_section(Fee.objects.filter(due_date__range=(start, end)), "student__classroom", room)
    charged = {r["student__classroom"]: r["n"] for r in fees.order_by().values("student__classroom").annotate(n=Sum("amount"))}
    paid = {}
    for row in Payment.objects.filter(fee__in=fees).order_by().values("fee__student__classroom", "mode").annotate(n=Sum("amount")):
        slot = paid.setdefault(row["fee__student__classroom"], [0, 0])
        slot[row["mode"] == Payment.Mode.DEMO] += row["n"]
    late = {}
    for row in fees.with_totals().filter(balance_total__gt=0, due_date__lt=today).values_list("student__classroom", "balance_total"):
        late[row[0]] = late.get(row[0], 0) + row[1]
    rows, labels, series = [], [], ([], [])
    totals = [0] * 5
    for item in sections(room):
        bill, (real, demo) = charged.get(item.pk, 0), paid.get(item.pk, (0, 0))
        figures = [bill, real, demo, bill - real - demo, late.get(item.pk, 0)]
        totals = [a + b for a, b in zip(totals, figures)]
        rows.append([item, *map(rupees, figures), show(percent(real + demo, bill))])
        if bill:
            labels.append(str(item))
            series[0].append(float(real + demo))
            series[1].append(float(bill - real - demo))
    if len(rows) > 1:
        rows.append(["All sections", *map(rupees, totals), show(percent(totals[1] + totals[2], totals[0]))])
    return (["Section", "Charged", "Received", "Demo payments", "Outstanding", "Overdue", "Cleared"], rows,
            chart("Fees by section", "bar", labels, [("Cleared", series[0]), ("Outstanding", series[1])], unit="₹", axis="Section"))


def teacher_activity(start, end, room, exam):
    periods = dict(Timetable.objects.filter(teacher__isnull=False).order_by().values_list("teacher").annotate(n=Count("pk")))
    homework = dict(Assignment.objects.filter(created__date__range=(start, end), created_by__isnull=False).order_by().values_list("created_by").annotate(n=Count("pk")))
    teachers = Teacher.objects.filter(user__is_active=True).select_related("user").prefetch_related("user__assigned_classrooms", "user__teaching__classroom")
    rows = []
    for t in teachers:
        lead = {r.pk: r for r in t.user.assigned_classrooms.all()}
        taught = {**lead, **{a.classroom_id: a.classroom for a in t.user.teaching.all()}}
        if room and room.pk not in taught:
            continue
        rows.append([t, t.employee_code, ", ".join(map(str, lead.values())) or "None", len(taught), periods.get(t.user_id, 0), homework.get(t.user_id, 0)])
    return ["Teacher", "Code", "Class teacher of", "Sections taught", "Periods a week", "Homework set"], rows, None


def admissions_by_class(start, end, room, exam):
    found = Application.objects.filter(created__date__range=(start, end)).order_by("grade").values("grade").annotate(
        total=Count("pk"), pending=Count("pk", filter=Q(status__in=Application.PENDING)), accepted=Count("pk", filter=Q(status__in=Application.ACCEPTED)),
        admitted=Count("pk", filter=Q(status="admitted")), rejected=Count("pk", filter=Q(status="rejected")))
    rows = [[r["grade"], r["total"], r["pending"], r["accepted"], r["admitted"], r["rejected"]] for r in found]
    return (["Class", "Applications", "Pending", "Approved", "Admitted", "Rejected"], rows,
            chart("Applications by class", "bar", [r[0] for r in rows], [("Applications", [r[1] for r in rows])], axis="Class"))


@dataclass
class Report:
    slug: str
    title: str
    icon: str
    help: str
    build: callable
    perms: tuple
    span: str = "month"  # "month", "year" or "" when dates do not apply
    by_section: bool = True
    by_exam: bool = False

    def allows(self, user):
        return user.is_active and user.is_staff and user.has_perms(self.perms)


REPORTS = {report.slug: report for report in [
    Report("attendance", "Attendance by section", "check", "Present marks as a share of all marks. Leave counts as not present.", attendance_by_section, ("records.view_attendance", "records.view_classroom")),
    Report("low-attendance", f"Attendance below {LOW_ATTENDANCE}%", "users", "Active students who need follow-up, lowest first.", low_attendance, ("records.view_attendance", "records.view_student")),
    Report("exams", "Examination performance", "chart", "Includes results that families cannot see yet.", exam_performance, ("records.view_result", "records.view_exam", "records.view_exampaper"), span="", by_exam=True),
    Report("fees", "Fee collection", "rupee", "Fees due in these dates. Demo payments are fictional and are shown separately.", fees_by_section, ("records.view_fee", "records.view_payment"), span="year"),
    Report("teachers", "Teacher workload", "briefcase", "Homework is counted for the teacher who set it in the portal.", teacher_activity, ("records.view_teacher", "records.view_timetable", "records.view_assignment")),
    Report("admissions", "Admissions by class", "inbox", "Applications received in these dates. Approved includes admitted.", admissions_by_class, ("intake.view_application",), span="year", by_section=False),
]}


def allowed_reports(user):
    return [report for report in REPORTS.values() if report.allows(user)]


def default_start(span):
    """Thirty days, or the school year that begins on 1 April."""
    today = timezone.localdate()
    return today - timedelta(days=29) if span != "year" else date(today.year - (today.month < 4), 4, 1)


# ---- Principal's dashboard -------------------------------------------------

LEADERSHIP = ("records.view_student", "records.view_attendance", "records.view_result", "records.view_fee", "records.view_classroom")


def leadership(user):
    """School-wide figures for today, one line per section. None for accounts that may not see all of it."""
    if not user.has_perms(LEADERSHIP):
        return None
    today = timezone.localdate()
    month = attendance_rates(today - timedelta(days=29), today)
    now = {r["student__classroom"]: r for r in Attendance.objects.filter(date=today).order_by().values("student__classroom").annotate(total=Count("pk"), present=PRESENT, absent=ABSENT)}
    exam = Exam.objects.filter(published=True, papers__results__isnull=False).order_by("-starts_on").first()
    marks = {r["student__classroom"]: percent(r["got"], r["total"]) for r in Result.objects.filter(paper__exam=exam).order_by().values("student__classroom").annotate(
        got=Sum("marks"), total=Sum("out_of"))} if exam else {}
    owed = {}
    for room, balance in Fee.objects.with_totals().filter(balance_total__gt=0, due_date__lt=today).values_list("student__classroom", "balance_total"):
        owed[room] = owed.get(room, 0) + balance
    rows, waiting = [], []
    for room in sections(None).prefetch_related("teachers"):
        day = now.get(room.pk)
        if room.strength and not day:
            waiting.append(room)
        rows.append({"room": room, "teachers": ", ".join(u.get_full_name() or u.username for u in room.teachers.all()) or "Not assigned", "strength": room.strength,
                     "today": f"{day['present']} of {day['total']}" if day else "Not taken", "taken": bool(day), "month": month.get(room.pk),
                     "marks": marks.get(room.pk), "overdue": rupees(owed.get(room.pk, 0))})
    absent = Attendance.objects.filter(date=today, status="A").select_related("student__user", "student__classroom")
    low = len(low_attendance(today - timedelta(days=29), today, None, None)[1])
    return {"rows": rows, "exam": exam, "absent": absent[:8], "absent_count": absent.count(), "waiting": waiting,
            "tiles": [tile("Attendance taken today", f"{len(now)} of {len(now) + len(waiting)}", "/office/reports/attendance/", "Sections with students"),
                      tile("Absent today", absent.count(), f"/office/attendance/?status=A&from={today}&to={today}"),
                      tile(f"Below {LOW_ATTENDANCE}% attendance", low, "/office/reports/low-attendance/", "Students, last 30 days"),
                      tile("Upcoming exams", Exam.objects.filter(ends_on__gte=today).count(), "/office/exams/")],
            "events": Event.objects.filter(published=True, starts_on__gte=today).order_by("starts_on")[:5],
            "exams": Exam.objects.filter(ends_on__gte=today).order_by("starts_on")[:3]}


def attendance_rates(start, end):
    rows = Attendance.objects.filter(date__range=(start, end)).order_by().values("student__classroom").annotate(total=Count("pk"), present=PRESENT)
    return {r["student__classroom"]: percent(r["present"], r["total"]) for r in rows}
