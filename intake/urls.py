from django.urls import path
from . import views
from .models import Enquiry

app_name = "intake"
urlpatterns = [
    path("teach/", views.teacher_apply, name="teacher_apply"),
    path("teach/track/", views.teacher_track, name="teacher_track"),
    path("apply/", views.apply, name="apply"),
    path("track/", views.track, name="track"),
    path("track/correct/", views.correct, name="correct"),
    path("admission-enquiry/", views.enquiry, {"kind": Enquiry.Kind.ADMISSION}, name="admission_enquiry"),
    path("contact/", views.enquiry, {"kind": Enquiry.Kind.CONTACT}, name="contact"),
    path("receipt/", views.receipt, name="receipt"),
    path("documents/<int:pk>/", views.document, name="document"),
    path("applicants/<int:pk>/<str:kind>/", views.applicant_file, name="applicant_file"),
]
