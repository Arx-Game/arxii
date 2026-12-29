"""A static file's address with a version made from the file's content (#6093)."""

from functools import cache
import hashlib
from pathlib import Path

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@cache
def _digest(found: str) -> str:
    """A short name for what the file at ``found`` holds, read once per process."""
    return hashlib.sha256(Path(found).read_bytes()).hexdigest()[:12]


@register.simple_tag
def versioned_static(path: str) -> str:
    """The address of the static file ``path``, ending in ``?v=`` and its version.

    A browser, and the cache in front of the site, keep a file by its address. A script
    and a stylesheet that work as a pair have to reach the browser as a pair, so a file
    that changes takes a new address and the old copy answers nobody. A file the
    finders cannot locate keeps its plain address.
    """
    found = finders.find(path)
    address = static(path)
    return f"{address}?v={_digest(found)}" if isinstance(found, str) else address
