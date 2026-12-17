from django.urls import path
from . import views

app_name = "publicsite"
urlpatterns = [
    path("", views.home, name="home"),
    path("directory/", views.directory, name="directory"),
    path("photo-credits/", views.credits, name="credits"),
    path("sitemap.xml", views.sitemap, name="sitemap"),
    path("robots.txt", views.robots, name="robots"),
    path("read/<int:pk>/", views.detail, name="detail"),
    path("events/<int:pk>/", views.event, name="event"),
    path("<slug:slug>/", views.page, name="page"),
]
