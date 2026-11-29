"""The staff admin page for help entries (#5346).

Evennia registers its own admin for ``HelpEntry``. This replaces that registration with
a subclass that adds the two things a web help entry needs on the entry's own form: the
mouse-over text and a plain "Aliases" field (Evennia's page enters aliases through a
generic tag inline). Saves keep the text they replace, the same as the web editor's.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from django import forms
from django.contrib import admin
from django.utils import timezone
from evennia.help.models import HelpEntry
from evennia.web.admin.help import (
    HelpEntryAdmin as EvenniaHelpEntryAdmin,
    HelpEntryForm as EvenniaHelpEntryForm,
)

from world.help.constants import HelpTextField
from world.help.models import HelpHoverText
from world.help.services import hover_text_of, keep_text_version, name_conflict, set_aliases

if TYPE_CHECKING:
    from django.http import HttpRequest

_NAME_TAKEN = 'Another help entry already answers to "{name}".'


def _split_aliases(raw: str) -> list[str]:
    return [alias.strip() for alias in raw.split(",") if alias.strip()]


class ArxHelpEntryForm(EvenniaHelpEntryForm):
    """Evennia's help form plus the mouse-over text and the aliases."""

    aliases = forms.CharField(
        label="Aliases",
        required=False,
        help_text=(
            "Other names this entry answers to, separated by commas. A heading or label "
            "finds its entry by its own words, so an alias keeps a reworded heading linked."
        ),
    )
    hover_text = forms.CharField(
        label="Mouse-over text",
        required=False,
        widget=forms.Textarea(attrs={"cols": "100", "rows": "4"}),
        help_text=(
            "Shown on a web page while the mouse rests on the word. Any length. "
            "Telnet help never prints it."
        ),
    )

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["aliases"].initial = ", ".join(self.instance.aliases.all())
            self.fields["hover_text"].initial = hover_text_of(self.instance)

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean() or {}
        names = [cleaned.get("db_key", ""), *_split_aliases(cleaned.get("aliases", ""))]
        entry = self.instance if self.instance.pk else None
        taken = name_conflict([name for name in names if name], entry=entry)
        if taken is not None:
            raise forms.ValidationError(_NAME_TAKEN.format(name=taken))
        return cleaned


with contextlib.suppress(admin.sites.NotRegistered):
    admin.site.unregister(HelpEntry)


@admin.register(HelpEntry)
class HelpEntryAdmin(EvenniaHelpEntryAdmin):
    """Help entries, with the mouse-over text and aliases on the entry's own form."""

    form = ArxHelpEntryForm
    fieldsets = (
        (
            None,
            {
                "fields": (
                    ("db_key", "db_help_category"),
                    "aliases",
                    "hover_text",
                    "db_entrytext",
                    "db_lock_storage",
                    "written_by",
                ),
            },
        ),
    )
    readonly_fields = ("written_by",)

    @admin.display(description="Written by")
    def written_by(self, obj: HelpEntry) -> str:
        """Who wrote the entry's words, from the credit kept beside the mouse-over text."""
        hover = HelpHoverText.objects.filter(entry=obj).select_related("written_by").first()
        if hover is None or hover.written_by is None:
            return "Not credited yet"
        return f"{hover.written_by.name}, {hover.written_on:%Y-%m-%d}"

    def save_model(
        self, request: HttpRequest, obj: HelpEntry, form: forms.ModelForm, change: bool
    ) -> None:
        """Save the entry, keep each text the save replaced, and credit the operator."""
        # Imported here: world code does not load web.admin at import time.
        from web.admin.authoring.contributors import current_contributor  # noqa: PLC0415

        old_text = form.initial.get("db_entrytext", "") if change else ""
        old_hover = hover_text_of(obj) if change else ""
        new_hover = form.cleaned_data.get("hover_text", "")
        super().save_model(request, obj, form, change)
        keep_text_version(obj, HelpTextField.TEXT, old_text, obj.db_entrytext, request.user)
        keep_text_version(obj, HelpTextField.HOVER, old_hover, new_hover, request.user)
        hover = HelpHoverText.objects.filter(entry=obj).first() or HelpHoverText(entry=obj)
        hover.text = new_hover
        contributor = current_contributor(request.user)
        wrote = not change or old_text != obj.db_entrytext or old_hover != new_hover
        if contributor is not None and wrote:
            hover.written_by = contributor
            hover.written_on = timezone.now().date()
        hover.save()

    def save_related(
        self, request: HttpRequest, form: forms.ModelForm, formsets: Any, change: bool
    ) -> None:
        """Write the Aliases field after the tag inline, so the field has the last word."""
        super().save_related(request, form, formsets, change)
        set_aliases(form.instance, _split_aliases(form.cleaned_data.get("aliases", "")))
