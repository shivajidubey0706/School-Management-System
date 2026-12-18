import io
from datetime import date

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
from PIL import Image
from .catalog import PAGES
from .models import Article, ContactDetails, Event, SchoolProfile
from .views import month_calendar

class WebsiteTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.news = Article.objects.create(page="news", title="Community update", text="School office notice", published=True, category="News")
        cls.draft = Article.objects.create(page="news", title="Private draft", text="Internal")
        cls.other = Article.objects.create(page="news", title="Other category", text="Bulletin", published=True, category="Events")
    def test_all_public_routes(self):
        for path in ["/","/directory/","/sitemap.xml"] + [f"/{key}/" for key in PAGES]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code,200)
    def test_publication_and_filtering(self):
        r=self.client.get("/news/",{"category":"News"})
        self.assertContains(r,self.news.title)
        self.assertNotContains(r,self.other.title)
        self.assertNotContains(r,self.draft.title)
        self.assertEqual(self.client.get(reverse("publicsite:detail",args=[self.draft.id])).status_code,404)
        self.assertNotContains(self.client.get("/sitemap.xml"),f"/read/{self.draft.id}/")
    def test_search(self):
        self.assertContains(self.client.get("/directory/",{"q":"Community"}),self.news.title)
        self.assertNotContains(self.client.get("/directory/",{"q":"Private draft"}),"href=\"/read/")
    def test_contact(self):
        ContactDetails.objects.create(email="school@example.org")
        self.assertContains(self.client.get("/contact/"),"mailto:school@example.org")
    def test_unknown_page(self):
        self.assertEqual(self.client.get("/missing-page/").status_code,404)


def picture(mode="RGBA", size=(900, 600)):
    data = io.BytesIO()
    Image.new(mode, size, (20, 60, 120, 0) if mode == "RGBA" else (20, 60, 120)).save(data, "PNG")
    return SimpleUploadedFile("logo.png", data.getvalue(), "image/png")


class BrandingTests(TestCase):
    def test_name_announcement_and_achievements_reach_the_website(self):
        SchoolProfile.objects.create(school_name="Sunrise Academy", short_name="Sunrise", town="Jhansi", announcement="Open day on Friday",
                                     announcement_link="/events/", achievements="Chess: District winners, 2026")
        page = self.client.get("/")
        for text in ("<b>Sunrise</b>", "Academy, Jhansi", "Open day on Friday", "District winners, 2026"):
            self.assertContains(page, text)
        self.assertNotContains(page, "Spantanz")
        self.assertContains(self.client.get("/portal/login/"), "Sunrise")

    def test_logo_keeps_transparency_and_replaces_the_crest(self):
        school = SchoolProfile(logo=picture())
        school.save()
        with Image.open(school.logo.open()) as saved:
            self.assertEqual((saved.format, saved.mode), ("PNG", "RGBA"))
            self.assertLessEqual(max(saved.size), 512)
        self.assertContains(self.client.get("/about/"), school.logo.url)

    def test_announcement_link_rejects_scripts(self):
        for link in ("javascript:alert(1)", "//evil.example", "http://plain.example"):
            with self.subTest(link=link), self.assertRaises(ValidationError):
                SchoolProfile(announcement_link=link).full_clean()
        SchoolProfile(announcement_link="/admissions/").full_clean()

    def test_stock_photographs_stop_with_the_sample_notice(self):
        school = SchoolProfile.objects.create()
        item = Article.objects.create(page="facilities", title="Library", text="Books", published=True)
        self.assertContains(self.client.get("/facilities/"), "library-800")
        school.show_sample_notice = False
        school.save()
        page = self.client.get("/facilities/").content.decode()
        self.assertNotIn("library-800", page[page.index(f"article-{item.pk}"):page.index("<footer")])


class CalendarTests(TestCase):
    def test_month_shows_published_and_spanning_events(self):
        Event.objects.create(title="Camp", starts_on=date(2027, 1, 30), ends_on=date(2027, 2, 2), published=True)
        Event.objects.create(title="Hidden", starts_on=date(2027, 2, 5))
        month = month_calendar("2027-02")
        self.assertEqual([e.title for e in month["events"]], ["Camp"])
        marked = [day["date"] for week in month["weeks"] for day in week if day["events"]]
        self.assertEqual(marked, [date(2027, 2, 1), date(2027, 2, 2)])
        self.assertEqual((month["previous"], month["next"]), ("2027-01", "2027-03"))
        page = self.client.get("/events/", {"month": "2027-02"})
        self.assertContains(page, "February 2027")
        self.assertNotContains(page, "Hidden")

    def test_bad_month_falls_back_to_today(self):
        first = timezone.localdate().replace(day=1)
        for value in ("", "x", "2027-13", "0001-01", "9999-12"):
            with self.subTest(value=value):
                self.assertEqual(month_calendar(value)["first"], first)
                self.assertEqual(self.client.get("/events/", {"month": value}).status_code, 200)


class WebsiteModuleTests(TestCase):
    """The office modules that manage one part of the website each."""
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser("editor", password="test-only-password"))

    def test_slide_news_facility_and_profile_appear_on_the_homepage(self):
        photo = {"image": picture("RGB"), "image_description": "A courtyard"}
        for slug, data in {"slides": {"title": "A fresh headline", "text": "Hello", **photo}, "news": {"title": "Exam dates out", "text": "See the notice."},
                           "facilities": {"title": "Robotics room", "text": "Kits and tools."}, "faculty": {"title": "R. Sharma", "category": "Physics", "text": "Teacher."},
                           "student-life": {"title": "Chess club", "text": "Every Friday."}}.items():
            with self.subTest(slug=slug):
                response = self.client.post(f"/office/{slug}/add/", {**data, "priority": 1, "published": "on"})
                self.assertEqual(response.status_code, 302)
                self.assertContains(self.client.get(f"/office/{slug}/"), data["title"])
                self.assertContains(self.client.get("/"), data["title"])
        self.assertEqual(Article.objects.get(title="A fresh headline").page, "home")
        self.assertContains(self.client.get("/faculty/"), "R. Sharma")

    def test_modules_do_not_mix_pages(self):
        Article.objects.create(page="facilities", title="Library", text="Books")
        self.assertNotContains(self.client.get("/office/news/"), "Library")

    def test_homepage_enquiry_form_is_saved(self):
        from intake.models import Enquiry
        self.client.logout()
        self.assertContains(self.client.get("/"), 'action="/services/contact/"')
        self.client.post("/services/contact/", {"name": "Asha", "email": "asha@example.test", "message": "May we visit?", "privacy_consent": "on"})
        self.assertTrue(Enquiry.objects.filter(name="Asha", kind="contact").exists())


class SignInTests(TestCase):
    def sign_in(self, **fields):
        get_user_model().objects.create_user("person", password="test-only-password", **fields)
        return self.client.post("/portal/login/?as=office", {"username": "person", "password": "test-only-password"})

    def test_office_staff_start_on_the_dashboard(self):
        self.assertRedirects(self.sign_in(is_staff=True), "/office/")

    def test_choosing_office_gives_no_access(self):
        self.assertRedirects(self.sign_in(), "/portal/")
        self.assertEqual(self.client.get("/office/").status_code, 403)

    def test_each_choice_has_its_own_wording(self):
        for role, text in {"student": "Student sign in", "parent": "Parent sign in", "teacher": "Teacher sign in", "office": "Principal and office sign in", "other": "For students"}.items():
            self.assertContains(self.client.get("/portal/login/", {"as": role}), text)

    def test_privacy_policy_follows_the_school_profile(self):
        page = self.client.get("/privacy/")
        self.assertContains(page, "awaiting review and approval")
        self.assertContains(page, "has not published its retention periods")
        profile = SchoolProfile.objects.first() or SchoolProfile()
        profile.privacy_officer, profile.privacy_email = "A. Person, Vice Principal", "privacy@example.test"
        profile.retention_policy, profile.privacy_approved_on = "Enquiries: one year", timezone.localdate()
        profile.save()
        page = self.client.get("/privacy/")
        self.assertNotContains(page, "awaiting review and approval")
        for text in ("A. Person, Vice Principal", "privacy@example.test", "one year"):
            self.assertContains(page, text)
