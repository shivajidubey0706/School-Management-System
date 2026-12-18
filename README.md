# Spantanz Public School, Orai

School website, admissions, teacher recruitment, office dashboard and student, parent and teacher portals. Built with Django 5.2 and SQLite.

| Address | For |
|---|---|
| `/` | Public website and school assistant |
| `/services/apply/`, `/services/teach/` | Admission and teaching applications |
| `/services/track/`, `/services/teach/track/` | Applicants checking their status |
| `/portal/` | Students, parents and teachers |
| `/office/` | School office dashboard |
| `/admin/` | Django's own admin, kept as a fallback for administrators |

## Start on Windows

1. Install Python 3.11 or later from python.org.
2. Double-click `Start-School.cmd`. It installs packages if needed, updates the database, adds demo data once and starts the site at http://127.0.0.1:8000/. In the original folder layout, `Start-School-v2.cmd` does the same on port 8001.
3. Sign in to `/office/` as `sps.demo.admin`. The password is in `data/demo-access.txt`.

To show the system with a full fictional school of 500 students, double-click `Start-Demo.cmd`. See `DEMO.md`, and `DEMO-ONLINE.md` to put it on the internet.

By hand, in this folder:

```powershell
py -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python manage.py migrate
.\.venv\Scripts\python manage.py seed_school_demo
.\.venv\Scripts\python manage.py runserver
```

All records live in `data/`: the SQLite database, uploads, private files and backups. Restarting never resets them. `Start-School.cmd` saves a backup before any update that changes the database.

## Your own administrator

```powershell
.\.venv\Scripts\python manage.py createsuperuser
```

If you start with the root `.venv`, use `..\..\.venv\Scripts\python` in these commands.

## Set up the real school

1. **School profile** and **Contact details**: set the school name, logo, announcement bar, principal's message, achievements and social links. When every sample text and photograph is replaced, untick "Show sample notice". The stock photographs on facility and activity cards stop at the same time.
2. **Homepage slides**, **News**, **Facilities**, **Student life**, **Faculty**, **Events**, **Gallery**: each part of the website has its own page in the office. A published homepage slide replaces the built-in hero photographs.
3. **Classes**, **Sections**, **Subjects**: add the real ones. Classes ticked "Show on website" appear in the admission form.
4. **Teachers**, **Students**, **Parents**: add people. Accounts start without a password. Press **Create password link** on the person's page and share the link privately. It works once and expires in 3 days.
5. **Roles and permissions**: starter roles exist for the principal, admissions, accounts, academics and website editing. Give each office account only the roles it needs.
   - **Principal**: in **Users**, create the account, tick **School office access** and choose the role **Principal**. Leave **Full administrator** unticked. The principal manages students, teachers, parents, classes, fees, attendance, examinations and the website, and sees reports and the audit log. Accounts, roles, and deleting people or payments stay with the administrator.
   - **School profile > Privacy policy**: name a privacy contact, enter how long records are kept, and fill in the approval date after the school has approved the policy.
6. Remove the demo: run `manage.py backup_school`, then `manage.py remove_demo_data` to preview and `manage.py remove_demo_data --yes` to delete.

**Who can do what in the portal.** A class teacher of a section takes attendance and manages every subject there. A subject teacher sees only the subjects given under **Subject allocations**. Parents can register themselves with a code sent by email, but see no student until the office links one. Students, teachers and staff choose their own password at `/portal/activate/` when the office has recorded their email address. Examination marks appear to families only when the office ticks "Results published", and teachers cannot change them after that.

## Connect outside services

Copy `.env.email.example` to `.env` next to `manage.py`, fill in what you use and restart. Never share or commit `.env`.

**Email.** Resend, Brevo and SMTP are supported. Follow `EMAIL-SETUP.md`, then send a test from **Office > Email delivery**. Until this is set up, nothing is sent, the log says so, and the office approves parent registrations by hand.

**AI assistant.** Set `ANTHROPIC_API_KEY` to a key from the Claude Console (https://platform.claude.com). Usage is billed to that account. `CHATBOT_DAILY_LIMIT` caps paid requests per day, and `CHATBOT_MODEL` chooses the model. Without a key, or if the service fails, the assistant answers from **FAQs and chatbot**. It only ever receives published website information, never student or application records. The site calls the API over plain HTTPS because Windows Smart App Control can block a compiled file in the official Python SDK.

**Online payments (Razorpay).** Set `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET` and `RAZORPAY_WEBHOOK_SECRET`. In the Razorpay dashboard add a webhook for `payment.captured` at `https://YOUR-DOMAIN/portal/payments/webhook/` with the same secret. A payment is recorded only after the signature, amount and captured status are verified. Start with Razorpay test keys. Without keys, only demo students see a button that records a payment marked DEMO.

## Backup and restore

```powershell
.\.venv\Scripts\python manage.py backup_school
.\.venv\Scripts\python manage.py restore_school data\backups\school-DATE.zip --yes
```

These commands are for the local SQLite database. Backup is safe while the site runs. Stop the site before restoring. Restore saves the current data first. Backups contain private records, so store copies somewhere safe away from this PC.

`manage.py prune_history` deletes one-time codes after a day, the email log, and visitor and sign-in history (including sign-in addresses) older than 400 days and chats older than 180 days. Run it monthly.

## Put it online

**Render:** follow `DEPLOY-RENDER.md`. It uses PostgreSQL and keeps uploads safe across restarts.

**Your own server:** `compose.yaml` runs the site behind Caddy, which obtains HTTPS certificates. You need a Linux server with Docker and a domain pointing to it.

```sh
cp .env.example .env      # fill in SECRET_KEY, ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS, SCHOOL_HOST
docker compose up --build -d
docker compose exec web python manage.py createsuperuser
docker compose exec web python manage.py check --deploy
docker compose exec web python manage.py backup_school
```

The demo command refuses to run in production unless `DEMO_DATA` is set. Do not copy a database that contains demo accounts to a public server. SQLite suits one server; use a database server if you ever need several.

## Develop

```powershell
.\.venv\Scripts\python manage.py test
```

| Folder | Contents |
|---|---|
| `publicsite` | Website pages, events, FAQs, school profile |
| `intake` | Admission and teaching applications, enquiries, email queue |
| `records` | Students, teachers, classes, attendance, exams, fees, portals |
| `office` | Dashboard, audit log, analytics. Modules are described in `office/registry.py` |
| `assistant` | Chatbot |
| `config` | Settings, security, file storage |

See `TESTING.md` for what was checked, `DEMO.md` for the demo data and `PROGRESS.md` for the feature list.
