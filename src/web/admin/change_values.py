"""A stock admin save records what it changed, and the History page shows it (#5599).

Previously a row's History page said which fields a save changed ("Changed Label.") and
never what they changed from or to. Now each "changed" item of Django's own change record
(``LogEntry.change_message``, a JSON list) also carries ``values``: for each changed field
its label, its value before and its value after, as the text a person reads. Django's
reader ignores the extra key, so every History sentence is as it was.

``ArxAdminSite.register`` applies ``RecordsChangedValuesMixin`` to every first-party
admin. ``recorded_changes`` reads a record back for the History template
(``templatetags/history_tags.py``). An entry saved before this change has no ``values``
and shows its sentence alone. See ADR-5599 for why the values live in Django's record and
not in a table of their own.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import asdict, dataclass
from datetime import datetime
import json
from typing import Any

from django.db.models import Model, QuerySet
from django.forms import (
    BaseForm,
    BaseFormSet,
    ChoiceField,
    Field,
    FileField,
    ModelChoiceField,
    ModelMultipleChoiceField,
    PasswordInput,
)
from django.http import HttpRequest
from django.utils import timezone
from django.utils.choices import flatten_choices
from django.utils.translation import override as translation_override

#: Keys of Django's change record, and the one this module adds beside ``fields``.
_CHANGED = "changed"
_NAME = "name"
_OBJECT = "object"
_VALUES = "values"
_FIELD = "field"
_BEFORE = "before"
_AFTER = "after"


@dataclass(frozen=True)
class FieldChange:
    """One field of one save: what it held before and after."""

    field: str
    before: str
    after: str


@dataclass(frozen=True)
class ChangeGroup:
    """The changes a save made to one row: the row itself (no heading) or a row under it."""

    heading: str
    changes: list[FieldChange]


def _related_rows(field: ModelChoiceField, values: Iterable[Any]) -> list[Any]:
    """The rows ``values`` name: rows as they are, anything else looked up by key."""
    values = list(values)
    if all(isinstance(value, Model) for value in values):
        return values
    key = field.to_field_name or "pk"
    # Every row of the model, not ``field.queryset``: the value before a change may be a
    # row the field no longer offers.
    return list(field.queryset.model._default_manager.filter(**{f"{key}__in": values}))  # noqa: SLF001


def _many(values: Iterable[Any]) -> str:
    return ", ".join(sorted(str(value) for value in values))


def _choice_text(field: ChoiceField, value: Any) -> str:
    """A related row's name, or a choice's label, for the value of a pick list."""
    if isinstance(field, ModelMultipleChoiceField):
        return _many(_related_rows(field, value))
    if isinstance(field, ModelChoiceField):
        rows = _related_rows(field, [value])
        return str(rows[0]) if rows else str(value)
    labels = {str(key): str(label) for key, label in flatten_choices(field.choices)}
    if isinstance(value, (list, tuple, set)):
        return _many(labels.get(str(item), item) for item in value)
    return labels.get(str(value), str(value))


def _plain_text(value: Any) -> str:
    """A value that is not a pick from a list, as text."""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    if isinstance(value, datetime) and timezone.is_aware(value):
        # The stored value is in UTC and the posted one in the current time zone: one
        # moment must read the same on both sides.
        return timezone.localtime(value).strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, (set, QuerySet)):
        return _many(value)
    if isinstance(value, (list, tuple)):
        return ", ".join(str(item) for item in value)
    return str(value)


def _text(field: Field, value: Any) -> str:
    """``value`` of ``field`` as the text a person reads on the form."""
    if value is None or value == "" or (isinstance(field, FileField) and value is False):
        return ""
    if isinstance(field, ChoiceField):
        return _choice_text(field, value)
    return _plain_text(value)


def _values_of(form: BaseForm, changed: Iterable[str]) -> list[dict[str, str]]:
    """Before and after of each changed field of ``form``, in the shape the record stores."""
    values = []
    for name in changed:
        field = form.fields.get(name)
        # A password box is never recorded: the sentence names the field and no more.
        if field is None or isinstance(field.widget, PasswordInput):
            continue
        values.append(
            {
                _FIELD: str(field.label or name),
                # The same value Django compared the posted one with to call the field changed.
                _BEFORE: _text(field, form.get_initial_for_field(field, name)),
                _AFTER: _text(field, form.cleaned_data.get(name)),
            }
        )
    return values


def _changed_inline_forms(formsets: Iterable[BaseFormSet]) -> Iterator[tuple[BaseForm, list[str]]]:
    """Each changed row under the parent with its form, in the order Django records them."""
    for formset in formsets:
        forms = {id(row_form.instance): row_form for row_form in formset.forms}
        for row, changed in formset.changed_objects:
            row_form = forms.get(id(row))
            if row_form is not None:
                yield row_form, changed


def with_values(
    message: list[dict[str, Any]], form: BaseForm, formsets: Iterable[BaseFormSet] | None
) -> list[dict[str, Any]]:
    """``message``, Django's change record, with before and after on its "changed" items."""
    changed_items = [item[_CHANGED] for item in message if _CHANGED in item]
    own = [item for item in changed_items if _NAME not in item]
    under = [item for item in changed_items if _NAME in item]
    inline_forms = list(_changed_inline_forms(formsets or ()))
    # Stored untranslated, as Django stores the labels in the same record.
    with translation_override(None):
        for item in own:
            item[_VALUES] = _values_of(form, form.changed_data)
        # Django lists one item per changed row, formset by formset, as this walk does.
        # If the two ever disagree, the record keeps Django's sentence and gains no values.
        if len(under) == len(inline_forms):
            for item, (row_form, changed) in zip(under, inline_forms, strict=True):
                item[_VALUES] = _values_of(row_form, changed)
    return message


def change_record(changes: Iterable[FieldChange]) -> list[dict[str, Any]]:
    """A change record for a row no form saved: the fields it changed, with their values."""
    values = [asdict(change) for change in changes]
    return [{_CHANGED: {"fields": [value[_FIELD] for value in values], _VALUES: values}}]


def recorded_changes(change_message: str) -> list[ChangeGroup]:
    """The before and after values a stored change record holds, one group per row."""
    if not change_message.startswith("["):
        return []
    try:
        message = json.loads(change_message)
    except json.JSONDecodeError:
        return []
    groups = []
    for item in message:
        changed = item.get(_CHANGED) if isinstance(item, dict) else None
        if not changed or not changed.get(_VALUES):
            continue
        heading = ""
        if _NAME in changed:
            heading = f"{changed[_NAME]} “{changed.get(_OBJECT, '')}”"
        changes = [
            FieldChange(value[_FIELD], value[_BEFORE], value[_AFTER]) for value in changed[_VALUES]
        ]
        groups.append(ChangeGroup(heading, changes))
    return groups


class RecordsChangedValuesMixin:
    """For a ``ModelAdmin``: each change record says what every changed field held."""

    def construct_change_message(
        self,
        request: HttpRequest,
        form: BaseForm,
        formsets: Iterable[BaseFormSet] | None,
        add: bool = False,
    ) -> list[dict[str, Any]]:
        message = super().construct_change_message(request, form, formsets, add)
        return with_values(message, form, formsets)
