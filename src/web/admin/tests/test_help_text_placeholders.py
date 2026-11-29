"""Admin pages render help text as HTML, so a placeholder in angle brackets vanishes."""

from __future__ import annotations

from collections.abc import Iterator
from html.parser import HTMLParser

from django.contrib import admin
from django.contrib.admin.utils import help_text_for_field
from django.test import RequestFactory, TestCase, tag

from evennia_extensions.factories import AccountFactory

#: The markup help text is meant to carry. Any other tag is prose the browser swallows.
_MARKUP = frozenset({"a", "b", "br", "code", "em", "i", "li", "ol", "p", "span", "strong", "ul"})


class _SwallowedTags(HTMLParser):
    """Collects the tags a browser would read where the author wrote prose."""

    def __init__(self) -> None:
        super().__init__()
        self.found: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:  # noqa: ARG002
        if tag not in _MARKUP:
            self.found.append(self.get_starttag_text() or tag)


def _swallowed(help_text: object) -> list[str]:
    parser = _SwallowedTags()
    parser.feed(str(help_text or ""))
    parser.close()
    return parser.found


@tag("regression")
class AdminHelpTextPlaceholderTests(TestCase):
    """Regression for #5177.

    The corruption config page showed "the condition reads 'Intrusive Thoughts: '": the
    ``<resonance>`` in the help text became an unknown HTML element.
    """

    def test_no_admin_form_swallows_part_of_its_help_text(self) -> None:
        request = RequestFactory().get("/admin/")
        request.user = AccountFactory(is_staff=True, is_superuser=True)

        offenders = {}
        for model_admin in admin.site._registry.values():
            for where, help_text in self._help_texts(model_admin, request):
                if tags := _swallowed(help_text):
                    offenders[where] = tags

        self.assertEqual(offenders, {})

    def _help_texts(self, model_admin, request) -> Iterator[tuple[str, object]]:
        """Every help text one admin's add page draws, its inlines included."""
        name = type(model_admin).__name__
        yield from self._form_help(name, model_admin, model_admin.get_form(request), request)
        for _, options in model_admin.get_fieldsets(request):
            yield f"{name} fieldset", options.get("description")
        for inline in model_admin.get_inline_instances(request):
            form = inline.get_formset(request).form
            yield from self._form_help(f"{name} > {type(inline).__name__}", inline, form, request)

    def _form_help(self, name, owner, form, request) -> Iterator[tuple[str, object]]:
        for field_name, field in form.base_fields.items():
            yield f"{name}.{field_name}", field.help_text
        for field_name in owner.get_readonly_fields(request):
            if isinstance(field_name, str):
                yield f"{name}.{field_name}", help_text_for_field(field_name, owner.model)
