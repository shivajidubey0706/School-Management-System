from django.urls import path
from . import views

app_name = "assistant"
urlpatterns = [
    path("history/", views.history, name="history"),
    path("ask/", views.ask, name="ask"),
    path("clear/", views.clear, name="clear"),
]
