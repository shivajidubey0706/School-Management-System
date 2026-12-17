from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

admin.site.site_header = "Spantanz Public School administration"
admin.site.site_title = "School office"
urlpatterns = [
    path("admin/", admin.site.urls),
    path("office/", include("office.urls")),
    path("portal/", include("records.urls")),
    path("services/", include("intake.urls")),
    path("assistant/", include("assistant.urls")),
    path("", include("publicsite.urls")),
]
urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
