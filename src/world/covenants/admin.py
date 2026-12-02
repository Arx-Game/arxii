"""Django admin configuration for the covenants system."""

from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.http import QueryDict
from django.urls import reverse
from django.utils.html import format_html

from world.admin_utils import OneRowPerFormSet
from world.contributors.admin import CREDIT_FIELDSET
from world.covenants.added_effect_summary import summarize_vow_added_effect
from world.covenants.focus_picks import pick_price
from world.covenants.models import (
    CharacterVowFocusPick,
    CombatStyle,
    CombatStyleGear,
    CourtGrantConfig,
    Covenant,
    CovenantLevelBonus,
    CovenantLevelThreshold,
    CovenantRite,
    CovenantRiteRolePackage,
    CovenantRole,
    CovenantRoleBonus,
    CovenantRoleGiftGrant,
    CovenantRoleTechniqueSpecialty,
    InsightTableEntry,
    MentorBondConfig,
    SecondaryVowConfig,
    VowAddedEffect,
    VowAddedEffectAppliedCondition,
    VowAddedEffectDamageProfile,
    VowAddedEffectRemovedCondition,
    VowAddedEffectTreatment,
    VowFocusPick,
    VowSituationalPerk,
    VowSituationalPerkRung,
    VowSituationalPerkSituation,
    VowStatScaling,
    WeaknessPoolEntry,
)
from world.covenants.perks.constants import KINDLING_ONLY_SITUATIONS
from world.magic.models.perks import ThreadPerkConfig, ThreadPerkLimit


class _VowSituationChoices:
    """Offer a vow's situation pickers only the situations that can hold for a vow (#3771).

    Filtered on the form, not on the model field, so a kindling row keeps the full list.
    """

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        if db_field.name in ("situation", "extra_situation"):
            blank = db_field.blank or not db_field.has_default()
            kwargs["choices"] = [
                choice
                for choice in db_field.get_choices(include_blank=blank)
                if choice[0] not in KINDLING_ONLY_SITUATIONS
            ]
        return super().formfield_for_choice_field(db_field, request, **kwargs)


class CovenantRoleTechniqueSpecialtyInline(admin.TabularInline):
    """Inline per-vow technique specialty rows on the CovenantRole admin (#2443)."""

    model = CovenantRoleTechniqueSpecialty
    formset = OneRowPerFormSet
    extra = 1


def _price_display(obj: VowFocusPick | None) -> str:
    """A focus pick's computed price, or a note that it shows once saved (#4759)."""
    if obj is None or obj.pk is None:
        return "Shown once saved."
    return str(pick_price(obj))


class VowFocusPickInline(admin.TabularInline):
    """A vow's focus pick catalog on the CovenantRole admin (#4759).

    Each pick's price is worked out from its value and limits. Limits are edited on
    the pick's own page (the change link), which also lists them.
    """

    model = VowFocusPick
    formset = OneRowPerFormSet
    fk_name = "target_covenant_role"
    extra = 0
    show_change_link = True
    fields = ("min_thread_level", "name", "value", "price")
    readonly_fields = ("price",)

    @admin.display(description="Price")
    def price(self, obj: VowFocusPick | None) -> str:
        return _price_display(obj)


class VowAddedEffectInline(admin.TabularInline):
    """Read-only list of a role's added effects on the CovenantRole admin (#4581).

    Shows what each effect does in plain words and links to its own page, where it
    is edited; nothing is added or changed from here.
    """

    model = VowAddedEffect
    formset = OneRowPerFormSet
    fk_name = "covenant_role"
    extra = 0
    show_change_link = True
    fields = (
        "function",
        "beneficiary",
        "cast_context",
        "frequency",
        "unlock_thread_level",
        "focus_pick",
        "summary",
    )
    readonly_fields = fields

    def has_add_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        return False

    def has_delete_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        return False

    @admin.display(description="What it adds")
    def summary(self, obj: VowAddedEffect) -> str:
        return summarize_vow_added_effect(obj)


@admin.register(CovenantRole)
class CovenantRoleAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "slug",
        "covenant_type",
        "sword_weight",
        "shield_weight",
        "crown_weight",
        "speed_rank",
        "vow_page",
    ]
    list_filter = ["covenant_type"]
    search_fields = ["name", "slug"]
    prepopulated_fields = {"slug": ("name",)}
    inlines = [
        CovenantRoleTechniqueSpecialtyInline,
        VowFocusPickInline,
        VowAddedEffectInline,
    ]

    @admin.display(description="Vow page")
    def vow_page(self, obj: CovenantRole) -> str:
        """The row's vow page, where its picks, limits and payload are authored (#4880)."""
        return format_html('<a href="{}">Vow page</a>', reverse("admin_vow_builder", args=[obj.pk]))


@admin.register(CovenantRoleTechniqueSpecialty)
class CovenantRoleTechniqueSpecialtyAdmin(admin.ModelAdmin):
    list_display = ("function", "covenant_role", "multiplier_tenths")
    list_filter = ("function",)
    autocomplete_fields = ("covenant_role",)


@admin.register(Covenant)
class CovenantAdmin(admin.ModelAdmin):
    autocomplete_fields = ["leader"]
    list_display = ("name", "covenant_type", "level", "formed_at", "dissolved_at")
    list_filter = ("covenant_type",)
    search_fields = ("name",)
    readonly_fields = ("formed_at", "provisioning_ratio")


@admin.register(CovenantLevelThreshold)
class CovenantLevelThresholdAdmin(admin.ModelAdmin):
    list_display = ("level", "required_legend")


@admin.register(CovenantRite)
class CovenantRiteAdmin(admin.ModelAdmin):
    list_display = (
        "ritual",
        "covenant_type",
        "min_covenant_level",
        "min_members_present",
        "granted_condition",
        "base_severity",
        "severity_per_extra_participant",
        "max_severity",
    )
    list_filter = ("covenant_type",)
    autocomplete_fields = ("ritual", "granted_condition")


@admin.register(CovenantRoleBonus)
class CovenantRoleBonusAdmin(admin.ModelAdmin):
    list_display = ("covenant_role", "modifier_target", "bonus_per_level")
    list_filter = ("covenant_role__covenant_type",)


@admin.register(CovenantLevelBonus)
class CovenantLevelBonusAdmin(admin.ModelAdmin):
    list_display = ("modifier_target", "bonus_per_level")


@admin.register(SecondaryVowConfig)
class SecondaryVowConfigAdmin(admin.ModelAdmin):
    """Singleton tuning config for the secondary-vow potency dial (#2641)."""

    list_display = ("pk", "potency_tenths", "updated_at", "updated_by")
    autocomplete_fields = ["updated_by"]

    def has_add_permission(self, request) -> bool:  # noqa: ARG002
        return not SecondaryVowConfig.objects.exists()

    def has_delete_permission(self, request, obj=None) -> bool:  # noqa: ARG002
        return False


ALLY_NEEDS_A_SITUATION = (
    "The announce line names {ally}, but none of this perk's situations or rungs says which "
    "ally acted. Add one that does, such as Enemy Held by Ally, or take {ally} out of the "
    "line."
)


def _posted_rung_situations(data: QueryDict) -> set[str]:
    """The extra situations of the rungs posted with the perk (#5092), read from the
    form data: the rung inline is a sibling formset, validated on its own. A rung marked
    for deletion does not count."""
    prefix = VowSituationalPerk.rungs.rel.get_accessor_name()  # the rung inline's prefix
    try:
        total = int(data.get(f"{prefix}-TOTAL_FORMS", 0))
    except (TypeError, ValueError):
        return set()
    return {
        data.get(f"{prefix}-{i}-extra_situation")
        for i in range(total)
        if not data.get(f"{prefix}-{i}-DELETE")
    } - {None, ""}


class PerkSituationFormSet(OneRowPerFormSet):
    """The perk's situations, checked against its announce line (#5092): a line naming
    {ally} needs a situation, or a rung's extra situation, that knows which ally acted.
    Checked here, not in the perk's clean(), because the situations and rungs being saved
    with the perk are only known here. A firing below that rung says "an ally"."""

    def clean(self) -> None:
        super().clean()
        from world.covenants.perks.evaluators import SITUATION_ALLY_FINDERS  # noqa: PLC0415

        if "{ally}" not in (self.instance.announce_template or ""):
            return
        situations = {
            form.cleaned_data.get("situation")
            for form in self.forms
            if form.cleaned_data and not form.cleaned_data.get("DELETE")
        } | _posted_rung_situations(self.data)
        if not situations & set(SITUATION_ALLY_FINDERS):
            raise ValidationError(ALLY_NEEDS_A_SITUATION)


class VowSituationalPerkSituationInline(_VowSituationChoices, admin.TabularInline):
    """Inline AND-composed situations on the perk admin (#2536)."""

    model = VowSituationalPerkSituation
    formset = PerkSituationFormSet
    extra = 1
    autocomplete_fields = ("condition_property", "mission_theme")


class VowSituationalPerkRungInline(_VowSituationChoices, admin.TabularInline):
    """Inline escalation rungs on the perk admin (#2536)."""

    model = VowSituationalPerkRung
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ("condition_property", "mission_theme")


class VowSituationalPerkForm(forms.ModelForm):
    """The perk form with room to write its announce line (#5092): a three-row, full-width
    box, so a line naming {ally} and {target} is never cut off while it is written."""

    class Meta:
        model = VowSituationalPerk
        fields = "__all__"  # noqa: DJ007 - the admin shows every authored column
        widgets = {
            "announce_template": forms.Textarea(
                attrs={"rows": 3, "class": "vLargeTextField", "style": "width: 100%"}
            ),
        }


@admin.register(VowSituationalPerk)
class VowSituationalPerkAdmin(admin.ModelAdmin):
    form = VowSituationalPerkForm
    list_display = (
        "name",
        "covenant_role",
        "effect_kind",
        "beneficiary",
        "magnitude_tenths",
        "floor_success_level",
        "battle_action_kind",
        "roll_kind",
        "focus_pick",
    )
    list_filter = ("effect_kind", "beneficiary", "roll_kind")
    search_fields = ("name", "covenant_role__name")
    autocomplete_fields = ("covenant_role", "check_type", "focus_pick")
    # mission_category/mission_template are NOT autocomplete_fields: the
    # missions app has no ModelAdmin registration (no world/missions/admin.py
    # exists) — Django's admin system check (E039) requires the related
    # model be registered with search_fields for autocomplete_fields to be
    # valid. raw_id_fields has no such registration requirement.
    raw_id_fields = ("mission_category", "mission_template")
    inlines = [VowSituationalPerkSituationInline, VowSituationalPerkRungInline]


@admin.register(WeaknessPoolEntry)
class WeaknessPoolEntryAdmin(admin.ModelAdmin):
    list_display = ("name", "creature_template", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "creature_template__name")
    raw_id_fields = ("creature_template", "condition")


# ---------------------------------------------------------------------------
# #3831
# ---------------------------------------------------------------------------


@admin.register(VowStatScaling)
class VowStatScalingAdmin(admin.ModelAdmin):
    """#3831 - authored vow-driven stat scaling per (covenant_role, modifier_target)."""

    list_display = ("covenant_role", "modifier_target", "focus_pick", "bonus_per_level")
    search_fields = ("covenant_role__name", "modifier_target__name")
    autocomplete_fields = ("covenant_role", "modifier_target", "focus_pick")


@admin.register(CovenantRoleGiftGrant)
class CovenantRoleGiftGrantAdmin(admin.ModelAdmin):
    """#3831 - the COVENANT_ROLE thread level at which a role's granted gift unlocks."""

    list_display = ("covenant_role", "gift", "unlock_thread_level")
    search_fields = ("covenant_role__name", "gift__name")
    autocomplete_fields = ("covenant_role", "gift")


@admin.register(CovenantRiteRolePackage)
class CovenantRiteRolePackageAdmin(admin.ModelAdmin):
    """#3831 - role- and level-gated stat package granted by a covenant rite."""

    list_display = ("rite", "covenant_role", "min_covenant_level", "condition_template")
    search_fields = ("covenant_role__name",)
    autocomplete_fields = ("covenant_role", "condition_template")


@admin.register(MentorBondConfig)
class MentorBondConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton Mentor's Vow bond scaling parameters (#1165)."""

    list_display = (
        "pk",
        "band_width",
        "adjacency_offset",
        "max_sidekicks_per_mentor",
        "updated_at",
    )
    autocomplete_fields = ["updated_by"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not MentorBondConfig.objects.exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(CourtGrantConfig)
class CourtGrantConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton Court grant negotiation tuning knobs (#1718)."""

    list_display = (
        "pk",
        "base_headroom",
        "affection_divisor",
        "mission_divisor",
        "updated_at",
    )
    autocomplete_fields = [
        "summons_refusal_escalation_pool",
        "petition_check_type",
        "escalation_consequence_pool",
    ]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not CourtGrantConfig.objects.exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(InsightTableEntry)
class InsightTableEntryAdmin(admin.ModelAdmin):
    """#3831 - the curated Insight-table entries drawn at random (#2645)."""

    list_display = ("name", "condition", "target_kind", "weight", "is_active")
    list_filter = ("target_kind", "is_active")
    search_fields = ("name",)
    autocomplete_fields = ("condition",)


# ---------------------------------------------------------------------------
# #4581 - vow added effects
# ---------------------------------------------------------------------------


class VowAddedEffectAppliedConditionInline(admin.TabularInline):
    """Conditions a vow added effect applies when it fires (#4581)."""

    model = VowAddedEffectAppliedCondition
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ("condition",)


class VowAddedEffectRemovedConditionInline(admin.TabularInline):
    """Conditions a vow added effect strips when it fires (#4581)."""

    model = VowAddedEffectRemovedCondition
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ("condition",)


class VowAddedEffectTreatmentInline(admin.TabularInline):
    """Treatments a vow added effect performs when it fires (#4581)."""

    model = VowAddedEffectTreatment
    formset = OneRowPerFormSet
    extra = 0


class VowAddedEffectDamageProfileInline(admin.TabularInline):
    """Damage a vow added effect deals when it fires (#4581). Needs the In Combat context."""

    model = VowAddedEffectDamageProfile
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ("damage_type",)


@admin.register(VowAddedEffect)
class VowAddedEffectAdmin(_VowSituationChoices, admin.ModelAdmin):
    """What a covenant vow adds to a technique cast (#4581).

    The summary line is built only from the row's fields and payload rows, so it
    never disagrees with what the row does.
    """

    list_display = (
        "covenant_role",
        "function",
        "beneficiary",
        "cast_context",
        "frequency",
        "unlock_thread_level",
        "focus_pick",
        "summary",
    )
    list_filter = ("function", "beneficiary", "cast_context", "frequency")
    list_select_related = ("covenant_role", "gift", "technique", "focus_pick")
    readonly_fields = ("summary",)
    search_fields = ("covenant_role__name", "technique__name", "gift__name")
    autocomplete_fields = (
        "covenant_role",
        "gift",
        "technique",
        "upgrades",
        "focus_pick",
        "condition_property",
        "mission_theme",
    )
    inlines = [
        VowAddedEffectAppliedConditionInline,
        VowAddedEffectRemovedConditionInline,
        VowAddedEffectTreatmentInline,
        VowAddedEffectDamageProfileInline,
    ]

    @admin.display(description="What it adds")
    def summary(self, obj: VowAddedEffect | None) -> str:
        if obj is None or obj.pk is None:
            return "Saved rows read back here."
        return summarize_vow_added_effect(obj)


# ---------------------------------------------------------------------------
# #4759 - vow focus picks and combat styles
# ---------------------------------------------------------------------------


class ThreadPerkLimitInline(admin.TabularInline):
    """The limits that lower a focus pick's price (#4759)."""

    model = ThreadPerkLimit
    formset = OneRowPerFormSet
    extra = 0
    fields = ("kind", "frequency_tenths", "reduction", "description")


@admin.register(VowFocusPick)
class VowFocusPickAdmin(admin.ModelAdmin):
    """One focus pick on a vow, with its limits and computed price (#4759).

    Payload rows (added effects, situational perks, vow stat scaling) join a pick
    through their own Focus pick field.
    """

    list_display = ("name", "target_covenant_role", "min_thread_level", "value", "price")
    list_filter = ("min_thread_level",)
    list_select_related = ("target_covenant_role",)
    search_fields = ("name", "target_covenant_role__name")
    autocomplete_fields = ("target_covenant_role",)
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "name",
                    "description",
                    "target_covenant_role",
                    "min_thread_level",
                    "value",
                    "price",
                )
            },
        ),
        CREDIT_FIELDSET,
    )
    readonly_fields = ("price",)
    inlines = [ThreadPerkLimitInline]

    @admin.display(description="Price")
    def price(self, obj: VowFocusPick | None) -> str:
        return _price_display(obj)


@admin.register(ThreadPerkConfig)
class ThreadPerkConfigAdmin(admin.ModelAdmin):
    """Singleton focus pick budget per pick level (#4759)."""

    list_display = ("pk", "budget_per_level", "refund_ap_cost", "updated_at", "updated_by")
    autocomplete_fields = ["updated_by"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not ThreadPerkConfig.objects.exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(CharacterVowFocusPick)
class CharacterVowFocusPickAdmin(admin.ModelAdmin):
    """A character's chosen focus picks (#4759); players choose their own since #4929.

    A save that breaks the level, budget, role or secondary-vow rule is refused
    with the reason (``world.covenants.focus_picks``).
    """

    list_display = ("character_role", "pick", "chosen_at")
    list_select_related = (
        "character_role__character_sheet__character",
        "character_role__covenant_role",
        "pick__target_covenant_role",
    )
    search_fields = ("character_role__character_sheet__character__db_key", "pick__name")
    raw_id_fields = ("character_role",)
    autocomplete_fields = ("pick",)
    readonly_fields = ("chosen_at",)


class CombatStyleGearInline(admin.TabularInline):
    """The weapon and armor kinds a style fights with (#4884)."""

    model = CombatStyleGear
    formset = OneRowPerFormSet
    extra = 0
    verbose_name = "gear kind"
    verbose_name_plural = "Gear kinds"
    # The demo's help line, shown under the inline rather than only as a tooltip.
    template = "admin/covenants/combat_style_gear_inline.html"


@admin.register(CombatStyle)
class CombatStyleAdmin(admin.ModelAdmin):
    """How a character was taught to fight with magic (#4759, #4884).

    Give a character a style on their character sheet. It sets their defense style
    and how much of their armor counts. The style's skill and hit stat count on the
    Strike, technique hit and defense rolls while the character's weapon, armor and
    vow are the style's; otherwise the skill lapses.
    """

    list_display = ("name", "skill", "hit_stat", "defense_style", "armor_share_tenths")
    list_filter = ("defense_style",)
    list_select_related = ("skill", "hit_stat")
    search_fields = ("name",)
    autocomplete_fields = ("skill", "hit_stat")
    filter_horizontal = ("taught_by", "compatible_roles")
    inlines = (CombatStyleGearInline,)
    fieldsets = (
        (None, {"fields": ("name", "description")}),
        ("Attack", {"fields": ("skill", "hit_stat")}),
        ("Defense", {"fields": ("defense_style", "armor_share_tenths")}),
        ("Who learns it", {"fields": ("taught_by", "compatible_roles")}),
        CREDIT_FIELDSET,
    )
