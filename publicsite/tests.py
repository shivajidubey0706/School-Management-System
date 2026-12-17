from django.test import TestCase
from django.urls import reverse
from .catalog import PAGES
from .models import Article, ContactDetails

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
