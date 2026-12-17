from django.contrib import admin
from django.urls import reverse
from django.utils.html import format_html_join
from .models import Application, Enquiry


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = ("student_name", "grade", "guardian", "status", "created")
    list_filter = ("status", "grade", "created")
    search_fields = ("student_name", "guardian", "reference", "email")
    readonly_fields = ("reference", "created", "updated", "attachments")
    list_per_page = 30

    @admin.display(description="Supporting documents")
    def attachments(self, obj):
        if not obj or not obj.pk:
            return "No documents"
        return format_html_join(" ", '<a href="{}">Download document {}</a>',
            ((reverse("intake:document", args=[pk]), index)
             for index, pk in enumerate(obj.documents.values_list("pk", flat=True), 1))) or "No documents"


@admin.register(Enquiry)
class EnquiryAdmin(admin.ModelAdmin):
    list_display = ("name", "email", "kind", "resolved", "created")
    search_fields = ("name", "email", "message")
    list_filter = ("kind", "resolved", "created")
    readonly_fields = ("created",)
    list_per_page = 30


from .models import TeacherApplication, Confirmation


@admin.register(TeacherApplication)
class TeacherApplicationAdmin(admin.ModelAdmin):
    list_display = ("name", "subject", "qualification", "status", "created")
    search_fields = ("name", "email", "subject")
    list_filter = ("status", "subject")
    readonly_fields = ("reference", "created", "updated")
    exclude = ("resume", "photo")


@admin.register(Confirmation)
class ConfirmationAdmin(admin.ModelAdmin):
    list_display = ("recipient", "subject", "delivered", "created")
    list_filter = ("delivered",)
    readonly_fields = ("recipient", "subject", "body", "delivered", "created")
    actions = ("retry",)

    def has_add_permission(self, request):
        return False

    @admin.action(description="Retry pending confirmations", permissions=["change"])
    def retry(self, request, queryset):
        from .notifications import deliver
        count = sum(deliver(pk) for pk in queryset.filter(delivered=False).values_list("pk", flat=True))
        self.message_user(request, f"{count} confirmations accepted by the mail backend.")
