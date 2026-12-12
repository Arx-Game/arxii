"""Django admin configuration for the societies system.

Provides administrative interfaces for managing societies,
organizations, memberships, reputations, and legend entries.

Note: Realm admin is in the `realms` app.
"""

from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.http import HttpRequest
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from web.admin.help_text import LiteralHelpTextMixin
from web.admin.reviewed_delete import ReviewedDeleteMixin

# =============================================================================
# Inline Classes
# =============================================================================
from world.admin_utils import OneRowPerFormSet
from world.channels.services import provision_org_channel
from world.codex.admin import GrantReachOnSaveMixin
from world.codex.models import OrganizationCodexGrant
from world.codex.services import apply_organization_codex_grants
from world.contributors.admin import CREDIT_FIELDSET
from world.societies.constants import LEGEND_SIZE_DEFAULTS, PRINCIPLE_FIELD_NAMES
from world.societies.houses.models import OrganizationFacet
from world.societies.models import (
    AssociationConfig,
    CovenantLegendCredit,
    CrewSlot,
    CrimeVoteWeight,
    Crown,
    CrownBid,
    CrownVote,
    DistinctionOrganizationGrant,
    DistinctionOrganizationTie,
    DistinctionPrestigeGrant,
    GangTurfDetails,
    GangTurfReputationAward,
    GangTurfTierThreshold,
    LegendDeedStory,
    LegendEntry,
    LegendEntryRecognition,
    LegendEvent,
    LegendHonor,
    LegendLevelCalibration,
    LegendRecognitionEvidence,
    LegendRecognitionRule,
    LegendSettlementConfig,
    LegendSize,
    LegendSourceType,
    LegendSpread,
    Levy,
    Organization,
    OrganizationGiftGrant,
    OrganizationMembership,
    OrganizationMembershipOffer,
    OrganizationObligation,
    OrganizationRank,
    OrganizationRelation,
    OrganizationReputation,
    OrganizationReputationEvent,
    OrganizationReputationReasonLine,
    OrganizationType,
    OrgAppeal,
    OrgAppealSignon,
    PhilosophicalArchetype,
    PropagandaCampaignTier,
    RankingBandLabel,
    RankingDisplay,
    RenownMagnitudeAward,
    Society,
    SocietyReputation,
    SpreadingConfig,
    StanceArchetype,
    StandingDeclaration,
    Turf,
    Vacancy,
)


class OrganizationInline(admin.TabularInline):
    """Inline for displaying organizations within a society.

    Ticking Delete on a row other rows protect is still refused, as Django does;
    the refusal now ends in a link to that organization's own delete view, where
    the review lives (#4064). It opens in a new tab so the society's unsaved
    edits stay on this page.
    """

    model = Organization
    extra = 0
    fields = ["name", "org_type", "description"]
    show_change_link = True

    def get_formset(self, request, obj=None, **kwargs):
        formset = super().get_formset(request, obj, **kwargs)
        base_form = formset.form

        class ReviewLinkedForm(base_form):  # type: ignore[valid-type,misc]
            def hand_clean_DELETE(self):  # noqa: N802 - Django's own hook name
                try:
                    super().hand_clean_DELETE()
                except ValidationError as exc:
                    url = reverse("admin:arxii_organization_delete", args=(self.instance.pk,))
                    raise ValidationError(
                        format_html(
                            '{} <a href="{}" target="_blank" rel="noopener">Review and delete'
                            " (opens in a new tab)</a>",
                            " ".join(exc.messages),
                            url,
                        ),
                        code="deleting_protected",
                    ) from exc

        formset.form = ReviewLinkedForm
        return formset


class OrganizationRankInline(admin.TabularInline):
    """Inline for editing the organization's rank ladder."""

    model = OrganizationRank
    formset = OneRowPerFormSet
    extra = 0
    fields = ["name", "tier", "can_invite", "can_kick", "can_manage_ranks"]


class OrganizationFacetInline(admin.TabularInline):
    """The house's charter answers, a Quiddity among them (#5064): the staff fallback
    to the Almanach house page's picker. ``definition`` is the question, ``option`` the
    answer; the admin does not re-derive the patron from a patron question's pick,
    the house page and a house claim do."""

    model = OrganizationFacet
    formset = OneRowPerFormSet
    extra = 0
    fields = ["definition", "option"]
    verbose_name_plural = "Facets"


class OrganizationMembershipInline(admin.TabularInline):
    """Inline for displaying memberships within an organization."""

    model = OrganizationMembership
    extra = 0
    fields = ["persona", "rank", "favor", "favor_note", "joined_date", "left_at", "exiled_at"]
    readonly_fields = ["joined_date", "left_at", "exiled_at"]
    raw_id_fields = ["persona"]


class OrganizationGiftGrantInline(admin.TabularInline):
    """Inline for displaying gift grants within an organization."""

    model = OrganizationGiftGrant
    formset = OneRowPerFormSet
    extra = 0
    fields = ["gift", "anchor_cap", "project"]
    readonly_fields = ["project"]
    raw_id_fields = ["gift", "project"]


class OrganizationCodexGrantInline(admin.TabularInline):
    """Author what every member of this organization knows (#3788).

    Being in an organization is the whole gate: a grant added here reaches
    current members on save (``GrantReachOnSaveMixin`` on ``OrganizationAdmin``)
    and every future member on join (``apply_organization_codex_grants``).
    """

    model = OrganizationCodexGrant
    formset = OneRowPerFormSet
    extra = 0
    fields = ["entry"]
    autocomplete_fields = ["entry"]
    verbose_name_plural = "Codex grants: what every member knows"


class LegendSpreadInline(admin.TabularInline):
    """Inline for displaying spreads within a legend entry."""

    model = LegendSpread
    extra = 0
    fields = [
        "spreader_persona",
        "value_added",
        "method",
        "skill",
        "audience_factor",
        "created_at",
    ]
    readonly_fields = ["created_at"]
    raw_id_fields = ["spreader_persona", "skill"]


class LegendDeedStoryInline(admin.TabularInline):
    """Inline for displaying player narratives within a legend entry."""

    model = LegendDeedStory
    formset = OneRowPerFormSet
    extra = 0
    fields = ["author", "text", "created_at", "updated_at"]
    readonly_fields = ["created_at", "updated_at"]
    raw_id_fields = ["author"]


class LegendHonorInline(admin.TabularInline):
    """Inline for displaying paid honors within a legend entry (#3466)."""

    model = LegendHonor
    formset = OneRowPerFormSet
    extra = 0
    fields = ["honorer", "value_added", "hares_spent", "established_deed", "created_at"]
    readonly_fields = ["created_at"]
    raw_id_fields = ["honorer", "journal_entry", "deed_story"]


# =============================================================================
# Society Admin
# =============================================================================


@admin.register(Society)
class SocietyAdmin(admin.ModelAdmin):
    """Admin interface for Society management.

    Displays all six principle fields and allows management of organizations.
    """

    list_display = [
        "name",
        "realm",
        "mercy",
        "method",
        "status",
        "change",
        "allegiance",
        "power",
        "current_fashion_style",
        "organization_count",
    ]
    list_filter = ["realm"]
    search_fields = ["name", "description", "realm__name"]
    ordering = ["realm", "name"]
    autocomplete_fields = ["current_fashion_style"]
    inlines = [OrganizationInline]

    fieldsets = (
        (None, {"fields": ("name", "realm", "description")}),
        (
            "Principles",
            {
                "fields": (
                    ("mercy", "method"),
                    ("status", "change"),
                    ("allegiance", "power"),
                ),
                "description": (
                    "Values range from -5 to +5. Negative values represent one end of "
                    "the spectrum (e.g., Ruthlessness, Cunning), positive values the "
                    "other (e.g., Compassion, Honor)."
                ),
            },
        ),
        (
            "Fashion",
            {
                "fields": ("current_fashion_style",),
                "description": "The active FashionStyle driving outfit bonuses for this society.",
            },
        ),
    )

    def organization_count(self, obj):
        """Return the number of organizations in this society."""
        return obj.organizations.count()

    organization_count.short_description = "Organizations"


# =============================================================================
# Organization Admins
# =============================================================================


@admin.register(OrganizationType)
class OrganizationTypeAdmin(admin.ModelAdmin):
    """Admin interface for OrganizationType management.

    Manages the default rank titles for different organization categories.
    """

    list_display = [
        "name",
        "reach",
        "rank_1_title",
        "rank_2_title",
        "rank_3_title",
        "rank_4_title",
        "rank_5_title",
    ]
    list_filter = ["reach"]
    search_fields = ["name"]
    ordering = ["name"]

    fieldsets = (
        (None, {"fields": ("name", "reach")}),
        (
            "Default Rank Titles",
            {
                "fields": (
                    "rank_1_title",
                    "rank_2_title",
                    "rank_3_title",
                    "rank_4_title",
                    "rank_5_title",
                ),
                "description": "Rank 1 is the highest (leader), Rank 5 is the lowest.",
            },
        ),
    )


class VacancyInline(admin.TabularInline):
    """#3648: the openings a staff family offers at CG."""

    model = Vacancy
    formset = OneRowPerFormSet
    extra = 0
    fields = (
        "name",
        "importance",
        "presumed_importance",
        "cg_point_cost",
        "cost_per_influence",
        "count_remaining",
        "kin_pool",
        "kin_node",
        "rank",
        "is_active",
        "sort_order",
    )
    raw_id_fields = ("kin_pool", "kin_node", "rank")


class OrganizationRelationInline(admin.TabularInline):
    """Organizations this one reacts to: a rival or ally follows a share of their change (#4473)."""

    model = OrganizationRelation
    fk_name = "organization"
    formset = OneRowPerFormSet
    extra = 0
    verbose_name_plural = "Reacts to changes with"
    template = "admin/societies/organization_relation_inline.html"
    fields = ("toward", "kind", "share_percent")
    autocomplete_fields = ("toward",)

    def get_formset(self, request: HttpRequest, obj: object = None, **kwargs):
        """The demo's column names: the other organization, and the share in percent."""
        kwargs["labels"] = {"toward": "Other organization", "share_percent": "Share (%)"}
        return super().get_formset(request, obj, **kwargs)


class ReactingOrganizationInline(admin.TabularInline):
    """Organizations that react to this one, read only; edit them on their own page (#4473)."""

    model = OrganizationRelation
    fk_name = "toward"
    formset = OneRowPerFormSet
    extra = 0
    can_delete = False
    template = "admin/societies/reacting_organization_inline.html"
    fields = ("organization", "kind", "share")
    readonly_fields = fields

    @admin.display(description="Share (%)")
    def share(self, obj: OrganizationRelation) -> int:
        return obj.share_percent

    def get_formset(self, request: HttpRequest, obj: object = None, **kwargs):
        """The heading names the organization, as the demo's does."""
        name = obj.name if obj is not None else "this organization"
        self.verbose_name_plural = f"Organizations that react to {name} (read only)"
        return super().get_formset(request, obj, **kwargs)

    def has_add_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False


def apply_grants_to_new_memberships(request: HttpRequest, formsets) -> int:
    """A membership row added on the Organization page learns the org's grants (#3788).

    Mirrors ``GrantReachOnSaveMixin`` (which reaches every existing member when a
    new *grant* row is added) from the other direction: this reaches only the
    newly created *membership* row(s), the same way
    ``membership_services.join_organization`` already does for the join service.
    A membership whose persona has no roster-backed character learns nothing -
    ``apply_organization_codex_grants`` skips it itself.
    """
    learned = 0
    rows = 0
    for formset in formsets:
        if formset.model is not OrganizationMembership:
            continue
        # save_new_objects (called inside super().save_related(), before this
        # helper runs) always sets this on a BaseModelFormSet - same guarantee
        # GrantReachOnSaveMixin relies on (world/codex/admin.py).
        for membership in formset.new_objects:
            learned += apply_organization_codex_grants(membership)
            rows += 1
    if rows:
        messages.info(
            request,
            f"{rows} new membership(s) learned {learned} entries from the organization.",
        )
    return learned


@admin.register(Organization)
class OrganizationAdmin(ReviewedDeleteMixin, GrantReachOnSaveMixin, admin.ModelAdmin):
    """Admin interface for Organization management.

    Shows organization details, principle overrides, and membership management.
    Deleting an organization other rows protect opens the reviewed delete (#4064):
    a superuser decides, row by row, whether a blocking row is detached or removed.
    """

    list_display = [
        "name",
        "society",
        "tradition",
        "org_type",
        "is_covert",
        "admits_player_characters",
        "family",
        "member_count",
    ]
    list_filter = [
        "society__realm",
        "society",
        "org_type",
        "is_covert",
        "admits_player_characters",
        "house_state",
    ]
    search_fields = ["name", "description", "society__name", "family__name"]
    ordering = ["society", "name"]
    raw_id_fields = ["tradition"]
    autocomplete_fields = ["family", "parent_org", "default_succession_law", "patron"]
    inlines = [
        OrganizationRankInline,
        OrganizationMembershipInline,
        OrganizationFacetInline,
        OrganizationCodexGrantInline,
        OrganizationGiftGrantInline,
        VacancyInline,
        OrganizationRelationInline,
        ReactingOrganizationInline,
    ]

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "name",
                    "society",
                    "org_type",
                    "is_covert",
                    "admits_player_characters",
                    "tradition",
                    "description",
                )
            },
        ),
        (
            "House",
            {
                "fields": (
                    "family",
                    "parent_org",
                    "house_state",
                    "published_at",
                    "default_succession_law",
                    "patron",
                    "words",
                    "colors",
                    "sigil_description",
                ),
                "description": (
                    "The kinship family this organization is rooted in and what the "
                    "Almanach shows for it (#4570). A guild, gang or lodge leaves the "
                    "family blank."
                ),
            },
        ),
        (
            "Principle Overrides",
            {
                "fields": (
                    ("mercy_override", "method_override"),
                    ("status_override", "change_override"),
                    ("allegiance_override", "power_override"),
                ),
                "description": (
                    "Leave blank to inherit from the society. Values range from -5 to +5. "
                    "A deed that names this organization reads the effective values."
                ),
                "classes": ["collapse"],
            },
        ),
        (
            "Rank Title Overrides",
            {
                "fields": (
                    "rank_1_title_override",
                    "rank_2_title_override",
                    "rank_3_title_override",
                    "rank_4_title_override",
                    "rank_5_title_override",
                ),
                "description": "Leave blank to use the organization type's defaults.",
                "classes": ["collapse"],
            },
        ),
    )

    def get_form(self, request: HttpRequest, obj=None, **kwargs):
        """Under each override: the society's value and the effective one a deed reads."""
        form = super().get_form(request, obj, **kwargs)
        if obj is not None:
            for name in PRINCIPLE_FIELD_NAMES:
                society = (
                    f"{obj.society.name} value: {getattr(obj.society, name)}. "
                    if obj.society_id
                    else "No society. "
                )
                form.base_fields[f"{name}_override"].help_text = (
                    f"Blank = use the society's value. {society}"
                    f"Effective: {obj.get_effective_principle(name)}."
                )
        return form

    def member_count(self, obj):
        """Return the number of members in this organization."""
        return obj.memberships.count()

    member_count.short_description = "Members"

    def save_model(self, request: HttpRequest, obj: Organization, form, change: bool) -> None:
        """A staff-made organization gets its ORG channel (#3299). Run on every save, not
        only on add: provisioning is idempotent and skips covert orgs, so an org staff
        un-cover later gets its channel too."""
        super().save_model(request, obj, form, change)
        provision_org_channel(obj)

    def save_related(self, request: HttpRequest, form, formsets, change: bool) -> None:
        """A new grant row reaches current members; a new membership learns the
        organization's grants (#3775, #3788)."""
        super().save_related(request, form, formsets, change)
        apply_grants_to_new_memberships(request, formsets)

    def delete_blocking_row(self, request: HttpRequest, obj) -> None:
        """A fealty edge ends through ``release_fealty`` so its tithe goes with it."""
        from world.societies.houses.services import release_fealty  # noqa: PLC0415

        if isinstance(obj, FealtyEdge):
            release_fealty(obj)
            return
        super().delete_blocking_row(request, obj)


@admin.register(Vacancy)
class VacancyAdmin(admin.ModelAdmin):
    """#3648: openings on staff families, with the two importance axes and price."""

    list_display = (
        "name",
        "organization",
        "basis",
        "importance",
        "presumed_importance",
        "cg_point_cost",
        "cost_per_influence",
        "count_remaining",
        "is_active",
    )
    list_filter = ("is_active", "organization__family__kind")
    search_fields = ("name", "description", "organization__name")
    filter_horizontal = ("allowed_upbringings",)
    raw_id_fields = ("organization", "kin_pool", "kin_node", "rank")
    fieldsets = (
        (None, {"fields": ("organization", "name", "description", "is_active", "sort_order")}),
        ("Standing", {"fields": ("importance", "presumed_importance")}),
        (
            "Price and gate",
            {
                "fields": (
                    "cg_point_cost",
                    "cost_per_influence",
                    "count_remaining",
                    "allowed_upbringings",
                )
            },
        ),
        ("What the holder becomes", {"fields": ("rank", "kin_pool", "kin_node")}),
        CREDIT_FIELDSET,
    )


@admin.register(OrganizationMembership)
class OrganizationMembershipAdmin(admin.ModelAdmin):
    """Admin interface for OrganizationMembership management."""

    list_display = [
        "persona",
        "organization",
        "rank",
        "get_title",
        "favor",
        "joined_date",
        "left_at",
        "exiled_at",
    ]
    list_filter = ["organization__society", "organization", "rank", "favor"]
    search_fields = ["persona__name", "organization__name"]
    ordering = ["organization", "rank__tier", "persona__name"]
    readonly_fields = ["joined_date", "get_title", "left_at", "exiled_at"]
    raw_id_fields = ["persona"]

    def get_title(self, obj):
        """Return the effective title for this membership."""
        return obj.get_title()

    get_title.short_description = "Title"

    def save_model(
        self, request: HttpRequest, obj: OrganizationMembership, form, change: bool
    ) -> None:
        """A membership created in admin learns the organization's grants (#3788),
        the same way ``membership_services.join_organization`` already does."""
        super().save_model(request, obj, form, change)
        if not change:
            learned = apply_organization_codex_grants(obj)
            messages.info(request, f"Applied the organization's codex grants: {learned} learned.")


@admin.register(DistinctionPrestigeGrant)
class DistinctionPrestigeGrantAdmin(admin.ModelAdmin):
    """A card's starting prestige (#4852, slice 6 of #4813); the paste's ``+150 prestige``
    token makes one too."""

    list_display = ("distinction", "amount")
    search_fields = ("distinction__name",)
    raw_id_fields = ("distinction",)


@admin.register(DistinctionOrganizationGrant)
class DistinctionOrganizationGrantAdmin(admin.ModelAdmin):
    """The membership a card opens (#4852); a blank organization means the player picks
    one of the realm's admitting organizations at Final Touches."""

    list_display = ("distinction", "organization", "rank")
    search_fields = ("distinction__name", "organization__name")
    raw_id_fields = ("distinction", "rank")
    autocomplete_fields = ("organization",)


@admin.register(DistinctionOrganizationTie)
class DistinctionOrganizationTieAdmin(admin.ModelAdmin):
    """The tie a card opens (#4856): a membership or renown with one of the realm's admitting
    organizations of the given kind, the player's pick at Final Touches."""

    list_display = ("distinction", "org_type")
    list_filter = ("org_type",)
    search_fields = ("distinction__name",)
    raw_id_fields = ("distinction",)


@admin.register(OrganizationObligation)
class OrganizationObligationAdmin(admin.ModelAdmin):
    """Admin interface for OrganizationObligation management (#2428 Golden Hares).

    ``state``/``settled_at``/``settled_by_token`` are read-only here:
    ``world.societies.obligation_services.settle_obligation`` is the only writer —
    it redeems a real Golden Hare (``currency.redeem_favor_token``) as part of the
    same transaction that flips these fields, so hand-editing them in admin would
    mark a debt settled with no Hare ever changing hands. In play this row is
    settled at the Academy Registrar's SETTLE_OBLIGATION offer
    (``world.npc_services.effects.run_settle_obligation_offer``); from staff
    tooling, mint the debtor a Hare (GM Award action, ``award_type="favor_token"``)
    and have them settle it through that same flow, or call ``settle_obligation``
    directly.
    """

    list_display = [
        "debtor",
        "creditor",
        "origin",
        "state",
        "created_at",
        "settled_at",
    ]
    list_filter = ["origin", "state", "creditor"]
    search_fields = ["debtor__character__db_key", "creditor__name"]
    readonly_fields = ["created_at", "state", "settled_at", "settled_by_token"]
    raw_id_fields = ["debtor"]


@admin.register(OrganizationRank)
class OrganizationRankAdmin(admin.ModelAdmin):
    """Admin interface for OrganizationRank management."""

    list_display = [
        "organization",
        "name",
        "tier",
        "can_invite",
        "can_kick",
        "can_manage_ranks",
        "can_lead_rituals",
        "can_declare_standing",
        "can_resolve_appeals",
    ]
    list_filter = [
        "organization",
        "can_invite",
        "can_kick",
        "can_manage_ranks",
        "can_lead_rituals",
        "can_declare_standing",
        "can_resolve_appeals",
    ]
    ordering = ["organization", "tier"]


@admin.register(OrganizationMembershipOffer)
class OrganizationMembershipOfferAdmin(admin.ModelAdmin):
    """Admin interface for OrganizationMembershipOffer management."""

    list_display = ["organization", "kind", "status", "from_persona", "to_persona", "created_at"]
    list_filter = ["kind", "status", "organization"]
    readonly_fields = ["created_at", "resolved_at"]
    raw_id_fields = ["organization", "from_persona", "to_persona"]


class OrgAppealSignonInline(admin.TabularInline):
    """Inline for viewing an appeal's signons."""

    model = OrgAppealSignon
    formset = OneRowPerFormSet
    extra = 0
    fields = ["member_persona", "note", "created_at"]
    readonly_fields = ["created_at"]
    raw_id_fields = ["member_persona"]


@admin.register(OrgAppeal)
class OrgAppealAdmin(admin.ModelAdmin):
    """Admin interface for OrgAppeal management (#3293)."""

    list_display = [
        "organization",
        "title",
        "petitioner_persona",
        "state",
        "resolved_by_persona",
        "created_at",
    ]
    list_filter = ["state", "organization"]
    readonly_fields = ["created_at", "resolved_at", "updated_at"]
    raw_id_fields = ["organization", "petitioner_persona", "resolved_by_persona"]
    inlines = [OrgAppealSignonInline]


# =============================================================================
# Reputation Admins
# =============================================================================


@admin.register(SocietyReputation)
class SocietyReputationAdmin(admin.ModelAdmin):
    """Admin interface for SocietyReputation management.

    Useful for debugging and administrative adjustments to reputation.
    """

    list_display = ["persona", "society", "value", "get_tier_display"]
    list_filter = ["society__realm", "society"]
    search_fields = ["persona__name", "society__name"]
    ordering = ["society", "-value"]
    raw_id_fields = ["persona"]

    def get_tier_display(self, obj):
        """Return the reputation tier display name."""
        return obj.get_tier().display_name

    get_tier_display.short_description = "Tier"


class OrganizationReputationEventInline(admin.TabularInline):
    """Read-only change history of one reputation, newest first (#4448)."""

    model = OrganizationReputationEvent
    verbose_name_plural = "Changes (read only, newest first)"
    extra = 0
    can_delete = False
    fields = ["created_at", "cause", "change", "tier", "cites"]
    readonly_fields = fields
    ordering = ["-created_at", "-pk"]

    def has_add_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False

    def has_change_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False

    @admin.display(description="Amount")
    def change(self, obj: OrganizationReputationEvent) -> str:
        return f"{obj.amount:+d}"

    @admin.display(description="Tier")
    def tier(self, obj: OrganizationReputationEvent) -> str:
        return (
            f"{obj.get_tier_before_display()} to {obj.get_tier_after_display()} "
            f"({obj.value_before} to {obj.value_after})"
        )

    @admin.display(description="Cites")
    def cites(self, obj: OrganizationReputationEvent) -> str:
        return ", ".join(obj.cited()) or "(none)"


@admin.register(OrganizationReputation)
class OrganizationReputationAdmin(admin.ModelAdmin):
    """Admin interface for OrganizationReputation management.

    A staff edit of ``value`` goes through ``bump_organization_reputation`` as a staff
    adjustment, so no admin edit skips the change record (#4448). The history of every
    recorded change is the read-only inline below.
    """

    list_display = ["persona", "organization", "value", "get_tier_display"]
    list_filter = ["organization__society__realm", "organization__society", "organization"]
    search_fields = ["persona__name", "organization__name"]
    ordering = ["organization", "-value"]
    raw_id_fields = ["persona"]
    inlines = [OrganizationReputationEventInline]

    def get_readonly_fields(self, request, obj=None):  # noqa: ARG002
        """A saved row's persona and organization are fixed: the writer moves that pair."""
        return ["persona", "organization"] if obj is not None else []

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        form.base_fields["value"].help_text = (
            "Staff only; players see the tier. Saving a new value records a staff "
            "adjustment in the changes below."
        )
        return form

    def get_tier_display(self, obj):
        """Return the reputation tier display name."""
        return obj.get_tier().display_name

    get_tier_display.short_description = "Tier"

    def save_model(self, request, obj, form, change):
        """Route a changed value through the one writer as a staff adjustment."""
        from world.societies.constants import OrganizationReputationCause  # noqa: PLC0415
        from world.societies.renown import bump_organization_reputation  # noqa: PLC0415

        new_value = obj.value
        old_value = form.initial.get("value", 0) if change else 0
        # The form has already written the new value onto the shared instance; put the
        # old one back so the writer's delta, clamp and record are the only change.
        obj.value = old_value
        if not change:
            super().save_model(request, obj, form, change)
        bump_organization_reputation(
            obj.persona,
            obj.organization,
            new_value - old_value,
            cause=OrganizationReputationCause.STAFF_ADJUSTMENT,
            scale_gain=False,
        )


@admin.register(OrganizationReputationReasonLine)
class OrganizationReputationReasonLineAdmin(admin.ModelAdmin):
    """The reason line a player reads for each cause of reputation change (#4448)."""

    list_display = ["cause", "text"]
    ordering = ["cause"]


@admin.register(StandingDeclaration)
class StandingDeclarationAdmin(admin.ModelAdmin):
    """Admin interface for StandingDeclaration — the leader favor/disfavor audit log.

    ``delta_applied`` is deliberately visible here even though the player-facing
    API omits it (#3290) — staff dispute resolution needs the exact magnitude.
    """

    list_display = [
        "organization",
        "target_persona",
        "declared_by_persona",
        "direction",
        "delta_applied",
        "game_week",
        "created_at",
    ]
    list_filter = ["organization", "direction"]
    search_fields = ["target_persona__name", "declared_by_persona__name", "citation"]
    ordering = ["-created_at"]
    raw_id_fields = ["organization", "target_persona", "declared_by_persona", "game_week"]
    readonly_fields = ["created_at"]


# =============================================================================
# Legend Admins
# =============================================================================


@admin.register(LegendEntry)
class LegendEntryAdmin(admin.ModelAdmin):
    """Admin interface for LegendEntry management.

    Manages legendary deeds and their spread instances.
    """

    autocomplete_fields = ["linked_items"]

    list_display = [
        "title",
        "persona",
        "base_value",
        "get_total_value",
        "source_type",
        "is_active",
        "spread_count",
        "created_at",
    ]
    list_filter = [
        "is_active",
        "source_type",
        "societies_aware",
        "persona__character_sheet__character",
    ]
    search_fields = ["title", "description", "persona__name"]
    ordering = ["-created_at"]
    readonly_fields = ["created_at", "updated_at", "get_total_value"]
    raw_id_fields = ["persona", "event", "scene", "story"]
    filter_horizontal = ["societies_aware"]
    inlines = [LegendSpreadInline, LegendDeedStoryInline, LegendHonorInline]

    fieldsets = (
        (
            None,
            {
                "fields": (
                    "persona",
                    "title",
                    "base_value",
                    "original_base_value",
                    "get_total_value",
                    "source_type",
                    "is_active",
                    "spread_multiplier",
                ),
            },
        ),
        (
            "Links",
            {
                "fields": ("event", "scene", "story"),
                "classes": ["collapse"],
            },
        ),
        (
            "Description",
            {"fields": ("description", "source_note", "location_note")},
        ),
        (
            "Awareness",
            {
                "fields": ("societies_aware",),
                "description": "Which societies know about this deed.",
            },
        ),
        (
            "Timestamps",
            {"fields": ("created_at", "updated_at"), "classes": ["collapse"]},
        ),
    )

    def get_total_value(self, obj: LegendEntry) -> int:
        """Return the total legend value including spreads."""
        return obj.get_total_value()

    get_total_value.short_description = "Total Value"

    def save_model(self, request, obj, form, change):
        """A deed staff create is minted at the value they type, so honors have a cap (#4599)."""
        if not change and obj.original_base_value == 0:
            obj.original_base_value = obj.base_value
        super().save_model(request, obj, form, change)

    def spread_count(self, obj: LegendEntry) -> int:
        """Return the number of times this legend has been spread."""
        return obj.spreads.count()

    spread_count.short_description = "Spreads"


@admin.register(LegendSpread)
class LegendSpreadAdmin(admin.ModelAdmin):
    """Admin interface for LegendSpread management."""

    list_display = [
        "legend_entry",
        "spreader_persona",
        "value_added",
        "method",
        "created_at",
    ]
    list_filter = ["societies_reached", "legend_entry__persona__character_sheet__character"]
    search_fields = [
        "legend_entry__title",
        "spreader_persona__name",
        "description",
        "method",
    ]
    ordering = ["-created_at"]
    readonly_fields = ["created_at"]
    raw_id_fields = ["legend_entry", "spreader_persona", "skill", "scene"]
    filter_horizontal = ["societies_reached"]

    fieldsets = (
        (
            None,
            {"fields": ("legend_entry", "spreader_persona", "value_added")},
        ),
        (
            "Details",
            {"fields": ("description", "method")},
        ),
        (
            "Reach",
            {
                "fields": ("societies_reached",),
                "description": "Which societies heard this version of the tale.",
            },
        ),
        (
            "Timestamps",
            {"fields": ("created_at",), "classes": ["collapse"]},
        ),
    )


@admin.register(LegendSourceType)
class LegendSourceTypeAdmin(admin.ModelAdmin):
    """Admin interface for legend source type management."""

    list_display = ["name", "display_order", "is_active"]
    list_filter = ["is_active"]
    search_fields = ["name"]
    ordering = ["display_order", "name"]


@admin.register(LegendRecognitionRule)
class LegendRecognitionRuleAdmin(admin.ModelAdmin):
    """Staff-authored causal recognition policy rows (#3914)."""

    list_display = ("key", "source_kind", "minimum_success_level", "is_active")
    list_filter = ("source_kind", "is_active")
    search_fields = ("key", "label", "description")


@admin.register(LegendRecognitionEvidence)
class LegendRecognitionEvidenceAdmin(admin.ModelAdmin):
    """Read-only audit ledger for successful causal evidence."""

    list_display = ("activation", "actor_sheet", "rule", "source_kind", "source_id")
    list_filter = ("source_kind", "rule")
    raw_id_fields = ("activation", "actor_sheet", "protected_sheet")
    readonly_fields = ("created_at",)


@admin.register(LegendEntryRecognition)
class LegendEntryRecognitionAdmin(admin.ModelAdmin):
    """Read-only zero-value labels attached to settled deeds."""

    list_display = ("entry", "key", "label", "created_at")
    search_fields = ("key", "label", "description")
    raw_id_fields = ("entry", "evidence")
    readonly_fields = ("created_at",)


@admin.register(LegendEvent)
class LegendEventAdmin(admin.ModelAdmin):
    """Admin interface for legend event management."""

    list_display = ["title", "source_type", "base_value", "deed_count", "created_at"]
    list_filter = ["source_type"]
    search_fields = ["title", "description"]
    ordering = ["-created_at"]
    readonly_fields = ["created_at"]
    raw_id_fields = ["scene", "story", "created_by"]

    def deed_count(self, obj: LegendEvent) -> int:
        """Return the number of deeds linked to this event."""
        return obj.deeds.count()

    deed_count.short_description = "Deeds"


@admin.register(LegendLevelCalibration)
class LegendLevelCalibrationAdmin(admin.ModelAdmin):
    """Admin interface for the Rite of Honors per-level dials (#3466)."""

    list_display = [
        "level",
        "honor_hares_required",
        "honor_value_added",
        "deed_title_threshold",
    ]
    list_editable = [
        "honor_hares_required",
        "honor_value_added",
        "deed_title_threshold",
    ]
    ordering = ["level"]


@admin.register(LegendHonor)
class LegendHonorAdmin(admin.ModelAdmin):
    """Admin interface for the Rite of Honors paid-testimony ledger (#3466)."""

    list_display = ["deed", "honorer", "value_added", "hares_spent", "created_at"]
    list_filter = ["established_deed"]
    search_fields = ["deed__title", "honorer__name"]
    ordering = ["-created_at"]
    readonly_fields = ["created_at"]
    raw_id_fields = ["deed", "honorer", "journal_entry", "deed_story"]


@admin.register(SpreadingConfig)
class SpreadingConfigAdmin(admin.ModelAdmin):
    """Admin interface for spreading configuration (single-row)."""

    list_display = ["default_spread_multiplier", "base_audience_factor"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding if config already exists."""
        return not SpreadingConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(AssociationConfig)
class AssociationConfigAdmin(admin.ModelAdmin):
    """When the world sees a persona as tied to an organization (single row, #4361)."""

    list_display = ["__str__", "former_member_years", "work_missions", "work_days"]

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding if the settings row already exists."""
        return not AssociationConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the settings row."""
        return False


@admin.register(CovenantLegendCredit)
class CovenantLegendCreditAdmin(admin.ModelAdmin):
    """Admin interface for CovenantLegendCredit management."""

    list_display = ("entry", "covenant", "created_at")
    list_select_related = ("entry", "covenant")


@admin.register(RankingBandLabel)
class RankingBandLabelAdmin(admin.ModelAdmin):
    """#761 — qualitative band labels (per-society; null = global default set)."""

    list_display = ("__str__", "society", "rank_min", "rank_max", "is_active")
    list_filter = ("is_active", "society")
    search_fields = ("label",)


@admin.register(RankingDisplay)
class RankingDisplayAdmin(admin.ModelAdmin):
    """#3831 - diegetic leaderboard props staff attach to a herald/plaque object."""

    list_display = ("display_object", "ranking_type", "scope_society", "top_n")
    list_filter = ("ranking_type",)
    list_select_related = ("scope_society",)
    autocomplete_fields = ("scope_society",)
    raw_id_fields = ("display_object",)


@admin.register(RenownMagnitudeAward)
class RenownMagnitudeAwardAdmin(admin.ModelAdmin):
    """#3831 - fame + prestige staff prices per RenownMagnitude tier."""

    list_display = ("magnitude", "fame_award", "prestige_award", "named_award")
    list_filter = ("magnitude",)

    @admin.display(description="Named organization award")
    def named_award(self, obj: RenownMagnitudeAward) -> int:
        """What a mission reaction of this magnitude pays: the authored value, else the default."""
        from world.societies.named_organizations import named_organization_base  # noqa: PLC0415

        return named_organization_base(obj.magnitude)


@admin.register(LegendSize)
class LegendSizeAdmin(admin.ModelAdmin):
    """#4599 - the one table of Legend sizes: scope, severity, stage, fight, foe, outcome.

    A row overrides the placeholder default for its key; a key with no row prices at the
    default (``LEGEND_SIZE_DEFAULTS``). The percent is of the unit it sizes.
    """

    list_display = ("key", "percent", "default_percent")
    ordering = ("key",)

    @admin.display(description="Placeholder default")
    def default_percent(self, obj: LegendSize) -> int:
        """What the key pays with no row of its own."""
        return LEGEND_SIZE_DEFAULTS[obj.key]


@admin.register(LegendSettlementConfig)
class LegendSettlementConfigAdmin(admin.ModelAdmin):
    """#3831 - the singleton Legend-settlement tuning dials (standout)."""

    list_display = ("standout_fraction_tenths", "standout_min_success_level")

    def has_add_permission(self, request: object) -> bool:  # noqa: ARG002
        """Prevent adding a second row; this is a pk=1 singleton."""
        return not LegendSettlementConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: object,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the config."""
        return False


@admin.register(PhilosophicalArchetype)
class PhilosophicalArchetypeAdmin(admin.ModelAdmin):
    """#3831 - the six-axis principle vectors tagging renown events."""

    list_display = (
        "name",
        "mercy_delta",
        "method_delta",
        "status_delta",
        "change_delta",
        "allegiance_delta",
        "power_delta",
    )
    search_fields = ("name", "description")


@admin.register(StanceArchetype)
class StanceArchetypeAdmin(admin.ModelAdmin):
    """#3831 - public philosophical stances a character may proclaim (#2842)."""

    list_display = (
        "name",
        "mercy_delta",
        "method_delta",
        "status_delta",
        "change_delta",
        "allegiance_delta",
        "power_delta",
    )
    search_fields = ("name", "description")


@admin.register(PropagandaCampaignTier)
class PropagandaCampaignTierAdmin(admin.ModelAdmin):
    """#3831 - authored propaganda-campaign scale (coin cost + renown levers, #1621)."""

    list_display = ("name", "threshold_coppers", "magnitude", "risk", "display_order", "is_active")
    list_filter = ("magnitude", "risk", "is_active")
    search_fields = ("name",)
    filter_horizontal = ("archetypes",)


@admin.register(GangTurfDetails)
class GangTurfDetailsAdmin(admin.ModelAdmin):
    """#1891 — per-(GANG_TURF Project) payload."""

    list_display = ("project", "organization", "target_area")
    list_select_related = ("organization", "target_area")
    search_fields = ("organization__name",)


@admin.register(GangTurfTierThreshold)
class GangTurfTierThresholdAdmin(admin.ModelAdmin):
    """#1891 — progress band → CheckOutcome tier mapping per project."""

    list_display = ("details", "outcome_tier", "min_progress")
    list_select_related = ("details", "outcome_tier")
    ordering = ("details", "-min_progress")


@admin.register(GangTurfReputationAward)
class GangTurfReputationAwardAdmin(admin.ModelAdmin):
    """#1891 — global tier → reputation delta table (staff-tunable)."""

    list_display = ("outcome_tier", "reputation_delta")
    list_select_related = ("outcome_tier",)
    ordering = ("outcome_tier__success_level",)


# ---------------------------------------------------------------------------
# Houses (#1884 Phase D) — the staff review queue for CG house claims
# ---------------------------------------------------------------------------

from world.societies.houses.models import (  # noqa: E402
    CharteredFief,
    Domain,
    DomainCrisisType,
    DomainCrisisTypeOption,
    DomainGarrisonPost,
    DomainHolding,
    DomainTerrainCount,
    DominionConfig,
    EdictKind,
    FealtyEdge,
    HoldingKind,
    HouseCharterOption,
    HouseCharterQuestion,
    HouseClaim,
    HouseClaimFacet,
    HouseClaimKin,
    HouseClaimLand,
    HouseClaimObservance,
    HouseFeature,
    HouseRecognitionRule,
    HouseTemplate,
    NobiliaryParticle,
    OrganizationObservance,
    PactKind,
    PrestigeRankBand,
    RegionalEvent,
    RegionalEventKind,
    StatureBand,
    SuccessionLaw,
    TerrainCalibration,
    Title,
    TitleClaim,
)


@admin.register(SuccessionLaw)
class SuccessionLawAdmin(admin.ModelAdmin):
    """#2875 - the house charter's succession vocabulary (a `HouseTemplate` FK)."""

    list_display = ("name", "derivation", "ordering_rule", "gender_tiebreak", "require_wedlock")
    list_filter = ("derivation", "ordering_rule", "gender_tiebreak", "require_wedlock")
    search_fields = ("name", "description")


class CharteredFiefInline(admin.TabularInline):
    """What a title's charter holds (#4983)."""

    model = CharteredFief
    fk_name = "title"
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ("fief",)


class TitleClaimInline(admin.TabularInline):
    """Who claims a title (#4983)."""

    model = TitleClaim
    formset = OneRowPerFormSet
    extra = 0
    autocomplete_fields = ("claimant", "house")


@admin.register(Title)
class TitleAdmin(admin.ModelAdmin):
    """#3831 - landed/dynastic titles staff mint and assign holders to."""

    list_display = ("name", "tier", "realm", "station", "house", "holder", "is_claimable")
    list_filter = ("tier", "realm", "station", "is_claimable")
    search_fields = ("name",)
    list_select_related = ("realm", "house", "holder")
    autocomplete_fields = ("house", "holder", "pledged_liege")
    inlines = (CharteredFiefInline, TitleClaimInline)


@admin.register(EdictKind)
class EdictKindAdmin(admin.ModelAdmin):
    """#3831 - authored standing-policy catalog for domains (#2842)."""

    list_display = (
        "name",
        "stance",
        "income_gross_pct",
        "weekly_unrest_delta",
        "weekly_upkeep_coppers",
    )
    list_filter = ("stance",)
    search_fields = ("name", "description")
    list_select_related = ("stance",)
    autocomplete_fields = ("stance",)


class DomainCrisisTypeOptionInline(admin.TabularInline):
    """#3831 - the resolution options belonging to a crisis type."""

    model = DomainCrisisTypeOption
    formset = OneRowPerFormSet
    extra = 0
    fields = ("kind", "cost_coppers", "mission_template", "self_resolve_pct", "worsen_pct")
    autocomplete_fields = ("mission_template",)


@admin.register(DomainCrisisType)
class DomainCrisisTypeAdmin(admin.ModelAdmin):
    """#3831 - authored crisis catalog row; resolution is per-type (#2238)."""

    list_display = ("name", "default_severity", "valence", "audience", "automated", "spawn_weight")
    list_filter = ("default_severity", "valence", "audience", "automated", "ignores_stature")
    search_fields = ("name", "description")
    inlines = (DomainCrisisTypeOptionInline,)


@admin.register(DomainCrisisTypeOption)
class DomainCrisisTypeOptionAdmin(admin.ModelAdmin):
    """#3831 - one resolution option a crisis type offers (#2238)."""

    list_display = ("crisis_type", "kind", "cost_coppers", "self_resolve_pct", "worsen_pct")
    list_filter = ("kind",)
    search_fields = ("crisis_type__name",)
    list_select_related = ("crisis_type",)
    raw_id_fields = ("mission_template",)


@admin.register(StatureBand)
class StatureBandAdmin(admin.ModelAdmin):
    """#3831 - authored qualitative stature tier (#3091)."""

    list_display = ("name", "rank", "min_percentile", "threat_multiplier")
    search_fields = ("name",)


@admin.register(PrestigeRankBand)
class PrestigeRankBandAdmin(admin.ModelAdmin):
    """#3831 - rank-relative prestige benefit tier (#3091)."""

    list_display = ("name", "scope", "min_rank", "max_rank", "negative_only", "prosperity_bonus")
    list_filter = ("scope", "negative_only")
    search_fields = ("name",)


@admin.register(PactKind)
class PactKindAdmin(admin.ModelAdmin):
    """#3831 - authored org-pact vocabulary; terms are levers, never prose (#2999)."""

    list_display = (
        "name",
        "allied_share_pct",
        "income_share_pct",
        "non_aggression",
        "mutual_defense",
    )
    list_filter = ("non_aggression", "mutual_defense")
    search_fields = ("name", "description")


@admin.register(NobiliaryParticle)
class NobiliaryParticleAdmin(admin.ModelAdmin):
    """#3831 - per-realm x family-type x tier-band nobiliary particle (#1884, #3261)."""

    list_display = ("realm", "kind", "tier_floor", "particle", "taken_in_particle")
    list_filter = ("realm", "kind", "tier_floor")
    search_fields = ("particle", "taken_in_particle")
    list_select_related = ("realm", "kind")


@admin.register(HouseRecognitionRule)
class HouseRecognitionRuleAdmin(admin.ModelAdmin):
    """#3831 - a realm's law for recognizing births into houses (#1884)."""

    list_display = ("realm", "kind")
    list_filter = ("realm", "kind")
    list_select_related = ("realm",)


@admin.register(HoldingKind)
class HoldingKindAdmin(admin.ModelAdmin):
    """#2875 - the authorable catalog of domain holdings (a `HouseTemplate` M2M)."""

    list_display = ("name", "stream_kind", "base_gross")
    list_filter = ("stream_kind",)
    search_fields = ("name", "description")


class HouseTemplateAdminForm(forms.ModelForm):
    """One patron question per charter (#4205), checked against the questions this
    save SELECTS: the model's own ``clean()`` reads the M2M from the database, which
    on an admin save still holds the old set."""

    class Meta:
        model = HouseTemplate
        # The ModelAdmin hands this form its real field list; the Meta only lets the
        # form be built standalone (tests), and it must not silently drop a column.
        fields = "__all__"  # noqa: DJ007

    def clean(self):
        cleaned = super().clean()
        definitions = cleaned.get("charter_questions")
        if definitions is not None and sum(1 for d in definitions if d.sets_patron) > 1:
            raise ValidationError(
                {"charter_questions": "Only one question on a charter may set the patron."}
            )
        return cleaned


@admin.register(HouseTemplate)
class HouseTemplateAdmin(admin.ModelAdmin):
    """#1884 Phase D — realm recipes for CG-defined houses."""

    form = HouseTemplateAdminForm
    list_display = ("name", "realm", "kind", "org_type", "liege", "starting_kin_slots")
    list_select_related = ("realm", "liege", "org_type")
    list_filter = ("realm", "kind")
    search_fields = ("name",)
    filter_horizontal = ("holdings", "charter_questions", "features", "served_house_choices")
    autocomplete_fields = ("org_type",)


class HouseCharterOptionInline(admin.TabularInline):
    """#2079 — the catalog rows behind a definition.

    ``codex_entry`` (#2868) binds an option to its lore write-up; ``raw_id``
    rather than autocomplete, matching ``SpeciesAdmin``'s codex field.
    """

    model = HouseCharterOption
    formset = OneRowPerFormSet
    extra = 0
    fields = (
        "name",
        "description",
        "codex_entry",
        "being",
        "is_active",
        "display_order",
    )
    raw_id_fields = ("codex_entry",)
    # What the option IS (#4205): a god or totem.
    autocomplete_fields = ("being",)


@admin.register(HouseCharterQuestion)
class HouseCharterQuestionAdmin(admin.ModelAdmin):
    """#2079 — authored, catalog-only required choices (ADR-0101). ``sets_patron``
    (#4205) marks the one question whose pick names the house's patron; that
    question's choices are the gods of ``patron_tradition`` (#5110), so it has no
    options table."""

    list_display = (
        "name",
        "min_picks",
        "max_picks",
        "sets_patron",
        "patron_tradition",
        "display_order",
    )
    list_filter = ("sets_patron",)
    list_select_related = ("patron_tradition",)
    search_fields = ("name", "prompt")
    inlines = (HouseCharterOptionInline,)

    def get_inline_instances(self, request: HttpRequest, obj: HouseCharterQuestion | None = None):
        """A patron question has no options to author: its choices are the gods."""
        if obj is not None and obj.sets_patron:
            return []
        return super().get_inline_instances(request, obj)


@admin.register(HouseFeature)
class HouseFeatureAdmin(admin.ModelAdmin):
    """#2079 — cultural facts stamped on houses; slug is the code anchor."""

    list_display = ("name", "slug", "display_order")
    search_fields = ("name", "slug", "description")
    prepopulated_fields = {"slug": ("name",)}


class HouseClaimFacetInline(admin.TabularInline):
    """#2079 — the definer's picks, read-only for the review queue."""

    model = HouseClaimFacet
    formset = OneRowPerFormSet
    extra = 0
    readonly_fields = ("definition", "option")
    can_delete = False

    def has_add_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        return False


class HouseClaimKinInline(admin.TabularInline):
    """#3983 Plan B — the definer-written kin tree, read-only for the review queue."""

    model = HouseClaimKin
    extra = 0
    readonly_fields = (
        "name",
        "relation",
        "gender",
        "age",
        "is_deceased",
        "born_into",
        "basis",
        "is_household",
        "sort_order",
    )
    can_delete = False

    def has_add_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        return False


class HouseClaimLandInline(admin.TabularInline):
    """#3983 Plan B — the definer's per-rung land writing, read-only for the review queue."""

    model = HouseClaimLand
    formset = OneRowPerFormSet
    extra = 0
    readonly_fields = ("title", "land_name", "description", "hall_name", "land_shapes")
    can_delete = False

    def has_add_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        return False


class HouseClaimObservanceInline(admin.TabularInline):
    """#4206 — the definer's days of remembrance, read-only for the review queue."""

    model = HouseClaimObservance
    extra = 0
    readonly_fields = ("name", "ic_month", "ic_day", "lore", "sort_order")
    can_delete = False

    def has_add_permission(self, request: object, obj: object = None) -> bool:  # noqa: ARG002
        return False


@admin.register(OrganizationObservance)
class OrganizationObservanceAdmin(admin.ModelAdmin):
    """#4206 — a house's days of remembrance, directly authorable for staff-built houses."""

    list_display = ("name", "organization", "ic_month", "ic_day")
    search_fields = ("name", "organization__name")
    autocomplete_fields = ("organization",)


@admin.register(HouseClaim)
class HouseClaimAdmin(LiteralHelpTextMixin, admin.ModelAdmin):
    """#1884 Phase D — approve/reject CG house claims (v1 review surface).

    Approval is the staff greenlight only; the house materializes at CG
    finalization, so approving here never creates rows by itself.
    """

    literal_help_fields = ("house_name",)
    autocomplete_fields = ["reviewed_by", "estate_district"]

    list_display = ("house_name", "title", "template", "status", "created_at", "reviewed_by")
    list_select_related = ("title", "template", "reviewed_by")
    list_filter = ("status",)
    search_fields = ("house_name", "backstory")
    readonly_fields = ("draft", "reviewed_by", "reviewed_at")
    fields = (
        "draft",
        "title",
        "template",
        "house_name",
        "backstory",
        "words",
        "colors",
        "sigil_description",
        "founder_relation",
        "founder_is_heir",
        "mercy",
        "method",
        "status_principle",
        "change",
        "allegiance",
        "power",
        "estate_name",
        "estate_description",
        "estate_district",
        "status",
        "reviewed_by",
        "reviewed_at",
        "review_note",
    )
    actions = ("approve_claims", "reject_claims")
    inlines = (
        HouseClaimFacetInline,
        HouseClaimKinInline,
        HouseClaimLandInline,
        HouseClaimObservanceInline,
    )

    @admin.action(description="Approve selected claims")
    def approve_claims(self, request, queryset):
        from world.societies.houses.creator import approve_house_claim  # noqa: PLC0415

        for claim in queryset:
            approve_house_claim(claim, reviewer=request.user)
        self.message_user(request, f"Approved {queryset.count()} claim(s).")

    @admin.action(description="Reject selected claims")
    def reject_claims(self, request, queryset):
        from world.societies.houses.creator import reject_house_claim  # noqa: PLC0415

        for claim in queryset:
            reject_house_claim(claim, reviewer=request.user)
        self.message_user(request, f"Rejected {queryset.count()} claim(s).")


@admin.register(CrewSlot)
class CrewSlotAdmin(admin.ModelAdmin):
    """An authored corner a new crew may claim (#4061 slice 3)."""

    list_display = ["name", "gang", "is_active", "claimed_by", "claimed_at"]
    list_filter = ["is_active"]
    search_fields = ["name", "gang__name"]
    raw_id_fields = ["gang", "claimed_by"]
    autocomplete_fields = ["rooms"]  # rooms are searched, never scrolled
    readonly_fields = ["claimed_at"]


@admin.register(CrimeVoteWeight)
class CrimeVoteWeightAdmin(admin.ModelAdmin):
    list_display = ["tier", "rank_tier", "weight"]
    list_filter = ["tier"]


@admin.register(CrownBid)
class CrownBidAdmin(admin.ModelAdmin):
    list_display = [
        "city",
        "bidder",
        "status",
        "opened_at",
        "closes_at",
        "weight_for",
        "weight_against",
    ]
    list_filter = ["status"]
    raw_id_fields = ["city", "bidder", "called_by"]


@admin.register(CrownVote)
class CrownVoteAdmin(admin.ModelAdmin):
    """Deleting a vote here is the invalidation an unmasked double vote earns (#4061)."""

    list_display = ["bid", "character_sheet", "persona", "in_favor", "weight", "cast_at"]
    list_filter = ["in_favor"]
    raw_id_fields = ["bid", "character_sheet", "persona"]


@admin.register(Crown)
class CrownAdmin(admin.ModelAdmin):
    list_display = ["city", "organization", "recognized_at", "term_ends_at", "deposed_at"]
    raw_id_fields = ["city", "organization", "bid"]


@admin.register(Levy)
class LevyAdmin(admin.ModelAdmin):
    """A controller's cut of the businesses below a rung (#4060 slice 3)."""

    list_display = ["site_name", "kind", "rate_pct", "active", "controller", "updated_at"]
    list_filter = ["kind", "active"]
    search_fields = ["area__name", "room_profile__objectdb__db_key"]
    raw_id_fields = ["area", "room_profile", "income_stream"]
    readonly_fields = ["updated_at"]


@admin.register(Turf)
class TurfAdmin(admin.ModelAdmin):
    """Who holds a piece of criminal ground, and how firmly (#2862, every rung #4060)."""

    list_display = ["site_name", "controlling_org", "grip", "updated_at"]
    search_fields = ["area__name", "room_profile__objectdb__db_key", "controlling_org__name"]
    raw_id_fields = ["area", "room_profile", "controlling_org", "income_stream"]
    readonly_fields = ["updated_at"]


class DomainHoldingInline(admin.TabularInline):
    """What stands on the domain (#4064): read here, so a delete is decided in the open."""

    model = DomainHolding
    extra = 0
    fields = ["name", "kind", "owner_org", "level", "standing", "income_stream"]
    readonly_fields = ["income_stream"]
    raw_id_fields = ["kind", "owner_org"]
    show_change_link = False


class DomainTerrainCountInline(admin.TabularInline):
    """The holding's terrain mix, counted when its footprint last changed (#5069).
    Read-only here: the Recount action rewrites it from the map."""

    model = DomainTerrainCount
    formset = OneRowPerFormSet
    extra = 0
    fields = ["terrain", "pips"]
    readonly_fields = ["terrain", "pips"]
    can_delete = False

    def has_add_permission(self, request: HttpRequest, obj: object = None) -> bool:  # noqa: ARG002
        return False


@admin.register(Domain)
class DomainAdmin(admin.ModelAdmin):
    """A landholding on an area (#1884, #3983); page added in #4064.

    Until this page existed a domain blocked its owner's deletion with nothing to
    click, and land could change hands only through a shell. ``owner_org`` is the
    field that matters: set it, clear it, or delete the domain from here.

    Population is a base and a stamp (#5069): a staff edit of ``population`` here is a
    rebase, so the stamp moves to now and the formula starts from the new figure.
    """

    list_display = [
        "name",
        "area",
        "owner_org",
        "population",
        "population_capacity",
        "prosperity",
        "unrest",
    ]
    list_select_related = ["area", "owner_org"]
    search_fields = ["name", "area__name", "owner_org__name"]
    autocomplete_fields = ["owner_org", "hall"]
    raw_id_fields = ["territory_stream"]
    filter_horizontal = ["land_shapes"]
    # Capacity is the terrain's (the Recount action rewrites it); the stamp is the formula's.
    readonly_fields = ["area", "population_capacity", "population_rebased_at"]
    inlines = [DomainTerrainCountInline, DomainHoldingInline]
    actions = ["recount_terrain"]
    fieldsets = (
        (None, {"fields": ("area", "name", "description", "owner_org", "hall", "land_shapes")}),
        (
            "Civ stats (PLACEHOLDER)",
            {
                "fields": (
                    "population",
                    "population_capacity",
                    "population_rebased_at",
                    "prosperity",
                    "unrest",
                    "defenses",
                )
            },
        ),
        ("Territory", {"fields": ("territory_stream",)}),
    )

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        """A domain is minted by ``create_domain``/``plant_rung`` on an area; not typed in."""
        return False

    def save_model(self, request: HttpRequest, obj: Domain, form, change: bool) -> None:
        if change and "population" in form.changed_data:  # noqa: STRING_LITERAL - a form field name
            obj.population_rebased_at = timezone.now()
        super().save_model(request, obj, form, change)

    @admin.action(description="Recount terrain and capacity from the map")
    def recount_terrain(self, request: HttpRequest, queryset) -> None:
        from world.societies.houses.demography import refresh_terrain_counts  # noqa: PLC0415

        for domain in queryset.select_related("area"):
            refresh_terrain_counts(domain.area)
        self.message_user(request, f"Recounted {queryset.count()} holdings.", messages.SUCCESS)


@admin.register(DominionConfig)
class DominionConfigAdmin(admin.ModelAdmin):
    """The noble layer's dials (single row, #5069)."""

    list_display = [
        "__str__",
        "population_rate_pct_per_month",
        "coppers_per_head",
        "barony_capacity_factor",
    ]

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        """Prevent adding if the settings row already exists. Django asks this on every
        admin page for the sidebar; one constant query a page, the same as the other
        settings singletons (a once-loaded cache made two renders of one page cost
        different amounts, which the admin query pins refuse)."""
        return not DominionConfig.objects.cached_exists()

    def has_delete_permission(
        self,
        request: HttpRequest,  # noqa: ARG002
        obj: object = None,  # noqa: ARG002
    ) -> bool:
        """Prevent deleting the settings row."""
        return False


@admin.register(TerrainCalibration)
class TerrainCalibrationAdmin(admin.ModelAdmin):
    """What a pip of each terrain can feed (#5069). Capacities already counted do not
    move on their own when a row changes: run Recount on the holdings, or the action
    here over every holding at once."""

    list_display = ["terrain", "capacity_per_pip", "prosperity_modifier", "written_by"]
    ordering = ["terrain"]
    actions = ["recount_every_holding"]

    @admin.action(description="Recount every holding's terrain and capacity")
    def recount_every_holding(self, request: HttpRequest, queryset) -> None:  # noqa: ARG002
        from world.societies.houses.demography import refresh_terrain_counts  # noqa: PLC0415

        count = 0
        for domain in Domain.objects.select_related("area"):
            refresh_terrain_counts(domain.area)
            count += 1
        self.message_user(request, f"Recounted {count} holdings.", messages.SUCCESS)


@admin.register(RegionalEventKind)
class RegionalEventKindAdmin(admin.ModelAdmin):
    """An authored disaster (#5080): what it takes from the land while it is open and
    the crisis an awake house inside gets."""

    list_display = [
        "name",
        "capacity_cut_pct",
        "prosperity_delta",
        "unrest_delta",
        "crisis_type",
        "written_by",
    ]
    list_select_related = ["crisis_type"]
    search_fields = ["name", "description"]
    autocomplete_fields = ["crisis_type"]


@admin.register(RegionalEvent)
class RegionalEventAdmin(admin.ModelAdmin):
    """One regional event (#5080). Adding a row here opens it through
    ``open_regional_event`` (the land beneath is rebased, awake houses get their
    crisis); the Close action ends it through ``close_regional_event``. The dates are
    the service's to write."""

    list_display = ["kind", "area", "severity_pct", "started_at", "ended_at", "opened_by"]
    list_select_related = ["kind", "area", "opened_by"]
    list_filter = ["kind", ("ended_at", admin.EmptyFieldListFilter)]
    search_fields = ["area__name", "kind__name", "note"]
    autocomplete_fields = ["area", "kind"]
    readonly_fields = ["started_at", "ended_at", "opened_by"]
    # read-only: the service stamps it from the request, never a picker
    large_table_widget_exempt = ["opened_by"]
    actions = ["close_events"]

    def get_readonly_fields(
        self, _request: HttpRequest, obj: RegionalEvent | None = None
    ) -> list[str]:
        """Once an event is open only its note is editable. Opening applied this
        kind's deltas to this area's land and rebased it, and closing takes the
        row's kind and area as what to undo: an edit in between would leave the
        struck land hurt for good and credit land that was never struck, and a new
        severity would rewrite the cut back to each holding's last rebase."""
        if obj is None:
            return list(self.readonly_fields)
        return [*self.readonly_fields, "kind", "area", "severity_pct"]

    def save_model(self, request: HttpRequest, obj: RegionalEvent, form, change: bool) -> None:
        from world.societies.houses.regional_events import open_regional_event  # noqa: PLC0415

        if change:
            super().save_model(request, obj, form, change)
            return
        opened = open_regional_event(
            kind=obj.kind,
            area=obj.area,
            severity_pct=obj.severity_pct,
            note=obj.note,
            opened_by=request.user,
        )
        # Django's add view goes on to log and redirect by ``obj.pk``.
        obj.pk = opened.pk
        obj.started_at = opened.started_at

    @admin.action(description="Close the selected events")
    def close_events(self, request: HttpRequest, queryset) -> None:
        from world.societies.houses.regional_events import close_regional_event  # noqa: PLC0415

        count = 0
        for event in queryset.filter(ended_at__isnull=True).select_related("kind", "area"):
            close_regional_event(event)
            count += 1
        self.message_user(request, f"Closed {count} events.", messages.SUCCESS)


@admin.register(FealtyEdge)
class FealtyEdgeAdmin(admin.ModelAdmin):
    """Who is sworn to whom (#1884); page added in #4064.

    Deleting an edge here ends the oath and its tithe together through
    ``release_fealty``, the same seam ``swear_fealty`` uses when it replaces one.
    A new oath is sworn through ``swear_fealty`` (cycle check, realm tithe), so the
    page does not add rows.
    """

    list_display = ["vassal", "liege", "sworn_at", "obligation"]
    list_select_related = ["vassal", "liege", "obligation"]
    search_fields = ["vassal__name", "liege__name"]
    autocomplete_fields = ["vassal", "liege"]
    readonly_fields = ["sworn_at", "obligation"]

    def has_add_permission(self, request: HttpRequest) -> bool:  # noqa: ARG002
        return False

    def delete_model(self, request: HttpRequest, obj: FealtyEdge) -> None:  # noqa: ARG002
        from world.societies.houses.services import release_fealty  # noqa: PLC0415

        release_fealty(obj)

    def delete_queryset(self, request: HttpRequest, queryset) -> None:  # noqa: ARG002
        from world.societies.houses.services import release_fealty  # noqa: PLC0415

        for edge in queryset.select_related("obligation"):
            release_fealty(edge)


@admin.register(DomainGarrisonPost)
class DomainGarrisonPostAdmin(admin.ModelAdmin):
    """Which MilitaryUnit garrisons which domain (#696 gap 5)."""

    list_display = ["domain", "unit", "created_at"]
    search_fields = ["domain__name", "unit__name"]
    autocomplete_fields = ["domain", "unit"]
    readonly_fields = ["created_at"]
