import io
import json
import urllib.error
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings

from intake.models import Application
from publicsite.models import FAQ, Article
from records.models import Classroom, Student
from .models import Conversation, Message
from .service import knowledge


class ChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        FAQ.objects.create(question="How can I apply for admission?", answer="Use /services/apply/.", keywords="enrol")
        FAQ.objects.create(question="Hidden question about uniforms", answer="Not for the bot", use_in_chatbot=False)

    def setUp(self):
        cache.clear()  # request limits are kept in the cache

    def ask(self, text):
        return self.client.post("/assistant/ask/", {"question": text})

    def test_saved_answers_history_and_clear(self):
        self.assertEqual(self.ask("how to apply for admission").json(), {"source": "saved", "text": "Use /services/apply/."})
        self.assertIn("do not have that information", self.ask("What is the capital of Peru?").json()["text"])
        self.assertIn("do not have that information", self.ask("uniforms").json()["text"])
        self.assertEqual(len(self.client.get("/assistant/history/").json()["messages"]), 6)
        self.client.post("/assistant/clear/")
        self.assertFalse(Conversation.objects.exists())

    def test_input_limits(self):
        self.assertEqual(self.ask("  ").status_code, 400)
        self.assertEqual(self.ask("x" * 501).status_code, 400)
        for _ in range(8):
            response = self.ask("apply")
        self.assertEqual(response.status_code, 429)
        self.assertIn("error", response.json())

    def test_knowledge_has_only_published_information(self):
        Article.objects.create(page="facilities", title="Draft room", text="secret")
        Article.objects.create(page="facilities", title="Library", text="Books", published=True)
        user = get_user_model().objects.create_user("pupil", first_name="Privatepupil")
        Student.objects.create(user=user, classroom=Classroom.objects.create(name="Class 1", section="Zeta"), admission_number="ADM-77")
        Application.objects.create(student_name="Privateapplicant", date_of_birth="2018-01-01", grade="Class 1", guardian="G", phone="1", email="p@example.test", address="x")
        text = knowledge()
        self.assertIn("Library", text)
        for private in ("Draft room", "Privatepupil", "ADM-77", "Privateapplicant", "Not for the bot"):
            self.assertNotIn(private, text)

    @override_settings(ANTHROPIC_API_KEY="test-key")
    def test_ai_request_and_reply(self):
        reply = io.BytesIO(json.dumps({"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "Hello from AI"}]}).encode())
        with patch("assistant.service.urllib.request.urlopen", return_value=reply) as call:
            self.assertEqual(self.ask("Hello").json(), {"source": "ai", "text": "Hello from AI"})
        request = call.call_args.args[0]
        body = json.loads(request.data)
        self.assertEqual(request.headers["X-api-key"], "test-key")
        self.assertEqual(body["messages"], [{"role": "user", "content": "Hello"}])
        self.assertNotIn("test-key", request.data.decode())

    @override_settings(ANTHROPIC_API_KEY="test-key")
    def test_failures_fall_back_to_saved_answers(self):
        problems = [urllib.error.HTTPError("u", 401, "no", {}, None), urllib.error.HTTPError("u", 529, "busy", {}, None), urllib.error.URLError("down"), TimeoutError()]
        for problem in problems:
            with self.subTest(problem=problem), patch("assistant.service.urllib.request.urlopen", side_effect=problem), self.assertLogs("assistant.service", "WARNING"):
                self.assertEqual(self.ask("apply admission").json()["source"], "saved")
        refusal = io.BytesIO(b'{"stop_reason": "refusal", "content": []}')
        with patch("assistant.service.urllib.request.urlopen", return_value=refusal):
            self.assertEqual(self.ask("apply admission").json()["source"], "saved")

    @override_settings(ANTHROPIC_API_KEY="test-key", CHATBOT_DAILY_LIMIT=0)
    def test_daily_limit_stops_paid_calls(self):
        with patch("assistant.service.urllib.request.urlopen") as call:
            self.ask("apply admission")
        call.assert_not_called()

    def test_key_never_reaches_the_page(self):
        with override_settings(ANTHROPIC_API_KEY="sk-visible-test"):
            self.assertNotContains(self.client.get("/"), "sk-visible-test")
        self.assertEqual(Message.objects.count(), 0)
