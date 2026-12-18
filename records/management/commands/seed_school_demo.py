"""Insert a local-only, fictional school. Safe to run on every start.

Each stage runs once and is remembered in SeedMarker, so demo rows are never
duplicated, and rows the office deletes do not come back. No email is sent.
"""
import io
import re
import secrets
from datetime import date, datetime, time, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from intake.models import Application, ApplicationEvent, Enquiry, TeacherApplication
from office.models import AuditLog, SeedMarker
from office.signals import audit_paused
from publicsite.models import FAQ, Article, Event, SchoolProfile, Testimonial
from records.models import (Assignment, Attendance, Classroom, Exam, ExamPaper, Fee, FeeStructure, Grade, Guardian, Notice,
                            Payment, Result, SharedDocument, StaffMember, Student, Subject, Teacher, TeachingAssignment, Timetable)

User = get_user_model()
NAMES = ["Aarav", "Diya", "Kabir", "Meera", "Ishaan", "Anaya", "Rohan", "Tara", "Dev", "Sana"]
MORE_NAMES = ["Arjun", "Pari", "Vihaan", "Kiara", "Yash", "Navya", "Reyansh", "Ira", "Laksh", "Myra", "Om", "Zoya", "Neel", "Riya", "Ayaan", "Isha"]
# First ten math scores from StudentsPerformance.csv; see DEMO.md for provenance.
MATH_SCORES = [72, 69, 90, 47, 76, 71, 88, 40, 64, 38]

ROLES = {
    "Admissions office": {"intake": ["application", "attachment", "enquiry", "teacherapplication", "confirmation"],
                          "records": ["student", "guardian"], "view": ["classroom", "grade"]},
    "Accounts office": {"records": ["feestructure", "fee", "payment"], "view": ["student", "guardian", "gatewayorder", "grade", "classroom"]},
    "Academic office": {"records": ["grade", "classroom", "subject", "teachingassignment", "attendance", "exam", "exampaper", "result", "timetable",
                                    "assignment", "notice", "shareddocument"], "view": ["student", "teacher", "guardian"]},
    "Website editor": {"publicsite": ["article", "galleryphoto", "event", "faq", "testimonial", "schoolprofile", "contactdetails"],
                       "view": ["conversation"]},
}

CLASSES = [
    ("Classes 1 and 2", "Reading, writing and number sense through stories, songs, drawing and short activities. Children build confidence in speaking and working with others."),
    ("Classes 3 to 5", "Languages, mathematics, environmental studies, art and games. Students begin independent reading, simple projects and regular written practice."),
    ("Classes 6 to 8", "English, Hindi, mathematics, science, social science and computer skills. Practical work and projects help students connect lessons with daily life."),
]
FAQS = [
    ("How can I apply for admission?", "Open /services/apply/, fill in the student and guardian details, and attach scans if you have them. You receive a tracking reference as soon as you submit. Save it.", "admission,apply,enrol,form,join"),
    ("How can I track my application?", "Go to /services/track/ and enter your reference with the guardian email you used on the form.", "status,reference,track"),
    ("What documents are required for admission?", "Keep the birth certificate, a student photograph, the previous report card, the transfer certificate if the student is changing schools, and address proof ready. The office will confirm the exact list for your class.", "documents,papers,certificate"),
    ("What classes are available?", "The classes listed on our website are on the page /classes/. Ask the office which ones currently have seats.", "class,grade,standard,seat"),
    ("How can I apply for a teaching job?", "Open /services/teach/, complete the form and attach your resume as a PDF or Word file. You can follow the status at /services/teach/track/.", "job,career,teacher,vacancy,recruitment,resume"),
    ("What are the school fees?", "Fees depend on the class. Published fees are on /fees/. If nothing is listed there, please ask the school office.", "fee,cost,price,payment,tuition"),
    ("How do parents use the portal?", "Parents can register at /portal/register/. The office checks the details and links the child. After that, attendance, homework, results and fees are visible at /portal/.", "portal,login,account,parent,register"),
    ("I forgot my portal password. What should I do?", "Use the link on the sign-in page at /portal/forgot-password/ or contact the school office for a private link to set a new password.", "password,reset,login"),
    ("How can I contact the school?", "Send a message at /services/contact/ or see the details on /contact/.", "contact,phone,email,address,visit"),
]


def make_pdf(title, lines):
    """A one-page PDF that states clearly that it is a demo file."""
    buffer = io.BytesIO()
    page = canvas.Canvas(buffer, pagesize=A4)
    page.setFont("Helvetica-Bold", 16)
    page.drawString(60, 770, f"DEMO - {title}")
    page.setFont("Helvetica", 11)
    for i, line in enumerate(["Fictional sample document. Not a real person or record.", "", *lines]):
        page.drawString(60, 740 - i * 18, line)
    page.save()
    return ContentFile(buffer.getvalue(), name="demo.pdf")


def school_days(count):
    """The most recent weekdays before today, oldest first."""
    days, day = [], timezone.localdate()
    while len(days) < count:
        day -= timedelta(days=1)
        if day.weekday() < 6:
            days.insert(0, day)
    return days


def months_ago(months, day=12):
    today = timezone.localdate()
    index = today.year * 12 + today.month - 1 - months
    return min(date(index // 12, index % 12 + 1, day), today)


def stamp(rows_and_dates):
    """Backdate created times, which are otherwise set automatically."""
    for row, day in rows_and_dates:
        type(row).objects.filter(pk=row.pk).update(created=timezone.make_aware(datetime.combine(day, time(11, 0))))


class Command(BaseCommand):
    help = "Create fictional school records for the local demo. Finished stages are skipped."
    stages = ["cohort", "roles", "accounts", "website", "showcase", "people", "academics", "finance", "requests"]

    def handle(self, *args, **kwargs):
        self.public = not settings.DEBUG
        if self.public and settings.DEMO_DATA not in ("website", "full"):
            raise CommandError("Demo setup is available only in local development, or when DEMO_DATA is set to website or full.")
        if self.public and settings.DEMO_PASSWORD and len(settings.DEMO_PASSWORD) < 12:
            raise CommandError("DEMO_PASSWORD needs at least 12 characters.")
        stages = ["roles", "website", "showcase"] if self.public and settings.DEMO_DATA == "website" else self.stages
        self.access = settings.DATA_DIR / "demo-access.txt"
        self.password = self.find_password()
        self.today = timezone.localdate()
        if Classroom.objects.filter(name="Demo Class 8", section="Demo A").exists():
            SeedMarker.objects.get_or_create(name="cohort")  # created by an earlier version
        done = set(SeedMarker.objects.values_list("name", flat=True))
        added = []
        token = audit_paused.set(True)
        try:
            for stage in stages:
                if stage in done:
                    continue
                with transaction.atomic():
                    getattr(self, stage)()
                    SeedMarker.objects.create(name=stage)
                added.append(stage)
            if added:
                AuditLog.objects.create(action="action", model="Demo data", label=f"DEMO data added: {', '.join(added)}")
        finally:
            audit_paused.reset(token)
        self.stdout.write(f"Demo data added: {', '.join(added)}." if added else "Existing demo retained.")
        if self.public:
            return
        self.write_access()
        self.stdout.write(f"Demo sign-in details are in {self.access}")

    # ---- Access file ----
    def find_password(self):
        if self.public:  # never generated, reset or written to disk on a public server
            return settings.DEMO_PASSWORD or None
        if self.access.exists():
            match = re.search(r"password: (\S+)", self.access.read_text(encoding="utf-8"))
            if match:
                return match.group(1)
        password = secrets.token_urlsafe(15)
        for user in User.objects.filter(username__startswith="sps.demo.", password__gt="").exclude(password__startswith="!"):
            user.set_password(password)  # the old password is unknown without the file
            user.save(update_fields=["password"])
        return password

    def write_access(self):
        usable = [u.username for u in User.objects.filter(username__startswith="sps.demo.", is_active=True).order_by("username") if u.has_usable_password()]
        lines = ["LOCAL DEMO ACCOUNTS. Fictional people. Never use these on a public server.", "",
                 "Users: " + ", ".join(usable), f"Demo login password: {self.password}", "",
                 "Portal sign-in: /portal/login/    School office: /office/ (use sps.demo.admin)"]
        first = Application.objects.filter(email="demo.family1@example.test").order_by("pk").first()
        if first:
            lines += ["", f"Tracker email: {first.email}", f"Tracker reference: {first.reference}"]
        self.access.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def account(self, username, name, login=True, **extra):
        first, _, last = name.partition(" ")
        return User.objects.create_user(username, password=self.password if login else None, first_name=first, last_name=last, **extra)

    # ---- Stages ----
    def cohort(self):
        room = Classroom.objects.create(name="Demo Class 8", section="Demo A")
        maths, _ = Subject.objects.get_or_create(name="Mathematics")
        teacher = self.account("sps.demo.teacher", "Demo Teacher")
        room.teachers.add(teacher)
        Teacher.objects.create(user=teacher, employee_code="SPS-DEMO-T01", is_demo=True)
        guardian = self.account("sps.demo.parent", "Demo Guardian")
        Guardian.objects.create(user=guardian, is_demo=True)
        for i, (name, score) in enumerate(zip(NAMES, MATH_SCORES), 1):
            user = self.account(f"sps.demo.student{i:02d}", f"{name} Demo", login=i == 1)
            person = Student.objects.create(user=user, admission_number=f"SPS-DEMO-{i:03d}", classroom=room, roll_number=i, is_demo=True)
            if i == 1:
                person.guardians.add(guardian)
            Attendance.objects.create(student=person, date=self.today, status="A" if i == 4 else "P")
            Result.objects.create(student=person, subject=maths, assessment="Demo assessment", marks=score, out_of=100)
            Fee.objects.create(student=person, description="Demo activity fee", amount=250, due_date=self.today + timedelta(days=15))
        for i, status in enumerate(["received", "review", "contact", "offer"]):
            Application.objects.create(student_name=NAMES[i] + " Demo", guardian="Demo Guardian", date_of_birth="2015-04-10", grade="Demo Class 6",
                email=f"demo.family{i + 1}@example.test", phone="0000000000", address="Demo address, Orai", status=status)
        Enquiry.objects.create(kind="admission", name="Demo Guardian", email="family@example.test", message="How can I track my application?")
        TeacherApplication.objects.create(name="Demo Applicant", email="teacher@example.test", subject="English", qualification="Demo B.Ed.", experience_years=3)
        Assignment.objects.create(classroom=room, subject=maths, title="Demo worksheet", instructions="Solve five fraction addition problems.", due_date=self.today + timedelta(days=5))
        Notice.objects.create(classroom=room, title="Demo class notice", body="The fractions worksheet is available in your portal.")
        Timetable.objects.create(classroom=room, subject=maths, weekday=0, starts="09:00", ends="09:45")
        for page, title, body in [
                ("faculty", "Demo faculty · Vanya Rao", "Mathematics teacher for the sample Class 8 cohort."),
                ("news", "Demo notice · Family orientation", "A sample orientation notice for families exploring the demo."),
                ("academics", "Demo curriculum · Fractions", "Students compare fractions, simplify ratios and practise addition."),
                ("student-life", "Demo activity · Reading circle", "Students discuss a short story and share their favourite passage.")]:
            Article.objects.create(page=page, title=title, text=body, category="Demo", published=True)

    def roles(self):
        """Starter office roles. These are useful for the real school too."""
        for name, spec in ROLES.items():
            group, created = Group.objects.get_or_create(name=name)
            if not created:
                continue
            for app, models in spec.items():
                if app == "view":
                    wanted = Permission.objects.filter(codename__in=[f"view_{m}" for m in models], content_type__app_label__in=["records", "assistant"])
                else:
                    wanted = Permission.objects.filter(content_type__app_label=app, content_type__model__in=models)
                group.permissions.add(*wanted)

    def accounts(self):
        if self.public:  # a shared password must never open real records on a public server
            return
        if not User.objects.filter(username="sps.demo.admin").exists():
            self.account("sps.demo.admin", "Demo Administrator", is_staff=True, is_superuser=True)
        if not User.objects.filter(username="sps.demo.office").exists():
            clerk = self.account("sps.demo.office", "Demo Admissions Clerk", is_staff=True)
            clerk.groups.add(Group.objects.get(name="Admissions office"))

    def website(self):
        if not SchoolProfile.objects.exists():
            SchoolProfile.objects.create(
                about="Spantanz Public School is in Orai, Uttar Pradesh. We keep lessons clear, ask questions that make students think, and stay in close touch with families.\n\nThis is sample text. The school office can replace it under School profile.",
                vision="A school where every student learns with confidence, treats others with respect and leaves ready for the next step.",
                mission="To teach well every day, to notice how each student is doing, and to work with families so that no child is left behind.",
                values="Curiosity: We welcome questions and look for answers together.\nRespect: We listen, and we treat everyone fairly.\nEffort: We value steady work more than quick results.\nCare: We look after one another and the place we share.",
                strengths="Teachers who explain: Lessons move from simple examples to independent practice.\nRegular updates: Attendance, homework, results and fees are in the parent portal.\nLearning by doing: Practical work, reading and projects sit beside textbook study.\nActivities: Sport, art and cultural events give every student a place to take part.",
                principal_message="Welcome to Spantanz Public School.\n\nChildren learn best when they feel safe, when their teachers know them, and when home and school work together. That is what we try to offer each day.\n\nPlease come and visit us, ask your questions and meet our teachers.\n\nThis is a sample message. It will be replaced by the principal's own words.",
                admission_process="Apply online: Fill in the form and save your tracking reference.\nOffice review: The office checks the details and contacts you if something is missing.\nVisit the school: Bring original documents when the office asks for them.\nConfirmation: The office confirms the place and opens portal access.",
                admission_documents="Birth certificate\nStudent photograph\nPrevious report card, if any\nTransfer certificate, if changing schools\nAddress proof")
        if not FAQ.objects.exists():
            for i, (question, answer, keywords) in enumerate(FAQS, 1):
                FAQ.objects.create(question=question, answer=answer, keywords=keywords, order=i)
        for i, (name, text) in enumerate(CLASSES, 1):
            Grade.objects.get_or_create(name=name, defaults={"order": i, "description": text + "\n\nSample description. Confirm open classes with the office.", "show_on_website": True})
        for title, text in [
                ("Science laboratory", "A space for guided experiments and careful observation."), ("Library", "Story books, reference books and a quiet place to read."),
                ("Computer room", "Practice in typing, documents and safe use of the internet."), ("Playground", "Daily games and physical education.")]:
            Article.objects.create(page="facilities", title=title, text=text + " Sample entry for the school to confirm.", category="Sample", published=True)
        for offset, title, kind, text, venue in [
                (9, "Reading week", "Academic", "Students read together each morning and share a favourite book.", "Library"),
                (23, "Annual sports day", "Sports", "Races, team games and prize giving. Families are welcome.", "Playground"),
                (41, "Parent and teacher meeting", "Academic", "Meet class teachers and discuss progress.", "Classrooms"),
                (-20, "Science exhibition", "Academic", "Students showed working models and explained them to visitors.", "School hall")]:
            Event.objects.create(title=title, category=kind, description=text + "\n\nSample event.", starts_on=self.today + timedelta(days=offset), time=time(10, 0), venue=venue, published=True)
        for i, (quote, relation) in enumerate([
                ("I can see attendance and homework on my phone, so I always know how the week is going.", "Parent of a Class 8 student"),
                ("The teachers explain again when my daughter is stuck. She asks more questions now.", "Parent of a Class 6 student"),
                ("The application was simple, and I could check the status whenever I wanted.", "Parent of a new student")], 1):
            Testimonial.objects.create(quote=quote, name=f"Sample parent {i}", relation=relation, is_sample=True, published=True, order=i)
        Article.objects.create(page="news", title="Online admission form is open", text="Families can now apply online and follow the status with a reference number. Sample notice.", category="Sample", date=self.today, published=True)

    def showcase(self):
        """Labelled sample entries for the homepage. Never touches wording the school has already written."""
        profile = SchoolProfile.objects.first()
        if not profile or not profile.show_sample_notice or not Testimonial.objects.filter(is_sample=True).exists():
            return
        for name, text in {
            "announcement": "Sample announcement: campus visits can be booked through the school office.",
            "achievements": "Science exhibition (sample): Replace this with a real result, the year and the level.\nSports (sample): Replace this with a real team or student achievement.\n"
                            "Examinations (sample): Replace this with a verified board or school result.",
        }.items():
            if not getattr(profile, name):
                setattr(profile, name, text)
        profile.announcement_link = profile.announcement_link or "/contact/"
        profile.save()
        for page, rows in {
            "student-life": [("Sports and games", "Team games, athletics and daily physical education."), ("Music and singing", "Vocal practice, instruments and the morning assembly."),
                             ("Art and craft", "Drawing, colour and simple craft in every term."), ("Stage and drama", "Plays, recitation and cultural programmes.")],
            "academics": [("How lessons work", "Teachers begin with a simple example, practise it together and then set independent work."),
                          ("How progress is checked", "Class tests and term examinations show what to revise. Families see published results in the portal."),
                          ("Extra help", "Students who fall behind get short practice sessions and clear next steps.")],
        }.items():
            for title, text in rows:
                Article.objects.get_or_create(page=page, title=title, category="Sample", defaults={
                    "text": text + " Sample entry for the school to confirm.", "published": True, "priority": 1})

    def people(self):
        self.subjects()
        head = User.objects.filter(username="sps.demo.teacher").first()
        if head:
            Teacher.objects.filter(user=head, qualification="").update(qualification="M.Sc., B.Ed.", specialization="Mathematics", experience_years=9)
        staff = [("sps.demo.teacher02", "Vanya Demo Rao", "M.A., B.Ed.", "English", 6), ("sps.demo.teacher03", "Harish Demo Mehta", "M.Sc., B.Ed.", "Science", 11),
                 ("sps.demo.teacher04", "Nidhi Demo Kapoor", "M.A., B.Ed.", "Hindi and social science", 4)]
        for i, (username, name, qualification, field, years) in enumerate(staff, 2):
            user = self.account(username, name, login=i == 2)
            Teacher.objects.create(user=user, employee_code=f"SPS-DEMO-T{i:02d}", qualification=qualification, specialization=field, experience_years=years, phone="0000000000", is_demo=True)
        for i, (name, role, department) in enumerate([("Demo Librarian", "Librarian", "Library"), ("Demo Accountant", "Accountant", "Accounts"), ("Demo Caretaker", "Caretaker", "Facilities")], 1):
            StaffMember.objects.create(name=name, employee_code=f"SPS-DEMO-S{i:02d}", designation=role, department=department, phone="0000000000", email=f"demo.staff{i}@example.test", is_demo=True)
        parent = self.account("sps.demo.parent02", "Demo Parent Two", login=False)
        Guardian.objects.create(user=parent, phone="0000000000", is_demo=True)
        for n, grade_name in enumerate(["Demo Class 6", "Demo Class 7"]):
            grade, _ = Grade.objects.get_or_create(name=grade_name)
            room, _ = Classroom.objects.get_or_create(name=grade_name, section="Demo A", defaults={"grade": grade})
            room.teachers.add(User.objects.get(username=f"sps.demo.teacher0{n + 2}"))
            for i, name in enumerate(MORE_NAMES[n * 8:n * 8 + 8], 1):
                number = 10 + n * 8 + i
                person = Student.objects.create(user=self.account(f"sps.demo.student{number:02d}", f"{name} Demo", login=False), classroom=room, roll_number=i,
                    admission_number=f"SPS-DEMO-{number:03d}", admitted_on=months_ago((number * 5) % 14), gender="F" if i % 2 == 0 else "M", is_demo=True)
                if i == 1:
                    person.guardians.add(parent)
        for i, person in enumerate(Student.objects.filter(is_demo=True, roll_number=None).order_by("admission_number"), 1):
            person.roll_number = i
            person.save(update_fields=["roll_number"])
        for i, person in enumerate(Student.objects.filter(is_demo=True, classroom__name="Demo Class 8").order_by("pk")):
            Student.objects.filter(pk=person.pk).update(admitted_on=months_ago(i % 7 + 4))

    def subjects(self):
        return {name: Subject.objects.get_or_create(name=name)[0] for name in ["Mathematics", "English", "Science", "Hindi", "Social Science"]}

    def academics(self):
        subjects = self.subjects()
        rooms = list(Classroom.objects.filter(name__startswith="Demo Class").order_by("name"))
        teachers = {"Mathematics": "sps.demo.teacher", "English": "sps.demo.teacher02", "Science": "sps.demo.teacher03", "Hindi": "sps.demo.teacher04", "Social Science": "sps.demo.teacher04"}
        teachers = {subject: User.objects.filter(username=username).first() for subject, username in teachers.items()}
        names, slots = list(subjects), [(time(9), time(9, 45)), (time(9, 50), time(10, 35)), (time(11), time(11, 45)), (time(11, 50), time(12, 35))]
        for r, room in enumerate(rooms):
            for name, teacher in teachers.items():
                if teacher:
                    TeachingAssignment.objects.get_or_create(teacher=teacher, classroom=room, subject=subjects[name])
            for day in range(6):
                for s, (start, end) in enumerate(slots):
                    # Rooms are offset so that no teacher is in two places at once.
                    name = names[(s + day + r) % 4]
                    row = Timetable(classroom=room, subject=subjects[name], weekday=day, starts=start, ends=end, teacher=teachers[name], room=f"{r + 6}A")
                    clash = Timetable.objects.filter(weekday=day, starts__lt=end, ends__gt=start)
                    if not clash.filter(classroom=room).exists() and not clash.filter(teacher=row.teacher).exists():
                        row.save()
        people = list(Student.objects.filter(is_demo=True, classroom__in=rooms).select_related("classroom").order_by("pk"))
        rows = []
        for d, day in enumerate(school_days(24)):
            for i, person in enumerate(people):
                roll = (i * 7 + d * 11) % 23
                rows.append(Attendance(student=person, date=day, status="A" if roll in (3, 14) else "L" if roll == 9 else "P"))
        Attendance.objects.bulk_create(rows, ignore_conflicts=True)
        half = Exam.objects.create(name=f"Demo Half-yearly {self.today.year}", starts_on=self.today - timedelta(days=45), ends_on=self.today - timedelta(days=40), published=True)
        final = Exam.objects.create(name=f"Demo Annual {self.today.year + 1}", starts_on=self.today + timedelta(days=30), ends_on=self.today + timedelta(days=36))
        for room in rooms:
            for s, name in enumerate(names):
                old = ExamPaper.objects.create(exam=half, classroom=room, subject=subjects[name], date=half.starts_on + timedelta(days=s), starts=time(9), ends=time(12), room="Hall")
                ExamPaper.objects.create(exam=final, classroom=room, subject=subjects[name], date=final.starts_on + timedelta(days=s), starts=time(9), ends=time(12), room="Hall")
                Result.objects.bulk_create([Result(student=p, paper=old, subject=old.subject, assessment=half.name, out_of=100, marks=44 + (i * 13 + s * 17) % 53,
                    remarks="Keep practising" if (i * 13 + s * 17) % 53 < 12 else "") for i, p in enumerate(people) if p.classroom_id == room.pk])
            Assignment.objects.create(classroom=room, subject=subjects["Science"], title="Demo: label the parts of a plant", kind="homework", instructions="Draw a plant in your notebook and label the root, stem, leaf and flower.", due_date=self.today + timedelta(days=3))
            Assignment.objects.create(classroom=room, subject=subjects["English"], title="Demo: a letter to a friend", kind="assignment", instructions="Write a letter of about 150 words describing your school day.", due_date=self.today + timedelta(days=8))
        Notice.objects.create(title="Demo: library books", body="Please return library books by the end of this week. Sample announcement.", audience="families")
        Notice.objects.create(title="Demo: staff meeting", body="Teachers meet in the staff room after the last period on Friday. Sample announcement.", audience="teachers")
        document = SharedDocument(title="Demo: sample syllabus")
        document.file.save("demo-syllabus.pdf", make_pdf("Sample syllabus", ["Mathematics: fractions, ratios, algebra", "Science: plants, light, materials"]))

    def finance(self):
        people = list(Student.objects.filter(is_demo=True).order_by("pk"))
        tuition = FeeStructure.objects.create(name="Demo tuition fee", amount=1200, frequency="monthly")
        FeeStructure.objects.create(name="Demo examination fee", amount=400, frequency="yearly")
        for back in range(5, -1, -1):
            due = months_ago(back, 10)
            for i, person in enumerate(people):
                fee = Fee.objects.create(student=person, description=f"Demo tuition fee, {due:%B %Y}", amount=1200, due_date=due, structure=tuition)
                skip = (i + back) % 9
                if skip == 0 or (back == 0 and i % 3 == 0):
                    continue
                Payment.objects.create(fee=fee, amount=600 if skip == 4 else 1200, received=min(due + timedelta(days=i % 6), self.today), mode=Payment.Mode.DEMO)

    def requests(self):
        dated = []
        statuses = ["received", "review", "correction", "approved", "rejected", "offer", "received", "approved", "closed", "review"]
        for i, status in enumerate(statuses):
            day = months_ago(i, 5 + i)
            item = Application.objects.create(student_name=f"{MORE_NAMES[i]} DemoApplicant", guardian=f"Demo Guardian {i + 5}", date_of_birth=date(2014 + i % 5, i % 12 + 1, 9), grade=CLASSES[i % 3][0],
                email=f"demo.applicant{i + 1}@example.test", phone="0000000000", address="Demo address, Orai", status=status, gender="Female" if i % 2 else "Male",
                applicant_message="Please upload a clearer copy of the birth certificate." if status == "correction" else "")
            dated += [(item, day), (ApplicationEvent.objects.create(application=item, title="Application received", public=True), day)]
            if status != "received":
                ApplicationEvent.objects.create(application=item, title=f"Status: {item.get_status_display()}", note=item.applicant_message, public=True)
        for i in range(8):
            dated.append((Enquiry.objects.create(kind="admission" if i % 2 else "contact", name=f"Demo Visitor {i + 1}", email=f"demo.visitor{i + 1}@example.test",
                message="Sample enquiry: may we visit the school this week?", resolved=i > 2), months_ago(i, 8)))
        jobs = [("Demo Candidate One", "English", "M.A., B.Ed.", 5, "review"), ("Demo Candidate Two", "Science", "M.Sc., B.Ed.", 8, "shortlisted"),
                ("Demo Candidate Three", "Mathematics", "B.Sc., B.Ed.", 2, "interview"), ("Demo Candidate Four", "Hindi", "M.A.", 12, "rejected")]
        for i, (name, subject, qualification, years, status) in enumerate(jobs, 1):
            item = TeacherApplication(name=name, email=f"demo.candidate{i}@example.test", phone="0000000000", address="Demo address, Orai", date_of_birth=date(1985 + i, 3, 14),
                subject=subject, qualification=qualification, specialization=subject, experience_years=years, classes="Classes 6 to 8", status=status, statement="Sample cover letter for the demo.")
            if status == "interview":
                item.interview_at = timezone.make_aware(datetime.combine(self.today + timedelta(days=6), time(11, 30)))
                item.interview_place = "School office"
            item.resume.save("demo-resume.pdf", make_pdf("Sample resume", [name, f"{qualification}, {years} years of experience"]), save=False)
            item.save()
            dated += [(item, months_ago(i - 1, 6)), (ApplicationEvent.objects.create(teacher_application=item, title="Application received", public=True), months_ago(i - 1, 6))]
            ApplicationEvent.objects.create(teacher_application=item, title=f"Status: {item.get_status_display()}", public=True)
        stamp(dated)
