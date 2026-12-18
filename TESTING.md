# Verification report, 18 December 2026

Checked on Windows 11 with Python 3.14, Django 5.2.20 and SQLite.

| Check | Result |
|---|---|
| `manage.py test` | 176 tests pass on SQLite. On PostgreSQL 175 pass and one SQLite-only test is skipped |
| `manage.py makemigrations --check` | No missing migrations |
| Link crawl as visitor, administrator, office clerk, teacher (two), parent, student | No broken or forbidden links. The administrator crawl stopped at its 2,600-page limit |
| `/admin/` pages | All open, except five add pages that are disabled on purpose |
| Headless Chrome: 16 public and 6 office pages at 1920, 1440, 1366, 820, 390 and 360 pixels, 9 portal pages at the last four | No sideways scrolling or script errors |
| Reduced motion | No animations run and no content stays hidden |
| Forms sent from a real browser | Admission with a document, teaching application with resume, homepage enquiry, logo upload, homepage slide, event, attendance: all saved and shown |
| Password reset in production mode | Link sets the password, sign-in works, the link cannot be used twice (test mailbox, not a real mail server) |
| `Start-School-v2.cmd` on a copy of the data | Forms, sign-ins and saved records work, also after a restart |
| Production settings with a temporary database | Pages load, cookies are secure, demo command is refused. `check --deploy` lists only two optional domain-wide HSTS settings |
| Backup, restore, demo removal, history pruning | Work on a copy of the data |
| Upgrade of the existing database | Every earlier row kept. The old "reviewed" tick on teaching applications became a status |
| Render rehearsal: build steps twice, then forms, sign-in and resume download on PostgreSQL | Works. Resume still opens in a new process after the local folder is deleted |
| Link crawl on PostgreSQL as every role | No broken or forbidden links |
| Bucket uploads with a local S3 emulator | Saving, private download and public images work |
| `render.yaml` against Render's published schema | No errors |

PostgreSQL checks used PGlite (PostgreSQL 19 compiled to WebAssembly), because Windows blocked the normal PostgreSQL programs on this PC. Render will run version 17.

The rows for `Start-School-v2.cmd`, backup, restore, demo removal and history pruning, the S3 emulator, `render.yaml` and the PostgreSQL link crawl were checked by hand before the redesign and not repeated after it. Since then demo removal also covers the new sample content, and `config/storage.py` gained logo handling. Automated tests cover both commands and logo uploads.

Checked on 18 December for the principal, notification and privacy changes:

| Check | Result |
|---|---|
| Update of a copy of the real database | 1,794 rows compared, none missing or changed |
| Update from `main` with full demo data on PostgreSQL | 1,660 rows compared, none missing. Only the profile's "updated" time changed |
| Add, edit and delete in every office module that allows it | Works as administrator. The principal is refused only where the role says so |
| Link crawl as visitor, principal, administrator, clerk, teachers, parent, student | No broken links. The principal and administrator crawls stopped at their page limits |
| Headless Chrome: new and changed pages at 1440, 820 and 390 pixels | No sideways scrolling or script errors |

Checked on 18 December for the demo school, accounts and email:

| Check | Result |
|---|---|
| Update of a copy of the real database | 1,794 rows compared, none missing or changed |
| Scripted visit as all five demo accounts, with a local SMTP server | 69 checks pass: registration with a code, sign-in, access limits, attendance, homework, marks, publishing, fees, receipt, report card, reminders, password change and reset, sign-out, exports and reports |
| Resend and Brevo code | Tested against a local web server that plays the provider: accepted, refused, busy and unclear answers |
| Add, edit and delete in every office module | Works as administrator and, within the role's limits, as principal |
| Link crawl as visitor, teacher, parent and student | No broken links. The principal and administrator crawls stopped at 900 pages each |
| 31 pages at 1440, 820 and 390 pixels | No sideways scrolling or script errors |
| `tools/check_demo.py` against the site with Render's settings on this PC | 95 checks pass. Email went to a local mail server, not a real inbox |
| Demo reset and rebuild | Removes demo records only |

## What the tests cover

Principal access and limits, reports, absence and homework notifications, notification history, consent, access between families, sessions, branding, homepage slides and sections, calendar, sign-in choices, public pages, forms and validation, duplicate applications, file types and sizes, private files, tracking, corrections, admission to student, recruitment, portal access limits, attendance, marks and publishing, timetable clashes, fees, demo payments, payment signatures and webhook, email queue, password links, roles, record management, exports, audit log, visitor and login counts, lockout, chatbot replies, limits and failures, demo setup and removal, restore safety.

## Not verified

These need real accounts or a server, so only simulated replies were tested:

- Email through a real provider to a real inbox
- AI answers with a real Anthropic API key
- Razorpay payments and webhook
- Deployment on Render itself, including Gunicorn, which does not run on Windows
- A real storage bucket
- Docker, HTTPS and public hosting

## Known limits

- Family notifications go to the portal and by email. There is no SMS or WhatsApp.
- Email is sent by the web process. If it stops at that moment, run `manage.py send_emails`.
- The email log shows provider acceptance. Later bounces are only visible at the provider.
- Announcements scheduled for later appear on time but do not send a notification.
- Absences are announced for registers up to seven days old.
- Students cannot hand in homework online, and there is no second sign-in step for office accounts.
- PDF files use a font without Hindi characters. CSV exports and the website support Hindi.
- Applicants track status with reference and email. They do not need a one-time code.
- `Start-School.cmd` uses Django's local server. Use `compose.yaml` for public hosting.
