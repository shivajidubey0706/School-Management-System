"""Delete old analytics and chatbot conversations."""
from datetime import timedelta

from axes.models import AccessAttempt, AccessLog
from django.core.management.base import BaseCommand
from django.utils import timezone

from assistant.models import Conversation
from office.models import LoginEvent, PageView, UserActivity


class Command(BaseCommand):
    help = "Delete page views and sign-in history older than --days, and chats older than --chat-days."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=400)
        parser.add_argument("--chat-days", type=int, default=180)

    def handle(self, *args, **options):
        day = timezone.localdate() - timedelta(days=max(options["days"], 31))
        chat = timezone.now() - timedelta(days=max(options["chat_days"], 1))
        for rows in (PageView.objects.filter(date__lt=day), UserActivity.objects.filter(date__lt=day),
                     LoginEvent.objects.filter(created__date__lt=day), AccessLog.objects.filter(attempt_time__date__lt=day),
                     AccessAttempt.objects.filter(attempt_time__date__lt=day), Conversation.objects.filter(updated__lt=chat)):
            count = rows.count()
            rows.delete()
            self.stdout.write(f"{count} {rows.model._meta.verbose_name_plural} deleted")
