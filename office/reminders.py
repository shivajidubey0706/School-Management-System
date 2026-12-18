"""Fee reminders for families, in the portal and by email. One reminder covers everything a student owes."""
from datetime import timedelta

from django.utils import timezone

from records.models import Fee
from .models import Notification
from .notify import family_rows, portal_page, send_rows

AHEAD, PAUSE = timedelta(days=7), timedelta(days=7)
TITLE = "Fee reminder"


def families_owing():
    """One entry per active student with an unpaid fee that is overdue or due soon, largest balance first."""
    rows = {}
    fees = Fee.objects.with_totals().filter(balance_total__gt=0, due_date__lte=timezone.localdate() + AHEAD, student__status="active")
    for fee in fees.select_related("student__user", "student__classroom").prefetch_related("student__guardians").order_by("due_date", "pk"):
        row = rows.setdefault(fee.student_id, {"student": fee.student, "count": 0, "owing": 0, "oldest": fee.due_date, "last": None})
        row["count"] += 1
        row["owing"] += fee.balance_total
    for url, created in Notification.objects.filter(kind="fees", title__startswith=TITLE).order_by("created").values_list("url", "created"):
        for pk in [part for part in url.split("/") if part.isdigit()][:1]:
            if int(pk) in rows:
                rows[int(pk)]["last"] = created
    for row in rows.values():
        row["recent"] = bool(row["last"]) and timezone.now() - row["last"] < PAUSE
    return sorted(rows.values(), key=lambda row: (-row["owing"], row["student"].pk))


def send(families):
    due = [row for row in families if not row["recent"]]
    messages = []
    for row in due:
        student, count = row["student"], row["count"]
        when = "was due" if row["oldest"] < timezone.localdate() else "is due"
        text = f"{count} {'fee' if count == 1 else 'fees'} for {student}: Rs. {row['owing']:,.0f} outstanding. The {'fee' if count == 1 else 'oldest'} {when} on {row['oldest']:%d %b %Y}. If you have already paid, please tell the school office."
        messages += family_rows(student, f"{TITLE} for {student}", text, portal_page(student, "fees"))
    send_rows(messages, "fees")
    return len(due)
