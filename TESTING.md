# Verification report, 17 December 2026

Checked on Windows 11 with Python 3.14, Django 5.2.20 and SQLite.

| Check | Result |
|---|---|
| `manage.py test` | 74 tests pass |
| `manage.py makemigrations --check` | No missing migrations |
| Link crawl as visitor, administrator, office clerk, teacher (two), parent, student | No broken or forbidden links. The administrator crawl stopped at its 1,500-page limit |
| `/admin/` pages | All open, except five add pages that are disabled on purpose |
| Headless Chrome at 1366, 820 and 390 pixels | No sideways scrolling or script errors on the pages checked |
| `Start-School-v2.cmd` on a copy of the data | Forms, sign-ins and saved records work, also after a restart |
| Production settings with a temporary database | Pages load, cookies are secure, demo command is refused. `check --deploy` lists only two optional domain-wide HSTS settings |
| Backup, restore, demo removal, history pruning | Work on a copy of the data |
| Upgrade of the existing database | Every earlier row kept. The old "reviewed" tick on teaching applications became a status |

## What the tests cover

Public pages, forms and validation, duplicate applications, file types and sizes, private files, tracking, corrections, admission to student, recruitment, portal access limits, attendance, marks and publishing, timetable clashes, fees, demo payments, payment signatures and webhook, email queue, password links, roles, record management, exports, audit log, visitor and login counts, lockout, chatbot replies, limits and failures, demo setup and removal, restore safety.

## Not verified

These need real accounts or a server, so only simulated replies were tested:

- Email through a real SMTP provider
- AI answers with a real Anthropic API key
- Razorpay payments and webhook
- Docker, HTTPS and public hosting

## Known limits

- PDF files use a font without Hindi characters. CSV exports and the website support Hindi.
- Applicants track status with reference and email. There is no one-time code.
- `Start-School.cmd` uses Django's local server. Use `compose.yaml` for public hosting.
