"""A new credited row in the stock admin starts credited to the operator.

Previously every add form, and every new inline row, showed four blank credit fields
(written by, written on, reviewed by, reviewed on) that staff filled in by hand for rows
they had just written themselves. Now a new row's credit fields start filled in with the
operator's own linked ``ContentContributor`` and today's date, the same crediting the table
pastes already do (owner ruling 2026-11-07). The fields stay editable, so a row someone
else wrote can still be credited to them. Rows that already exist keep what they hold:
a bound or saved form reads its instance's values, never a field's initial.

``ArxAdminSite.register`` applies ``CreditDefaultsMixin`` to every admin whose model, or a
declared inline's model, is credited content, so no admin has to list it.
"""

from __future__ import annotations

from collections.abc import Iterator
import copy
from typing import Any

from django.contrib.admin import ModelAdmin
from django.db.models import Model
from django.forms import BaseFormSet, Field
from django.http import HttpRequest
from django.utils import timezone

from world.contributors.models import CreditedContent

_WRITER_FIELDS = ("written_by", "reviewed_by")
_DATE_FIELDS = ("written_on", "reviewed_on")


def _is_credited(model: type[Model] | None) -> bool:
    return model is not None and issubclass(model, CreditedContent)


def prefill_credit_fields(base_fields: dict[str, Field], request: HttpRequest) -> None:
    """Give the credit fields in ``base_fields`` the operator and today as their initial.

    Each field is copied before its initial is set: a form that declares a credit field
    itself shares that field object across requests, and one operator's name must never
    become another's default. An operator with no linked contributor gets nothing filled.
    """
    from web.admin.authoring.contributors import current_contributor  # noqa: PLC0415

    contributor = current_contributor(request.user)
    if contributor is None:
        return
    for name in _WRITER_FIELDS:
        if name in base_fields:
            field = copy.copy(base_fields[name])
            field.initial = contributor.pk
            base_fields[name] = field
    for name in _DATE_FIELDS:
        if name in base_fields:
            field = copy.copy(base_fields[name])
            field.initial = timezone.localdate
            base_fields[name] = field


class CreditDefaultsMixin:
    """For a ``ModelAdmin``: new credited rows start credited to the operator."""

    def get_form(
        self, request: HttpRequest, obj: Model | None = None, change: bool = False, **kwargs: Any
    ):
        form = super().get_form(request, obj, change=change, **kwargs)
        if obj is None and _is_credited(form._meta.model):  # noqa: SLF001
            prefill_credit_fields(form.base_fields, request)
        return form

    def get_formsets_with_inlines(
        self, request: HttpRequest, obj: Model | None = None
    ) -> Iterator[tuple[type[BaseFormSet], Any]]:
        # Only an inline's extra rows read a field's initial; its saved rows read their own.
        for formset, inline in super().get_formsets_with_inlines(request, obj):
            if _is_credited(formset.form._meta.model):  # noqa: SLF001
                prefill_credit_fields(formset.form.base_fields, request)
            yield formset, inline


def with_credit_defaults(model: type[Model], admin_class: type[ModelAdmin]) -> type[ModelAdmin]:
    """``admin_class`` with ``CreditDefaultsMixin`` first, when it can add credited rows."""
    if issubclass(admin_class, CreditDefaultsMixin):
        return admin_class
    inline_models = [inline.model for inline in admin_class.inlines]
    if not any(_is_credited(m) for m in [model, *inline_models]):
        return admin_class
    return type(
        admin_class.__name__,
        (CreditDefaultsMixin, admin_class),
        {
            "__module__": admin_class.__module__,
            "__qualname__": admin_class.__qualname__,
            "__doc__": admin_class.__doc__,
        },
    )
