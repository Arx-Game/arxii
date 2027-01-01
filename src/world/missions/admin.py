"""Admin for the mission graph's authored config tables (#3831).

Missions are normally authored through the Mission Studio React editor
(``world/missions/services`` + the frontend graph canvas), not through this
admin - the graph's cross-row invariants (route-set completeness, single
entry node, etc.) are enforced by the Studio's authoring/resolution service,
not by these `ModelAdmin` pages. These registrations exist so staff without
Studio access still have a table-level view of every authored row, and so
there is a fallback editor when the Studio is unavailable or a fixture needs
a one-off correction. Runtime/play-state models (``MissionInstance``,
``MissionParticipant``, ``MissionInvite``, etc.) are intentionally NOT
registered here - they are per-run rows, not staff-authored config.
"""

from django import forms
from django.contrib import admin

from world.missions.models import (
    MissionAssistPattern,
    MissionCategory,
    MissionGiver,
    MissionNode,
    MissionNodeSupportOption,
    MissionOption,
    MissionOptionOpponentLine,
    MissionOptionRoute,
    MissionOptionRouteCandidate,
    MissionOptionRouteReward,
    MissionRenownAward,
    MissionTemplate,
    MissionTheme,
)
from world.missions.services.themes import forget_themes
from world.societies.admin_inlines import MissionAwardNamedOrganizationInline


@admin.register(MissionCategory)
class MissionCategoryAdmin(admin.ModelAdmin):
    """#3831 - the content-type tag catalog (assassination, heist, courtly, ...)."""

    list_display = ["name", "display_order"]
    search_fields = ["name", "description"]
    list_editable = ["display_order"]


@admin.register(MissionTheme)
class MissionThemeAdmin(admin.ModelAdmin):
    """#5124 - what a mission or option is about; a kindling situation names a theme.

    Not a category: categories sort the board, themes kindle resonances.
    """

    list_display = ["name", "player_text", "display_order"]
    list_editable = ["display_order"]
    search_fields = ["name", "description", "player_text"]


class MissionTemplateAdminForm(forms.ModelForm):
    """A mission, refusing a reward rule that has no payout yet, as the API does.

    It has no ``Meta``: the admin builds the model form.
    """

    def clean_reward_group_rule(self) -> str:
        return MissionTemplate.validate_reward_group_rule_is_built(
            self.cleaned_data["reward_group_rule"]
        )


@admin.register(MissionTemplate)
class MissionTemplateAdmin(admin.ModelAdmin):
    """#3831 - an authored mission: the static graph plus its availability metadata."""

    form = MissionTemplateAdminForm

    list_display = [
        "name",
        "level_band_min",
        "level_band_max",
        "risk_tier",
        "arc_scope",
        "visibility",
        "is_active",
    ]
    list_filter = ["arc_scope", "visibility", "is_active", "risk_tier", "scope"]
    search_fields = ["name", "summary"]
    # Sorted so mission pickers (task templates, crisis options) list names alphabetically.
    ordering = ["name"]
    list_select_related = ["created_in_era", "report_to_role"]
    autocomplete_fields = ["created_in_era", "report_to_role"]
    filter_horizontal = ["categories", "themes"]

    def save_related(self, request, form, formsets, change: bool) -> None:
        """Drop the mission's kept themes once the picker has written them (#5642)."""
        super().save_related(request, form, formsets, change)
        forget_themes(form.instance)


@admin.register(MissionNode)
class MissionNodeAdmin(admin.ModelAdmin):
    """#3831 - one decision point in a mission graph."""

    list_display = ["template", "key", "is_entry", "conflict_mode", "location_mode"]
    list_filter = ["is_entry", "conflict_mode", "location_mode"]
    search_fields = ["key", "template__name"]
    list_select_related = ["template", "target_area"]
    autocomplete_fields = [
        "template",
        "target_area",
        "track_success_target",
        "track_failure_target",
    ]


@admin.register(MissionOption)
class MissionOptionAdmin(admin.ModelAdmin):
    """#3831 - one choice available at a MissionNode."""

    list_display = ["node", "order", "key", "option_kind", "source_kind", "difficulty_word"]
    list_filter = [
        "option_kind",
        "source_kind",
        "difficulty_word",
        "encounter_risk_level",
        "opens_as_standoff",
    ]
    search_fields = ["key", "node__key", "authored_ic_framing"]
    list_select_related = ["node", "authored_check_type", "branch_target", "challenge"]
    autocomplete_fields = [
        "node",
        "authored_check_type",
        "branch_target",
        "challenge",
        "opposition_sheet",
        "opposition_check_type",
    ]
    filter_horizontal = ["themes"]

    def save_related(self, request, form, formsets, change: bool) -> None:
        """Drop the option's kept themes once the picker has written them (#5642)."""
        super().save_related(request, form, formsets, change)
        forget_themes(form.instance)


@admin.register(MissionOptionOpponentLine)
class MissionOptionOpponentLineAdmin(admin.ModelAdmin):
    """#3831 - an authored opponent an ENCOUNTER option spawns."""

    list_display = ["option", "creature_template", "count", "position_name", "order"]
    list_select_related = ["option", "creature_template"]
    autocomplete_fields = ["option", "creature_template"]
    search_fields = ["option__key", "creature_template__name"]


@admin.register(MissionOptionRoute)
class MissionOptionRouteAdmin(admin.ModelAdmin):
    """#3831 - where a MissionOption leads (one row per resolved outcome tier)."""

    list_display = ["option", "outcome_tier", "target_node", "is_random_set", "beat_outcome"]
    list_filter = ["is_random_set", "beat_outcome"]
    search_fields = ["option__key", "option__node__key"]
    list_select_related = ["option", "outcome_tier", "target_node"]
    autocomplete_fields = ["option", "outcome_tier", "target_node", "consequence"]


@admin.register(MissionOptionRouteCandidate)
class MissionOptionRouteCandidateAdmin(admin.ModelAdmin):
    """#3831 - one weighted destination in a randomized MissionOptionRoute."""

    list_display = ["route", "target_node", "weight"]
    search_fields = ["route__option__key", "target_node__key"]
    list_select_related = ["route", "target_node"]
    autocomplete_fields = ["route", "target_node", "consequence"]


@admin.register(MissionOptionRouteReward)
class MissionOptionRouteRewardAdmin(admin.ModelAdmin):
    """#3831 - authored reward template attached to a route or a route candidate."""

    list_display = ["kind", "sink", "route", "candidate", "amount", "contract_holder_only"]
    list_filter = ["kind", "sink", "contract_holder_only"]
    list_select_related = ["route", "candidate"]
    autocomplete_fields = ["route", "candidate", "resonance", "item_template", "followon_offer"]


@admin.register(MissionRenownAward)
class MissionRenownAwardAdmin(admin.ModelAdmin):
    """#3831 - authored Renown award bundle attached to a route."""

    list_display = ["route", "magnitude", "risk", "reach_override", "contract_holder_only"]
    list_filter = ["magnitude", "risk", "contract_holder_only"]
    list_select_related = ["route"]
    autocomplete_fields = ["route"]
    filter_horizontal = ["archetypes"]
    inlines = [MissionAwardNamedOrganizationInline]

    def get_form(self, request, obj=None, **kwargs):
        """The approved page's help lines, and what the magnitude currently pays."""
        from world.societies.constants import RenownMagnitude  # noqa: PLC0415
        from world.societies.named_organizations import named_organization_base  # noqa: PLC0415
        from world.societies.renown import _magnitude_awards  # noqa: PLC0415

        form = super().get_form(request, obj, **kwargs)
        fields = form.base_fields
        fields["route"].help_text = (
            "One route per outcome tier. Author a smaller reaction on the partial-success "
            "route, or none."
        )
        fields[
            "magnitude"
        ].help_text = "Drives fame, prestige and the base of each named organization's reaction."
        fields["archetypes"].help_text = (
            "Read through each society's principles (as today) and through each named "
            "organization's own principles."
        )
        if obj is not None and obj.magnitude:
            fame, prestige = _magnitude_awards(obj.magnitude)
            label = RenownMagnitude(obj.magnitude).label
            fields["magnitude"].help_text += (
                f" {label} currently pays: fame {fame}, prestige {prestige}, named "
                f"organization {named_organization_base(obj.magnitude)} "
                "(from Renown magnitude awards)."
            )
        return form


@admin.register(MissionAssistPattern)
class MissionAssistPatternAdmin(admin.ModelAdmin):
    """#3831 - catalog row auto-offering support moves wherever context + qualifier match."""

    list_display = ["name", "support_check_type", "difficulty_level", "easing", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    list_select_related = ["capability", "support_check_type"]
    autocomplete_fields = ["capability", "support_check_type", "complication_consequence"]
    filter_horizontal = ["check_types", "challenge_categories"]


@admin.register(MissionNodeSupportOption)
class MissionNodeSupportOptionAdmin(admin.ModelAdmin):
    """#3831 - authored gem: a per-node support move adding to or suppressing patterns."""

    list_display = ["node", "flavor_template", "difficulty_level", "easing", "suppress_patterns"]
    list_filter = ["suppress_patterns"]
    search_fields = ["node__key", "flavor_template"]
    list_select_related = ["node", "capability", "support_check_type"]
    autocomplete_fields = ["node", "capability", "support_check_type", "complication_consequence"]


@admin.register(MissionGiver)
class MissionGiverAdmin(admin.ModelAdmin):
    """#3831 - an abstracted offer point publishing a curated set of mission templates."""

    list_display = ["name", "giver_kind", "org", "is_active"]
    list_filter = ["giver_kind", "is_active"]
    search_fields = ["name"]
    raw_id_fields = ["target"]
    autocomplete_fields = ["org"]
    filter_horizontal = ["templates"]
