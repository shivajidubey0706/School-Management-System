from django.contrib import admin
from .models import FAQ, Article, ContactDetails, Event, SchoolProfile, Testimonial

@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ("title","page","category","published","date","priority")
    list_filter = ("page","published","category")
    search_fields = ("title","text","category")
    fieldsets = ((None, {"fields": ("page", "title", "category", "text", "date", "priority", "published"), "description": "Publish only school-approved information. A published Home article in category Banner with an image supplies the homepage lead photograph. Use other Home articles for leadership messages, achievements and testimonials."}), ("Media", {"fields": ("image", "image_description", "document", "video_url")}), ("Last change", {"fields": ("updated",)}))
    list_per_page = 25
    readonly_fields = ("updated",)

@admin.register(ContactDetails)
class ContactAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return super().has_add_permission(request) and not ContactDetails.objects.exists()

@admin.register(SchoolProfile)
class ProfileAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return super().has_add_permission(request) and not SchoolProfile.objects.exists()

admin.site.register([FAQ, Event, Testimonial])
