"""Builds a complete fictional school: 500 students, 30 teachers and 350 parents with connected records.

Every name, number and mark is generated here. Nothing is copied from a real person or a public dataset.
Email addresses end in example.test, which cannot exist, and phone numbers start with 5, which no Indian mobile number does.
"""
import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import make_password
from django.contrib.auth.models import Group
from django.utils import timezone

from intake.models import Application, ApplicationEvent, Enquiry, TeacherApplication
from intake.notifications import DEMO_LOGIN_DOMAIN
from office.models import Notification
from office.roles import PRINCIPAL
from publicsite.models import Event
from .management.commands.seed_school_demo import Command as SampleWebsite
from .management.commands.seed_school_demo import make_pdf
from .models import (Assignment, Attendance, Classroom, Document, Exam, ExamPaper, Fee, FeeStructure, Grade, Guardian, Notice, Payment, Result, SharedDocument,
                     StaffMember, Student, Subject, Teacher, TeachingAssignment, Timetable)

User = get_user_model()
BOYS = ("Aarav Vivaan Aditya Vihaan Arjun Reyansh Ayaan Krishna Ishaan Shaurya Atharv Dhruv Kabir Ritvik Aarush Kian Darsh Veer Samar Yash Harsh Rudra Parth Aryan Nikhil Rohan Kunal "
        "Siddharth Tanmay Utkarsh Ansh Lakshya Faizan Zaid Arman Imran Gurpreet Manav Om Pranav").split()
GIRLS = ("Aadhya Ananya Diya Saanvi Aarohi Pari Anika Navya Myra Ira Kavya Riya Ishita Shreya Tanvi Khushi Nandini Vaishnavi Pooja Sneha Aditi Mahi Prisha Jhanvi Siya Avni Ridhi Trisha "
         "Zoya Sana Alina Ayesha Simran Harleen Meher Gauri Radhika Palak Anvi Charvi").split()
FATHERS = ("Rajesh Sanjay Manoj Anil Sunil Vinod Ramesh Dinesh Mahesh Rakesh Ashok Vijay Ajay Pankaj Alok Deepak Sandeep Pradeep Naveen Arvind Santosh Umesh Brijesh Kamlesh Rajeev Sudhir "
           "Akhilesh Awadhesh Shailendra Dharmendra").split()
MOTHERS = ("Sunita Anita Rekha Kavita Seema Neelam Poonam Sarita Geeta Meena Shalini Archana Vandana Manju Kiran Usha Sangeeta Preeti Renu Mamta Jyoti Rashmi Nisha Babita Kusum Madhuri "
           "Sadhna Pushpa Alka Vineeta").split()
SURNAMES = ("Sharma Verma Gupta Yadav Singh Mishra Tiwari Pandey Dwivedi Shukla Awasthi Trivedi Srivastava Saxena Agarwal Jain Kushwaha Patel Rajput Chaurasia Soni Gautam Niranjan Parihar "
            "Sengar Bajpai Dixit Nigam Khare Rathore").split()
MUSLIM_FIRST, MUSLIM_LAST = {"Faizan", "Zaid", "Arman", "Imran", "Zoya", "Sana", "Alina", "Ayesha"}, ["Khan", "Ansari", "Siddiqui", "Qureshi"]
SIKH_FIRST = {"Gurpreet", "Simran", "Harleen"}
AREAS = ["Rajendra Nagar", "Patel Nagar", "Station Road", "Jail Road", "Umrarkhera", "Tulsi Nagar", "Ramnagar", "Gandhi Nagar", "Shanti Nagar", "Kalpi Road"]
JOBS = ["Farmer", "Shop owner", "Government service", "Bank employee", "Teacher", "Engineer", "Homemaker", "Doctor", "Driver", "Tailor", "Accountant", "Electrician", "Business"]

LEVELS = ["Nursery", "LKG", "UKG"] + [f"Class {n}" for n in range(1, 13)]
SECTIONS = {"Nursery": "A", "LKG": "A", "UKG": "A", "Class 1": "AB", "Class 2": "A", "Class 3": "AB", "Class 4": "A", "Class 5": "AB", "Class 6": "ABC", "Class 7": "AB", "Class 8": "ABC",
            "Class 9": "AB", "Class 10": "AB", "Class 11": "A", "Class 12": "A"}
EARLY, JUNIOR, SENIOR = LEVELS[:3], LEVELS[3:8], LEVELS[13:]
WEEKLY = {  # lessons a week for each subject
    "early": {"English": 6, "Hindi": 6, "Mathematics": 6, "Rhymes and Stories": 4, "Art": 3, "Games": 2},
    "junior": {"English": 6, "Hindi": 6, "Mathematics": 6, "Environmental Studies": 4, "Art": 3, "Games": 2},
    "middle": {"English": 6, "Hindi": 5, "Mathematics": 6, "Science": 6, "Social Science": 5, "Computer Science": 3, "Games": 2},
    "senior": {"English": 6, "Physics": 7, "Chemistry": 7, "Mathematics": 7, "Computer Science": 4, "Games": 2},
}
NO_EXAM = {"Art", "Games"}
# Subject teachers for Classes 6 to 12. The eleven class teachers of the younger sections teach every subject there.
SPECIALISTS = [("Mathematics", 3, "M.Sc., B.Ed."), ("English", 3, "M.A., B.Ed."), ("Hindi", 3, "M.A., B.Ed."), ("Science", 3, "M.Sc., B.Ed."), ("Social Science", 2, "M.A., B.Ed."),
               ("Physics", 1, "M.Sc., B.Ed."), ("Chemistry", 1, "M.Sc., B.Ed."), ("Computer Science", 2, "MCA"), ("Games", 1, "M.P.Ed.")]
PERIODS = [time(8), time(8, 45), time(9, 30), time(10, 45), time(11, 30), time(12, 15)]
SLOTS = [(day, period) for day in range(5) for period in range(6)] + [(5, period) for period in range(3)]
JUNIOR_SLOTS = [(day, period) for day in range(5) for period in range(5)] + [(5, period) for period in range(2)]
TUITION = {"early": 1800, "junior": 2200, "middle": 2700, "senior": 3500}
FIXED_HOLIDAYS = {(1, 26): "Republic Day", (8, 15): "Independence Day", (10, 2): "Gandhi Jayanti", (12, 25): "Christmas Day"}
MOVING_HOLIDAYS = {date(2026, 10, 20): "Dussehra", date(2026, 11, 8): "Diwali", date(2026, 11, 9): "Govardhan Puja", date(2026, 11, 24): "Guru Nanak Jayanti", date(2027, 3, 22): "Holi"}
HOMEWORK = {
    "Mathematics": [("Practice set: fractions and decimals", "Solve questions 1 to 10 and show each step."), ("Word problems", "Solve six word problems. Write what is given and what you need to find."), ("Revision worksheet", "Complete the worksheet and check your answers by estimating.")],
    "English": [("Letter to a friend", "Write about 120 words describing your school day."), ("Reading comprehension", "Read the passage and answer the five questions in full sentences."), ("Grammar: tenses", "Rewrite the ten sentences in the past tense.")],
    "Hindi": [("Nibandh lekhan", "Write one page about your favourite festival."), ("Shabdarth", "Learn the new words of the chapter and use each in a sentence."), ("Vyakaran abhyas", "Complete the grammar exercise on nouns and pronouns.")],
    "Science": [("Parts of a plant", "Draw a plant, label its parts and write what each part does."), ("Observation diary", "Note the weather for five days and describe one pattern."), ("Light and shadows", "Answer the chapter questions and draw one ray diagram.")],
    "Social Science": [("Map work", "Mark the main rivers and five state capitals on the outline map."), ("Our local government", "List the duties of a nagar palika and give one example of each.")],
    "Environmental Studies": [("Save water", "List six ways your family can save water."), ("My neighbourhood", "Draw a simple map of your street and label four places.")],
    "Physics": [("Numerical practice", "Solve the eight numerical questions on motion."), ("Ray diagrams", "Draw the four cases for a convex lens.")],
    "Chemistry": [("Balancing equations", "Balance the twelve equations."), ("Periodic trends", "Explain two trends with examples.")],
    "Computer Science": [("Simple program", "Write a program that prints a multiplication table."), ("Safe use of the internet", "Write six rules for staying safe online.")],
    "Rhymes and Stories": [("Learn a rhyme", "Practise this week's rhyme at home.")],
}


def session_of(day):
    year = day.year if day.month >= 4 else day.year - 1
    return f"{year}-{(year + 1) % 100:02d}"


def holiday(day):
    return MOVING_HOLIDAYS.get(day) or FIXED_HOLIDAYS.get((day.month, day.day))


def school_day(day):
    return day.weekday() < 6 and not holiday(day)


def next_school_day(day):
    while not school_day(day):
        day += timedelta(days=1)
    return day


def month_start(today, back):
    index = today.year * 12 + today.month - 1 - back
    return date(index // 12, index % 12 + 1, 1)


def at(day, hour=11, minute=0):
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


def band(level):
    return "early" if level in EARLY else "junior" if level in JUNIOR else "senior" if level in SENIOR else "middle"


def colour_lessons(lessons, slots):
    """Give every (section, teacher) lesson a slot so that nobody is in two places at once.

    This is edge colouring of a bipartite graph. It always succeeds while no section or teacher has more lessons than slots.
    """
    section_at, teacher_at, result = defaultdict(dict), defaultdict(dict), {}

    def free(table):
        return next(slot for slot in range(slots) if slot not in table)
    for number, (section, teacher) in enumerate(lessons):
        a, b = free(section_at[section]), free(teacher_at[teacher])
        if a != b:
            # Swap slots a and b along the chain that starts at the teacher, which frees slot a for the teacher as well.
            chain, node, table, slot = [], teacher, teacher_at, a
            while slot in table[node]:
                edge = table[node][slot]
                chain.append(edge)
                node = lessons[edge][0] if table is teacher_at else lessons[edge][1]
                table, slot = (section_at if table is teacher_at else teacher_at), (b if slot == a else a)
            for edge in chain:
                del section_at[lessons[edge][0]][result[edge]], teacher_at[lessons[edge][1]][result[edge]]
            for edge in chain:
                result[edge] = b if result[edge] == a else a
                section_at[lessons[edge][0]][result[edge]] = teacher_at[lessons[edge][1]][result[edge]] = edge
        section_at[section][a] = teacher_at[teacher][a] = number
        result[number] = a
    return result


class DemoSchool:
    LOGINS = [("demo.principal", "Principal"), ("demo.admin", "Administrator"), ("demo.teacher", "Teacher"), ("demo.student", "Student"), ("demo.parent", "Parent")]

    def __init__(self, passwords, with_admin=True):
        """`passwords` maps a sign-in name to its password. Every other account is created without one."""
        self.rng = random.Random(20261218)
        self.today = timezone.localdate()
        self.passwords, self.with_admin = passwords, with_admin
        self.year = int(session_of(self.today)[:4])
        self.phones = 0

    def build(self):
        self.website()
        self.staff_accounts()
        self.classes()
        self.teachers()
        self.families()
        self.timetable()
        self.calendar()
        self.attendance()
        self.exams()
        self.homework()
        self.fees()
        self.admissions()
        self.notices()
        self.notifications()

    # ---- Helpers ----
    def person(self, username, first, last, email="", **extra):
        password = self.passwords.get(username)
        return User(username=username, first_name=first, last_name=last, email=email, password=make_password(password), **extra)

    def next_phone(self):
        self.phones += 1
        return f"+91 5{5000 + self.phones // 100000:04d} {self.phones % 100000:05d}"

    def login_email(self, username):
        return f"{username.removeprefix('demo.')}@{DEMO_LOGIN_DOMAIN}"

    # ---- Stages ----
    def website(self):
        """Reuse the labelled sample wording, unless this site already has it."""
        from office.models import SeedMarker
        sample = SampleWebsite()
        sample.public, sample.today, sample.classes = False, self.today, []
        for stage in ("website", "showcase"):
            if not SeedMarker.objects.filter(name=stage).exists():
                getattr(sample, stage)()
                SeedMarker.objects.create(name=stage)

    def staff_accounts(self):
        head = self.person("demo.principal", "Meenakshi", "Trivedi", self.login_email("demo.principal"), is_staff=True)
        head.save()
        head.groups.add(*Group.objects.filter(name=PRINCIPAL))
        self.head, self.admin = head, None
        if self.with_admin:
            self.admin = self.person("demo.admin", "Harish", "Nigam", self.login_email("demo.admin"), is_staff=True, is_superuser=True)
            self.admin.save()
        roles = [("Librarian", "Library"), ("Accountant", "Accounts"), ("Admissions officer", "Office"), ("Office assistant", "Office"), ("Laboratory assistant", "Science"), ("Computer laboratory assistant", "Computers"),
                 ("Nurse", "Health"), ("Counsellor", "Student support"), ("Transport in-charge", "Transport"), ("Bus driver", "Transport"), ("Security guard", "Security"), ("Gardener", "Grounds")]
        StaffMember.objects.bulk_create([StaffMember(name=f"{self.rng.choice(FATHERS if i % 2 else MOTHERS)} {self.rng.choice(SURNAMES)}", employee_code=f"DEMO-S{i:02d}", designation=role, department=department,
            phone=self.next_phone(), email=f"staff{i:02d}@example.test", joined_on=date(self.year - 1 - i % 8, 4, 1 + i), is_demo=True) for i, (role, department) in enumerate(roles, 1)])

    def classes(self):
        self.subjects = {name: Subject.objects.get_or_create(name=name)[0] for name in dict.fromkeys(name for week in WEEKLY.values() for name in week)}
        about = {"early": "Stories, songs, drawing and play build speech, number sense and friendship.", "junior": "Children read, write and solve simple problems every day, and learn about the world around them.",
                 "middle": "Students study languages, mathematics, science, social science and computers with practical work.", "senior": "The science stream covers physics, chemistry, mathematics, English and computer science."}
        self.rooms, self.level_of = [], {}
        for order, level in enumerate(LEVELS, 1):
            grade, _ = Grade.objects.get_or_create(name=level, defaults={"order": order, "description": about[band(level)] + "\n\nSample description.", "show_on_website": True})
            for letter in SECTIONS[level]:
                room, _ = Classroom.objects.get_or_create(name=level, section=letter, defaults={"grade": grade, "capacity": 30})
                self.rooms.append(room)
                self.level_of[room.pk] = level
        self.room = {str(room): room for room in self.rooms}
        self.showcase = self.room["Class 8 · A"]

    def teachers(self):
        """Eleven class teachers for the younger sections and nineteen subject teachers."""
        young = [room for room in self.rooms if band(self.level_of[room.pk]) in ("early", "junior")]
        older = [room for room in self.rooms if room not in young]
        posts = [("Primary teaching", "B.A., D.El.Ed.")] * len(young) + [(name, degree) for name, count, degree in SPECIALISTS for _ in range(count)]
        users, names = [], set()
        for i, (field, _) in enumerate(posts, 1):
            woman = i % 3 != 0
            while True:
                name = (self.rng.choice(MOTHERS if woman else FATHERS), self.rng.choice(SURNAMES))
                if name not in names:
                    names.add(name)
                    break
            show = field == "Mathematics" and not any(u.username == "demo.teacher" for u in users)
            username = "demo.teacher" if show else f"demo.t{i:02d}"
            users.append(self.person(username, *name, self.login_email(username) if show else f"{name[0]}.{name[1]}.t{i:02d}@example.test".lower()))
        User.objects.bulk_create(users)
        Teacher.objects.bulk_create([Teacher(user=user, employee_code=f"DEMO-T{i:02d}", phone=self.next_phone(), qualification=degree, specialization=field, experience_years=self.rng.randint(2, 22),
            address=f"{self.rng.choice(AREAS)}, Orai", joined_on=date(self.year - self.rng.randint(1, 9), 4, 1), is_demo=True) for i, (user, (field, degree)) in enumerate(zip(users, posts), 1)])
        self.staff = defaultdict(list)
        for user, (field, _) in zip(users, posts):
            self.staff[field].append(user)
        self.teacher = next(user for user in users if user.username == "demo.teacher")
        self.taught = {}  # (section, subject) -> teacher
        for room, user in zip(young, self.staff["Primary teaching"]):
            room.teachers.add(user)
            for name in WEEKLY[band(self.level_of[room.pk])]:
                self.taught[room.pk, name] = user
        load = defaultdict(int)
        for room in [self.showcase, *[r for r in older if r != self.showcase]]:
            for name, lessons in WEEKLY[band(self.level_of[room.pk])].items():
                user = self.teacher if (room, name) == (self.showcase, "Mathematics") else min(self.staff[name], key=lambda u: load[u.pk])
                load[user.pk] += lessons
                self.taught[room.pk, name] = user
        # Each older section gets a class teacher who teaches there and leads no other section.
        leading = {self.teacher.pk}
        self.showcase.teachers.add(self.teacher)
        for room in older:
            if room != self.showcase:
                lead = next(self.taught[room.pk, name] for name in WEEKLY[band(self.level_of[room.pk])] if self.taught[room.pk, name].pk not in leading)
                leading.add(lead.pk)
                room.teachers.add(lead)
        links = [TeachingAssignment(teacher=user, classroom_id=room, subject=self.subjects[name]) for (room, name), user in self.taught.items()]
        TeachingAssignment.objects.bulk_create(links)

    def families(self):
        """350 parents: 150 with two children at the school and 200 with one."""
        sizes = {room.pk: 20 for room in self.rooms}
        for i, room in enumerate(self.rooms[:24]):
            sizes[room.pk] += (3, -3, 1, -1)[i % 4]
        sizes[self.showcase.pk], change = 24, 24 - sizes[self.showcase.pk]
        sizes[self.rooms[-1].pk] -= change
        seats = [room for room in self.rooms for _ in range(sizes[room.pk])]
        seats.remove(self.showcase)
        seats.remove(self.room["Class 5 · B"])
        self.rng.shuffle(seats)
        parents, plans = [], []
        for n in range(1, 351):
            count = 2 if n <= 150 else 1
            if n == 1:
                chosen = [self.showcase, self.room["Class 5 · B"]]
                kids, surname = [("Aarav", "M"), ("Ananya", "F")], "Sharma"
            else:
                chosen = [seats.pop()]
                if count == 2:  # brothers and sisters are in different classes
                    other = next(i for i in range(len(seats) - 1, -1, -1) if seats[i].name != chosen[0].name)
                    chosen.append(seats.pop(other))
                kids = []
                for _ in chosen:
                    gender = self.rng.choice("MF")
                    kids.append((self.rng.choice([x for x in (BOYS if gender == "M" else GIRLS) if x not in MUSLIM_FIRST | SIKH_FIRST]), gender))
                surname = self.rng.choice(SURNAMES)
                if n % 9 == 0:
                    kids = [(self.rng.choice(sorted(MUSLIM_FIRST & set(BOYS if g == "M" else GIRLS))), g) for _, g in kids]
                    surname = self.rng.choice(MUSLIM_LAST)
            mother = self.rng.random() < .45
            first = "Rajesh" if n == 1 else self.rng.choice(MOTHERS if mother else FATHERS)
            username = "demo.parent" if n == 1 else f"demo.p{n:03d}"
            parents.append(self.person(username, first, surname, self.login_email(username) if n == 1 else f"{first}.{surname}.p{n:03d}@example.test".lower()))
            plans.append((surname, f"House {self.rng.randint(1, 240)}, {self.rng.choice(AREAS)}, Orai", self.next_phone(), list(zip(kids, chosen))))
        User.objects.bulk_create(parents)
        agreed = at(self.today - timedelta(days=120))
        Guardian.objects.bulk_create([Guardian(user=user, phone=plan[2], occupation=self.rng.choice(JOBS), address=plan[1], consent_at=agreed, is_demo=True) for user, plan in zip(parents, plans)])
        pupils = [(parent, surname, address, number, kid, gender, room) for parent, (surname, address, number, kids) in zip(parents, plans) for (kid, gender), room in kids]
        pupils.sort(key=lambda row: (self.rooms.index(row[6]), row[4], row[1]))
        users, students, roll = [], [], defaultdict(int)
        for n, (parent, surname, address, number, kid, gender, room) in enumerate(pupils, 1):
            level = LEVELS.index(self.level_of[room.pk])
            show = parent.username == "demo.parent" and room == self.showcase
            username = "demo.student" if show else f"demo.s{n:04d}"
            users.append(self.person(username, kid, surname, self.login_email(username) if show else f"{kid}.{surname}.s{n:04d}@example.test".lower()))
            roll[room.pk] += 1
            years = self.rng.randint(0, min(level, 6))
            joined = date(self.year - years, 4, self.rng.randint(1, 20)) if n % 9 else self.today - timedelta(days=self.rng.randint(5, 200))
            students.append(Student(user=users[-1], classroom=room, admission_number=f"DEMO-{self.year}-{n:04d}", roll_number=roll[room.pk], gender=gender, phone=number, address=address,
                birth_date=date(self.year - 3 - level, 1, 1) + timedelta(days=self.rng.randint(0, 364)), blood_group=self.rng.choice(["A+", "B+", "O+", "AB+", "O-", "B-"]), admitted_on=joined, is_demo=True))
        User.objects.bulk_create(users)
        Student.objects.bulk_create(students)
        Student.guardians.through.objects.bulk_create([Student.guardians.through(student=student, user=row[0]) for student, row in zip(students, pupils)])
        self.students, self.parent = students, parents[0]
        self.by_room = defaultdict(list)
        for student in students:
            self.by_room[student.classroom_id].append(student)
        self.student = next(student for student in students if student.user.username == "demo.student")

    def timetable(self):
        rows, lessons, names = [], [], []
        for room in self.rooms:
            week = WEEKLY[band(self.level_of[room.pk])]
            if band(self.level_of[room.pk]) in ("early", "junior"):
                left = dict(week)
                for slot in JUNIOR_SLOTS:
                    today = {row.subject.name for row in rows if row.classroom_id == room.pk and row.weekday == slot[0]}
                    name = max(left, key=lambda n: (n not in today, left[n]))
                    left[name] -= 1
                    if not left[name]:
                        del left[name]
                    rows.append(self.period(room, name, slot))
                continue
            for turn in range(max(week.values())):  # one lesson of each subject in turn spreads them over the week
                for name, count in week.items():
                    if turn < count:
                        lessons.append((room.pk, self.taught[room.pk, name].pk))
                        names.append((room, name))
        for number, slot in colour_lessons(lessons, len(SLOTS)).items():
            rows.append(self.period(*names[number], SLOTS[slot]))
        Timetable.objects.bulk_create(rows)

    def period(self, room, name, slot):
        start = PERIODS[slot[1]]
        end = (datetime.combine(self.today, start) + timedelta(minutes=45)).time()
        return Timetable(classroom=room, subject=self.subjects[name], weekday=slot[0], starts=start, ends=end, teacher=self.taught[room.pk, name],
                         room="Playground" if name == "Games" else "Laboratory" if name in ("Physics", "Chemistry") else f"Room {self.rooms.index(room) + 1}")

    def calendar(self):
        day, rows = self.today - timedelta(days=100), []
        while day < self.today + timedelta(days=120):
            if holiday(day):
                rows.append(Event(title=f"Holiday: {holiday(day)}", category="Holiday", description="The school is closed.\n\nSample event.", starts_on=day, published=True))
            day += timedelta(days=1)
        for offset, title, kind, text, venue in [
                (-64, "Hindi Diwas programme", "Cultural", "Recitation, short speeches and a wall magazine by students.", "School hall"), (-38, "Inter-house quiz", "Academic", "Teams from each house answered questions on science and current affairs.", "School hall"),
                (-17, "Health check-up", "Health", "A visiting doctor checked height, weight, teeth and eyesight.", "Medical room"), (6, "Winter carnival", "Cultural", "Food stalls, games and music. Families are welcome.", "Main ground"),
                (16, "Science model day", "Academic", "Students of Classes 6 to 12 explain their working models.", "Laboratories"), (30, "Parent and teacher meeting, Classes 6 to 12", "Academic", "Class teachers share Unit Test 2 progress.", "Classrooms"),
                (52, "Annual day", "Cultural", "Dance, drama, music and the yearly prize giving.", "School hall")]:
            rows.append(Event(title=title, category=kind, description=text + "\n\nSample event.", starts_on=next_school_day(self.today + timedelta(days=offset)), time=time(10), venue=venue, published=True))
        Event.objects.bulk_create(rows)

    def attendance(self):
        """Three months of registers. Three sections have not marked today yet, so attendance can be taken live."""
        day, days = self.today - timedelta(days=92), []
        while day <= self.today:
            if school_day(day):
                days.append(day)
            day += timedelta(days=1)
        waiting = {self.showcase.pk, self.rooms[0].pk, self.rooms[-1].pk}
        habits = {student.pk: self.rng.choice([.26, .31, .35]) if i % 29 == 7 else self.rng.uniform(.01, .09) for i, student in enumerate(self.students)}
        habits[self.student.pk] = .05
        rows, self.recent_absence = [], []
        family = set(self.parent.school_children.values_list("pk", flat=True))
        for day in days:
            for student in self.students:
                if day == self.today and student.classroom_id in waiting or day < student.admitted_on:
                    continue
                chance = self.rng.random()
                status = "A" if chance < habits[student.pk] else "L" if chance > .985 else "P"
                rows.append(Attendance(student=student, date=day, status=status))
                if status == "A" and student.pk in family:
                    self.recent_absence.append((student, day))
        Attendance.objects.bulk_create(rows, batch_size=2000)

    def exams(self):
        ability = {student.pk: min(95, max(34, self.rng.gauss(69, 13))) for student in self.students}
        ability[self.student.pk] = 84
        flair = defaultdict(lambda: self.rng.gauss(0, 7))
        plan = [("Unit Test 1", -100, 40, True, 2), ("Half-yearly", -62, 100, True, 0), ("Unit Test 2", -12, 40, False, 4), ("Annual examination", 74, 100, False, None)]
        for title, offset, total, published, gain in plan:
            start = next_school_day(self.today + timedelta(days=offset))
            exam, _ = Exam.objects.get_or_create(name=f"{title} {session_of(start)}", defaults={"starts_on": start, "ends_on": start + timedelta(days=7), "published": published})
            papers, last = [], start
            for room in self.rooms:
                day = start
                for name in [n for n in WEEKLY[band(self.level_of[room.pk])] if n not in NO_EXAM]:
                    papers.append(ExamPaper(exam=exam, classroom=room, subject=self.subjects[name], date=day, starts=time(9), ends=time(12) if total == 100 else time(10, 30), room="Examination hall",
                                            max_marks=total, pass_marks=Decimal(total) * 33 / 100))
                    last, day = max(last, day), next_school_day(day + timedelta(days=1))
            ExamPaper.objects.bulk_create(papers)
            Exam.objects.filter(pk=exam.pk).update(ends_on=last)
            if gain is None:
                continue
            results = []
            for paper in papers:
                if not published and (paper.date >= self.today or (paper.classroom_id == self.showcase.pk and paper.subject.name == "Mathematics")):
                    continue  # the demo teacher enters these marks live
                for student in self.by_room[paper.classroom_id]:
                    percent = min(99, max(14, ability[student.pk] + flair[student.pk, paper.subject_id] + gain + self.rng.gauss(0, 5)))
                    marks = round(percent * total / 100)
                    remark = "Excellent work" if percent >= 90 else "Needs regular practice" if percent < 45 else "Good progress" if percent >= 75 else ""
                    results.append(Result(student=student, paper=paper, subject=paper.subject, assessment=exam.name, marks=marks, out_of=total, remarks=remark))
            Result.objects.bulk_create(results, batch_size=1000)

    def homework(self):
        rows = []
        for room in self.rooms:
            names = [n for n in WEEKLY[band(self.level_of[room.pk])] if n in HOMEWORK]
            for i, offset in enumerate([-45, -38, -31, -24, -16, -9, -3, 3, 6]):
                name = names[(i + self.rooms.index(room)) % len(names)] if not (room == self.showcase and i == 7) else "Mathematics"
                title, text = HOMEWORK[name][i % len(HOMEWORK[name])]
                due = next_school_day(self.today + timedelta(days=offset))
                rows.append(Assignment(classroom=room, subject=self.subjects[name], kind="assignment" if i % 3 == 2 else "homework", title=title, instructions=text, due_date=due, created_by=self.taught[room.pk, name]))
                if room == self.showcase and i == 8:
                    rows[-1].attachment.save("worksheet.pdf", make_pdf(title, [text]), save=False)
        Assignment.objects.bulk_create(rows)
        for row in rows:
            row.created = at(min(self.today, row.due_date - timedelta(days=4)), 13)
        Assignment.objects.bulk_update(rows, ["created"], batch_size=200)

    def fees(self):
        yearly, _ = FeeStructure.objects.get_or_create(name="Annual charges", grade=None, defaults={"amount": 3500, "frequency": "yearly", "show_on_website": True})
        exam, _ = FeeStructure.objects.get_or_create(name="Examination fee", grade=None, defaults={"amount": 600, "frequency": "yearly", "show_on_website": True})
        bus, _ = FeeStructure.objects.get_or_create(name="Transport fee", grade=None, defaults={"amount": 900, "frequency": "monthly", "show_on_website": True})
        tuition = {room.grade_id: FeeStructure.objects.get_or_create(name="Tuition fee", grade=room.grade, defaults={"amount": TUITION[band(self.level_of[room.pk])], "frequency": "monthly", "show_on_website": True})[0]
                   for room in self.rooms}
        charges = []
        for i, student in enumerate(self.students):
            fund = [(yearly, f"Annual charges {session_of(self.today)}", month_start(self.today, 5) + timedelta(days=14)), (exam, "Half-yearly examination fee", month_start(self.today, 3) + timedelta(days=19))]
            for back in range(5, -1, -1):
                due = month_start(self.today, back) + timedelta(days=9)
                fund.append((tuition[student.classroom.grade_id], f"Tuition fee, {due:%B %Y}", due))
                if i % 4 == 1:
                    fund.append((bus, f"Transport fee, {due:%B %Y}", due))
            kind = "steady" if student == self.student else self.rng.choices(["steady", "late", "part", "behind"], [80, 10, 6, 4])[0]
            for structure, text, due in fund:
                if due >= month_start(self.today, 5):
                    charges.append((Fee(student=student, structure=structure, description=text, amount=structure.amount, due_date=due), kind))
        Fee.objects.bulk_create([fee for fee, _ in charges], batch_size=1000)
        payments, this_month, last_month, before = [], month_start(self.today, 0), month_start(self.today, 1), month_start(self.today, 2)
        for fee, kind in charges:
            unpaid_from = {"steady": self.today + timedelta(days=400), "late": last_month, "part": this_month, "behind": before}[kind]
            if fee.student == self.student and fee.due_date >= this_month:
                continue  # one open fee to show the payment page
            if fee.due_date >= unpaid_from and kind != "part":
                continue
            amount = Decimal(fee.amount)
            if kind == "part" and fee.due_date >= unpaid_from:
                amount = (amount / 2).quantize(Decimal("1"))
            day = fee.due_date + timedelta(days=self.rng.randint(-7, 9))
            if day > self.today:
                if self.rng.random() < .5:
                    continue
                day = self.today - timedelta(days=self.rng.randint(0, 2))
            mode = self.rng.choices(["upi", "cash", "bank", "card", "cheque"], [50, 20, 14, 10, 6])[0]
            number = len(payments) + 1
            payments.append(Payment(fee=fee, reference=f"DEMO-{day:%Y%m}-{number:05d}", amount=amount, received=day, mode=mode, transaction_id="" if mode == "cash" else f"DEMO-{mode.upper()}-{number:07d}",
                                    recorded_by=self.admin or self.head))
        Payment.objects.bulk_create(payments, batch_size=1000)

    def admissions(self):
        statuses = (["received"] * 9 + ["review"] * 8 + ["contact"] * 3 + ["correction"] * 3 + ["offer"] * 3 + ["approved"] * 6 + ["rejected"] * 3 + ["admitted"] * 5)
        newest = sorted((s for s in self.students if self.level_of[s.classroom_id] in EARLY), key=lambda s: s.admitted_on)[-5:]
        items, events = [], []
        for i, status in enumerate(statuses):
            gender = self.rng.choice(["Male", "Female"])
            surname, level = self.rng.choice(SURNAMES), self.rng.choice(LEVELS[:11])
            name = f"{self.rng.choice([x for x in (BOYS if gender == 'Male' else GIRLS) if x not in MUSLIM_FIRST | SIKH_FIRST])} {surname}"
            day = self.today - timedelta(days=self.rng.randint(0, 9) if status == "received" else self.rng.randint(8, 80))
            student = None
            if status == "admitted" and newest:
                student = newest.pop()
                name, surname, level = str(student), student.user.last_name, self.level_of[student.classroom_id]
            father, mother = f"{self.rng.choice(FATHERS)} {surname}", f"{self.rng.choice(MOTHERS)} {surname}"
            item = Application(student_name=name, date_of_birth=date(self.year - 3 - LEVELS.index(level), 1, 1) + timedelta(days=self.rng.randint(0, 364)), gender=gender, grade=level, previous_school="" if level in EARLY else "Sample Public School, Orai",
                guardian=father, father_name=father, mother_name=mother, phone=self.next_phone(), email=f"applicant{i + 1:02d}@example.test", occupation=self.rng.choice(JOBS), address=f"{self.rng.choice(AREAS)}, Orai",
                status=status, applicant_message="Please upload a clearer copy of the birth certificate." if status == "correction" else "", consent_at=at(day), student=student)
            items.append((item, day))
        Application.objects.bulk_create([item for item, _ in items])
        for item, day in items:
            item.created = at(day, 10, 20)
            events.append(ApplicationEvent(application=item, title="Application received", public=True, created=at(day, 10, 20)))
            if item.status != "received":
                events.append(ApplicationEvent(application=item, title=f"Status: {item.get_status_display()}", note=item.applicant_message, public=True, created=at(min(self.today, day + timedelta(days=4)), 12)))
        Application.objects.bulk_update([item for item, _ in items], ["created"])
        jobs = [("Mathematics", "M.Sc., B.Ed.", "received"), ("English", "M.A., B.Ed.", "review"), ("Science", "M.Sc., B.Ed.", "shortlisted"), ("Hindi", "M.A., B.Ed.", "interview"), ("Social Science", "M.A., B.Ed.", "rejected"),
                ("Computer Science", "MCA", "review"), ("Physics", "M.Sc., B.Ed.", "shortlisted"), ("Art", "B.F.A.", "received"), ("Sanskrit", "M.A., B.Ed.", "received"), ("Music", "M.A. Music", "review")]
        for i, (subject, degree, status) in enumerate(jobs, 1):
            first, last, years = self.rng.choice(MOTHERS if i % 2 else FATHERS), self.rng.choice(SURNAMES), self.rng.randint(1, 14)
            item = TeacherApplication(name=f"{first} {last}", email=f"candidate{i:02d}@example.test", phone=self.next_phone(), address=f"{self.rng.choice(AREAS)}, Orai", date_of_birth=date(1996 - years, 3, 5 + i), subject=subject,
                qualification=degree, specialization=subject, experience_years=years, classes="Classes 6 to 10", status=status, statement="I enjoy explaining ideas step by step and giving every student time to ask questions. Sample cover letter.")
            if status == "interview":
                item.interview_at, item.interview_place = at(next_school_day(self.today + timedelta(days=5)), 11, 30), "Principal's office"
            item.resume.save("sample-resume.pdf", make_pdf("Sample resume", [item.name, degree, f"{years} years of experience", f"Subject: {subject}"]), save=False)
            item.save()
            day = self.today - timedelta(days=3 + i * 4)
            TeacherApplication.objects.filter(pk=item.pk).update(created=at(day))
            events.append(ApplicationEvent(teacher_application=item, title="Application received", public=True, created=at(day)))
            if status != "received":
                events.append(ApplicationEvent(teacher_application=item, title=f"Status: {item.get_status_display()}", public=True, created=at(min(self.today, day + timedelta(days=3)))))
        stamps = [event.created for event in events]
        ApplicationEvent.objects.bulk_create(events)
        for event, stamp in zip(events, stamps):
            event.created = stamp
        ApplicationEvent.objects.bulk_update(events, ["created"], batch_size=200)
        questions = ["May we visit the school this week?", "Is transport available from Kalpi Road?", "Which documents are needed for Class 6?", "When do admissions for Nursery close?", "Is there a discount for a second child?", "What are the school timings in winter?"]
        asked = [Enquiry(kind="admission" if i % 2 else "contact", name=f"{self.rng.choice(FATHERS)} {self.rng.choice(SURNAMES)}", email=f"visitor{i + 1:02d}@example.test", phone=self.next_phone(), message=questions[i % 6], resolved=i > 5) for i in range(20)]
        Enquiry.objects.bulk_create(asked)
        for i, item in enumerate(asked):
            item.created = at(self.today - timedelta(days=i * 4), 15)
        Enquiry.objects.bulk_update(asked, ["created"])

    def notices(self):
        rows = [("Winter timings", "From Monday the school opens at 8:00 AM. Please send a sweater and a water bottle.", "all", True, 2, None), ("Library books", "Please return library books by the end of this week.", "families", False, 4, None),
                ("Staff meeting", "Teachers meet in the staff room after the last period on Friday.", "teachers", False, 1, None), ("Fee counter timings", "The fee counter is open from 9:00 AM to 1:00 PM on school days.", "families", False, 9, None),
                ("Marks entry for Unit Test 2", "Please complete marks entry this week, so results can be published.", "teachers", True, 3, None), ("Winter carnival", "Families are welcome at the winter carnival. Entry is free.", "all", False, 5, None),
                ("Class 8 A: science models", "Bring cardboard, glue and two batteries for the model on Wednesday.", "families", False, 2, self.showcase), ("Uniform reminder", "Full winter uniform is needed from this week.", "families", False, 13, None),
                ("Vaccination record", "Please send a copy of the vaccination record for Nursery to Class 1.", "families", False, 20, None), ("Half-yearly report cards", "Report cards are available in the portal under Results.", "families", True, 40, None)]
        Notice.objects.bulk_create([Notice(title=title, body=body, audience=audience, important=important, published=at(self.today - timedelta(days=ago), 8), classroom=room) for title, body, audience, important, ago, room in rows])
        for title, audience, lines in [("Sample syllabus, Classes 6 to 8", "all", ["Mathematics: fractions, ratios, algebra", "Science: plants, light, materials"]), ("Sample academic calendar", "all", ["Half-yearly: October", "Annual examination: March"]),
                                       ("Sample lesson plan format", "teachers", ["Objective", "Activity", "Practice", "Homework"])]:
            item = SharedDocument(title=title, audience=audience)
            item.file.save("sample-document.pdf", make_pdf(title, lines))
        for title in ("Sample bonafide certificate", "Sample transport pass"):
            Document.objects.create(student=self.student, title=title, pdf=make_pdf(title, [f"{self.student}, {self.student.classroom}"]).read())

    def notifications(self):
        """A short history for the demo accounts, taken from records that exist."""
        page = lambda student, section: f"/portal/student/{student.pk}/{section}/"
        rows = []
        for student, day in self.recent_absence[-3:]:
            rows.append((self.parent, "attendance", f"{student} was marked absent", f"{day:%A, %d %b %Y}. Contact the school office if this is not right.", page(student, "attendance"), at(day, 9)))
        for student in Student.objects.filter(guardians=self.parent).select_related("user"):
            half = Exam.objects.filter(name__startswith="Half-yearly", published=True).first()
            if half:
                for person in (self.parent, student.user):
                    rows.append((person, "results", "Results published", f"The results of {student} for {half.name} are ready.", page(student, "results"), at(half.ends_on + timedelta(days=9), 16)))
            for work in Assignment.objects.filter(classroom=student.classroom_id, due_date__gte=self.today).select_related("subject"):
                for person in (self.parent, student.user):
                    rows.append((person, "homework", f"New {work.get_kind_display().lower()}", f"{work.subject}: {work.title}. Due {work.due_date:%d %b %Y}.", page(student, "homework"), work.created))
        for item in Application.objects.filter(status="received", email__endswith="@example.test").order_by("-created")[:3]:
            rows.append((self.head, "office", "New admission application", f"{item.student_name} · {item.grade}", f"/office/admissions/{item.pk}/", item.created))
        Notification.objects.bulk_create([Notification(recipient=person, kind=kind, title=title, body=body, url=url, created=created, read=created < at(self.today - timedelta(days=14)),
            read_at=created + timedelta(hours=3) if created < at(self.today - timedelta(days=14)) else None) for person, kind, title, body, url, created in rows if person.username in self.passwords])
