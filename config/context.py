from django.utils.functional import SimpleLazyObject

from publicsite.catalog import NAVIGATION, PAGES
from publicsite.models import ContactDetails, SchoolProfile

MENU = [(label, [(slug, *PAGES[slug]) for slug in slugs], photo) for label, slugs, photo in NAVIGATION]


def school(request):
    """Lazy values, so pages that do not use them cost no queries."""
    def unread():
        user = getattr(request, "user", None)
        return user.school_notifications.filter(read=False).count() if user and user.is_authenticated else 0
    return {
        "navigation": MENU,
        "school": SimpleLazyObject(SchoolProfile.load),
        "office_contact": SimpleLazyObject(lambda: ContactDetails.objects.first() or ContactDetails()),
        "unread_notifications": SimpleLazyObject(unread),
    }
