"""Help text that names a placeholder in angle brackets, shown as written.

Django admin renders help text as HTML, so ``'Compulsion: <resonance>'`` reaches the
page as ``'Compulsion: '``: the browser reads the placeholder as an element. Escaping
at the form field shows the sentence whole and leaves the model, and so its
migrations, unchanged. ``web/admin/tests/test_help_text_placeholders.py`` fails for
any admin page that swallows part of a help text.
"""

from __future__ import annotations

from typing import Any

from django.db.models import Field
from django.forms import Field as FormField
from django.http import HttpRequest
from django.utils.html import escape


class LiteralHelpTextMixin:
    """For a ``ModelAdmin`` or inline: ``literal_help_fields`` hold prose, not markup."""

    literal_help_fields: tuple[str, ...] = ()

    def formfield_for_dbfield(
        self, db_field: Field, request: HttpRequest, **kwargs: Any
    ) -> FormField | None:
        if db_field.name in self.literal_help_fields:
            kwargs["help_text"] = escape(db_field.help_text)
        return super().formfield_for_dbfield(db_field, request, **kwargs)
