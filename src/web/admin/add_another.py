"""An add page's "Save and add another" opens the next add page filled in (#5594).

Previously Django's "Save and add another" saved the row and opened an empty add page,
so a run of rows that differ by one field (a ladder of ranks, variants of a template)
was typed out in full each time. "Save as new" (#4094) already keeps the values, but
Django draws it on a saved row's page only, and a run of rows starts on the add page.

Now the button's redirect names the row it just saved (``?_copy_of=<pk>``), and an add
page opened that way starts with that row's values in every field and one filled-in
row for each row its inlines hold under it. Nothing is written until staff save, and
the page is an ordinary add page: what it saves is a new row with new inline rows.

``ArxAdminSite.register`` applies ``AddAnotherKeepsFieldsMixin`` to every first-party
admin, the same set "Save as new" covers, so no admin has to list it.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from django.contrib.admin import ModelAdmin
from django.contrib.admin.options import IS_POPUP_VAR
from django.db.models import Model
from django.forms import BaseFormSet
from django.forms.models import BaseInlineFormSet, model_to_dict
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect, QueryDict

#: The add page's query parameter naming the saved row the page is filled in from.
COPY_OF_VAR = "_copy_of"

#: Django's name for the "Save and add another" submit button.
_ADD_ANOTHER_VAR = "_addanother"


def _with_rows_filled_in(
    formset_class: type[BaseFormSet], rows: list[dict[str, Any]]
) -> type[BaseFormSet]:
    """``formset_class`` showing one extra, unsaved form for each of ``rows``.

    The values go in as each extra form's initial, on a page that is not a post. The
    post that follows builds the plain formset with no initial, so every row that
    holds a value differs from an empty form and is saved.
    """

    def __init__(self: BaseFormSet, *args: Any, **kwargs: Any) -> None:  # noqa: N807
        kwargs.setdefault("initial", rows)
        formset_class.__init__(self, *args, **kwargs)

    return type(
        formset_class.__name__,
        (formset_class,),
        {"__init__": __init__, "extra": max(formset_class.extra, len(rows))},
    )


class AddAnotherKeepsFieldsMixin:
    """For a ``ModelAdmin``: "Save and add another" keeps the saved row's values."""

    def response_add(
        self, request: HttpRequest, obj: Model, post_url_continue: str | None = None
    ) -> HttpResponse:
        response = super().response_add(request, obj, post_url_continue)
        if (
            _ADD_ANOTHER_VAR not in request.POST
            or IS_POPUP_VAR in request.POST
            or not isinstance(response, HttpResponseRedirect)
        ):
            return response
        parts = urlsplit(response.url)
        query = QueryDict(parts.query, mutable=True)
        query[COPY_OF_VAR] = str(obj.pk)
        response["Location"] = urlunsplit(parts._replace(query=query.urlencode()))
        return response

    def _row_to_copy(self, request: HttpRequest) -> Model | None:
        """The saved row an add page is filled in from, when the viewer may open it."""
        value = request.GET.get(COPY_OF_VAR)
        if request.method != "GET" or not value:
            return None
        # Through ``super()`` so an admin's own ``get_object`` or permission rule is the
        # one asked: this mixin is first in the admin's MRO.
        row = super().get_object(request, value)
        if row is None or not super().has_view_or_change_permission(request, row):
            return None
        return row

    def get_changeform_initial_data(self, request: HttpRequest) -> dict[str, Any]:
        initial = super().get_changeform_initial_data(request)
        row = self._row_to_copy(request)
        if row is not None:
            initial.update(model_to_dict(row))
        return initial

    def get_formsets_with_inlines(
        self, request: HttpRequest, obj: Model | None = None
    ) -> Iterator[tuple[type[BaseFormSet], Any]]:
        row = self._row_to_copy(request) if obj is None else None
        for formset, inline in super().get_formsets_with_inlines(request, obj):
            # Only an inline tied to its parent by a foreign key has "the rows under
            # this one" to read; a generic inline's formset is not a BaseInlineFormSet.
            if row is None or not issubclass(formset, BaseInlineFormSet):
                yield formset, inline
                continue
            fk = formset.fk
            skipped = {fk.name, inline.model._meta.pk.name}  # noqa: SLF001
            names = [name for name in formset.form.base_fields if name not in skipped]
            under_it = inline.get_queryset(request).filter(**{fk.name: row})
            rows = [model_to_dict(child, fields=names) for child in under_it]
            yield _with_rows_filled_in(formset, rows), inline


def with_add_another_keeping_fields(admin_class: type[ModelAdmin]) -> type[ModelAdmin]:
    """``admin_class`` with ``AddAnotherKeepsFieldsMixin`` first in its MRO."""
    if issubclass(admin_class, AddAnotherKeepsFieldsMixin):
        return admin_class
    return type(
        admin_class.__name__,
        (AddAnotherKeepsFieldsMixin, admin_class),
        {
            "__module__": admin_class.__module__,
            "__qualname__": admin_class.__qualname__,
            "__doc__": admin_class.__doc__,
        },
    )
