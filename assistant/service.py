"""Answers public questions from published school information only.

Nothing in this module reads student, staff, fee-ledger or application records.
"""
import json
import logging
import re
import urllib.error
import urllib.request

from django.conf import settings
from django.utils import timezone

from config.security import over_limit
from publicsite.catalog import PAGES
from publicsite.models import FAQ, Article, ContactDetails, Event, SchoolProfile
from records.models import FeeStructure, Grade
from .models import Message

log = logging.getLogger(__name__)
API_URL = "https://api.anthropic.com/v1/messages"
HISTORY = 10
RULES = """You are the website assistant of the school described below, in India. You help parents, students and job applicants who visit the public website.

Answer from the school information below. It is the only approved source about this school. If it does not contain the answer, say you do not have that information and suggest contacting the school office at /contact/. Never guess or estimate dates, fees, timings, seat availability, affiliation, staff names or policies, because families may act on what you say.

You have no access to student records, results, fee accounts or submitted applications. For those, point people to the portal at /portal/ or the tracking pages at /services/track/ (admissions) and /services/teach/track/ (teaching jobs). Ask visitors not to share personal details in this chat if they start to.

Keep replies short, warm and direct: usually two to four sentences, or a short list for steps. Write plain text without Markdown. Reply in the language the visitor uses. When a page helps, include its path exactly as written, for example /services/apply/. If a question has nothing to do with the school or education here, say briefly that you can only help with the school.

Some content may be marked as sample content. If you use it, say it is sample information that the office should confirm."""


def knowledge():
    """Collect published information in a fixed order, so the prompt can be cached."""
    school, contact = SchoolProfile.load(), ContactDetails.objects.first() or ContactDetails()
    parts = ["## School", f"Name: {school.school_name}\nTown: {school.town}\nTagline: {school.tagline}\n{school.introduction}"]

    def add(title, text):
        if str(text).strip():
            parts.append(f"## {title}\n{text}")
    if school.show_sample_notice:
        add("Status of this information", "The website currently shows sample content that the school office has not finished approving.")
    add("About", school.about)
    add("Vision", school.vision)
    add("Mission", school.mission)
    add("Why choose the school", school.strengths)
    add("Achievements", school.achievements)
    add("School timings", school.school_timings)
    add("Admissions status", ("Open. " if school.admissions_open else "Closed. ") + school.admissions_notice)
    add("Admission process", school.admission_process)
    add("Documents for admission", school.admission_documents)
    add("Contact", "\n".join(f"{label}: {value}" for label, value in (("Address", contact.address), ("Phone", contact.phone),
        ("Email", contact.email), ("Office hours", contact.office_hours)) if value))
    add("Classes", "\n".join(f"{g.name}: {g.description}" for g in Grade.objects.filter(show_on_website=True)))
    add("Published fees", "\n".join(f"{s}: Rs. {s.amount}, {s.get_frequency_display().lower()}"
        for s in FeeStructure.objects.filter(show_on_website=True, active=True).select_related("grade")))
    add("Upcoming events", "\n".join(f"{e.title}: {e.starts_on:%d %B %Y}{', ' + e.venue if e.venue else ''}. {e.description[:300]}"
        for e in Event.objects.filter(published=True, starts_on__gte=timezone.localdate()).order_by("starts_on", "pk")[:15]))
    for page in ("facilities", "academics", "student-life", "admissions", "careers", "fees", "news"):
        add(PAGES[page][0], "\n".join(f"{a.title}: {a.text[:600]}" for a in Article.objects.filter(published=True, page=page).order_by("pk")[:20]))
    add("Questions and answers", "\n\n".join(f"Q: {f.question}\nA: {f.answer}" for f in FAQ.objects.filter(use_in_chatbot=True)))
    add("Useful pages", "\n".join(f"/{slug}/ {title}" for slug, (title, _) in PAGES.items())
        + "\n/services/apply/ Online admission form\n/services/teach/ Teaching job application form")
    return "\n\n".join(parts)


def ai_ready():
    return bool(settings.ANTHROPIC_API_KEY)


def call_api(payload):
    """One HTTPS request to the Claude Messages API.

    The official SDK is not used because it needs a compiled library that Windows
    Application Control (Smart App Control) blocks on some PCs.
    """
    headers = {"content-type": "application/json", "x-api-key": settings.ANTHROPIC_API_KEY, "anthropic-version": "2023-06-01"}
    if "fallbacks" in payload:
        headers["anthropic-beta"] = "server-side-fallback-2026-07-01"
    request = urllib.request.Request(API_URL, data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=25) as response:
        return json.load(response)


def ask_ai(history):
    """Return the reply, or None so the caller can fall back to the saved answers."""
    if not ai_ready() or over_limit("chat-day", "all", settings.CHATBOT_DAILY_LIMIT, 86400):
        return None
    payload = {
        "model": settings.CHATBOT_MODEL, "max_tokens": 4000, "output_config": {"effort": "low"},
        "system": [{"type": "text", "text": f"{RULES}\n\n# School information\n\n{knowledge()}", "cache_control": {"type": "ephemeral"}}],
        "messages": history,
    }
    if not settings.CHATBOT_MODEL.startswith("claude-haiku"):  # Haiku has no server-side refusal fallback
        payload["fallbacks"] = "default"
    try:
        response = call_api(payload)
    except urllib.error.HTTPError as error:
        reason = {401: "the ANTHROPIC_API_KEY was rejected", 404: "the model name is not available", 429: "the AI service is rate limited"}
        log.warning("Chatbot: %s (status %s)", reason.get(error.code, "the AI service returned an error"), error.code)
        return None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
        log.warning("Chatbot: the AI service could not be reached (%s)", type(error).__name__)
        return None
    if response.get("stop_reason") == "refusal":
        return None
    return "".join(block.get("text", "") for block in response.get("content", []) if block.get("type") == "text").strip() or None


COMMON = set("a an and any are at about can could do does for from have how i in is it me my need of on or our please school should tell the there this to us want was we what when where which who will with would you your".split())


def words(text):
    found = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found if w not in COMMON}


def saved_topics():
    """(question, keywords, answer) rows from FAQs and the school profile."""
    school = SchoolProfile.load()
    rows = [(f.question, f.keywords, f.answer) for f in FAQ.objects.filter(use_in_chatbot=True)]
    contact = ContactDetails.objects.first() or ContactDetails()
    reach = "\n".join(filter(None, [contact.address, contact.phone, contact.email, contact.office_hours]))
    grades = ", ".join(Grade.objects.filter(show_on_website=True).values_list("name", flat=True))
    facilities = ", ".join(Article.objects.filter(page="facilities", published=True).values_list("title", flat=True)[:12])
    profile = [("About the school", "introduction history overview", school.about or school.introduction),
               ("School timings", "timing time hours open close", school.school_timings),
               ("Admission process", "admission apply enrol join steps", school.admission_process),
               ("Documents required", "document certificate papers admission", school.admission_documents),
               ("Classes available", "class classes grade standard", f"Classes listed on our website: {grades}. See /classes/." if grades else ""),
               ("Facilities available", "facility facilities lab library sports campus", f"Our website lists: {facilities}. See /facilities/." if facilities else ""),
               ("Contact details", "contact phone email address location reach", f"{reach}\nYou can also send a message at /services/contact/.".strip())]
    return rows + [row for row in profile if row[2]]


def saved_answer(question):
    """Pick the best matching saved answer by shared words."""
    asked = words(question)
    best, score = None, 0
    for title, keywords, answer in saved_topics():
        points = 2 * len(asked & (words(title) | words(keywords))) + 0.25 * len(asked & words(answer))
        if points > score:
            best, score = answer, points
    if score >= 2:
        return best
    return ("I do not have that information. Please contact the school office at /contact/ or send a message at /services/contact/ "
            "and the team will help you.")


def reply(conversation, question):
    """Save the question, answer it, and save the answer."""
    Message.objects.create(conversation=conversation, source=Message.Source.VISITOR, text=question)
    recent = list(conversation.messages.order_by("-pk")[:HISTORY])[::-1]
    while recent and recent[0].source != Message.Source.VISITOR:
        recent.pop(0)
    history = [{"role": "user" if m.source == Message.Source.VISITOR else "assistant", "content": m.text} for m in recent]
    text, source = ask_ai(history), Message.Source.AI
    if text is None:
        text, source = saved_answer(question), Message.Source.SAVED
    conversation.save()  # refreshes the last-used time
    return Message.objects.create(conversation=conversation, source=source, text=text)
