"""What the Thread perk admin pages share (#4458).

A thread perk is authored on one form, whatever kind of thread it fits. The form lives on
two admin pages: the Thread perk page (every perk, ``world.magic.admin``) and the Vow focus
pick page (the perks made for a vow, ``world.covenants.admin``). Admins never import other
admins, so the form, its fieldsets and its inlines are here, and both pages build on
``ThreadPerkAdminBase``.

The cost a player pays is never stored: it is worked out from the perk's value and limits by
``world.magic.services.perks.perk_cost``, and this page shows it beside the value.
"""

from __future__ import annotations

from typing import Any

from django import forms
from django.contrib import admin
from django.db.models import Prefetch
from django.http import HttpRequest
from django.urls import reverse
from django.utils.html import format_html, format_html_join

from world.admin_utils import OneRowPerFormSet
from world.checks.constants import ModifierLane
from world.conditions.inspection import condition_channel_label, inspect_condition_template
from world.conditions.line_filler import persona_line_problem
from world.contributors.admin import CREDIT_FIELDSET
from world.covenants.models import VowSituationalPerk, VowSituationalPerkSituation
from world.magic.constants import TargetKind
from world.magic.models.perks import (
    PERK_TARGET_COLUMNS,
    ThreadPerk,
    ThreadPerkAppliedCondition,
    ThreadPerkDamageProfile,
    ThreadPerkLimit,
)
from world.magic.services.perk_effects import condition_effect_lines
from world.magic.services.perks import perk_cost, resync_perk_holders
from world.progression.models import (
    AchievementRequirement,
    ClassLevelRequirement,
    CodexKnowledgeRequirement,
    GiftHeldRequirement,
    ItemRequirement,
    LegendRequirement,
    LevelRequirement,
    MajorGiftTechniqueRequirement,
    RelationshipRequirement,
    TechniqueKnownRequirement,
    TierRequirement,
    TraitRequirement,
)

_RELATIONSHIP_KINDS = (TargetKind.RELATIONSHIP_TRACK, TargetKind.RELATIONSHIP_CAPSTONE)

SECOND_TARGET = "A perk names one target. Clear this field, or clear {keeper}."
TARGET_NEEDS_KIND = (
    "This is a {column_kind} target, but Thread kind is {kind}. "
    "Set Thread kind to {column_kind}, or clear this field."
)
RELATIONSHIP_NEEDS_KIND = (
    "A relationship type fits only a Relationship or Relationship capstone perk. "
    "Set Thread kind to one of those, or clear this field."
)
SOUL_TETHER_NEEDS_KIND = (
    "A Soul Tether role fits only a Relationship capstone perk. "
    "Set Thread kind to Relationship capstone, or clear this field."
)
TRAIT_TYPE_NEEDS_KIND = (
    "Stat or skill fits only a Trait perk. Set Thread kind to Trait, or clear this field."
)
REQUIRES_LOOP = "A perk cannot require itself, directly or through the perks it requires."

#: Field labels the demo draws for the Thread perk form.
FIELD_LABELS: dict[str, str] = {
    "target_kind": "Thread kind",
    "min_thread_level": "Minimum thread level",
    "required_resonance_points": "Resonance points needed",
    "soul_tether_role": "Soul Tether role",
    "condition_template": "Condition",
    "flat_intensity_delta": "Intensity change",
}

#: Help lines the demo draws, written for the person filling in the form.
FIELD_HELP: dict[str, str] = {
    "name": "The name staff and players see. Unique across every perk.",
    "description": "What the perk usually looks like. Shown to the player.",
    "description_guidance": "What a player's own description of this perk should keep to.",
    "target_kind": "Leave blank and the perk fits every kind of thread.",
    "target_trait": (
        "Fill in the one target field that matches Thread kind. The form refuses any other. "
        "Leave them all blank and the perk fits every thread of the kind."
    ),
    "target_relationship_type": (
        "The perk fits a thread woven into a tie that carries this label."
    ),
    "former_relationship_type": (
        "Leave blank for any history. Filled in, the perk fits only a tie that carried this "
        "label before."
    ),
    "soul_tether_role": (
        "Choose Sinner or Sineater. The perk fits only the Soul Tether thread of a character in "
        "that role."
    ),
    "trait_type": (
        "Choose Stat or Skill when the perk fits every stat thread or every skill thread. Use "
        "this field only when Target trait is blank."
    ),
    "resonance": "Leave blank and the perk fits any resonance.",
    "affinity": (
        "Choose an affinity when the perk fits every resonance of that affinity. Use this "
        "field only when Resonance is blank."
    ),
    "required_facet": "The buyer's Motif must hold this facet.",
    "min_thread_level": "The game hides the perk from a player whose thread is lower.",
    "required_resonance_points": (
        "The thread must have this many points of the resonance or affinity chosen above. Set "
        "it lower than the cost. The perk is inactive while the thread has fewer."
    ),
    "requires": (
        "Choose a perk the thread must already hold before this perk can be bought. Set this "
        "perk's cost to the extra it adds."
    ),
    "value": (
        "How strong the perk is. A limit says when the perk works, and each limit lowers the cost."
    ),
    "condition_template": (
        "The game puts this condition on the holder while the perk is active. One condition "
        "belongs to one perk."
    ),
    "flat_intensity_delta": (
        "Only a perk on a technique thread uses this. The game adds it to the technique's casts."
    ),
    "creation_point_cost": "Leave blank and character creation does not offer the perk.",
    "discovery_achievement": "The first character who ever holds this perk receives this.",
}

WHAT_IT_IS = (
    "What it is",
    {"fields": ("name", "description", "description_guidance", "look_text", "sight_text")},
)
WHICH_THREADS = (
    "Which threads it fits",
    {
        "fields": (
            "target_kind",
            "target_trait",
            "target_technique",
            "target_gift",
            "target_facet",
            "target_covenant_role",
            "target_mantle",
            "target_organization",
            "target_relationship_type",
            "former_relationship_type",
            "soul_tether_role",
            "trait_type",
            "resonance",
            "affinity",
            "required_facet",
        )
    },
)
WHICH_VOW = (
    "Which vow it fits",
    {"fields": ("target_covenant_role", "resonance", "affinity")},
)
WHEN_BOUGHT = (
    "When it can be bought",
    {"fields": ("min_thread_level", "required_resonance_points", "requires")},
)
WHAT_IT_COSTS = ("What it costs", {"fields": ("value", "cost")})
WHAT_IT_DOES = (
    "What it does",
    {
        "fields": (
            "condition_template",
            "condition_effects",
            "flat_intensity_delta",
        )
    },
)
WHAT_A_VOW_PERK_DOES = ("What it does", {"fields": ("condition_template", "condition_effects")})
EXTRAS = (
    "Extras",
    {"fields": ("creation_point_cost", "discovery_achievement", "codex_entry", "held_by")},
)
VOW_EXTRAS = ("Extras", {"fields": ("discovery_achievement", "codex_entry", "held_by")})

THREAD_PERK_FIELDSETS = (
    WHAT_IT_IS,
    WHICH_THREADS,
    WHEN_BOUGHT,
    WHAT_IT_COSTS,
    WHAT_IT_DOES,
    EXTRAS,
    CREDIT_FIELDSET,
)
VOW_PERK_FIELDSETS = (
    WHAT_IT_IS,
    WHICH_VOW,
    WHEN_BOUGHT,
    WHAT_IT_COSTS,
    WHAT_A_VOW_PERK_DOES,
    VOW_EXTRAS,
    CREDIT_FIELDSET,
)

#: Fields the form draws as a large text box, wide enough to write a line in.
_TEXT_BOXES = (
    "description",
    "description_guidance",
    "look_text",
    "sight_text",
)

#: Every perk column staff can edit. Each admin page draws the ones its fieldsets name.
PERK_FORM_FIELDS = (
    "written_by",
    "written_on",
    "reviewed_by",
    "reviewed_on",
    "discovery_achievement",
    "name",
    "description",
    "description_guidance",
    "look_text",
    "sight_text",
    "target_kind",
    "target_trait",
    "target_technique",
    "target_gift",
    "target_facet",
    "target_covenant_role",
    "target_mantle",
    "target_organization",
    "target_relationship_type",
    "former_relationship_type",
    "soul_tether_role",
    "trait_type",
    "resonance",
    "affinity",
    "min_thread_level",
    "required_resonance_points",
    "required_facet",
    "value",
    "requires",
    "condition_template",
    "flat_intensity_delta",
    "creation_point_cost",
    "codex_entry",
)


def check_persona_line(value: str) -> str:
    """``value``, refused on the form when something in braces cannot be filled (#5403)."""
    problem = persona_line_problem(value)
    if problem:
        raise forms.ValidationError(problem)
    return value


class ThreadPerkAdminForm(forms.ModelForm):
    """The perk form, refusing a target that does not fit and a ``requires`` loop.

    ``forced_kind`` is the thread kind a page fixes by itself (the vow page: a vow perk is
    always for a covenant role thread), so its form needs no Thread kind field.
    """

    forced_kind: str | None = None

    class Meta:
        model = ThreadPerk
        fields = PERK_FORM_FIELDS
        widgets = {name: forms.Textarea(attrs={"rows": 3}) for name in _TEXT_BOXES}

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for name, label in FIELD_LABELS.items():
            if name in self.fields:
                self.fields[name].label = label
        for name, text in FIELD_HELP.items():
            if name in self.fields:
                self.fields[name].help_text = text

    def clean_look_text(self) -> str:
        return check_persona_line(self.cleaned_data["look_text"])

    def clean_sight_text(self) -> str:
        return check_persona_line(self.cleaned_data["sight_text"])

    def clean(self) -> dict[str, Any]:
        cleaned = super().clean()
        kind = self.forced_kind or cleaned.get("target_kind") or ""
        self._check_targets(cleaned, kind)
        self._check_relationship_fields(cleaned, kind)
        self._check_requires_loop(cleaned)
        return cleaned

    def _error(self, field: str, message: str) -> None:
        """Refuse ``field`` with ``message``, when this page draws the field."""
        if field in self.fields:
            self.add_error(field, message)

    def _check_targets(self, cleaned: dict[str, Any], kind: str) -> None:
        """One target at most, and it belongs to the Thread kind."""
        set_columns = [name for name, _ in PERK_TARGET_COLUMNS if cleaned.get(name) is not None]
        if not set_columns:
            return
        kind_of = dict(PERK_TARGET_COLUMNS)
        keeper = next((name for name in set_columns if kind_of[name] == kind), set_columns[0])
        keeper_label = self.fields[keeper].label or keeper
        for name in set_columns:
            if name != keeper:
                self._error(name, SECOND_TARGET.format(keeper=keeper_label))
        if kind_of[keeper] != kind:
            self._error(
                keeper,
                TARGET_NEEDS_KIND.format(
                    column_kind=TargetKind(kind_of[keeper]).label,
                    kind=TargetKind(kind).label if kind else "blank",
                ),
            )

    def _check_relationship_fields(self, cleaned: dict[str, Any], kind: str) -> None:
        for name in ("target_relationship_type", "former_relationship_type"):
            if cleaned.get(name) is not None and kind not in _RELATIONSHIP_KINDS:
                self._error(name, RELATIONSHIP_NEEDS_KIND)
        if cleaned.get("soul_tether_role") and kind != TargetKind.RELATIONSHIP_CAPSTONE:
            self._error("soul_tether_role", SOUL_TETHER_NEEDS_KIND)
        if cleaned.get("trait_type") and kind != TargetKind.TRAIT:
            self._error("trait_type", TRAIT_TYPE_NEEDS_KIND)

    def _check_requires_loop(self, cleaned: dict[str, Any]) -> None:
        """Refuse a perk that requires itself, or requires a chain that leads back to it."""
        link = cleaned.get("requires")
        if link is None or self.instance.pk is None:
            return  # an unsaved perk is in nobody's chain yet
        seen: set[int] = set()
        while link is not None and link.pk not in seen:
            if link.pk == self.instance.pk:
                self._error("requires", REQUIRES_LOOP)
                return
            seen.add(link.pk)
            link = link.requires


class VowPerkAdminForm(ThreadPerkAdminForm):
    """The perk form on the vow page: the Thread kind is always a covenant role."""

    forced_kind = TargetKind.COVENANT_ROLE


# ---------------------------------------------------------------------------
# Inlines


class ThreadPerkLimitInline(admin.TabularInline):
    """The limits that lower a perk's cost (#4759, #4458)."""

    model = ThreadPerkLimit
    formset = OneRowPerFormSet
    extra = 0
    fields = ("kind", "frequency_tenths", "reduction", "description")


class ThreadPerkDamageProfileInline(admin.TabularInline):
    """Damage a perk on a technique thread adds to the technique's casts."""

    model = ThreadPerkDamageProfile
    extra = 0
    autocomplete_fields = ["damage_type"]


class ThreadPerkAppliedConditionInline(admin.TabularInline):
    """A condition a perk on a technique thread applies when the technique is cast."""

    model = ThreadPerkAppliedCondition
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ["condition"]


class PerkSituationalBonusInline(admin.TabularInline):
    """A bonus that fires in a situation, for the holder of this perk alone (#4458).

    Only the rows with no vow: a row on a vow is part of the vow's own page. A row's
    situations and rungs are edited on its own page, which the change link opens.
    """

    model = VowSituationalPerk
    fk_name = "focus_pick"
    formset = OneRowPerFormSet
    extra = 0
    show_change_link = True
    verbose_name = "Situational bonus"
    verbose_name_plural = "Situational bonuses"
    fields = (
        "name",
        "effect_kind",
        "beneficiary",
        "magnitude_tenths",
        "floor_success_level",
        "check_type",
        "roll_kind",
        "announce_template",
        "situations",
    )
    readonly_fields = ("situations",)
    autocomplete_fields = ("check_type",)

    def get_queryset(self, request: HttpRequest):
        return (
            super()
            .get_queryset(request)
            .filter(covenant_role__isnull=True)
            .prefetch_related(
                # Fills ``cached_situations``, which a situation's save or delete clears.
                Prefetch(
                    "situations",
                    queryset=VowSituationalPerkSituation.objects.all(),
                    to_attr="cached_situations",
                )
            )
        )

    @admin.display(description="Situations")
    def situations(self, obj: VowSituationalPerk | None) -> str:
        if obj is None or obj.pk is None:
            return "Save the perk, then add situations on the row's own page."
        names = [(row.get_situation_display(),) for row in obj.cached_situations]
        return format_html_join(" and ", "{}", names) if names else "None yet."


def _requirement_inline(
    model: type, fields: tuple[str, ...], autocomplete: tuple[str, ...] = ()
) -> type[admin.TabularInline]:
    """One inline for a requirement kind that can gate a perk (the row's ``thread_perk``)."""
    return type(
        f"{model.__name__}PerkInline",
        (admin.TabularInline,),
        {
            "__module__": __name__,
            "__doc__": f"{model.__name__} rows that gate this perk.",
            "model": model,
            "fk_name": "thread_perk",
            "extra": 0,
            "fields": (*fields, "is_active"),
            "autocomplete_fields": autocomplete,
        },
    )


#: One inline per requirement kind a perk can carry. A perk with an unmet row is hidden from
#: a player. The multi-class requirement is left to its own page: it has rows of its own.
PERK_REQUIREMENT_INLINES: tuple[type[admin.TabularInline], ...] = (
    _requirement_inline(AchievementRequirement, ("achievement",), ("achievement",)),
    _requirement_inline(
        RelationshipRequirement, ("required_type", "minimum_tier", "minimum_count")
    ),
    _requirement_inline(LegendRequirement, ("minimum_legend", "counts_from_level_offset")),
    _requirement_inline(CodexKnowledgeRequirement, ("codex_entry",), ("codex_entry",)),
    _requirement_inline(
        ItemRequirement,
        ("item_template", "min_touchstone_tier", "quantity", "min_quality_tier"),
        ("item_template",),
    ),
    _requirement_inline(GiftHeldRequirement, ("gift",), ("gift",)),
    _requirement_inline(
        TechniqueKnownRequirement, ("required_technique",), ("required_technique",)
    ),
    _requirement_inline(TraitRequirement, ("trait", "minimum_value"), ("trait",)),
    _requirement_inline(LevelRequirement, ("minimum_level",)),
    _requirement_inline(ClassLevelRequirement, ("character_class", "minimum_level")),
    _requirement_inline(TierRequirement, ("minimum_tier",)),
    _requirement_inline(MajorGiftTechniqueRequirement, ("gift", "minimum_techniques"), ("gift",)),
)


# ---------------------------------------------------------------------------
# The admin base


class ThreadPerkAdminBase(admin.ModelAdmin):
    """The Thread perk form on any page that edits perks: fieldsets, cost, holders, inlines."""

    form = ThreadPerkAdminForm
    fieldsets = THREAD_PERK_FIELDSETS
    list_display = (
        "name",
        "target_kind",
        "resonance",
        "affinity",
        "min_thread_level",
        "value",
        "cost",
    )
    list_filter = ("target_kind", "resonance")
    list_select_related = ("resonance", "affinity")
    search_fields = ("name",)
    autocomplete_fields = (
        "target_trait",
        "target_technique",
        "target_gift",
        "target_facet",
        "target_covenant_role",
        "target_mantle",
        "target_organization",
        "required_facet",
        "requires",
        "condition_template",
        "discovery_achievement",
        "codex_entry",
    )
    readonly_fields = ("cost", "condition_effects", "held_by")

    def save_model(self, request: HttpRequest, obj: Any, form: Any, change: bool) -> None:
        """Save the perk, then bring its holders' conditions in line with the edit."""
        previous_template_id = form.initial.get("condition_template") if change else None
        super().save_model(request, obj, form, change)
        if change:
            resync_perk_holders(obj, previous_template_id)

    def get_queryset(self, request: HttpRequest):
        """Each perk's limits come with it, which is what its cost reads."""
        return (
            super()
            .get_queryset(request)
            .prefetch_related(
                # Fills ``cached_limits``, the list a perk's cost reads. A limit's save or
                # delete clears that list (ADR-0298), so the next read loads it again.
                Prefetch("limits", queryset=ThreadPerkLimit.objects.all(), to_attr="cached_limits")
            )
        )

    @admin.display(description="Cost")
    def cost(self, obj: ThreadPerk | None) -> str:
        """The perk points a player pays, worked out from the value and the limits."""
        if obj is None or obj.pk is None:
            return "Shown once saved."
        return f"{perk_cost(obj)} perk points"

    @admin.display(description="Held by")
    def held_by(self, obj: ThreadPerk | None) -> str:
        """How many threads hold this perk now (a refunded perk is not held): one query."""
        if obj is None or obj.pk is None:
            return "Shown once saved."
        return str(obj.holdings.held().count())

    @admin.display(description="This condition's effects")
    def condition_effects(self, obj: ThreadPerk | None) -> str:
        """What the perk's condition does, with the link to edit the condition.

        Each effect row reads as the player's chip does ("Stamina checks +2"), so staff see
        the target and the amount here. A condition whose effects have no such line (a
        property, a trigger) lists the kinds of effect it has.
        """
        if obj is None or obj.condition_template_id is None:
            return "No condition."
        template = obj.condition_template
        edit = reverse("admin:arxii_conditiontemplate_change", args=[template.pk])
        lines = condition_effect_lines({template.pk}).get(template.pk, [])
        channels = inspect_condition_template(template).channels
        listed = ", ".join(lines or [condition_channel_label(channel) for channel in channels])
        return format_html(
            '{} <a href="{}">Edit this condition</a>',
            listed or "Nothing yet.",
            edit,
        )


def points_lane_link() -> str:
    """The changelist of the perk points lane, where each level's points are set."""
    base = reverse("admin:arxii_modifierlevelbaseline_changelist")
    return f"{base}?lane__exact={ModifierLane.THREAD_PERK_POINTS}"
