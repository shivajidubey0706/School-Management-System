from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from config.security import limit_posts
from .models import Conversation
from .service import reply


def current(request):
    return Conversation.objects.filter(pk=request.session.get("chat_id")).first()


@never_cache
@require_GET
def history(request):
    conversation = current(request)
    messages = conversation.messages.order_by("-pk")[:30] if conversation else []
    return JsonResponse({"messages": [{"source": m.source, "text": m.text} for m in reversed(messages)]})


@never_cache
@require_POST
@limit_posts("chat", 40, 3600, json=True)
@limit_posts("chat-burst", 8, 60, json=True)
def ask(request):
    question = request.POST.get("question", "").strip()
    if not question:
        return JsonResponse({"error": "Type a question first."}, status=400)
    if len(question) > 500:
        return JsonResponse({"error": "Please keep questions under 500 characters."}, status=400)
    conversation = current(request)
    if not conversation:
        conversation = Conversation.objects.create()
        request.session["chat_id"] = conversation.pk
    answer = reply(conversation, question)
    return JsonResponse({"source": answer.source, "text": answer.text})


@never_cache
@require_POST
def clear(request):
    """Forget the conversation and delete what was stored."""
    conversation = current(request)
    if conversation:
        conversation.delete()
    request.session.pop("chat_id", None)
    return JsonResponse({"ok": True})
