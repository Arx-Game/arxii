"""Django admin registrations for actions app models."""

from typing import Any

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.http import HttpRequest

from actions.constants import Pipeline
from actions.models import (
    ActionEnhancement,
    ActionTemplate,
    ActionTemplateGate,
    AddModifierConfig,
    ConditionOnCheckConfig,
    ConsequencePool,
    ConsequencePoolEntry,
    ModifyKwargsConfig,
    RemoveConditionOnCheckConfig,
)
from world.admin_utils import FoldedFieldsMixin, OneRowPerFormSet


class ConsequencePoolEntryInline(admin.TabularInline):
    model = ConsequencePoolEntry
    formset = OneRowPerFormSet
    extra = 1
    autocomplete_fields = ("consequence",)


@admin.register(ConsequencePool)
class ConsequencePoolAdmin(admin.ModelAdmin):
    list_display = ("name", "parent")
    list_filter = ("parent",)
    search_fields = ("name",)
    inlines = [ConsequencePoolEntryInline]


class OneGateFormSet(OneRowPerFormSet):
    """Refuses a second gate, which the hidden Gate role column can no longer do (#5622).

    A template takes one gate for each role and there is one role. With the role off the
    row, neither Django's duplicate check nor ``OneRowPerFormSet`` sees two rows that
    share it, and the save would fail on the database's own rule.
    """

    def clean(self) -> None:
        super().clean()
        kept = [
            form
            for form in self.forms
            if form.cleaned_data
            and not form.cleaned_data.get("DELETE")  # noqa: STRING_LITERAL
            and (form.instance.pk is not None or form.has_changed())
        ]
        if len(kept) > 1:
            message = "A template takes one gate. Delete a row, or change the gate it has."
            raise ValidationError(message)


class ActionTemplateGateInline(admin.TabularInline):
    model = ActionTemplateGate
    formset = OneGateFormSet
    extra = 0
    raw_id_fields = ("consequence_pool",)
    # The role has one value, activation, which the column's default supplies (#5622).
    # One role means one gate, so the table offers one row. If a second role is added,
    # put the column back on the row and drop ``max_num`` and ``OneGateFormSet``.
    exclude = ("gate_role",)
    max_num = 1


def _pipeline_for(template: ActionTemplate) -> str:
    """Gated when the template has a gate, single when it has none."""
    return Pipeline.GATED if template.gates.exists() else Pipeline.SINGLE


class ActionTemplateForm(forms.ModelForm):
    """The template's form without the Pipeline box (#5622).

    ``ActionTemplateAdmin.exclude`` takes the box off; the admin builds this form's
    ``Meta`` from it, so every other column stays and a new one appears by itself.

    The model refuses a single template that has gates and a gated one that has none, so
    the box only repeated what the gates table says. Before the model checks that rule,
    the form sets the pipeline from the gates the template has now, so a template whose
    stored pipeline and gates disagree can still be saved. ``save_related`` sets it again
    from the gates the save leaves.
    """

    def clean(self) -> dict[str, Any] | None:
        cleaned = super().clean()
        if self.instance.pk is not None:
            self.instance.pipeline = _pipeline_for(self.instance)
        return cleaned


@admin.register(ActionTemplate)
class ActionTemplateAdmin(FoldedFieldsMixin, admin.ModelAdmin):
    form = ActionTemplateForm
    exclude = ("pipeline",)
    folded_fields = ["difficulty_tier_modifier", "grants_entry_flourish", "settles_allegiance"]
    list_display = (
        "name",
        "key",
        "attempt_phrase",
        "pipeline",
        "check_type",
        "consequence_pool",
        "category",
    )
    list_filter = ("pipeline", "category")
    search_fields = ("name", "key")
    raw_id_fields = ("consequence_pool",)
    inlines = [ActionTemplateGateInline]

    def save_related(self, request: HttpRequest, form: Any, formsets: Any, change: Any) -> None:
        """Save the gates, then set the pipeline from whether the template has one."""
        super().save_related(request, form, formsets, change)
        template = form.instance
        pipeline = _pipeline_for(template)
        if template.pipeline != pipeline:
            template.pipeline = pipeline
            template.save(update_fields=["pipeline"])


@admin.register(ActionEnhancement)
class ActionEnhancementAdmin(admin.ModelAdmin):
    """#3831 - "this source modifies this base action in this way" authored row."""

    list_display = (
        "base_action_key",
        "variant_name",
        "source_type",
        "is_involuntary",
    )
    list_filter = ("source_type", "is_involuntary")
    search_fields = ("base_action_key", "variant_name")
    autocomplete_fields = ("distinction", "condition", "technique")


@admin.register(ModifyKwargsConfig)
class ModifyKwargsConfigAdmin(admin.ModelAdmin):
    """#3831 - a named transform applied to one action kwarg."""

    list_display = ("enhancement", "kwarg_name", "transform", "execution_order")
    list_filter = ("transform",)
    search_fields = ("kwarg_name", "enhancement__base_action_key")
    list_select_related = ("enhancement",)
    autocomplete_fields = ("enhancement",)


@admin.register(AddModifierConfig)
class AddModifierConfigAdmin(admin.ModelAdmin):
    """#3831 - a key/value modifier added to the action context."""

    list_display = ("enhancement", "modifier_key", "modifier_value", "execution_order")
    search_fields = ("modifier_key", "enhancement__base_action_key")
    list_select_related = ("enhancement",)
    autocomplete_fields = ("enhancement",)


@admin.register(ConditionOnCheckConfig)
class ConditionOnCheckConfigAdmin(admin.ModelAdmin):
    """#3831 - apply a condition to the target, gated by a check roll."""

    list_display = (
        "enhancement",
        "check_type",
        "condition",
        "severity",
        "duration_rounds",
    )
    list_select_related = ("enhancement", "check_type", "condition")
    autocomplete_fields = (
        "enhancement",
        "check_type",
        "resistance_check_type",
        "condition",
        "immunity_condition",
    )
    search_fields = ("enhancement__base_action_key", "source_description")


@admin.register(RemoveConditionOnCheckConfig)
class RemoveConditionOnCheckConfigAdmin(admin.ModelAdmin):
    """#3831 - remove a condition from the target, gated by a check roll."""

    list_display = ("enhancement", "check_type", "condition")
    list_select_related = ("enhancement", "check_type", "condition")
    autocomplete_fields = ("enhancement", "check_type", "resistance_check_type", "condition")
    search_fields = ("enhancement__base_action_key",)
