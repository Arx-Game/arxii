"""
Mechanics System Admin

Admin configuration for game mechanics models.
"""

import json
from typing import Any

from django.contrib import admin, messages
from django.contrib.admin.models import ADDITION, LogEntry
from django.core.exceptions import PermissionDenied
from django.db.models import F
from django.forms import ModelForm
from django.http import HttpRequest, HttpResponse, HttpResponseRedirect
from django.template.response import TemplateResponse
from django.urls import URLPattern, path, reverse
from django.utils.html import format_html_join

from world.achievements.models import RewardDefinition
from world.admin_utils import CLOSED, RARELY_CHANGED, FoldedFieldsMixin, OneRowPerFormSet
from world.conditions.models import ConditionModifierEffect
from world.covenants.models import CovenantLevelBonus, CovenantRoleBonus, VowStatScaling
from world.distinctions.models import DistinctionEffect
from world.forms.models import FormCombatProfileEffect
from world.items.crafting.models import CraftingRecipeModifier
from world.items.models import FashionStyleBonus
from world.mechanics.constants import (
    EQUIPMENT_RELEVANT_CATEGORIES,
    MANEUVER_EFFECT_BASE_HELP,
    MODIFIER_TARGET_LINK_CATEGORIES,
    EffectKind,
)
from world.mechanics.models import (
    AestheticAxisConfig,
    Application,
    ApproachConsequence,
    ChallengeApproach,
    ChallengeCategory,
    ChallengeInstance,
    ChallengeTemplate,
    ChallengeTemplateConsequence,
    ChallengeTemplateProperty,
    CharacterEngagement,
    CharacterModifier,
    ContextConsequencePool,
    ManeuverEffect,
    ModifierCategory,
    ModifierSource,
    ModifierTarget,
    ObjectProperty,
    Prerequisite,
    Property,
    PropertyCategory,
    PropertyDamageModifier,
    PropertyDetonation,
    PropertyDurability,
    SituationChallengeLink,
    SituationInstance,
    SituationTemplate,
    SituationTrapLink,
    TraitCapabilityDerivation,
)

DESCRIPTION_TRUNCATE_LENGTH = 50


@admin.register(ModifierCategory)
class ModifierCategoryAdmin(FoldedFieldsMixin, admin.ModelAdmin):
    list_display = ["name", "description_truncated", "display_order"]
    folded_fields = ["display_order"]
    search_fields = ["name", "description"]
    ordering = ["display_order", "name"]
    list_editable = ["display_order"]

    @admin.display(description="Description")
    def description_truncated(self, obj):
        if obj.description and len(obj.description) > DESCRIPTION_TRUNCATE_LENGTH:
            return obj.description[:DESCRIPTION_TRUNCATE_LENGTH] + "..."
        return obj.description or ""


class BeingFavorRowsFilter(admin.SimpleListFilter):
    """Hide, or show only, the favor targets that name one being.

    Every being has two (#4333), so they outnumber every other target once the
    pantheon grows. The category filter can pick one favor category but cannot leave
    both out.
    """

    title = "a being's own favor rows"
    parameter_name = "being_rows"
    HIDE = "hide"
    ONLY = "only"

    def lookups(self, _request: HttpRequest, _model_admin: Any) -> list[tuple[str, str]]:
        return [(self.HIDE, "Hidden"), (self.ONLY, "Only these")]

    def queryset(self, _request: HttpRequest, queryset: Any) -> Any:
        if self.value() == self.HIDE:
            return queryset.filter(target_being__isnull=True)
        if self.value() == self.ONLY:
            return queryset.filter(target_being__isnull=False)
        return queryset


def _boxes_by_category_attrs() -> dict[str, str]:
    """What ``arx_admin.js`` reads off the category select of a modifier target (#5622).

    ``data-boxes-shown-for`` maps each category-bound box to the ids of the categories it
    goes with (``MODIFIER_TARGET_LINK_CATEGORIES``). The script shows a box when the picked
    category is one of them, or the box holds a value or an error, and adds one link that
    shows every box. With scripting off every box shows.
    """
    names = set().union(*MODIFIER_TARGET_LINK_CATEGORIES.values())
    ids = dict(ModifierCategory.objects.filter(name__in=names).values_list("name", "pk"))
    shown_for = {
        box: sorted(str(ids[name]) for name in categories if name in ids)
        for box, categories in MODIFIER_TARGET_LINK_CATEGORIES.items()
    }
    return {
        "data-boxes-shown-for": json.dumps(shown_for),
        "data-boxes-show": "Show the boxes other categories use",
        "data-boxes-hide": "Hide the boxes other categories use",
    }


@admin.register(ModifierTarget)
class ModifierTargetAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "category",
        "target_trait",
        "target_being",
        "targets_patron",
        "scope_maneuver_effect",
        "scope_effect_kind",
        "scope_technique",
        "scope_gift",
        "scope_technique_function",
        "scope_damage_type",
        "scope_resonance",
        "scope_opponent_property",
        "scope_opponent_condition",
        "target_check_category",
        "target_scope_check_type",
        "scope_all_checks",
        "target_condition",
        "display_order",
        "is_active",
        "spent_at_creation",
    ]
    list_filter = [
        "category",
        BeingFavorRowsFilter,
        "is_active",
        "spent_at_creation",
        "scope_all_checks",
    ]
    autocomplete_fields = [
        "target_trait",
        "target_check_category",
        "target_scope_check_type",
        "target_condition",
        "scope_technique",
        "scope_gift",
        "scope_damage_type",
        "scope_resonance",
        "scope_opponent_property",
        "scope_opponent_condition",
    ]
    # target_being__name (#4333): a being's favor targets are found by the being's
    # name in every picker that autocompletes against this admin.
    search_fields = ["name", "description", "target_being__name"]
    change_list_template = "admin/mechanics/modifiertarget/change_list.html"
    # A target that names a being sorts after every target that names none, beside
    # that being's other target: each being has two, so sorted by category first they
    # stood ahead of the stats and resonances and would bury them as beings are added.
    # The pickers that autocomplete against this admin list in the same order.
    ordering = [
        F("target_being__name").asc(nulls_first=True),
        "category__display_order",
        "display_order",
        "name",
    ]
    list_editable = ["display_order", "is_active", "spent_at_creation"]
    list_select_related = [
        "category",
        "target_being",
        "target_trait",
        "scope_maneuver_effect",
        "scope_technique",
        "scope_technique__gift",
        "scope_gift",
        "scope_damage_type",
        "scope_resonance",
        "scope_opponent_property",
        "scope_opponent_condition",
        "target_check_category",
        "target_scope_check_type",
        "target_condition",
    ]
    # #4386: staff see what hands out a target (e.g. what grants "cannot botch at
    # Riding") without leaving the page: every authored row that grants a modifier on it.
    readonly_fields = ["granted_by"]

    # Rarely used boxes sit in closed blocks at the foot of the form (#5622).
    _rarely_changed = ["display_order", "spent_at_creation", "is_styleable", "styleable_adjective"]
    # The scopes belong to maneuver effect targets, and "all checks" to botch immunity.
    _scope = [
        "scope_maneuver_effect",
        "scope_effect_kind",
        "scope_technique",
        "scope_gift",
        "scope_technique_function",
        "scope_damage_type",
        "scope_resonance",
        "scope_opponent_property",
        "scope_opponent_condition",
        "scope_all_checks",
    ]

    def get_fieldsets(self, request: HttpRequest, obj: ModifierTarget | None = None) -> Any:
        """The default form, with the rarely used boxes and the scopes in closed blocks.

        Built from ``get_fields``, so a column added to the model later still appears in
        the first block. The Scope block is drawn open for a target that has a scope,
        because the scope is what such a target is: a saved one, one the page is being
        filled in with ("Save and add another"), or one just posted.
        """
        fields = self.get_fields(request, obj)
        folded = {*self._rarely_changed, *self._scope}
        scope: dict[str, Any] = {"fields": [name for name in self._scope if name in fields]}
        if request.method == "POST":
            shown: Any = request.POST
        elif obj is None:
            shown = self.get_changeform_initial_data(request)
        else:
            shown = {name: obj.serializable_value(name) for name in scope["fields"]}
        if not any(shown.get(name) for name in scope["fields"]):
            scope["classes"] = [CLOSED]
        return [
            (None, {"fields": [name for name in fields if name not in folded]}),
            (
                RARELY_CHANGED,
                {
                    "fields": [name for name in self._rarely_changed if name in fields],
                    "classes": [CLOSED],
                },
            ),
            ("Scope", scope),
        ]

    @admin.display(description="Granted by")
    def granted_by(self, obj: ModifierTarget) -> str:
        """The authored rows that grant a modifier on this target: distinction effects,
        condition effects, crafting recipe modifiers, achievement reward definitions, form
        combat profile effects, and, for a target the equipment walk reaches, covenant
        level and role bonuses, vow stat scalings and fashion style bonuses. Those four
        reach a character only through that walk (``EQUIPMENT_RELEVANT_CATEGORIES``), so on
        any other target they grant nothing and are not listed. Per-character rows are left
        out."""
        if obj.pk is None:
            return "-"
        sources: list[tuple[str, Any]] = [
            (
                "Distinction",
                DistinctionEffect.objects.filter(target=obj).select_related(
                    "distinction", "target"
                ),
            ),
            (
                "Condition",
                ConditionModifierEffect.objects.filter(modifier_target=obj).select_related(
                    "condition", "stage__condition", "modifier_target"
                ),
            ),
            (
                "Crafting recipe",
                CraftingRecipeModifier.objects.filter(target=obj).select_related(
                    "recipe", "target"
                ),
            ),
            ("Achievement reward", RewardDefinition.objects.filter(modifier_target=obj)),
            (
                "Form combat profile",
                FormCombatProfileEffect.objects.filter(target=obj).select_related(
                    "profile__form", "target__category"
                ),
            ),
        ]
        if obj.category.name in EQUIPMENT_RELEVANT_CATEGORIES:
            sources += self._equipment_walk_sources(obj)
        labels = [f"{kind}: {row}" for kind, rows in sources for row in rows]
        if not labels:
            return "Nothing grants this target yet."
        return format_html_join("", "<div>{}</div>", ((label,) for label in labels))

    @staticmethod
    def _equipment_walk_sources(obj: ModifierTarget) -> list[tuple[str, Any]]:
        """The ``granted_by`` grantors that reach a target only through the equipment walk."""
        return [
            (
                "Covenant level bonus",
                CovenantLevelBonus.objects.filter(modifier_target=obj).select_related(
                    "modifier_target"
                ),
            ),
            (
                "Covenant role bonus",
                CovenantRoleBonus.objects.filter(modifier_target=obj).select_related(
                    "covenant_role", "modifier_target"
                ),
            ),
            (
                "Vow stat scaling",
                VowStatScaling.objects.filter(modifier_target=obj).select_related(
                    "covenant_role", "modifier_target"
                ),
            ),
            (
                "Fashion style",
                FashionStyleBonus.objects.filter(target=obj).select_related(
                    "fashion_style", "target"
                ),
            ),
        ]

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        """Correct the trait help text for language traits (model text says stat only),
        and tell the page which boxes go with which category (#5622)."""
        formfield = super().formfield_for_foreignkey(db_field, request, **kwargs)
        if db_field.name == "category" and formfield:  # noqa: STRING_LITERAL
            formfield.widget.attrs.update(_boxes_by_category_attrs())
        if db_field.name == "target_trait" and formfield:  # noqa: STRING_LITERAL
            formfield.help_text = (
                "The trait this target modifies. For the stat category pick the stat; "
                "for the language category pick the language trait. Leave blank for "
                "categories whose target systems are not built yet."
            )
        return formfield

    # -- "Create the missing lever rows" (#5581) ---------------------------------

    def get_urls(self) -> list[URLPattern]:
        extra = [
            path(
                "create-lever-rows/",
                self.admin_site.admin_view(self.create_lever_rows_view),
                name="arxii_modifiertarget_create_lever_rows",
            )
        ]
        return extra + super().get_urls()

    def changelist_view(self, request: HttpRequest, extra_context: dict | None = None):
        """The list page, with the button for the lever rows (superusers only)."""
        extra_context = dict(extra_context or {})
        if request.user.is_superuser:
            extra_context["lever_rows_url"] = reverse(
                "admin:arxii_modifiertarget_create_lever_rows"
            )
        return super().changelist_view(request, extra_context=extra_context)

    def create_lever_rows_view(self, request: HttpRequest) -> HttpResponse:
        """List the lever rows the code reads and the database lacks; create them on POST.

        ``world.mechanics.lever_rows`` does the work. The page never changes or deletes
        a row. The rows are credited to the superuser who pressed the button, who is
        linked to a contributor on the spot when they have none, as the table paste does.
        """
        # Imported here: web.admin loads this app's models and admins at import.
        from web.admin.paste_common import paste_contributor  # noqa: PLC0415
        from world.mechanics.lever_rows import (  # noqa: PLC0415
            create_missing_lever_rows,
            missing_lever_rows,
        )

        if not request.user.is_superuser:
            raise PermissionDenied
        changelist_url = reverse("admin:arxii_modifiertarget_changelist")
        if request.method == "POST":
            try:
                contributor = paste_contributor(request.user)
            except ValueError as refusal:
                self.message_user(request, str(refusal), messages.ERROR)
                return HttpResponseRedirect(changelist_url)
            created = create_missing_lever_rows(written_by=contributor)
            if created.targets:
                LogEntry.objects.log_actions(
                    request.user.pk,
                    created.targets,
                    ADDITION,
                    change_message="Created as a missing lever row (#5581)",
                )
                names = ", ".join(f"{t.category.name} / {t.name}" for t in created.targets)
                self.message_user(request, f"Created: {names}.", messages.SUCCESS)
            else:
                self.message_user(request, "Every lever row exists.", messages.WARNING)
            return HttpResponseRedirect(changelist_url)
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,  # noqa: SLF001 - Django's public model options
            "title": "Create the missing lever rows",
            "missing": missing_lever_rows(),
            "changelist_url": changelist_url,
        }
        return TemplateResponse(
            request, "admin/mechanics/modifiertarget/create_lever_rows.html", context
        )


@admin.register(ManeuverEffect)
class ManeuverEffectAdmin(admin.ModelAdmin):
    """#4783: the fixed catalog of maneuver effects. Staff edit a base value; the set of
    rows is fixed, so there is no add and no delete, and the key never changes."""

    list_display = ["key_label", "kind_label", "base_value", "size"]
    fields = ["key", "kind_label", "base_value", "size", "notes"]
    readonly_fields = ["kind_label"]

    @admin.display(description="Key", ordering="key")
    def key_label(self, obj: ManeuverEffect) -> str:
        return obj.get_key_display()

    @admin.display(description="Kind")
    def kind_label(self, obj: ManeuverEffect) -> str:
        return EffectKind(obj.kind).label

    def get_readonly_fields(self, request: HttpRequest, obj: ManeuverEffect | None = None):
        return [*super().get_readonly_fields(request, obj), "key"]

    def get_form(
        self,
        request: HttpRequest,
        obj: ManeuverEffect | None = None,
        change: bool = False,
        **kwargs: Any,
    ) -> type[ModelForm]:
        """An effect with its own base-value help shows it (#5026: the thrown share)."""
        form = super().get_form(request, obj, change, **kwargs)
        help_text = MANEUVER_EFFECT_BASE_HELP.get(obj.key) if obj is not None else None
        if help_text is not None and "base_value" in form.base_fields:  # noqa: STRING_LITERAL
            form.base_fields["base_value"].help_text = help_text  # noqa: STRING_LITERAL
        return form

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        return False

    def has_delete_permission(
        self,
        request: HttpRequest,  # noqa: ARG002
        obj: ManeuverEffect | None = None,  # noqa: ARG002
    ) -> bool:
        return False


@admin.register(ModifierSource)
class ModifierSourceAdmin(admin.ModelAdmin):
    list_display = ["id", "get_source_type", "source_display"]
    list_filter = [
        ("distinction_effect", admin.EmptyFieldListFilter),
    ]
    # A marking belongs to one character, so its list would be every marking in the game.
    raw_id_fields = ["distinction_effect", "character_distinction", "feature_marking"]

    @admin.display(description="Type")
    def get_source_type(self, obj):
        # Use model property, capitalize for display
        return obj.source_type.capitalize()


@admin.register(CharacterModifier)
class CharacterModifierAdmin(admin.ModelAdmin):
    list_display = [
        "character_name",
        "get_modifier_target",
        "value",
        "source",
        "expires_at",
        "created_at",
    ]
    list_filter = [
        "target__category",
        ("expires_at", admin.EmptyFieldListFilter),
    ]
    search_fields = ["character__character__db_key"]
    list_select_related = [
        "character",
        "character__character",
        "target",
        "target__category",
        "source",
    ]
    raw_id_fields = ["character", "source"]
    readonly_fields = ["created_at"]

    @admin.display(description="Character")
    def character_name(self, obj):
        return obj.character.character.db_key

    @admin.display(description="Modifier Target")
    def get_modifier_target(self, obj):
        return obj.target.name


# ---------------------------------------------------------------------------
# Property / Application layer
# ---------------------------------------------------------------------------


@admin.register(Prerequisite)
class PrerequisiteAdmin(admin.ModelAdmin):
    list_display = ["name", "description"]
    search_fields = ["name"]


@admin.register(PropertyCategory)
class PropertyCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "display_order"]
    list_editable = ["display_order"]
    search_fields = ["name"]


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    autocomplete_fields = ["personas"]
    list_display = ["name", "category"]
    list_filter = ["category"]
    search_fields = ["name"]
    list_select_related = ["category"]


@admin.register(PropertyDurability)
class PropertyDurabilityAdmin(admin.ModelAdmin):
    """How tough a thing holding a property is, and what repairing it costs (#5350, #5570).

    The "Unreinforced Thing" row, with a default level, is the one every thing without a
    durable property of its own is tough by; the Required content page asks for it.
    """

    list_display = [
        "property",
        "default_level",
        "resistance_profile",
        "repair_threshold",
        "repair_days",
    ]
    search_fields = ["property__name"]
    autocomplete_fields = ["property", "resistance_profile"]
    list_select_related = ["property", "resistance_profile"]


@admin.register(Application)
class ApplicationAdmin(admin.ModelAdmin):
    list_display = [
        "name",
        "capability",
        "target_property",
        "required_effect_property",
        "way_of_moving",
        "dodges",
    ]
    list_filter = ["capability", "way_of_moving", "dodges"]
    search_fields = ["name"]
    list_select_related = ["capability", "target_property", "required_effect_property"]


@admin.register(PropertyDamageModifier)
class PropertyDamageModifierAdmin(admin.ModelAdmin):
    list_display = ["property", "damage_type", "modifier_value"]
    list_filter = ["damage_type"]
    list_select_related = ["property", "damage_type"]


@admin.register(PropertyDetonation)
class PropertyDetonationAdmin(admin.ModelAdmin):
    list_display = ["property", "consequence_pool"]
    search_fields = ["property__name"]
    list_select_related = ["property", "consequence_pool"]


# ---------------------------------------------------------------------------
# Trait → Capability derivation
# ---------------------------------------------------------------------------


@admin.register(TraitCapabilityDerivation)
class TraitCapabilityDerivationAdmin(admin.ModelAdmin):
    list_display = ["trait", "capability", "base_value", "trait_multiplier"]
    list_filter = ["capability"]
    list_select_related = ["trait", "capability"]


# ---------------------------------------------------------------------------
# Challenge system
# ---------------------------------------------------------------------------


class ChallengeTemplateConsequenceInline(admin.TabularInline):
    model = ChallengeTemplateConsequence
    formset = OneRowPerFormSet
    extra = 1


class ChallengeApproachInline(admin.TabularInline):
    model = ChallengeApproach
    formset = OneRowPerFormSet
    extra = 1


class ApproachConsequenceInline(admin.TabularInline):
    model = ApproachConsequence
    formset = OneRowPerFormSet
    extra = 1


@admin.register(ChallengeCategory)
class ChallengeCategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "display_order"]
    list_editable = ["display_order"]


class ChallengeTemplatePropertyInline(admin.TabularInline):
    model = ChallengeTemplateProperty
    formset = OneRowPerFormSet
    extra = 1


@admin.register(ChallengeTemplate)
class ChallengeTemplateAdmin(admin.ModelAdmin):
    list_display = ["name", "category", "challenge_type", "severity_level", "discovery_type"]
    list_filter = ["category", "challenge_type", "discovery_type"]
    search_fields = ["name"]
    inlines = [
        ChallengeTemplatePropertyInline,
        ChallengeApproachInline,
        ChallengeTemplateConsequenceInline,
    ]


@admin.register(ChallengeApproach)
class ChallengeApproachAdmin(admin.ModelAdmin):
    list_display = ["challenge_template", "application", "check_type", "display_name"]
    list_filter = ["challenge_template"]
    list_select_related = ["challenge_template", "application", "check_type"]
    inlines = [ApproachConsequenceInline]


@admin.register(ChallengeTemplateConsequence)
class ChallengeTemplateConsequenceAdmin(admin.ModelAdmin):
    list_display = [
        "challenge_template",
        "consequence",
        "resolution_type",
    ]
    list_filter = ["challenge_template", "resolution_type"]
    list_select_related = ["challenge_template", "consequence"]


@admin.register(ObjectProperty)
class ObjectPropertyAdmin(admin.ModelAdmin):
    list_display = ["object", "property", "value", "created_at"]
    list_filter = ["property"]
    raw_id_fields = ["object", "source_condition", "source_challenge"]


# ---------------------------------------------------------------------------
# Situation system
# ---------------------------------------------------------------------------


class SituationChallengeLinkInline(admin.TabularInline):
    model = SituationChallengeLink
    formset = OneRowPerFormSet
    fk_name = "situation_template"
    extra = 1


class SituationTrapLinkInline(admin.TabularInline):
    model = SituationTrapLink
    formset = OneRowPerFormSet
    fk_name = "situation_template"
    extra = 1


@admin.register(SituationTemplate)
class SituationTemplateAdmin(admin.ModelAdmin):
    list_display = ["name", "category"]
    list_filter = ["category"]
    search_fields = ["name"]
    inlines = [SituationChallengeLinkInline, SituationTrapLinkInline]


@admin.register(SituationInstance)
class SituationInstanceAdmin(admin.ModelAdmin):
    list_display = ["template", "location", "is_active", "created_at"]
    list_filter = ["is_active"]
    raw_id_fields = ["location", "created_by", "scene"]


@admin.register(ChallengeInstance)
class ChallengeInstanceAdmin(admin.ModelAdmin):
    autocomplete_fields = ["target_object"]
    list_display = ["template", "location", "is_active", "is_revealed"]
    list_filter = ["is_active", "is_revealed"]
    raw_id_fields = ["location", "situation_instance"]


@admin.register(ContextConsequencePool)
class ContextConsequencePoolAdmin(admin.ModelAdmin):
    list_display = ("property", "consequence_pool", "check_type")
    list_filter = ("property",)
    raw_id_fields = ("consequence_pool",)


# ---------------------------------------------------------------------------
# Engagement
# ---------------------------------------------------------------------------


@admin.register(CharacterEngagement)
class CharacterEngagementAdmin(admin.ModelAdmin):
    autocomplete_fields = ["character", "free_dig_deeps_given_by"]
    list_display = ("character", "engagement_type", "escalation_level", "started_at")
    list_filter = ("engagement_type",)
    readonly_fields = ("started_at",)


# ---------------------------------------------------------------------------
# #3831
# ---------------------------------------------------------------------------


@admin.register(AestheticAxisConfig)
class AestheticAxisConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton tuning the motif/style coherence walk (#546)."""

    list_display = [
        "base_magnitude",
        "full_combination_bonus",
        "perception_multiplier",
        "perception_breadth_cap",
    ]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not AestheticAxisConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False
