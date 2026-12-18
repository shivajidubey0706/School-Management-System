# Put the demo school online

This creates a second, separate site on Render with its own database and only fictional people. It does not touch the live site: `render-demo.yaml` uses other names (`school-demo`, `school-demo-db`) and the branch `premium-school-redesign`.

## Before you start

Render allows one free database per workspace (https://render.com/docs/free). If your live site already uses a free database, choose one:

- **No cost:** create a new Render workspace for the demo. This also keeps it furthest from the live site.
- **Same workspace:** change `plan: free` under `databases` in `render-demo.yaml` to a paid plan.

A free database stops after 30 days and is deleted 14 days later. The demo can be created again at any time. A free site sleeps after 15 minutes, so open it a minute before you present.

## 1. Email: Brevo

1. Create an account at brevo.com.
2. Open **Senders, Domains & Dedicated IPs > Senders**, add the address the school sends from, and confirm it with the code Brevo emails you. An address on your own domain is less likely to land in spam than a Gmail address.
3. Open **SMTP & API > API Keys** and create a key. It starts with `xkeysib-`. An SMTP key does not work here.
4. If Brevo later emails you about a blocked IP address, allow it under **Settings > Security > Authorized IPs**. Render's address can change.

To use Resend instead, set `EMAIL_PROVIDER` to `resend` and add `RESEND_API_KEY`. Resend needs a domain you own.

## 2. Render

1. Switch to the workspace for the demo. Choose **New > Blueprint** and connect the GitHub repository.
2. Select the branch `premium-school-redesign`.
3. Set **Blueprint Path** to `render-demo.yaml`.
4. Read the list of what will be created. It must show only `school-demo` and `school-demo-db`. **If it shows `school-management-system` or `school-db`, stop:** the wrong file is selected.
5. Enter the values. Type them into Render only, never into a file, chat or email.

| Name | Value |
|---|---|
| `DEMO_PASSWORD` | New password, at least 12 characters, for `demo.principal`, `demo.teacher`, `demo.student` and `demo.parent` |
| `DEMO_ADMIN_PASSWORD` | A different one for `demo.admin` |
| `BREVO_API_KEY` | The key from step 1 |
| `DEFAULT_FROM_EMAIL` | `Spantanz Public School <the confirmed sender address>` |
| `DEMO_EMAIL_TO` | Your own inbox. It receives the emails of the five demo accounts |

6. Apply, and wait for **Live**. The log should say "Demo school created: 500 students, 30 teachers, 350 parents."

The database address, `SECRET_KEY` and `DEMO_DATA` are filled in automatically.

## 3. Check it

On your PC, in this folder:

```powershell
..\..\.venv\Scripts\python tools\check_demo.py https://YOUR-DEMO.onrender.com
```

It asks for both passwords without showing them, and for your inbox. It registers a parent, and you type in the code and paste the reset link from the real emails. That proves delivery. It also checks every role, permissions, attendance, homework, fees, admissions, adding, editing and deleting, reports and all dashboard links, and then removes its own records.

Use an inbox that is not already used by another account on the demo.

## Keep it safe

- Share passwords privately, only with people you present to. The site never shows them.
- Anyone who signs in can change demo records. Each deploy puts the demo passwords back, not the records. For a fresh school, delete `school-demo-db` and sync the Blueprint again.
- `demo.admin` can do everything, including sending a test email. Show it yourself instead of sharing it.
- Never enter real students on this site.
- Search engines are told not to list it.
