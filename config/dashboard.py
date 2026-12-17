from django.apps import apps
from django.contrib import admin

def dashboard(request):
    if request.path != "/admin/" or not request.user.is_active or not request.user.is_staff:
        return {}
    totals = []
    for model, manager in admin.site._registry.items():
        if model._meta.app_label in {"records", "intake", "publicsite"} and manager.has_view_permission(request):
            totals.append((str(model._meta.verbose_name_plural).capitalize(), manager.get_queryset(request).count()))
    return {"office_totals": sorted(totals)}
