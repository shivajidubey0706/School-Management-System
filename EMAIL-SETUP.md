# Email setup

Until a provider is set, no email leaves the website. **Office > Email delivery** shows the state, what is missing and the outcome of every message. "Accepted by the email provider" means the provider took the message. It does not prove that it reached the inbox.

Put settings in `.env` next to `manage.py` on your PC, or in the service's **Environment** page on Render. Never put them in code or Git.

## Which provider

| | Resend | Brevo | SMTP |
|---|---|---|---|
| Works on Render's free plan | Yes | Yes | Only through a port other than 25, 465 and 587 |
| You need | A domain you can add DNS records to | A verified sender address | A mailbox and its app password |
| `EMAIL_PROVIDER` | `resend` | `brevo` | `smtp` |

Brevo is the quickest start without a domain. Check current limits and prices with the provider.

## Resend

1. Create an account at resend.com and add your domain under **Domains**. Add the DNS records it shows and wait for "Verified".
2. Create an API key with sending access only.
3. Set:

```
EMAIL_PROVIDER=resend
RESEND_API_KEY=your key
DEFAULT_FROM_EMAIL=School Name <office@your-domain>
```

## Brevo

1. Create an account at brevo.com. Under **Senders** add and verify the school's address.
2. Create an API key (not an SMTP key).
3. Set:

```
EMAIL_PROVIDER=brevo
BREVO_API_KEY=your key
DEFAULT_FROM_EMAIL=School Name <the verified address>
```

## SMTP

```
EMAIL_PROVIDER=smtp
EMAIL_HOST=smtp.example.com
EMAIL_PORT=587
EMAIL_USE_TLS=1
EMAIL_HOST_USER=
EMAIL_HOST_PASSWORD=
DEFAULT_FROM_EMAIL=School Name <office@your-domain>
```

For port 465 set `EMAIL_USE_SSL=1`. Gmail needs an app password, not the normal password.

## Other settings

| Name | Purpose |
|---|---|
| `SITE_URL` | Address used in email links. Found automatically on Render |
| `EMAIL_REPLY_TO` | Where replies go |
| `SCHOOL_OFFICE_EMAIL` | Also receives an alert for each application and enquiry |
| `EMAIL_EVERY_LOGIN` | `1` confirms every sign-in. `0` only reports a browser not seen before |
| `DEMO_EMAIL_TO` | Your own inbox. Receives the emails of the five demo accounts |

## Test it

1. Restart the website.
2. Sign in as administrator, open **Office > Email delivery** and send a test to your own address.
3. Check the inbox and the spam folder. If the test failed, the page shows the provider's reason.

## Show real emails in the demo

Sample people have `example.test` addresses, which cannot receive mail, so their messages are logged as "Not sent: sample address". Set `DEMO_EMAIL_TO` to your own address to receive the messages of the five demo accounts. Registering a new parent with your own address also sends real codes.

Without a provider, `Start-Demo.cmd` runs in practice mode: emails are saved in `demo-data/test-emails`. Open the newest file in Notepad to read a code.

## What is sent

| Message | When |
|---|---|
| Registration code, then account confirmation | A parent registers |
| Activation code, then confirmation | A student, teacher or staff member activates an account |
| Sign-in confirmation, or an alert for a new browser | Every sign-in |
| Reset link, reset and change confirmations | Password or email address changes |
| Absence, homework, results | Saved in the portal or office. People can turn these off under **My details** |
| Fee reminders | **Office > Fee reminders**, or `manage.py send_fee_reminders --yes` |

Codes last 10 minutes, allow 5 attempts and can be sent 4 times per request and 6 times an hour per address. Codes and reset links are never kept in the email log.

A temporary failure is tried 3 times. `manage.py send_emails` sends anything still waiting, for example after a restart.
