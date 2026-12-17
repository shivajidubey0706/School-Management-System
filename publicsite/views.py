import json

from django.conf import settings
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import escape

from records.models import Classroom, FeeStructure, Grade, Student, Teacher
from .catalog import PAGE_PHOTOS, PAGES
from .models import FAQ, Article, Event, SchoolProfile, Testimonial

SLIDES = [
    {"photo": "corridor", "title": "Learning with purpose, growing with character.", "text": "A school community in Orai where every child is known by name."},
    {"photo": "lab", "title": "Curiosity deserves room to work.", "text": "Hands-on learning that turns questions into understanding."},
    {"photo": "pencils", "title": "Every talent has a colour of its own.", "text": "Art, sport and culture sit beside academics in the school week."},
]


def upcoming_events():
    today = timezone.localdate()
    return Event.objects.filter(published=True).filter(Q(starts_on__gte=today) | Q(ends_on__gte=today)).order_by("starts_on", "time")


def home(request):
    articles = Article.objects.filter(published=True)
    features = articles.filter(page="home")
    school = SchoolProfile.load()
    banners = list(features.filter(category__iexact="banner").exclude(image="")[:5])
    counters = [("Students", Student.objects.filter(status="active").count()), ("Teachers", Teacher.objects.filter(user__is_active=True).count()),
                ("Classes", Grade.objects.filter(sections__isnull=False).distinct().count()), ("Sections", Classroom.objects.count())]
    return render(request, "publicsite/home.html", {
        "banners": banners, "slides": SLIDES, "features": features.exclude(category__iexact="banner"),
        "bulletins": articles.filter(page="news")[:3], "gallery": articles.filter(page="gallery").exclude(image="")[:6],
        "faculty": articles.filter(page="faculty")[:4], "facilities": articles.filter(page="facilities")[:6],
        "activities": articles.filter(page="student-life")[:3], "events": upcoming_events()[:4],
        "grades": Grade.objects.filter(show_on_website=True)[:6], "testimonials": Testimonial.objects.filter(published=True)[:6],
        "strengths": school.pairs(school.strengths)[:6], "counters": [c for c in counters if c[1]],
    })


def page_context(slug):
    """Extra content that belongs to one page."""
    school = SchoolProfile.load()
    if slug == "vision":
        return {"values": school.pairs(school.values)}
    if slug == "about":
        return {"strengths": school.pairs(school.strengths)}
    if slug == "admissions":
        return {"steps": school.pairs(school.admission_process), "documents": [d.strip() for d in school.admission_documents.splitlines() if d.strip()]}
    if slug == "classes":
        return {"grades": Grade.objects.filter(show_on_website=True)}
    if slug == "fees":
        return {"fees": FeeStructure.objects.filter(show_on_website=True, active=True).select_related("grade")}
    if slug == "faq":
        return {"faqs": FAQ.objects.filter(show_on_website=True)}
    if slug == "events":
        return {"events": upcoming_events(), "past_events": Event.objects.filter(published=True, starts_on__lt=timezone.localdate()).exclude(
            ends_on__gte=timezone.localdate())[:12]}
    return {}


def page(request, slug):
    if slug not in PAGES:
        raise Http404
    title, description = PAGES[slug]
    articles = Article.objects.filter(page=slug, published=True)
    categories = list(articles.exclude(category="").order_by("category").values_list("category", flat=True).distinct())
    selected = request.GET.get("category", "").strip()
    if selected:
        articles = articles.filter(category=selected)
    return render(request, "publicsite/page.html", {"page": slug, "title": title, "description": description, "photo": PAGE_PHOTOS.get(slug),
        "articles": Paginator(articles, 24).get_page(request.GET.get("page")), "categories": categories, "selected": selected, **page_context(slug)})


def detail(request, pk):
    article = get_object_or_404(Article, pk=pk, published=True)
    return render(request, "publicsite/detail.html", {"article": article, "title": article.title})


def event(request, pk):
    item = get_object_or_404(Event, pk=pk, published=True)
    return render(request, "publicsite/event.html", {"event": item, "title": item.title})


def credits(request):
    data = json.loads((settings.BASE_DIR / "static" / "photos" / "credits.json").read_text(encoding="utf-8"))
    return render(request, "publicsite/credits.html", {"title": "Photo credits", "credits": data})


def directory(request):
    query = request.GET.get("q", "").strip()[:160]
    pages = [(k, *v) for k, v in PAGES.items() if not query or query.casefold() in " ".join(v).casefold()]
    match = Q(title__icontains=query) | Q(text__icontains=query)
    articles = Article.objects.filter(published=True).filter(match)[:50] if query else []
    events = Event.objects.filter(published=True).filter(Q(title__icontains=query) | Q(description__icontains=query))[:20] if query else []
    return render(request, "publicsite/directory.html", {"pages": pages, "articles": articles, "events": events, "query": query, "title": "Site directory"})


def sitemap(request):
    paths = ["/", "/directory/", reverse("intake:apply"), reverse("intake:teacher_apply")]
    paths += [reverse("publicsite:page", args=[k]) for k in PAGES]
    paths += [reverse("publicsite:detail", args=[i]) for i in Article.objects.filter(published=True).values_list("pk", flat=True)]
    paths += [reverse("publicsite:event", args=[i]) for i in Event.objects.filter(published=True).values_list("pk", flat=True)]
    body = "".join("<url><loc>" + escape(request.build_absolute_uri(path)) + "</loc></url>" for path in paths)
    return HttpResponse('<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">' + body + '</urlset>', content_type="application/xml")


def robots(request):
    lines = ["User-agent: *", "Disallow: /admin/", "Disallow: /office/", "Disallow: /portal/", "Disallow: /services/receipt/",
             "Sitemap: " + request.build_absolute_uri("/sitemap.xml")]
    return HttpResponse("\n".join(lines) + "\n", content_type="text/plain")
