from django.db import models


class Conversation(models.Model):
    """A public chatbot conversation, tied to the visitor's session and never to an account."""
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated"]
        verbose_name = "chatbot conversation"

    def __str__(self):
        return f"Conversation {self.pk}"


class Message(models.Model):
    class Source(models.TextChoices):
        VISITOR = "visitor", "Visitor"
        AI = "ai", "AI service"
        SAVED = "saved", "Saved answers"

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    source = models.CharField(max_length=8, choices=Source.choices)
    text = models.TextField()
    created = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]
        verbose_name = "chatbot message"

    def __str__(self):
        return self.text[:80]
