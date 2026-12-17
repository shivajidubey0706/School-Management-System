import re

from django import template
from django.utils.html import conditional_escape
from django.utils.safestring import mark_safe

register = template.Library()
PATH = re.compile(r"(?<![\w/:.])/(?:[a-z0-9-]+/)+")


@register.filter
def link_paths(text):
    """Turn this website's own paths, such as /contact/, into links."""
    return mark_safe(PATH.sub(lambda m: f'<a href="{m[0]}">{m[0]}</a>', conditional_escape(text)))
