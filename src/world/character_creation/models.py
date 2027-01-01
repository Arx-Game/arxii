"""
Character Creation models.

Models for the staged character creation flow:
- StartingArea: Selectable origin locations that gate heritage options
- Beginnings: Worldbuilding paths (e.g., Sleeper, Normal Upbringing) for each area
- CharacterDraft: In-progress character creation state
"""

from __future__ import annotations

from collections import defaultdict
import logging
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Prefetch
from django.utils import timezone
from django.utils.functional import cached_property
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from rest_framework import serializers

from core.models import ArxSharedMemoryModel as SharedMemoryModel
from core.natural_keys import NaturalKeyManager, NaturalKeyMixin
from evennia_extensions.cached_property import PrunedCachedProperty
from evennia_extensions.mixins import CachedPropertiesMixin, RelatedCacheClearingMixin
from world.character_creation.constants import (
    AGE_MAX,
    AGE_MIN,
    ATTRIBUTE_FREE_POINTS_TARGET,
    CG_HEADING_KEY_SUFFIX,
    CG_MODIFIER_CATEGORY,
    ENEMY_MARKING_DEGREES,
    HEIGHT_BAND_BONUS_TARGET,
    HEIGHT_BAND_CATEGORY,
    MAGIC_SKILL_POINTS_REFUSAL,
    MAGIC_TRAINING_POINTS_TARGET,
    PERSONALITY_LINE_TAKEN,
    REPUTATION_SEED_MAX,
    REPUTATION_SEED_MIN,
    REQUIRED_STATS,
    STARTING_TECHNIQUE_PICKS_TARGET,
    STAT_CREATION_BUDGET,
    STAT_DEFAULT_VALUE,
    STAT_POINT_VALUE,
    STRIKING_FEATURE_COST,
    STRIKING_FEATURES_FREE,
    TECHNIQUE_PERSONALIZATIONS_KEY,
    AnchorSource,
    ApplicationStatus,
    BeatAudience,
    BeatMode,
    BeatSelection,
    CommentType,
    ConnectionKind,
    EnemyReasonFits,
    FamilyPath,
    LifeStage,
    OfferArrival,
    OfferChapter,
    Parentage,
    QuestionKind,
    Stage,
    StartingAreaAccessLevel,
    TraditionState,
    offer_chapter_or_none,
)
from world.character_creation.types import (
    CGPointBreakdownEntry,
    DistinctionBonusSource,
    MagicTrainingPool,
    StageValidationErrors,
)
from world.character_sheets.types import EnemyDegree, EnemyPowerTier
from world.classes.models import PathStage
from world.contributors.models import CreditedContent
from world.forms.constants import (
    COLOR_DESCRIPTION_MAX_LENGTH,
    ColorPattern,
    ColorShade,
    MarkingKind,
    StrikingQuality,
)
from world.help.services import follow_heading_rename, heading_rename_conflict
from world.items.constants import BodyRegion
from world.magic.constants import (
    GLIMPSE_AXIS_CONFIG,
    GLIMPSE_MEMORY_MARKED,
    GlimpseMemory,
    GlimpseTagAxis,
)
from world.progression.constants import MATURATION_UNDERAGE_YEAR, UNDERAGE_CG_POINT_COST
from world.societies.constants import EnemyReach
from world.societies.houses.constants import TitleTier

if TYPE_CHECKING:
    from collections.abc import Iterable

    from django.db.models import QuerySet

    from world.character_creation.questionnaire import BundledDistinction, DerivedAnchor
    from world.forms.models import HeightBand
    from world.skills.models import SkillPointBudget
    from world.societies.houses.models import HouseClaim, HouseTemplate
    from world.species.models import Species

logger = logging.getLogger(__name__)

_SPECIES_MODEL = "arxii.Species"
_TRADITION_MODEL = "arxii.Tradition"


class CGPointBudget(NaturalKeyMixin, SharedMemoryModel):
    """
    Global CG point budget configuration.

    Single-row model for configuring the character creation point budget.
    Staff can change this without code changes.
    """

    name = models.CharField(
        max_length=100,
        default="Default Budget",
        help_text="Name for this budget configuration",
    )
    starting_points = models.IntegerField(
        default=100,
        help_text="Starting CG points for character creation",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this budget is currently active",
    )
    xp_conversion_rate = models.PositiveIntegerField(
        default=2,
        help_text="XP awarded per unspent CG point (e.g., 2 means 2 XP per 1 CG point)",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        verbose_name = "CG Point Budget"
        verbose_name_plural = "CG Point Budgets"

    def __str__(self) -> str:
        active = " (Active)" if self.is_active else ""
        return f"{self.name}: {self.starting_points} points{active}"

    @classmethod
    def get_active_budget(cls) -> int:
        """Get the current active CG point budget."""
        budget = cls.objects.filter(is_active=True).first()
        return budget.starting_points if budget else 100

    @classmethod
    def get_active_conversion_rate(cls) -> int:
        """Get the current active CG point to XP conversion rate."""
        budget = cls.objects.filter(is_active=True).first()
        return budget.xp_conversion_rate if budget else 2


class StartingArea(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    A starting location/city that players can select in character creation.

    Each area gates which heritage options, species, and families are available.
    Maps to an Evennia room for character starting location.

    Note: ``default_starting_room`` may be unset on a hand-built row (a staff
    config gap) — ``CharacterDraft.get_starting_room()`` falls back to the
    canonical seeded room + logs a warning in that case (#2121); it never
    silently spawns a character with ``location=None``.
    """

    # Alias for backward compatibility — canonical definition is in constants.py
    AccessLevel = StartingAreaAccessLevel

    # Canonical realm this StartingArea references (data lives in `realms.Realm`)
    realm = models.ForeignKey(
        "arxii.Realm",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="starting_areas",
        help_text="Canonical realm/area referenced by this StartingArea (realms app).",
    )

    name = models.CharField(
        max_length=100,
        unique=True,
        help_text="Display name of the starting area (e.g., 'Arx')",
    )
    description = models.TextField(
        help_text="Rich description shown on hover/click in character creation",
    )
    crest_art = models.ForeignKey(
        "arxii.Media",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="starting_area_crests",
        help_text="Crest/flag art for this area. Leave unset for gradient placeholder.",
    )
    default_starting_room = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="starting_area_default",
        help_text="Default room (via its RoomProfile) where characters from this area "
        "start. A staff config gap if unset — get_starting_room() falls back to the "
        "canonical seeded room (#2121).",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Whether this area can be selected in character creation",
    )
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Display order in selection UI (lower = first)",
    )
    access_level = models.CharField(
        max_length=20,
        choices=AccessLevel.choices,
        default=AccessLevel.ALL,
        help_text="Who can select this area in character creation",
    )

    objects = NaturalKeyManager()

    class NaturalKeyConfig:
        fields = ["name"]

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = "Starting Area"
        verbose_name_plural = "Starting Areas"

    def __str__(self) -> str:
        return self.name

    # No ``is_accessible_by``: ``access_level`` is now a two-value distinction
    # (ALL / STAFF_ONLY) that ``get_accessible_starting_areas`` expresses as a
    # queryset filter, so every caller reads the same filtered queryset rather
    # than a per-row predicate (#3726).


class Beginnings(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """
    Character creation worldbuilding paths for each starting area.

    Replaces SpecialHeritage with a universal system that provides worldbuilding
    context for all paths (not just special ones). Each Beginnings option can
    gate which species are available; family paths are gated per-Upbringing
    instead, on ``OriginTemplate`` (#3617).

    Examples:
    - Arx: "Normal Upbringing", "Sleeper", "Misbegotten"
    - Umbros: "Noble Birth", "Military Caste", "Servant Class"
    - Luxen: "Patrician Elite", "Merchant Class", "Khati Underclass"
    """

    name = models.CharField(
        max_length=100,
        help_text="Display name (e.g., 'Sleeper', 'Noble Birth')",
    )
    description = models.TextField(
        help_text="Worldbuilding text shown to players",
    )
    art = models.ForeignKey(
        "arxii.Media",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="beginnings_art",
        help_text="Visual presentation art for this beginnings path.",
    )
    starting_area = models.ForeignKey(
        StartingArea,
        on_delete=models.CASCADE,
        related_name="beginnings",
        help_text="The starting area this option belongs to",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Staff toggle to enable/disable this option",
    )
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Display order in selection UI (lower = first)",
    )
    allowed_species = models.ManyToManyField(
        _SPECIES_MODEL,
        blank=True,
        related_name="beginnings",
        help_text="Species available for this path. Parent species include all children.",
    )
    #: #5612: which species a layered pick may sit on. Empty = any unlayered species.
    allowed_base_species = models.ManyToManyField(
        _SPECIES_MODEL,
        blank=True,
        related_name="+",
        help_text=(
            "Life Before Undeath choices for a layered species on this path (Peerage "
            "of Ariwn: Human). Empty means any species that is not itself layered."
        ),
    )
    starting_languages = models.ManyToManyField(
        "arxii.Language",
        blank=True,
        related_name="beginnings",
        help_text="Languages granted to all characters from this path",
    )
    grants_species_languages = models.BooleanField(
        default=True,
        help_text="If False, characters don't get species' racial language (Misbegotten)",
    )
    # TODO: Implement finalize_character integration to grant society awareness/membership
    # based on this field. See societies system design doc for details.
    societies = models.ManyToManyField(
        "arxii.Society",
        blank=True,
        related_name="connected_beginnings",
        help_text="Societies characters gain awareness/membership in during character creation",
    )
    traditions = models.ManyToManyField(
        _TRADITION_MODEL,
        through="BeginningTradition",
        blank=True,
        related_name="available_beginnings",
        help_text="Traditions available for this beginning during CG.",
    )

    objects = NaturalKeyManager()

    social_rank = models.IntegerField(
        default=0,
        help_text="Staff-only rank for determining noble/commoner/royal (not exposed to players)",
    )
    cg_point_cost = models.IntegerField(
        default=0,
        help_text="CG point cost for this beginning; summed with species gift "
        "grant costs into the character-creation points budget.",
    )
    #: #4124: how this Beginning offers the beat library. The library itself is
    #: shared; which Beginnings meet a beat is the beat's own ``offered_to`` and its
    #: ``LifeBeatExclusion`` list (#4978), never a field here.
    beat_mode = models.CharField(
        max_length=10,
        choices=BeatMode.choices,
        default=BeatMode.POOL,
        db_default=BeatMode.POOL,
        help_text=(
            "A pool the player takes beats from. The one-kept mode was retired in #4830: a "
            "beginning that keeps no stage strikes them all and shows its struck-stages text."
        ),
    )
    #: #4395: a beginning is a frame, a station and a strike-list. ``frame`` is the prose
    #: every character who starts here shares (it moved here from the route's
    #: ``frame_narrative``); ``station`` is the one line of standing the player reads
    #: beside it; a struck stage is absent from the life grids for this beginning, not
    #: greyed (the Sleeper strikes the three stages before the Glimpse).
    frame = models.TextField(
        blank=True,
        default="",
        help_text="The frame every character who starts here shares; shown at the pick.",
    )
    station = models.CharField(
        max_length=100,
        blank=True,
        default="",
        help_text="The station this beginning starts a character at, in a few words.",
    )
    #: The word before the name of everyone who began here, derived on read and never
    #: stored on the character (``societies.houses.services.name_prefix``).
    title = models.CharField(
        max_length=60,
        blank=True,
        default="",
        db_default="",
        help_text='Goes before the name, for any gender (e.g. "Sinner").',
    )
    title_male = models.CharField(
        max_length=60,
        blank=True,
        default="",
        db_default="",
        help_text='Used instead of the title for a man (e.g. "Prince").',
    )
    title_female = models.CharField(
        max_length=60,
        blank=True,
        default="",
        db_default="",
        help_text='Used instead of the title for a woman (e.g. "Princess").',
    )
    starting_items = models.ManyToManyField(
        "arxii.ItemTemplate",
        blank=True,
        related_name="beginnings",
        help_text="Items a new character from this path starts with in their inventory.",
    )
    strikes_childhood = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Strike the Childhood stage out: its grids never show for this beginning.",
    )
    strikes_youth = models.BooleanField(
        default=False,
        db_default=False,
        help_text="Strike the Youth stage out: its grids never show for this beginning.",
    )
    strikes_adulthood = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "Strike the Before the Glimpse stage out: its grids never show for this beginning."
        ),
    )
    #: #5292: a character of this beginning has no memory of their Glimpse (the
    #: Sleeper). The Gift stage then asks no part of it and the draft is always in the
    #: no-memory state (``glimpse.draft_glimpse_memory``).
    no_glimpse_memory = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "A character of this beginning has no memory of their Glimpse: the Gift stage "
            "asks nothing about it and a story settles it in play."
        ),
    )
    #: #4830: what the life page shows in place of the stage rows when every stage is
    #: struck (the Sleeper's "your new life begins now without any memory"). Blank for a
    #: beginning that keeps a stage.
    struck_stages_text = models.TextField(
        blank=True,
        default="",
        help_text=(
            "Shown in place of the life's stages when this beginning strikes every one of "
            "them; blank otherwise."
        ),
    )
    heritage = models.ForeignKey(
        "arxii.Heritage",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="beginnings",
        help_text="Heritage type for characters with this beginning "
        "(e.g., Sleeper, Misbegotten). "
        "Null defaults to 'Normal' heritage at finalization.",
    )
    starting_room_override = models.ForeignKey(
        "arxii.RoomProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="beginnings_start",
        help_text="Override starting room for this Beginnings path (e.g., Sleeper wake room)",
    )
    property_grant_profile = models.ForeignKey(
        "arxii.PropertyGrantProfile",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="beginnings",
        help_text=(
            "Granted automatically at finalize_character when set. "
            "NULL = no automatic property grant for this path."
        ),
    )
    prelude_mission = models.ForeignKey(
        "arxii.MissionTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text=(
            "The prelude Mission auto-granted at CG finalization for characters "
            "choosing this Beginning (#2470). Null = no auto-grant (e.g. content "
            "not authored yet for this Beginning)."
        ),
    )

    class NaturalKeyConfig:
        fields = ["starting_area", "name"]
        dependencies = ["arxii.StartingArea"]

    class Meta:
        verbose_name = "Beginnings"
        verbose_name_plural = "Beginnings"
        unique_together = [["starting_area", "name"]]

    def __str__(self) -> str:
        return f"{self.name} ({self.starting_area.name})"

    @cached_property
    def cached_allowed_species(self) -> list:
        """
        Get allowed species with prefetch support.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_allowed_species
        """
        return list(self.allowed_species.all())

    @cached_property
    def cached_starting_languages(self) -> list:
        """
        Get starting languages with prefetch support.

        This cached_property serves as the target for Prefetch(..., to_attr=).
        When prefetched, Django populates this directly. When accessed without
        prefetch, falls back to a fresh query.

        To invalidate: del instance.cached_starting_languages
        """
        return list(self.starting_languages.all())

    @PrunedCachedProperty
    def cached_beginning_traditions(self) -> list[BeginningTradition]:
        """All BeginningTradition rows for this Beginning, ordered for CG.

        Returns BT rows with ``tradition`` select_related, sorted by
        ``(sort_order, id)``. The list is the same for every caller asking
        about a given Beginning, so caching on the SharedMemoryModel-instance
        is the correct location: populated once per Beginning per process,
        reused across all subsequent requests.

        Use this from views/serializers instead of viewset-scoped helpers.

        Saving or deleting a ``BeginningTradition`` clears it (its
        ``related_cache_fields``).
        """
        from world.codex.models import TraditionCodexGrant  # noqa: PLC0415

        return list(
            self.beginning_traditions.select_related("tradition")
            .prefetch_related(
                Prefetch(
                    "tradition__codex_grants",
                    queryset=TraditionCodexGrant.objects.all(),
                    to_attr="cached_codex_grants",
                ),
            )
            .order_by("sort_order", "id")
        )

    @cached_property
    def cached_codex_grants(self) -> list:
        """Codex grants — the Prefetch/query shared interface (#2386).

        Authored content: negligible staleness on the identity-mapped row.
        """
        return list(self.codex_grants.all())

    # No ``is_accessible_by``: ``is_active`` is the only thing that gates a
    # Beginnings now, and every consumer already filters on it (#3726).

    def title_for(self, gender_key: str) -> str:
        """The title this beginning puts before a name, for a gender key; "" for none."""
        gendered = {"male": self.title_male, "female": self.title_female}.get(gender_key, "")
        return gendered or self.title

    def struck_stages(self) -> set[str]:
        """The ``LifeStage`` values this beginning strikes out of the life grids (#4395)."""
        struck: set[str] = set()
        if self.strikes_childhood:
            struck.add(LifeStage.CHILDHOOD)
        if self.strikes_youth:
            struck.add(LifeStage.YOUTH)
        if self.strikes_adulthood:
            struck.add(LifeStage.ADULTHOOD)
        return struck

    def get_available_species(self) -> models.QuerySet:
        """
        Get all species available for this Beginnings, expanding parents to children.

        If a parent species (e.g., Khati) is in allowed_species, all its children
        (Vulpi, Cani, etc.) are available. Leaf species are returned directly.

        Returns:
            QuerySet of Species that can be selected for this path
        """
        from world.species.models import Species  # noqa: PLC0415

        result_ids = set()
        for species in self.allowed_species.all():
            children = species.children.all()
            if children.exists():
                # Parent species - add all children
                result_ids.update(children.values_list("id", flat=True))
            else:
                # Leaf species - add directly
                result_ids.add(species.id)
        return Species.objects.filter(id__in=result_ids).order_by("sort_order", "name")

    def get_allowed_base_species(self) -> models.QuerySet:
        """The Life Before Undeath choices for a layered species on this path (#5612).

        ``allowed_base_species`` expanded the way ``allowed_species`` is: a parent
        species stands for its children. Empty means every species a player could
        be that is not itself layered.
        """
        from world.species.models import Species  # noqa: PLC0415

        leaves = Species.objects.filter(is_layered=False, children__isnull=True)
        chosen = list(self.allowed_base_species.all())
        if chosen:
            ids = {species.pk for species in chosen}
            leaves = leaves.filter(models.Q(pk__in=ids) | models.Q(parent_id__in=ids))
        return leaves.distinct().order_by("sort_order", "name")

    def get_starting_languages(
        self, species: Species, base_species: Species | None = None
    ) -> models.QuerySet:
        """
        Get starting languages for a character with this Beginnings and species.

        When ``grants_species_languages`` is set, the species' own starting
        languages AND every ancestor species' starting languages are included
        (e.g. a Cani character inherits Khati's parent tongue as well as any
        Cani-specific rows) via ``Species.lineage`` (species + ancestors,
        nearest first, cycle-safe). ``grants_species_languages=False`` skips
        ALL species-derived languages, inherited or not.

        A layered species with a base (#5612) folds both lineages: a Human Vampire
        speaks Human's racial tongue as well as any the Vampire row carries.

        Args:
            species: The selected Species
            base_species: Its Life Before Undeath when ``species`` is layered

        Returns:
            QuerySet of Language objects
        """
        from world.species.layers import species_layers  # noqa: PLC0415
        from world.species.models import Language  # noqa: PLC0415

        language_ids = set(self.starting_languages.values_list("id", flat=True))
        if self.grants_species_languages:
            language_ids.update(
                Language.objects.filter(
                    native_species__in=species_layers(species, base_species)
                ).values_list("id", flat=True)
            )
        return Language.objects.filter(id__in=language_ids)


class EnemyReason(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Why a person or group wants the character to fail, as staff wrote it (#3709).

    One shared list for every enemy, filtered by ``fits``; a Beginning's enemy offer may
    pin one (``BeginningEnemyOffer.reason``) and the finished character carries the one
    picked (``CharacterEnemy.reason``). A reason is the enemy chapter's opener: a
    ``DistinctionOffer`` on ``OfferChapter.ENEMY`` with ``enemy_reason`` set is shown
    only when the draft picked that reason (``offers._opener_satisfied``). Never seeded;
    every row is authored on the admin change list.
    """

    name = models.CharField(max_length=120, unique=True, help_text="The reason, as a line.")
    player_line = models.CharField(
        max_length=200, blank=True, help_text="The gloss under the reason on the leaf."
    )
    fits = models.CharField(
        max_length=8, choices=EnemyReasonFits.choices, default=EnemyReasonFits.EITHER
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    objects = NaturalKeyManager()

    class Meta:
        ordering = ["sort_order", "id"]
        verbose_name = "Enemy reason"
        verbose_name_plural = "Enemy reasons"

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name

    def fits_kind(self, kind: str) -> bool:
        """Whether this reason is offered for an enemy of ``kind`` (person or group)."""
        return self.fits in {EnemyReasonFits.EITHER, kind}


class AppearanceSection(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """A heading the Appearance chapter groups its offers under (#3709).

    The opener for ``OfferChapter.APPEARANCE``: an offer line names the section it sits
    in, and the leaf renders one block per section in ``sort_order``. Three or four rows
    for the whole game (Frame; Face and voice; Traces of the Gift), authored in admin.
    """

    name = models.CharField(max_length=80, unique=True)
    player_line = models.CharField(
        max_length=200, blank=True, help_text="A line under the section heading, if any."
    )
    sort_order = models.PositiveSmallIntegerField(default=0)

    objects = NaturalKeyManager()

    class Meta:
        ordering = ["sort_order", "id"]
        verbose_name = "Appearance section"
        verbose_name_plural = "Appearance sections"

    class NaturalKeyConfig:
        fields = ["name"]

    def __str__(self) -> str:
        return self.name


class BeginningEnemyOffer(SharedMemoryModel):
    """An enemy a Beginning itself puts in the character's way (#3621).

    The Lineage's answered group and person questions are offered automatically; these
    rows are only for what the Beginning adds (the Republic that does not keep the Gifted).
    A group row is an Organization and takes its reach from its type unless
    ``reach_override`` says the group cannot reach where the character plays (issue rule
    2, "reach is measured where the character plays"). A person row is a name and a power
    tier, optionally inside a group.
    """

    beginning = models.ForeignKey(
        Beginnings,
        on_delete=models.CASCADE,
        related_name="enemy_offers",
    )
    organization = models.ForeignKey(
        "arxii.Organization",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        related_name="beginning_enemy_offers",
        help_text="The group offered, or the group the offered person belongs to.",
    )
    figure_name = models.CharField(
        max_length=200,
        blank=True,
        help_text="Set for a person: their name. Blank for a group.",
    )
    power_tier = models.CharField(
        max_length=10,
        choices=EnemyPowerTier.choices,
        blank=True,
        help_text="Set for a person: their power. Blank for a group.",
    )
    reach_override = models.CharField(
        max_length=12,
        choices=EnemyReach.choices,
        blank=True,
        help_text=(
            "A group only: price it at this reach instead of its type's, when it cannot "
            "reach the character where they play."
        ),
    )
    why = models.CharField(
        max_length=255,
        help_text="Why they want the character to fail, as offered (a gloss on the list).",
    )
    reason = models.ForeignKey(
        EnemyReason,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="beginning_enemy_offers",
        help_text="The reason this offer arrives with already set (#3709); blank leaves the pick.",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["beginning_id", "sort_order", "id"]
        verbose_name = "Beginning enemy offer"
        verbose_name_plural = "Beginning enemy offers"

    def __str__(self) -> str:
        who = self.figure_name or (self.organization.name if self.organization_id else "?")
        return f"{self.beginning.name}: {who}"

    @property
    def is_person(self) -> bool:
        return bool(self.figure_name)


class BeginningTradition(
    RelatedCacheClearingMixin, NaturalKeyMixin, CreditedContent, SharedMemoryModel
):
    """Maps which traditions are available for each beginning during CG.
    CG-only concern -- traditions exist independently post-CG."""

    #: Saving or deleting a line drops ``Beginnings.cached_beginning_traditions``, the
    #: list creation reads, so a new line is offered without a server restart (#6012).
    related_cache_fields: ClassVar[list[str]] = ["beginning"]

    beginning = models.ForeignKey(
        Beginnings,
        on_delete=models.CASCADE,
        related_name="beginning_traditions",
    )
    tradition = models.ForeignKey(
        _TRADITION_MODEL,
        on_delete=models.CASCADE,
        related_name="beginning_traditions",
    )
    sort_order = models.PositiveIntegerField(
        default=0,
        help_text="Display order within this beginning's tradition list.",
    )
    state = models.CharField(
        max_length=20,
        choices=TraditionState.choices,
        default=TraditionState.LIVING_MASTERS,
        help_text="Which standard line this entry shows and which drawback it carries (#3675).",
    )
    own_wording = models.CharField(
        max_length=120,
        blank=True,
        help_text="Replaces the standard state line's words for this tradition only.",
    )

    class Meta:
        unique_together = ["beginning", "tradition"]
        ordering = ["sort_order"]
        verbose_name = "Beginning Tradition"
        verbose_name_plural = "Beginning Traditions"

    class NaturalKeyConfig:
        fields = ["beginning", "tradition"]

    objects = NaturalKeyManager()

    def __str__(self) -> str:
        return f"{self.beginning} -> {self.tradition}"


class OriginTemplateManager(NaturalKeyManager):
    """Manager for OriginTemplate with natural key support."""


class OriginTemplate(CachedPropertiesMixin, NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """The Upbringing a player picks within a beginning (#2478, #3617).

    Content model — authored in the lore repo, exported/imported via
    ``CONTENT_MODELS``. No factory-seeded catalog. Multiple templates per
    beginning are allowed (Decision 1); today one active template auto-assigns.

    No slug field — natural key is (beginning, name), mirroring ``Beginnings``
    itself (``["starting_area", "name"]``) and ``BeginningTradition``
    (``["beginning", "tradition"]``).

    Carries a CG point cost and three switches for how a character's family
    record can relate to this Upbringing: claim a staff-authored family, name
    a new one, or have none at all (#3617).
    """

    beginning = models.ForeignKey(
        Beginnings,
        on_delete=models.CASCADE,
        related_name="origin_templates",
        help_text="The beginning this origin-story frame belongs to.",
    )
    name = models.CharField(max_length=100, help_text="Template name (part of natural key).")
    frame_narrative = models.TextField(
        help_text="The fixed frame prose every character with this beginning shares."
    )
    is_active = models.BooleanField(
        default=True, help_text="Inactive templates are hidden from CG."
    )
    sort_order = models.PositiveSmallIntegerField(
        default=0, help_text="Display order when multiple templates exist."
    )
    cg_point_cost = models.IntegerField(
        default=0,
        help_text="Flat CG cost of this Upbringing (#3617). Negative refunds, like a drawback.",
    )
    allows_claim_family = models.BooleanField(
        default=False, help_text="Player may claim a staff-authored family (#3617)."
    )
    allows_name_family = models.BooleanField(
        default=False, help_text="Player may name a new family with no authority (#3617)."
    )
    allows_no_family = models.BooleanField(
        default=False, help_text="Player has no family; the tarot surname ritual applies (#3617)."
    )
    parentage = models.CharField(
        max_length=10,
        choices=Parentage.choices,
        default=Parentage.KNOWN,
        help_text=(
            "Who raised a character with this Upbringing (#4024). No known parents: no "
            "family, the tarot surname. Adoptive: the family is framed as adoptive."
        ),
    )
    parentage_note = models.TextField(
        blank=True,
        help_text="What a new player reads about their parents here. Blank shows nothing.",
    )
    max_claim_tier = models.CharField(
        max_length=20,
        choices=TitleTier.choices,
        blank=True,
        default="",
        help_text="Highest seat tier a player may define on this Upbringing (#3983); blank = any.",
    )
    claimable_kinds = models.ManyToManyField(
        "arxii.FamilyKind",
        blank=True,
        related_name="claimable_in_templates",
        help_text="Kinds offered on the claim path; empty = every kind (#3617).",
    )
    family_templates = models.ManyToManyField(
        "arxii.HouseTemplate",
        blank=True,
        related_name="upbringings",
        help_text="Family Templates the name path offers (#3648); one is auto-picked.",
    )
    closed_distinctions = models.ManyToManyField(
        "arxii.Distinction",
        blank=True,
        related_name="closed_by_routes",
        help_text=(
            "Distinctions this route never offers, in any chapter (#3675). A closed "
            "distinction is simply absent for the player; nothing is printed in its "
            "place (#4979)."
        ),
    )

    objects = OriginTemplateManager()

    class Meta:
        verbose_name = "Upbringing"
        verbose_name_plural = "Upbringings"
        unique_together = [["beginning", "name"]]
        ordering = ["beginning", "sort_order", "name"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(allows_claim_family=True)
                    | models.Q(allows_name_family=True)
                    | models.Q(allows_no_family=True)
                ),
                name="origintemplate_at_least_one_family_path",
            )
        ]

    class NaturalKeyConfig:
        fields = ["beginning", "name"]
        dependencies = ["arxii.Beginnings"]

    def __str__(self) -> str:
        return self.name

    def clean(self) -> None:
        """Parentage must agree with the family paths offered (#4024).

        No known parents means no family at all, so only the no-family path; an
        adoptive Upbringing exists to bring a family in, so it needs claim or name
        and no familyless route beside them.
        """
        super().clean()
        family_routes = self.allows_claim_family or self.allows_name_family
        if self.parentage == Parentage.UNKNOWN and (family_routes or not self.allows_no_family):
            raise ValidationError({"parentage": "No known parents offers only the no-family path."})
        if self.parentage == Parentage.ADOPTIVE and (self.allows_no_family or not family_routes):
            raise ValidationError(
                {
                    "parentage": (
                        "Adoptive parents needs an established family or the player's own, "
                        "and no no-family path."
                    )
                }
            )

    def allowed_family_paths(self) -> list[str]:
        """The family paths this Upbringing permits, in display order (#3617)."""
        paths: list[str] = []
        if self.allows_claim_family:
            paths.append(FamilyPath.CLAIMED)
        if self.allows_name_family:
            paths.append(FamilyPath.NAMED)
        if self.allows_no_family:
            paths.append(FamilyPath.NONE)
        return paths

    @PrunedCachedProperty
    def questions(self) -> list[OriginTemplateSlot]:
        """This route's questions, in the order a player answers them (#3673, #3816, ADR-0298).

        ``related_cache_fields`` is the ONLY invalidation path here, by necessity, not
        by choice: ``OriginTemplateSlot`` has no application-level write site at all -
        it is purely admin-authored (Upbringing Builder tooling), so
        ``OriginTemplateSlot.related_cache_fields``/``RelatedCacheClearingMixin`` is the
        sole writer side. Every consumer reads the route's questions through here - the
        CG API serializer, the questionnaire resolver, the draft validators, the
        Builder's rail - so none of them owns a query, an ordering or a cache of its
        own. Also fed cold by a ``Prefetch`` (`` to_attr `` "questions") on
        ``CGOriginTemplateViewSet.get_queryset()``, never one query per template.
        """
        return list(self.slots.order_by("sort_order", "id"))

    # No ``is_accessible_by``: ``is_active`` is the only thing that gates an
    # Upbringing now, and every consumer already filters on it (#3726).

    # No ``clean()`` for the name path's Family Template rule. A model's
    # ``clean()`` can only read ``self.family_templates`` off the database, and a
    # ModelForm runs ``full_clean()`` in ``_post_clean()`` - before
    # ``save_m2m()`` - so the check read the state the operator was submitting a
    # change to and refused every save that turned the name path on (#3673,
    # reported from production). The rule is enforced where the submitted value
    # exists, in ``UpbringingForm.clean()``, and a route already saved without
    # one is flagged in the Builder's rail checks.


class OriginTemplateSlotManager(NaturalKeyManager):
    """Manager for OriginTemplateSlot with natural key support."""


class OriginTemplateSlot(
    RelatedCacheClearingMixin, NaturalKeyMixin, CreditedContent, SharedMemoryModel
):
    """Authored slot prompt within an origin-story template (#2478).

    Content model — authored in the lore repo. No slug — natural key is
    (template, name), mirroring ``BeginningTradition``.
    """

    #: Saving or deleting a question drops its Upbringing's cached properties,
    #: which is where ``OriginTemplate.questions`` lives. A cascade or a
    #: ``queryset.delete()`` bypasses ``Model.delete()`` and never gets here -
    #: ``PrunedCachedProperty``'s own pk check is what covers those (#3673,
    #: mirroring ``DistinctionOffer.related_cache_fields``).
    related_cache_fields: ClassVar[list[str]] = ["template"]

    template = models.ForeignKey(
        OriginTemplate,
        on_delete=models.CASCADE,
        related_name="slots",
        help_text="The template this slot belongs to.",
    )
    name = models.CharField(max_length=100, help_text="Slot name (part of natural key).")
    prompt = models.TextField(help_text="The question shown to the player.")
    example = models.TextField(
        blank=True, help_text="Short illustrative answer shown in the guided step."
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_required = models.BooleanField(
        default=True,
        help_text="Required slots are marked in the post-CG finish-later editor.",
    )
    applies_to = models.CharField(
        max_length=10,
        choices=FamilyPath.choices,
        default=FamilyPath.ANY,
        help_text="Which family path shows this prompt; 'any' shows it always (#3617).",
    )
    allows_text = models.BooleanField(
        default=True,
        help_text="Player may write a free-text answer (the 'other' box on a pick-list) (#3617).",
    )
    kind = models.CharField(
        max_length=10,
        choices=QuestionKind.choices,
        default=QuestionKind.TEXT,
        help_text="What this question asks for (#3660).",
    )
    connection_kind = models.CharField(
        max_length=20,
        choices=ConnectionKind.choices,
        blank=True,
        default="",
        help_text="What the tie was; a tag shown on the page and the sheet (#3660).",
    )
    life_stage = models.CharField(
        max_length=20,
        choices=LifeStage.choices,
        blank=True,
        default="",
        help_text="When the tie was formed; a tag (#3660).",
    )
    anchor_source = models.CharField(
        max_length=20,
        choices=AnchorSource.choices,
        blank=True,
        default="",
        help_text="Which groups a 'pick a group' question offers (#3660).",
    )
    anchor_org_type = models.ForeignKey(
        "arxii.OrganizationType",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="anchor_pool_prompts",
        help_text="POOL source: the org type groups must have (#3660).",
    )
    anchor_society = models.ForeignKey(
        "arxii.Society",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="anchor_pool_prompts",
        help_text="POOL source: the society groups must belong to (#3660).",
    )
    anchor_orgs = models.ManyToManyField(
        "arxii.Organization",
        blank=True,
        related_name="anchor_prompts",
        help_text="LISTED source: the groups offered, in name order (#3660).",
    )
    exclude_covert = models.BooleanField(
        default=True, help_text="POOL source: leave out covert org types (#3660)."
    )
    same_anchor_as = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dependents",
        help_text=(
            "GROUP with SAME_AS: the earlier group question whose answer is this anchor. "
            "PERSON: the group question this person belongs to (#3660)."
        ),
    )
    follow_up_to = models.ForeignKey(
        "self",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="follow_ups",
        help_text="Shown only once this earlier question is answered (#3660).",
    )
    shown_for_choices = models.ManyToManyField(
        "arxii.OriginTemplateSlotChoice",
        blank=True,
        related_name="branching_prompts",
        help_text=(
            "With follow_up_to: shown only when the answer picked there is one of these; "
            "empty means any answer (#3660)."
        ),
    )

    objects = OriginTemplateSlotManager()

    class Meta:
        verbose_name = "Upbringing Prompt"
        verbose_name_plural = "Upbringing Prompts"
        unique_together = [["template", "name"]]
        ordering = ["template", "sort_order", "name"]

    class NaturalKeyConfig:
        fields = ["template", "name"]
        dependencies = ["arxii.OriginTemplate"]

    def __str__(self) -> str:
        return self.name

    @property
    def is_connection(self) -> bool:
        return self.kind == QuestionKind.GROUP

    def _clean_anchor_source(self, errors: dict[str, str]) -> None:
        if self.kind == QuestionKind.GROUP:
            if not self.anchor_source:
                errors["anchor_source"] = "A 'pick a group' question needs a group source."
            elif self.anchor_source == AnchorSource.POOL and not (
                self.anchor_org_type_id or self.anchor_society_id
            ):
                errors["anchor_org_type"] = "A pool needs an org type, a society, or both."
            elif self.anchor_source == AnchorSource.SAME_AS and self.same_anchor_as_id is None:
                errors["same_anchor_as"] = "Name the earlier question whose group this reuses."
        elif self.anchor_source:
            errors["anchor_source"] = "Only a 'pick a group' question has a group source."

    def _clean_same_anchor_as(self, errors: dict[str, str]) -> None:
        if self.same_anchor_as_id is None:
            return
        target = self.same_anchor_as
        if target.template_id != self.template_id or target.kind != QuestionKind.GROUP:
            errors["same_anchor_as"] = "Must be a 'pick a group' question on this Upbringing."
        elif target.sort_order >= self.sort_order:
            errors["same_anchor_as"] = "Must be an earlier question."

    def _clean_follow_up_to(self, errors: dict[str, str]) -> None:
        if self.follow_up_to_id is None:
            return
        target = self.follow_up_to
        if target.template_id != self.template_id or target.sort_order >= self.sort_order:
            errors["follow_up_to"] = "Must be an earlier question on this Upbringing."

    def _clean_shown_for_choices(self, errors: dict[str, str]) -> None:
        if not self.pk or not self.shown_for_choices.exists():
            return
        if self.follow_up_to_id is None:
            errors["shown_for_choices"] = "Branching answers need 'follow up to' set."
        elif self.shown_for_choices.exclude(slot_id=self.follow_up_to_id).exists():
            errors["shown_for_choices"] = (
                "Every branching answer must belong to the follow-up question."
            )

    def clean(self) -> None:
        super().clean()
        errors: dict[str, str] = {}
        self._clean_anchor_source(errors)
        self._clean_same_anchor_as(errors)
        self._clean_follow_up_to(errors)
        self._clean_shown_for_choices(errors)
        if errors:
            raise ValidationError(errors)


class OriginTemplateSlotChoiceManager(NaturalKeyManager):
    """Manager for OriginTemplateSlotChoice with natural key support."""


class OriginTemplateSlotChoice(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """One authored answer on a pick-list prompt, with its price (#3617).

    Price on the claim path is ``cg_point_cost + cost_per_influence * family.influence``;
    on the name and none paths influence is 0. Mirrors ``HouseCharterOption``.
    """

    slot = models.ForeignKey(OriginTemplateSlot, on_delete=models.CASCADE, related_name="choices")
    name = models.CharField(max_length=100, help_text="Choice label (part of natural key).")
    description = models.TextField(blank=True, help_text="Player-facing blurb.")
    cg_point_cost = models.IntegerField(default=0, help_text="Flat CG cost of this choice.")
    cost_per_influence = models.IntegerField(
        default=0, help_text="CG cost per point of the claimed family's influence."
    )
    reputation_seed = models.IntegerField(
        default=0,
        help_text="Starting opinion of the anchor toward the character, -1000 to 1000 (#3660).",
    )
    family_standing = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MaxValueValidator(100)],
        help_text=(
            "How a NEW family the player names starts out, 0-100 (50 is neutral): a noble "
            "claim's seat prosperity, or the standing of a commoner family's businesses (#4060). "
            "Blank means this answer says nothing about it."
        ),
    )
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    objects = OriginTemplateSlotChoiceManager()

    class Meta:
        verbose_name = "Upbringing Prompt Choice"
        verbose_name_plural = "Upbringing Prompt Choices"
        unique_together = [["slot", "name"]]
        ordering = ["slot", "sort_order", "name"]

    class NaturalKeyConfig:
        fields = ["slot", "name"]
        dependencies = ["arxii.OriginTemplateSlot"]

    def __str__(self) -> str:
        # Full chain plus the question's ordinal, not just "{slot}: {name}" -
        # this is what the Distinction Builder's `origin_choice` autocomplete
        # shows for its search results AND its pre-selected option (both read
        # plain `str(obj)`), and a slot name alone is not unique across
        # Upbringings (#3675; ordinal added in review round 1, matching the
        # demo's own "Q2 · Who taught you" wording).
        return (
            f"{self.slot.template.name} › Q{self.slot.sort_order + 1} · "
            f"{self.slot.name} › {self.name}"
        )

    def cost_for(self, influence: int) -> int:
        """Price of this choice against a family of ``influence`` (#3617)."""
        return self.cg_point_cost + self.cost_per_influence * influence

    def clean(self) -> None:
        super().clean()
        if self.reputation_seed and self.slot.kind != QuestionKind.GROUP:
            raise ValidationError(
                {"reputation_seed": "Only a group question's answer seeds an opinion."}
            )
        if not REPUTATION_SEED_MIN <= self.reputation_seed <= REPUTATION_SEED_MAX:
            raise ValidationError(
                {
                    "reputation_seed": (
                        f"Seed must be between {REPUTATION_SEED_MIN} and {REPUTATION_SEED_MAX}."
                    )
                }
            )
        if self.slot.kind not in (QuestionKind.PICK, QuestionKind.GROUP):
            raise ValidationError(
                {"slot": "Answers belong only to a 'pick one answer' or 'pick a group' question."}
            )


class LifeBeatManager(NaturalKeyManager):
    pass


class LifeBeat(CachedPropertiesMixin, NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """One beat of a life, from the shared Backgrounds library (#4124).

    Content model, authored once and offered to every Beginning except the ones it
    lists, or to the listed ones alone (``offered_to`` over its ``LifeBeatExclusion``
    rows, #4978). A beat is a prompt over priced distinction offers:
    its answers are ``DistinctionOffer`` rows in ``OfferChapter.BACKGROUNDS``
    opened by this beat, each a ``CHOICE`` at the distinction's own price; a beat
    grants nothing free, so an Upbringing carries no mechanical power to balance
    (the ADR `adr-4124`). ``selection`` says whether one answer or any may be taken;
    "neither" is a taken beat with no pick. Natural key is (life_stage, name).
    """

    name = models.CharField(max_length=100, help_text="The beat's name, as the player reads it.")
    life_stage = models.CharField(
        max_length=20,
        choices=LifeStage.choices,
        help_text="Which stage of a life this beat is pooled under.",
    )
    prompt = models.TextField(help_text="The prompt shown above the beat's answers.")
    selection = models.CharField(
        max_length=10,
        choices=BeatSelection.choices,
        default=BeatSelection.ONE_OF,
        help_text="One answer (drawn across) or any that apply (drawn down).",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True, help_text="Inactive beats are offered nowhere.")
    #: #4395: "what you were known for" grows with the years lived. On, the number of
    #: answers this beat allows is ``offers.age_pick_allowance(age)`` (one at twenty, one
    #: more per decade); off, ``selection`` alone governs (one, or any).
    picks_scale_with_age = models.BooleanField(
        default=False,
        db_default=False,
        help_text=(
            "An older character takes more: one answer at twenty, one more for every "
            "ten years after. Off: one of, or any that apply."
        ),
    )
    #: #4978: what the beat's list of Beginnings (``LifeBeatExclusion`` rows) means.
    #: "Every beginning except these" is the #4124 default; "Only these" offers the beat
    #: to the listed Beginnings alone, so a one-beginning beat carries one row and a
    #: Beginning added later never meets it until listed. Read by ``offers.beat_pool``.
    offered_to = models.CharField(
        max_length=20,
        choices=BeatAudience.choices,
        default=BeatAudience.EVERY_BUT_LISTED,
        db_default=BeatAudience.EVERY_BUT_LISTED,
        help_text=(
            "What the Beginnings listed under this beat mean: every other Beginning "
            "meets the beat, or only the listed ones do."
        ),
    )

    objects = LifeBeatManager()

    class Meta:
        verbose_name = "Life beat"
        verbose_name_plural = "Life beats"
        ordering = ["life_stage", "sort_order", "id"]
        constraints = [
            models.UniqueConstraint(
                fields=["life_stage", "name"], name="lifebeat_stage_name_unique"
            )
        ]

    class NaturalKeyConfig:
        fields = ["life_stage", "name"]

    def __str__(self) -> str:
        return f"{self.name} ({self.get_life_stage_display()})"

    @PrunedCachedProperty
    def answers(self) -> list[DistinctionOffer]:
        """This beat's active offers in sort order; cleared by any offer's save or delete
        through ``DistinctionOffer.related_cache_fields``."""
        return list(
            self.distinction_offers.filter(is_active=True)
            .select_related("distinction")
            .order_by("sort_order", "id")
        )


class LifeBeatExclusion(NaturalKeyMixin, SharedMemoryModel):
    """One Beginning on a beat's list (#4124, #4978).

    The beat's ``offered_to`` says what the list means: under "Every beginning except
    these" (the default) this row is the exception and the Beginning never meets the beat;
    under "Only these" the listed Beginnings are the only ones that do. The model keeps
    its #4124 name. A through row rather than an M2M so the reason can be recorded beside
    it. Content model (it travels with the beats); natural key is (beat, beginning).
    """

    beat = models.ForeignKey(LifeBeat, on_delete=models.CASCADE, related_name="exclusions")
    beginning = models.ForeignKey(
        Beginnings, on_delete=models.CASCADE, related_name="beat_exclusions"
    )
    reason = models.CharField(
        max_length=200,
        blank=True,
        help_text="A staff note on why this Beginning is listed. Players never read it.",
    )

    objects = NaturalKeyManager()

    class Meta:
        verbose_name = "Life beat exclusion"
        verbose_name_plural = "Life beat exclusions"
        constraints = [
            models.UniqueConstraint(fields=["beat", "beginning"], name="lifebeat_exclusion_unique")
        ]

    class NaturalKeyConfig:
        fields = ["beat", "beginning"]
        dependencies = ["arxii.LifeBeat", "arxii.Beginnings"]

    def __str__(self) -> str:
        return f"{self.beat} not for {self.beginning}"


class CharacterOriginSlot(RelatedCacheClearingMixin, SharedMemoryModel):
    """A character's authored answer to an origin-story slot, or a beat taken (#2478, #4124).

    Instance data — NOT a content model, never exported. Mirrors
    ``CharacterGlimpseTag`` (``glimpse.py:65-88``). A row names exactly one of
    ``slot`` (an Upbringing prompt's answer) or ``beat`` (a beat the character took,
    #4124); a beat row may stand ``unknown`` (a Sleeper's blank, or a year nobody
    speaks of) until a secret naming it (``Secret.resolves_beat``) is learned.
    """

    #: Saving or deleting a row clears the sheet's cached rows
    #: (``CharacterSheet.origin_slot_rows``, ADR-0278): the sheet read used to
    #: prefetch these with a ``to_attr``, which Django never re-fetches once set.
    related_cache_fields: ClassVar[list[str]] = ["sheet"]

    sheet = models.ForeignKey(
        "arxii.CharacterSheet",
        on_delete=models.CASCADE,
        related_name="origin_slots",
        help_text="The character sheet this slot answer belongs to.",
    )
    slot = models.ForeignKey(
        OriginTemplateSlot,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_rows",
        help_text="The catalog slot this answer fills; null for a beat row (#4124).",
    )
    beat = models.ForeignKey(
        LifeBeat,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_rows",
        help_text="The beat this row takes; null for an Upbringing prompt's answer (#4124).",
    )
    unknown = models.BooleanField(
        default=False,
        db_default=False,
        help_text="A beat the character does not remember (#4124); the sheet shows it blank.",
    )
    value = models.TextField(help_text="The player's authored answer.")
    choice = models.ForeignKey(
        OriginTemplateSlotChoice,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="character_rows",
        help_text="The picked choice on a pick-list prompt; null for a pure write-in (#3617).",
    )
    organization = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="connection_rows",
        help_text=(
            "The anchor a group question resolved to, or the group a person belongs to (#3660)."
        ),
    )
    figure_name = models.CharField(
        max_length=120,
        blank=True,
        default="",
        help_text="A 'name a person' answer: the person the player named (#3660).",
    )

    class Meta:
        verbose_name = "Character Upbringing Answer"
        verbose_name_plural = "Character Upbringing Answers"
        ordering = ["slot__sort_order", "beat__life_stage", "beat__sort_order"]
        constraints = [
            models.UniqueConstraint(
                fields=["sheet", "slot"],
                condition=models.Q(slot__isnull=False),
                name="characteroriginslot_sheet_slot_unique",
            ),
            models.UniqueConstraint(
                fields=["sheet", "beat"],
                condition=models.Q(beat__isnull=False),
                name="characteroriginslot_sheet_beat_unique",
            ),
            # A row is exactly one of a slot answer or a beat. The third shape, a
            # paragraph for a whole life stage (#4872), was retired by #5178.
            models.CheckConstraint(
                condition=(
                    models.Q(slot__isnull=False, beat__isnull=True)
                    | models.Q(slot__isnull=True, beat__isnull=False)
                ),
                name="characteroriginslot_exactly_one_of_slot_or_beat",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.beat if self.beat_id else self.slot} on {self.sheet}"


class CharacterDraft(SharedMemoryModel):
    """
    In-progress character creation state.

    Stores all staged data as JSON, allowing players to leave and return
    without losing progress.
    """

    # Stage enum imported from constants.py for easier external access
    Stage = Stage

    # Ownership
    account = models.ForeignKey(
        AccountDB,
        on_delete=models.CASCADE,
        related_name="character_drafts",
        help_text="Account creating this character",
    )
    # TODO: Add table FK when Table model exists
    # table = models.ForeignKey(
    #     "tables.Table",
    #     on_delete=models.SET_NULL,
    #     null=True,
    #     blank=True,
    #     help_text="GM table this character is being created for (staff/GM only)",
    # )

    # Stage tracking
    current_stage = models.PositiveSmallIntegerField(
        choices=Stage.choices,
        default=Stage.ORIGIN,
        help_text="Current stage in character creation flow",
    )

    # Stage 1: Origin
    selected_area = models.ForeignKey(
        StartingArea,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="Selected starting area",
    )

    # Stage 2: Heritage
    selected_beginnings = models.ForeignKey(
        "Beginnings",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="Selected beginnings path",
    )

    selected_species = models.ForeignKey(
        _SPECIES_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="Selected species",
    )
    #: #5612: Life Before Undeath, the species under a layered species.
    selected_base_species = models.ForeignKey(
        _SPECIES_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Life Before Undeath: the species under a layered selected species.",
    )

    selected_gender = models.ForeignKey(
        "arxii.Gender",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="Selected gender",
    )

    age = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(AGE_MIN), MaxValueValidator(AGE_MAX)],
        help_text=f"Character age in years ({AGE_MIN}-{AGE_MAX})",
    )
    # Celebrated birthday (#2756) — waking day for Sleeper heritages.
    birthday_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(12)],
        help_text="Month (1-12) of the celebrated birthday / waking day.",
    )
    birthday_day = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(31)],
        help_text="Day of month of the celebrated birthday / waking day.",
    )

    # Stage 9: Identity — worship declarations (#2355)
    public_worship = models.ForeignKey(
        "arxii.WorshippedBeing",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={"is_active": True},
        related_name="+",
        help_text="The being this character publicly worships (optional).",
    )
    secret_worship = models.ForeignKey(
        "arxii.WorshippedBeing",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={"is_active": True},
        related_name="+",
        help_text=(
            "The being this character SECRETLY worships — the public faith is a front; "
            "finalization mints a Secret."
        ),
    )

    # Stage 3: Lineage (merged into Heritage in new flow)
    family = models.ForeignKey(
        "arxii.Family",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="character_drafts",
        help_text="Selected family (null for orphan or special heritage).",
    )
    # Stage 3: Lineage (#3617) - the Upbringing and the family path taken under it.
    selected_origin_template = models.ForeignKey(
        "OriginTemplate",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="The Upbringing chosen for this beginning.",
    )
    family_path = models.CharField(
        max_length=10,
        choices=FamilyPath.choices,
        blank=True,
        default="",
        help_text="Chosen family path when the Upbringing allows more than one.",
    )
    # Kinship slot claim (#2062): the appable node or pool this OC fills.
    claimed_kin_slot = models.ForeignKey(
        "arxii.Kinsperson",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="Appable kinship node this character claims at finalization.",
    )
    claimed_kin_pool = models.ForeignKey(
        "arxii.KinSlotPool",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="Slot pool a node is minted from at finalization.",
    )
    selected_vacancy = models.ForeignKey(
        "arxii.Vacancy",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="The Vacancy this character takes at finalization (#3648).",
    )
    # The land picked in the house builder (#6162). Recorded at the pick so the pick is
    # held for this application (``holds.py``); the house claim is filed later.
    claimed_title = models.ForeignKey(
        "arxii.Title",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="The land this application picked to define a house on (#6162).",
    )
    served_house = models.ForeignKey(
        "arxii.Organization",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="On the name path, the staff house the new family served (#3648).",
    )
    defer_parents = models.BooleanField(
        default=False,
        help_text=(
            "CG deferral (#2062): leave parents deliberately undefined, to be "
            "filled later through review."
        ),
    )
    # Invented parents (#2815): names/genders ride draft_data (line_parent_name,
    # other_parent_name, line_parent_gender_id, other_parent_gender_id); only the
    # cross-species declaration needs a queryable column. Player-invented parents
    # are always band-null, so maternal dominance holds and this only unlocks the
    # other parent's palette in the appearance stage.
    second_parent_species = models.ForeignKey(
        _SPECIES_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Species of the invented non-dominant parent when cross-species (#2815).",
    )
    #: #5612: the invented other parent's Life Before Undeath when their species is
    #: layered; a vampire parent cannot be named without it.
    second_parent_base_species = models.ForeignKey(
        _SPECIES_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Life Before Undeath of the invented other parent when layered (#5612).",
    )
    # Note: orphan intent can be represented in draft_data to avoid extra boolean field.

    # Stage 5: Path
    selected_path = models.ForeignKey(
        "arxii.Path",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        limit_choices_to={"stage": PathStage.PROSPECT, "is_active": True},
        related_name="drafts",
        help_text="Selected starting path (Prospect stage only)",
    )
    selected_tradition = models.ForeignKey(
        _TRADITION_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Selected magical tradition (gates magic template).",
    )
    # The Gift stage's style step (#4921): one of the styles the selected Tradition
    # teaches. Choosing another Tradition clears a style it does not teach.
    selected_combat_style = models.ForeignKey(
        "arxii.CombatStyle",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
        help_text="Selected combat style, one the selected tradition teaches.",
    )

    # Stage 7: Appearance
    height_band = models.ForeignKey(
        "arxii.HeightBand",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="Selected height band for CG",
    )
    height_inches = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="Exact height in inches within the selected band",
    )
    build = models.ForeignKey(
        "arxii.Build",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="drafts",
        help_text="Selected build type",
    )

    # Stage 4-7: Complex data stored as JSON
    draft_data = models.JSONField(
        default=dict,
        help_text="Staged data: stats, skills, traits, identity, etc.",
    )

    # GM roster character creation fields
    is_gm_creation = models.BooleanField(
        default=False,
        help_text="GM is designing a roster character, not playing one.",
    )
    target_table = models.ForeignKey(
        "arxii.GMTable",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="draft_characters",
        help_text="Which GM table the finalized character will belong to. "
        "Required at finalize for GM drafts.",
    )
    story_title = models.CharField(
        max_length=200,
        blank=True,
        default="",
        help_text="Title for the Story created at finalize (GM drafts only).",
    )
    story_description = models.TextField(
        blank=True,
        default="",
        help_text="Description for the Story created at finalize (GM drafts only).",
    )

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    # Written only by the player's own requests (``holds.record_activity``); a staff save
    # leaves it alone, which is why ``updated_at`` cannot serve. A week past it frees the
    # application's picks (#6162).
    last_active_on = models.DateField(
        default=timezone.localdate,
        help_text="The day the player last opened or saved this application (#6162).",
    )

    class Meta:
        verbose_name = "Character Draft"
        verbose_name_plural = "Character Drafts"

    def __str__(self) -> str:
        name = self.draft_data.get("first_name", "Unnamed")
        account_name = self.account.username if self.account else "No Account"
        return f"Draft: {name} ({account_name})"

    @property
    def is_under_review(self) -> bool:
        """Submitted or being read by staff: read-only for its player (#5773)."""
        application = DraftApplication.objects.filter(draft=self).first()
        return application is not None and application.is_locked

    def resolve_family_path(self) -> str:
        """The effective family path: the single allowed one, else the chosen one, else your own.

        "Your own" (NAMED) is the default only when an established family and your own
        are both offered (#4024); otherwise nothing chosen resolves to ''.
        """
        template = self.selected_origin_template
        if template is None:
            return ""
        allowed = template.allowed_family_paths()
        if len(allowed) == 1:
            return allowed[0]
        if self.family_path in allowed:
            return self.family_path
        # An established family and the player's own both offered and nothing
        # chosen: creating your own is where the page starts (#4024).
        if FamilyPath.CLAIMED in allowed and FamilyPath.NAMED in allowed:
            return FamilyPath.NAMED
        return ""

    def surname(self) -> str:
        """The surname this draft has so far, or '' (#5199).

        By family path: the claimed family's name, the name typed for a new family, or
        the surname the drawn tarot card gives a character with no family. The side
        panel shows it on every stage, so it no longer reads "Family: not yet chosen"
        after the card is drawn.
        """
        path = self.resolve_family_path()
        if path == FamilyPath.NONE:
            return self._tarot_surname()
        if path != FamilyPath.NAMED and self.family:
            return self.family.name
        return self.defined_family_name()

    def defined_family_name(self) -> str:
        """The name of the family or of the house this draft defines, "" when it defines none.

        The one place it is worked out (#5773): approval makes the row, so until then the
        surname, the waiting sheet and the staff summary have only the name.
        """
        if self.resolve_family_path() == FamilyPath.NAMED:
            return str(self.draft_data.get("new_family_name", "")).strip()
        house = self.defined_house()
        return house.house_name if house is not None else ""

    def house_claim_in_use(self) -> HouseClaim | None:
        """The house claim that stands in for a family on this draft, whatever its status.

        A claim counts on the claimed path and only while no family is picked: a player
        who joins another family, or takes another path, has left the house (#5773).
        """
        from world.societies.houses.models import HouseClaim  # noqa: PLC0415

        if self.family_id is not None or self.resolve_family_path() != FamilyPath.CLAIMED:
            return None
        return HouseClaim.objects.filter(draft=self).first()

    def defined_house(self) -> HouseClaim | None:
        """The house this draft defines as its family: pending or approved, never refused."""
        from world.societies.houses.constants import HouseClaimStatus  # noqa: PLC0415

        claim = self.house_claim_in_use()
        if claim is None or claim.status == HouseClaimStatus.REJECTED:
            return None
        return claim

    def _tarot_surname(self) -> str:
        from world.tarot.models import TarotCard  # noqa: PLC0415

        card_name = self.draft_data.get("tarot_card_name")
        if not card_name:
            return ""
        card = TarotCard.objects.filter(name=card_name).first()
        if card is None:
            return ""
        return card.get_surname(bool(self.draft_data.get("tarot_reversed", False)))

    def resolve_family_template(self) -> HouseTemplate | None:
        """The Family Template the name path builds from (#3648): the only one, else the pick."""
        template = self.selected_origin_template
        if template is None:
            return None
        offered = list(template.family_templates.all())
        if len(offered) == 1:
            return offered[0]
        chosen_id = self.draft_data.get("family_template_id")
        if chosen_id is None:
            return None
        return next((row for row in offered if row.pk == int(chosen_id)), None)

    def visible_origin_slot_ids(self) -> set[int]:
        """Ids of this draft's Upbringing slots visible under the questionnaire rules (#3660).

        Delegates to ``questionnaire.visible_slot_ids``: a slot applies when
        ``applies_to`` is ANY or matches the resolved family path, and a
        follow-up slot also needs its target shown and answered (and, for a
        branching follow-up, one of the wanted answers picked). A slot hidden
        by any of this must be ignored everywhere else (pricing, finalize
        persistence), mirroring ``validators._get_prompt_errors``.
        """
        from world.character_creation.questionnaire import visible_slot_ids  # noqa: PLC0415

        return visible_slot_ids(self)

    def calculate_upbringing_cost(self) -> int:
        """Upbringing flat cost + each visible picked choice, priced per question (#3660).

        Only choices on slots visible under the questionnaire rules are
        priced: a choice on a slot the current path/branch hides was
        answered before a switch and must not be charged for (#3617 review).
        A GROUP question prices against the influence of the family behind
        its own anchor (which family need not be the claimed one); every
        other question keeps the claim-path rule.
        """
        from world.character_creation.questionnaire import (  # noqa: PLC0415
            DraftAnswers,
            question_influences,
        )

        template = self.selected_origin_template
        if template is None:
            return 0
        path = self.resolve_family_path()
        answers = DraftAnswers.from_draft(self)
        visible = self.visible_origin_slot_ids()
        picked = {sid: cid for sid, cid in answers.picks.items() if sid in visible}
        total = template.cg_point_cost
        if picked:
            choices = list(
                OriginTemplateSlotChoice.objects.filter(
                    pk__in=picked.values(), slot__template=template, is_active=True
                ).select_related("slot")
            )
            influences = question_influences(choices, self, answers, path)
            for choice in choices:
                total += choice.cost_for(influences[choice.id])
        vacancy = self.selected_vacancy
        if vacancy is not None:
            family = vacancy.organization.family
            total += vacancy.cost_for(family.influence if family is not None else 0)
        return total

    def bundled_distinctions(self) -> list[BundledDistinction]:
        """Distinctions granted by the Upbringing answers this draft has picked (#3660)."""
        from world.character_creation.questionnaire import bundled_distinctions  # noqa: PLC0415

        return bundled_distinctions(self)

    def derived_anchors(self) -> dict[int, DerivedAnchor | None]:
        """OWN_FAMILY/SERVED_HOUSE GROUP questions' resolved org, keyed by slot id (#3660)."""
        from world.character_creation.questionnaire import derived_anchors  # noqa: PLC0415

        return derived_anchors(self)

    def get_starting_room(self) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM — a room object
        """
        Determine the starting room for this character.

        Priority:
        1. Beginnings starting_room_override (e.g., Sleeper wake room)
        2. StartingArea default_starting_room
        3. The canonical fallback room seeded by
           ``world.seeds.character_creation.ensure_canonical_fallback_room`` (#2121)
           — logged loudly, since it means a staff config gap (an unwired
           Beginnings/StartingArea), not expected steady-state. Never
           ``location=None``: a config gap the player can't fix must not
           block their finalize.
        4. None — only when even the canonical fallback room hasn't been
           seeded (e.g. a raw DB that never ran the Big Button). Logged as an
           error; callers must not assume this can't happen.
        """
        if self.selected_beginnings and self.selected_beginnings.starting_room_override:
            return self.selected_beginnings.starting_room_override.objectdb

        if self.selected_area and self.selected_area.default_starting_room:
            return self.selected_area.default_starting_room.objectdb

        from world.character_creation.services import (  # noqa: PLC0415
            resolve_fallback_starting_room,
        )

        # By fixture identity, so a staff rename of the room is honoured (#3818).
        fallback = resolve_fallback_starting_room()
        if fallback is not None:
            logger.warning(
                "CharacterDraft %s has no Beginnings/StartingArea starting room "
                "wired — falling back to the canonical seeded room %r.",
                self.pk,
                fallback.db_key,
            )
            return fallback

        logger.error(
            "CharacterDraft %s has no Beginnings/StartingArea starting room, and "
            "the canonical fallback room is not seeded — character will spawn "
            "with location=None. Run the Big Button seed to fix this.",
            self.pk,
        )
        return None

    def record_stage_visit(self, stage: int) -> None:
        """Remember that this draft has been opened on *stage* (#5199)."""
        DraftStageVisit.objects.get_or_create(draft=self, stage=stage)

    def visited_stages(self) -> list[int]:
        """The stages this draft has been opened on, in order (#5199).

        The stage it stands on now always counts: a new draft has no row yet and is
        open on Origin.
        """
        visited = set(self.stage_visits.values_list("stage", flat=True))
        visited.add(self.current_stage)
        return sorted(visited)

    def get_stage_completion(self) -> dict[int, bool]:
        """
        Check completion status of each stage.

        Returns dict mapping stage number to completion boolean. Derived from
        get_stage_validation_errors(): a stage is complete when it has no errors.
        """
        return self.stage_completion_from(self.get_stage_validation_errors())

    def stage_completion_from(self, errors: StageValidationErrors) -> dict[int, bool]:
        """Completion read off a validator pass the caller already made (#5130).

        A response that carries both the errors and the completion makes one pass
        and reads it both ways; the pass is most of what a draft response costs.
        """
        return {
            stage: not errors.get(stage, []) for stage in self.Stage if stage != self.Stage.REVIEW
        } | {self.Stage.REVIEW: False}

    def get_stage_validation_errors(self) -> StageValidationErrors:
        """
        Get validation errors for each stage.

        Returns dict mapping stage number to list of error messages.
        Empty list means the stage is complete.

        Computed on every call, never cached on the instance. CharacterDraft is
        a SharedMemoryModel, and Evennia's idmapper holds strong references, so
        a memo here is process-wide, not per-request: the first request to
        serialize a draft would freeze its verdict, and every later response —
        the PATCH echo that completes a stage, a reload, and can_submit() — would
        replay it. That showed up as finished stages still wearing the stepper's
        "incomplete" badge and a complete draft refused at submit.
        """
        from world.character_creation.validators import get_all_stage_errors  # noqa: PLC0415

        return get_all_stage_errors(self)

    def _is_heritage_complete(self) -> bool:
        """Check if heritage stage is complete."""
        return not self.get_stage_validation_errors().get(self.Stage.HERITAGE, [])

    def _is_lineage_complete(self) -> bool:
        """Check if lineage stage is complete."""
        return not self.get_stage_validation_errors().get(self.Stage.LINEAGE, [])

    def _get_distinction_bonus(self, modifier_target_name: str, category_name: str) -> int:
        """Sum distinction effect values targeting a specific ModifierTarget."""
        sources = self._distinction_bonus_sources(modifier_target_name, category_name)
        return sum(source.points for source in sources)

    def _distinction_bonus_sources(
        self, modifier_target_name: str, category_name: str
    ) -> list[DistinctionBonusSource]:
        """One source per held distinction feeding a ModifierTarget, ordered by name."""
        from world.distinctions.models import DistinctionEffect  # noqa: PLC0415

        distinctions_data = self.draft_data.get("distinctions", [])
        if not distinctions_data:
            return []

        ranks: dict[int, int] = {
            d["distinction_id"]: d.get("rank", 1)
            for d in distinctions_data
            if d.get("distinction_id")
        }
        if not ranks:
            return []

        effects = DistinctionEffect.objects.filter(
            distinction_id__in=ranks.keys(),
            target__name=modifier_target_name,
            target__category__name=category_name,
        ).select_related("target", "distinction")

        by_key: dict[tuple[str, int], int] = defaultdict(int)
        max_ranks: dict[str, int] = {}
        for effect in effects:
            max_ranks[effect.distinction.name] = effect.distinction.max_rank
            rank = ranks[effect.distinction_id]
            by_key[(effect.distinction.name, rank)] += effect.get_value_at_rank(rank)
        return [
            DistinctionBonusSource(name=name, rank=rank, points=points, max_rank=max_ranks[name])
            for (name, rank), points in sorted(by_key.items())
        ]

    @property
    def magic_training_pool(self) -> MagicTrainingPool:
        """The Magic-skill points this draft spends, with the Tradition's fit bonuses.

        Computed on every call, never memoised (drafts are idmapper-shared). The fit
        bonuses only apply on top of some training (``base > 0``).
        """
        from world.character_creation.magic_training import training_capacity  # noqa: PLC0415
        from world.character_creation.resonance_weights import (  # noqa: PLC0415
            draft_lead_resonance_id,
        )
        from world.magic.models import Gift, Resonance  # noqa: PLC0415
        from world.magic.services.teaching_fit import (  # noqa: PLC0415
            get_teaching_config,
            teaching_fit,
        )
        from world.skills.models import SkillPointBudget  # noqa: PLC0415

        # The breakdown reads biggest first ("Tradition Training, rank 1 20" before
        # "Studious +10"), then by name.
        sources = sorted(
            self._distinction_bonus_sources(MAGIC_TRAINING_POINTS_TARGET, CG_MODIFIER_CATEGORY),
            key=lambda source: (-source.points, source.name),
        )
        base = sum(source.points for source in sources)
        gift_id = self.draft_data.get("selected_gift_id")
        resonance_id = draft_lead_resonance_id(self.draft_data)
        gift = Gift.objects.filter(pk=gift_id).first() if gift_id else None
        resonance = (
            Resonance.objects.select_related("affinity").filter(pk=resonance_id).first()
            if resonance_id
            else None
        )
        affinity = resonance.affinity if resonance is not None else None
        fit = teaching_fit(self.selected_tradition, gift, affinity)
        config = get_teaching_config()
        gift_bonus = config.gift_fit_training_bonus if base > 0 and fit.gift_fit else 0
        affinity_bonus = config.affinity_fit_training_bonus if base > 0 and fit.affinity_fit else 0
        budget = SkillPointBudget.get_active_budget()
        total = base + gift_bonus + affinity_bonus
        total -= total % budget.points_per_tier
        # The skills it can go on: a style skill only when it is the chosen style's (#4921).
        # The Path's skill starts above 0 and so takes that much less of the pool (#5394).
        required_spend = min(total, training_capacity(self, budget.max_skill_value))
        return MagicTrainingPool(
            base=base,
            gift_bonus=gift_bonus,
            affinity_bonus=affinity_bonus,
            total=total,
            required_spend=required_spend,
            fit=fit,
            sources=sources,
        )

    @property
    def starting_technique_picks(self) -> int:
        """How many techniques the player may pick at CG magic stage.

        Base of 1, plus any distinction bonus targeting the
        ``starting_technique_picks`` ModifierTarget in the
        ``character_creation`` ModifierCategory (#2426).
        """
        return 1 + self._get_distinction_bonus(
            STARTING_TECHNIQUE_PICKS_TARGET, CG_MODIFIER_CATEGORY
        )

    @property
    def height_band_bonus(self) -> int:
        """How many height bands above the normal tallest the held cards open (#5315).

        The sum of the cards' effects on the ``max_height_band_bonus`` target in the
        ``height_band`` category; 0 without one.
        """
        return self._get_distinction_bonus(HEIGHT_BAND_BONUS_TARGET, HEIGHT_BAND_CATEGORY)

    def offered_height_bands(self) -> QuerySet[HeightBand]:
        """The height bands this draft may pick: the selectable ones, plus the next
        ``height_band_bonus`` taller bands (#5315)."""
        from world.forms.services import get_cg_height_bands  # noqa: PLC0415

        return get_cg_height_bands(self.height_band_bonus)

    def current_height_band(self) -> HeightBand | None:
        """The offered band that holds the draft's inches for its gender, else the picked one.

        A band's range moves when the gender changes, or when staff change it. The height
        stays and the band follows it, as the band does on a finished character's sheet.
        """
        for band in self.offered_height_bands() if self.height_inches else ():
            shortest, tallest = band.inches_for(self.selected_gender)
            if shortest <= self.height_inches <= tallest:
                return band
        return self.height_band

    @property
    def free_stat_points(self) -> int:
        """The statistics points the held cards buy, in whole stat points (#5317).

        The sum of the cards' effects on the ``attribute_free_points`` target, rounded
        toward zero to a whole stat point, because a statistic is placed in steps of one
        (#5369: +15 gives 10 and -7 takes nothing). This is the only way a card moves
        the statistics budget.
        """
        from world.mechanics.constants import STAT_CATEGORY_NAME  # noqa: PLC0415

        points = self._get_distinction_bonus(ATTRIBUTE_FREE_POINTS_TARGET, STAT_CATEGORY_NAME)
        return int(points / STAT_POINT_VALUE) * STAT_POINT_VALUE

    def calculate_stat_budget(self) -> int:
        """Total stat points: the creation budget, the species' net bonuses and the points
        a card buys (#5223). A card's effect on a statistic or a skill adds nothing (#5317)."""
        species_bonus = sum(self.get_stat_bonuses_from_heritage().values())
        return STAT_CREATION_BUDGET + species_bonus + self.free_stat_points

    def calculate_points_remaining(self) -> int:
        """Budget minus allocated points. 0 = fully allocated."""
        budget = self.calculate_stat_budget()
        # `or {}`: a client that clears the key leaves it holding None (#5199).
        stats = self.draft_data.get("stats") or {}
        if not stats:
            return budget - (STAT_DEFAULT_VALUE * len(REQUIRED_STATS))
        spent = sum(stats.values())
        return budget - spent

    def _append_beginnings_cost(self, breakdown: list[CGPointBreakdownEntry]) -> None:
        """Add the selected Beginnings cost, when it has one."""
        beginnings = self.selected_beginnings
        if beginnings is None or not beginnings.cg_point_cost:
            return
        breakdown.append(
            {
                "category": "heritage",
                "item": beginnings.name,
                "cost": beginnings.cg_point_cost,
            }
        )

    def _append_upbringing_cost(self, breakdown: list[CGPointBreakdownEntry]) -> None:
        """Add the selected Upbringing cost, when one is selected and priced."""
        if self.selected_origin_template_id is None:
            return
        upbringing_cost = self.calculate_upbringing_cost()
        if not upbringing_cost:
            return
        breakdown.append(
            {
                "category": "upbringing",
                "item": self.selected_origin_template.name,
                "cost": upbringing_cost,
            }
        )

    def _append_distinction_costs(self, breakdown: list[CGPointBreakdownEntry]) -> None:
        """Add each priced distinction from the draft data.

        The line names the card as it stands now (#5654): the pick's own copy of the name
        is from when it was taken, and staff may have renamed the card since.
        """
        from world.distinctions.card_words import current_card_names  # noqa: PLC0415

        priced = [
            entry for entry in self.draft_data.get("distinctions", []) if entry.get("cost", 0)
        ]
        names = current_card_names(priced) if priced else {}
        breakdown.extend(
            CGPointBreakdownEntry(
                category="distinction",
                item=names.get(distinction.get("distinction_id"))
                or distinction.get("distinction_name", "Unknown"),
                cost=distinction["cost"],
            )
            for distinction in priced
        )

    def striking_feature_rows(self) -> list[DraftStrikingFeature]:
        """The draft's striking features, oldest first (#5283).

        Read from the table on every call: a marking's rows go with the marking by
        CASCADE, and a list kept on this identity-mapped draft would outlive them. One
        query, with the trait and the marking each row names.
        """
        return list(self.striking_features.select_related("trait", "marking"))

    def coloring_rows(self) -> list[DraftColoring]:
        """The draft's customized colors, one row per feature (#5611).

        Read from the table on every call, as ``striking_feature_rows`` is: a list kept
        on this identity-mapped draft would outlive a row the reconcile pass deleted.
        One query, with the trait and both options each row names.
        """
        return list(self.colorings.select_related("trait", "option", "second_option"))

    def striking_feature_cost(self) -> int:
        """What the draft's striking features cost in CG points (#5283).

        The first ``STRIKING_FEATURES_FREE`` are free and each one after costs
        ``STRIKING_FEATURE_COST`` (owner ruling 2026-11-22). The free part is a count,
        so removing any row gives a point back while more than the free number remain.
        """
        charged = max(0, self.striking_features.count() - STRIKING_FEATURES_FREE)
        return charged * STRIKING_FEATURE_COST

    def _append_striking_feature_cost(self, breakdown: list[CGPointBreakdownEntry]) -> None:
        """One line for every striking feature past the free one; absent at zero."""
        cost = self.striking_feature_cost()
        if cost <= 0:
            return
        breakdown.append(
            {
                "category": "striking_feature",
                "item": "Striking features",
                "cost": cost,
            }
        )

    def _append_enemy_cost(self, breakdown: list[CGPointBreakdownEntry]) -> None:
        """Add the negative CG cost for carrying an enemy."""
        from world.character_creation.enemies import resolve_enemy  # noqa: PLC0415

        enemy = resolve_enemy(self)
        if enemy is None or not enemy.price:
            return
        from world.character_sheets.types import EnemyDegree  # noqa: PLC0415

        breakdown.append(
            {
                "category": "enemy",
                "item": f"{enemy.name or 'Unplaced enemy'}: {EnemyDegree(enemy.degree).label}",
                "cost": -enemy.price,
            }
        )

    def _append_age_cost(self, breakdown: list[CGPointBreakdownEntry]) -> None:
        """Add the underage CG cost when the draft starts below maturity."""
        if self.age is None or self.age >= MATURATION_UNDERAGE_YEAR:
            return
        # The youngest starts buy their youth with a thinner purse (#3635).
        breakdown.append(
            {
                "category": "age",
                "item": f"Starting under {MATURATION_UNDERAGE_YEAR}",
                "cost": UNDERAGE_CG_POINT_COST,
            }
        )

    def _append_species_cost(self, breakdown: list[CGPointBreakdownEntry]) -> None:
        """Add the total gift cost for the selected species."""
        if self.selected_species_id is None:
            return
        from world.species.layers import layered_display_name  # noqa: PLC0415
        from world.species.services import total_species_gift_cost  # noqa: PLC0415

        # The species' own price (#4124, eternal youth) rides the same line as its
        # gift grants.
        # A layered species pays for both layers (#5612): its own price and its base's.
        base = self.layered_base_species
        species_cost = (
            total_species_gift_cost(self.selected_species, base)
            + self.selected_species.cg_point_cost
            + (base.cg_point_cost if base is not None else 0)
        )
        if not species_cost:
            return
        breakdown.append(
            {
                "category": "species",
                "item": layered_display_name(self.selected_species, base),
                "cost": species_cost,
            }
        )

    def _append_personalization_costs(self, breakdown: list[CGPointBreakdownEntry]) -> None:
        """One line per creation personalization pick, at the option's own cost (#4099)."""
        from world.magic.models import Technique  # noqa: PLC0415
        from world.magic.services.creation_personalization import (  # noqa: PLC0415
            parse_personalization_picks,
            priced_personalization_lines,
        )

        picks = parse_personalization_picks(
            self.draft_data.get(TECHNIQUE_PERSONALIZATIONS_KEY),
            technique_ids=self.draft_data.get("selected_technique_ids") or [],
        )
        if not picks:
            return
        techniques_by_id = Technique.objects.in_bulk([p.technique_id for p in picks])
        breakdown.extend(
            CGPointBreakdownEntry(
                category="magic",
                item=f"{line.technique_name}: {line.option_name}",
                cost=line.cost,
            )
            for line in priced_personalization_lines(picks, techniques_by_id=techniques_by_id)
        )

    def calculate_cg_points_breakdown(self) -> list[CGPointBreakdownEntry]:
        """
        Build itemized breakdown of CG point costs from actual data sources.

        Returns:
            List of typed dicts with category, item, and cost keys.
        """
        breakdown: list[CGPointBreakdownEntry] = []
        self._append_beginnings_cost(breakdown)
        self._append_upbringing_cost(breakdown)
        self._append_distinction_costs(breakdown)
        self._append_striking_feature_cost(breakdown)
        self._append_enemy_cost(breakdown)
        self._append_age_cost(breakdown)
        self._append_species_cost(breakdown)
        self._append_personalization_costs(breakdown)
        return breakdown

    def calculate_cg_points_spent(self) -> int:
        """
        Calculate total CG points spent from actual data sources.

        Derived from breakdown to guarantee consistency.

        Returns:
            Total CG points spent
        """
        return sum(entry["cost"] for entry in self.calculate_cg_points_breakdown())

    def calculate_cg_points_remaining(self) -> int:
        """
        Calculate remaining CG points.

        Returns:
            Number of CG points remaining (can be negative if over budget)
        """
        starting = CGPointBudget.get_active_budget()
        spent = self.calculate_cg_points_spent()
        return starting - spent

    @property
    def layered_base_species(self) -> Species | None:
        """The Life Before Undeath this draft carries, or None (#5612).

        Set only when the selected species is layered and a base is chosen; a stale
        base left over from an earlier layered pick does not count. A species born
        into its layer (a Dhampir, ``Species.base_from_parent``) is never asked: its
        base is the claimed slot's dominant vampire parent's base species.
        """
        species = self.selected_species
        if species is None or not species.is_layered:
            return None
        if not species.base_from_parent:
            return self.selected_base_species
        if self.claimed_kin_slot_id is None:
            return None
        from world.character_creation.validators import (  # noqa: PLC0415
            get_draft_parent_lines,
        )

        dominant = next(
            (line for line in get_draft_parent_lines(self) if line.is_dominant_role), None
        )
        return dominant.base_species if dominant is not None and dominant.is_layered else None

    def get_stat_bonuses_from_heritage(self) -> dict[str, int]:
        """
        Get stat bonuses from selected species.

        Returns:
            Dict mapping stat names to bonus values (e.g., {"strength": 10})
        """
        if not self.selected_species:
            return {}
        # A layered species carries its base's bonuses too (#5612): a Human Vampire
        # has Human's and Vampire's, added together stat by stat.
        totals: dict[str, int] = dict(self.selected_species.get_stat_bonuses_dict())
        base = self.layered_base_species
        if base is not None:
            for stat, value in base.get_stat_bonuses_dict().items():
                totals[stat] = totals.get(stat, 0) + value
        return totals

    def calculate_final_stats(self) -> dict[str, int]:
        """Return allocated stats (stored units, 10-50). No bonuses applied on top."""
        # `or {}`: a client that clears the key leaves it holding None (#5199).
        stats = self.draft_data.get("stats") or {}
        return {name: stats.get(name, STAT_DEFAULT_VALUE) for name in REQUIRED_STATS}

    def _is_attributes_complete(self) -> bool:
        """Check if the Attributes & Skills stage is complete (stats + skill allocation)."""
        return not self.get_stage_validation_errors().get(self.Stage.ATTRIBUTES, [])

    def _is_path_complete(self) -> bool:
        """Check Stage 5 (Path) completion status."""
        return not self.get_stage_validation_errors().get(self.Stage.PATH, [])

    def _check_allocation_ceiling(self, values: Iterable[int], maximum: int, noun: str) -> None:
        """No single allocation may exceed the character-generation ceiling or be below 0.

        The budget sums the values, so one below 0 would pay for the others (#5034).
        """
        for value in values:
            if value < 0:
                msg = f"{noun} value ({value}) is below 0."
                raise serializers.ValidationError(msg)
            if value > maximum:
                msg = f"{noun} value ({value}) exceeds maximum allowed ({maximum})."
                raise serializers.ValidationError(msg)

    def _check_specialization_parents(
        self, skills: dict, specializations: dict, budget: SkillPointBudget
    ) -> None:
        """A specialization only unlocks once its parent skill sits at the threshold.

        The per-row ``get(pk=...)`` is deliberate, not an N+1: Specialization is a
        SharedMemoryModel over an authored catalog, so a pk lookup is answered from
        the identity map and costs no query once the catalog is warm (see
        ``core.managers.CachedAllMixin``, #1846). A ``pk__in`` batch is not a pk
        lookup, so it would bypass the map and issue a query on every call instead.
        """
        from world.skills.models import Specialization  # noqa: PLC0415

        for spec_id, spec_value in specializations.items():
            if spec_value <= 0:
                continue
            try:
                spec = Specialization.objects.get(pk=int(spec_id))
            except Specialization.DoesNotExist:
                msg = f"Invalid specialization ID: {spec_id}."
                raise serializers.ValidationError(msg) from None
            parent_value = skills.get(str(spec.parent_skill_id), 0)
            if parent_value < budget.specialization_unlock_threshold:
                msg = (
                    f"Specialization '{spec.name}' requires parent skill "
                    f"at {budget.specialization_unlock_threshold} or higher "
                    f"(current: {parent_value})."
                )
                raise serializers.ValidationError(msg)

    def validate_path_skills(self) -> None:
        """
        Validate skill point allocation data.

        Skill allocation is now part of the Attributes & Skills stage
        (formerly validated as part of the "Path & Skills" stage, #2426) —
        the method name is kept since ``draft_data["skills"]``/
        ``draft_data["specializations"]`` are unchanged.

        Raises:
            rest_framework.serializers.ValidationError: If validation fails,
                with specific error message describing the issue.

        Checks:
        - Total points spent <= budget
        - Specializations only where parent >= threshold
        - No values exceed CG max
        - No points in a Magic skill or one of its specializations (#4457)
        """
        from world.skills.models import SkillPointBudget  # noqa: PLC0415

        budget = SkillPointBudget.get_active_budget()
        skills = self.draft_data.get("skills", {})
        specializations = self.draft_data.get("specializations", {})

        total_spent = sum(skills.values()) + sum(specializations.values())
        if total_spent > budget.total_points:
            msg = f"Total skill points ({total_spent}) exceeds budget ({budget.total_points})."
            raise serializers.ValidationError(msg)

        self._check_allocation_ceiling(skills.values(), budget.max_skill_value, "Skill")
        self._check_allocation_ceiling(
            specializations.values(), budget.max_specialization_value, "Specialization"
        )
        self._check_specialization_parents(skills, specializations, budget)
        self._check_no_magic_points(skills, specializations)

    def _check_no_magic_points(self, skills: dict, specializations: dict) -> None:
        """CG skill points never buy a Magic skill or one of its specializations (#4457).

        Magic skills come only from the schooling stance's floor, so points in one (or
        in a specialization whose parent is one) are refused by name, in name order.
        """
        from world.magic.services.magic_skills import magic_category_skills  # noqa: PLC0415
        from world.skills.models import Specialization  # noqa: PLC0415

        spent_skill_ids = {int(pk) for pk, value in skills.items() if value > 0}
        spent_spec_ids = {int(pk) for pk, value in specializations.items() if value > 0}
        if not spent_skill_ids and not spent_spec_ids:
            return
        magic_skills = magic_category_skills()
        names = {
            *magic_skills.filter(pk__in=spent_skill_ids).values_list("name", flat=True),
            *Specialization.objects.filter(
                pk__in=spent_spec_ids, parent_skill__in=magic_skills
            ).values_list("name", flat=True),
        }
        if names:
            msg = f"{MAGIC_SKILL_POINTS_REFUSAL}{', '.join(sorted(names))}."
            raise serializers.ValidationError(msg)

    def _is_appearance_complete(self) -> bool:
        """Check if appearance stage is complete."""
        return not self.get_stage_validation_errors().get(self.Stage.APPEARANCE, [])

    def _is_identity_complete(self) -> bool:
        """Check if identity stage is complete."""
        return not self.get_stage_validation_errors().get(self.Stage.IDENTITY, [])

    def can_submit(self) -> bool:
        """Check if all required stages are complete for submission."""
        completion = self.get_stage_completion()
        # All stages except REVIEW must be complete
        required_stages = [s for s in self.Stage if s != self.Stage.REVIEW]
        return all(completion.get(stage, False) for stage in required_stages)


SOFT_DELETE_DAYS = 14


class DraftStageVisit(SharedMemoryModel):
    """One stage a draft has been opened on (#5199).

    The stage list shows what a stage still asks only once the player has opened that
    stage (owner ruling 2026-11-18); until then the row is the stage's name alone. The
    visits are kept here so a reload or another device shows the same list. A row per
    stage, like ``DraftMarking``, and not a key in ``draft_data`` (ADR-0007): the client
    merges ``draft_data`` on every save and must not be able to write this.

    Written by ``CharacterDraft.record_stage_visit`` when the draft's ``current_stage``
    changes. Play state: the rows go with the draft.
    """

    draft = models.ForeignKey(
        CharacterDraft,
        on_delete=models.CASCADE,
        related_name="stage_visits",
    )
    stage = models.PositiveSmallIntegerField(choices=Stage.choices)

    class Meta:
        ordering = ["stage"]
        constraints = [
            models.UniqueConstraint(fields=["draft", "stage"], name="draftstagevisit_unique")
        ]

    def __str__(self) -> str:
        return f"{self.draft} opened on {self.get_stage_display()}"


class DraftMarking(SharedMemoryModel):
    """A body marking authored during CG (#2985), materialized onto the created
    TRUE ``CharacterForm`` at finalization via ``grant_marking``.

    The first per-row draft child model in CG (other stages ride ``draft_data``
    or draft FKs) — a real model rather than JSON per ADR-0007, since markings
    are structured rows the finalizer copies verbatim.
    """

    draft = models.ForeignKey(
        CharacterDraft,
        on_delete=models.CASCADE,
        related_name="markings",
    )
    body_region = models.CharField(max_length=20, choices=BodyRegion.choices)
    kind = models.CharField(max_length=20, choices=MarkingKind.choices)
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "Draft Marking"
        verbose_name_plural = "Draft Markings"

    def __str__(self) -> str:
        return f"{self.draft}: {self.name} ({self.get_body_region_display()})"


class DraftStrikingFeature(SharedMemoryModel):
    """One striking feature on a draft (#5283): a quality on one feature.

    A feature is a form trait the species offers (eye color) or one of the draft's
    markings (a scar); the quality is Alluring, Menacing or Majestic. At finalize each
    row becomes a ``CharacterModifier`` on the quality's target through
    ``world.forms.services.striking.add_striking_feature``; until then there is no
    character to hold one, so the rows live here.

    A table and not a key in ``draft_data`` (ADR-0007), like ``DraftMarking``: a row on
    a marking goes when the marking goes (CASCADE), with no cleanup code and no stale
    count. The player's description of the feature is not stored here. A trait's is the
    descriptor in ``draft_data["form_trait_descriptors"]`` and a marking's is
    ``DraftMarking.description``, each kept once for the feature, which is why a second
    quality on the same feature has nothing of its own to type.

    ``draft`` is on every row, a marking's too, where it repeats ``marking.draft``. That
    is deliberate: a trait row has no other way to name its draft, and one column for
    both kinds keeps the count and the list one query each. The serializer refuses a
    marking of another draft.

    Play state: the rows go with the draft.
    """

    draft = models.ForeignKey(
        CharacterDraft,
        on_delete=models.CASCADE,
        related_name="striking_features",
    )
    trait = models.ForeignKey(
        "arxii.FormTrait",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="draft_striking_features",
        help_text="The form trait this striking feature sits on (eye color, hair color).",
    )
    marking = models.ForeignKey(
        DraftMarking,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="striking_features",
        help_text="The draft marking this striking feature sits on.",
    )
    quality = models.CharField(max_length=20, choices=StrikingQuality.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
        verbose_name = "Draft striking feature"
        verbose_name_plural = "Draft striking features"
        constraints = [
            models.CheckConstraint(
                # Exactly one feature is named.
                condition=(
                    models.Q(trait__isnull=False, marking__isnull=True)
                    | models.Q(trait__isnull=True, marking__isnull=False)
                ),
                name="draftstrikingfeature_one_feature",
            ),
            models.UniqueConstraint(
                fields=["draft", "trait", "quality"],
                condition=models.Q(trait__isnull=False),
                name="draftstrikingfeature_trait_quality_once",
            ),
            models.UniqueConstraint(
                fields=["marking", "quality"],
                condition=models.Q(marking__isnull=False),
                name="draftstrikingfeature_marking_quality_once",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.draft}: {self.get_quality_display()} {self.feature_name}"

    @property
    def feature_name(self) -> str:
        """The feature as a person reads it: the trait's display name or the marking's name."""
        if self.marking_id is not None:
            return self.marking.name
        if self.trait_id is not None:
            return self.trait.display_name
        return ""


class DraftColoring(SharedMemoryModel):
    """How a draft customizes one color feature (#5611): shade, pattern, second color.

    The pick itself stays where it was, the option id in ``draft_data["form_traits"]``.
    This row adds what a named color cannot say: the exact shade of that pick, a second
    color and where it sits, and the player's own words for a color the species does not
    normally have. A feature never opened in Customize has no row. At finalize the row becomes
    the form value's ``pattern`` and its ``forms.NaturalColor`` rows.

    A table and not a key in ``draft_data`` (ADR-0007), like ``DraftStrikingFeature``.

    ``option`` repeats the pick on purpose. It is the option the shade was worked out
    for, so a pick that has since moved to another option is told apart from one that
    has not: ``coloring.reconcile_colorings`` clears the shade of a row whose ``option``
    is no longer the pick, and no reader uses a row that disagrees with the pick.

    One row holds both colors because a pattern places exactly one second color. The
    second color's columns are all blank when ``pattern`` is.

    Play state: the rows go with the draft.
    """

    draft = models.ForeignKey(
        CharacterDraft,
        on_delete=models.CASCADE,
        related_name="colorings",
    )
    trait = models.ForeignKey(
        "arxii.FormTrait",
        on_delete=models.CASCADE,
        related_name="draft_colorings",
        help_text="The color feature this customizes (hair color, eye color, skin tone).",
    )
    option = models.ForeignKey(
        "arxii.FormTraitOption",
        on_delete=models.CASCADE,
        related_name="draft_colorings",
        help_text="The picked option this shade was worked out for.",
    )
    color_hex = models.CharField(
        max_length=7,
        blank=True,
        help_text="The exact color, as #rrggbb. Blank is the option's own color.",
    )
    shade = models.CharField(max_length=10, choices=ColorShade.choices, blank=True, default="")
    description = models.CharField(max_length=COLOR_DESCRIPTION_MAX_LENGTH, blank=True)
    pattern = models.CharField(
        max_length=20,
        choices=ColorPattern.choices,
        blank=True,
        default="",
        help_text="Where the second color sits. Blank for a feature of one color.",
    )
    second_option = models.ForeignKey(
        "arxii.FormTraitOption",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="draft_second_colorings",
        help_text="The second color of a pattern.",
    )
    second_color_hex = models.CharField(max_length=7, blank=True)
    second_shade = models.CharField(
        max_length=10, choices=ColorShade.choices, blank=True, default=""
    )
    second_description = models.CharField(max_length=COLOR_DESCRIPTION_MAX_LENGTH, blank=True)

    class Meta:
        ordering = ["id"]
        verbose_name = "Draft coloring"
        verbose_name_plural = "Draft colorings"
        constraints = [
            models.UniqueConstraint(
                fields=["draft", "trait"], name="draftcoloring_one_per_feature"
            ),
            models.CheckConstraint(
                # A pattern has a second color, and only a pattern holds anything of one.
                condition=(
                    models.Q(
                        pattern="",
                        second_option__isnull=True,
                        second_color_hex="",
                        second_shade="",
                        second_description="",
                    )
                    | (~models.Q(pattern="") & models.Q(second_option__isnull=False))
                ),
                name="draftcoloring_second_color_with_pattern",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.draft}: {self.trait.display_name} coloring"


class DraftApplication(SharedMemoryModel):
    """Tracks the review lifecycle of a character draft submission."""

    draft = models.OneToOneField(
        CharacterDraft,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="application",
    )
    player_account = models.ForeignKey(
        AccountDB,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="submitted_applications",
        help_text="The player who submitted this application (survives draft deletion).",
    )
    character_name = models.CharField(
        max_length=255,
        blank=True,
        help_text="Character name populated at approval time (survives draft deletion).",
    )
    status = models.CharField(
        max_length=30,
        choices=ApplicationStatus.choices,
        default=ApplicationStatus.SUBMITTED,
    )
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewer = models.ForeignKey(
        AccountDB,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="claimed_applications",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    submission_notes = models.TextField(
        blank=True,
        help_text="Player's notes about the character submission.",
    )
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Set on deny/withdraw for soft-delete grace period.",
    )
    invited_via = models.ForeignKey(
        "arxii.GameInvite",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="applications",
        help_text=(
            "If the applicant arrived via a game invite, the invite that "
            "brought them. Set by annotate_application() during submission."
        ),
    )

    class Meta:
        verbose_name = "Draft Application"
        verbose_name_plural = "Draft Applications"

    def __str__(self) -> str:
        name = self.draft or self.character_name or "Unknown"
        return f"Application for {name} ({self.get_status_display()})"

    @property
    def is_locked(self) -> bool:
        """Draft is locked (read-only for player) when submitted or in review."""
        return self.status in (ApplicationStatus.SUBMITTED, ApplicationStatus.IN_REVIEW)

    @property
    def is_terminal(self) -> bool:
        """Application is in a terminal state (approved, denied, withdrawn)."""
        return self.status in (
            ApplicationStatus.APPROVED,
            ApplicationStatus.DENIED,
            ApplicationStatus.WITHDRAWN,
        )

    @property
    def is_editable(self) -> bool:
        """Draft is editable when revisions are requested."""
        return self.status == ApplicationStatus.REVISIONS_REQUESTED

    @cached_property
    def cached_comments(self) -> list:
        """The application's thread, oldest first, with each comment's author.

        Cleared when a comment is saved or deleted, through
        ``DraftApplicationComment.related_cache_fields``. A queryset ``update`` or
        ``delete`` on comments does not clear it.
        """
        return list(self.comments.select_related("author"))


class DraftApplicationComment(RelatedCacheClearingMixin, SharedMemoryModel):
    """A comment or status change event in an application's conversation thread."""

    #: Clears ``DraftApplication.cached_comments``, which outlives the request (#5746).
    related_cache_fields: ClassVar[list[str]] = ["application"]

    application = models.ForeignKey(
        DraftApplication,
        on_delete=models.CASCADE,
        related_name="comments",
    )
    author = models.ForeignKey(
        AccountDB,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        help_text="Null for system-generated status change events.",
    )
    text = models.TextField()
    comment_type = models.CharField(
        max_length=20,
        choices=CommentType.choices,
        default=CommentType.MESSAGE,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "Application Comment"
        verbose_name_plural = "Application Comments"
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"{self.get_comment_type_display()} on {self.application} at {self.created_at}"


class CGExplanation(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """Key-value store for admin-editable CG explanatory text.

    Each row is one piece of CG copy (heading, intro, description, etc.).
    The key matches what the frontend expects (e.g. "origin_heading").
    Staff can add new keys directly in the admin without migrations.
    """

    key = models.CharField(max_length=100, unique=True)
    text = models.TextField(blank=True)
    help_text = models.TextField(blank=True, help_text="Reminder of which CG stage uses this key")

    objects = NaturalKeyManager()

    class Meta:
        verbose_name = "CG Explanation"
        verbose_name_plural = "CG Explanations"

    class NaturalKeyConfig:
        fields = ["key"]

    def __str__(self) -> str:
        return self.key

    @property
    def is_heading(self) -> bool:
        """A heading finds its help entry by its words, so rewording one moves the entry."""
        return self.key.endswith(CG_HEADING_KEY_SUFFIX)

    def stored_text(self) -> str | None:
        """The text the database holds for this row, or None before its first save."""
        if self.pk is None:
            return None
        return type(self).objects.filter(pk=self.pk).values_list("text", flat=True).first()

    def clean(self) -> None:
        """Refuse a reworded heading that would land on another help entry's words."""
        super().clean()
        old = self.stored_text()
        if old is not None and self.is_heading:
            conflict = heading_rename_conflict(old, self.text)
            if conflict is not None:
                raise ValidationError({"text": conflict})

    def keep_version(self, old: str, *, saved_by: AccountDB | None) -> None:
        """Keep ``old`` as an earlier version of this row's text, once.

        Nothing is kept for an empty text, or when the newest version is already these
        words (the caller that knows who is saving recorded it first).
        """
        if not old:
            return
        newest = (
            CGExplanationVersion.objects.filter(explanation=self)
            .order_by("-id")
            .values_list("text", flat=True)
            .first()
        )
        if newest == old:
            return
        CGExplanationVersion.objects.create(explanation=self, text=old, saved_by=saved_by)

    def save(self, *args: Any, **kwargs: Any) -> None:
        """Keep the text this save replaces and keep a reworded heading's help entry (#5346).

        Done here so that every writer is covered: the in-place staff editor, the admin
        page, the Authoring Workbench and a shell. The first two record the replaced text
        themselves, with the account that saved; ``keep_version`` records a text once, so
        the two never double up. A rename onto another help entry's words raises
        ``ValidationError`` before anything is written.
        """
        old = self.stored_text()
        if old is not None and old != self.text:
            if self.is_heading:
                follow_heading_rename(old, self.text)
            self.keep_version(old, saved_by=None)
        super().save(*args, **kwargs)


class CGExplanationVersion(SharedMemoryModel):
    """A text a ``CGExplanation`` row held before a save replaced it (#5346).

    Written by ``services.save_cg_copy`` before it overwrites a heading or a paragraph,
    from the in-place staff editor and from the admin page alike, so no edit loses the
    words that were there. Full text per row. ``saved_by`` is the account whose save
    replaced it.
    """

    explanation = models.ForeignKey(
        CGExplanation,
        on_delete=models.CASCADE,
        related_name="versions",
    )
    text = models.TextField(blank=True, help_text="The full text as it stood.")
    created_at = models.DateTimeField(auto_now_add=True)
    saved_by = models.ForeignKey(
        "accounts.AccountDB",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="The account whose save replaced this text.",
    )

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "CG Explanation version"
        verbose_name_plural = "CG Explanation versions"

    def __str__(self) -> str:
        return f"{self.explanation.key} @ {self.created_at:%Y-%m-%d}"


class TraditionStateLine(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """The standard words for one tradition state, and the drawback it carries (#3675).

    Three rows, one per ``TraditionState``, shared by every Beginning. The price a
    player sees is the carried distinction's own ``cost_per_rank``; nothing here is
    typed as a number. Must never name what a character discovers in play.
    """

    state = models.CharField(max_length=20, choices=TraditionState.choices, unique=True)
    entry_line = models.CharField(
        max_length=120,
        help_text="The line printed on every tradition entry in this state.",
    )
    carries = models.ForeignKey(
        "arxii.Distinction",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="carried_by_state_lines",
        help_text="The drawback picking a tradition in this state carries into the draft.",
    )

    objects = NaturalKeyManager()

    class Meta:
        verbose_name = "Tradition state line"
        verbose_name_plural = "Tradition state lines"
        ordering = ["state"]

    class NaturalKeyConfig:
        fields = ["state"]

    def __str__(self) -> str:
        return self.get_state_display()

    @property
    def price(self) -> int:
        return self.carries.cost_per_rank if self.carries_id else 0


class SchoolingLine(NaturalKeyMixin, CreditedContent, SharedMemoryModel):
    """One line of the standard schooling set under a living tradition (#3675).

    Rank 0 grants nothing; rank N grants ``grants`` at rank N. Price is derived:
    ``grants.cost_per_rank * rank``. Staff author the three rows on the tradition
    slate page; read by the tradition serializer to draw the stances under a
    living tradition and by the offers module to open a Tradition Training offer.

    The Magic-skill training points a stance gives (slice 2 of #4659) are not a column
    here: they are the ``magic_training_points`` effect of ``grants`` at this line's
    rank, read by ``CharacterDraft.magic_training_pool``. Rank 0 grants nothing.
    """

    rank = models.PositiveSmallIntegerField(unique=True)
    name = models.CharField(max_length=80, help_text="The stance name the player picks.")
    player_line = models.CharField(max_length=200, help_text="The line under the name.")
    grants = models.ForeignKey(
        "arxii.Distinction",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="granted_by_schooling_lines",
        help_text="The distinction this line grants, at this line's rank.",
    )

    objects = NaturalKeyManager()

    class Meta:
        verbose_name = "Schooling line"
        verbose_name_plural = "Schooling lines"
        ordering = ["rank"]

    class NaturalKeyConfig:
        fields = ["rank"]

    def __str__(self) -> str:
        return f"{self.rank}: {self.name}"

    @property
    def price(self) -> int:
        return self.grants.cost_per_rank * self.rank if self.grants_id else 0


def _at_most_one_of(unset_values: dict[str, object]) -> models.Q:
    """A ``Q`` true when at most one of ``unset_values``' fields is set.

    Each key is a field and its value what "unset" looks like (``None`` for an FK,
    ``""`` for a choice). Every pair of fields must have at least one side unset.
    """
    fields = list(unset_values)
    q = models.Q()
    for i, a in enumerate(fields):
        for b in fields[i + 1 :]:
            q &= models.Q(**{a: unset_values[a]}) | models.Q(**{b: unset_values[b]})
    return q


class DistinctionOffer(
    RelatedCacheClearingMixin, NaturalKeyMixin, CreditedContent, SharedMemoryModel
):
    """One line that shows a distinction in one CG chapter (#3675).

    Lets staff say where a distinction is offered, what opens it there, and how
    it arrives. Read by ``world.character_creation.offers`` for every chapter;
    a distinction with no active offer is never shown in CG. FK direction per
    ADR-0010: this row is the specific side.
    """

    #: Saving or deleting an offer drops its opener's cached properties, which
    #: is where ``GlimpseTag.offers`` (``world.magic.models.glimpse``) lives.
    #: A cascade or a ``queryset.delete()`` bypasses ``Model.delete()`` and
    #: never gets here - ``PrunedCachedProperty``'s own pk check is what covers
    #: those (ADR-0298, mirroring ``OriginTemplateSlot.related_cache_fields``).
    related_cache_fields: ClassVar[list[str]] = [
        "glimpse_tag",
        "origin_choice",
        "schooling_line",
        "enemy_reason",
        "appearance_section",
        "beat",
    ]

    distinction = models.ForeignKey(
        "arxii.Distinction", on_delete=models.PROTECT, related_name="offers"
    )
    chapter = models.CharField(max_length=20, choices=OfferChapter.choices)
    arrives_as = models.CharField(
        max_length=10, choices=OfferArrival.choices, default=OfferArrival.CHOICE
    )
    name = models.CharField(
        max_length=80, blank=True, help_text="Stance name; blank means the distinction's name."
    )
    player_line = models.CharField(max_length=200, blank=True)
    #: The heading a beat's answers sit under on the life page (#4872): "Treatment",
    #: "Childhood Events". Blank means no heading. Read by the leaf, which groups the
    #: Backgrounds grid by it and counts each group; authored on the paste's beat token.
    group = models.CharField(
        max_length=60,
        blank=True,
        default="",
        help_text="Backgrounds: the heading this card is listed under.",
    )
    sort_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)
    glimpse_tag = models.ForeignKey(
        "arxii.GlimpseTag",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="distinction_offers",
        help_text="Glimpse chapter only: the answer that gives this card.",
    )
    #: #5292: the card that marks a Glimpse the character does not remember. A line
    #: names an answer or a memory state, never both (``enemy_degree`` is the same
    #: shape: an opener that is a fixed choice).
    glimpse_memory = models.CharField(
        max_length=12,
        choices=[
            (value, label)
            for value, label in GlimpseMemory.choices
            if value in GLIMPSE_MEMORY_MARKED
        ],
        blank=True,
        default="",
        db_default="",
        help_text=(
            "Glimpse chapter only: the memory state (blacked out or no memory) that gives "
            "this card, in place of an answer."
        ),
    )
    origin_choice = models.ForeignKey(
        OriginTemplateSlotChoice,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="distinction_offers",
        help_text="Lineage chapter only: the answer that opens this offer.",
    )
    schooling_line = models.ForeignKey(
        SchoolingLine,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="distinction_offers",
        help_text="Tradition step only: the schooling line that opens this offer.",
    )
    enemy_reason = models.ForeignKey(
        EnemyReason,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="distinction_offers",
        help_text="An enemy only: the reason that opens this offer (#3709).",
    )
    enemy_degree = models.CharField(
        max_length=10,
        choices=EnemyDegree.choices,
        blank=True,
        help_text=(
            "An enemy only: the degree (ruined or destroy) that opens this "
            "offer; the mark a degree bundles (#3709)."
        ),
    )
    appearance_section = models.ForeignKey(
        AppearanceSection,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="distinction_offers",
        help_text="Appearance only: the section this offer sits in (#3709).",
    )
    #: The Beginnings that pin this line into the few shown at rest (#3709); every
    #: other line in the block folds under "See N more". Read by ``offers.offers_for``.
    beat = models.ForeignKey(
        LifeBeat,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="distinction_offers",
        help_text="Backgrounds only: the beat this offer is an answer on (#4124).",
    )
    unlocked_by = models.ForeignKey(
        "arxii.Distinction",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="unlocked_offers",
        help_text=(
            "Final Touches only: the card a draft must hold for this line to show "
            "(#4846, slice 5 of #4813)."
        ),
    )
    first_look = models.ManyToManyField(
        Beginnings,
        through="OfferFirstLook",
        blank=True,
        related_name="first_look_offers",
    )

    objects = NaturalKeyManager()

    #: Every opener field, and the chapter each belongs to. An FK opener is set when
    #: its id is; a choice opener when its value is non-blank.
    OPENER_FIELDS: ClassVar[tuple[str, ...]] = (
        "schooling_line",
        "glimpse_tag",
        "glimpse_memory",
        "origin_choice",
        "enemy_reason",
        "enemy_degree",
        "appearance_section",
        "beat",
        "unlocked_by",
    )

    class Meta:
        verbose_name = "Distinction offer"
        verbose_name_plural = "Distinction offers"
        ordering = ["chapter", "sort_order", "id"]
        constraints = [
            models.CheckConstraint(
                # At most one opener set: every pair has at least one side unset.
                condition=_at_most_one_of(
                    {
                        "glimpse_tag": None,
                        "origin_choice": None,
                        "schooling_line": None,
                        "enemy_reason": None,
                        "appearance_section": None,
                        "beat": None,
                        "unlocked_by": None,
                        "enemy_degree": "",
                        "glimpse_memory": "",
                    }
                ),
                name="distinctionoffer_at_most_one_opener",
            ),
            # The personality grid takes no opener (#5381, as Identity did, #5255), so
            # nothing else tells two of a card's lines there apart: the card would be
            # drawn twice, and the two rows would share one natural key. A partial unique
            # index, PostgreSQL and SQLite both.
            models.UniqueConstraint(
                fields=["distinction"],
                condition=models.Q(chapter=OfferChapter.PERSONALITY),
                name="distinctionoffer_one_personality_line",
                violation_error_message=PERSONALITY_LINE_TAKEN,
            ),
        ]

    class NaturalKeyConfig:
        fields = [
            "distinction",
            "chapter",
            "glimpse_tag",
            "glimpse_memory",
            "origin_choice",
            "schooling_line",
            "enemy_reason",
            "enemy_degree",
            "appearance_section",
            "beat",
            "unlocked_by",
        ]
        dependencies = ["arxii.Distinction"]

    _OPENERS_FOR_CHAPTER: ClassVar[dict[OfferChapter, tuple[str, ...]]] = {
        OfferChapter.TRADITION_STEP: ("schooling_line",),
        OfferChapter.GLIMPSE: ("glimpse_tag", "glimpse_memory"),
        OfferChapter.LINEAGE: ("origin_choice",),
        OfferChapter.APPEARANCE: ("appearance_section",),
        OfferChapter.ENEMY: ("enemy_reason", "enemy_degree"),
        OfferChapter.BACKGROUNDS: ("beat",),
        OfferChapter.FINAL_TOUCHES: ("unlocked_by",),
        # The personality grid (#5381) is its own opener: a line there names no row.
        OfferChapter.PERSONALITY: (),
    }

    def __str__(self) -> str:
        return f"{self.distinction} in {self.get_chapter_display()}"

    @property
    def shown_name(self) -> str:
        """The name a player reads on this line: its own, or the card's when it has none.

        Every reader of a line's name calls this. A blank ``name`` is kept blank when the
        line is saved (#5650), so a renamed card shows its new name at once; until then
        ``save`` copied the card's name in, and a later rename left the old one behind.
        """
        return self.name or self.distinction.name

    def save(self, *args: object, **kwargs: object) -> None:
        if self.chapter == OfferChapter.GLIMPSE:
            # A Glimpse card comes free with its answer or memory state (#5292); it is
            # never a priced choice, so staff do not pick how it arrives.
            self.arrives_as = OfferArrival.BUNDLED
        super().save(*args, **kwargs)

    @property
    def chapter_opener_fields(self) -> tuple[str, ...]:
        """The opener fields this offer's chapter accepts: exactly one must be set, or
        none where the tuple is empty (the personality grid, #5381)."""
        chapter = offer_chapter_or_none(self.chapter)
        return self._OPENERS_FOR_CHAPTER[chapter] if chapter is not None else ()

    def _opener_is_set(self, field: str) -> bool:
        if field in ("enemy_degree", "glimpse_memory"):
            return bool(getattr(self, field))
        if getattr(self, f"{field}_id") is not None:
            return True
        # An inline row under an unsaved parent (the beat admin, #4124) has the
        # opener assigned as an object with no pk yet; the cached relation counts.
        relation = self._meta.get_field(field)
        return relation.is_cached(self) and relation.get_cached_value(self) is not None

    @property
    def set_openers(self) -> list[str]:
        """The opener fields that carry a value right now."""
        return [f for f in self.OPENER_FIELDS if self._opener_is_set(f)]

    @property
    def opener_key(self) -> str:
        """A stable string naming what opens this offer, for grouping on the leaf (#3709).

        ``reason:<id>``, ``degree:ruined``, ``section:<id>``, ``memory:no_memory``; the
        opener's own id for the older chapters; ``""`` when nothing is set (a
        personality line).
        """
        if self.glimpse_memory:
            return f"memory:{self.glimpse_memory}"
        if self.enemy_reason_id is not None:
            return f"reason:{self.enemy_reason_id}"
        if self.enemy_degree:
            return f"degree:{self.enemy_degree}"
        if self.appearance_section_id is not None:
            return f"section:{self.appearance_section_id}"
        for field, word in self._ROW_OPENER_KEY_WORDS.items():
            row_id = getattr(self, f"{field}_id")
            if row_id is not None:
                return f"{word}:{row_id}"
        return ""

    #: The row openers and the word their ``opener_key`` starts with (#3709, #4124, #4846).
    _ROW_OPENER_KEY_WORDS: ClassVar[dict[str, str]] = {
        "glimpse_tag": "tag",
        "origin_choice": "choice",
        "schooling_line": "schooling",
        "beat": "beat",
        "unlocked_by": "unlocked",
    }

    def clean(self) -> None:
        super().clean()
        set_openers = self.set_openers
        if len(set_openers) > 1:
            at_most_one_opener_message = "An offer is opened by at most one thing."
            raise ValidationError(at_most_one_opener_message)
        wanted = self.chapter_opener_fields
        if set_openers and set_openers[0] not in wanted:
            raise ValidationError(
                {set_openers[0]: "This chapter's offers are not opened by this field."}
            )
        if not set_openers and wanted:
            raise ValidationError({wanted[0]: "This chapter's offers need an opener."})
        if self.enemy_degree and self.enemy_degree not in ENEMY_MARKING_DEGREES:
            raise ValidationError({"enemy_degree": "Only ruined and destroy mark the character."})
        if self.unlocked_by_id is not None and self.unlocked_by_id == self.distinction_id:
            raise ValidationError({"unlocked_by": "A card does not unlock itself."})
        if self.chapter == OfferChapter.PERSONALITY and self.arrives_as != OfferArrival.CHOICE:
            # Every personality line is open to every draft (#5381), so a bundled or
            # carried one would hand the card to every character there is.
            raise ValidationError(
                {"arrives_as": "A card in the personality grid is always a choice."}
            )
        if self.is_active:
            self._clean_glimpse_card()

    def _other_active_lines(self) -> models.QuerySet[DistinctionOffer]:
        """This card's other active lines, in any chapter (none for a card not saved yet)."""
        if self.distinction_id is None:
            return DistinctionOffer.objects.none()
        return DistinctionOffer.objects.filter(
            distinction_id=self.distinction_id, is_active=True
        ).exclude(pk=self.pk)

    def _clean_glimpse_card(self) -> None:
        """A Glimpse card is offered nowhere else, and under one part only (#5292).

        A card the Glimpse gives is the Glimpse's alone (owner ruling 2026-11-24:
        "glimpse specific distinctions"), so no other stage sells it. Under answers of
        two parts, one character could be handed it twice and end one bonus short. An
        answer gives one card, and only an answer of a part that gives cards.
        """
        others = self._other_active_lines()
        if self.chapter != OfferChapter.GLIMPSE:
            if others.filter(chapter=OfferChapter.GLIMPSE).exists():
                raise ValidationError(
                    {"distinction": "The Glimpse gives this card, so no other stage offers it."}
                )
            return
        if others.exclude(chapter=OfferChapter.GLIMPSE).exists():
            raise ValidationError(
                {"distinction": "Another stage offers this card, so the Glimpse cannot give it."}
            )
        if self.glimpse_memory:
            self._clean_memory_line(others)
            return
        # The relation, not the id: on the answer's own "add" page the row hangs off an
        # answer that is not saved yet, and its part is still known.
        answer = self.glimpse_tag if self._opener_is_set("glimpse_tag") else None
        if answer is None:
            return
        axis = GlimpseTagAxis(answer.axis)
        if not GLIMPSE_AXIS_CONFIG[axis].gives_card:
            raise ValidationError({"glimpse_tag": f"An answer to {axis.label} gives no card."})
        if (
            answer.pk is not None
            and DistinctionOffer.objects.filter(glimpse_tag_id=answer.pk, is_active=True)
            .exclude(pk=self.pk)
            .exists()
        ):
            raise ValidationError({"glimpse_tag": "This answer already gives a card."})
        if others.filter(glimpse_memory__gt="").exists():
            raise ValidationError(
                {"distinction": "This card marks a memory state, so no answer can give it."}
            )
        if others.exclude(glimpse_tag__axis=axis).filter(glimpse_tag__isnull=False).exists():
            raise ValidationError(
                {"distinction": "An answer to another part of the Glimpse already gives this card."}
            )

    def _clean_memory_line(self, others: models.QuerySet[DistinctionOffer]) -> None:
        """The card that marks a memory state: no answer's card, and one for each state."""
        if others.filter(glimpse_tag__isnull=False).exists():
            raise ValidationError(
                {"distinction": "A Glimpse answer gives this card, so it cannot mark a memory."}
            )
        if (
            DistinctionOffer.objects.filter(
                chapter=OfferChapter.GLIMPSE,
                glimpse_memory=self.glimpse_memory,
                is_active=True,
            )
            .exclude(pk=self.pk)
            .exists()
        ):
            raise ValidationError(
                {"glimpse_memory": "This memory state already has the card that marks it."}
            )


class OfferFirstLook(SharedMemoryModel):
    """One Beginning pinning one offer line into its chapter's first look (#3709).

    ``preselected`` (#4865, slice 7 of #4813) marks the pin as part of the beginning's
    suggested life: the cards a newcomer starts with when the life first opens for that
    beginning (``offers.load_default_life``), every one changeable, costs counted. Authored
    on the Beginning admin's "Suggested life" inline, the pin's own admin, or a leading star
    on the beginning's name in the paste's last column (``*Reavers``).
    """

    offer = models.ForeignKey(DistinctionOffer, on_delete=models.CASCADE, related_name="pins")
    beginning = models.ForeignKey(Beginnings, on_delete=models.CASCADE, related_name="offer_pins")
    preselected = models.BooleanField(
        default=False,
        help_text=(
            "Part of this beginning's suggested life: loaded as a pick when the life first "
            "opens for it (#4865). One per one-of beat; the first by the grid's order stands."
        ),
    )

    class Meta:
        verbose_name = "Offer first look"
        verbose_name_plural = "Offer first looks"
        constraints = [
            models.UniqueConstraint(fields=["offer", "beginning"], name="offerfirstlook_unique")
        ]

    def __str__(self) -> str:
        return f"{self.offer} first look for {self.beginning}"
