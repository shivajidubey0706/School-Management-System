"""Check a running DEMO site from outside, the way visitors use it. Needs only Python.

    python tools/check_demo.py https://YOUR-DEMO.onrender.com

It asks for the demo passwords without showing them and never prints them. With an inbox address it also
registers a parent, and you type in the code and paste the reset link from the real emails.
It refuses to run on a site that is not labelled as demo data, and removes what it adds.
"""
import datetime
import getpass
import html
import http.cookiejar
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

ROLES = {"principal": "/office/", "admin": "/office/", "teacher": "/portal/", "student": "/portal/", "parent": "/portal/"}
TODAY = datetime.date.today()


class Fields(HTMLParser):
    """Collects what a browser would send from each form."""
    def __init__(self, text):
        super().__init__()
        self.forms, self.area, self.select = [], None, None
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.forms.append({"action": a.get("action") or "", "data": {}, "options": {}, "types": {}, "required": set()})
        if not self.forms:
            return
        form, name = self.forms[-1], a.get("name")
        if name:
            form["types"][name] = a.get("type", tag)
            if "required" in a:
                form["required"].add(name)
        if tag == "input" and name and a.get("type") not in ("file", "submit"):
            if a.get("type") not in ("checkbox", "radio") or "checked" in a:
                form["data"][name] = a.get("value") or ("on" if a.get("type") == "checkbox" else "")
        elif tag == "textarea" and name:
            self.area = name
            form["data"][name] = ""
        elif tag == "select" and name:
            self.select = (name, "multiple" in a)
            form["options"][name] = []
            form["data"][name] = [] if "multiple" in a else ""
        elif tag == "option" and self.select:
            field, many = self.select
            form["options"][field].append(a.get("value") or "")
            if "selected" in a:
                form["data"][field] = [*form["data"][field], a.get("value")] if many else a.get("value") or ""

    def handle_data(self, text):
        if self.area:
            self.forms[-1]["data"][self.area] += text.lstrip("\r\n")

    def handle_endtag(self, tag):
        if tag == "textarea":
            self.area = None
        elif tag == "select":
            self.select = None


class Browser:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar(policy=http.cookiejar.DefaultCookiePolicy(secure_protocols=("http", "https") if "//127.0.0.1" in base else ("https",)))
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.opener.addheaders = [("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/140.0 DemoCheck")]
        if "//127.0.0.1" in base:  # a local rehearsal of the server settings
            self.opener.addheaders += [("X-Forwarded-Proto", "https"), ("X-Forwarded-For", "203.0.113.9")]

    def open(self, path, data=None):
        url = path if path.startswith("http") else self.base + path
        request = urllib.request.Request(url, urllib.parse.urlencode(data, doseq=True).encode() if data is not None else None, {"Referer": url.replace("http://", "https://")})
        try:
            answer = self.opener.open(request, timeout=90)
        except urllib.error.HTTPError as error:
            answer = error
        self.status, self.url, self.raw, self.headers = getattr(answer, "status", None) or answer.code, answer.url, answer.read(), answer.headers
        self.text = html.unescape(self.raw.decode("utf-8", "replace"))
        return self

    def form(self, path=None, has=None):
        if path:
            self.open(path)
        source = self.raw.decode("utf-8", "replace")
        return next((f for f in Fields(source).forms if "csrfmiddlewaretoken" in f["data"] and (has is None or has in f["types"] or has in f["action"])), None)

    def send(self, path, has=None, drop=(), **values):
        """Open the page, fill its form and submit it."""
        form = self.form(path, has)
        if not form:
            return self
        data = {**form["data"], **values}
        for name in drop:
            data.pop(name, None)
        return self.open(urllib.parse.urljoin(path, form["action"]) if form["action"] else path, data)


class Check:
    def __init__(self, base, passwords, inbox="", ask=input):
        self.base, self.passwords, self.inbox, self.ask = base.rstrip("/"), passwords, inbox, ask
        self.passed, self.failed, self.skipped, self.cleanup = 0, [], [], []

    def note(self, name, good, detail=""):
        self.passed += bool(good)
        if not good:
            self.failed.append(name)
        print(f"{'ok  ' if good else 'FAIL'} {name}{'' if good else '  ' + str(detail)[:160]}", flush=True)
        return good

    def sign_in(self, name, password=None):
        browser = Browser(self.base)
        return browser.send("/portal/login/", "password", username=name, password=password or self.passwords[name])

    def run(self):
        visitor = Browser(self.base).open("/")
        if "DEMO DATA." not in visitor.text:
            raise SystemExit("This site is not labelled as demo data, so nothing was tested.")
        self.note("website opens and is labelled as demo data", visitor.status == 200)
        self.note("search engines are told to stay away", "noindex" in visitor.headers.get("X-Robots-Tag", ""))
        for path in ("/admissions/", "/services/apply/", "/services/teach/", "/services/track/", "/services/contact/", "/privacy/", "/portal/register/", "/portal/activate/", "/portal/forgot-password/"):
            self.note(f"opens {path}", visitor.open(path).status == 200, visitor.status)
        self.note("visitors cannot open private pages", all("/portal/login/" in visitor.open(p).url for p in ("/office/", "/portal/", "/office/students/")))
        self.people = {}
        for role, home in ROLES.items():
            if f"demo.{role}" not in self.passwords:
                self.skipped.append(f"{role}: no password given")
                continue
            browser = self.people[role] = self.sign_in(f"demo.{role}")
            self.note(f"{role} signs in and sees the dashboard", urllib.parse.urlsplit(browser.url).path == home and "DEMO DATA." in browser.text, browser.url)
        self.note("a wrong password is refused", "/portal/login/" in self.sign_in("demo.parent", "not-the-password").url)
        if len(self.people) < 5:
            raise SystemExit("All five passwords must work before the remaining checks. Stopped.")
        try:
            for step in (self.permissions, self.teacher, self.records, self.fees, self.admissions, self.pages, self.email):
                try:
                    step()
                except Exception as error:  # one broken area must not hide the others
                    self.note(f"{step.__name__} finished", False, repr(error))
        finally:
            for path in reversed(self.cleanup):
                self.remove(path)
                self.note(f"test record removed: {path.split('/')[2]}", self.people["admin"].open(path.replace("delete/", "")).status == 404)
        for role, browser in self.people.items():
            browser.send("/portal/profile/", "/portal/logout/")
            self.note(f"{role} signs out", "/portal/login/" in browser.open(ROLES[role]).url)

    def remove(self, path):
        """Press Delete on the record's own page."""
        self.people["admin"].send(path.replace("delete/", ""), path)

    def permissions(self):
        student, parent, teacher, principal = (self.people[r] for r in ("student", "parent", "teacher", "principal"))
        ids = lambda browser: sorted(set(re.findall(r"/portal/student/(\d+)/", browser.open("/portal/").text)))
        self.child, children = ids(student)[0], ids(parent)
        self.note("student sees one record, parent sees two children", ids(student) == [self.child] and len(children) == 2 and self.child in children)
        stranger = next(str(n) for n in range(int(self.child) + 1, int(self.child) + 20) if str(n) not in children)
        for role in ("student", "parent", "teacher"):
            browser = self.people[role]
            self.note(f"{role} cannot open another child", browser.open(f"/portal/student/{stranger}/").status == 404)
            self.note(f"{role} cannot open the office", all(browser.open(p).status == 403 for p in ("/office/", "/office/students/", "/office/reports/", "/office/email/")))
        self.note("principal cannot manage accounts or roles", all(principal.open(p).status == 403 for p in ("/office/users/", "/office/roles/")))

    def teacher(self):
        browser = self.people["teacher"]
        self.room = re.search(r"/portal/class/(\d+)/register/", browser.open(f"/portal/class/{self.showcase()}/").text).group(1)
        path = f"/portal/class/{self.room}/register/"
        for back in range(15, 40):  # an older register, so that no family is alerted
            page = f"{path}?date={TODAY - datetime.timedelta(days=back)}"
            form = browser.form(page, f"status-{self.child}")
            if form and form["data"].get(f"status-{self.child}") in ("P", "A"):
                break
        before = form["data"][f"status-{self.child}"]
        after = "A" if before == "P" else "P"
        browser.send(page, f"status-{self.child}", **{f"status-{self.child}": after})
        changed = browser.form(page, f"status-{self.child}")["data"][f"status-{self.child}"] == after
        browser.send(page, f"status-{self.child}", **{f"status-{self.child}": before})
        self.note("teacher changes attendance and puts it back", changed and browser.form(page, f"status-{self.child}")["data"][f"status-{self.child}"] == before)
        add = f"/portal/class/{self.room}/homework/add/"
        form = browser.form(add, "title")
        browser.send(add, "title", subject=next(o for o in form["options"]["subject"] if o), title="Demo check homework", instructions="Delete me.", due_date=str(TODAY + datetime.timedelta(days=3)))
        listed = self.people["admin"].open("/office/homework/?q=Demo+check+homework")
        found = re.search(r"/office/homework/(\d+)/", listed.text)
        if self.note("teacher sets homework", found):
            self.cleanup.append(f"/office/homework/{found.group(1)}/delete/")
            self.note("family sees the homework", "Demo check homework" in self.people["parent"].open(f"/portal/student/{self.child}/homework/").text)
        self.note("student performance opens", browser.open(f"/portal/class/{self.room}/performance/{self.child}/").status == 200)

    def showcase(self):
        for room in sorted(set(re.findall(r"/portal/class/(\d+)/", self.people["teacher"].open("/portal/").text))):
            if f"/performance/{self.child}/" in self.people["teacher"].open(f"/portal/class/{room}/performance/").text:
                return room
        raise LookupError("The demo student is not in the demo teacher's section")

    def add(self, module, **values):
        """Add a record as administrator and return its number."""
        admin, path = self.people["admin"], f"/office/{module}/add/"
        form = admin.form(path, next(iter(values)))
        for name in form["required"]:
            if not form["data"].get(name) and name not in values:
                kind, options = form["types"][name], [o for o in form["options"].get(name, []) if o]
                values[name] = options[0] if options else str(TODAY) if kind == "date" else "1" if kind == "number" else "demo-check@example.test" if kind == "email" else "Demo check"
        admin.send(path, next(iter(values)), **values)
        found = re.search(rf"/office/{module}/(\d+)/$", urllib.parse.urlsplit(admin.url).path)
        if not found:
            listed = admin.open(f"/office/{module}/?q=" + urllib.parse.quote(next(iter(values.values()))))
            found = re.search(rf"/office/{module}/(\d+)/", listed.text)
        return found and found.group(1)

    def records(self):
        admin, stamp = self.people["admin"], str(int(time.time()))[-6:]
        cases = [("classes", {"name": f"Check {stamp}"}, {"name": f"Checked {stamp}"}), ("subjects", {"name": f"Check {stamp}"}, {"name": f"Checked {stamp}"}),
                 ("students", {"full_name": f"Check {stamp}", "admission_number": f"CHK-{stamp}"}, {"full_name": f"Checked {stamp}"}),
                 ("teachers", {"full_name": f"Check {stamp}", "employee_code": f"CHK-{stamp}"}, {"full_name": f"Checked {stamp}"}),
                 ("parents", {"full_name": f"Check {stamp}"}, {"full_name": f"Checked {stamp}"}),
                 ("announcements", {"title": f"Check {stamp}", "body": "Delete me."}, {"title": f"Checked {stamp}"}), ("events", {"title": f"Check {stamp}"}, {"title": f"Checked {stamp}"}),
                 ("faqs", {"question": f"Check {stamp}?", "answer": "Delete me."}, {"question": f"Checked {stamp}?"})]
        for module, values, change in cases:
            pk = self.add(module, **values)
            if not self.note(f"{module}: add", pk, " ".join(re.findall(r'class="errorlist[^>]*>(.*?)</ul>', admin.text))):
                continue
            path = f"/office/{module}/{pk}/"
            admin.send(path + "edit/", next(iter(change)), **change)
            self.note(f"{module}: edit", next(iter(change.values())) in admin.open(path).text)
            self.remove(path + "delete/")
            self.note(f"{module}: delete", admin.open(path).status == 404, admin.status)

    def fees(self):
        admin, parent = self.people["admin"], self.people["parent"]
        pk = self.add("fees", description="Demo check fee", student=self.child, amount="10", due_date=str(TODAY + datetime.timedelta(days=5)))
        if not self.note("office adds a fee", pk):
            return
        self.cleanup.append(f"/office/fees/{pk}/delete/")
        parent.send(f"/portal/fee/{pk}/pay/", "/pay/")
        if "DEMO payment recorded" not in parent.text:  # the page's form may post to its own address
            parent.open(f"/portal/fee/{pk}/pay/", {"csrfmiddlewaretoken": parent.form()["data"]["csrfmiddlewaretoken"]})
        self.note("parent's demo payment is labelled as demo", "DEMO payment recorded" in parent.text, parent.status)
        paid = re.search(r"/office/payments/(\d+)/", admin.open(f"/office/fees/{pk}/").text) or re.search(r"/office/payments/(\d+)/", admin.open("/office/payments/").text)
        number = paid and paid.group(1)
        if self.note("payment appears in the office", number):
            self.note("receipt is a PDF", parent.open(f"/portal/receipt/{number}/").raw[:5] == b"%PDF-", parent.status)
            self.cleanup.append(f"/office/payments/{number}/delete/")

    def admissions(self):
        admin, visitor = self.people["admin"], Browser(self.base)
        name = f"Check Applicant {str(int(time.time()))[-6:]}"
        form = visitor.form("/services/apply/", "student_name")
        visitor.send("/services/apply/", "student_name", grade=next(o for o in form["options"]["grade"] if o), student_name=name, date_of_birth="2019-05-01", guardian="Demo Check Guardian",
                     phone="+91 55555 01234", email="demo-check@example.test", address="Sample address, Orai", privacy_consent="on")
        reference = re.search(r"\b[A-F0-9]{24}\b", visitor.text)
        self.note("public admission application is saved", reference, visitor.url)
        found = re.search(r"/office/admissions/(\d+)/", admin.open("/office/admissions/?q=" + urllib.parse.quote(name)).text)
        if not self.note("application reaches the office", found):
            return
        path = f"/office/admissions/{found.group(1)}/"
        self.cleanup.append(path + "delete/")
        admin.send(path, "status", status="approved")
        self.note("office approves it", admin.form(path, "admission_number"))
        visitor.send("/services/track/", "reference", reference=reference.group(0), email="demo-check@example.test")
        self.note("applicant can track it", "Approved" in visitor.text)
        form = admin.form(path, "admission_number")
        room = next(o for o in form["options"]["classroom"] if o)
        admin.send(path, "admission_number", classroom=room)
        student = re.search(r"/office/students/(\d+)/", admin.url)
        if self.note("approved applicant becomes a student", student, admin.url):
            parent = re.search(r"/office/parents/(\d+)/", admin.open("/office/parents/?q=Demo+Check+Guardian").text)
            if parent:
                self.cleanup.append(f"/office/parents/{parent.group(1)}/delete/")
            self.cleanup.append(f"/office/students/{student.group(1)}/delete/")

    def pages(self):
        """Every menu link, report and export of every role."""
        for role, browser in self.people.items():
            links = sorted({l for l in re.findall(r'href="(/(?:office|portal)/[^"#]*)"', browser.open(ROLES[role]).raw.decode("utf-8", "replace")) if "logout" not in l})
            broken = [link for link in links if browser.open(html.unescape(link)).status != 200]
            self.note(f"{role}: {len(links)} dashboard links open", links and not broken, broken)
        principal = self.people["principal"]
        for report in ("attendance", "low-attendance", "exams", "fees", "teachers", "admissions"):
            good = principal.open(f"/office/reports/{report}/").status == 200 and principal.open(f"/office/reports/{report}/export.csv").status == 200 and principal.open(f"/office/reports/{report}/export.pdf").raw[:5] == b"%PDF-"
            self.note(f"report with CSV and PDF: {report}", good)
        card = re.search(r"/portal/student/\d+/report/\d+/", self.people["parent"].open(f"/portal/student/{self.child}/results/").text)
        self.note("report card is a PDF", card and self.people["parent"].open(card.group(0)).raw[:5] == b"%PDF-")

    def email(self):
        page = self.people["admin"].open("/office/email/").text
        if not self.note("email provider is set up", "handed to" in page, "see Office > Email delivery"):
            return
        if not self.inbox:
            self.skipped.append("registration, email code and password reset: no inbox address given")
            return
        browser, name, first, second = Browser(self.base), f"check{int(time.time())}", "Check-pass-4471", "Check-pass-9912"
        browser.send("/portal/register/", "username", full_name="Demo Check", username=name, email=self.inbox, phone="+91 55555 01234", password1=first, password2=first, privacy_consent="on")
        if not self.note("registration asks for a code", "Enter your code" in browser.text):
            return
        code = re.sub(r"\D", "", self.ask(f"A code was sent to {self.inbox}. Type the 6 digits from the email (empty if nothing arrived): "))
        if not self.note("registration email arrived in the inbox", code):
            return
        browser.send("/portal/verify/", "code", code=code)
        if not self.note("code confirms the address and opens the account", "not linked yet" in browser.text):
            return
        found = re.search(r"/office/parents/(\d+)/", self.people["admin"].open(f"/office/parents/?q={name}").text)
        if found:
            self.cleanup.append(f"/office/parents/{found.group(1)}/delete/")
        browser.send("/portal/profile/", "/portal/logout/")
        browser.send("/portal/forgot-password/", "email", email=self.inbox)
        link = self.ask("A password reset email was sent. Paste its full link (empty if nothing arrived): ").strip()
        if not self.note("reset email arrived in the inbox", link.startswith(self.base + "/portal/set-password/"), "the link must start with the address of this site"):
            return
        browser.open(link)
        browser.send(browser.url, "new_password1", new_password1=second, new_password2=second)
        self.note("reset link sets a new password", "Password saved" in browser.text)
        self.note("the reset link works only once", "no longer works" in Browser(self.base).open(link).text)
        self.note("new password signs in, old one does not", self.sign_in(name, second).url.endswith("/portal/") and "/portal/login/" in self.sign_in(name, first).url)

    def report(self):
        print(f"\n{self.passed} passed, {len(self.failed)} failed, {len(self.skipped)} not tested")
        for title, rows in (("Failed", self.failed), ("Not tested", self.skipped)):
            for row in rows:
                print(f"  {title}: {row}")
        return 1 if self.failed else 0


def local_passwords(path):
    """Read the sign-in file that Start-Demo.cmd writes on this PC."""
    with open(path, encoding="utf-8") as file:
        return dict(re.findall(r"Username: (\S+)\n  Password: (\S+)", file.read()))


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    base = sys.argv[1].rstrip("/")
    if len(sys.argv) > 2:
        passwords = local_passwords(sys.argv[2])
    else:
        family = os.environ.get("DEMO_PASSWORD") or getpass.getpass("Demo password (hidden): ")
        admin = os.environ.get("DEMO_ADMIN_PASSWORD") or getpass.getpass("Demo administrator password (hidden): ")
        passwords = {f"demo.{role}": admin if role == "admin" else family for role in ROLES}
    inbox = os.environ.get("CHECK_INBOX") or input("Your inbox for the email test (empty to skip): ").strip()
    check = Check(base, passwords, inbox)
    try:
        check.run()
    finally:
        code = check.report()
    sys.exit(code)


if __name__ == "__main__":
    main()
