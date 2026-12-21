"""Shared Django admin helpers usable across every ``world`` sub-package (#3679).

A handful of hub models (``Resonance``, ``CapabilityType``, ``DamageType``, ...) are
referenced by FK/M2M from many unrelated apps. Hand-listing every consumer's
related_name in each admin goes stale the moment another app adds one more FK —
which is exactly how these models ended up admin-invisible in the first place.
``describe_reverse_relations`` instead derives the list from Django's own model
introspection, so it stays correct as new consumers are added.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from django.contrib import admin
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.db.models import Model
from django.forms.models import BaseInlineFormSet
from django.http import HttpRequest

if TYPE_CHECKING:
    from django.forms import BaseForm


#: The heading of the closed block that holds a form's rarely used boxes (#5622).
RARELY_CHANGED = "Rarely changed"

#: Django's class for a block or table that is drawn closed until staff open it.
CLOSED = "collapse"


def fieldsets_with_own_section(
    fields: Sequence[str], title: str, own: Sequence[str], *, closed: bool = False
) -> list[tuple[str | None, dict[str, list[str]]]]:
    """The default form's ``fields``, with the ``own`` columns moved into a titled section.

    An admin's ``get_fieldsets`` hands this ``self.get_fields(request, obj)``, so a column added
    to the model later still appears on the page (in the first, untitled section) without the
    admin being edited. ``closed`` draws the section closed until staff open it; Django opens
    it by itself when a box in it has an error.
    """
    rest = [name for name in fields if name not in own]
    section: dict[str, list[str]] = {"fields": list(own)}
    if closed:
        section["classes"] = [CLOSED]
    return [(None, {"fields": rest}), (title, section)]


class FoldedFieldsMixin:
    """For a ``ModelAdmin`` with no layout of its own: rarely used boxes sit in a closed block.

    The boxes named in ``folded_fields`` move to one block headed "Rarely changed" at the
    foot of the form (#5622). Every other box keeps the default order, so a column added to
    the model later still appears. An admin that sets ``fieldsets`` lays its own blocks out
    and is left alone.
    """

    folded_fields: Sequence[str] = ()

    def get_fieldsets(self, request: HttpRequest, obj: Model | None = None) -> Any:
        if self.fieldsets:
            return super().get_fieldsets(request, obj)
        fields = self.get_fields(request, obj)
        own = [name for name in self.folded_fields if name in fields]
        if not own:
            return [(None, {"fields": fields})]
        return fieldsets_with_own_section(fields, RARELY_CHANGED, own, closed=True)


class FoldedColumnsMixin:
    """For a table inline: the columns in ``folded_fields`` are hidden until staff ask (#5622).

    The table is drawn by ``admin/edit_inline/tabular_folded.html``, which hides those
    columns and adds a button, "Show N more columns". The table loads with them shown when
    one of them has an error. Hidden cells are still part of the form, so their values post
    and save as before.
    """

    folded_fields: Sequence[str] = ()
    template = "admin/edit_inline/tabular_folded.html"


class ClosedWhileEmptyMixin:
    """For an inline: the table is drawn closed while it holds no row (#5622).

    Django builds a new inline object for every request, builds its formset, and only then
    reads the inline's ``classes`` to draw the table. So the formset class returned here
    sets the closed class on that one inline object as it is built, from what the table
    is about to show: a saved row, a row "Save and add another" copied in, or a row the
    staff member typed on a save that was refused. Django also draws a closed table open
    when it has an error.
    """

    def get_formset(self, request: HttpRequest, obj: Model | None = None, **kwargs: Any) -> Any:
        formset = super().get_formset(request, obj, **kwargs)
        inline = self

        def __init__(self: BaseInlineFormSet, *args: Any, **kwargs: Any) -> None:  # noqa: N807
            formset.__init__(self, *args, **kwargs)
            inline.classes = None if _holds_a_row(self) else [CLOSED]

        return type(formset.__name__, (formset,), {"__init__": __init__})


def _holds_a_row(formset: BaseInlineFormSet) -> bool:
    """Whether the table has a saved row, a filled-in row, or a row typed into."""
    if formset.initial_form_count() or formset.initial_extra:
        return True
    return formset.is_bound and any(form.has_changed() for form in formset.extra_forms)


def describe_reverse_relations(obj: Model, *, exclude: frozenset[str] = frozenset()) -> str:
    """One entry per reverse FK/M2M/O2O relation on ``obj`` that has any rows.

    Read-only, admin-display use only — one query per relation (a handful, for the
    hub models this is built for), which is fine for a single detail-page render;
    do not call this from ``list_display`` (it is not prefetch-batched across rows).
    ``exclude`` names accessor names to skip (e.g. a relation already shown as its
    own inline or field elsewhere on the page).
    """
    if obj.pk is None:
        return "-"

    entries: list[str] = []
    for field in obj._meta.get_fields():  # noqa: SLF001
        if not (field.is_relation and field.auto_created and not field.concrete):
            continue
        accessor_name = field.get_accessor_name()
        if accessor_name in exclude:
            continue

        if field.one_to_one:
            try:
                related_obj = getattr(obj, accessor_name)
            except ObjectDoesNotExist:
                continue
            entries.append(f"{field.related_model._meta.verbose_name}: {related_obj}")  # noqa: SLF001
            continue

        count = getattr(obj, accessor_name).count()
        if not count:
            continue
        entries.append(f"{field.related_model._meta.verbose_name_plural}: {count}")  # noqa: SLF001

    return "; ".join(entries) if entries else "No connections found."


class EditOnlyAdmin(admin.ModelAdmin):
    """A page where staff correct rows play wrote: no add, and no delete from the page.

    The delete permission is refused only for one row. Django asks it with no row when
    it deletes a parent, so deleting a persona or a thread still takes these rows with it.
    """

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        return False

    def has_delete_permission(self, request: HttpRequest, obj: object = None) -> bool:
        return obj is None and super().has_delete_permission(request)

    def get_actions(self, request: HttpRequest):
        actions = super().get_actions(request)
        actions.pop("delete_selected", None)
        return actions


class OneRowPerFormSet(BaseInlineFormSet):
    """An inline formset that names the row a staff member doubled (#4380).

    Django's own check for a ``(parent, field)`` uniqueness rule answers
    "Please correct the duplicate data for gift." - true, and no help to the
    person reading it: it names neither the gift nor the fact that two rows
    are the problem. A staff member authoring a tradition read the gift-grant
    inline as one row per starting technique, put the same gift on two rows,
    and was refused with exactly that line.

    This base runs the same check first, from the model's own unique
    constraints and ``unique_together`` that include the inline's parent key,
    and marks each doubled row with a line that names the field and its value
    ("Gift 'Shadowcraft' is already on another row."). ``duplicate_hint`` lets
    an inline say what to do instead. Django's check still runs afterwards and
    finds nothing, because a row carrying an error is not a valid form. Every
    inline whose model has such a rule names this formset;
    ``web.admin.tests.test_inline_duplicate_rows`` enumerates them.
    """

    #: Appended to every duplicate-row message; an inline sets it to say what the
    #: author should do instead (for a tradition's gift grants: pick every special
    #: technique for a gift on that gift's one row).
    duplicate_hint: str = ""

    def clean(self) -> None:
        messages = self._mark_duplicate_rows()
        super().clean()
        if messages:
            # Three rows on one gift produce the same line twice; say it once here
            # (each doubled row still carries its own mark).
            raise ValidationError(list(dict.fromkeys(messages)))

    def _row_rules(self) -> list[tuple[str, ...]]:
        """The field sets, parent key left out, that must differ between two rows."""
        opts = self.model._meta  # noqa: SLF001
        rule_sets = [tuple(constraint.fields) for constraint in opts.total_unique_constraints]
        rule_sets.extend(tuple(names) for names in opts.unique_together)
        return [
            tuple(name for name in fields if name != self.fk.name)
            for fields in rule_sets
            if self.fk.name in fields and len(fields) > 1
        ]

    def _mark_duplicate_rows(self) -> list[str]:
        messages: list[str] = []
        for rule in self._row_rules():
            seen: set[tuple] = set()
            for form in self.forms:
                values = self._rule_values(form, rule)
                if values is None:
                    continue
                key = tuple(value.pk if isinstance(value, Model) else value for value in values)
                if key in seen:
                    message = self._duplicate_message(rule, values)
                    form.add_error(None, message)
                    messages.append(message)
                else:
                    seen.add(key)
        return messages

    @staticmethod
    def _rule_values(form: BaseForm, rule: tuple[str, ...]) -> list | None:
        """The row's values for ``rule``, or None when the row cannot take part.

        A blank extra row, a row marked for deletion, and a row that failed its
        own field validation all sit out; Django's field errors already cover the
        last of those.
        """
        data = form.cleaned_data
        if not data or data.get("DELETE"):
            return None
        if any(name not in data for name in rule):
            return None
        values = [data[name] for name in rule]
        if any(value is None for value in values):
            return None  # Django and Postgres both let NULLs repeat
        return values

    def _duplicate_message(self, rule: tuple[str, ...], values: list) -> str:
        opts = self.model._meta  # noqa: SLF001
        parts = []
        for name, value in zip(rule, values, strict=True):
            field = opts.get_field(name)
            shown = dict(field.flatchoices).get(value, value) if field.choices else value
            parts.append(f"{field.verbose_name} '{shown}'")
        verb = "is" if len(parts) == 1 else "are"
        text = f"{' and '.join(parts)} {verb} already on another row."
        text = text[0].upper() + text[1:]
        return f"{text} {self.duplicate_hint}".strip()
