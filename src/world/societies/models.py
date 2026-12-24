"""Models for the societies system.

This module contains models for:
- Society: Socio-political strata within a Realm with principle values
- OrganizationType: Templates defining rank titles for organization categories
- Organization: Groups within societies with principle overrides
- OrganizationMembership: Links personas to organizations with ranks
- SocietyReputation: Reputation standing with a society
- OrganizationReputation: Reputation standing with an organization
- LegendSourceType: Categorization of what generates legend
- LegendEvent: A specific event that generated legend for participants
- LegendEntry: Deeds and accomplishments that earn legend
- LegendSpread: Instances of spreading/embellishing deeds
- LegendDeedStory: Player-written accounts of legendary deeds
- SpreadingConfig: Server-wide configuration for legend spreading

Note: Realm model is in the `realms` app, not here.
"""

from decimal import Decimal
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import connection, models
from django.utils import timezone
from django.utils.functional import cached_property

from core.managers import ArxSharedMemoryManager
from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PopsParentRowsMixin, PrunedCachedProperty
from evennia_extensions.shared_rows import SharedRows
from world.checks.constants import EffectType
from world.checks.models import OutcomeTierAward
from world.contributors.models import CreditedContent
from world.societies.constants import (
    COMMON_KNOWLEDGE_MULTIPLIER,
    ORGANIZATION_RELATION_SHARE_DEFAULT,
    ORGANIZATION_RELATION_SHARE_MAX,
    ORGANIZATION_RELATION_SHARE_MIN,
    VACANCY_BASIS_KIN,
    VACANCY_BASIS_RETAINER,
    CrimeTier,
    CrownBidStatus,
    DeedKnowledgeSource,
    EnemyReach,
    LegendSizeKey,
    LevyKind,
    MembershipFavor,
    NamedOrganizationRole,
    ObligationOrigin,
    ObligationState,
    OrganizationRelationKind,
    OrganizationReputationCause,
    OrgAppealState,
    RenownMagnitude,
    StandingDirection,
)
from world.societies.houses.constants import HouseState
from world.societies.renown_config import RenownAwardConfig
from world.societies.types import ReputationTier

if TYPE_CHECKING:
    from world.societies.houses.models import (
        OrganizationFacet,
        OrganizationFeature,
        OrganizationObservance,
    )

# Cross-app FK string constants (SonarCloud python:S1192 duplicate-literal).
PERSONA_MODEL = "arxii.Persona"
SCENE_MODEL = "arxii.Scene"
CHARACTER_SHEET_MODEL = "arxii.CharacterSheet"

_PROJECT_MODEL = "arxii.Project"

# Validators for principle fields (-5 to +5 range)
PRINCIPLE_MIN = -5
PRINCIPLE_MAX = 5
principle_validators = [MinValueValidator(PRINCIPLE_MIN), MaxValueValidator(PRINCIPLE_MAX)]

# Rank constraints
RANK_MIN = 1
RANK_MAX = 5

# Reputation constraints
REPUTATION_MIN = -1000
REPUTATION_MAX = 1000
reputation_validators = [
    MinValueValidator(REPUTATION_MIN),
    MaxValueValidator(REPUTATION_MAX),
]


class Society(NaturalKeyMixin, SharedMemoryModel):
    """
    A socio-political stratum within a Realm.

    Societies represent distinct social groups with shared values and norms.
    Each society has six principle values on a -5 to +5 scale that define
    its cultural tendencies and moral compass.

    Principle Scales:
    - mercy: Ruthlessness (-5) to Compassion (+5)
    - method: Cunning (-5) to Honor (+5)
    - status: Ambition (-5) to Humility (+5)
    - change: Tradition (-5) to Progress (+5)
    - allegiance: Loyalty (-5) to Independence (+5)
    - power: Hierarchy (-5) to Equality (+5)
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    realm = models.ForeignKey(
        "arxii.Realm",
        on_delete=models.CASCADE,
        related_name="societies",
    )
    enforcer_name = models.CharField(
        max_length=100,
        default="The Watch",
        help_text=(
            "Admin-editable flavor: who hunts the wanted in this society's "
            "dominion (heat surfaces render it — e.g. Luxen's 'The Honest'). "
            "Phrase it as a collective plural: '<name> have been looking …'."
        ),
    )

    # Principle fields - all on a -5 to +5 scale
    mercy = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Ruthlessness (-5) to Compassion (+5)",
    )
    method = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Cunning (-5) to Honor (+5)",
    )
    status = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Ambition (-5) to Humility (+5)",
    )
    change = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Tradition (-5) to Progress (+5)",
    )
    allegiance = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Loyalty (-5) to Independence (+5)",
    )
    power = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Hierarchy (-5) to Equality (+5)",
    )

    # #676 Phase A: how isolated this society's information network is.
    # Effective tier subtraction applied when computing a persona's perceived
    # fame tier from this society's perspective. 0 = fully connected (sees
    # all tiers as authored). -4 = very isolated (only World Famous personas
    # register at all, and they read as Normal multiplier). Admin-tunable
    # per society. See docs on the Renown system in issue #676.
    fame_perception_offset = models.IntegerField(
        default=0,
        validators=[MinValueValidator(-4), MaxValueValidator(0)],
        help_text=(
            "How isolated this society's news flow is. 0 = fully connected; "
            "-4 = very isolated (only World Famous personas register at all, "
            "and only at Normal multiplier). See Renown design (#676)."
        ),
    )
    current_fashion_style = models.ForeignKey(
        "arxii.FashionStyle",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="societies_current",
        help_text="The fashion style currently in vogue in this society (#513).",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        verbose_name_plural = "societies"

    def __str__(self) -> str:
        return f"{self.name} ({self.realm.name})"


class OrganizationType(NaturalKeyMixin, SharedMemoryModel):
    """
    A type of organization with default rank titles.

    Organization types define the structure and naming conventions for
    organizations. Each type has five ranks with customizable default titles.

    Rows are created on-demand by the systems that need them (e.g.,
    `Covenant.save()` does `get_or_create(name="covenant", defaults=...)`).
    No fixture is committed — fixtures are gitignored in this repo per the
    seed-data convention. Staff customize rank titles via admin once a row
    exists.

    Typical kind names used elsewhere:
    - noble_family, commoner_family, business, guild, secret_society, gang
    - covenant (used by `Covenant.save()` auto-create)
    - spy_network, enforcement_wing (#2820)

    Covertness is ``Organization.is_covert``, not a property of the type (#4570).
    """

    name = models.CharField(
        max_length=50,
        unique=True,
        help_text="Unique identifier for this organization type (e.g., 'noble', 'covenant')",
    )
    reach = models.CharField(
        max_length=12,
        choices=EnemyReach.choices,
        default=EnemyReach.HOUSE,
        help_text=(
            "How far a group of this type reaches a character who made an enemy of it "
            "(#3621): prices the enemy on the group scale. A crime family is a house or "
            "company; a church a society; a republic a realm."
        ),
    )

    # Default rank titles - can be overridden per organization
    rank_1_title = models.CharField(
        max_length=50,
        default="Leader",
        help_text="Default title for rank 1 (highest)",
    )
    rank_2_title = models.CharField(
        max_length=50,
        default="Officer",
        help_text="Default title for rank 2",
    )
    rank_3_title = models.CharField(
        max_length=50,
        default="Member",
        help_text="Default title for rank 3",
    )
    rank_4_title = models.CharField(
        max_length=50,
        default="Associate",
        help_text="Default title for rank 4",
    )
    rank_5_title = models.CharField(
        max_length=50,
        default="Contact",
        help_text="Default title for rank 5 (lowest)",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class Organization(NaturalKeyMixin, SharedMemoryModel):
    """
    A specific group or faction within a Society.

    Organizations are the primary groupings that characters can belong to.
    Each organization belongs to a society (optional for standalone orgs like
    covenants) and has a type that determines its default rank structure.

    Organizations can override:
    - Principle values (inherit from society if not set)
    - Rank titles (inherit from org_type if not set)
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="The organization's name",
    )
    description = models.TextField(
        blank=True,
        help_text="A description of the organization's purpose and history",
    )
    words = models.CharField(
        max_length=200,
        blank=True,
        help_text="Words / motto — house words, gang credo, guild maxim (#2079).",
    )
    colors = models.CharField(
        max_length=200,
        blank=True,
        help_text="The organization's colors, in prose (#2079).",
    )
    sigil_description = models.TextField(
        blank=True,
        help_text="Sigil / emblem, described (#2079).",
    )
    family = models.ForeignKey(
        "arxii.Family",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="organizations",
        help_text=(
            "The kinship Family this org is rooted in (#1884) — set for noble/"
            "merchant/crime houses; null for non-family orgs. FK on the org side "
            "(specific→general, ADR-0010); membership flows from recognition."
        ),
    )
    parent_org = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="child_orgs",
        help_text=(
            "Structural parent (#2820): the org this one is a wing/branch of — a "
            "house's spy network, a gang's enforcement crew. Distinct from "
            "FealtyEdge (political fealty between houses). Parent leadership and "
            "the parent's spymaster office get read access to covert children."
        ),
    )
    house_state = models.CharField(
        max_length=20,
        choices=HouseState.choices,
        default=HouseState.STANDING,
        help_text="Standing, in exile, extinct, or gentry (Luxen) (#3983).",
    )
    published_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the Almanach published this house; null = draft (#3983).",
    )
    # Dormancy (#5069): an organization with income and no played character goes
    # dormant on the weekly run and its coin stops accruing; a login or a roster
    # approval by a member's player wakes it. Coin freezes; the land under it keeps
    # running by formula. Null = awake. Set by ``houses.dormancy``, read by the
    # weekly economy; admin and staff API only, never a player surface.
    dormant_since = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the weekly run found nobody playing here; null = awake (#5069).",
    )
    tradition = models.ForeignKey(
        "arxii.Tradition",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="teaching_organizations",
        help_text=(
            "The tradition this org is a teaching structure of (#2426). Null = not "
            "a tradition org (e.g. a multi-tradition academy teaches via its "
            "trainers, not this link)."
        ),
    )
    default_succession_law = models.ForeignKey(
        "arxii.SuccessionLaw",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="houses_defaulting",
        help_text="The house's succession law (#1884); Titles may carry overrides.",
    )
    society = models.ForeignKey(
        Society,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="organizations",
        help_text=(
            "The society this organization belongs to. May be NULL for "
            "standalone organizations (e.g., covenants) that exist independently."
        ),
    )
    org_type = models.ForeignKey(
        OrganizationType,
        on_delete=models.PROTECT,
        related_name="organizations",
        help_text="The type of organization, which determines default rank titles",
    )
    is_covert = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "Clandestine (#2820, #4570): membership is hidden from public surfaces, "
            "joining mints a subject-anchored Secret, and the organization is left out "
            "of non-member listings. A fact about this organization, not its type: a "
            "'tradition' type holds an open academy and a secret lodge alike."
        ),
    )
    admits_player_characters = models.BooleanField(
        default=False,
        help_text=(
            "A player character may join from character creation (#4852, slice 6 of "
            "#4813): the organization is listed at Final Touches for a card that opens a "
            "membership (With Honors). A covert organization may admit too; the list is "
            "shown to its own player only."
        ),
    )
    patron = models.ForeignKey(
        "arxii.WorshippedBeing",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sworn_organizations",
        help_text=(
            "The god this organization stands behind (#5110), shown by the god's own "
            "name. A house's is picked when it is defined, from the gods its charter's patron "
            "question allows, and changed afterwards only by staff."
        ),
    )
    # Principle overrides - if null, inherit from society
    mercy_override = models.IntegerField(
        null=True,
        blank=True,
        validators=principle_validators,
        help_text="Override for mercy principle (-5 to +5). If null, uses society's value.",
    )
    method_override = models.IntegerField(
        null=True,
        blank=True,
        validators=principle_validators,
        help_text="Override for method principle (-5 to +5). If null, uses society's value.",
    )
    status_override = models.IntegerField(
        null=True,
        blank=True,
        validators=principle_validators,
        help_text="Override for status principle (-5 to +5). If null, uses society's value.",
    )
    change_override = models.IntegerField(
        null=True,
        blank=True,
        validators=principle_validators,
        help_text="Override for change principle (-5 to +5). If null, uses society's value.",
    )
    allegiance_override = models.IntegerField(
        null=True,
        blank=True,
        validators=principle_validators,
        help_text=("Override for allegiance principle (-5 to +5). If null, uses society's value."),
    )
    power_override = models.IntegerField(
        null=True,
        blank=True,
        validators=principle_validators,
        help_text="Override for power principle (-5 to +5). If null, uses society's value.",
    )

    # Rank title overrides - if blank, inherit from org_type
    rank_1_title_override = models.CharField(
        max_length=50,
        blank=True,
        help_text="Override for rank 1 title. If blank, uses org_type's default.",
    )
    rank_2_title_override = models.CharField(
        max_length=50,
        blank=True,
        help_text="Override for rank 2 title. If blank, uses org_type's default.",
    )
    rank_3_title_override = models.CharField(
        max_length=50,
        blank=True,
        help_text="Override for rank 3 title. If blank, uses org_type's default.",
    )
    rank_4_title_override = models.CharField(
        max_length=50,
        blank=True,
        help_text="Override for rank 4 title. If blank, uses org_type's default.",
    )
    rank_5_title_override = models.CharField(
        max_length=50,
        blank=True,
        help_text="Override for rank 5 title. If blank, uses org_type's default.",
    )

    # #676 Phase A: Renown system org prestige stores. base_prestige is
    # admin-authored and permanent; accumulated_* are event-fed from member
    # deeds and decay (cron task in tasks.py). accumulated_legend is
    # permanent and only populated for covenant-backed orgs (Org.covenant
    # OneToOne reverse exists) — see #676 spec for the body-flow rule.
    base_prestige = models.BigIntegerField(
        default=0,
        help_text=(
            "Admin-set permanent prestige floor for this organization. "
            "Never decays; never event-modified. Quarterly accounting may "
            "uplift base from accumulated, but that's a separate operation."
        ),
    )
    accumulated_prestige = models.BigIntegerField(
        default=0,
        help_text=(
            "Event-fed prestige accumulation from member deeds (10% of any "
            "member persona's deed prestige). Decays at a high rate per IC "
            "day via the renown decay cron."
        ),
    )
    accumulated_fame = models.BigIntegerField(
        default=0,
        help_text=(
            "Event-fed fame buffer for this organization, from member deed "
            "fame gains. Decays fast like persona fame."
        ),
    )
    accumulated_legend = models.BigIntegerField(
        default=0,
        help_text=(
            "Event-fed legend accumulation, COVENANTS ONLY. Body-flow rule: "
            "any member-body's legend gain credits 10% here regardless of "
            "which persona did the deed. Permanent — never decays. Used as "
            "a ritual-availability gate (separate magic design pass)."
        ),
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        society_label = self.society.name if self.society else "standalone"
        return f"{self.name} ({society_label})"

    def get_effective_principle(self, principle_name: str) -> int:
        """
        Get the effective value for a principle.

        Returns the organization's override if set, otherwise the society's value
        for that principle, otherwise 0 (a standalone organization with no override).

        Args:
            principle_name: One of 'mercy', 'method', 'status', 'change',
                          'allegiance', or 'power'

        Returns:
            The effective principle value (-5 to +5)

        Raises:
            AttributeError: If principle_name is not a valid principle
        """
        override_field = f"{principle_name}_override"
        override_value = getattr(self, override_field)
        if override_value is not None:
            return override_value
        if self.society is None:
            # A standalone organization with no override holds no stance on the axis.
            return 0
        return getattr(self.society, principle_name)

    def get_rank_title(self, rank: int) -> str:
        """Get the effective title for a rank.

        Returns the organization's override if set; otherwise returns the
        org_type's default title for that rank.

        Args:
            rank: The rank number (1-5, where 1 is highest)

        Returns:
            The effective title for that rank

        Raises:
            ValueError: If rank is not 1-5
        """
        if rank < RANK_MIN or rank > RANK_MAX:
            msg = f"Rank must be {RANK_MIN}-{RANK_MAX}, got {rank}"
            raise ValueError(msg)

        override_field = f"rank_{rank}_title_override"
        override_value = getattr(self, override_field)
        if override_value:
            return override_value

        default_field = f"rank_{rank}_title"
        return getattr(self.org_type, default_field)

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Create a default five-rank ladder on first save for generic orgs."""
        super().save(*args, **kwargs)
        if self.org_type and self.org_type.name == "covenant":  # noqa: STRING_LITERAL
            return
        if not self.ranks.exists():
            from world.societies.membership_services import (  # noqa: PLC0415
                ensure_default_rank_ladder,
            )

            ensure_default_rank_ladder(self)

    @PrunedCachedProperty
    def cached_active_memberships(self) -> "list[OrganizationMembership]":
        """The memberships of this organization that have not ended, with the face each was
        made under joined in (#5642). Cleared by any ``OrganizationMembership`` write
        (``PopsParentRowsMixin``)."""
        return list(
            self.memberships.filter(left_at__isnull=True, exiled_at__isnull=True).select_related(
                "persona"
            )
        )

    # What the organization's page shows (#5771). Each list lives on the shared row until a
    # write to one of its own rows drops it (``parent_cached_rows`` on the child model), and
    # ``OrganizationViewSet`` fills the cold ones for a whole page at once.

    @PrunedCachedProperty
    def cached_ranks(self) -> "list[OrganizationRank]":
        """The rank ladder, highest first."""
        return list(self.ranks.all())

    @PrunedCachedProperty
    def cached_titles(self) -> "list[Title]":
        """The titles this house holds, with who holds each."""
        from world.societies.houses.models import titles_with_holders  # noqa: PLC0415

        return list(titles_with_holders().filter(house=self))

    @PrunedCachedProperty
    def cached_domains(self) -> "list[Domain]":
        """The lands this organization owns."""
        return list(self.domains.all())

    @PrunedCachedProperty
    def cached_facets(self) -> "list[OrganizationFacet]":
        """The house's picked answers, with the question, the answer and what it is (#4205)."""
        return list(self.facets.select_related("definition", "option__being"))

    @PrunedCachedProperty
    def cached_features(self) -> "list[OrganizationFeature]":
        """The cultural features stamped on the house."""
        return list(self.features.select_related("feature"))

    @PrunedCachedProperty
    def cached_open_crises(self) -> "list[DomainCrisis]":
        """The unresolved crises on the organization itself, newest first (#2837)."""
        from world.societies.houses.models import open_crises  # noqa: PLC0415

        return list(open_crises().filter(org=self))

    @PrunedCachedProperty
    def cached_liege_edges(self) -> "list[FealtyEdge]":
        """The oath this organization has sworn, with its liege, in a list of at most one.
        The reverse accessor ``fealty`` would go on answering with an oath that was released,
        and Django reads a prefetched one-to-one key again on every page."""
        from world.societies.houses.models import FealtyEdge  # noqa: PLC0415

        return list(FealtyEdge.objects.filter(vassal=self).select_related("liege"))

    @property
    def liege_edge(self) -> "FealtyEdge | None":
        """The oath this organization has sworn, or None."""
        return next(iter(self.cached_liege_edges), None)

    @PrunedCachedProperty
    def cached_vassal_edges(self) -> "list[FealtyEdge]":
        """The oaths sworn to this organization, with who swore each."""
        return list(self.vassal_edges.select_related("vassal"))

    @PrunedCachedProperty
    def cached_vacancies(self) -> "list[Vacancy]":
        """Every opening, filled or not; a reader asks each for ``is_open`` (#3648)."""
        return list(self.vacancies.all())

    @PrunedCachedProperty
    def cached_observances(self) -> "list[OrganizationObservance]":
        """The house's days of remembrance in calendar order (#4206)."""
        return list(self.observances.all())

    @PrunedCachedProperty
    def cached_ownership_rows(self) -> list:
        """The locations this organization owns now, loaded once (#2731). Cleared by any
        ``LocationOwnership`` save or delete (``PopsParentRowsMixin``)."""
        from world.locations.models import LocationOwnership  # noqa: PLC0415

        return list(LocationOwnership.objects.filter(holder_organization=self, ended_at=None))

    @PrunedCachedProperty
    def cached_tenancy_rows(self) -> list:
        """The locations this organization rents as tenant or trustee, with the end time
        of each, loaded once (#2731). A guest key is not a tenancy and is left out. Rows
        that had ended before the load are left out; one that ends later is compared in
        memory by the reader. Cleared by any ``LocationTenancy`` save or delete."""
        from world.locations.constants import LocationRole  # noqa: PLC0415
        from world.locations.models import LocationTenancy  # noqa: PLC0415

        now = timezone.now()
        return list(
            LocationTenancy.objects.filter(
                tenant_organization=self,
                kind__in=[LocationRole.TENANT, LocationRole.TRUSTEE],
            ).filter(models.Q(ends_at__isnull=True) | models.Q(ends_at__gt=now))
        )

    @cached_property
    def gift_grants_handler(self):
        """Cached handler for this org's acquired gift grants (ADR-0093)."""
        from world.societies.handlers import (  # noqa: PLC0415
            OrganizationGiftGrantHandler,
        )

        return OrganizationGiftGrantHandler(self)


class OrganizationRank(PopsParentRowsMixin, SharedMemoryModel):
    """A single rung on an organization's five-tier rank ladder.

    Tier 1 is the highest authority; tier 5 is the lowest. Capability flags
    decide which members can invite, kick, or manage ranks.
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("organization", "cached_ranks")]

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="ranks",
        help_text="The organization this rank belongs to",
    )
    name = models.CharField(
        max_length=60,
        help_text="Diegetic name for this rung (e.g., Guildmaster, Captain)",
    )
    tier = models.PositiveIntegerField(
        help_text="Authority tier (1 highest, 5 lowest)",
    )
    can_invite = models.BooleanField(
        default=False,
        help_text="Members at this rank can invite others to the organization",
    )
    can_kick = models.BooleanField(
        default=False,
        help_text="Members at this rank can expel lower-ranked members",
    )
    can_manage_ranks = models.BooleanField(
        default=False,
        help_text="Members at this rank can promote/demote others",
    )
    can_lead_rituals = models.BooleanField(
        default=False,
        help_text=(
            "Members at this rank may lead this organization's group rituals. "
            "No org-ritual dispatch mechanism consumes this yet for non-Covenant "
            "organizations — see needs-design follow-up filed alongside #708 "
            "('Generic organization-ritual dispatch for non-Covenant org kinds'). "
            "Mirrors CovenantRank.can_lead_rituals, which IS consumed today by "
            "Covenant Sanctification."
        ),
    )
    can_resolve_appeals = models.BooleanField(
        default=False,
        help_text=(
            "Members at this rank can grant/decline appeals lodged with this "
            "organization (#3293). Staff may always resolve regardless of this flag."
        ),
    )
    can_declare_standing = models.BooleanField(
        default=False,
        help_text=(
            "Members at this rank can officially declare a persona favored or "
            "disfavored with this organization (#3290), moving their "
            "OrganizationReputation via a StandingDeclaration audit row."
        ),
    )
    can_post_to_board = models.BooleanField(
        default=False,
        help_text=(
            "Members at this rank can pin new notices to this organization's board (#3286)."
        ),
    )
    can_moderate_board = models.BooleanField(
        default=False,
        help_text=(
            "Members at this rank can remove ANY notice from this organization's "
            "board (authors may always remove their own; staff always can) (#3286)."
        ),
    )

    class Meta:
        ordering = ["tier"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "tier"],
                name="unique_org_rank_tier",
            ),
            models.UniqueConstraint(
                fields=["organization", "name"],
                name="unique_org_rank_name",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.name} (Tier {self.tier})"


class OrganizationGiftGrant(SharedMemoryModel):
    """Org→gift bridge: records that an org has acquired a Gift via a project.

    Created by the ORGANIZATION_CAPABILITY project resolver on completion.
    Members weave ORGANIZATION-anchored threads to channel the gift's techniques
    through their resonance.
    """

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="gift_grants",
        help_text="The organization that acquired this capability.",
    )
    gift = models.ForeignKey(
        "arxii.Gift",
        on_delete=models.PROTECT,
        related_name="organization_grants",
        help_text="The Gift this org has acquired.",
    )
    project = models.ForeignKey(
        _PROJECT_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="organization_gift_grants",
        help_text="The project that granted this capability (provenance).",
    )
    anchor_cap = models.PositiveSmallIntegerField(
        help_text="Per-capability ceiling on thread level, set by the project template.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "gift"],
                name="unique_org_gift_grant",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization.name} → {self.gift.name}"


class OrganizationMembershipOffer(SharedMemoryModel):
    """A pending or resolved invitation or application to join an organization.

    INVITE offers are directed at a specific persona (``to_persona``).
    APPLICATION offers are directed at the organization by an applicant
    (``from_persona``) and have no ``to_persona``.
    """

    class Kind(models.TextChoices):
        INVITE = "invite", "Invite"
        APPLICATION = "application", "Application"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        CANCELLED = "cancelled", "Cancelled"

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="membership_offers",
    )
    from_persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="sent_org_membership_offers",
    )
    to_persona = models.ForeignKey(
        PERSONA_MODEL,
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="received_org_membership_offers",
    )
    kind = models.CharField(
        max_length=20,
        choices=Kind.choices,
    )
    status = models.CharField(
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    message = models.TextField(blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "to_persona"],
                condition=models.Q(
                    status="pending",
                    kind="invite",
                    to_persona__isnull=False,
                ),
                name="unique_pending_org_invite_per_target",
            ),
            models.UniqueConstraint(
                fields=["organization", "from_persona"],
                condition=models.Q(
                    status="pending",
                    kind="application",
                ),
                name="unique_pending_org_application_per_applicant",
            ),
        ]

    def __str__(self) -> str:
        target = self.to_persona or self.from_persona
        return f"{self.kind} to {self.organization.name} for {target}"


class OrganizationMembership(PopsParentRowsMixin, SharedMemoryModel):
    """Links a Persona to an Organization with a rank rung.

    Active memberships have ``left_at IS NULL`` and ``exiled_at IS NULL``.
    A voluntary departure sets ``left_at``; a forced removal sets both
    ``left_at`` and ``exiled_at``.
    """

    # The persona's ``cached_organization_memberships`` list (#5557).
    # The organization's ``cached_active_memberships`` list (#5642).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("persona", "cached_organization_memberships"),
        ("organization", "cached_active_memberships"),
    ]

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="memberships",
        help_text="The organization this membership belongs to",
    )
    persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="organization_memberships",
        help_text="The persona (character identity) that holds this membership",
    )
    rank = models.ForeignKey(
        OrganizationRank,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="memberships",
        help_text="Rank rung held within this organization",
    )
    joined_date = models.DateTimeField(
        auto_now_add=True,
        help_text="When the persona joined this organization",
    )
    left_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the persona voluntarily left the organization",
    )
    exiled_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When the persona was forcibly removed from the organization",
    )
    # #4106: the house's verdict on a standing member. A member in disgrace or in exile
    # is still a member (exiled_at is the one that removes them); this is what the roster
    # and the sheet show beside the name, and the note says why.
    favor = models.CharField(
        max_length=20,
        choices=MembershipFavor.choices,
        default=MembershipFavor.IN_FAVOR,
        help_text="The organization's standing verdict on this member; they remain a member.",
    )
    favor_note = models.CharField(
        max_length=200,
        blank=True,
        help_text="Why, in one line, for a member in disgrace or exile.",
    )
    covert_secret = models.ForeignKey(
        "arxii.Secret",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text=(
            "The subject-anchored Secret minted when this membership joined a "
            "covert org (#2820) — 'who is in the network' is playable through the "
            "clue→secret machinery. Level tracks rank tier. Survives leaving "
            "(having been a member remains a secret). NULL for overt orgs."
        ),
    )
    vacancy = models.ForeignKey(
        "arxii.Vacancy",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="memberships",
        help_text="The CG Vacancy this membership was minted from (#3648); null otherwise.",
    )

    class Meta:
        verbose_name = "Organization Membership"
        verbose_name_plural = "Organization Memberships"
        ordering = ["organization", "rank__tier", "persona__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "persona"],
                condition=models.Q(
                    left_at__isnull=True,
                    exiled_at__isnull=True,
                ),
                name="unique_active_org_membership",
            ),
        ]

    def __str__(self) -> str:
        if self.rank_id:
            return (
                f"{self.persona.name} - {self.organization.name} "
                f"(Rank {self.rank.tier} - {self.rank.name})"
            )
        return f"{self.persona.name} - {self.organization.name} (No rank)"

    def clean(self) -> None:
        """Validate the membership."""
        super().clean()

        if self.persona_id and not self.persona.is_established_or_primary:
            raise ValidationError(
                {
                    "persona": (
                        "Only primary identities or established personas can join organizations."
                    )
                }
            )

        if self.rank_id and self.rank.organization_id != self.organization_id:
            raise ValidationError({"rank": "Rank does not belong to this organization."})

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Override save to run validation."""
        self.full_clean()
        super().save(*args, **kwargs)

    def get_title(self) -> str:
        """Return the effective title for this membership's rank rung."""
        if self.rank is None:
            return ""
        return self.organization.get_rank_title(self.rank.tier)


class Vacancy(PopsParentRowsMixin, NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """An opening on a staff-minted family's organization (#3648).

    Staff mark places a character may enter the family through at CG: what the
    holder does, how much the family cares (``importance``), what outsiders
    assume (``presumed_importance``), and the price. A Vacancy that points into
    the kinship tree (``kin_pool`` or ``kin_node``) is a kin vacancy; one with no
    kin link is a retainer vacancy. A blank ``count_remaining`` is a standing
    vacancy: always open, never decremented. Authored in the database; not a
    corpus row because it belongs to one installation's family (ADR-0273).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("organization", "cached_vacancies")]

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="vacancies",
        help_text="The staff family's organization this opening belongs to.",
    )
    name = models.CharField(max_length=120, help_text="Third daughter, Enforcer, Household guard.")
    description = models.TextField(
        blank=True, help_text="Who fits here and what they do for the family."
    )
    importance = models.PositiveSmallIntegerField(
        default=0, help_text="How much the family cares about the holder. 0 = would not notice."
    )
    presumed_importance = models.PositiveSmallIntegerField(
        default=0, help_text="What outsiders assume the family thinks of the holder."
    )
    cg_point_cost = models.IntegerField(default=0, help_text="Flat CG cost.")
    cost_per_influence = models.IntegerField(
        default=0, help_text="CG cost per point of the family's influence (ADR-0269)."
    )
    rank = models.ForeignKey(
        OrganizationRank,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vacancies",
        help_text="Rung the membership gets; blank = the organization's base rank.",
    )
    kin_pool = models.ForeignKey(
        "arxii.KinSlotPool",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vacancies",
        help_text="Kin vacancy backed by a slot pool ('a cousin could fit here').",
    )
    kin_node = models.ForeignKey(
        "arxii.Kinsperson",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="vacancies",
        help_text="Kin vacancy backed by one appable person.",
    )
    holder_kinsperson = models.ForeignKey(
        "arxii.Kinsperson",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="held_positions",
        help_text=(
            "The NPC who fills this position; a household member is a filled "
            "retainer Vacancy (#3983)."
        ),
    )
    count_remaining = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Openings left; blank = a standing vacancy that is always open.",
    )
    allowed_upbringings = models.ManyToManyField(
        "arxii.OriginTemplate",
        blank=True,
        related_name="vacancies",
        help_text="Upbringings that may take this opening; empty = any that can reach the org.",
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["organization", "name"]
        dependencies = ["arxii.Organization"]

    class Meta:
        verbose_name = "Vacancy"
        verbose_name_plural = "Vacancies"
        ordering = ["organization", "sort_order", "name"]
        constraints = [
            models.UniqueConstraint(fields=["organization", "name"], name="unique_vacancy_name"),
            models.CheckConstraint(
                condition=~(models.Q(kin_pool__isnull=False) & models.Q(kin_node__isnull=False)),
                name="vacancy_at_most_one_kin_link",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization}: {self.name}"

    @property
    def basis(self) -> str:
        return (
            VACANCY_BASIS_KIN if (self.kin_pool_id or self.kin_node_id) else VACANCY_BASIS_RETAINER
        )

    @property
    def is_open(self) -> bool:
        return self.is_active and (self.count_remaining is None or self.count_remaining > 0)

    def cost_for(self, influence: int) -> int:
        """Price against a family of ``influence`` (ADR-0269)."""
        return self.cg_point_cost + self.cost_per_influence * influence

    def clean(self) -> None:
        super().clean()
        if self.kin_pool_id and self.kin_node_id:
            raise ValidationError(
                {"kin_pool": "A vacancy links to a slot pool or an appable person, not both."}
            )
        family_id = self.organization.family_id if self.organization_id else None
        if family_id is None:
            raise ValidationError({"organization": "Vacancies belong to a family's organization."})
        if self.kin_pool_id and self.kin_pool.family_id != family_id:
            raise ValidationError({"kin_pool": "The slot pool must belong to this family."})
        if self.kin_node_id and self.kin_node.family_id != family_id:
            raise ValidationError({"kin_node": "The appable person must belong to this family."})
        if self.rank_id and self.rank.organization_id != self.organization_id:
            raise ValidationError({"rank": "The rank must belong to this vacancy's organization."})


class OrganizationOffice(SharedMemoryModel):
    """A named portfolio within an organization, orthogonal to rank (#2239).

    Ranks are a linear ladder of authority; an *office* is a hat a member wears —
    "Minister of the Domains", "Master of Coin" — that a leader appoints and can
    vacate independently of the holder's rung. Reusable well beyond domains: any
    system that wants "who runs X for this house" reads an office by its ``slug``.

    ``feeds_check`` records the Trait an office is meant to lend to the checks it
    stewards (a domain-steward lends Stewardship). The check-lending itself is a
    later slice — ``perform_check`` needs a live character actor and a CheckType,
    and an office holder may be offline (see #2239 notes); this column is the
    declared, admin-editable schema for that wiring, not yet a live effect.
    """

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="offices",
        help_text="The organization this office belongs to.",
    )
    slug = models.SlugField(
        max_length=50,
        help_text="Stable code identifier, e.g. 'domain-steward'.",
    )
    title = models.CharField(
        max_length=100,
        blank=True,
        help_text="Player-facing title, e.g. 'Minister of the Domains'.",
    )
    holder = models.ForeignKey(
        PERSONA_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="offices_held",
        help_text="The persona currently holding this office (null = vacant).",
    )
    feeds_check = models.ForeignKey(
        "arxii.Trait",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Trait this office lends to the checks it stewards (declared; wiring is later).",
    )

    class Meta:
        ordering = ["organization", "slug"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "slug"],
                name="unique_org_office_slug",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title or self.slug} ({self.organization})"


class OrgAppeal(SharedMemoryModel):
    """A free-text IC ask lodged with an organization, for its members to see and answer (#3293).

    "Appeal" is the canonical term for this IC ask; "petition" stays reserved for the
    unrelated OOC staff-contact ticket (``world.player_submissions.models.Petition``) — see
    ADR-0231.

    FK direction (ADR-0010): this is the specific/dependent request model; it points at the
    general primitives (``Organization``, ``Persona``) with no back-reference from either.

    Lifecycle:
        OPEN -> GRANTED / DECLINED  (leadership resolves, with a written answer)
             -> WITHDRAWN           (the petitioner rescinds)

    Only one OPEN appeal per (organization, petitioner) at a time (partial unique
    constraint) — the DB constraint is the contract, per the ``GroupStoryRequest``
    precedent (``stories/models.py`` #2119); the service layer does not pre-check it.
    """

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="appeals",
        help_text="The organization this appeal was lodged with.",
    )
    petitioner_persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="lodged_org_appeals",
        help_text="The persona asking the organization for help.",
    )
    title = models.CharField(max_length=120, help_text="Short subject line for the ask.")
    body = models.TextField(help_text="The free-text appeal, addressed to the organization.")
    state = models.CharField(
        max_length=20,
        choices=OrgAppealState.choices,
        default=OrgAppealState.OPEN,
    )
    resolution_text = models.TextField(
        blank=True,
        help_text=(
            "Leadership's written answer (RP, not a mechanical payload — see #3293 "
            "Decision 5). Empty until resolved."
        ),
    )
    resolved_by_persona = models.ForeignKey(
        PERSONA_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="The member persona who granted/declined this appeal. Null until resolved.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "petitioner_persona"],
                condition=models.Q(state=OrgAppealState.OPEN),
                name="unique_open_org_appeal_per_petitioner",
            ),
        ]
        indexes = [
            models.Index(fields=["organization", "state"]),
        ]

    def __str__(self) -> str:
        return f"OrgAppeal({self.organization.name}: {self.title!r} state={self.state})"

    @PrunedCachedProperty
    def cached_signons(self) -> "list[OrgAppealSignon]":
        """Who has signed on, in order (#5771). Any ``OrgAppealSignon`` write drops it
        (``PopsParentRowsMixin``)."""
        return list(self.signons.select_related("member_persona"))


class OrgAppealSignon(PopsParentRowsMixin, SharedMemoryModel):
    """A member's public show of support for an open :class:`OrgAppeal` (#3293).

    Visible to org members and the petitioner — leadership sees who champions the
    ask, and the petitioner sees who to thank. One row per (appeal, member).
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("appeal", "cached_signons")]

    appeal = models.ForeignKey(
        OrgAppeal,
        on_delete=models.CASCADE,
        related_name="signons",
    )
    member_persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="org_appeal_signons",
    )
    note = models.CharField(max_length=240, blank=True, help_text="Optional short note.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["appeal", "member_persona"],
                name="unique_org_appeal_signon_per_member",
            ),
        ]

    def __str__(self) -> str:
        return f"OrgAppealSignon(appeal=#{self.appeal_id}, member=#{self.member_persona_id})"


class SocietyReputation(SharedMemoryModel):
    """
    Tracks a persona's reputation standing with a society.

    Reputation ranges from -1000 (Reviled) to +1000 (Revered). The numeric
    value is hidden from players; they see named tiers instead (e.g., "Favored",
    "Disliked").

    Only primary or established personas can have society reputations.
    Temporary disguises cannot build reputation.
    """

    persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="society_reputations",
        help_text="The persona (character identity) this reputation belongs to",
    )
    society = models.ForeignKey(
        Society,
        on_delete=models.CASCADE,
        related_name="reputations",
        help_text="The society this reputation is with",
    )
    value = models.IntegerField(
        default=0,
        validators=reputation_validators,
        help_text=f"Reputation value ({REPUTATION_MIN} to {REPUTATION_MAX})",
    )

    class Meta:
        verbose_name = "Society Reputation"
        verbose_name_plural = "Society Reputations"
        constraints = [
            models.UniqueConstraint(
                fields=["persona", "society"],
                name="unique_persona_society_reputation",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.persona.name} - {self.society.name}: {self.get_tier().display_name}"

    def clean(self) -> None:
        """
        Validate the reputation.

        Ensures that only primary or established personas can have society reputations.
        """
        super().clean()

        if self.persona_id and not self.persona.is_established_or_primary:
            raise ValidationError(
                {
                    "persona": (
                        "Only primary identities or established personas can have "
                        "society reputations."
                    )
                }
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Override save to run validation."""
        self.full_clean()
        super().save(*args, **kwargs)

    def get_tier(self) -> ReputationTier:
        """
        Get the reputation tier for the current value.

        Returns:
            The ReputationTier enum member corresponding to the current value.
        """
        return ReputationTier.from_value(self.value)


class OrganizationReputation(PopsParentRowsMixin, SharedMemoryModel):
    """
    Tracks a persona's reputation standing with an organization.

    Reputation ranges from -1000 (Reviled) to +1000 (Revered). The numeric
    value is hidden from players; they see named tiers instead (e.g., "Favored",
    "Disliked").

    Only primary or established personas can have organization reputations.
    Temporary disguises cannot build reputation.
    """

    # The persona's ``cached_organization_reputations`` list (#2731).
    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [
        ("persona", "cached_organization_reputations")
    ]

    persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="organization_reputations",
        help_text="The persona (character identity) this reputation belongs to",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="reputations",
        help_text="The organization this reputation is with",
    )
    value = models.IntegerField(
        default=0,
        validators=reputation_validators,
        help_text=f"Reputation value ({REPUTATION_MIN} to {REPUTATION_MAX})",
    )

    class Meta:
        verbose_name = "Organization Reputation"
        verbose_name_plural = "Organization Reputations"
        constraints = [
            models.UniqueConstraint(
                fields=["persona", "organization"],
                name="unique_persona_organization_reputation",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.persona.name} - {self.organization.name}: {self.get_tier().display_name}"

    def clean(self) -> None:
        """
        Validate the reputation.

        Ensures that only primary or established personas can have organization
        reputations.
        """
        super().clean()

        if self.persona_id and not self.persona.is_established_or_primary:
            raise ValidationError(
                {
                    "persona": (
                        "Only primary identities or established personas can have "
                        "organization reputations."
                    )
                }
            )

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Override save to run validation."""
        self.full_clean()
        super().save(*args, **kwargs)

    def get_tier(self) -> ReputationTier:
        """
        Get the reputation tier for the current value.

        Returns:
            The ReputationTier enum member corresponding to the current value.
        """
        return ReputationTier.from_value(self.value)


class StandingDeclaration(SharedMemoryModel):
    """An org leader's official, audited favor/disfavor declaration (#3290).

    The row is the audit trail; the actual :class:`OrganizationReputation` delta
    is applied through the existing ``bump_organization_reputation`` writer
    (``renown.py``) by ``world.societies.standing_services.declare_standing`` —
    this model never writes reputation itself. Public by design (decision 4 of
    the #3290 spec): org politics played through leader declarations are meant
    to be legible to bystanders, not hidden the way the raw reputation value is.
    """

    organization = models.ForeignKey(
        Organization,
        on_delete=models.CASCADE,
        related_name="standing_declarations",
        help_text="The organization whose standing with the target moved.",
    )
    target_persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="standing_declarations_received",
        help_text="The persona declared favored or disfavored.",
    )
    declared_by_persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="standing_declarations_made",
        help_text="The leader persona who made the declaration.",
    )
    direction = models.CharField(
        max_length=16,
        choices=StandingDirection.choices,
        help_text="Whether this declaration pushed standing toward favor or disfavor.",
    )
    delta_applied = models.IntegerField(
        help_text="The clamped delta actually applied via bump_organization_reputation.",
    )
    citation = models.TextField(
        help_text="The leader's public citation — why this declaration was made.",
    )
    game_week = models.ForeignKey(
        "arxii.GameWeek",
        on_delete=models.PROTECT,
        related_name="standing_declarations",
        help_text="IC week this declaration was made in — backs the per-(org, target) rate limit.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Standing Declaration"
        verbose_name_plural = "Standing Declarations"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "target_persona", "game_week"],
                name="unique_standing_declaration_per_org_target_week",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.declared_by_persona.name}: {self.direction} {self.target_persona.name}"


#: ``ReputationTier`` as model choices, for the tier columns of a change record.
REPUTATION_TIER_CHOICES = [(tier.value, tier.display_name) for tier in ReputationTier]


class OrganizationReputationEvent(SharedMemoryModel):
    """One recorded change to an organization's reputation of a persona (#4448, #4339).

    Written by ``bump_organization_reputation`` in the same transaction as the value
    change, so no reputation moves unrecorded: ``amount`` is the clamped delta actually
    applied, and no row is written when nothing changed. Same shape as ``NpcRegardEvent``
    (the NPC counterpart): a typed cause and, per cause, a citation to the record that
    caused it, enforced by ``clean()``. Play state, so it is resettable; the numbers are
    staff-only and a player sees the tier and a reason line.
    """

    reputation = models.ForeignKey(
        "arxii.OrganizationReputation",
        on_delete=models.CASCADE,
        related_name="events",
        help_text="The organization reputation this change moved.",
    )
    cause = models.CharField(
        max_length=24,
        choices=OrganizationReputationCause.choices,
        help_text="Typed cause - determines which citation field is required.",
    )
    amount = models.IntegerField(
        help_text="Signed change as applied, after the clamp and any reputation-gain lever.",
    )
    value_before = models.IntegerField(
        help_text="The reputation value before this change. Staff only; players see tiers.",
    )
    value_after = models.IntegerField(
        help_text="The reputation value after this change. Staff only; players see tiers.",
    )
    tier_before = models.CharField(
        max_length=16,
        choices=REPUTATION_TIER_CHOICES,
        help_text="The tier before this change.",
    )
    tier_after = models.CharField(
        max_length=16,
        choices=REPUTATION_TIER_CHOICES,
        help_text="The tier after this change.",
    )
    legend_entry = models.ForeignKey(
        "arxii.LegendEntry",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="organization_reputation_events",
        help_text="Deed named: the legend entry that named the organization.",
    )
    mission_deed = models.ForeignKey(
        "arxii.MissionDeedRecord",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="organization_reputation_events",
        help_text="Deed named: the mission deed that named the organization.",
    )
    secret = models.ForeignKey(
        "arxii.Secret",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="organization_reputation_events",
        help_text="Secret exposed or disproved: the secret. Staff only; players never see it.",
    )
    stake_resolution = models.ForeignKey(
        "arxii.StakeResolution",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="organization_reputation_events",
        help_text="Story stake resolved: the resolution branch that fired.",
    )
    standing_declaration = models.ForeignKey(
        StandingDeclaration,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="reputation_events",
        help_text="Leader declaration: the audited declaration.",
    )
    source_event = models.ForeignKey(
        "self",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="ripple_events",
        help_text="Related organization: the change this one followed.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Organization Reputation Event"
        verbose_name_plural = "Organization Reputation Events"
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["reputation", "-created_at"])]

    #: Per cause, the citation fields it may carry. A cause with fields must cite exactly
    #: one of them; a cause with none cites nothing.
    _CITATIONS: dict[str, tuple[str, ...]] = {
        OrganizationReputationCause.DEED_NAMED: ("legend_entry", "mission_deed"),
        OrganizationReputationCause.SECRET_EXPOSED: ("secret",),
        OrganizationReputationCause.SECRET_REVERSED: ("secret",),
        OrganizationReputationCause.STAKE_RESOLVED: ("stake_resolution",),
        OrganizationReputationCause.LEADER_DECLARATION: ("standing_declaration",),
        OrganizationReputationCause.RELATED_ORGANIZATION: ("source_event",),
        OrganizationReputationCause.CHARACTER_CREATION: (),
        OrganizationReputationCause.GANG_TURF: (),
        OrganizationReputationCause.STAFF_ADJUSTMENT: (),
    }
    _ALL_CITATION_FIELDS = (
        "legend_entry",
        "mission_deed",
        "secret",
        "stake_resolution",
        "standing_declaration",
        "source_event",
    )

    def clean(self) -> None:
        super().clean()
        allowed = self._CITATIONS.get(self.cause)
        if allowed is None:
            return
        set_fields = [f for f in self._ALL_CITATION_FIELDS if getattr(self, f"{f}_id")]
        disallowed = [f for f in set_fields if f not in allowed]
        if disallowed:
            msg = f"{self.get_cause_display()} cannot cite {disallowed}" + (
                f"; only {list(allowed)} are valid for it." if allowed else "."
            )
            raise ValidationError({"cause": msg})
        if allowed and len(set_fields) != 1:
            msg = f"{self.get_cause_display()} must cite exactly one of {list(allowed)}."
            raise ValidationError({"cause": msg})

    def cited(self, *, summary: bool = False) -> list[str]:
        """What this change cites, for staff: "secret #2, level 2" and the like.

        ``summary`` adds the first words of a cited secret's text, for the GM's explanation.
        Players never see any of this.
        """
        labels = []
        for field in self._ALL_CITATION_FIELDS:
            if not getattr(self, f"{field}_id"):
                continue
            label = f"{field.replace('_', ' ')} #{getattr(self, f'{field}_id')}"
            if field == "secret":  # noqa: STRING_LITERAL - a citation field name
                label += f", level {self.secret.level}"
                if summary:
                    label += f": {' '.join(self.secret.content.split())[:60]}"
            elif field == "legend_entry" and summary:  # noqa: STRING_LITERAL - a field name
                label += f": {self.legend_entry.title}"
            elif field == "mission_deed" and summary:  # noqa: STRING_LITERAL - a field name
                label += f": {self.mission_deed.instance.template.name}"
            elif field == "source_event":  # noqa: STRING_LITERAL - a citation field name
                label = self._source_label()
            labels.append(label)
        return labels

    def _relation_to_source(self) -> "OrganizationRelation | None":
        """The authored relation this ripple followed, when it still exists."""
        return OrganizationRelation.objects.filter(
            organization=self.reputation.organization,
            toward=self.source_event.reputation.organization,
        ).first()

    def ripple_move(self) -> str:
        """A related-organization change as the GM reads it: its size and share of the source."""
        other = self.source_event.reputation.organization.name
        possessive = f"{other}'" if other.endswith("s") else f"{other}'s"
        relation = self._relation_to_source()
        share = (
            f"{relation.share_percent}% of {possessive} {self.source_event.amount:+d}, "
            f"{relation.get_kind_display().lower()}"
            if relation
            else f"{possessive} {self.source_event.amount:+d}"
        )
        return (
            f"{self.get_cause_display().lower()}, {self.amount:+d} ({share}), "
            f"{self.tier_before.title()} to {self.tier_after.title()}"
        )

    def ripple_source(self) -> str:
        """The change this ripple followed, with what caused it, for the GM."""
        source = self.source_event
        cited = f" ({', '.join(source.cited(summary=True))})" if source.cited() else ""
        return (
            f"Source: {source.get_cause_display().lower()}{cited} moved "
            f"{source.reputation.organization.name} by {source.amount:+d}, "
            f"{source.tier_before.title()} to {source.tier_after.title()}"
        )

    def _source_label(self) -> str:
        """A related-organization change, for staff: whose change it followed, and the share."""
        source = self.source_event
        other = source.reputation.organization
        relation = OrganizationRelation.objects.filter(
            organization=self.reputation.organization, toward=other
        ).first()
        share = (
            f", {relation.get_kind_display().lower()} {relation.share_percent}%" if relation else ""
        )
        return (
            f"{other.name} moved {source.amount:+d} by {source.get_cause_display().lower()}"
            f" ({source.tier_before.title()} to {source.tier_after.title()}{share})"
        )

    def __str__(self) -> str:
        return (
            f"OrganizationReputationEvent({self.get_cause_display()}, {self.amount:+d}) "
            f"on reputation {self.reputation_id}"
        )


class OrganizationReputationReasonLine(SharedMemoryModel):
    """The reason line a player reads for one cause of a reputation change (#4448).

    Staff-authored copy, one row per cause in ``REASON_LINE_CAUSES``; until a row has
    text the line reads the bracketed placeholder. The text may carry ``{tier}`` (the
    tier after the change), ``{title}`` (the deed or story the change cites) and
    ``{organization}`` (the other organization, for a related-organization change).
    It never names a secret or whoever spread it.
    """

    cause = models.CharField(
        max_length=24,
        unique=True,
        choices=OrganizationReputationCause.choices,
        help_text="The cause of reputation change this line explains.",
    )
    text = models.TextField(
        blank=True,
        help_text=(
            "The line the player reads. Tokens: {tier} (the tier after the change), "
            "{title} (the deed or story title), {organization} (the other organization), "
            "{other_tier} (that organization's tier after its own change). "
            "Blank = the bracketed placeholder."
        ),
    )

    class Meta:
        verbose_name = "Organization Reputation Reason Line"
        verbose_name_plural = "Organization Reputation Reason Lines"
        ordering = ["cause"]

    def __str__(self) -> str:
        return f"Reason line: {self.get_cause_display()}"


class NamedOrganization(SharedMemoryModel):
    """An organization an authored act names as harmed or helped (#4473, #4339).

    Authors name organizations where the deed is defined: on a mission's renown award
    (``mission_award``) or on a story consequence's LEGEND_AWARD effect
    (``consequence_effect``). One table with exactly one owner, as ``FactionRule`` does.
    When the award fires the organization reacts through ``bump_organization_reputation``;
    a harmed row marked ``only_if_exposed`` reacts only if the act is exposed.
    A mission row's size comes from the award's magnitude
    (``RenownMagnitudeAward.named_organization_award``); a consequence row carries its own
    ``base_amount``, scaled by the outcome tier.
    """

    mission_award = models.ForeignKey(
        "arxii.MissionRenownAward",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="named_organizations",
        help_text="The mission renown award that names this organization.",
    )
    consequence_effect = models.ForeignKey(
        "arxii.ConsequenceEffect",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="named_organizations",
        help_text="The LEGEND_AWARD consequence effect that names this organization.",
    )
    organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.CASCADE,
        related_name="named_by_acts",
        help_text="The organization the act names.",
    )
    role = models.CharField(
        max_length=8,
        choices=NamedOrganizationRole.choices,
        help_text=(
            "Harmed lowers the organization's reputation of the award holder; helped raises it."
        ),
    )
    only_if_exposed = models.BooleanField(
        default=False,
        help_text=(
            "Harmed rows only. The organization reacts only if the act is exposed: it is "
            "recorded as a victim on a secret about the award holder. A helped organization "
            "that does not know about the help has nothing to react to."
        ),
    )
    base_amount = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "Consequence rows only (required there): the size of the reaction before the "
            "outcome tier and the organization's principles adjust it. A mission row is "
            "sized by its award's magnitude instead."
        ),
    )

    class Meta:
        verbose_name = "Named Organization"
        verbose_name_plural = "Named Organizations"
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(mission_award__isnull=False, consequence_effect__isnull=True)
                    | models.Q(mission_award__isnull=True, consequence_effect__isnull=False)
                ),
                name="named_organization_one_owner",
            ),
            models.CheckConstraint(
                condition=~models.Q(only_if_exposed=True, role=NamedOrganizationRole.HELPED),
                name="named_organization_only_if_exposed_is_harmed",
            ),
            models.CheckConstraint(
                condition=models.Q(consequence_effect__isnull=True)
                | models.Q(base_amount__isnull=False),
                name="named_organization_consequence_has_base",
            ),
            models.UniqueConstraint(
                fields=["mission_award", "organization"],
                condition=models.Q(mission_award__isnull=False),
                name="unique_named_organization_per_mission_award",
            ),
            models.UniqueConstraint(
                fields=["consequence_effect", "organization"],
                condition=models.Q(consequence_effect__isnull=False),
                name="unique_named_organization_per_consequence_effect",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_role_display()} {self.organization}"

    @property
    def owner(self) -> object:
        """The mission award or consequence effect this row belongs to."""
        return self.mission_award or self.consequence_effect

    def clean(self) -> None:
        super().clean()
        if (self.mission_award_id is None) == (self.consequence_effect_id is None):
            msg = "A named organization belongs to exactly one mission award or consequence effect."
            raise ValidationError(msg)
        errors: dict[str, str] = {}
        if self.only_if_exposed and self.role == NamedOrganizationRole.HELPED:
            errors["only_if_exposed"] = (
                "Only a harmed organization can react only if exposed; an organization that "
                "does not know about the help has nothing to react to."
            )
        if self.consequence_effect_id is not None:
            if not self.base_amount:
                errors["base_amount"] = "A consequence row needs a base amount above zero."
            if self.consequence_effect.effect_type != EffectType.LEGEND_AWARD:
                errors["consequence_effect"] = "Only a LEGEND_AWARD effect can name organizations."
        elif self.base_amount is not None:
            errors["base_amount"] = (
                "A mission row is sized by its award's magnitude; leave the base amount blank."
            )
        if errors:
            raise ValidationError(errors)


class DeedOrganization(SharedMemoryModel):
    """An organization a recorded deed named as harmed or helped (#4473, #4339).

    Written when an award that carries ``NamedOrganization`` rows fires, whether or not the
    organization reacted at once (a contained or covert act records it here and reacts only
    if exposed). A scene or story deed is a ``LegendEntry``; a mission deed is a
    ``MissionDeedRecord`` (a mission award with no risk mints no legend entry, so the deed
    record is what exists). The contained-secret copy reads the harmed rows, and staff
    read them to see which organizations an act named.
    """

    legend_entry = models.ForeignKey(
        "arxii.LegendEntry",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="named_organizations",
        help_text="The scene or story deed that named the organization.",
    )
    mission_deed = models.ForeignKey(
        "arxii.MissionDeedRecord",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="named_organizations",
        help_text="The mission deed that named the organization.",
    )
    organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.CASCADE,
        related_name="named_in_deeds",
        help_text="The organization the deed named.",
    )
    role = models.CharField(
        max_length=8,
        choices=NamedOrganizationRole.choices,
        help_text="Whether the deed harmed or helped the organization.",
    )

    class Meta:
        verbose_name = "Deed Organization"
        verbose_name_plural = "Deed Organizations"
        ordering = ["pk"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(legend_entry__isnull=False, mission_deed__isnull=True)
                    | models.Q(legend_entry__isnull=True, mission_deed__isnull=False)
                ),
                name="deed_organization_one_owner",
            ),
            models.UniqueConstraint(
                fields=["legend_entry", "organization"],
                condition=models.Q(legend_entry__isnull=False),
                name="unique_deed_organization_per_legend_entry",
            ),
            models.UniqueConstraint(
                fields=["mission_deed", "organization"],
                condition=models.Q(mission_deed__isnull=False),
                name="unique_deed_organization_per_mission_deed",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_role_display()} {self.organization}"


class OrganizationRelation(SharedMemoryModel):
    """One organization's opinion of a character follows another's (#4473, #4339).

    Staff author these ahead of play on the Organization admin page: ``organization``
    reacts to changes in ``toward``'s reputation of a character, by ``share_percent`` of
    the change, the same way for an ally and the opposite way for a rival. A row is
    one-directional ([F] can be [D]'s rival without [D] caring about [F]). The ripple goes
    one step only and follows changes from play, never a character-creation seed or a staff
    adjustment (``constants.NON_RIPPLING_CAUSES``). Not ``OrgPact``: pacts are player
    diplomacy made and broken in play, and a pact has no rival counterpart.
    """

    organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.CASCADE,
        related_name="relations_toward",
        help_text="The organization that reacts.",
    )
    toward = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.CASCADE,
        related_name="followed_by",
        help_text="The organization whose change this one follows.",
    )
    kind = models.CharField(
        max_length=8,
        choices=OrganizationRelationKind.choices,
        help_text="Ally moves the same way as the other organization; rival the opposite way.",
    )
    share_percent = models.PositiveSmallIntegerField(
        default=ORGANIZATION_RELATION_SHARE_DEFAULT,
        validators=[
            MinValueValidator(ORGANIZATION_RELATION_SHARE_MIN),
            MaxValueValidator(ORGANIZATION_RELATION_SHARE_MAX),
        ],
        help_text=(
            "How much of the other organization's change this one follows, in percent "
            f"({ORGANIZATION_RELATION_SHARE_MIN} to {ORGANIZATION_RELATION_SHARE_MAX})."
        ),
    )

    class Meta:
        verbose_name = "Organization Relation"
        verbose_name_plural = "Organization Relations"
        ordering = ["organization", "toward"]
        constraints = [
            models.UniqueConstraint(
                fields=["organization", "toward"], name="unique_organization_relation_pair"
            ),
            models.CheckConstraint(
                condition=~models.Q(organization=models.F("toward")),
                name="organization_relation_distinct_organizations",
            ),
            models.CheckConstraint(
                condition=models.Q(
                    share_percent__gte=ORGANIZATION_RELATION_SHARE_MIN,
                    share_percent__lte=ORGANIZATION_RELATION_SHARE_MAX,
                ),
                name="organization_relation_share_in_range",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"{self.organization} reacts to {self.toward} "
            f"({self.get_kind_display().lower()}, {self.share_percent}%)"
        )

    def clean(self) -> None:
        super().clean()
        if self.organization_id is not None and self.organization_id == self.toward_id:
            msg = "An organization cannot react to itself."
            raise ValidationError(msg)


class LegendSourceType(NaturalKeyMixin, SharedMemoryModel):
    """
    Categorization of what generates legend.

    LegendSourceType defines the different categories of activities or events
    that can generate legend for characters (e.g., combat, story completion,
    discoveries).
    """

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Unique name for this legend source type",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of what this source type represents",
    )
    display_order = models.PositiveIntegerField(
        default=0,
        help_text="Order for display in lists (lower = first)",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this source type is currently available",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class SpreadingConfig(SharedMemoryModel):
    """
    Server-wide configuration for legend spreading mechanics.

    This is a singleton model (pk=1) that stores global configuration
    for how legend spreads work across the game.
    """

    objects = ArxSharedMemoryManager()

    default_spread_multiplier = models.PositiveIntegerField(
        default=9,
        help_text="Default spread multiplier for new deeds. Total legend can reach "
        "base_value * (1 + multiplier). With default 9, a deed worth 10 can reach 100.",
    )
    base_audience_factor = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("1.0"),
        help_text="Base factor applied to audience calculations for spreading",
    )
    spread_assist_fraction = models.DecimalField(
        max_digits=4,
        decimal_places=2,
        default=Decimal("0.10"),
        help_text=(
            "Bonus spread per PC acclaim of a telling (#915), as a fraction of "
            "the original telling's value. PC assists are deliberately minor; "
            "the NPC traffic band stays the primary spread vector."
        ),
    )
    spread_assist_per_scene_cap = models.PositiveIntegerField(
        default=0,
        help_text=(
            "Hard cap on the total spread-assist bonus from one telling (#915). "
            "0 = no separate cap (still clamped by the deed's remaining capacity)."
        ),
    )

    class Meta:
        verbose_name = "Spreading Configuration"
        verbose_name_plural = "Spreading Configuration"

    @classmethod
    def get_active_config(cls) -> "SpreadingConfig":
        """
        Get or create the singleton spreading configuration.

        Returns:
            The active SpreadingConfig instance (pk=1).
        """
        config = cls.objects.cached_singleton()
        if config is None:
            config, _created = cls.objects.get_or_create(pk=1)
        return config

    def __str__(self) -> str:
        return (
            f"SpreadingConfig(cap_multiplier={self.default_spread_multiplier}, "
            f"audience_factor={self.base_audience_factor})"
        )


class AssociationConfig(SharedMemoryModel):
    """Singleton (pk=1): when the world sees a persona as tied to an organization (#4361).

    Read by the ``associated_with_org`` and ``associated_with_society`` predicate leaves.
    Association is perception, not formal membership: a current member, a former member
    for a while after leaving, an exile always, kin of a family house, and someone who
    has lately run several missions for the organization's people. Covert organizations
    never count. The numbers here are example tuning.
    """

    former_member_years = models.PositiveSmallIntegerField(
        default=2,
        help_text="In-game years a member who left is still seen as tied to the organization.",
    )
    work_missions = models.PositiveSmallIntegerField(
        default=3,
        validators=[MinValueValidator(1)],
        help_text="Completed missions for an organization's people that make a steady tie.",
    )
    work_days = models.PositiveSmallIntegerField(
        default=90,
        validators=[MinValueValidator(1)],
        help_text="In-game days back that those missions are counted over.",
    )

    objects = ArxSharedMemoryManager()

    class Meta:
        verbose_name = "Association settings"
        verbose_name_plural = "Association settings"

    @classmethod
    def load(cls) -> "AssociationConfig":
        """Fetch (or lazily create) the singleton row."""
        config = cls.objects.cached_singleton()
        if config is None:
            config, _created = cls.objects.get_or_create(pk=1)
        return config

    def __str__(self) -> str:
        return "Association settings"


class SpreadAssistTarget(SharedMemoryModel):
    """Links a SPREAD_ASSIST reaction window to the deed it can boost (#915).

    Written when a telling opens its reaction window — the generic
    ReactionWindow can't carry kind-specific data, so this is the per-kind
    "settlement target" (the SceneEntryEndorsement pattern). At scene close the
    SPREAD_ASSIST handler reads it to size the bonus spread (a fraction of
    ``original_value`` per acclaim) and reward the acclaiming reactors.
    """

    window = models.OneToOneField(
        "arxii.ReactionWindow",
        on_delete=models.CASCADE,
        related_name="spread_assist_target",
    )
    legend_entry = models.ForeignKey(
        "arxii.LegendEntry",
        on_delete=models.CASCADE,
        related_name="spread_assist_targets",
        help_text="The deed the telling spread; acclaim adds a minor bonus to it.",
    )
    original_value = models.PositiveIntegerField(
        help_text="The telling's own spread value; the bonus is a fraction of this.",
    )

    def __str__(self) -> str:
        return f"SpreadAssistTarget(window={self.window_id}, deed={self.legend_entry_id})"


class AbstractLegendRecord(SharedMemoryModel):
    """Abstract base for shared fields between LegendEvent and LegendEntry."""

    title = models.CharField(
        max_length=200,
        help_text="Short name for this legend record",
    )
    description = models.TextField(
        blank=True,
        help_text="Description of what happened",
    )
    base_value = models.PositiveIntegerField(
        default=0,
        help_text="Base legend value",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        abstract = True


class LegendEvent(AbstractLegendRecord):
    """
    A specific event that generated legend for participants.

    LegendEvent represents a notable occurrence (combat, story beat, discovery)
    that can award legend to one or more characters. Individual awards are
    tracked via LegendEntry instances linked back to this event.
    """

    source_type = models.ForeignKey(
        LegendSourceType,
        on_delete=models.PROTECT,
        related_name="events",
        help_text="The category of this legend-generating event",
    )
    scene = models.ForeignKey(
        SCENE_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="legend_events",
        help_text="The scene where this event occurred, if any",
    )
    story = models.ForeignKey(
        "arxii.Story",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="legend_events",
        help_text="The story this event is part of, if any",
    )
    created_by = models.ForeignKey(
        "accounts.AccountDB",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="created_legend_events",
        help_text="The account that created this event",
    )

    def __str__(self) -> str:
        return self.title


class LegendEntry(AbstractLegendRecord):
    """
    A deed or accomplishment that earns legend for a persona.

    LegendEntry represents a notable achievement that a character has performed
    under a specific identity (persona). The entry has a base legend value that
    can be increased through spreading/embellishing the tale.

    Legend Calculation:
    - Entry total = base_value + sum of all spreads' value_added
    - Persona total = sum of all entries' totals
    - Character total (for Path advancement) = sum of all personas' totals
    """

    persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="legend_entries",
        help_text="The persona (identity) that earned this legend",
    )
    source_note = models.TextField(
        blank=True,
        help_text="Freeform placeholder for source (until mission/event models exist)",
    )
    location_note = models.TextField(
        blank=True,
        help_text="Freeform placeholder for location (until grid exists)",
    )
    event = models.ForeignKey(
        LegendEvent,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="deeds",
        help_text="The legend event that generated this entry, if any",
    )
    source_type = models.ForeignKey(
        LegendSourceType,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="deeds",
        help_text="The category of this deed's source",
    )
    scene = models.ForeignKey(
        SCENE_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="legend_entries",
        help_text="The scene where this deed occurred, if any",
    )
    story = models.ForeignKey(
        "arxii.Story",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="legend_entries",
        help_text="The story this deed is part of, if any",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this entry contributes to legend totals",
    )
    # #3463 — the deed's STATION: min(earner class level, threat level) at
    # settlement. 0 means "no station", which is what every deed minted
    # outside a jeopardy-bearing stakes contract carries, and it satisfies no
    # LegendRequirement band at any level. So this one column is both the
    # peril gate ("could this have killed you") and the staleness gate ("was
    # this recent enough to qualify you for the step you're taking").
    # Deliberately NOT reach — reach is Renown's axis (see ADR-0249).
    earned_at_level = models.PositiveSmallIntegerField(
        default=0,
        db_index=True,
        help_text=(
            "Station this deed was won at: min(earner level, threat level). "
            "0 = no station (minted outside a perilous stakes contract); such a "
            "deed still counts for fame and spread but qualifies no advancement."
        ),
    )
    original_base_value = models.PositiveIntegerField(
        default=0,
        db_default=0,
        help_text=(
            "The value this deed was minted at (#4599). Honors raise base_value up to "
            "double this. Set when the deed is minted, except that a deed an honor "
            "establishes takes its event's value. A staff edit of base_value does not "
            "move the cap."
        ),
    )
    updated_at = models.DateTimeField(auto_now=True)
    spread_multiplier = models.PositiveIntegerField(
        default=9,
        help_text="How many times the base_value can be added via spreading. "
        "Total legend = base_value + up to (base_value * spread_multiplier).",
    )
    societies_aware = models.ManyToManyField(
        Society,
        blank=True,
        related_name="known_legend_entries",
        help_text="Which societies know about this deed",
    )
    # #737: Archetypes attached at fire-time so spread (and other
    # awareness-extension paths) can re-fire archetype-dot-product
    # reputation deltas for societies that become newly-aware later.
    # Without this M2M, the archetype vector is lost after the original
    # fire_renown_award call and spread can only widen awareness, not
    # propagate the moral reading the original deed carried.
    archetypes = models.ManyToManyField(
        "arxii.PhilosophicalArchetype",
        blank=True,
        related_name="legend_entries",
        help_text=(
            "Philosophical archetypes attached to this deed at fire time. "
            "Used by spread-awareness extension to re-fire per-society "
            "reputation deltas when new societies become aware."
        ),
    )
    cached_archetypes = SharedRows("archetypes")

    class Meta:
        verbose_name = "Legend Entry"
        verbose_name_plural = "Legend Entries"

    def __str__(self) -> str:
        return f"{self.persona.name}: {self.title}"

    @PrunedCachedProperty
    def cached_honors(self) -> "list[LegendHonor]":
        """The honors paid to this deed, newest first (#5771). Any ``LegendHonor`` write
        drops it (``PopsParentRowsMixin``)."""
        return list(self.honors.select_related("honorer", "journal_entry"))

    @property
    def max_spread(self) -> int:
        """Calculate the maximum total spread value for this entry."""
        return self.base_value * self.spread_multiplier

    @property
    def spread_value(self) -> int:
        """Calculate the current total spread value from all spreads."""
        result = self.spreads.aggregate(total=models.Sum("value_added"))["total"]
        return result or 0

    @property
    def remaining_spread_capacity(self) -> int:
        """Calculate how much more spread value can be added."""
        return max(0, self.max_spread - self.spread_value)

    def get_total_value(self) -> int:
        """
        Calculate the total legend value for this entry.

        Returns 0 if the entry is inactive. Otherwise returns the base_value
        plus the sum of all value_added from spreads.

        Returns:
            Total legend value (base + all spreads), or 0 if inactive.
        """
        if not self.is_active:
            return 0
        return self.base_value + self.spread_value

    @property
    def is_common_knowledge(self) -> bool:
        """A tale that has grown to 5× its base belongs to everyone (#902).

        Computed, never stored — the gate moves with the spreads. Inactive
        deeds are never common knowledge (total is 0), nor are zero-base
        deeds (nothing to multiply).
        """
        if self.base_value <= 0:
            return False
        return self.get_total_value() >= COMMON_KNOWLEDGE_MULTIPLIER * self.base_value


class LegendSpread(SharedMemoryModel):
    """
    An instance of spreading or embellishing a legendary deed.

    LegendSpread represents when someone tells or retells a legend entry,
    potentially adding to its legend value through embellishment. Each spread
    tracks who spread it, how, and which societies heard this version.
    """

    legend_entry = models.ForeignKey(
        LegendEntry,
        on_delete=models.CASCADE,
        related_name="spreads",
        help_text="The legend entry being spread",
    )
    spreader_persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="legend_spreads",
        help_text="The persona (identity) that spread this legend",
    )
    value_added = models.PositiveIntegerField(
        default=0,
        help_text="How much legend this spread contributed",
    )
    description = models.TextField(
        blank=True,
        help_text="The embellished version / how they told it",
    )
    method = models.TextField(
        blank=True,
        help_text="How it was spread (e.g., bard song, tavern gossip, pamphlet)",
    )
    skill = models.ForeignKey(
        "arxii.Skill",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="legend_spreads",
        help_text="The skill used for this spread, if any",
    )
    audience_factor = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        default=Decimal("1.0"),
        help_text="Multiplier based on audience size/quality",
    )
    scene = models.ForeignKey(
        SCENE_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="legend_spreads",
        help_text="The scene where this spread occurred, if any",
    )
    societies_reached = models.ManyToManyField(
        Society,
        blank=True,
        related_name="heard_legend_spreads",
        help_text="Which societies heard this version",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Legend Spread"
        verbose_name_plural = "Legend Spreads"

    def __str__(self) -> str:
        return f"{self.spreader_persona.name} spread: {self.legend_entry.title}"


class LegendDeedStory(SharedMemoryModel):
    """
    A player-written account of a legendary deed.

    Each persona (via their author identity) can write one account per deed,
    providing their perspective on what happened.
    """

    deed = models.ForeignKey(
        LegendEntry,
        on_delete=models.CASCADE,
        related_name="deed_stories",
        help_text="The legend entry this story is about",
    )
    author = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="legend_stories_written",
        help_text="The persona that wrote this account",
    )
    text = models.TextField(
        help_text="The player-written account of the deed",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Legend Deed Story"
        verbose_name_plural = "Legend Deed Stories"
        constraints = [
            models.UniqueConstraint(
                fields=["deed", "author"],
                name="unique_deed_story_per_author",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.author.name}'s account of: {self.deed.title}"


class RenownMagnitudeAward(SharedMemoryModel):
    """Staff-authored fame + prestige per RenownMagnitude tier (#3463).

    Replaces the ``MAGNITUDE_FAME_AWARDS`` / ``MAGNITUDE_PRESTIGE_AWARDS``
    Python dicts, which were labelled "admin-tunable" while needing a deploy to
    change. Follows the pattern ``checks.OutcomeTierAward`` already documents:
    "a staff-tunable DB row per canonical outcome tier, instead of a bespoke
    Python threshold re-derivation".

    The constants survive as the fallback for a tier with no row authored yet,
    so an empty table behaves exactly as before rather than paying nothing.
    """

    magnitude = models.CharField(
        max_length=20,
        choices=RenownMagnitude.choices,
        unique=True,
    )
    fame_award = models.PositiveIntegerField(
        help_text="Fame buffer bump for an event of this magnitude.",
    )
    prestige_award = models.PositiveIntegerField(
        help_text="Permanent prestige-from-deeds increment for this magnitude.",
    )
    named_organization_award = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text=(
            "The base of each named organization's reaction to a mission award of this "
            "magnitude, before the organization's principles adjust it. Blank = the default "
            "for the tier."
        ),
    )

    class Meta:
        verbose_name = "Renown Magnitude Award"
        verbose_name_plural = "Renown Magnitude Awards"
        ordering = ["magnitude"]

    def __str__(self) -> str:
        return f"RenownMagnitudeAward({self.magnitude}: {self.fame_award}f/{self.prestige_award}p)"


class LegendSettlementConfig(SharedMemoryModel):
    """Singleton tuning row for Legend settlement (#3463).

    The standout dials. (The peril floor that used to live here is gone: #4599 prices
    danger on a steep curve instead.) Held as authored rows rather
    than Python constants per Tehom's ruling (2026-08-29): lookup tables for
    all of it, constants only as defaults when a table is not defined.

    Singleton on pk=1, matching ``SpreadingConfig``'s established shape in this
    same app — this is a tuning singleton for one subsystem, not a bespoke
    model per mechanic.
    """

    standout_fraction_tenths = models.PositiveSmallIntegerField(
        default=2,
        help_text=(
            "Tenths of a participant's share that a standout contribution pays "
            "its actor on a unit that was LOST. 2 = 0.2x. Brilliance in defeat "
            "is deliberately 'much less', not a second full award."
        ),
    )
    standout_min_success_level = models.PositiveSmallIntegerField(
        default=2,
        help_text=(
            "Minimum success_level for a crucial contribution to count as a "
            "standout. Mirrors battles' STANDOUT_SUCCESS_LEVEL (ADR-0122)."
        ),
    )

    # Needed for cached_singleton(); mirrors SpreadingConfig's manager in this
    # same app, which is the shape this singleton is modelled on.
    objects = ArxSharedMemoryManager()

    class Meta:
        verbose_name = "Legend Settlement Configuration"
        verbose_name_plural = "Legend Settlement Configuration"

    @classmethod
    def get_active_config(cls) -> "LegendSettlementConfig":
        """Get or create the singleton settlement configuration (pk=1)."""
        config = cls.objects.cached_singleton()
        if config is None:
            config, _created = cls.objects.get_or_create(pk=1)
        return config

    def __str__(self) -> str:
        return f"LegendSettlementConfig(standout={self.standout_fraction_tenths / 10:.1f}x)"


class LegendSize(SharedMemoryModel):
    """One named size the Legend seam prices with (#4599, ADR-4599).

    **Role:** staff retune every size (a scope step, a severity, a stage, a fight size,
    a notable-foe result, an outcome degree) in this one table without a deploy.
    **Who reads it:** only ``world.societies.legend_settlement``. **Fallback:** a missing
    row falls back to ``LEGEND_SIZE_DEFAULTS`` (placeholders), as ``RiskCalibration``
    does, so a missing row is a stale number and never a broken settlement.
    """

    key = models.CharField(
        max_length=32,
        choices=LegendSizeKey.choices,
        unique=True,
        help_text="Which size this row sets.",
    )
    percent = models.PositiveIntegerField(
        help_text="The size as a percent of the thing it scales: 100 is the whole of it.",
    )

    class Meta:
        ordering = ["key"]
        verbose_name = "Legend Size"
        verbose_name_plural = "Legend Sizes"

    def __str__(self) -> str:
        return f"{self.key}: {self.percent}%"


class LegendLevelCalibration(SharedMemoryModel):
    """Per-level dials for honoring a deed and for deed-granted titles (#3466).

    One row per character level. Sibling of ``RiskCalibration``, which keys by risk
    tier as this keys by level. Authored content: **nothing in code invents these
    numbers**, and lookups are deliberately unguarded - a missing row raises so the
    admin required-content panel surfaces it, rather than a silent default quietly
    mispricing every honor. Do not add a ``try``/``except`` or a ``.first() or ...``
    fallback at any call site.
    """

    level = models.PositiveSmallIntegerField(
        unique=True,
        help_text="The character level this row prices. Level 0 is meaningful: a deed "
        "settled at station 0 was won outside a perilous stakes contract.",
    )
    honor_hares_required = models.PositiveSmallIntegerField(
        help_text="Golden Hares a character of this level surrenders to honor a deed.",
    )
    honor_value_added = models.PositiveIntegerField(
        help_text="Legend a voice at this level adds to a deed, before the event ceiling "
        "clamps it.",
    )
    deed_title_threshold = models.PositiveIntegerField(
        help_text="base_value a deed at this station must reach before it grants its "
        "earner a title.",
    )

    class Meta:
        ordering = ["level"]
        verbose_name = "Legend Level Calibration"
        verbose_name_plural = "Legend Level Calibrations"

    def __str__(self) -> str:
        return f"Level {self.level} legend calibration"


class LegendHonor(PopsParentRowsMixin, SharedMemoryModel):
    """One person's paid, written testimony to one deed (#3466).

    An honor is the record of the Rite of Honors: Golden Hares surrendered, a public
    journal written, and legend added to a deed within the ceiling its event proved.
    Distinct from ``LegendDeedStory``, which is the free account anyone may write and
    rewrite about a deed - an honor costs something and moves the number.

    Story-significant: never hard-deleted. Staff strike a farcical honor by deactivating
    its deed (``LegendEntry.is_active``), which zeroes the deed's value without
    destroying who said what.
    """

    parent_cached_rows: ClassVar[list[tuple[str, str]]] = [("deed", "cached_honors")]

    deed = models.ForeignKey(LegendEntry, on_delete=models.CASCADE, related_name="honors")
    # PROTECT (unlike sibling persona FKs LegendSpread.spreader_persona / LegendDeedStory.author,
    # both CASCADE): story-significant per the class docstring, so a persona delete must not
    # silently erase who spoke an honor.
    honorer = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.PROTECT,
        related_name="honors_given",
        help_text="The face that spoke. The journal is authored by their sheet, so an "
        "honor is never anonymous.",
    )
    journal_entry = models.ForeignKey(
        "arxii.JournalEntry",
        on_delete=models.PROTECT,
        related_name="legend_honors",
        help_text="The public journal written as part of the rite.",
    )
    deed_story = models.ForeignKey(
        "arxii.LegendDeedStory",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="legend_honors",
        help_text="The mirrored account on the deed. Nullable: the author may later "
        "rewrite or remove it through the ordinary deed-story surface.",
    )
    hares = models.ManyToManyField(
        "arxii.FavorTokenDetails",
        related_name="honors",
        blank=True,
        help_text="The Golden Hares surrendered, kept for provenance.",
    )
    hares_spent = models.PositiveSmallIntegerField(
        help_text="Denormalized count of hares, so a deed page does not query the M2M "
        "once per honor.",
    )
    value_added = models.PositiveIntegerField(
        help_text="Legend this voice actually contributed, after the event ceiling "
        "clamped it. May be less than the calibration row's value.",
    )
    established_deed = models.BooleanField(
        default=False,
        help_text="True when this honor is the one that created the deed.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Legend Honor"
        verbose_name_plural = "Legend Honors"
        constraints = [
            models.UniqueConstraint(fields=["deed", "honorer"], name="unique_honor_per_honorer"),
        ]

    def __str__(self) -> str:
        return f"{self.honorer} honors {self.deed}"


class LegendContribution(SharedMemoryModel):
    """What one character actually did during a staked unit (#3463).

    **Why this exists:** Legend settles at the end of a story unit from a record
    of what each character did across it, not at the moment of each act. Nothing
    else persists that record outside `Battle` — `CheckResult`
    (`world.checks.types`) is a dataclass, so a scene or mission check leaves no
    trace of who rolled what for which objective. This is that trace.

    **Who writes it:** the `action.run()` seam, for every check resolved while a
    stakes contract is open on the running beat.

    **Who reads it:** `world.societies.legend_settlement.settle_legend_for`, which
    pays the shared deed on objectives held and pays standout contributors a
    smaller solo deed even when the unit was lost (generalizing ADR-0122's battle
    standout pass).

    ``success_level`` is **server-only** and must never be serialized to another
    player — it exposes how good someone is. Mirrors the ``ConsiderReading``
    precedent in ``world.combat.models``.
    """

    character_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="legend_contributions",
        help_text="Who acted.",
    )
    activation = models.ForeignKey(
        "arxii.StakeContractActivation",
        on_delete=models.CASCADE,
        related_name="legend_contributions",
        help_text="The staked unit being settled; the contribution dies with it.",
    )
    check_type = models.ForeignKey(
        "arxii.CheckType",
        on_delete=models.PROTECT,
        related_name="legend_contributions",
        help_text="What kind of thing they did.",
    )
    stake = models.ForeignKey(
        "arxii.Stake",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="legend_contributions",
        help_text="Which objective this served; null when the act served the beat at large.",
    )
    success_level = models.SmallIntegerField(
        help_text="The check's success_level (-10 to +10). SERVER-ONLY — never serialize.",
    )
    was_crucial = models.BooleanField(
        default=False,
        help_text=(
            "Derived at write time from the served stake's severity, never authored "
            "per row. Crucial contributions carry the standout pass."
        ),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Legend Contribution"
        verbose_name_plural = "Legend Contributions"
        ordering = ["-created_at"]
        indexes = [
            models.Index(
                fields=["activation", "character_sheet"],
                name="legendcontrib_activation_idx",
            ),
        ]

    def __str__(self) -> str:
        return (
            f"LegendContribution(sheet={self.character_sheet_id}, "
            f"activation={self.activation_id}, sl={self.success_level})"
        )


class LegendRecognitionRule(SharedMemoryModel):
    """Staff-authored rule for a causal recognition label (#3914).

    A rule is deliberately narrower than a settlement threshold.  Evidence must
    be written by an explicit causal source and may then be attached to the
    ordinary shared deed without changing its value.
    """

    key = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    source_kind = models.CharField(
        max_length=32,
        help_text="Authored evidence source kind (stake, rescue, break_bar).",
    )
    subject_label_contains = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="Optional authored stake label fragment required for objective evidence.",
    )
    minimum_success_level = models.SmallIntegerField(
        default=0,
        help_text="Minimum recorded check result for check-backed evidence.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["key"]

    def __str__(self) -> str:
        return self.key


class LegendRecognitionEvidence(SharedMemoryModel):
    """One explicit, successful causal act eligible for recognition (#3914).

    ``source_id`` is an opaque server-side audit pointer.  It is never emitted
    by aftermath serializers.  The uniqueness key makes retries safe while
    allowing separate causes to receive separate labels.
    """

    activation = models.ForeignKey(
        "arxii.StakeContractActivation",
        on_delete=models.CASCADE,
        related_name="legend_recognition_evidence",
    )
    actor_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="legend_recognition_evidence",
    )
    rule = models.ForeignKey(
        LegendRecognitionRule,
        on_delete=models.PROTECT,
        related_name="evidence",
    )
    source_kind = models.CharField(max_length=32)
    source_id = models.PositiveBigIntegerField()
    source_action_id = models.PositiveBigIntegerField(
        null=True,
        blank=True,
        help_text="Opaque action-row pointer for rescue evidence; server-side only.",
    )
    protected_sheet = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="protected_by_recognition_evidence",
    )
    context = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["activation", "actor_sheet", "rule", "source_kind", "source_id"],
                name="unique_causal_recognition_evidence",
            ),
        ]
        indexes = [
            models.Index(fields=["activation", "actor_sheet"]),
        ]

    def __str__(self) -> str:
        return (
            f"{self.rule.key}: sheet={self.actor_sheet_id} "
            f"source={self.source_kind}/{self.source_id}"
        )


class LegendEntryRecognition(SharedMemoryModel):
    """A zero-value causal label attached to an already minted deed (#3914)."""

    entry = models.ForeignKey(
        LegendEntry,
        on_delete=models.CASCADE,
        related_name="recognitions",
    )
    evidence = models.ForeignKey(
        LegendRecognitionEvidence,
        on_delete=models.CASCADE,
        related_name="entry_recognitions",
    )
    key = models.CharField(max_length=64)
    label = models.CharField(max_length=200)
    description = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["entry", "evidence"],
                name="unique_recognition_per_entry_evidence",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.entry_id}: {self.key}"


class PersonaDeedKnowledge(SharedMemoryModel):
    """One persona's IC knowledge of one deed (#902).

    Rows exist for the witness and heard-told vectors; the doer needs no row
    and common knowledge is computed (``LegendEntry.is_common_knowledge``).
    One row per (persona, deed) — the first vector to arrive wins; ``source``
    is provenance for the fiction, never a permission tier.
    """

    persona = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="deed_knowledge",
        help_text="The persona that knows of the deed",
    )
    deed = models.ForeignKey(
        LegendEntry,
        on_delete=models.CASCADE,
        related_name="knowledge_rows",
        help_text="The deed known of",
    )
    source = models.CharField(
        max_length=20,
        choices=DeedKnowledgeSource.choices,
        help_text="How the knowledge arrived (witnessed / heard the tale told)",
    )
    learned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Persona Deed Knowledge"
        verbose_name_plural = "Persona Deed Knowledge"
        constraints = [
            models.UniqueConstraint(
                fields=["persona", "deed"],
                name="unique_deed_knowledge_per_persona",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.persona.name} knows of: {self.deed.title} ({self.source})"


class CharacterLegendSummary(SharedMemoryModel):
    """Read-only model backed by a PostgreSQL materialized view."""

    # State-only retarget (#2608): unmanaged matview, PK-shared with the sheet —
    # no SQL change.
    character = models.OneToOneField(
        CHARACTER_SHEET_MODEL,
        on_delete=models.DO_NOTHING,
        primary_key=True,
        related_name="+",
    )
    personal_legend = models.IntegerField()

    class Meta:
        managed = False
        db_table = "societies_characterlegendsummary"


class PersonaLegendSummary(SharedMemoryModel):
    """Read-only model backed by a PostgreSQL materialized view."""

    persona = models.OneToOneField(
        PERSONA_MODEL,
        on_delete=models.DO_NOTHING,
        primary_key=True,
        related_name="+",
    )
    persona_legend = models.IntegerField()

    class Meta:
        managed = False
        db_table = "societies_personalegendsummary"


class RankingDisplay(SharedMemoryModel):
    """#676 Phase I — Diegetic ranking display: an in-world IC object
    that shows a top-N leaderboard when interacted with.

    Heralds at major society meeting places show society prestige
    rankings; Academy displays show legend rankings. Per-society
    rankings are gated by the viewer's society membership (handled at
    interact time, not here).

    The ``display_object`` is the Evennia ObjectDB the player interacts
    with. ``ranking_type`` discriminates the data source. ``scope_target``
    is the FK to the scope (which society for SOCIETY_PRESTIGE rankings,
    null for global Legend rankings).
    """

    class RankingType(models.TextChoices):
        SOCIETY_PRESTIGE = "society_prestige", "Society Prestige"
        ACADEMY_LEGEND = "academy_legend", "Academy Legend"
        FASHION = "society_fashion", "Society Fashion"

    # noqa: OBJECTDB_FIELD
    # ObjectDB by design (#2608): a diegetic prop (herald/plaque/board), never a
    # character.
    display_object = models.OneToOneField(
        "objects.ObjectDB",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="ranking_display",
        help_text=(
            "The Evennia object (a herald, plaque, board) players "
            "interact with to view the ranking."
        ),
    )
    ranking_type = models.CharField(
        max_length=30,
        choices=RankingType.choices,
        db_index=True,
    )
    scope_society = models.ForeignKey(
        "arxii.Society",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="ranking_displays",
        help_text=(
            "Society this display is scoped to. Required for "
            "SOCIETY_PRESTIGE; null for ACADEMY_LEGEND (global)."
        ),
    )
    top_n = models.PositiveIntegerField(
        default=10,
        help_text="How many entries to show.",
    )

    class Meta:
        constraints = [
            # SOCIETY_PRESTIGE and FASHION rankings must scope to a specific
            # society; ACADEMY_LEGEND rankings are global (society must be null).
            models.CheckConstraint(
                check=(
                    models.Q(
                        ranking_type="society_prestige",
                        scope_society__isnull=False,
                    )
                    | models.Q(
                        ranking_type="academy_legend",
                        scope_society__isnull=True,
                    )
                    | models.Q(
                        ranking_type="society_fashion",
                        scope_society__isnull=False,
                    )
                ),
                name="societies_ranking_display_scope_matches_type",
            ),
        ]

    def __str__(self) -> str:
        scope = self.scope_society.name if self.scope_society else "global"
        return f"{self.get_ranking_type_display()} @ {scope}"


class RankingBandLabel(SharedMemoryModel):
    """#761 — qualitative label for a band of ranking positions.

    The diegetic boards never show raw numbers (hidden-mechanics rule);
    instead each rank position falls into an authored band ("among the
    most renowned", "a rising name"). Per-society rows let cultures speak
    rank differently; ``society=null`` rows are the global/default set,
    used by ACADEMY_LEGEND boards and as the fallback when a society has
    authored none. Admin-editable per the flavor-text rule; with no
    authored bands a board renders ordered names with no label at all.
    """

    society = models.ForeignKey(
        Society,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="ranking_band_labels",
        help_text="Null = the global/default label set (Academy boards + fallback).",
    )
    rank_min = models.PositiveSmallIntegerField(
        help_text="First rank position (1-based, inclusive) this label covers.",
    )
    rank_max = models.PositiveSmallIntegerField(
        help_text="Last rank position (inclusive) this label covers.",
    )
    label = models.CharField(
        max_length=200,
        help_text="The qualitative phrase rendered beside names in this band.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                check=models.Q(rank_min__lte=models.F("rank_max")),
                name="societies_band_label_min_lte_max",
            ),
        ]

    def __str__(self) -> str:
        scope = self.society.name if self.society_id else "global"
        return f"[{scope}] ranks {self.rank_min}-{self.rank_max}: {self.label[:40]}"


class CovenantLegendCredit(SharedMemoryModel):
    """Per-deed-per-covenant credit row. Snapshotted at LegendEntry creation
    from the persona's currently-engaged covenants. The covenant's total
    derives by summing base_value + spreads across these rows.
    """

    entry = models.ForeignKey(
        LegendEntry,
        on_delete=models.CASCADE,
        related_name="covenant_credits",
    )
    covenant = models.ForeignKey(
        "arxii.Covenant",
        on_delete=models.PROTECT,
        related_name="legend_credits",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["entry", "covenant"],
                name="societies_credit_unique_per_entry_covenant",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.entry} → {self.covenant}"


class CovenantLegendSummary(SharedMemoryModel):
    """Materialized view of covenant legend totals (base + spreads).

    DO NOT WRITE TO THIS MODEL DIRECTLY. Backed by SQL view refreshed by
    refresh_legend_views().
    """

    covenant = models.OneToOneField(
        "arxii.Covenant",
        on_delete=models.DO_NOTHING,
        primary_key=True,
        db_column="covenant_id",
        related_name="legend_summary",
    )
    legend_total = models.PositiveBigIntegerField()

    class Meta:
        managed = False
        db_table = "societies_covenantlegendsummary"


def refresh_legend_views() -> None:
    """Refresh all legend materialized views concurrently."""
    with connection.cursor() as cursor:
        cursor.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY societies_characterlegendsummary")
        cursor.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY societies_personalegendsummary")
        cursor.execute("REFRESH MATERIALIZED VIEW CONCURRENTLY societies_covenantlegendsummary")


# ---------------------------------------------------------------------------
# Renown system (#676 Phase B)
# ---------------------------------------------------------------------------


class PrincipleVector(models.Model):
    """Abstract six-axis principle vector (#2842 dedup).

    The shared shape behind archetype vocabularies: each field mirrors
    ``Society.{mercy, method, status, change, allegiance, power}`` and feeds
    the renown dot-product. Typical authored range is -2..+2; ±5 allowed for
    rare extremes.
    """

    mercy_delta = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Compassion (+) ↔ Ruthlessness (-) axis contribution.",
    )
    method_delta = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Honor (+) ↔ Cunning (-) axis contribution.",
    )
    status_delta = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Humility (+) ↔ Ambition (-) axis contribution.",
    )
    change_delta = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Progress (+) ↔ Tradition (-) axis contribution.",
    )
    allegiance_delta = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Independence (+) ↔ Loyalty (-) axis contribution.",
    )
    power_delta = models.IntegerField(
        default=0,
        validators=principle_validators,
        help_text="Equality (+) ↔ Hierarchy (-) axis contribution.",
    )

    class Meta:
        abstract = True


class PhilosophicalArchetype(NaturalKeyMixin, PrincipleVector, SharedMemoryModel):
    """Tag a Renown event with one or more archetypes; each contributes a
    six-axis principle vector that dot-products against affected societies'
    own principle values to produce the reputation delta.

    Admin-authored library — Heroic, Treacherous, Lawful, Reformist, Pious,
    Mercantile, etc. Multiple archetypes on an event sum their vectors.
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class StanceArchetype(NaturalKeyMixin, PrincipleVector, SharedMemoryModel):
    """A public philosophical POSITION a character may proclaim (#2842).

    Sibling of ``PhilosophicalArchetype`` (Apostate ruling): same six-axis
    vector shape (shared ``PrincipleVector`` base), but worded as stances
    someone stands FOR ("Defense of the Old Ways") rather than judgments of
    a deed ("Treacherous") — the two vocabularies grow independently.
    Mechanics read ONLY the vector; prose is display-only (ADR-0178).
    """

    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Proclamation(SharedMemoryModel):
    """A public statement appealing to a philosophy (#2842).

    The stance vector + the stored roll outcome are the ENTIRE mechanical
    content; ``prose`` is shown verbatim on the feed and never parsed.
    Aligned societies warm (scaled by the roll — a failed roll wins nobody);
    opposed ones are provoked (mitigated by success, full on failure).
    """

    issuer = models.ForeignKey(
        PERSONA_MODEL,
        on_delete=models.CASCADE,
        related_name="proclamations",
    )
    org = models.ForeignKey(
        "arxii.Organization",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="proclamations",
        help_text="Set = issued on the organization's behalf (leadership only).",
    )
    stance = models.ForeignKey(
        StanceArchetype,
        on_delete=models.PROTECT,
        related_name="proclamations",
    )
    prose = models.TextField(
        blank=True,
        default="",
        help_text="Display-only RP text. Mechanics NEVER read this (ADR-0178).",
    )
    check_outcome = models.ForeignKey(
        "arxii.CheckOutcome",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        help_text="The stored oratory roll tier that scaled the reception.",
    )
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issued_at"]

    def __str__(self) -> str:
        return f"{self.issuer.name} proclaims {self.stance.name}"


# ---------------------------------------------------------------------------
# #1891 — GANG_TURF project kind (TIERED_PERIOD, first of its kind)
# ---------------------------------------------------------------------------


class Turf(SharedMemoryModel):
    """Who holds a piece of criminal ground, and how hard (#2862, every rung #4060).

    The control state the gang-turf project machinery moves: one row per site
    worth fighting over. A site is an outdoor room (a crew's corner) or an Area
    at NEIGHBORHOOD, WARD or BARONY level (a gang's, a crime family's, a criminal
    empire's) - never a building or an indoor room, since player-built rooms
    would otherwise mint territory out of nothing (maintainer ruling,
    2026-09-29). ``grip`` is the controller's hold (0-100); pushes from rivals
    erode it and control flips when it breaks. Control is consequential: the
    site's ``StatKey.CRIME`` modifier tracks grip (guard pressure scales off
    it, and the area rollup sums every rung above a room), the site's
    CRIME_KICKUP streams re-target to the controller, and the site's
    ``income_stream`` (kind TERRITORY) is the base value of the ground itself,
    accrued from its land units (``world.societies.territory``).
    """

    area = models.OneToOneField(
        "arxii.Area",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="turf",
        help_text="The contested area: NEIGHBORHOOD, WARD or BARONY level (clean()-enforced).",
    )
    room_profile = models.OneToOneField(
        "arxii.RoomProfile",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="turf",
        help_text="The contested corner: one outdoor room, a crew's ground (clean()-enforced).",
    )
    controlling_org = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="held_turf",
        help_text="Who runs this patch; null = contested ground, nobody collects.",
    )
    grip = models.PositiveSmallIntegerField(
        default=0,
        help_text="The controller's hold, 0-100. Rival pushes erode it; control flips at 0.",
    )
    income_stream = models.OneToOneField(
        "arxii.OrgIncomeStream",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="turf",
        help_text="The TERRITORY stream that is this ground's base value (#4060).",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Turf"
        verbose_name_plural = "Turf"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(area__isnull=False, room_profile__isnull=True)
                    | models.Q(area__isnull=True, room_profile__isnull=False)
                ),
                name="societies_turf_exactly_one_site",
            ),
        ]

    def clean(self) -> None:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        from world.areas.constants import AreaLevel  # noqa: PLC0415

        super().clean()
        if (self.area_id is None) == (self.room_profile_id is None):
            msg = "Turf sits on exactly one site: an area or an outdoor room."
            raise ValidationError(msg)
        allowed = (AreaLevel.NEIGHBORHOOD, AreaLevel.WARD, AreaLevel.BARONY)
        if self.area_id and self.area.level not in allowed:
            msg = "Turf exists only at NEIGHBORHOOD, WARD or BARONY level areas."
            raise ValidationError(msg)
        if self.room_profile_id and not self.room_profile.is_outdoor:
            msg = "Turf on a room needs an outdoor room; indoor ground is never territory."
            raise ValidationError(msg)

    @property
    def site(self):
        """The Area or RoomProfile this turf sits on."""
        return self.area if self.area_id is not None else self.room_profile

    @property
    def site_name(self) -> str:
        if self.area_id is not None:
            return self.area.name
        room = self.room_profile
        return room.objectdb.key if room is not None else "nowhere"

    @property
    def rung_area(self):
        """The Area this turf reads its rung from: itself, or a room's area."""
        if self.area_id is not None:
            return self.area
        return self.room_profile.area if self.room_profile_id is not None else None

    def __str__(self) -> str:
        holder = self.controlling_org or "contested"
        return f"{self.site_name} turf ({holder}, grip {self.grip})"


class Levy(SharedMemoryModel):
    """A controller's cut of every business on the rungs below it (#4060 slice 3).

    One row per site and kind: a TAX on an area is taken by whoever owns the
    Domain there, a PROTECTION levy on an area or an outdoor room by whoever
    holds the Turf there. The row names the rung and the rate, never the
    taker, so the take follows control the way kick-up does. A business under
    both a Lord Mayor's tax and a gang's protection pays both (never
    either/or); a controller never levies its own holdings; the takes together
    never exceed the gross. Each levy's take pools in its own LEVY income
    stream on the current controller (``world.societies.levies``), and is
    collected like any other pool (ADR-0081).
    """

    area = models.ForeignKey(
        "arxii.Area",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="levies",
        help_text="The rung this levy applies at; every business under it pays.",
    )
    room_profile = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="levies",
        help_text="A crew's corner (PROTECTION only): the business on this room pays.",
    )
    kind = models.CharField(max_length=12, choices=LevyKind.choices)
    rate_pct = models.PositiveSmallIntegerField(
        default=0,
        validators=[MaxValueValidator(100)],
        help_text="Percent of a business's gross taken each cycle. 0 switches the levy off.",
    )
    active = models.BooleanField(default=True)
    income_stream = models.OneToOneField(
        "arxii.OrgIncomeStream",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="levy",
        help_text="The LEVY stream the take pools in, on the rung's current controller.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Levy"
        verbose_name_plural = "Levies"
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(area__isnull=False, room_profile__isnull=True)
                    | models.Q(area__isnull=True, room_profile__isnull=False)
                ),
                name="societies_levy_exactly_one_site",
            ),
            models.UniqueConstraint(
                fields=["area", "kind"],
                condition=models.Q(area__isnull=False),
                name="societies_levy_one_per_area_kind",
            ),
            models.UniqueConstraint(
                fields=["room_profile", "kind"],
                condition=models.Q(room_profile__isnull=False),
                name="societies_levy_one_per_room_kind",
            ),
        ]

    @property
    def site(self):
        return self.area if self.area_id is not None else self.room_profile

    @property
    def site_name(self) -> str:
        if self.area_id is not None:
            return self.area.name
        room = self.room_profile
        return room.objectdb.key if room is not None else "nowhere"

    @property
    def controller(self) -> Organization | None:
        """Who takes this levy right now: the rung's Domain owner or Turf holder."""
        if self.kind == LevyKind.TAX:
            # Land answers from its Domain; a duchy and above from the title on it (#5069).
            from world.societies.houses.almanach import house_holding_area  # noqa: PLC0415

            if self.area_id is None:
                return None
            return house_holding_area(self.area)
        turf = Turf.objects.filter(area=self.area, room_profile=self.room_profile).first()
        return turf.controlling_org if turf is not None else None

    def __str__(self) -> str:
        return f"{self.get_kind_display()} {self.rate_pct}% on {self.site_name}"


class CrimeVoteWeight(SharedMemoryModel):
    """How much a seat in the underworld counts in a crown vote (#4061).

    One row per (crime tier, rank rung), authored so the maintainer can retune
    it in the admin. The ruling (2026-09-29): a crimelord 20, the family proper
    (rungs 2-3) 3, its associates (rungs 4-5) nothing; a gang's head 5 and its
    members 2; a crew's head 2 and its members 1; the crown as a family. A
    character votes from the highest seat they personally hold, never a sum.
    """

    tier = models.CharField(max_length=10, choices=CrimeTier.choices)
    rank_tier = models.PositiveSmallIntegerField(help_text="The rank rung, 1 (head) to 5.")
    weight = models.PositiveSmallIntegerField(default=0)

    class Meta:
        verbose_name = "Crime Vote Weight"
        verbose_name_plural = "Crime Vote Weights"
        constraints = [
            models.UniqueConstraint(
                fields=["tier", "rank_tier"], name="societies_crimevoteweight_tier_rank"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_tier_display()} rank {self.rank_tier}: {self.weight}"


class CrownBid(SharedMemoryModel):
    """A bid to be recognized as a city's Crime King or Queen (#4061).

    Called by the head of an organization holding a majority of the city's
    criminal wards (own plus vassals), open for a real month, tallied only when
    it closes. Allowed during a sitting term: that is the ouster.
    """

    city = models.ForeignKey("arxii.Area", on_delete=models.CASCADE, related_name="crown_bids")
    bidder = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="crown_bids")
    called_by = models.ForeignKey(
        "arxii.Persona", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    opened_at = models.DateTimeField(auto_now_add=True)
    closes_at = models.DateTimeField()
    status = models.CharField(
        max_length=8, choices=CrownBidStatus.choices, default=CrownBidStatus.OPEN
    )
    weight_for = models.PositiveIntegerField(default=0)
    weight_against = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["-opened_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["city"],
                condition=models.Q(status="open"),
                name="societies_crownbid_one_open_per_city",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.bidder} for {self.city} ({self.status})"


class CrownVote(SharedMemoryModel):
    """One sheeted character's vote on a crown bid (#4061).

    One vote per character sheet, at the weight of their highest seat, cast
    through whichever persona they used (the paper trail an unmasking reads:
    voting twice through an alternate persona is IC cheating, caught in
    character and punished by staff, never prevented here). Re-casting before
    the close replaces the vote.
    """

    bid = models.ForeignKey(CrownBid, on_delete=models.CASCADE, related_name="votes")
    character_sheet = models.ForeignKey(
        "arxii.CharacterSheet", on_delete=models.CASCADE, related_name="crown_votes"
    )
    persona = models.ForeignKey(
        "arxii.Persona", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    in_favor = models.BooleanField()
    weight = models.PositiveSmallIntegerField()
    cast_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["bid", "character_sheet"], name="societies_crownvote_one_per_sheet"
            ),
        ]

    def __str__(self) -> str:
        side = "for" if self.in_favor else "against"
        return f"{self.character_sheet_id} {side} ({self.weight})"


class Crown(SharedMemoryModel):
    """A city's recognized Crime King or Queen: the Criminal Empire (#4061).

    A recognition on a crime family, not an organization of its own. While it
    stands, every other crime family in the city is its vassal at the crown
    rate and the family holds the city's Turf. ``deposed_at`` closes it: a
    later majority's bid, or an expired term nobody renewed.
    """

    city = models.ForeignKey("arxii.Area", on_delete=models.CASCADE, related_name="crowns")
    organization = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="crowns")
    bid = models.OneToOneField(CrownBid, on_delete=models.SET_NULL, null=True, blank=True)
    recognized_at = models.DateTimeField(auto_now_add=True)
    term_ends_at = models.DateTimeField()
    deposed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-recognized_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["city"],
                condition=models.Q(deposed_at__isnull=True),
                name="societies_crown_one_sitting_per_city",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.organization} crowned in {self.city}"


class CrewSlot(SharedMemoryModel):
    """An authored corner under a gang that a new crew may claim (#4061 slice 3).

    The crime ladder's barony: staff mark which outdoor rooms under a gang's
    neighborhood are crew turf rather than the gang's own, and a player takes
    one at character creation by naming a crew from a crew template. The claim
    creates the crew's Turf on the rooms and its fealty to the gang, so the
    slot's gang is the liege and no open-liege choice exists. A claimed slot
    is closed; when a crew dies its rooms revert to a slot (staff clear
    ``claimed_by``).
    """

    gang = models.ForeignKey(Organization, on_delete=models.CASCADE, related_name="crew_slots")
    name = models.CharField(max_length=120, help_text="The Saltside corner, Wharf Row.")
    rooms = models.ManyToManyField(
        "arxii.RoomProfile",
        related_name="crew_slots",
        help_text="The outdoor rooms the crew holds; never a building or indoor room.",
    )
    is_active = models.BooleanField(default=True)
    claimed_by = models.ForeignKey(
        Organization,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="claimed_crew_slots",
    )
    claimed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["gang", "name"]

    @property
    def is_open(self) -> bool:
        return self.is_active and self.claimed_by_id is None

    def clean(self) -> None:
        from django.core.exceptions import ValidationError  # noqa: PLC0415

        super().clean()
        if self.pk and self.rooms.filter(is_outdoor=False).exists():
            msg = "A crew's corner is outdoor ground; indoor rooms are never territory."
            raise ValidationError(msg)

    def __str__(self) -> str:
        state = "open" if self.is_open else "claimed"
        return f"{self.name} under {self.gang} ({state})"


class GangTurfDetails(SharedMemoryModel):
    """Per-(GANG_TURF Project) details payload (#1891).

    A gang organization exerts ongoing territorial pressure over a period; at
    the deadline accumulated progress is graded into an outcome tier via the
    related ``GangTurfTierThreshold`` rows, and the tier applies a reputation
    delta to the owning gang org. ``target_area`` is IC flavor only — it is NOT
    a mechanical control field this slice (a dedicated territory model is
    deferred; see the #1891 spec follow-ups).
    """

    project = models.OneToOneField(
        _PROJECT_MODEL,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="gang_turf_details",
    )
    organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.PROTECT,
        related_name="gang_turf_projects",
        help_text="The gang organization exerting pressure.",
    )
    target_area = models.ForeignKey(
        "arxii.Area",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="gang_turf_projects",
        help_text="IC flavor: the area under pressure. Not a control field this slice.",
    )

    def __str__(self) -> str:
        return f"GangTurf#{self.project_id}: {self.organization_id}"


class GangTurfTierThreshold(SharedMemoryModel):
    """A progress band on a GangTurfDetails that grants a CheckOutcome tier.

    Tier reached at deadline = highest ``min_progress`` row whose
    ``min_progress <= project.current_progress`` (mirror
    ``societies.types.ReputationTier.from_value``). Seeded rows always include a
    baseline failure tier at ``min_progress=0`` so every graded project maps to
    exactly one tier — no None branch.
    """

    details = models.ForeignKey(
        GangTurfDetails,
        on_delete=models.CASCADE,
        related_name="tier_thresholds",
    )
    outcome_tier = models.ForeignKey(
        "arxii.CheckOutcome",
        on_delete=models.PROTECT,
        related_name="gang_turf_thresholds",
    )
    min_progress = models.PositiveIntegerField(
        help_text="Minimum progress at which this tier applies.",
    )

    class Meta:
        ordering = ["-min_progress"]
        constraints = [
            models.UniqueConstraint(
                fields=["details", "outcome_tier"],
                name="uniq_gang_turf_tier",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.outcome_tier} @ {self.min_progress}"


class GangTurfReputationAward(OutcomeTierAward):
    """Reputation delta granted to the owning gang org for a CheckOutcome tier.

    Read by ``gang_turf._tier_to_reputation_delta``; a missing row yields 0 (a
    content gap, not a crash). Staff-tunable — no hardcoded deltas in service
    code (repo rule: gameplay rules live in the DB). This was the original,
    already-correct instance of the pattern generalized into
    ``OutcomeTierAward`` (#1207) — re-parented here for consistency, no
    behavior change.
    """

    reputation_delta = models.PositiveIntegerField(
        help_text="Reputation gained by the owning org's standing for this tier.",
    )

    def __str__(self) -> str:
        return f"{self.outcome_tier}: +{self.reputation_delta}"


class PropagandaCampaignTier(RenownAwardConfig):
    """An authored propaganda-campaign scale (#1621): coin cost + renown levers.

    Chosen at campaign launch and copied onto the campaign's PropagandaDetails
    so later tier edits never mutate live campaigns. ``threshold_coppers`` is
    the money→prestige exchange lever; magnitude/risk/reach/archetypes come
    from the inherited RenownAwardConfig. PLACEHOLDER small/medium/grand rows
    seeded by the ``propaganda`` cluster.
    """

    name = models.CharField(max_length=100, unique=True)
    threshold_coppers = models.PositiveIntegerField(
        help_text="Total funding (coppers) required to complete a campaign at this scale.",
    )
    display_order = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(
        default=True,
        help_text="Inactive tiers disappear from the launch picker without deleting history.",
    )

    class Meta:
        ordering = ["display_order", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.threshold_coppers}c)"


class PropagandaDetails(RenownAwardConfig):
    """Per-(PROPAGANDA Project) payload (#1621): the sponsor's renown award config.

    The only sanctioned project→fame path: ``resolve_propaganda_project`` fires
    ``fire_renown_award`` for the project's ``owner_persona`` with this row's
    inherited config (copied from the chosen tier at launch; the sponsor's orgs
    benefit via the existing membership-inflow stream). ``renown_fired`` guards
    handler idempotence — a completed campaign never re-fires.
    """

    project = models.OneToOneField(
        _PROJECT_MODEL,
        on_delete=models.CASCADE,
        related_name="propaganda_details",
        primary_key=True,
    )
    campaign_name = models.CharField(
        max_length=200,
        help_text="Sponsor-authored campaign title; becomes the renown deed's title.",
    )
    source_tier = models.ForeignKey(
        PropagandaCampaignTier,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="campaigns",
        help_text="Provenance: the tier this campaign's config was copied from.",
    )
    renown_fired = models.BooleanField(
        default=False,
        help_text="Set by the kind handler after fire_renown_award; guards re-fires.",
    )

    def __str__(self) -> str:
        return f"PropagandaDetails for {self.project}"


class OrganizationObligation(SharedMemoryModel):
    """A personal debt of one Golden Hare owed by a character to an org (#2428).

    The Academy-entrance mechanic: Unbound Prospects (no Tradition sponsor)
    start CG with an ``OWED`` row against Shroudwatch Academy; sponsored
    Prospects start ``SETTLED_BY_SPONSOR`` — the sponsor literally spent a
    Hare on their behalf (lore ruling, not an abstract waiver). Rows are
    never deleted: a settled obligation is story-significant history, so
    ``settle_obligation`` only flips ``state`` and stamps ``settled_at`` /
    ``settled_by_token``.
    """

    debtor = models.ForeignKey(
        CHARACTER_SHEET_MODEL,
        on_delete=models.CASCADE,
        related_name="org_obligations",
        help_text="The character who owes the Hare.",
    )
    creditor = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        # NOT "obligations_owed": that related_name is already claimed by
        # currency.OrgObligation.from_organization (#926's org-to-org standing
        # tithe/tax obligation) — a different concept from this personal
        # per-character debt. Deviates from the brief's exact literal name to
        # avoid a reverse-accessor clash (fields.E304/E305).
        related_name="personal_obligations_owed",
        help_text="The organization the Hare is owed to.",
    )
    origin = models.CharField(
        max_length=20,
        choices=ObligationOrigin.choices,
        default=ObligationOrigin.OTHER,
        help_text="What created this obligation.",
    )
    state = models.CharField(
        max_length=20,
        choices=ObligationState.choices,
        default=ObligationState.OWED,
        help_text="OWED until settled (by the debtor or a sponsor); never deleted after.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    settled_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="When this obligation left OWED. Null while still outstanding.",
    )
    settled_by_token = models.ForeignKey(
        "arxii.FavorTokenDetails",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="settled_obligations",
        help_text="The Golden Hare redeemed to settle this obligation, if any.",
    )

    class Meta:
        verbose_name = "Organization Obligation"
        verbose_name_plural = "Organization Obligations"
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.debtor_id} owes {self.creditor.name} ({self.get_state_display()})"


class DistinctionPrestigeGrant(SharedMemoryModel):
    """Config: a distinction that starts its holder with a flat prestige (#4852, slice 6 of #4813).

    Renowned and Miraculous Survival at +150, Infamous and Explosive Drama at -300: what
    people already say about the character the day they arrive. The same sidecar pattern
    as ``currency.DistinctionStartingGrant`` (ADR-0010: the consumer holds the FK pointing
    at the primitive). Applied once, by character creation's finalize, through
    ``renown.apply_starting_prestige`` and the public bump seam ``award_deed_prestige``;
    no Legend row and no deed come of it (decision 6 of #4813), and a negative amount is
    valid (decision 3). The player's own words about it, written at Final Touches, are
    the pick's ``CharacterDistinction.notes``.
    """

    distinction = models.OneToOneField(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        related_name="prestige_grant",
        help_text="The distinction whose new holders start with this prestige.",
    )
    amount = models.IntegerField(
        help_text=(
            "Deed prestige added to the primary persona when the character is finalized. "
            "Negative is allowed; zero is not a grant."
        ),
    )

    related_cache_fields: ClassVar[list[str]] = ["distinction"]

    class Meta:
        verbose_name = "Distinction Prestige Grant"
        verbose_name_plural = "Distinction Prestige Grants"

    def __str__(self) -> str:
        return f"PrestigeGrant({self.distinction_id}: {self.amount:+d})"

    def clean(self) -> None:
        super().clean()
        if self.amount == 0:
            raise ValidationError({"amount": "A prestige grant is never zero."})


class DistinctionOrganizationGrant(SharedMemoryModel):
    """Config: a distinction that opens a membership at finalize (#4852, slice 6 of #4813).

    With Honors: the body that marked the character's coming of age takes them in. With
    ``organization`` set, the card seats that organization. Left blank, the player picks
    one of the realm's organizations that ``admits_player_characters`` at Final Touches
    (``character_creation.offers.organization_choices``), or none. ``rank`` names the
    rung; blank seats the entry rank. Seated once, by finalize, through
    ``join_organization`` (the membership choke point, where a covert organization mints
    its Secret); a character a vacancy already seated in the same organization keeps that
    membership. Same sidecar pattern as ``currency.DistinctionStartingGrant``.
    """

    distinction = models.OneToOneField(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        related_name="organization_grant",
        help_text="The distinction whose new holders may join an organization.",
    )
    organization = models.ForeignKey(
        Organization,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="distinction_grants",
        help_text=(
            "The organization the card seats. Blank: the player picks one of the realm's "
            "admitting organizations at Final Touches."
        ),
    )
    rank = models.ForeignKey(
        OrganizationRank,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="distinction_grants",
        help_text="The rung the membership starts at. Blank: the organization's entry rank.",
    )

    related_cache_fields: ClassVar[list[str]] = ["distinction"]

    class Meta:
        verbose_name = "Distinction Organization Grant"
        verbose_name_plural = "Distinction Organization Grants"

    def __str__(self) -> str:
        where = self.organization.name if self.organization_id else "the player's pick"
        return f"OrganizationGrant({self.distinction_id}: {where})"

    def clean(self) -> None:
        super().clean()
        if self.rank_id is None:
            return
        if self.organization_id is None:
            raise ValidationError({"rank": "A rank needs the organization it belongs to."})
        if self.rank.organization_id != self.organization_id:
            raise ValidationError({"rank": "That rank belongs to another organization."})


class DistinctionOrganizationTie(SharedMemoryModel):
    """Config: a distinction that opens a tie with an organization of the realm (#4856).

    The Catspaw's gang, Cloistered's temple (slice 6 of #4813; ruled 2026-10-28: a tie is
    offered at Final Touches, optional, free, the unlocking card was the price). The player
    picks one of the realm's organizations of ``org_type`` that ``admits_player_characters``
    (``character_creation.offers.organization_choices``) and takes a membership at the entry
    rank or starting renown at the Favored tier's floor (``FAVORED_FLOOR``, ruled 2026-11-01).
    Written once, by character creation's finalize, through ``join_organization`` or
    ``bump_organization_reputation``. Same sidecar pattern as ``DistinctionOrganizationGrant``.
    """

    distinction = models.OneToOneField(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        related_name="organization_tie",
        help_text="The distinction whose new holders may take a tie with an organization.",
    )
    org_type = models.ForeignKey(
        OrganizationType,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="distinction_ties",
        help_text=(
            "The kind of organization the tie is with (a gang, a temple). Blank: any of the "
            "realm's admitting organizations."
        ),
    )

    related_cache_fields: ClassVar[list[str]] = ["distinction"]

    class Meta:
        verbose_name = "Distinction Organization Tie"
        verbose_name_plural = "Distinction Organization Ties"

    def __str__(self) -> str:
        kind = self.org_type.name if self.org_type_id else "any organization"
        return f"OrganizationTie({self.distinction_id}: {kind})"


# ---------------------------------------------------------------------------
# Houses submodule (#1884) — import last so all models above register first
# ---------------------------------------------------------------------------
from world.societies.houses.models import (  # noqa: E402,F401
    Domain,
    DomainCrisis,
    DomainHolding,
    DomainImprovementDetails,
    FealtyEdge,
    HoldingKind,
    HouseRecognitionRule,
    MarriagePact,
    NobiliaryParticle,
    PactCommitment,
    SuccessionLaw,
    Title,
)
