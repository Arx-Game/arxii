"""Template tag for a table inline with folded columns (#5622)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from django import template
from django.contrib.admin.utils import flatten_fieldsets

register = template.Library()


@dataclass(frozen=True)
class FoldedColumns:
    """The columns one table hides until staff ask, and whether it loads with them shown."""

    names: list[str]
    open: bool


@register.simple_tag
def folded_columns(inline_admin_formset: Any) -> FoldedColumns:
    """The folded columns of the table ``inline_admin_formset`` draws.

    The names come from the inline's ``folded_fields``
    (``world.admin_utils.FoldedColumnsMixin``), less any the table does not show. The
    table loads open when a folded column of any row has an error, so a refused save
    never hides its reason.
    """
    shown = flatten_fieldsets(inline_admin_formset.fieldsets)
    # Only a FoldedColumnsMixin inline draws with the template that calls this tag.
    names = [name for name in inline_admin_formset.opts.folded_fields if name in shown]
    has_error = any(
        name in form.errors for form in inline_admin_formset.formset.forms for name in names
    )
    return FoldedColumns(names=names, open=has_error)
