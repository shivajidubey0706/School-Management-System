"""Line icons drawn as inline SVG, so pages need no icon font or extra request."""
from django import template
from django.utils.safestring import mark_safe

register = template.Library()
PATHS = {
    "home": "M3 11 12 4l9 7M5 10v10h5v-6h4v6h5V10",
    "users": "M9 11a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7ZM2.5 20a6.5 6.5 0 0 1 13 0M16 4.5a3.5 3.5 0 0 1 0 6.3M18 14.5a6.5 6.5 0 0 1 3.5 5.5",
    "user": "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM4 21a8 8 0 0 1 16 0",
    "cap": "m2 9 10-5 10 5-10 5zM6 11.5V16c0 1.5 2.7 3 6 3s6-1.5 6-3v-4.5M22 9v6",
    "briefcase": "M3 8h18v12H3zM8 8V5a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v3M3 13h18",
    "book": "M12 6c-2-1.6-5-2-9-2v14c4 0 7 .4 9 2 2-1.6 5-2 9-2V4c-4 0-7 .4-9 2ZM12 6v14",
    "calendar": "M4 6h16v15H4zM4 10.5h16M8 3v5M16 3v5",
    "clock": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM12 7v5l3.5 2",
    "check": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18Zm-4-9 3 3 5-6",
    "clipboard": "M6 5h12v16H6zM9 3h6v4H9zM9 12h6M9 16h4",
    "chart": "M4 4v16h16M8.5 16v-4M13 16V8M17.5 16v-6",
    "rupee": "M7 4h10M7 8.5h10M7 4h3.5a4.5 4.5 0 0 1 0 9H7l7 7",
    "receipt": "M5 3v18l2.3-1.5L9.6 21l2.4-1.5 2.4 1.5 2.3-1.5L19 21V3zM9 8h6M9 12h6",
    "card": "M3 5h18v14H3zM3 10h18M7 15h3",
    "inbox": "M4 5h16l1 9v5H3v-5zM3 14h5l1.5 2.5h5L16 14h5",
    "mail": "M3 5h18v14H3zm0 1 9 7 9-7",
    "bell": "M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15zM10 21h4",
    "file": "M6 3h8l4 4v14H6zM14 3v4h4M9 13h6M9 17h6",
    "image": "M3 4h18v16H3zM3 17l5.5-5.5 4 4 3-3L21 18M15.5 9.2h.01",
    "star": "m12 3 2.7 5.8 6.3.8-4.6 4.4 1.2 6.3L12 17.2l-5.6 3.1L7.6 14 3 9.6l6.3-.8z",
    "help": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM9.5 9.5a2.5 2.5 0 1 1 3.6 2.2c-.8.4-1.1.9-1.1 1.8M12 16.6h.01",
    "sliders": "M4 7h9M17 7h3M4 17h3M11 17h9M15 9.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5ZM9 19.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5Z",
    "shield": "M12 3 5 6v5c0 5 3 8.3 7 10 4-1.7 7-5 7-10V6z",
    "key": "M8 16.500a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9ZM12.5 12H21M18 12v3.5",
    "history": "M4 12a8 8 0 1 0 2.6-5.900L4 8.500M4 4v4.500h4.500M12 8v4.500l3 1.8",
    "chat": "M4 5h16v11H10l-5 4v-4H4z",
    "phone": "M6 3h3.500l1.5 5-2.2 1.500a12 12 0 0 0 5.7 5.700L16 13l5 1.500V18a3 3 0 0 1-3 3C10.3 21 3 13.7 3 6a3 3 0 0 1 3-3Z",
    "pin": "M12 21.500S5 15 5 9.800a7 7 0 0 1 14 0C19 15 12 21.5 12 21.500ZM12 12.500a2.7 2.7 0 1 0 0-5.4 2.7 2.7 0 0 0 0 5.400Z",
    "arrow": "M4 12h16M14 6l6 6-6 6",
    "search": "M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13ZM15.5 15.5 21 21",
    "globe": "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM3 12h18M12 3c5 5.5 5 12.5 0 18-5-5.5-5-12.5 0-18Z",
    "logout": "M10 4H4v16h6M15 8l4 4-4 4M19 12H9",
    "megaphone": "M4 10v4h3l9 4V6l-9 4zM19 9.500v5M7.5 14l1.5 5.500h2.500L10 15",
    "building": "M4 21V8l8-4 8 4v13M2.5 21h19M9.5 21v-5a2.5 2.5 0 0 1 5 0v5M8 11h.01M12 11h.01M16 11h.01",
    "trophy": "M7 4h10v5a5 5 0 0 1-10 0zM7 5.500H3.500C3.5 9 5 11 7.5 11M17 5.500h3.500C20.5 9 19 11 16.5 11M12 14v4M8 21h8M9.5 18h5v3h-5z",
    "layers": "m12 3 9 5-9 5-9-5zM3 12.500l9 5 9-5M3 17l9 5 9-5",
    "link": "M10 14a4 4 0 0 0 5.7 0l3.6-3.600a4 4 0 0 0-5.7-5.700L12.5 6M14 10a4 4 0 0 0-5.7 0l-3.6 3.600a4 4 0 0 0 5.7 5.700l1.1-1.2",
    "plus": "M12 5v14M5 12h14",
    "facebook": "M14.5 21v-8h3l.500-3.500h-3.500V7.500c0-1.2.500-2 2-2H18V2.300c-4.5-.700-7 1-7 4.700v2.500H8V13h3v8",
    "instagram": "M7.5 3h9A4.5 4.5 0 0 1 21 7.500v9a4.5 4.5 0 0 1-4.5 4.500h-9A4.5 4.5 0 0 1 3 16.500v-9A4.5 4.5 0 0 1 7.5 3ZM12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8ZM17 7h.01",
    "youtube": "M5 5.500h14a2.5 2.5 0 0 1 2.5 2.500v8a2.5 2.5 0 0 1-2.5 2.500H5A2.5 2.5 0 0 1 2.5 16V8A2.5 2.5 0 0 1 5 5.500ZM10 9v6l5-3z",
}


@register.simple_tag
def icon(name):
    path = PATHS.get(name, PATHS["file"])
    return mark_safe(f'<svg class="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
                     f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="{path}"/></svg>')
