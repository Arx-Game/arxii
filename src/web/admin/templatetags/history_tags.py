"""Template filter for a row's History page (#5599)."""

from __future__ import annotations

from django import template
from django.contrib.admin.models import LogEntry

from web.admin.change_values import ChangeGroup, recorded_changes

register = template.Library()


@register.filter
def before_and_after(entry: LogEntry) -> list[ChangeGroup]:
    """What one History entry's save changed: each field's value before and after.

    Empty for an entry saved before #5599, an "Added." entry and a save that changed
    nothing, so the page shows the sentence alone.
    """
    return recorded_changes(entry.change_message)
