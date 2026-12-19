"""Credit on a stock admin page is automatic, and shown on a row's History page (#5596).

Previously every add and change form for credited content showed four credit fields
(written by, written on, reviewed by, reviewed on), every inline row repeated them as
four more columns, and staff filled them in or left them. Now no form or inline holds
them (owner ruling 2026-12-18: "hide the authoring info and make it automatic"):

- a new row is written and reviewed by the operator, dated today (ruling 2026-12-08);
- the first change to a row with no credit credits it the same way ("first time one is
  changed it should credit me (or whichever staff member is doing it)");
- a row that already has a writer keeps it, whoever edits the row.

A row's History page is the one place the admin shows credit ("they shouldn't appear in
admin save the history section"): who wrote and reviewed the row, the same for each row
its credited inlines hold, and a "Change credit" link to a page of the four fields, for
crediting someone else by hand.

``ArxAdminSite.register`` applies ``AutomaticCreditMixin`` to every admin whose model, or
a declared inline's model, is credited content, so no admin has to list it. The system
check ``web_admin.E001`` fails an admin or inline that names a credit field.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from django.contrib import messages
from django.contrib.admin import ModelAdmin
from django.contrib.admin.utils import construct_change_message, quote, unquote
from django.core.exceptions import PermissionDenied
from django.db.models import Model
from django.forms import (
    BaseFormSet,
    DateField,
    DateInput,
    Form,
    ModelChoiceField,
    ModelForm,
)
from django.forms.models import BaseInlineFormSet
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import URLPattern, path, reverse
from django.utils import timezone

from web.admin import with_mixin_first
from web.admin.change_values import with_values
from web.admin.checks import CREDIT_FIELD_NAMES
from web.admin.paste_common import paste_contributor
from world.contributors.models import ContentContributor, CreditedContent

_CREDIT_TEMPLATE = "admin/credit_form.html"
_NO_CONTRIBUTOR = (
    "{what} saved with no credit: the name {name} already belongs to another account's "
    "contributor. Choose a name to write under on the Authoring Workbench, then set the "
    "credit from the row's History page."
)


def _date_field(label: str) -> DateField:
    widget = DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    return DateField(label=label, required=False, widget=widget)


def _contributor_field(label: str) -> ModelChoiceField:
    return ModelChoiceField(
        label=label, required=False, queryset=ContentContributor.objects.order_by("name")
    )


class CreditForm(Form):
    """The four credit fields of one row, named as ``CreditedContent`` names them.

    A plain form, not a model form: it never writes a posted value onto the shared row
    before the post is known to be good (#4626), and it does not run the row's own
    ``clean()``, whose errors name fields this page does not hold.
    """

    written_by = _contributor_field("Written by")
    written_on = _date_field("Written on")
    reviewed_by = _contributor_field("Reviewed by")
    reviewed_on = _date_field("Reviewed on")


def _is_credited(model: type[Model] | None) -> bool:
    return model is not None and issubclass(model, CreditedContent)


def _without_credit(names: Any) -> list[str]:
    """``names`` (an ``exclude``, or None) with the four credit fields added."""
    return [*(names or ()), *CREDIT_FIELD_NAMES]


def _form_meta_exclude(options: Any) -> Any:
    """The ``exclude`` a ModelAdmin or inline's own form declares, which Django reads
    only while the admin's ``exclude`` is None, so setting one must carry it over."""
    # The bare ``forms.ModelForm`` an admin starts from has no ``_meta``.
    if not hasattr(options.form, "_meta"):
        return None
    return options.form._meta.exclude  # noqa: SLF001


def stamp_if_uncredited(row: CreditedContent, contributor: ContentContributor) -> None:
    """``row`` is written and reviewed by ``contributor`` today, unless it has a writer.

    Sets the values and leaves the save to the caller, which is about to save the row.
    """
    if row.written_by_id is not None:
        return
    today = timezone.localdate()
    row.written_by = contributor
    row.written_on = today
    if row.reviewed_by_id is None:
        row.reviewed_by = contributor
        row.reviewed_on = today


@dataclass(frozen=True)
class RowCredit:
    """What the History page says about one row's credit."""

    name: str
    written_by: ContentContributor | None
    written_on: date | None
    reviewed_by: ContentContributor | None
    reviewed_on: date | None


@dataclass(frozen=True)
class InlineCredit:
    """The credit of one inline's rows under the row whose History page is open."""

    heading: str
    rows: list[RowCredit]


def _credit_of(row: CreditedContent) -> RowCredit:
    return RowCredit(
        name=str(row),
        written_by=row.written_by,
        written_on=row.written_on,
        reviewed_by=row.reviewed_by,
        reviewed_on=row.reviewed_on,
    )


class AutomaticCreditMixin:
    """For a ``ModelAdmin``: credit is off the form, set on save, shown under History."""

    # --- The fields are on no form -----------------------------------------------------

    def get_exclude(self, request: HttpRequest, obj: Model | None = None) -> Any:
        exclude = super().get_exclude(request, obj)
        if not _is_credited(self.model):
            return exclude
        return _without_credit(exclude if exclude is not None else _form_meta_exclude(self))

    def get_inline_instances(self, request: HttpRequest, obj: Model | None = None) -> list[Any]:
        # Django builds each inline anew for every call, so this changes no shared object.
        inlines = super().get_inline_instances(request, obj)
        for inline in inlines:
            if _is_credited(inline.model):
                own = inline.exclude if inline.exclude is not None else _form_meta_exclude(inline)
                inline.exclude = _without_credit(own)
        return inlines

    # --- Credit is set on save ---------------------------------------------------------

    def _credit(self, request: HttpRequest, rows: list[Any], what: str) -> None:
        """Credit each of ``rows`` that has no writer to the operator, before it is saved."""
        uncredited = [row for row in rows if row.written_by_id is None]
        if not uncredited:
            return
        try:
            contributor = paste_contributor(request.user)
        except ValueError:
            text = _NO_CONTRIBUTOR.format(what=what, name=request.user.username)
            self.message_user(request, text, messages.WARNING)
            return
        for row in uncredited:
            stamp_if_uncredited(row, contributor)

    def save_model(self, request: HttpRequest, obj: Model, form: ModelForm, change: bool) -> None:
        if isinstance(obj, CreditedContent) and (not change or form.has_changed()):
            self._credit(request, [obj], "This row was")
        super().save_model(request, obj, form, change)

    def save_formset(
        self, request: HttpRequest, form: ModelForm, formset: BaseFormSet, change: bool
    ) -> None:
        if _is_credited(formset.model):
            deleted = formset.deleted_forms
            rows = [
                row_form.instance
                for row_form in formset.forms
                if row_form.has_changed() and row_form not in deleted
            ]
            self._credit(request, rows, "The rows under it were")
        super().save_formset(request, form, formset, change)

    # --- The History page shows it, and is where it is changed by hand -------------------

    def get_urls(self) -> list[URLPattern]:
        urls = super().get_urls()
        if not _is_credited(self.model):
            return urls
        opts = self.opts
        credit = path(
            "<path:object_id>/credit/",
            self.admin_site.admin_view(self.credit_view),
            name=f"{opts.app_label}_{opts.model_name}_credit",
        )
        # Before Django's own, whose last pattern takes any path under the row.
        return [credit, *urls]

    def _admin_url(self, page: str, obj: Model) -> str:
        opts = self.opts
        name = f"{self.admin_site.name}:{opts.app_label}_{opts.model_name}_{page}"
        return reverse(name, args=[quote(obj.pk)])

    def _inline_credit(self, request: HttpRequest, obj: Model) -> list[InlineCredit]:
        """Each credited inline's rows under ``obj``, with who wrote and reviewed each."""
        blocks = []
        for inline in self.get_inline_instances(request, obj):
            if not _is_credited(inline.model):
                continue
            formset = inline.get_formset(request, obj)
            if not issubclass(formset, BaseInlineFormSet):
                continue
            rows = (
                inline.get_queryset(request)
                .filter(**{formset.fk.name: obj})
                .select_related("written_by", "reviewed_by")
            )
            if rows:
                blocks.append(
                    InlineCredit(
                        heading=str(inline.verbose_name_plural),
                        rows=[_credit_of(row) for row in rows],
                    )
                )
        return blocks

    def history_view(
        self, request: HttpRequest, object_id: str, extra_context: dict[str, Any] | None = None
    ) -> HttpResponse:
        context = dict(extra_context or {})
        obj = super().get_object(request, unquote(object_id))
        if obj is not None and super().has_view_or_change_permission(request, obj):
            if isinstance(obj, CreditedContent):
                context["credit"] = _credit_of(obj)
                if super().has_change_permission(request, obj):
                    context["credit_change_url"] = self._admin_url("credit", obj)
            context["inline_credit"] = self._inline_credit(request, obj)
        return super().history_view(request, object_id, context)

    def credit_view(self, request: HttpRequest, object_id: str) -> HttpResponse:
        """The four credit fields of one row, for crediting someone else by hand."""
        obj = super().get_object(request, unquote(object_id))
        if obj is None:
            return self._get_obj_does_not_exist_redirect(request, self.opts, object_id)
        if not super().has_change_permission(request, obj):
            raise PermissionDenied
        history_url = self._admin_url("history", obj)
        initial = {name: getattr(obj, name) for name in CREDIT_FIELD_NAMES}
        posted = request.POST if request.method == "POST" else None
        form = CreditForm(posted, initial=initial)
        if form.is_valid():
            for name in CREDIT_FIELD_NAMES:
                setattr(obj, name, form.cleaned_data[name])
            obj.save(update_fields=list(CREDIT_FIELD_NAMES))
            changes = with_values(construct_change_message(form, None, False), form, None)
            self.log_change(request, obj, changes)
            self.message_user(request, "Credit saved.", messages.SUCCESS)
            return HttpResponseRedirect(history_url)
        context = {
            **self.admin_site.each_context(request),
            "title": f"Credit: {obj}",
            "form": form,
            "object": obj,
            "opts": self.opts,
            "history_url": history_url,
        }
        request.current_app = self.admin_site.name
        return TemplateResponse(request, _CREDIT_TEMPLATE, context)


def with_automatic_credit(model: type[Model], admin_class: type[ModelAdmin]) -> type[ModelAdmin]:
    """``admin_class`` with ``AutomaticCreditMixin`` first, when it edits credited rows."""
    inline_models = [inline.model for inline in admin_class.inlines]
    if not any(_is_credited(m) for m in [model, *inline_models]):
        return admin_class
    return with_mixin_first(AutomaticCreditMixin, admin_class)
