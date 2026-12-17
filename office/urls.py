from django.urls import path
from . import views

app_name = "office"
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("analytics/", views.analytics, name="analytics"),
    path("receipts/<int:pk>/", views.print_receipt, name="receipt"),
    path("report-cards/<int:pk>/", views.print_report, name="report"),
    path("<slug:slug>/", views.listing, name="list"),
    path("<slug:slug>/add/", views.edit, name="add"),
    path("<slug:slug>/settings/", views.edit, name="edit_single"),
    path("<slug:slug>/export.<str:kind>", views.export, name="export"),
    path("<slug:slug>/<int:pk>/", views.detail, name="detail"),
    path("<slug:slug>/<int:pk>/edit/", views.edit, name="edit"),
    path("<slug:slug>/<int:pk>/delete/", views.delete, name="delete"),
    path("<slug:slug>/<int:pk>/file/<str:name>/", views.private_file, name="file"),
    path("<slug:slug>/<int:pk>/do/<slug:name>/", views.action, name="action"),
]
