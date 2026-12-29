"""Check system admin configuration."""

from django.contrib import admin
from django.core.exceptions import ValidationError
from django.forms.models import BaseInlineFormSet
from django.http import HttpRequest

from world.admin_utils import FoldedFieldsMixin, OneRowPerFormSet
from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.models import (
    CheckCall,
    CheckCallTarget,
    CheckCategory,
    CheckScaleConfig,
    CheckType,
    CheckTypeAspect,
    CheckTypeCapabilityModifier,
    CheckTypeSpecialization,
    CheckTypeTrait,
    Consequence,
    ConsequenceEffect,
    LevelTier,
    ModifierLevelBaseline,
    ModifierSizeFraction,
    ModifierTaper,
    ModifierValue,
)
from world.checks.modifier_values import (
    level_baseline,
    level_width,
    load_baselines,
    rank_band_share,
)
from world.checks.types import round_half_up
from world.societies.admin_inlines import ConsequenceNamedOrganizationInline

# Levels the size fraction form shows its derived values at.
_SAMPLE_LEVELS = (1, 6, 11, 16, 21, 26)


class CheckTypeInline(admin.TabularInline):
    model = CheckType
    formset = OneRowPerFormSet
    extra = 0
    fields = ["name", "description", "is_active", "display_order"]


@admin.register(CheckCategory)
class CheckCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "display_order", "is_social"]
    list_filter = ["is_social"]
    search_fields = ["name"]
    ordering = ["display_order", "name"]
    list_editable = ["display_order", "is_social"]
    inlines = [CheckTypeInline]


class CheckTypeTraitInline(admin.TabularInline):
    model = CheckTypeTrait
    formset = OneRowPerFormSet
    extra = 1
    fields = ["trait", "weight"]
    autocomplete_fields = ["trait"]
    ordering = ["-weight", "trait__name"]


class CheckTypeAspectInline(admin.TabularInline):
    model = CheckTypeAspect
    formset = OneRowPerFormSet
    extra = 1
    fields = ["aspect", "weight"]
    autocomplete_fields = ["aspect"]
    ordering = ["-weight"]


class CheckTypeCapabilityModifierInline(admin.TabularInline):
    model = CheckTypeCapabilityModifier
    formset = OneRowPerFormSet
    extra = 1
    fields = ["capability", "weight"]
    autocomplete_fields = ["capability"]
    ordering = ["-weight"]


@admin.register(CheckType)
class CheckTypeAdmin(FoldedFieldsMixin, admin.ModelAdmin):
    # Kept although the owner is read-only here: the wide-select check reads it (W001).
    autocomplete_fields = ["owner_sheet"]
    list_display = ["name", "category", "is_active", "display_order", "owner_sheet"]
    list_filter = ["category", "is_active"]
    search_fields = ["name", "description"]
    ordering = ["category__display_order", "display_order", "name"]
    list_editable = ["is_active", "display_order"]
    inlines = [CheckTypeTraitInline, CheckTypeAspectInline, CheckTypeCapabilityModifierInline]
    folded_fields = ["display_order"]
    # The code sets the owner for a check it builds for one character; staff never pick
    # one, so it is a read-only line, and only on a check that has one (#5622).
    readonly_fields = ["owner_sheet"]

    def get_fields(self, request: HttpRequest, obj: CheckType | None = None) -> list[str]:
        fields = super().get_fields(request, obj)
        if obj is None or obj.owner_sheet_id is None:
            return [name for name in fields if name != "owner_sheet"]  # noqa: STRING_LITERAL
        return fields


# ---------------------------------------------------------------------------
# Consequence system
# ---------------------------------------------------------------------------


class ConsequenceEffectFormSet(BaseInlineFormSet):
    """Runs the trial rules over the whole proposed effect set (#4501).

    The cost rule needs the sibling effects, which an inline form saves after the
    consequence's own ``clean``; the Trial builder runs the same rule over its own set.
    """

    def clean(self) -> None:
        super().clean()
        if any(self.errors):
            return
        proposed = [
            form.instance
            for form in self.forms
            if form.cleaned_data
            and not form.cleaned_data.get("DELETE")
            and form.cleaned_data.get("effect_type")
        ]
        errors = self.instance.trial_rule_errors(proposed)
        if errors:
            raise ValidationError(errors)


class ConsequenceEffectInline(admin.TabularInline):
    model = ConsequenceEffect
    formset = ConsequenceEffectFormSet
    extra = 1
    # #4473: a LEGEND_AWARD effect names organizations on its own page.
    show_change_link = True
    # #2987: crime tags on a LEGEND_AWARD effect are authored here (the content
    # export deliberately drops them: CrimeKind rows are seeder-owned pks).
    autocomplete_fields = ["crime_kinds"]


_EFFECT_FIELDS = ("consequence", "effect_type", "execution_order", "target")
_LEGEND_AWARD_FIELDS = (
    "legend_base_value",
    "legend_source_type",
    "legend_description_template",
    "crime_kinds",
)


_TRIAL_FIELDS = (
    "grants_known",
    "technique",
    "training_points",
    "training_meter_size",
    "grants_technique_outright",
    "scar_is_cosmetic",
)


_PRIMUM_FIELDS = ("primum_reveal",)

_INFECTION_FIELDS = ("infection_target", "surplus_percent")


@admin.register(ConsequenceEffect)
class ConsequenceEffectAdmin(admin.ModelAdmin):
    """One effect of a consequence, on its own page (#4473).

    The Consequence page lists effects inline. A LEGEND_AWARD effect also names the
    organizations the act harmed or helped, which needs a page of its own to hold that inline.
    """

    list_display = ["consequence", "effect_type", "execution_order"]
    list_filter = ["effect_type"]
    search_fields = ["consequence__label"]
    list_select_related = ["consequence"]
    autocomplete_fields = ["consequence", "crime_kinds", "technique"]
    inlines = [ConsequenceNamedOrganizationInline]

    def get_fieldsets(self, request, obj=None):
        """The effect and its legend award first; every other effect's fields collapsed."""
        named = {
            *_EFFECT_FIELDS,
            *_LEGEND_AWARD_FIELDS,
            *_TRIAL_FIELDS,
            *_PRIMUM_FIELDS,
            *_INFECTION_FIELDS,
        }
        others = [f for f in self.get_fields(request, obj) if f not in named]
        return (
            (None, {"fields": _EFFECT_FIELDS}),
            ("Legend award", {"fields": _LEGEND_AWARD_FIELDS}),
            (
                "Trial (#4343)",
                {
                    "fields": _TRIAL_FIELDS,
                    "description": (
                        "grants_known makes a codex entry KNOWN (Success and above). "
                        "Technique training trains or grants a technique; the cosmetic scar "
                        "flag makes a scar with no drawbacks that is never a cost."
                    ),
                },
            ),
            (
                "Perceive Primum (#5125)",
                {
                    "fields": _PRIMUM_FIELDS,
                    "description": (
                        "Reveal Primum and place charge lets the actor sense the Primum and the "
                        "charge where she stands: the strongest substance and resonance only "
                        "(a plain success) or every one (a good success). Put it on the "
                        "matching outcome's consequence."
                    ),
                },
            ),
            (
                "Infection effects (#5347)",
                {
                    "fields": _INFECTION_FIELDS,
                    "description": (
                        "Each row moves floor(surplus x percent / 100) points, at least 1. "
                        "Nothing moves for a pair of affinities that has no Fall rate. A "
                        "consequence with no row here spreads nothing when it is drawn; the "
                        "other consequences in its pool may. Soulfray stage pools carry their "
                        "own rows."
                    ),
                },
            ),
            ("Other effect fields", {"fields": others, "classes": ["collapse"]}),
        )


CAN_KILL_LABEL = "Can kill"
SPIN_THE_WHEEL_LABEL = "Spin the wheel"

#: Label and help text staff read for each of the two fields, by model field name.
_FIELD_LABELS = {
    "character_loss": (
        CAN_KILL_LABEL,
        "Tick this when the result can kill the character. With no damage of its own, the "
        "result deals a lethal hit of the scene's level. A result with damage deals only "
        "that damage. A check with this result always spins the wheel.",
    ),
    "theater": (
        SPIN_THE_WHEEL_LABEL,
        "Tick this to spin the wheel for a check that has this result, even when no result "
        "on it can kill.",
    ),
}


def _titled_boolean_filter(title: str) -> type[admin.BooleanFieldListFilter]:
    """A yes/no list filter on a boolean field, headed by ``title`` instead of the field name."""

    class TitledBooleanFilter(admin.BooleanFieldListFilter):
        def __init__(self, *args: object, **kwargs: object) -> None:
            super().__init__(*args, **kwargs)
            self.title = title

    return TitledBooleanFilter


@admin.register(Consequence)
class ConsequenceAdmin(admin.ModelAdmin):
    """The consequence list and form name two fields the way players and staff read them.

    ``character_loss`` reads "Can kill" and ``theater`` reads "Spin the wheel". The labels
    are set here, so the model's field names and verbose names stay as they are.
    """

    list_display = [
        "label",
        "outcome_tier",
        "weight",
        "can_kill",
        "spin_the_wheel",
        "deliberately_free",
        "death_check_difficulty_level",
    ]
    list_filter = [
        ("character_loss", _titled_boolean_filter(CAN_KILL_LABEL)),
        ("theater", _titled_boolean_filter(SPIN_THE_WHEEL_LABEL)),
        "deliberately_free",
    ]
    search_fields = ["label"]
    # Sorted so the consequence picker on a pool lists labels alphabetically (#4556).
    ordering = ["label"]
    list_select_related = ["outcome_tier"]
    inlines = [ConsequenceEffectInline]

    def formfield_for_dbfield(self, db_field, request, **kwargs):
        """Labels and explains the two fields staff tick to show a result's weight."""
        formfield = super().formfield_for_dbfield(db_field, request, **kwargs)
        if formfield is not None and db_field.name in _FIELD_LABELS:
            label, help_text = _FIELD_LABELS[db_field.name]
            formfield.label = label
            formfield.help_text = help_text
        return formfield

    @admin.display(description=CAN_KILL_LABEL, boolean=True, ordering="character_loss")
    def can_kill(self, obj: Consequence) -> bool:
        return obj.character_loss

    @admin.display(description=SPIN_THE_WHEEL_LABEL, boolean=True, ordering="theater")
    def spin_the_wheel(self, obj: Consequence) -> bool:
        return obj.theater


# ---------------------------------------------------------------------------
# Scene check invocation (#3295)
# ---------------------------------------------------------------------------


class CheckCallTargetInline(admin.TabularInline):
    model = CheckCallTarget
    formset = OneRowPerFormSet
    extra = 0
    fields = ["target_sheet", "status", "resolved_at"]
    readonly_fields = ["resolved_at"]
    autocomplete_fields = ["target_sheet"]


@admin.register(CheckCall)
class CheckCallAdmin(admin.ModelAdmin):
    list_display = ["check_type", "band", "scene", "caller_persona", "created_at"]
    list_filter = ["band"]
    list_select_related = ["check_type", "scene", "caller_persona"]
    autocomplete_fields = ["scene", "caller_persona", "check_type"]
    inlines = [CheckCallTargetInline]


@admin.register(CheckTypeSpecialization)
class CheckTypeSpecializationAdmin(admin.ModelAdmin):
    """#3831 - the weighted specialization contribution to a check type (#1688)."""

    list_display = ["check_type", "specialization", "weight"]
    search_fields = ["check_type__name", "specialization__name"]
    list_select_related = ["check_type", "specialization"]
    autocomplete_fields = ["check_type", "specialization"]


@admin.register(ModifierSizeFraction)
class ModifierSizeFractionAdmin(admin.ModelAdmin):
    """How much of one level's width each modifier size is worth in a lane (#5093).

    A modifier's value is its size's fraction times the level width at its level. The
    change form shows what that comes to at a few levels.
    """

    list_display = ["lane", "size", "fraction"]
    list_editable = ["fraction"]
    list_filter = ["lane"]
    ordering = ["lane", "size"]
    readonly_fields = ["derived_values"]

    @admin.display(description="Derived values at levels 1, 6, 11, 16, 21 and 26")
    def derived_values(self, obj: ModifierSizeFraction) -> str:
        if obj.pk is None:
            return "Save the row to see the values it derives."
        baselines = load_baselines(obj.lane)
        shown = []
        for level in _SAMPLE_LEVELS:
            try:
                width = baselines.width(level)
            except ModifierConfigError:
                return f"No {obj.get_lane_display()} level baseline rows cover level {level} yet."
            shown.append(f"level {level}: {max(1, round_half_up(obj.fraction * width))}")
        return "; ".join(shown)


@admin.register(ModifierValue)
class ModifierValueAdmin(admin.ModelAdmin):
    """Overrides of the derived modifier value (#4594, #5093): a row sets what one size
    is worth at one exact level, instead of its fraction times the level width.

    The change form reads the row against the level baseline: its share of that total
    and, on the check lane, the share of a rank band it spans there.
    """

    list_display = ["lane", "size", "level", "value"]
    list_editable = ["value"]
    list_filter = ["lane", "size"]
    ordering = ["lane", "size", "level"]
    readonly_fields = ["read_against_baseline"]

    @admin.display(description="Read against the level baseline")
    def read_against_baseline(self, obj: ModifierValue) -> str:
        # Imported here: the services module's import chain reaches admin autodiscovery.
        from world.checks.services import level_strength  # noqa: PLC0415

        if obj.pk is None:
            return "Save the row to read it against the level baseline."
        try:
            # A check total also carries the level's tier jump (#5093).
            baseline = (
                level_strength(obj.level)
                if obj.lane == ModifierLane.CHECK
                else level_baseline(obj.level, obj.lane)
            )
        except ModifierConfigError:
            baseline = 0
        if baseline == 0:
            return f"No level baseline row covers level {obj.level} yet."
        share = rank_band_share(obj.value, baseline)
        band = f"; {share} of a rank band at that total" if share is not None else ""
        return (
            f"A level-{obj.level} character's typical total is {baseline}: this value is "
            f"{obj.value / baseline:.0%} of it{band}."
        )


@admin.register(ModifierLevelBaseline)
class ModifierLevelBaselineAdmin(admin.ModelAdmin):
    """The typical total a character of each level reaches in a lane (#4594)."""

    list_display = ["lane", "level", "baseline"]
    list_editable = ["baseline"]
    list_filter = ["lane"]
    ordering = ["lane", "level"]

    def save_model(self, request, obj, form, change) -> None:
        super().save_model(request, obj, form, change)
        self._resync_perks(obj.lane)

    def delete_model(self, request, obj) -> None:
        lane = obj.lane
        super().delete_model(request, obj)
        self._resync_perks(lane)

    @staticmethod
    def _resync_perks(lane: str) -> None:
        """A changed perk points row can turn held perks on or off, so sync their holders."""
        if lane != ModifierLane.THREAD_PERK_POINTS:
            return
        from world.magic.services.perks import resync_all_perk_holders  # noqa: PLC0415

        resync_all_perk_holders()


@admin.register(LevelTier)
class LevelTierAdmin(admin.ModelAdmin):
    """The jump in power at the start of each tier of levels (#5093).

    A level's strength is its baseline plus the bonus of every tier that starts at or below
    it, so each row sets how far a character jumps on crossing into its tier. Every rank from
    there up starts higher by the same points (#6080), so a bonus is never worth extra ranks.
    """

    list_display = ["start_level", "bonus_points", "bonus_in_widths"]
    list_editable = ["bonus_points"]
    ordering = ["start_level"]

    @admin.display(description="Times one level's width")
    def bonus_in_widths(self, obj: LevelTier) -> str:
        """The bonus beside the points one ordinary level is worth at the tier's start level."""
        try:
            width = level_width(obj.start_level)
        except ModifierConfigError:
            return "-"
        return str(round(obj.bonus_points / width, 2)) if width > 0 else "-"


@admin.register(CheckScaleConfig)
class CheckScaleConfigAdmin(admin.ModelAdmin):
    """The share of a level's baseline a character's level adds to every roll (#5093).

    A singleton at pk 1: one row, never added or deleted.
    """

    list_display = ["level_share"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not CheckScaleConfig.objects.cached_exists()

    def has_delete_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        """The singleton is never deleted."""
        return False


@admin.register(ModifierTaper)
class ModifierTaperAdmin(admin.ModelAdmin):
    """Which source kinds taper in a lane, and how lightly (#4594).

    Leave the character's own standing (rollmod, effort, fatigue, strain, soulfray,
    capability) without a row: it never tapers.
    """

    list_display = ["lane", "source_kind", "ratio", "floor"]
    list_editable = ["ratio", "floor"]
    list_filter = ["lane"]
    ordering = ["lane", "source_kind"]
