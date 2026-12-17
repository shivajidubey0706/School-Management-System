from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from publicsite.models import Article


class OfficeWorkflowTests(TestCase):
    def test_editor_can_publish_and_remove_a_notice(self):
        user = get_user_model().objects.create_superuser("office", password="test-only-password")
        client = Client(enforce_csrf_checks=True)
        login = client.get("/admin/login/")
        self.assertEqual(login.status_code, 200)
        credentials = {"username":user.username, "password":"test-only-password"}
        self.assertEqual(client.post("/admin/login/",credentials).status_code,403)
        credentials["csrfmiddlewaretoken"] = client.cookies["csrftoken"].value
        self.assertEqual(client.post("/admin/login/",credentials).status_code,302)
        self.assertContains(client.get("/admin/"),"School office overview")
        url = reverse("admin:publicsite_article_add")
        client.get(url)
        form = {"csrfmiddlewaretoken":client.cookies["csrftoken"].value,"page":"news",
                "title":"Office test notice","text":"Office test publication","priority":0,"published":"on"}
        self.assertEqual(client.post(url,form).status_code,302)
        notice = Article.objects.get(title=form["title"])
        self.assertContains(self.client.get("/news/"), notice.title)
        delete = reverse("admin:publicsite_article_delete",args=[notice.pk])
        self.assertContains(client.get(delete),notice.title)
        self.assertEqual(client.post(delete,{"post":"yes","csrfmiddlewaretoken":client.cookies["csrftoken"].value}).status_code,302)
        self.assertNotContains(self.client.get("/news/"), notice.title)

    def test_portal_session_ends_on_logout(self):
        user = get_user_model().objects.create_user("family",password="test-only-password")
        self.assertEqual(self.client.post("/portal/login/",{"username":user.username,"password":"test-only-password"}).status_code,302)
        self.assertEqual(self.client.get("/portal/").status_code,200)
        self.assertEqual(self.client.post("/portal/logout/").status_code,302)
        self.assertEqual(self.client.get("/portal/").status_code,302)
