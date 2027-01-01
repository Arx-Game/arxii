"""
Character Creation serializers.
"""

from collections import defaultdict
from collections.abc import Iterable
from typing import Any

from django.db.models import Q
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from world.character_creation.coloring import (
    ColorRequest,
    row_words,
    set_draft_coloring,
    shown_color,
)
from world.character_creation.constants import (
    AGE_MAX_ETERNAL_YOUTH,
    ALTER_EGO_KEY,
    BACKGROUND_KEY,
    BACKGROUND_MAX_LENGTH,
    BEAT_COVER_OFFER_ID,
    BEAT_FIGURES,
    BEAT_LINE_MAX_LENGTH,
    BEAT_SECRET_OFFER_IDS,
    CRIME_KEY,
    CRIME_KIND_ID,
    CRIME_LINE,
    CRIME_LINE_MAX_LENGTH,
    FAMILY_PATRON_BEING_ID,
    FIGURE_NAME_MAX_LENGTH,
    GIFT_RESONANCE_WEIGHTS_KEY,
    OFFICIALLY_DEAD_KEY,
    OPTIONAL_STAGES,
    ORGANIZATIONS_KEY,
    PERSONALIZATION_COPY_DEFAULTS,
    PERSONALIZATION_COPY_KEYS,
    PRESTIGE_STORIES_KEY,
    PRESTIGE_STORY_MAX_LENGTH,
    RETIRED_BACKGROUND_KEYS,
    SERVER_OWNED_DRAFT_KEYS,
    TECHNIQUE_PERSONALIZATIONS_KEY,
    TIE_KIND,
    TIE_ORGANIZATION_ID,
    TIES_KEY,
    AnchorSource,
    FinalTouchesPrompt,
    OfferChapter,
    QuestionKind,
    TieKind,
    schooling_max_rank,
)
from world.character_creation.glimpse import GLIMPSE_MEMORY_KEY, GLIMPSE_TAG_IDS_KEY
from world.character_creation.holds import held_by_others, unavailable_picks
from world.character_creation.magic_training import (
    drop_unoffered_tradition,
    path_skill,
    reconcile_magic_training,
    skill_start,
)
from world.character_creation.models import (
    AGE_MAX,
    AGE_MIN,
    REQUIRED_STATS,
    Beginnings,
    BeginningTradition,
    CGExplanation,
    CGPointBudget,
    CharacterDraft,
    CharacterOriginSlot,
    DistinctionOffer,
    DraftApplication,
    DraftApplicationComment,
    DraftColoring,
    DraftMarking,
    DraftStrikingFeature,
    OriginTemplate,
    OriginTemplateSlot,
    OriginTemplateSlotChoice,
    SchoolingLine,
    StartingArea,
    TraditionStateLine,
)
from world.character_creation.offers import (
    age_scaled_points_spent,
    career_minimum_age,
    career_points_unspent,
    draft_max_age,
    offers_by_choice,
    schooling_training_points,
    youngest_age_for_points,
)
from world.character_creation.resonance_weights import parse_resonance_weights
from world.character_creation.services import (
    age_bounds,
    assign_route,
    clear_family_selection,
    drop_unfitting_family_answers,
    get_accessible_starting_areas,
    let_go_of_unfiled_land,
    select_origin_template,
    set_family_path,
)
from world.character_creation.types import StageValidationErrors
from world.character_creation.validators import resonance_weights_error, stat_value_error
from world.character_sheets.models import DAYS_IN_MONTH, Gender, Heritage, Pronouns
from world.classes.models import Path, PathStage
from world.codex.serializers import VisibleEntryIdField, visible_grant_entry_ids
from world.covenants.models import CombatStyle
from world.covenants.style_profile import GearKindLabel, armor_kinds, weapon_kinds
from world.forms.constants import (
    COLOR_DESCRIPTION_MAX_LENGTH,
    HEX_COLOR_PATTERN,
    ColorPattern,
    ColorShade,
)
from world.forms.models import Build, FormTrait, FormTraitOption, HeightBand
from world.forms.serializers import BuildSerializer, HeightBandSerializer
from world.forms.services import get_cg_form_options
from world.forms.services.coloring import ColorNotAllowedError
from world.forms.services.striking import quality_targets
from world.game_clock.constants import IC_MONTH_NAMES
from world.game_clock.services import get_ic_now
from world.goals.constants import GOAL_TITLE_MAX_LENGTH
from world.magic.constants import GLIMPSE_AXIS_CONFIG, GlimpseMemory, GlimpseTagAxis
from world.magic.models import Gift, GlimpseTag, Technique, Tradition, TraditionGiftGrant
from world.magic.serializers import TechniqueEffectSummarySerializer
from world.magic.services.magic_skills import path_magic_skill
from world.magic.types.personalization import PersonalizationOptionSet
from world.mechanics.constants import ReadsAs
from world.quirks.constants import DRAFT_QUIRKS_KEY
from world.roster.constants import MembershipBasis
from world.roster.models import Family, KinSlotPool, Kinsperson
from world.roster.serializers import FamilySerializer, KinSlotPoolSerializer, KinSlotSerializer
from world.societies.houses.constants import ClaimKinRelation
from world.societies.houses.creator import validate_claim_fits_draft
from world.societies.houses.models import (
    HoldingKind,
    HouseCharterOption,
    HouseCharterQuestion,
    HouseClaim,
    HouseClaimKin,
    HouseClaimLand,
    HouseClaimObservance,
    HouseFeature,
    HouseTemplate,
    Title,
)
from world.societies.houses.services import HousesServiceError
from world.societies.houses.types import ClaimKinDraft, ClaimLandDraft, ClaimObservanceDraft
from world.societies.models import Organization, Vacancy
from world.species.layers import has_eternal_youth, layered_display_name
from world.species.models import Language, Species
from world.worship.models import WorshippedBeing
from world.worship.serializers import WorshippedBeingRefSerializer

# The draft's Lineage pick columns, held for its application (#6162, ``holds.py``).
_PICK_FIELDS = ("claimed_kin_slot", "claimed_kin_pool", "selected_vacancy", "claimed_title")

# Sentinel distinguishing "key not present in this PATCH" from an explicit
# ``None``/empty value, for CharacterDraftSerializer.update() (#3617).
_UNSET = object()


class PerspectiveEntrySerializer(serializers.Serializer):
    """Shop-window payload for a holder's perspective entries (#3281, ADR-0224).

    Serves CodexEntry rows ungated by codex knowledge: the CG wizard shows a
    culture's own voice while the player chooses. Read-only by construction.
    """

    entry_id = serializers.IntegerField(source="id")
    name = serializers.CharField()
    summary = serializers.CharField()
    lore_content = serializers.CharField()
    subject_name = serializers.CharField(source="subject.name")

    def to_representation(self, instance: Any) -> dict:
        """The view reads each text for this player: a link can name an entry they cannot open.

        ``context["texts_by_entry"]`` holds the summary and the lore as they may read them (#5700).
        """
        data = super().to_representation(instance)
        data["summary"], data["lore_content"] = self.context["texts_by_entry"][instance.pk]
        return data


class HeritageAnchorSerializer(serializers.ModelSerializer):
    """The world fact behind a heritage's CG age ceiling (#3663).

    Nested read-only under Beginnings so the appearance stage can say "The first
    Misbegotten were born in 980 AS." from data; the ceiling itself comes from
    the draft's ``age_max``.
    """

    first_appeared_ic_year = serializers.SerializerMethodField()

    class Meta:
        model = Heritage
        fields = ["name", "first_appeared_ic_year"]
        read_only_fields = ["name"]

    def get_first_appeared_ic_year(self, obj: Heritage) -> int | None:
        return obj.first_appeared_ic.year if obj.first_appeared_ic is not None else None


class EnemyOfferSerializer(serializers.Serializer):
    """One person or group a draft may name as its enemy (#3621). Read-only, schema only."""

    kind = serializers.CharField(read_only=True)
    organization_id = serializers.IntegerField(read_only=True, allow_null=True)
    name = serializers.CharField(read_only=True)
    reach = serializers.CharField(read_only=True)
    power_tier = serializers.CharField(read_only=True)
    why = serializers.CharField(read_only=True)
    source = serializers.CharField(read_only=True)
    reason_id = serializers.IntegerField(read_only=True, allow_null=True)


class CrimeKindSerializer(serializers.Serializer):
    """One crime kind the Final Touches crime prompt picks from (#4846)."""

    id = serializers.IntegerField()
    slug = serializers.CharField()
    name = serializers.CharField()
    description = serializers.CharField()


class OrganizationChoiceSerializer(serializers.Serializer):
    """One organization an ask may seat the character in or tie them to (#4852, #4856)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    is_covert = serializers.BooleanField()


class FinalTouchesCardSerializer(serializers.Serializer):
    """One ask a held card raises at Final Touches (#4852, slice 6 of #4813); ``choices`` are
    the organizations an ``organization`` or ``tie`` ask picks from (#4856), else empty."""

    distinction_id = serializers.IntegerField()
    name = serializers.CharField()
    prompt = serializers.ChoiceField(choices=FinalTouchesPrompt.choices)
    detail = serializers.CharField(allow_blank=True)
    choices = OrganizationChoiceSerializer(many=True)


class EnemyReasonSerializer(serializers.Serializer):
    """One authored reason an enemy wants the character to fail (#3709). Read-only."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)
    player_line = serializers.CharField(read_only=True)
    fits = serializers.CharField(read_only=True)


class DraftGoalPointsSerializer(serializers.Serializer):
    """The two numbers a draft's goals are checked against (#5381): the total of goal
    points and the most one goal may hold, each after the cards the draft holds."""

    total = serializers.IntegerField()
    limit = serializers.IntegerField()


class IntroductionsOfferedSerializer(serializers.Serializer):
    """Which Introductions a draft is offered (#3621). Read-only, schema only."""

    first_journal = serializers.BooleanField(read_only=True)


class BeginningsSerializer(serializers.ModelSerializer):
    """Serializer for Beginnings options."""

    allowed_species_ids = serializers.SerializerMethodField()
    allowed_base_species_ids = serializers.SerializerMethodField()
    heritage = HeritageAnchorSerializer(read_only=True, allow_null=True)
    art_image = serializers.SerializerMethodField()
    codex_entry_ids = serializers.SerializerMethodField()
    not_yet_implemented = serializers.SerializerMethodField()

    def get_allowed_species_ids(self, obj: Beginnings) -> list[int]:
        """
        Get IDs of species available for this Beginnings, expanding parents to children.

        Uses get_available_species() which expands parent species (e.g., "Human") to
        their child subspecies. This ensures the frontend receives IDs that match
        the leaf species it fetches with has_parent=true.
        """
        return list(obj.get_available_species().values_list("id", flat=True))

    def get_allowed_base_species_ids(self, obj: Beginnings) -> list[int]:
        """Life Before Undeath choices for a layered species on this path (#5612)."""
        return list(obj.get_allowed_base_species().values_list("id", flat=True))

    class Meta:
        model = Beginnings
        fields = [
            "id",
            "name",
            "description",
            "frame",
            "station",
            "strikes_childhood",
            "strikes_youth",
            "strikes_adulthood",
            "struck_stages_text",
            "no_glimpse_memory",
            "art_image",
            "allowed_species_ids",
            "allowed_base_species_ids",
            "grants_species_languages",
            "cg_point_cost",
            "codex_entry_ids",
            "heritage",
            "not_yet_implemented",
        ]
        # Note: social_rank intentionally NOT included (staff-only)

    def get_art_image(self, obj: Beginnings) -> str | None:
        """Cloudinary URL sourced from art (#2408); key name kept for frontend compat."""
        return obj.art.cloudinary_url if obj.art_id else None

    def get_codex_entry_ids(self, obj: Beginnings) -> list[int]:
        """Ids of the granted codex entries the reader may open."""
        return visible_grant_entry_ids(self, obj)

    def get_not_yet_implemented(self, obj: Beginnings) -> bool:
        """Whether no character can be finished here yet: it has no active route or no species."""
        # Derived on every read (#5197), so the mark goes when staff write what is missing.
        # False where the view gave no list of the finishable ones (a nested payload).
        finishable = self.context.get("finishable_beginning_ids")
        return finishable is not None and obj.pk not in finishable


class StartingAreaSpeciesSerializer(serializers.Serializer):
    """A species a starting area allows, and the Beginnings there that allow it (#6210)."""

    name = serializers.CharField()
    beginnings = serializers.ListField(child=serializers.CharField())


class StartingAreaSerializer(serializers.ModelSerializer):
    """Serializer for starting areas.

    No accessibility flag: ``get_accessible_starting_areas`` is the only gate,
    and it never lists an area the reader may not pick (#3726).
    """

    realm_theme = serializers.CharField(source="realm.theme", read_only=True, default="default")
    # The realm page's route key (#3725); null when the area has no realm.
    realm_slug = serializers.CharField(
        source="realm.slug", read_only=True, allow_null=True, default=None
    )
    realm_name = serializers.CharField(
        source="realm.name", read_only=True, allow_null=True, default=None
    )
    # The Origin stage's tag beside the area (#4078); blank when staff wrote none, and
    # the stage then shows realm_name.
    realm_formal_name = serializers.CharField(
        source="realm.formal_name", read_only=True, allow_null=True, default=None
    )
    # The definer ladder defaults to the starting realm (#3983 Plan B).
    realm_id = serializers.IntegerField(read_only=True, allow_null=True)
    crest_image = serializers.SerializerMethodField()
    species = serializers.SerializerMethodField()

    class Meta:
        model = StartingArea
        fields = [
            "id",
            "name",
            "description",
            "crest_image",
            "realm_theme",
            "realm_slug",
            "realm_name",
            "realm_formal_name",
            "realm_id",
            "species",
        ]

    @extend_schema_field(StartingAreaSpeciesSerializer(many=True, allow_null=True))
    def get_species(self, obj: StartingArea) -> list[dict[str, Any]] | None:
        """Species a character from here may be, parents only (#6210); null off the list read."""
        species_by_area = self.context.get("species_by_area")
        return None if species_by_area is None else species_by_area.get(obj.pk, [])

    def get_crest_image(self, obj: StartingArea) -> str | None:
        """Cloudinary URL sourced from crest_art (#2408); key name kept for frontend compat."""
        return obj.crest_art.cloudinary_url if obj.crest_art_id else None


class SpeciesSerializer(serializers.ModelSerializer):
    """ModelSerializer for Species model."""

    parent_name = serializers.CharField(source="parent.name", read_only=True, allow_null=True)
    stat_bonuses = serializers.SerializerMethodField()
    codex_entry_id = VisibleEntryIdField(read_only=True, allow_null=True)

    class Meta:
        model = Species
        fields = [
            "id",
            "name",
            "description",
            "parent",
            "parent_name",
            "stat_bonuses",
            "codex_entry_id",
            "eternal_youth",
            "is_layered",
            "base_from_parent",
        ]

    def get_stat_bonuses(self, obj: Species) -> dict[str, int]:
        """Get stat bonuses as dictionary."""
        return obj.get_stat_bonuses_dict()


class LanguageSerializer(serializers.ModelSerializer):
    """Serializer for Language model."""

    class Meta:
        model = Language
        fields = ["id", "name", "description"]


class GenderSerializer(serializers.ModelSerializer):
    """Serializer for gender options."""

    class Meta:
        model = Gender
        fields = ["id", "key", "display_name"]


class PronounsSerializer(serializers.ModelSerializer):
    """Serializer for pronoun sets."""

    class Meta:
        model = Pronouns
        fields = ["id", "key", "display_name", "subject", "object", "possessive"]


class CGPointBudgetSerializer(serializers.ModelSerializer):
    """Serializer for CG point budget configuration."""

    class Meta:
        model = CGPointBudget
        fields = ["id", "name", "starting_points", "xp_conversion_rate", "is_active"]
        read_only_fields = ["id"]


class PathTraitRefSerializer(serializers.Serializer):
    """A stat or a skill named on a Path card: its id and its name."""

    id = serializers.IntegerField()
    name = serializers.CharField()


class PathSerializer(serializers.ModelSerializer):
    """Serializer for Path in CG context."""

    aspects = serializers.SerializerMethodField()
    stats = serializers.SerializerMethodField()
    skill = serializers.SerializerMethodField()
    codex_entry_ids = serializers.SerializerMethodField()
    not_yet_implemented = serializers.SerializerMethodField()

    class Meta:
        model = Path
        fields = [
            "id",
            "name",
            "description",
            "stage",
            "minimum_level",
            "icon_url",
            "icon_name",
            "aspects",
            "stats",
            "skill",
            "codex_entry_ids",
            "not_yet_implemented",
        ]

    @extend_schema_field(PathTraitRefSerializer(many=True))
    def get_stats(self, obj: Path) -> list[dict[str, Any]]:
        """The stats a character on this Path rolls for a magic check, in name order."""
        # "The Path's stat should show on the Path card, with no minimum" (owner,
        # 2026-12-01, #5394). Empty until staff set the Path's stat. Read from
        # ``cached_stats``, which the identity-mapped Path keeps after its first read.
        return [{"id": stat.pk, "name": stat.name} for stat in obj.cached_stats]

    @extend_schema_field(PathTraitRefSerializer(allow_null=True))
    def get_skill(self, obj: Path) -> dict[str, Any] | None:
        """The magic skill of this Path, which a new character starts with at 10."""
        # The active skill of the Path's casting style (``path_magic_skill``); None when
        # the style names none.
        skill = path_magic_skill(obj)
        return {"id": skill.pk, "name": skill.name} if skill is not None else None

    def get_not_yet_implemented(self, obj: Path) -> bool:
        """Whether no Tradition offers a new character a gift on this Path yet."""
        # Derived from the catalog on every read (#5197), so the mark goes when a gift is
        # authored. False where the view gave no catalog (a Path nested in another payload).
        return obj.pk in self.context.get("unfinished_path_ids", frozenset())

    def get_aspects(self, obj: Path) -> list[str]:
        """
        Get aspect names only (weights are staff-only, not exposed to players).

        Uses the model's cached_path_aspects property which is populated by
        Prefetch(..., to_attr='cached_path_aspects') in the ViewSet. This
        avoids SharedMemoryModel cache pollution and provides a single cache
        to invalidate when needed.
        """
        return [pa.aspect.name for pa in obj.cached_path_aspects]

    def get_codex_entry_ids(self, obj: Path) -> list[int]:
        """Ids of the granted codex entries the reader may open.

        Read from ``cached_codex_grants`` populated by the ViewSet prefetch.
        """
        return visible_grant_entry_ids(self, obj)


class SchoolingLineSerializer(serializers.Serializer):
    """One standard schooling stance under a tradition that opens stances (#3675, #4457)."""

    schooling_line_id = serializers.IntegerField()
    rank = serializers.IntegerField()
    name = serializers.CharField()
    player_line = serializers.CharField()
    price = serializers.IntegerField()
    techniques = serializers.IntegerField()
    training_points = serializers.IntegerField()
    grants_distinction_id = serializers.IntegerField(allow_null=True)
    grants_distinction_name = serializers.CharField(allow_null=True)
    offer_id = serializers.IntegerField(allow_null=True)


def schooling_rows() -> list[dict]:
    """The three standard schooling lines, priced and offer-linked.

    Shared by every tradition whose slate state opens stances (#3675), not per-tradition
    data, so it is built once per request in ``TraditionViewSet.get_serializer_context``
    (key ``"schooling"``) and read from there by every row's
    ``TraditionSerializer.get_schooling``, which cuts it to the ranks the state opens
    (#4457). Also the fallback this module-level function provides for the nested
    ``selected_tradition`` use inside ``CharacterDraftSerializer``, where that context
    isn't set up (mirrors the ``get_required_distinction_id`` fallback this replaces).
    """
    lines = list(SchoolingLine.objects.select_related("grants").order_by("rank"))
    training_points = schooling_training_points(lines)
    offers = DistinctionOffer.objects.filter(
        chapter=OfferChapter.TRADITION_STEP,
        schooling_line__in=lines,
        is_active=True,
    ).select_related("schooling_line")
    offer_by_line_id = {
        offer.schooling_line_id: offer.id
        for offer in offers
        if offer.distinction_id == offer.schooling_line.grants_id
    }
    return [
        {
            "schooling_line_id": line.id,
            "rank": line.rank,
            "name": line.name,
            "player_line": line.player_line,
            "price": line.price,
            "techniques": 1 + line.rank,
            "training_points": training_points[line.rank],
            "grants_distinction_id": line.grants_id,
            "grants_distinction_name": line.grants.name if line.grants is not None else None,
            "offer_id": offer_by_line_id.get(line.id),
        }
        for line in lines
    ]


def favored_gift_names_by_tradition(tradition_ids: Iterable[int]) -> dict[int, list[str]]:
    """Each Tradition's favored Gift names, from its ``TraditionGiftGrant`` rows (#4659).

    One query for the whole list. Built per request in
    ``TraditionViewSet.get_serializer_context`` (key ``"favored_gift_names"``), not
    prefetched onto the identity-mapped Tradition, so a grant staff add shows on the
    next request.
    """
    names: dict[int, list[str]] = {}
    grants = TraditionGiftGrant.objects.filter(tradition_id__in=list(tradition_ids))
    for tradition_id, gift_name in grants.order_by("gift__name").values_list(
        "tradition_id", "gift__name"
    ):
        names.setdefault(tradition_id, []).append(gift_name)
    return names


def favored_affinity_names_by_tradition(tradition_ids: Iterable[int]) -> dict[int, list[str]]:
    """Each Tradition's ``favored_affinities`` names (#4659); one query for the list."""
    names: dict[int, list[str]] = {}
    links = Tradition.favored_affinities.through.objects.filter(
        tradition_id__in=list(tradition_ids)
    )
    for tradition_id, affinity_name in links.order_by("affinity__name").values_list(
        "tradition_id", "affinity__name"
    ):
        names.setdefault(tradition_id, []).append(affinity_name)
    return names


def taught_skill_names_by_tradition(tradition_ids: Iterable[int]) -> dict[int, list[str]]:
    """The affinity skills each Tradition teaches, by name (#5326); two queries for the list.

    Reflection, which every Tradition teaches, then the skills staff ticked on it. Built per
    request in ``TraditionViewSet.get_serializer_context`` (key ``"taught_skill_names"``).
    """
    from world.magic.services.tradition_teaching import (  # noqa: PLC0415
        taught_affinity_skill_names_by_tradition,
    )

    return taught_affinity_skill_names_by_tradition(tradition_ids)


class TraditionSerializer(serializers.ModelSerializer):
    """Serializer for Tradition records available during CG."""

    codex_entry_ids = serializers.SerializerMethodField()
    state = serializers.SerializerMethodField()
    state_line = serializers.SerializerMethodField()
    own_wording = serializers.SerializerMethodField()
    refund = serializers.SerializerMethodField()
    schooling = serializers.SerializerMethodField()
    favored_gift_names = serializers.SerializerMethodField()
    favored_affinity_names = serializers.SerializerMethodField()
    taught_skill_names = serializers.SerializerMethodField()
    not_yet_implemented = serializers.SerializerMethodField()

    class Meta:
        model = Tradition
        fields = [
            "id",
            "name",
            "description",
            "is_active",
            "sort_order",
            "codex_entry_ids",
            "state",
            "state_line",
            "own_wording",
            "refund",
            "schooling",
            "favored_gift_names",
            "favored_affinity_names",
            "taught_skill_names",
            "not_yet_implemented",
        ]
        read_only_fields = fields

    def get_not_yet_implemented(self, obj: Tradition) -> bool:
        """Whether this Tradition offers a new character no gift yet on the Path asked about."""
        # Derived from the catalog on every read (#5197). False where the view gave no
        # catalog (a Tradition nested in another payload).
        return obj.pk in self.context.get("unfinished_tradition_ids", frozenset())

    def get_codex_entry_ids(self, obj) -> list[int]:
        """Ids of the granted codex entries the reader may open.

        Read from the ``cached_codex_grants`` attr populated by the
        ``Beginnings.cached_beginning_traditions`` prefetch. The attr holds every
        grant for every caller, so attaching it to the shared Tradition instance
        is safe; what this reader may open is cut here, per response.
        """
        # cached_codex_grants is a cached_property (never None) — the shared
        # Prefetch/query interface, #2386.
        return visible_grant_entry_ids(self, obj)

    def _beginning_tradition(self, obj) -> BeginningTradition | None:
        """The BeginningTradition row for this tradition on the request's Beginning.

        The view computes a ``{tradition_id: BeginningTradition}`` dict per request
        and passes it via context. We do NOT attach the BT row to ``obj`` (a
        SharedMemoryModel ``Tradition``) via ``Prefetch(to_attr=)`` because that
        attribute would persist across requests with different ``beginning_id``
        values and leak filtered data between users.
        """
        bt_map = self.context.get("beginning_traditions_by_tradition")
        if bt_map is not None:
            return bt_map.get(obj.id)

        # Fallback for callers that didn't pre-compute the map (e.g. nested
        # use in CharacterDraftSerializer where context is set up differently).
        beginning_id = self.context.get("beginning_id")
        if not beginning_id:
            return None
        return BeginningTradition.objects.filter(beginning_id=beginning_id, tradition=obj).first()

    def _state_line_row(self, bt: BeginningTradition) -> TraditionStateLine | None:
        """The standard ``TraditionStateLine`` for ``bt.state``, from context or a direct query."""
        state_lines = self.context.get("state_lines")
        if state_lines is not None:
            return state_lines.get(bt.state)
        return TraditionStateLine.objects.filter(state=bt.state).first()

    def get_state(self, obj) -> str | None:
        bt = self._beginning_tradition(obj)
        return bt.state if bt is not None else None

    def get_own_wording(self, obj) -> str:
        bt = self._beginning_tradition(obj)
        return bt.own_wording if bt is not None else ""

    def get_state_line(self, obj) -> str:
        bt = self._beginning_tradition(obj)
        if bt is None:
            return ""
        if bt.own_wording:
            return bt.own_wording
        line = self._state_line_row(bt)
        return line.entry_line if line is not None else ""

    def get_refund(self, obj) -> int:
        bt = self._beginning_tradition(obj)
        if bt is None:
            return 0
        line = self._state_line_row(bt)
        return line.price if line is not None else 0

    @extend_schema_field(SchoolingLineSerializer(many=True))
    def get_schooling(self, obj) -> list[dict]:
        bt = self._beginning_tradition(obj)
        max_rank = schooling_max_rank(bt.state) if bt is not None else None
        if max_rank is None:
            return []
        rows = self.context.get("schooling")
        if rows is None:
            rows = schooling_rows()
        return [row for row in rows if row["rank"] <= max_rank]

    def get_favored_gift_names(self, obj) -> list[str]:
        """The Gifts this Tradition teaches well (its ``TraditionGiftGrant`` rows, #4659)."""
        names = self.context.get("favored_gift_names")
        if names is None:
            names = favored_gift_names_by_tradition([obj.pk])
        return names.get(obj.pk, [])

    def get_favored_affinity_names(self, obj) -> list[str]:
        """The affinities this Tradition teaches well (``favored_affinities``, #4659)."""
        names = self.context.get("favored_affinity_names")
        if names is None:
            names = favored_affinity_names_by_tradition([obj.pk])
        return names.get(obj.pk, [])

    def get_taught_skill_names(self, obj) -> list[str]:
        """The affinity skills this Tradition's teachers teach (#5326): Reflection and its ticks."""
        names = self.context.get("taught_skill_names")
        if names is None:
            names = taught_skill_names_by_tradition([obj.pk])
        return names.get(obj.pk, [])


class CGGiftOptionSerializer(serializers.ModelSerializer):
    """Gift row for the CG gift-options list (#2426).

    Backs ``GET /api/character-creation/gifts/?draft_id=<id>`` — a gift the
    draft's selected tradition + path make pickable (see
    ``world.magic.services.cg_catalog.get_gift_options``).
    """

    codex_entry_id = VisibleEntryIdField(read_only=True, allow_null=True)
    favored = serializers.SerializerMethodField()

    class Meta:
        model = Gift
        fields = ["id", "name", "description", "kind", "codex_entry_id", "favored"]
        read_only_fields = fields

    def get_favored(self, obj: Gift) -> bool:
        """Whether the draft's Tradition favors this Gift: a ``TraditionGiftGrant`` (#4659).

        The view passes the favored Gift ids in context (one query for the list).
        """
        return obj.pk in self.context.get("favored_gift_ids", frozenset())


class CGStyleGearKindSerializer(serializers.Serializer):
    """One weapon or armor kind a style fights with, by its ``GearArchetype`` label."""

    value = serializers.CharField(read_only=True)
    label = serializers.CharField(read_only=True)


class CGCombatStyleOptionSerializer(serializers.ModelSerializer):
    """A combat style the draft's Tradition teaches, for the Gift stage's style step (#4921).

    Backs ``GET /api/character-creation/combat-styles/?draft_id=<id>``. How the style
    attacks (its weapon kinds and hit stat) and defends (defense style, armor kinds and
    armor share). Never its vows: character creation never mentions covenant vows. The
    view passes each style's gear kinds as ``gear_by_style`` in context, one query for
    the list.
    """

    defense_style_display = serializers.CharField(
        source="get_defense_style_display", read_only=True
    )
    hit_stat_name = serializers.SerializerMethodField()
    weapon_kinds = serializers.SerializerMethodField()
    armor_kinds = serializers.SerializerMethodField()

    class Meta:
        model = CombatStyle
        fields = [
            "id",
            "name",
            "description",
            "defense_style",
            "defense_style_display",
            "armor_share_tenths",
            "hit_stat_name",
            "weapon_kinds",
            "armor_kinds",
        ]
        read_only_fields = fields

    def get_hit_stat_name(self, obj: CombatStyle) -> str | None:
        return obj.hit_stat.name if obj.hit_stat is not None else None

    def _held(self, obj: CombatStyle) -> list[str]:
        return self.context.get("gear_by_style", {}).get(obj.pk, [])

    @extend_schema_field(CGStyleGearKindSerializer(many=True))
    def get_weapon_kinds(self, obj: CombatStyle) -> list[GearKindLabel]:
        return weapon_kinds(self._held(obj))

    @extend_schema_field(CGStyleGearKindSerializer(many=True))
    def get_armor_kinds(self, obj: CombatStyle) -> list[GearKindLabel]:
        return armor_kinds(self._held(obj))


class CGTechniqueOptionSerializer(serializers.ModelSerializer):
    """Technique row for the CG technique-options list (#2426).

    Backs ``GET /api/character-creation/technique-options/?draft_id=<id>&gift_id=<id>``
    — the pool ∪ tradition ∪ species availability set for one CG pick
    (see ``world.magic.services.cg_catalog.get_technique_options``). ``is_tradition_technique``
    is resolved from the ``tradition_technique_ids`` set the ViewSet places in the
    serializer context — never attached to the (SharedMemoryModel) ``Technique``
    instance itself, to avoid leaking one request's filtered flag into another's
    cached row (see ``TraditionSerializer._beginning_tradition`` above).
    """

    category = serializers.CharField(source="effect_type.category", read_only=True)
    codex_entry_id = VisibleEntryIdField(read_only=True, allow_null=True)
    is_tradition_technique = serializers.SerializerMethodField()
    is_species_technique = serializers.SerializerMethodField()
    # #2898: CG was the thinnest surface of the four — no cost, no reach, no
    # targeting, no hostility — at the moment the pick is least reversible. The
    # shared effect block carries all of it, so this one field closes every gap.
    effect_summary = TechniqueEffectSummarySerializer(
        source="cached_effect_summary",
        read_only=True,
    )

    class Meta:
        model = Technique
        fields = [
            "id",
            "name",
            "description",
            "category",
            "codex_entry_id",
            "is_tradition_technique",
            "is_species_technique",
            "effect_summary",
        ]
        read_only_fields = fields

    def get_is_tradition_technique(self, obj: Technique) -> bool:
        """True when this technique came from the tradition's special technique set."""
        return obj.id in self.context.get("tradition_technique_ids", set())

    def get_is_species_technique(self, obj: Technique) -> bool:
        """True when this technique belongs to a gift granted by the species."""
        return obj.id in self.context.get("species_technique_ids", set())


class CGPriceComponentSerializer(serializers.Serializer):
    """One item a price consumes on every cast that pays it (#4099). Authored name."""

    name = serializers.CharField()
    quantity = serializers.IntegerField()


class CGPersonalizationOptionSerializer(serializers.Serializer):
    """One perk, form or price a CG pick can take (#4099). All text is authored.

    ``consumes`` / ``inflicts`` are a price's real cost (always empty / null for a
    perk or a form), so a player sees what a price spends before choosing it.
    """

    id = serializers.IntegerField()
    name = serializers.CharField()
    gloss = serializers.CharField(allow_blank=True)
    intensity_delta = serializers.IntegerField()
    control_delta = serializers.IntegerField()
    power_bonus = serializers.IntegerField()
    level = serializers.IntegerField()
    cost = serializers.IntegerField()
    consumes = CGPriceComponentSerializer(many=True)
    inflicts = serializers.CharField(allow_null=True)


class CGTechniquePersonalizationOptionsSerializer(serializers.Serializer):
    """Everything the make-it-yours panel can offer for one chosen technique (#4099)."""

    technique_id = serializers.IntegerField(source="technique.pk")
    technique_name = serializers.CharField(source="technique.name")
    needs_resonance = serializers.SerializerMethodField()
    flourishes = serializers.SerializerMethodField()
    forms = serializers.SerializerMethodField()
    prices = serializers.SerializerMethodField()

    def get_needs_resonance(self, obj: PersonalizationOptionSet) -> bool:  # noqa: ARG002
        return self.context.get("resonance_id") is None

    @extend_schema_field(CGPersonalizationOptionSerializer(many=True))
    def get_flourishes(self, obj: PersonalizationOptionSet) -> list[dict]:
        rows = [
            {
                "id": b.pk,
                "name": b.name,
                "gloss": b.description,
                "intensity_delta": b.flat_intensity_delta,
                "control_delta": 0,
                "power_bonus": 0,
                "level": b.min_thread_level,
                "cost": b.creation_point_cost,
                "consumes": [],
                "inflicts": None,
            }
            for b in obj.flourishes
        ]
        return list(CGPersonalizationOptionSerializer(rows, many=True).data)

    @extend_schema_field(CGPersonalizationOptionSerializer(many=True))
    def get_forms(self, obj: PersonalizationOptionSet) -> list[dict]:
        rows = [
            {
                "id": v.pk,
                "name": v.name_override or obj.technique.name,
                "gloss": v.description,
                "intensity_delta": v.intensity_delta,
                "control_delta": v.control_delta,
                "power_bonus": 0,
                "level": v.unlock_thread_level,
                "cost": v.creation_point_cost,
                "consumes": [],
                "inflicts": None,
            }
            for v in obj.forms
        ]
        return list(CGPersonalizationOptionSerializer(rows, many=True).data)

    @extend_schema_field(CGPersonalizationOptionSerializer(many=True))
    def get_prices(self, obj: PersonalizationOptionSet) -> list[dict]:
        from world.magic.services.technique_personalization import (  # noqa: PLC0415
            price_consumes_payload,
            price_inflicts_name,
        )

        rows = [
            {
                "id": p.pk,
                "name": p.name,
                "gloss": p.description,
                "intensity_delta": 0,
                "control_delta": 0,
                "power_bonus": p.power_bonus,
                "level": 0,
                "cost": p.creation_point_cost,
                "consumes": price_consumes_payload(obj.price_components.get(p.pk, [])),
                "inflicts": price_inflicts_name(p),
            }
            for p in obj.prices
        ]
        return list(CGPersonalizationOptionSerializer(rows, many=True).data)


def _offer_row(
    offer: DistinctionOffer, *, with_arrival: bool, effect_line: str | None = None
) -> dict:
    """One ``DistinctionOffer`` shaped for embedding on a Glimpse tag or Upbringing
    answer row (#3675). ``name`` falls back to the distinction's own name when the
    offer's ``name`` is blank (per ``DistinctionOffer.name``'s help text). Shared by
    ``CGGlimpseTagSerializer.get_offers`` (``with_arrival=False``: a Glimpse line always
    arrives bundled, the card coming free with its answer, #5292; it passes the card's
    ``effect_line`` so the page can print the card on the answer) and
    ``OriginTemplateSlotChoiceSerializer.get_offers`` (``with_arrival=True``, since a
    Lineage answer's offer can arrive bundled, carried, or as a choice).
    """
    row = {
        "offer_id": offer.id,
        "distinction_id": offer.distinction_id,
        "name": offer.shown_name,
        "player_line": offer.player_line,
        "cost_per_rank": offer.distinction.cost_per_rank,
        "max_rank": offer.distinction.max_rank,
    }
    if with_arrival:
        row["arrives_as"] = offer.arrives_as
    if effect_line is not None:
        row["effect_line"] = effect_line
    return row


class CGGlimpseTagOfferSerializer(serializers.Serializer):
    """A ``DistinctionOffer`` embedded on a glimpse tag row (#3675)."""

    offer_id = serializers.IntegerField()
    distinction_id = serializers.IntegerField()
    name = serializers.CharField()
    player_line = serializers.CharField()
    cost_per_rank = serializers.IntegerField()
    max_rank = serializers.IntegerField()
    #: The card's mechanics line, "+Deception; -Willpower" (#5292).
    effect_line = serializers.CharField(allow_blank=True)


class CGGlimpseTagSerializer(serializers.ModelSerializer):
    """Glimpse tag row for the CG guided flow (#2427, #3675).

    Backs ``GET /api/character-creation/glimpse-tags/``. The card an answer gives is
    embedded under ``offers`` (prefetched) with its mechanics line (#5292), so the page
    prints the card on the answer.
    """

    offers = serializers.SerializerMethodField()

    class Meta:
        model = GlimpseTag
        fields = [
            "id",
            "axis",
            "name",
            "slug",
            "description",
            "example",
            "sort_order",
            "affinity",
            "stands_alone",
            "offers",
        ]
        read_only_fields = fields

    @extend_schema_field(CGGlimpseTagOfferSerializer(many=True))
    def get_offers(self, obj: GlimpseTag) -> list[dict]:
        # obj.offers is a PrunedCachedProperty (ADR-0298) - fed for the whole page
        # by CGGlimpseTagViewSet.get_queryset()'s Prefetch, select_related("distinction").
        # The mechanics lines come once for the response in the serializer's context
        # (``offers.glimpse_effect_lines``), never one query for a card.
        lines = self.context.get("glimpse_effect_lines", {})
        return [
            _offer_row(offer, with_arrival=False, effect_line=lines.get(offer.distinction_id, ""))
            for offer in obj.offers
        ]


_GLOSS_MAX_LEN = 160


def _gloss(description: str) -> str:
    """First line of ``description``, cut at a word boundary to <= 160 chars.

    No sentence-detection (a "St." abbreviation split on ". " was the bug this
    replaced, #3660 ruling C) and no trailing ellipsis - just the last whole
    word that still fits. An empty description gives "".
    """
    first_line = description.split("\n", 1)[0].strip()
    if len(first_line) <= _GLOSS_MAX_LEN:
        return first_line
    truncated = first_line[:_GLOSS_MAX_LEN]
    last_space = truncated.rfind(" ")
    return truncated[:last_space] if last_space > 0 else truncated


def _group_payload(org: Organization) -> dict:
    """Name, first-line gloss, and the family's influence (#3660)."""
    return {
        "id": org.id,
        "name": org.name,
        "gloss": _gloss(org.description),
        "influence": org.family.influence if org.family_id else None,
    }


def _batch_listed_groups(
    slots: list[OriginTemplateSlot],
) -> dict[int, list[Organization]]:
    """LISTED slots' offered groups: one query over the ``anchor_orgs`` M2M (#3660 ruling D).

    Every LISTED slot on the template shares this single query over the through
    table (joined to ``Organization``), grouped by slot id in Python - never a
    per-slot ``slot.anchor_orgs.all()`` call.
    """
    slot_ids = [
        slot.id
        for slot in slots
        if slot.kind == QuestionKind.GROUP and slot.anchor_source == AnchorSource.LISTED
    ]
    if not slot_ids:
        return {}
    through = OriginTemplateSlot.anchor_orgs.through
    pairs = list(
        through.objects.filter(origintemplateslot_id__in=slot_ids).values_list(
            "origintemplateslot_id", "organization_id"
        )
    )
    org_ids = {org_id for _, org_id in pairs}
    orgs_by_id = {
        org.id: org for org in Organization.objects.filter(pk__in=org_ids).select_related("family")
    }
    grouped: dict[int, list[Organization]] = defaultdict(list)
    for slot_id, org_id in pairs:
        org = orgs_by_id.get(org_id)
        if org is not None:
            grouped[slot_id].append(org)
    for orgs in grouped.values():
        orgs.sort(key=lambda org: org.name)
    return grouped


def _pool_slot_matches(slot: OriginTemplateSlot, org: Organization) -> bool:
    if slot.anchor_org_type_id and org.org_type_id != slot.anchor_org_type_id:
        return False
    if slot.anchor_society_id and org.society_id != slot.anchor_society_id:
        return False
    return not (slot.exclude_covert and org.is_covert)


def _batch_pool_groups(
    slots: list[OriginTemplateSlot],
) -> dict[int, list[Organization]]:
    """POOL slots' offered groups: one shared query, partitioned per slot (#3660 ruling D).

    Every POOL slot's (org_type, society) filter is OR'd into a single
    ``Organization`` query; each slot's own filter (plus ``exclude_covert``) is
    then re-applied in Python to split the shared result set back out per slot,
    so the query count doesn't grow with the number of POOL questions.
    """
    pool_slots = [
        slot
        for slot in slots
        if slot.kind == QuestionKind.GROUP and slot.anchor_source == AnchorSource.POOL
    ]
    if not pool_slots:
        return {}
    combined = Q()
    for slot in pool_slots:
        slot_q = Q()
        if slot.anchor_org_type_id:
            slot_q &= Q(org_type_id=slot.anchor_org_type_id)
        if slot.anchor_society_id:
            slot_q &= Q(society_id=slot.anchor_society_id)
        combined |= slot_q
    rows = list(
        Organization.objects.filter(combined).select_related("org_type", "family").order_by("name")
    )
    return {slot.id: [org for org in rows if _pool_slot_matches(slot, org)] for slot in pool_slots}


class OriginChoiceOfferSerializer(serializers.Serializer):
    """A ``DistinctionOffer`` embedded on an Upbringing answer row (#3675)."""

    offer_id = serializers.IntegerField()
    distinction_id = serializers.IntegerField()
    name = serializers.CharField()
    player_line = serializers.CharField()
    arrives_as = serializers.CharField()
    cost_per_rank = serializers.IntegerField()
    max_rank = serializers.IntegerField()


class OriginGroupSerializer(serializers.Serializer):
    """One group a GROUP question offers, for the frontend picker (#3660 ruling E)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    gloss = serializers.CharField(allow_blank=True)
    influence = serializers.IntegerField(allow_null=True)


class DerivedAnchorSerializer(serializers.Serializer):
    """An OWN_FAMILY/SERVED_HOUSE GROUP question's resolved org (#3660 ruling L).

    No ``gloss`` (unlike ``OriginGroupSerializer``) - this backs the fact-card
    display on an already-answered question, not a picker.
    """

    id = serializers.IntegerField()
    name = serializers.CharField()
    influence = serializers.IntegerField(allow_null=True)


class OriginTemplateSlotChoiceSerializer(serializers.ModelSerializer):
    """One priced answer on an Upbringing prompt (#3617, #3660, #3675).

    The seed stays server-side.
    """

    offers = serializers.SerializerMethodField()

    class Meta:
        model = OriginTemplateSlotChoice
        fields = [
            "id",
            "name",
            "description",
            "cg_point_cost",
            "cost_per_influence",
            "offers",
            "sort_order",
        ]
        read_only_fields = fields

    @extend_schema_field(OriginChoiceOfferSerializer(many=True))
    def get_offers(self, obj: OriginTemplateSlotChoice) -> list[dict]:
        """Distinction offers this answer opens, from the view's per-template map.

        ``offers_by_choice`` is built once per request in
        ``CGOriginTemplateViewSet.list()`` over every template being listed - never a
        ``Prefetch(to_attr=)`` on this SharedMemoryModel row (ADR-0263).
        """
        offers = self.context.get("offers_by_choice", {}).get(obj.id, [])
        return [_offer_row(offer, with_arrival=True) for offer in offers]


class OriginTemplateSlotSerializer(serializers.ModelSerializer):
    """Slot prompt within an origin template (#2478, #3617, #3660)."""

    choices = serializers.SerializerMethodField()
    shown_for_choice_ids = serializers.SerializerMethodField()
    groups = serializers.SerializerMethodField()

    class Meta:
        model = OriginTemplateSlot
        fields = [
            "id",
            "name",
            "prompt",
            "example",
            "sort_order",
            "is_required",
            "applies_to",
            "allows_text",
            "kind",
            "connection_kind",
            "life_stage",
            "anchor_source",
            "same_anchor_as",
            "follow_up_to",
            "shown_for_choice_ids",
            "groups",
            "choices",
        ]
        read_only_fields = fields

    @extend_schema_field(OriginTemplateSlotChoiceSerializer(many=True))
    def get_choices(self, obj: OriginTemplateSlot) -> list[dict]:
        """Return this slot's active choices from the parent's flat-queried grouping.

        ADR-0263: a ``to_attr`` prefetch keyed on a per-slot query would be a new
        stale-cache hit on this identity-mapped model, so the parent serializer
        (``CGOriginTemplateSerializer.get_slots``) runs one flat query for every
        slot's choices and passes the grouping down via context instead (mirrors
        the two-flat-queries approach in ``validators.py:_get_prompt_errors``).
        Context is forwarded (not just the rows) so
        ``OriginTemplateSlotChoiceSerializer.get_offers`` can read the
        ``offers_by_choice`` map the top-level view built (#3675).
        """
        rows = self.context.get("choices_by_slot", {}).get(obj.id, [])
        return OriginTemplateSlotChoiceSerializer(rows, many=True, context=self.context).data

    @extend_schema_field(serializers.ListField(child=serializers.IntegerField()))
    def get_shown_for_choice_ids(self, obj: OriginTemplateSlot) -> list[int]:
        """Choice ids on ``follow_up_to`` that reveal this slot; ``[]`` means any answer.

        Resolved by the parent serializer's flat query over the M2M through table
        (``CGOriginTemplateSerializer.get_slots``), never a per-slot ``.shown_for_choices
        .all()`` call here (ADR-0263).
        """
        return self.context.get("branch_ids_by_slot", {}).get(obj.id, [])

    @extend_schema_field(OriginGroupSerializer(many=True))
    def get_groups(self, obj: OriginTemplateSlot) -> list[dict]:
        """Groups a POOL/LISTED question offers; ``[]`` for every other source.

        SAME_AS / SERVED_HOUSE / OWN_FAMILY depend on draft state a template read
        doesn't have, so the frontend resolves those from the draft instead
        (``CGOriginTemplateSerializer.get_slots`` only populates this context key
        for POOL/LISTED).
        """
        payload = self.context.get("groups_by_slot", {}).get(obj.id, [])
        return OriginGroupSerializer(payload, many=True).data


class CGOriginTemplateSerializer(serializers.ModelSerializer):
    """Origin template for the CG guided flow (#2478, #3617).

    Backs ``GET /api/character-creation/origin-templates/``.
    """

    slots = serializers.SerializerMethodField()
    claimable_kind_ids = serializers.SerializerMethodField()
    family_templates = serializers.SerializerMethodField()

    class Meta:
        model = OriginTemplate
        fields = [
            "id",
            "name",
            "frame_narrative",
            "is_active",
            "sort_order",
            "cg_point_cost",
            "allows_claim_family",
            "allows_name_family",
            "allows_no_family",
            "parentage",
            "parentage_note",
            "max_claim_tier",
            "claimable_kind_ids",
            "family_templates",
            "slots",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_family_templates(self, obj: OriginTemplate) -> list[dict]:
        """``FamilyTemplateSerializer`` is defined later in this module (near

        ``HouseTemplateOptionSerializer``, which it extends) - resolved by name
        at call time, not at class-definition time, so the forward reference
        never raises ``NameError`` on import.
        """
        return FamilyTemplateSerializer(
            obj.family_templates.all(), many=True, context=self.context
        ).data

    @extend_schema_field(serializers.ListField(child=serializers.IntegerField()))
    def get_claimable_kind_ids(self, obj: OriginTemplate) -> list[int]:
        """Prefer the list view's batched grouping; fall back to a direct query.

        ``CGOriginTemplateViewSet.list()`` passes ``claimable_kind_ids_by_template``
        (one flat query for the whole response) into context. Nested usage
        (``CharacterDraftSerializer.selected_origin_template``) never provides that
        key, since it is one object, not a list - a direct query there is a single
        query, not a loop.
        """
        grouping = self.context.get("claimable_kind_ids_by_template")
        if grouping is not None:
            return list(grouping.get(obj.id, []))
        return list(obj.claimable_kinds.values_list("id", flat=True))

    @extend_schema_field(OriginTemplateSlotSerializer(many=True))
    def get_slots(self, obj: OriginTemplate) -> list[dict]:
        """Return nested slots from ``obj.questions``.

        ``obj.questions`` is a ``PrunedCachedProperty`` (ADR-0298) - fed for the
        whole page by ``CGOriginTemplateViewSet.get_queryset()``'s ``Prefetch``.
        Safe on this identity-mapped model even though a plain ``to_attr``
        attribute wasn't (ADR-0263, #3673): a data descriptor's own freshness
        check and pk-nulled self-healing are what ADR-0298 adds on top.

        Choices and the branch-choice ids are each resolved with one flat query
        across every slot on this template, grouped by slot id in Python (see
        ``OriginTemplateSlotSerializer.get_choices``/``get_shown_for_choice_ids``).
        The groups a POOL or LISTED slot offers are batched the same way and
        never a per-slot query (#3660 ruling D): ``_batch_listed_groups`` runs
        one query over the ``anchor_orgs`` M2M's through table for every LISTED
        slot on the template, and ``_batch_pool_groups`` runs ONE ``Organization``
        query ORing every POOL slot's (org_type, society) filter together, then
        re-applies each slot's own filter (plus ``exclude_covert``) in Python to
        partition the shared result set back out per slot. Neither call's query
        count grows with the number of group questions. ``questionnaire.
        resolve_groups`` stays the draft-time resolver (SAME_AS / SERVED_HOUSE /
        OWN_FAMILY, and other single-slot callers) and is not used here.

        The cards each answer opens come from the list view's ``offers_by_choice``. The
        draft's own copy of its template has no such view, so it is read here, for the
        ``draft`` in context: the Lineage page draws an answer's cards from that copy.
        """
        from world.character_creation.questionnaire import is_general_write_in  # noqa: PLC0415

        choices_by_slot: dict[int, list[OriginTemplateSlotChoice]] = defaultdict(list)
        slot_ids = [slot.id for slot in obj.questions]
        if slot_ids:
            choice_rows = OriginTemplateSlotChoice.objects.filter(
                slot_id__in=slot_ids, is_active=True
            ).order_by("sort_order")
            for choice in choice_rows:
                choices_by_slot[choice.slot_id].append(choice)
        # A general write-in never renders (#4395): it leaves the payload too.
        slots = [
            slot
            for slot in obj.questions
            if not is_general_write_in(slot, has_choices=bool(choices_by_slot.get(slot.id)))
        ]
        slot_ids = [slot.id for slot in slots]

        branch_ids_by_slot: dict[int, list[int]] = defaultdict(list)
        if slot_ids:
            through = OriginTemplateSlot.shown_for_choices.through
            for slot_id, choice_id in through.objects.filter(
                origintemplateslot_id__in=slot_ids
            ).values_list("origintemplateslot_id", "origintemplateslotchoice_id"):
                branch_ids_by_slot[slot_id].append(choice_id)

        orgs_by_slot = {**_batch_listed_groups(slots), **_batch_pool_groups(slots)}
        groups_by_slot: dict[int, list[dict]] = {
            slot_id: [_group_payload(org) for org in orgs] for slot_id, orgs in orgs_by_slot.items()
        }

        offers = self.context.get("offers_by_choice")
        if offers is None:
            offers = offers_by_choice([obj], draft=self.context.get("draft"))
        nested_context = {
            **self.context,
            "choices_by_slot": choices_by_slot,
            "branch_ids_by_slot": branch_ids_by_slot,
            "groups_by_slot": groups_by_slot,
            "offers_by_choice": offers,
        }
        return OriginTemplateSlotSerializer(slots, many=True, context=nested_context).data


class DraftMarkingSerializer(serializers.ModelSerializer):
    """CG-authored body markings (#2985) — materialized at finalization."""

    class Meta:
        model = DraftMarking
        fields = ["id", "body_region", "kind", "name", "description"]


class StrikingQualityOptionSerializer(serializers.Serializer):
    """One quality a striking feature can have (#5283): its stored value and its word."""

    value = serializers.CharField()
    label = serializers.CharField()


class DraftStrikingFeatureSerializer(serializers.ModelSerializer):
    """One striking feature on a draft (#5283): a quality on a trait or on a marking.

    The description is not here. A trait's is the draft's ``form_trait_descriptors``
    entry and a marking's is the marking's own description, each kept once for the
    feature. ``trait_name`` is the key ``draft_data["form_traits"]`` uses.

    A write needs ``context["draft"]``, the requester's draft: the view passes it.
    """

    trait_name = serializers.SerializerMethodField()

    class Meta:
        model = DraftStrikingFeature
        fields = ["id", "trait", "trait_name", "marking", "quality"]

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Offer only the requester's own draft's markings, so another account's marking
        answers as a missing one does."""
        super().__init__(*args, **kwargs)
        draft = self.context.get("draft")
        if draft is not None:
            self.fields["marking"].queryset = DraftMarking.objects.filter(draft=draft)

    def get_trait_name(self, obj: DraftStrikingFeature) -> str:
        """The trait's name, blank for a row on a marking."""
        return obj.trait.name if obj.trait_id is not None else ""

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """One feature of this draft, a quality this database has, and no repeat."""
        draft: CharacterDraft = self.context["draft"]
        row = self.instance
        trait = attrs.get("trait")
        marking = attrs.get("marking")
        if row is not None and trait is None and marking is None:
            # A change of quality alone keeps the row's feature.
            trait, marking = row.trait, row.marking
        # A change of feature names the new one, so the other side is cleared.
        attrs["trait"], attrs["marking"] = trait, marking
        quality = attrs.get("quality", row.quality if row is not None else None)
        if (trait is None) == (marking is None):
            raise serializers.ValidationError({"trait": "A striking feature sits on one feature."})
        if marking is not None and marking.draft_id != draft.pk:
            raise serializers.ValidationError({"marking": "That marking is not on this draft."})
        if trait is not None:
            self._check_trait(draft, trait)
        if quality not in quality_targets():
            raise serializers.ValidationError({"quality": "That quality is not available."})
        held = DraftStrikingFeature.objects.filter(draft=draft, quality=quality)
        held = held.filter(trait=trait) if trait is not None else held.filter(marking=marking)
        if row is not None:
            held = held.exclude(pk=row.pk)
        if held.exists():
            raise serializers.ValidationError({"quality": "This feature already has that quality."})
        return attrs

    @staticmethod
    def _check_trait(draft: CharacterDraft, trait: FormTrait) -> None:
        """A trait the draft's species offers, with an option chosen for it."""
        species = draft.selected_species
        offered = (
            get_cg_form_options(species, draft.layered_base_species) if species is not None else {}
        )
        if trait not in offered:
            raise serializers.ValidationError(
                {"trait": "Your character's species does not have that feature."}
            )
        if not (draft.draft_data.get("form_traits") or {}).get(trait.name):
            raise serializers.ValidationError(
                {
                    "trait": (
                        f"Pick your character's {trait.display_name.lower()} "
                        "before adding a striking feature."
                    )
                }
            )


class ColorRequestSerializer(serializers.Serializer):
    """One color as the Customize panel asks for it (#5611).

    A listed ``option`` at one of its five shades, or an exact ``color_hex`` off the
    wheel, which the server names and stores under the option it belongs to.
    """

    option = serializers.PrimaryKeyRelatedField(
        queryset=FormTraitOption.objects.all(), required=False, allow_null=True
    )
    shade = serializers.ChoiceField(choices=ColorShade.choices, required=False, allow_blank=True)
    color_hex = serializers.RegexField(HEX_COLOR_PATTERN, required=False, allow_blank=True)
    description = serializers.CharField(
        required=False, allow_blank=True, max_length=COLOR_DESCRIPTION_MAX_LENGTH
    )


class ShadeSwatchSerializer(serializers.Serializer):
    """One of a color's five shades. A blank ``shade`` is the color as it is."""

    shade = serializers.CharField(allow_blank=True)
    label = serializers.CharField()
    color_hex = serializers.CharField()


class ShownColorSerializer(serializers.Serializer):
    """A ``world.character_creation.coloring.ShownColor`` (#5611)."""

    option = serializers.IntegerField()
    name = serializers.CharField()
    shade = serializers.CharField(allow_blank=True)
    color_hex = serializers.CharField(allow_blank=True)
    description = serializers.CharField(allow_blank=True)
    uncanny = serializers.BooleanField()
    custom = serializers.BooleanField()
    words = serializers.CharField()
    shades = ShadeSwatchSerializer(many=True)


class DraftColoringSerializer(serializers.ModelSerializer):
    """How a draft customizes one color feature (#5611).

    A write names the feature and sends the whole coloring: the base color, the pattern
    and, with a pattern, the second color. It replaces what the feature held. The
    answer is the coloring as stored, with each color's name and the words the feature
    reads as. ``trait_name`` is the key ``draft_data["form_traits"]`` uses, and
    ``base_color.option`` is the pick the write left there.

    A write needs ``context["draft"]``, the requester's draft: the view passes it.
    """

    trait_name = serializers.CharField(source="trait.name", read_only=True)
    pattern = serializers.ChoiceField(
        choices=ColorPattern.choices, required=False, allow_blank=True
    )
    base = ColorRequestSerializer(write_only=True)
    second = ColorRequestSerializer(write_only=True, required=False, allow_null=True)
    base_color = serializers.SerializerMethodField()
    second_color = serializers.SerializerMethodField()
    words = serializers.SerializerMethodField()

    class Meta:
        model = DraftColoring
        fields = [
            "id",
            "trait",
            "trait_name",
            "pattern",
            "base",
            "second",
            "base_color",
            "second_color",
            "words",
        ]

    @extend_schema_field(ShownColorSerializer)
    def get_base_color(self, obj: DraftColoring) -> dict[str, Any]:
        shown = shown_color(obj.trait, obj.option, obj.color_hex, obj.shade, obj.description)
        return ShownColorSerializer(shown).data

    @extend_schema_field(ShownColorSerializer(allow_null=True))
    def get_second_color(self, obj: DraftColoring) -> dict[str, Any] | None:
        if not obj.pattern or obj.second_option is None:
            return None
        shown = shown_color(
            obj.trait,
            obj.second_option,
            obj.second_color_hex,
            obj.second_shade,
            obj.second_description,
        )
        return ShownColorSerializer(shown).data

    def get_words(self, obj: DraftColoring) -> str:
        return row_words(obj)

    def create(self, validated_data: dict[str, Any]) -> DraftColoring:
        """Set the feature's coloring; a color the draft may not have is refused."""
        draft: CharacterDraft = self.context["draft"]
        second_data = validated_data.get("second")
        try:
            return set_draft_coloring(
                draft,
                validated_data["trait"],
                base=ColorRequest(**validated_data["base"]),
                pattern=validated_data.get("pattern", ""),
                second=ColorRequest(**second_data) if second_data else None,
            )
        except ColorNotAllowedError as error:
            raise serializers.ValidationError({"color": [error.user_message]}) from error


class OfferEffectTermSerializer(serializers.Serializer):
    """A ``world.character_creation.types.OfferEffectTerm`` (#4872)."""

    target = serializers.CharField()
    label = serializers.CharField()
    value = serializers.IntegerField(allow_null=True)
    immune = serializers.BooleanField()
    reads_as = serializers.ChoiceField(choices=ReadsAs.choices)


class OfferTermSerializer(serializers.Serializer):
    """A ``world.character_creation.types.OfferTerm`` (#4872)."""

    name = serializers.CharField()
    label = serializers.CharField()
    definition = serializers.CharField(allow_blank=True)


class VisibleOfferSerializer(serializers.Serializer):
    """A ``world.character_creation.types.VisibleOffer`` (#3675)."""

    offer_id = serializers.IntegerField()
    distinction_id = serializers.IntegerField()
    name = serializers.CharField()
    distinction_name = serializers.CharField()
    #: What a life-page card reads under its name (#5099).
    distinction_description = serializers.CharField(allow_blank=True)
    player_line = serializers.CharField()
    chapter = serializers.CharField()
    arrives_as = serializers.CharField()
    opener_label = serializers.CharField()
    cost_per_rank = serializers.IntegerField()
    max_rank = serializers.IntegerField()
    is_locked = serializers.BooleanField()
    lock_reason = serializers.CharField()
    opener_key = serializers.CharField()
    first_look = serializers.BooleanField()
    held = serializers.BooleanField()
    effect_line = serializers.CharField()
    #: The life page (#4872): the heading the answer sits under, whether the card
    #: takes a figure's name, and the effects with their magnitudes.
    group = serializers.CharField(allow_blank=True)
    asks_figure_name = serializers.BooleanField()
    effects = OfferEffectTermSerializer(many=True)


class BeatPoolEntrySerializer(serializers.Serializer):
    """A ``world.character_creation.types.BeatPoolEntry`` (#4124)."""

    beat_id = serializers.IntegerField()
    name = serializers.CharField()
    prompt = serializers.CharField()
    life_stage = serializers.CharField()
    selection = serializers.CharField()
    taken = serializers.BooleanField()
    unknown = serializers.BooleanField()
    line = serializers.CharField(allow_blank=True)
    answer_offer_ids = serializers.ListField(child=serializers.IntegerField())
    allowance = serializers.IntegerField(allow_null=True)
    allowance_is_points = serializers.BooleanField()


class GlimpseCardSerializer(serializers.Serializer):
    """A ``world.character_creation.types.GlimpseCard`` (#5292)."""

    distinction_id = serializers.IntegerField()
    name = serializers.CharField()
    axis = serializers.CharField(allow_blank=True)


class OffersResponseSerializer(serializers.Serializer):
    """The ``offers`` payload the offers action returns (#3675). A distinction the route
    closes is absent from ``offers`` and named nowhere else (#4979)."""

    offers = VisibleOfferSerializer(many=True)
    #: The terms on the offers' mechanics lines with their definitions (#4872).
    terms = OfferTermSerializer(many=True)
    #: The cards the Glimpse has given the draft (#5292); empty for any other chapter.
    glimpse_cards = GlimpseCardSerializer(many=True)


def _clean_entry_visibility(entry: dict) -> dict[str, object]:
    """Who can see a draft's goal, like or struggle, as the four keys the draft stores
    (#5381). The same check play runs (``clean_visibility_choice``); a row that names
    none is private.
    """
    from world.secrets.entry_visibility import (  # noqa: PLC0415
        EntryVisibilityError,
        clean_visibility_choice,
    )

    try:
        return clean_visibility_choice(entry).as_draft_keys()
    except EntryVisibilityError as exc:
        raise serializers.ValidationError(exc.user_message) from exc


class CharacterDraftSerializer(serializers.ModelSerializer):
    """Serializer for character drafts."""

    selected_area = StartingAreaSerializer(read_only=True)
    selected_area_id = serializers.PrimaryKeyRelatedField(
        queryset=StartingArea.objects.all(),
        source="selected_area",
        write_only=True,
        required=False,
        allow_null=True,
    )
    selected_beginnings = BeginningsSerializer(read_only=True)
    selected_beginnings_id = serializers.PrimaryKeyRelatedField(
        queryset=Beginnings.objects.all(),
        source="selected_beginnings",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Species selection
    selected_species = SpeciesSerializer(read_only=True)
    selected_species_id = serializers.PrimaryKeyRelatedField(
        queryset=Species.objects.all(),
        source="selected_species",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Life Before Undeath (#5612): the species a vampire was. Read back as the base
    # the draft carries, so a dhampir shows the base read from their parent.
    selected_base_species = serializers.SerializerMethodField()
    selected_base_species_id = serializers.PrimaryKeyRelatedField(
        queryset=Species.objects.filter(is_layered=False),
        source="selected_base_species",
        write_only=True,
        required=False,
        allow_null=True,
    )
    selected_gender = GenderSerializer(read_only=True)
    selected_gender_id = serializers.PrimaryKeyRelatedField(
        queryset=Gender.objects.filter(is_cg_selectable=True),
        source="selected_gender",
        write_only=True,
        required=False,
        allow_null=True,
    )
    family = FamilySerializer(read_only=True)
    family_id = serializers.PrimaryKeyRelatedField(
        queryset=Family.objects.all(),
        source="family",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # The Upbringing and family path taken under it (#3617).
    selected_origin_template = serializers.SerializerMethodField()
    selected_origin_template_id = serializers.PrimaryKeyRelatedField(
        queryset=OriginTemplate.objects.filter(is_active=True),
        source="selected_origin_template",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Worship declarations (#2355) — the draft is owner-facing, so the secret pick
    # is visible here; it never leaves the draft/owner surfaces post-finalization.
    public_worship = WorshippedBeingRefSerializer(read_only=True)
    public_worship_id = serializers.PrimaryKeyRelatedField(
        queryset=WorshippedBeing.objects.filter(is_active=True),
        source="public_worship",
        write_only=True,
        required=False,
        allow_null=True,
    )
    secret_worship = WorshippedBeingRefSerializer(read_only=True)
    secret_worship_id = serializers.PrimaryKeyRelatedField(
        queryset=WorshippedBeing.objects.filter(is_active=True),
        source="secret_worship",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Kinship slot claim (#2062)
    claimed_kin_slot_id = serializers.PrimaryKeyRelatedField(
        queryset=Kinsperson.objects.filter(is_appable=True, sheet__isnull=True),
        source="claimed_kin_slot",
        write_only=True,
        required=False,
        allow_null=True,
    )
    claimed_kin_pool_id = serializers.PrimaryKeyRelatedField(
        queryset=KinSlotPool.objects.filter(count_remaining__gt=0),
        source="claimed_kin_pool",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Vacancy claim / served-house pick (#3648)
    selected_vacancy_id = serializers.PrimaryKeyRelatedField(
        queryset=Vacancy.objects.filter(is_active=True),
        source="selected_vacancy",
        write_only=True,
        required=False,
        allow_null=True,
    )
    selected_vacancy = serializers.PrimaryKeyRelatedField(read_only=True)
    # The land picked in the house builder (#6162): recorded at the pick so it is held.
    claimed_title_id = serializers.PrimaryKeyRelatedField(
        queryset=Title.objects.all(),
        source="claimed_title",
        write_only=True,
        required=False,
        allow_null=True,
    )
    claimed_title = serializers.PrimaryKeyRelatedField(read_only=True)
    served_house_id = serializers.PrimaryKeyRelatedField(
        queryset=Organization.objects.all(),
        source="served_house",
        write_only=True,
        required=False,
        allow_null=True,
    )
    served_house = serializers.PrimaryKeyRelatedField(read_only=True)
    defer_parents = serializers.BooleanField(required=False)
    claimed_kin_slot = serializers.PrimaryKeyRelatedField(read_only=True)
    claimed_kin_pool = serializers.PrimaryKeyRelatedField(read_only=True)
    # Invented cross-species parent (#2815)
    second_parent_species = serializers.PrimaryKeyRelatedField(read_only=True)
    second_parent_species_id = serializers.PrimaryKeyRelatedField(
        queryset=Species.objects.all(),
        source="second_parent_species",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # A vampire other parent's Life Before Undeath (#5612).
    second_parent_base_species = serializers.PrimaryKeyRelatedField(read_only=True)
    second_parent_base_species_id = serializers.PrimaryKeyRelatedField(
        queryset=Species.objects.filter(is_layered=False),
        source="second_parent_base_species",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Appearance fields
    height_band = serializers.SerializerMethodField()
    # Any band resolves here; ``validate`` refuses one the draft is not offered (#5315).
    height_band_id = serializers.PrimaryKeyRelatedField(
        queryset=HeightBand.objects.all(),
        source="height_band",
        write_only=True,
        required=False,
        allow_null=True,
    )
    height_inches = serializers.IntegerField(required=False, allow_null=True)
    # The bands the Appearance stage offers this draft: the selectable ones plus any a
    # taller height band card opens (#5315).
    height_bands = serializers.SerializerMethodField()
    build = BuildSerializer(read_only=True)
    build_id = serializers.PrimaryKeyRelatedField(
        queryset=Build.objects.filter(is_cg_selectable=True),
        source="build",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Path selection
    selected_path = PathSerializer(read_only=True)
    selected_path_id = serializers.PrimaryKeyRelatedField(
        queryset=Path.objects.filter(stage=PathStage.PROSPECT, is_active=True),
        source="selected_path",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Tradition selection — SerializerMethodField (not a nested declaration) so
    # we can inject ``beginning_id`` into the TraditionSerializer's context per
    # draft. The nested serializer's ``_beginning_tradition`` resolves a
    # BeginningTradition row keyed on (beginning_id, tradition_id); without
    # the per-draft beginning_id it always returns None.
    selected_tradition = serializers.SerializerMethodField()
    selected_tradition_id = serializers.PrimaryKeyRelatedField(
        queryset=Tradition.objects.filter(is_active=True),
        source="selected_tradition",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # The Gift stage's style step (#4921): one of the styles the Tradition teaches.
    selected_combat_style = serializers.PrimaryKeyRelatedField(read_only=True)
    selected_combat_style_id = serializers.PrimaryKeyRelatedField(
        queryset=CombatStyle.objects.all(),
        source="selected_combat_style",
        write_only=True,
        required=False,
        allow_null=True,
    )
    # Whether account has existing characters (for advanced CG options)
    has_existing_characters = serializers.SerializerMethodField()
    # CG points computed fields
    cg_points_spent = serializers.SerializerMethodField()
    cg_points_remaining = serializers.SerializerMethodField()
    # Striking features (#5283): the draft's rows, and the qualities this database can
    # offer (one whose modifier target is missing is left out).
    striking_features = serializers.SerializerMethodField()
    striking_qualities = serializers.SerializerMethodField()
    # The draft's customized colors (#5611), one row per feature opened in Customize.
    colorings = serializers.SerializerMethodField()
    stat_bonuses = serializers.SerializerMethodField()
    stage_completion = serializers.SerializerMethodField()
    stage_errors = serializers.SerializerMethodField()
    surname = serializers.SerializerMethodField()
    visited_stages = serializers.SerializerMethodField()
    optional_stages = serializers.SerializerMethodField()
    stats_points_remaining = serializers.SerializerMethodField()
    stats_budget = serializers.SerializerMethodField()
    # The total of goal points and the limit for one goal (#5381); the Goals section
    # counts against these and never against a number of its own.
    goal_points = serializers.SerializerMethodField()
    # Gift-stage technique pick budget (#2426 Task 10) — CharacterDraft property,
    # base 1 + any distinction bonus; the GiftStage funnel's technique picker
    # needs it for the "n of m chosen" budget banner.
    starting_technique_picks = serializers.IntegerField(read_only=True)
    # The points the Gift stage's resonance step spreads (#5123): DriftConfig's
    # creation_points, so the stepper's budget is never a number the frontend owns.
    resonance_creation_points = serializers.SerializerMethodField()
    # The Magic-skill training pool and the player's allocation of it (#4659).
    magic_training = serializers.SerializerMethodField()
    # The age range CG accepts for this draft: the general cap tightened by
    # eternal youth and by the heritage's first appearance (#3663). The
    # appearance stage clamps to these instead of knowing the rule.
    age_min = serializers.SerializerMethodField()
    age_max = serializers.SerializerMethodField()
    # The career points the age holds but the picks do not spend (#5202), so Review can
    # name them as it names unspent CG points.
    career_points_unspent = serializers.SerializerMethodField()
    # The birthday picker's month names in calendar order (#4185), so the folio
    # never keeps its own copy of the game's calendar.
    ic_month_names = serializers.SerializerMethodField()
    # Distinctions the Upbringing answers grant, shown locked in the Distinctions
    # stage so a player can't also hand-pick one already bundled in (#3660).
    bundled_distinctions = serializers.SerializerMethodField()
    # The Actor's Sheet (#3621): who the draft may name as its enemy, the two price
    # scales, and whether the First Journal is offered (an Arx start).
    enemy_offers = serializers.SerializerMethodField()
    enemy_price_tables = serializers.SerializerMethodField()
    enemy_degree_grants = serializers.SerializerMethodField()
    enemy_reasons = serializers.SerializerMethodField()
    introductions_offered = serializers.SerializerMethodField()
    # The Final Touches chapter (#4846): the optional questions the held cards ask, and
    # the crime kinds the first of them picks from.
    final_touches_prompts = serializers.SerializerMethodField()
    crime_kinds = serializers.SerializerMethodField()
    # The cards behind those prompts and the organizations an open organization grant
    # picks from (#4852, slice 6 of #4813).
    final_touches_cards = serializers.SerializerMethodField()
    organization_choices = serializers.SerializerMethodField()
    # OWN_FAMILY/SERVED_HOUSE GROUP questions' resolved org, since the frontend has
    # no way to derive these itself (#3660 ruling L; see questionnaire.derived_anchors).
    derived_anchors = serializers.SerializerMethodField()

    class Meta:
        model = CharacterDraft
        fields = [
            "id",
            "current_stage",
            "selected_area",
            "selected_area_id",
            "selected_beginnings",
            "selected_beginnings_id",
            "selected_species",
            "selected_species_id",
            "selected_base_species",
            "selected_base_species_id",
            "selected_gender",
            "selected_gender_id",
            "age",
            "birthday_month",
            "birthday_day",
            "family",
            "family_id",
            "selected_origin_template",
            "selected_origin_template_id",
            "family_path",
            "claimed_kin_slot",
            "claimed_kin_slot_id",
            "claimed_kin_pool",
            "claimed_kin_pool_id",
            "selected_vacancy",
            "selected_vacancy_id",
            "claimed_title",
            "claimed_title_id",
            "served_house",
            "served_house_id",
            "defer_parents",
            "second_parent_species",
            "second_parent_species_id",
            "second_parent_base_species",
            "second_parent_base_species_id",
            "height_band",
            "height_band_id",
            "height_bands",
            "height_inches",
            "build",
            "build_id",
            "selected_path",
            "selected_path_id",
            "selected_tradition",
            "selected_tradition_id",
            "selected_combat_style",
            "selected_combat_style_id",
            "public_worship",
            "public_worship_id",
            "secret_worship",
            "secret_worship_id",
            "draft_data",
            "has_existing_characters",
            "cg_points_spent",
            "cg_points_remaining",
            "striking_features",
            "striking_qualities",
            "colorings",
            "stat_bonuses",
            "stage_completion",
            "stage_errors",
            "surname",
            "visited_stages",
            "optional_stages",
            "stats_points_remaining",
            "stats_budget",
            "goal_points",
            "starting_technique_picks",
            "resonance_creation_points",
            "magic_training",
            "age_min",
            "age_max",
            "career_points_unspent",
            "ic_month_names",
            "bundled_distinctions",
            "derived_anchors",
            "enemy_offers",
            "enemy_price_tables",
            "enemy_degree_grants",
            "enemy_reasons",
            "introductions_offered",
            "final_touches_prompts",
            "crime_kinds",
            "final_touches_cards",
            "organization_choices",
        ]
        read_only_fields = [
            "id",
            "age_min",
            "age_max",
            "career_points_unspent",
            "ic_month_names",
            "enemy_offers",
            "enemy_price_tables",
            "enemy_degree_grants",
            "enemy_reasons",
            "introductions_offered",
            "final_touches_prompts",
            "crime_kinds",
            "final_touches_cards",
            "organization_choices",
            "has_existing_characters",
            "cg_points_spent",
            "cg_points_remaining",
            "striking_features",
            "striking_qualities",
            "colorings",
            "stat_bonuses",
            "stage_completion",
            "stage_errors",
            "surname",
            "visited_stages",
            "optional_stages",
            "stats_points_remaining",
            "stats_budget",
            "goal_points",
            "starting_technique_picks",
            "resonance_creation_points",
            "magic_training",
            "bundled_distinctions",
            "derived_anchors",
        ]

    @extend_schema_field(HeightBandSerializer(allow_null=True))
    def get_height_band(self, obj: CharacterDraft) -> dict | None:
        """The band the draft's height is in, with its range for the draft's gender."""
        band = obj.current_height_band()
        if band is None:
            return None
        return HeightBandSerializer(band, context={"gender": obj.selected_gender}).data

    @extend_schema_field(HeightBandSerializer(many=True))
    def get_height_bands(self, obj: CharacterDraft) -> list[dict]:
        """The bands this draft may pick, tallest-opening cards included (#5315)."""
        return HeightBandSerializer(
            obj.offered_height_bands(), many=True, context={"gender": obj.selected_gender}
        ).data

    def get_has_existing_characters(self, obj: CharacterDraft) -> bool:
        """True if account has any active roster tenure (for advanced CG options)."""
        from world.roster.models import RosterEntry  # noqa: PLC0415

        return RosterEntry.objects.for_account(obj.account).exists()

    def get_selected_tradition(self, obj: CharacterDraft) -> dict | None:
        """Render the selected tradition with this draft's beginning_id in context.

        TraditionSerializer._beginning_tradition resolves a BeginningTradition row
        keyed on (beginning_id, tradition_id). Drafts carry both pieces of state
        directly, so we inject ``beginning_id`` into a per-draft context rather than
        relying on the list endpoint's pre-built map.
        """
        if obj.selected_tradition is None:
            return None
        nested_context = dict(self.context)
        nested_context["beginning_id"] = obj.selected_beginnings_id
        return TraditionSerializer(obj.selected_tradition, context=nested_context).data

    @extend_schema_field(CGOriginTemplateSerializer(allow_null=True))
    def get_selected_origin_template(self, obj: CharacterDraft) -> dict | None:
        """The draft's Upbringing, its answers' cards filtered for this draft."""
        if obj.selected_origin_template is None:
            return None
        nested_context = {**self.context, "draft": obj}
        return CGOriginTemplateSerializer(obj.selected_origin_template, context=nested_context).data

    def to_representation(self, instance: CharacterDraft) -> dict:
        """One validator pass per response (#5130).

        ``stage_completion`` is ``stage_errors`` read the other way. When each key
        ran its own pass the validators were 120 of the 171 queries a complete
        draft's response made, so a click in character creation waited on the same
        work twice. The pass is still made for every response and never kept on the
        draft (``CharacterDraft.get_stage_validation_errors`` says why).
        """
        data = super().to_representation(instance)
        data["stage_completion"] = instance.stage_completion_from(data["stage_errors"])
        return data

    def get_stage_completion(self, _obj: CharacterDraft) -> dict[int, bool]:
        """Get completion status for each stage."""
        # ``to_representation`` fills it from the same validator pass as
        # ``stage_errors``, so this getter makes none. The docstring above is the
        # schema's description of the field: a reworded one is an API-types drift.
        return {}

    def get_stage_errors(self, obj: CharacterDraft) -> StageValidationErrors:
        """Get validation errors for each stage."""
        return obj.get_stage_validation_errors()

    @extend_schema_field(serializers.DictField())
    def get_magic_training(self, obj: CharacterDraft) -> dict:
        """The Magic-skill training pool, its fit bonuses and the skills to spend it on."""
        from world.character_creation.magic_training import training_skills  # noqa: PLC0415
        from world.magic.services.teaching_fit import get_teaching_config  # noqa: PLC0415
        from world.skills.models import SkillPointBudget  # noqa: PLC0415

        pool = obj.magic_training_pool
        config = get_teaching_config()
        raw = obj.draft_data.get("magic_skills")
        allocation = raw if isinstance(raw, dict) else {}
        budget = SkillPointBudget.get_active_budget()
        max_value = budget.max_skill_value

        def value_of(skill_id: int) -> int:
            value = allocation.get(str(skill_id), 0)
            return value if isinstance(value, int) and not isinstance(value, bool) else 0

        # ``value`` is the pool points spent on the skill and ``base`` the rating it
        # starts at before any are spent: PATH_SKILL_START for the Path's skill, 0 for
        # the rest (#5394). The character's rating is base + value, up to ``max``.
        start = path_skill(obj)
        skills = [
            {
                "id": skill.pk,
                "name": skill.name,
                "value": value_of(skill.pk),
                "base": skill_start(start, skill.pk),
                "max": max_value,
            }
            for skill in training_skills(obj).order_by("name")
        ]
        return {
            "base_sources": [
                {
                    "name": source.name,
                    "rank": source.rank,
                    "points": source.points,
                    # Only a multi-rank distinction names its rank (slice 2 of #4659).
                    "show_rank": source.max_rank > 1,
                }
                for source in pool.sources
            ],
            "gift_bonus": pool.gift_bonus,
            "affinity_bonus": pool.affinity_bonus,
            # What each match is worth, for the cards that offer one before it is picked.
            "gift_match_points": config.gift_fit_training_bonus,
            "affinity_match_points": config.affinity_fit_training_bonus,
            "favored_gift_name": pool.fit.favored_gift_name,
            "favored_affinity_name": pool.fit.favored_affinity_name,
            "total": pool.total,
            "required_spend": pool.required_spend,
            # Magic skills move a whole tier at a time, like the Skills stage.
            "step": budget.points_per_tier,
            "allocated": sum(skill["value"] for skill in skills),
            "skills": skills,
        }

    def get_cg_points_spent(self, obj: CharacterDraft) -> int:
        """Get total CG points spent."""
        return obj.calculate_cg_points_spent()

    def get_cg_points_remaining(self, obj: CharacterDraft) -> int:
        """Get remaining CG points."""
        return obj.calculate_cg_points_remaining()

    @extend_schema_field(DraftStrikingFeatureSerializer(many=True))
    def get_striking_features(self, obj: CharacterDraft) -> list[dict[str, Any]]:
        """The draft's striking features, oldest first (#5283)."""
        return DraftStrikingFeatureSerializer(obj.striking_feature_rows(), many=True).data

    @extend_schema_field(DraftColoringSerializer(many=True))
    def get_colorings(self, obj: CharacterDraft) -> list[dict[str, Any]]:
        """The draft's customized colors (#5611)."""
        return DraftColoringSerializer(obj.coloring_rows(), many=True).data

    @extend_schema_field(StrikingQualityOptionSerializer(many=True))
    def get_striking_qualities(self, _obj: CharacterDraft) -> list[dict[str, str]]:
        """The qualities a striking feature can have here, in the page's order (#5283)."""
        return [{"value": quality.value, "label": quality.label} for quality in quality_targets()]

    def get_stat_bonuses(self, obj: CharacterDraft) -> dict[str, int]:
        """The species' stat bonuses. A card's effect on a statistic is not here (#5317)."""
        return obj.get_stat_bonuses_from_heritage()

    def get_stats_points_remaining(self, obj: CharacterDraft) -> int:
        """Get remaining stat points to allocate (0 = fully allocated)."""
        return obj.calculate_points_remaining()

    def get_surname(self, obj: CharacterDraft) -> str:
        """The family's name, the new family's, or the drawn card's surname; '' until one exists."""
        return obj.surname()

    def get_visited_stages(self, obj: CharacterDraft) -> list[int]:
        """The stages this draft has been opened on; the stage list shows a to-do for these only."""
        return obj.visited_stages()

    def get_optional_stages(self, _obj: CharacterDraft) -> list[int]:
        """The stages that ask nothing; the stage list reads "optional" for them."""
        return [int(stage) for stage in OPTIONAL_STAGES]

    @extend_schema_field(DraftGoalPointsSerializer())
    def get_goal_points(self, obj: CharacterDraft) -> dict[str, int]:
        """The total of goal points and the most one goal may hold, after the draft's cards."""
        from world.character_creation.validators import draft_goal_point_rules  # noqa: PLC0415

        rules = draft_goal_point_rules(obj)
        return {"total": rules.total, "limit": rules.limit}

    def get_stats_budget(self, obj: CharacterDraft) -> int:
        """The statistics points to place: the creation budget, species bonuses and the
        points a card buys (``CharacterDraft.calculate_stat_budget``)."""
        return obj.calculate_stat_budget()

    def get_resonance_creation_points(self, _obj: CharacterDraft) -> int:
        from world.magic.services.drift import get_drift_config  # noqa: PLC0415

        return get_drift_config().creation_points

    def get_age_min(self, obj: CharacterDraft) -> int:
        return career_minimum_age(obj)

    def get_career_points_unspent(self, obj: CharacterDraft) -> int:
        return career_points_unspent(obj)

    def get_age_max(self, obj: CharacterDraft) -> int:
        return draft_max_age(obj)

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_ic_month_names(self, _obj: CharacterDraft) -> list[str]:
        return [IC_MONTH_NAMES[month] for month in sorted(IC_MONTH_NAMES)]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_bundled_distinctions(self, obj: CharacterDraft) -> list[dict]:
        """Distinctions the Upbringing answers grant; shown locked in Distinctions (#3660)."""
        return list(obj.bundled_distinctions())

    @extend_schema_field(EnemyOfferSerializer(many=True))
    def get_enemy_offers(self, obj: CharacterDraft) -> list[dict]:
        """Persons and groups the draft may name as its enemy (#3621)."""
        from dataclasses import asdict  # noqa: PLC0415

        from world.character_creation.enemies import enemy_offers  # noqa: PLC0415

        return [asdict(offer) for offer in enemy_offers(obj)]

    @extend_schema_field(
        serializers.DictField(
            child=serializers.DictField(
                child=serializers.DictField(child=serializers.IntegerField())
            )
        )
    )
    def get_enemy_price_tables(self, obj: CharacterDraft) -> dict:  # noqa: ARG002
        """Both price scales, so the leaf can show the ledger line before it is chosen."""
        from world.character_creation.enemies import price_tables  # noqa: PLC0415

        return price_tables()

    @extend_schema_field(serializers.DictField(child=serializers.CharField()))
    def get_enemy_degree_grants(self, obj: CharacterDraft) -> dict[str, str]:  # noqa: ARG002
        """Degree value -> the Distinction(s) it bundles, so the row says "bundles Marked"."""
        from world.character_creation.enemies import degree_grants  # noqa: PLC0415

        return degree_grants()

    @extend_schema_field(EnemyReasonSerializer(many=True))
    def get_enemy_reasons(self, obj: CharacterDraft) -> list[dict]:  # noqa: ARG002
        """The authored reason list (#3709); the leaf filters it by the enemy's kind."""
        from world.character_creation.models import EnemyReason  # noqa: PLC0415

        return [
            {"id": r.pk, "name": r.name, "player_line": r.player_line, "fits": r.fits}
            for r in EnemyReason.objects.filter(is_active=True)
        ]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_final_touches_prompts(self, obj: CharacterDraft) -> list[str]:
        """The questions the draft's cards ask at Final Touches (#4846), ``FinalTouchesPrompt``
        values in enum order; empty for a draft holding no card that asks one."""
        from world.character_creation.offers import final_touches_prompts  # noqa: PLC0415

        return final_touches_prompts(obj)

    @extend_schema_field(CrimeKindSerializer(many=True))
    def get_crime_kinds(self, obj: CharacterDraft) -> list[dict]:  # noqa: ARG002
        """The justice list the crime prompt picks from (#4846)."""
        from world.justice.models import CrimeKind  # noqa: PLC0415

        return [
            {"id": k.pk, "slug": k.slug, "name": k.name, "description": k.description}
            for k in CrimeKind.objects.all()
        ]

    @extend_schema_field(FinalTouchesCardSerializer(many=True))
    def get_final_touches_cards(self, obj: CharacterDraft) -> list[dict]:
        """The held cards behind the Final Touches prompts, one entry per card and prompt
        (#4852); ``detail`` names the Path's stronger Aspect for ``path_aspect``."""
        from world.character_creation.offers import final_touches_cards  # noqa: PLC0415

        return [
            {
                "distinction_id": ask.distinction_id,
                "name": ask.name,
                "prompt": ask.prompt,
                "detail": ask.detail,
                "choices": [
                    {"id": c.id, "name": c.name, "is_covert": c.is_covert} for c in ask.choices
                ],
            }
            for ask in final_touches_cards(obj)
        ]

    @extend_schema_field(OrganizationChoiceSerializer(many=True))
    def get_organization_choices(self, obj: CharacterDraft) -> list[dict]:
        """The realm's organizations that admit player characters, for the organization
        prompt (#4852); empty when no held card asks it, so the list is never sent idly."""
        from world.character_creation.offers import organization_choices  # noqa: PLC0415

        if FinalTouchesPrompt.ORGANIZATION not in self.get_final_touches_prompts(obj):
            return []
        return [
            {"id": org.pk, "name": org.name, "is_covert": org.is_covert}
            for org in organization_choices(obj)
        ]

    @extend_schema_field(IntroductionsOfferedSerializer())
    def get_introductions_offered(self, obj: CharacterDraft) -> dict[str, bool]:
        """Which Introductions this draft is offered (the First Journal needs an Arx start)."""
        from world.character_creation.services import first_journal_offered  # noqa: PLC0415

        return {"first_journal": first_journal_offered(obj)}

    @extend_schema_field(serializers.DictField(child=DerivedAnchorSerializer(allow_null=True)))
    def get_derived_anchors(self, obj: CharacterDraft) -> dict[str, dict | None]:
        """OWN_FAMILY/SERVED_HOUSE GROUP questions' resolved org, keyed by slot id (#3660).

        JSON object keys are always strings, so a slot id that ``derived_anchors``
        keys by ``int`` comes back here keyed by ``str`` - the frontend looks each
        slot up by ``String(slot.id)``.
        """
        return {str(slot_id): anchor for slot_id, anchor in obj.derived_anchors().items()}

    def validate_claimed_title_id(self, value: Title | None) -> Title | None:
        """A land the draft's own choices allow, asked as when the house is filed (#6162).

        The family kind waits for the filing, since no template is chosen yet.
        """
        if value is None or self.instance is None:
            return value
        try:
            validate_claim_fits_draft(draft=self.instance, title=value, template=None)
        except HousesServiceError as exc:
            raise serializers.ValidationError(exc.user_message) from None
        return value

    def _refuse_held_picks(self, attrs: dict[str, Any]) -> None:
        """Refuse a new pick another live application holds, or one plainly gone (#6162).

        Only a pick being changed is asked: a pick the draft already has and has lost is
        reported by the Lineage stage, not by refusing every save.
        """
        changed = {
            field: attrs[field]
            for field in _PICK_FIELDS
            if attrs.get(field) is not None
            and attrs[field].pk != getattr(self.instance, f"{field}_id", None)
        }
        if not changed:
            return
        refused = unavailable_picks(
            held_by_others(self.instance),
            claimed_kin_slot=changed.get("claimed_kin_slot"),
            claimed_kin_pool=changed.get("claimed_kin_pool"),
            selected_vacancy=changed.get("selected_vacancy"),
            claimed_title=changed.get("claimed_title"),
        )
        if refused:
            raise serializers.ValidationError(
                {f"{field}_id": [line] for field, line in refused.items()}
            )

    def validate_selected_area_id(self, value):
        """Ensure user can access the selected area."""
        if value is None:
            return value

        request = self.context.get("request")
        if not request:
            return value

        if not get_accessible_starting_areas(request.user).filter(pk=value.pk).exists():
            msg = "You do not have access to this starting area."
            raise serializers.ValidationError(msg)
        return value

    def validate_selected_beginnings_id(self, value):
        """Ensure beginnings is valid for selected area."""
        if value is None:
            return value

        # Get the area from the request data or existing instance
        area = None
        _area_id_key = "selected_area_id"
        if _area_id_key in self.initial_data:
            area_id = self.initial_data.get("selected_area_id")
            if area_id:
                area = StartingArea.objects.filter(id=area_id).first()
        elif self.instance:
            area = self.instance.selected_area

        if area and value.starting_area != area:
            msg = "This beginnings option is not available for the selected starting area."
            raise serializers.ValidationError(msg)

        # A draft with no area has none to compare, so the beginning's own area is asked
        # the area's rule too (#5034).
        request = self.context.get("request")
        area_is_open = (
            request is None
            or get_accessible_starting_areas(request.user)
            .filter(pk=value.starting_area_id)
            .exists()
        )
        if not value.is_active or not area_is_open:
            msg = "You do not have access to this beginnings option."
            raise serializers.ValidationError(msg)

        return value

    def get_selected_base_species(self, obj: CharacterDraft) -> dict | None:
        """The base species the draft carries (#5612), or None."""
        base = obj.layered_base_species
        return SpeciesSerializer(base, context=self.context).data if base is not None else None

    def validate_selected_base_species_id(self, value):
        """Life Before Undeath must be one the beginning allows (#5612)."""
        if value is None:
            return value
        beginnings = self._requested_or_current(Beginnings, "selected_beginnings")
        if beginnings is not None and value not in beginnings.get_allowed_base_species():
            # PLACEHOLDER: Apostate rewrite
            msg = "This life is not open to the selected beginning."
            raise serializers.ValidationError(msg)
        return value

    def validate_selected_species_id(self, value):
        """Ensure species is valid for selected beginnings."""
        if value is None:
            return value

        # Get beginnings from request data or existing instance
        beginnings = None
        _beginnings_id_key = "selected_beginnings_id"
        if _beginnings_id_key in self.initial_data:
            beginnings_id = self.initial_data.get("selected_beginnings_id")
            if beginnings_id:
                beginnings = Beginnings.objects.filter(id=beginnings_id).first()
        elif self.instance:
            beginnings = self.instance.selected_beginnings

        if beginnings:
            available_species = beginnings.get_available_species()
            if value not in available_species:
                msg = "This species is not available for the selected beginnings."
                raise serializers.ValidationError(msg)

        return value

    def validate_selected_combat_style_id(self, value):
        """A style the draft's Tradition teaches (#4921); the PATCH's own Tradition wins."""
        if value is None:
            return value
        tradition_id = None
        tradition_key = "selected_tradition_id"
        if tradition_key in self.initial_data:
            tradition_id = self.initial_data.get(tradition_key)
        elif self.instance is not None:
            tradition_id = self.instance.selected_tradition_id
        if not tradition_id or not value.taught_by.filter(pk=tradition_id).exists():
            msg = "Your tradition does not teach this style."
            raise serializers.ValidationError(msg)
        return value

    def _requested_or_current(self, model, field: str, *, current: str | None = None):
        """The row this request names for ``<field>_id``, else the draft's own.

        ``current`` names the draft attribute to fall back on when it is not ``field``.
        """
        requested_id = self.initial_data.get(f"{field}_id")
        if requested_id:
            return model.objects.filter(id=requested_id).first()
        if self.instance:
            return getattr(self.instance, current or field)
        return None

    def validate_age(self, value):
        """Validate age against ``age_bounds`` for the draft's species and heritage (#3663).

        Species and Beginnings come from the same request when it changes them,
        else from the instance, so a PATCH that picks a Beginnings and an age
        together is judged against the Beginnings it picked.
        """
        if value is None:
            return value

        species = self._requested_or_current(Species, "selected_species")
        beginnings = self._requested_or_current(Beginnings, "selected_beginnings")
        # A dhampir's base is read from the parent, so the instance's carried base.
        base_species = self._requested_or_current(
            Species, "selected_base_species", current="layered_base_species"
        )
        bounds = age_bounds(species, beginnings, get_ic_now(), base_species)

        if value < AGE_MIN or value > AGE_MAX:
            msg = f"Age must be between {AGE_MIN} and {AGE_MAX} years."
            raise serializers.ValidationError(msg)
        self._refuse_age_under_career_points(value)
        if value <= bounds.maximum:
            return value
        # Name the cap that bound: eternal youth when it set the ceiling, else
        # the heritage's first appearance (the only other thing that tightens it).
        if (
            species is not None
            and has_eternal_youth(species, base_species)
            and bounds.maximum == AGE_MAX_ETERNAL_YOUTH
        ):
            msg = (
                f"{species.name} characters keep their eternal youth: age must be "
                f"at most {AGE_MAX_ETERNAL_YOUTH}."
            )
            raise serializers.ValidationError(msg)
        heritage = beginnings.heritage if beginnings is not None else None
        heritage_name = heritage.name if heritage is not None else "Characters of this heritage"
        msg = (
            f"{heritage_name} can be at most {bounds.maximum} years old: "
            f"the first were born in {bounds.heritage_first_year} AS."
        )
        raise serializers.ValidationError(msg)

    def _refuse_age_under_career_points(self, age: int) -> None:
        """The age floor (#4829, #5202): an age under the minimum the draft's careers set is
        refused, naming the careers and the youngest age that fits, so a player unpicks a
        career or a rank before growing younger. One point leaves the minimum at the general
        floor, so it refuses nothing.
        """
        if self.instance is None or age >= career_minimum_age(self.instance):
            return
        spent = age_scaled_points_spent(self.instance)
        total = sum(rank for _, rank in spent)
        held = " and ".join(f"{name} at rank {rank}" for name, rank in spent)
        points = "career point" if total == 1 else "career points"
        msg = (
            f"{held} need {total} {points}; the youngest age with {total} is "
            f"{youngest_age_for_points(total)}. Unpick a career or a rank first."
        )
        raise serializers.ValidationError(msg)

    def update(self, instance, validated_data):
        """Handle the Upbringing/family-path picks, then merge ``draft_data``.

        The wizard's stages save independently (debounced skills, slider commits,
        navigation-triggered saves) - whole-blob replacement made every PATCH a
        last-write-wins race over a snapshot of the client cache, silently
        reverting sibling stages' keys (2026-07 audit). A key set to ``null``
        still clears it; omitted keys are untouched.

        ``selected_origin_template`` and ``family_path`` (#3617) are popped and
        handled explicitly before that merge and before ``super().update()``:
        a key absent from this PATCH (``_UNSET``) is left untouched; an explicit
        ``None`` clears the Upbringing and everything downstream of it; a change
        to a different Upbringing goes through ``select_origin_template`` (which
        raises a DRF ``ValidationError``, surfacing as a 400, on the wrong
        beginning or an inactive Upbringing, and clears downstream state itself);
        the same pk is a no-op. ``family_path`` similarly goes through
        ``set_family_path`` (which raises when the Upbringing does not allow
        that path) unless it is being cleared to the empty string.

        After the save, answers that hung on another template, path or beginning go
        (``drop_unfitting_family_answers``, ``drop_unoffered_tradition``, #5773).
        """
        # The beginning carries its family route (#4395): a changed beginning takes the
        # new one's route (or none) and drops what hung on the old; an explicit
        # ``selected_origin_template_id`` in the same PATCH still wins below.
        # A draft with no route takes it on any save: staff may have set the beginning's
        # route up after it was picked. A submitted draft keeps what was submitted.
        beginning = validated_data.get("selected_beginnings", instance.selected_beginnings)
        lacks_route = instance.selected_origin_template is None and not instance.is_under_review
        if beginning != instance.selected_beginnings or lacks_route:
            instance.selected_beginnings = beginning
            assign_route(instance)

        template = validated_data.pop("selected_origin_template", _UNSET)
        if template is _UNSET:
            pass
        elif template is None:
            instance.selected_origin_template = None
            clear_family_selection(instance)
        elif template.pk != instance.selected_origin_template_id:
            select_origin_template(instance, template)
        # else: same pk selected again, no-op.

        path = validated_data.pop("family_path", _UNSET)
        if path is _UNSET:
            pass
        elif path:
            set_family_path(instance, path)
        else:
            instance.family_path = ""

        self._reconcile_vacancy_claims(instance, validated_data)

        incoming = validated_data.pop("draft_data", None)
        if incoming is not None:
            merged = {**instance.draft_data, **incoming}
            # A draft saved before #5178 may still hold the retired per-stage notes and
            # Recent History; the first save after it drops them.
            for retired in RETIRED_BACKGROUND_KEYS:
                merged.pop(retired, None)
            validated_data["draft_data"] = merged
        restyled = {
            "selected_tradition",
            "selected_combat_style",
            "selected_path",
        } & validated_data.keys()
        moved_ground = {
            "selected_area",
            "selected_beginnings",
            "selected_species",
        } & validated_data.keys()
        left_stage = instance.current_stage
        instance = super().update(instance, validated_data)
        self._record_stage_move(instance, left_stage)
        self._drop_answers_that_no_longer_fit(instance, moved_ground=bool(moved_ground))
        if restyled:
            # A style the Tradition does not teach is cleared, and another style's
            # skill drops out of the training allocation (#4921). A new Path has its own
            # skill starting at 10, so the points spent on it are trimmed to fit (#5394).
            reconcile_magic_training(instance)
        return instance

    @staticmethod
    def _drop_answers_that_no_longer_fit(instance: CharacterDraft, *, moved_ground: bool) -> None:
        """Drop what the draft's family, beginning or species no longer asks for (#5773).

        The family's rule runs on every save, so a draft that holds such answers from
        before is put right by the next one, the turn to Lineage included. A submitted
        draft takes one save, a turn of the page, and that changes nothing else.
        """
        if instance.is_under_review:
            return
        if changed := drop_unfitting_family_answers(instance):
            instance.save(update_fields=changed)
        if moved_ground:
            drop_unoffered_tradition(instance)

    @staticmethod
    def _record_stage_move(instance: CharacterDraft, left_stage: int) -> None:
        """Both ends of a stage change are stages the player has now seen (#5199).

        The stage they left has no row of its own when it is the one the draft was made on.
        """
        if instance.current_stage == left_stage:
            return
        instance.record_stage_visit(left_stage)
        instance.record_stage_visit(instance.current_stage)

    @staticmethod
    def _reconcile_vacancy_claims(instance: CharacterDraft, validated_data: dict) -> None:
        """A Vacancy supplies its own kin link; a changed family drops the Vacancy
        and the seat picked in the old one; a family set drops a land not yet filed."""
        vacancy = validated_data.get("selected_vacancy", _UNSET)
        if vacancy is not _UNSET and vacancy is not None:
            # A Vacancy supplies its own kin link; a manual claim would double it.
            validated_data["claimed_kin_slot"] = None
            validated_data["claimed_kin_pool"] = None
        family = validated_data.get("family", _UNSET)
        if family is not _UNSET and family is not None:
            # A family joined is not a house defined (#6162): the land picked for one is
            # let go, unless the house is already filed. A land sent in this same save
            # still wins, because the save writes ``validated_data`` over the draft.
            let_go_of_unfiled_land(instance)
        if family is _UNSET or family == instance.family:
            return
        if instance.selected_vacancy_id:
            validated_data.setdefault("selected_vacancy", None)
        # A seat belongs to one family (#5130): the old family's seat does not
        # follow the draft to the new one.
        validated_data.setdefault("claimed_kin_slot", None)
        validated_data.setdefault("claimed_kin_pool", None)

    def _validate_stats(self, stats) -> None:
        """Each named stat is a real stat, an integer, and inside the allowed band."""
        if not isinstance(stats, dict):
            msg = "stats must be a dictionary"
            raise serializers.ValidationError(msg)
        for stat_name, stat_value in stats.items():
            if stat_name not in REQUIRED_STATS:
                msg = f"'{stat_name}' is not a valid stat name"
                raise serializers.ValidationError(msg)
            if not isinstance(stat_value, int):
                msg = f"{stat_name} must be an integer, got {type(stat_value).__name__}"
                raise serializers.ValidationError(msg)
            if error := stat_value_error(stat_name, stat_value):
                raise serializers.ValidationError(error)

    def validate_draft_data(self, value):
        """Validate draft_data fields, including stat allocations and goals.

        The keys only the server writes are dropped first (#5034); ``update`` merges what
        is left, so the draft keeps its own.
        """
        if not isinstance(value, dict):
            msg = "draft_data must be a dictionary"
            raise serializers.ValidationError(msg)
        value = {key: held for key, held in value.items() if key not in SERVER_OWNED_DRAFT_KEYS}

        stats = value.get("stats")
        if stats is not None:
            self._validate_stats(stats)

        self._validate_tarot_card_name(value)
        self._validate_origin_choices(value)
        self._validate_beats(value)
        self._validate_background(value)
        self._validate_parent_fates(value)
        self._validate_origin_anchors(value)
        self._validate_origin_figures(value)
        self._validate_new_family_name(value)
        self._validate_family_facet_picks(value)
        self._validate_family_patron_being_id(value)
        self._validate_technique_personalizations(value)
        self._validate_gift_resonance_weights(value)
        self._validate_glimpse(value)

        goals = value.get("goals")
        if goals is not None:
            value["goals"] = self._validate_goals(goals)

        quirks = value.get(DRAFT_QUIRKS_KEY)
        if quirks is not None:
            value[DRAFT_QUIRKS_KEY] = self._validate_quirks(quirks)

        self._validate_final_touches_answers(value)
        return value

    @staticmethod
    def _validate_glimpse(data: dict) -> None:
        """The Glimpse's memory state and its answers, one for each part (#5292).

        An answer carries a card, so a second answer in one part would hand the draft
        two. Answers the memory state does not ask are kept and not counted, so they
        are checked the same way: the rule is about the list, whatever is asked of it.
        """
        memory = data.get(GLIMPSE_MEMORY_KEY)
        if memory is not None and memory not in GlimpseMemory.values:
            raise serializers.ValidationError({GLIMPSE_MEMORY_KEY: "Unknown memory state."})
        tag_ids = data.get(GLIMPSE_TAG_IDS_KEY)
        if not tag_ids:
            return
        if not isinstance(tag_ids, list) or not all(
            isinstance(tag_id, int) and not isinstance(tag_id, bool) for tag_id in tag_ids
        ):
            raise serializers.ValidationError(
                {GLIMPSE_TAG_IDS_KEY: "The Glimpse's answers are a list of ids."}
            )
        answered: set[str] = set()
        for tag in GlimpseTag.objects.filter(pk__in=tag_ids):
            if tag.axis in answered and not GLIMPSE_AXIS_CONFIG[GlimpseTagAxis(tag.axis)].multi:
                raise serializers.ValidationError(
                    {GLIMPSE_TAG_IDS_KEY: f"{tag.get_axis_display()} takes one answer."}
                )
            answered.add(tag.axis)

    @staticmethod
    def _personalization_key_is_valid(key: object) -> bool:
        """Only a plain base-10 integer string (#4099 fix round 1).

        ``isdigit()`` also accepts non-decimal digit characters (e.g. the
        superscript "²"), which ``int()`` then rejects — ``isdecimal()`` (plain
        base-10 digits only) plus an actual ``int()`` parse is the real check.
        The parser side (``parse_personalization_picks``) must agree with this
        one, or a key this method lets through could still crash there.
        """
        if not isinstance(key, str) or not key.isdecimal():
            return False
        try:
            int(key)
        except ValueError:
            return False
        return True

    @staticmethod
    def _personalization_entry_is_well_shaped(entry: object, allowed: set[str]) -> bool:
        """``entry`` is a dict of only the allowed keys, with plain (non-bool) int ids."""
        if not isinstance(entry, dict) or set(entry) - allowed:
            return False
        for id_field in ("perk_id", "early_form_id", "price_id"):
            value = entry.get(id_field)
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
                return False
        return True

    @staticmethod
    def _validate_gift_resonance_weights(data: dict) -> None:
        """``gift_resonance_weights`` (#5123): the stage's own check, minus the full spread.

        Saving a spread that is still being worked through is fine; a resonance picked
        twice, one that does not exist, a pick under one point, more points than the
        creation points, a second Primal pick or a second pick that is not Celestial or
        Abyssal are refused here with the stage's own wording. The stage check still asks
        for the whole spread and for the Primal feeling before the Gift stage reads
        complete (a draft may hold its second pick first).
        """
        raw = data.get(GIFT_RESONANCE_WEIGHTS_KEY)
        if not raw:
            return
        error = resonance_weights_error(
            raw, parse_resonance_weights(raw), require_full_spread=False
        )
        if error:
            raise serializers.ValidationError({GIFT_RESONANCE_WEIGHTS_KEY: error})

    def _validate_technique_personalizations(self, data: dict) -> None:
        """Shape + hygiene for ``technique_personalizations`` (#4099); cleans text in place."""
        raw = data.get(TECHNIQUE_PERSONALIZATIONS_KEY)
        if raw is None:
            return
        msg = "technique_personalizations must map a technique id to its picks"
        if not isinstance(raw, dict):
            raise serializers.ValidationError({TECHNIQUE_PERSONALIZATIONS_KEY: msg})
        allowed = {
            "custom_name",
            "custom_description",
            "perk_id",
            "early_form_id",
            "price_id",
        }
        for key, entry in raw.items():
            self._validate_technique_personalization_entry(key, entry, allowed, msg)

    def _validate_technique_personalization_entry(
        self, key: object, entry: object, allowed: set[str], msg: str
    ) -> None:
        """Validate one technique's picks and clean its custom text."""
        from world.magic.exceptions import InvalidPersonalText  # noqa: PLC0415
        from world.magic.services.technique_personalization import (  # noqa: PLC0415
            clean_custom_technique_description,
            clean_custom_technique_name,
        )

        if not self._personalization_key_is_valid(
            key
        ) or not self._personalization_entry_is_well_shaped(entry, allowed):
            raise serializers.ValidationError({TECHNIQUE_PERSONALIZATIONS_KEY: msg})
        for text_field in ("custom_name", "custom_description"):
            value = entry.get(text_field)
            if value is None:
                entry[text_field] = ""
            elif not isinstance(value, str):
                raise serializers.ValidationError({TECHNIQUE_PERSONALIZATIONS_KEY: msg})
        try:
            entry["custom_name"] = clean_custom_technique_name(entry["custom_name"])
            entry["custom_description"] = clean_custom_technique_description(
                entry["custom_description"]
            )
        except InvalidPersonalText as exc:
            raise serializers.ValidationError(
                {TECHNIQUE_PERSONALIZATIONS_KEY: exc.user_message}
            ) from exc

    def _validate_final_touches_answers(self, data: dict) -> None:
        """The Final Touches keys (#3621): the enemy pick, the Introductions and the
        answers the held cards ask for."""
        if data.get("enemy") is not None:
            self._validate_enemy_pick(data["enemy"])
        if data.get("introductions") is not None:
            self._validate_introductions(data["introductions"])
        self._validate_card_answers(data)

    def _validate_card_answers(self, data: dict) -> None:
        """The answers the held cards ask for at Final Touches (#4396, #4846, #4852, #4856): a
        face behind the door or beside it, the crime, the stories, the picks, the ties. Each
        key is checked when present and null clears it; none is gated on the card being held,
        finalize writes an answer only while a held card still asks."""
        checks = (
            (OFFICIALLY_DEAD_KEY, lambda v: self._validate_face(v, OFFICIALLY_DEAD_KEY)),
            (ALTER_EGO_KEY, lambda v: self._validate_face(v, ALTER_EGO_KEY)),
            (TIES_KEY, self._validate_ties),
            (CRIME_KEY, self._validate_crime),
            (PRESTIGE_STORIES_KEY, self._validate_prestige_stories),
            (ORGANIZATIONS_KEY, self._validate_organizations),
        )
        for key, check in checks:
            if data.get(key) is not None:
                check(data[key])

    @staticmethod
    def _card_keyed(answers: object, key: str) -> dict:
        """A grants answer is an object keyed by the card's id (#4852); the keys are checked
        as ids, not as held cards: an unpicked card keeps its answer for its return."""
        if not isinstance(answers, dict):
            raise serializers.ValidationError({key: "Must be an object keyed by card id."})
        for card_id in answers:
            if not str(card_id).isdigit():
                raise serializers.ValidationError({key: "Keys must be card ids."})
        return answers

    def _validate_prestige_stories(self, stories: object) -> None:
        """What people say happened, one text per prestige card (#4852)."""
        for text in self._card_keyed(stories, PRESTIGE_STORIES_KEY).values():
            if not isinstance(text, str):
                raise serializers.ValidationError({PRESTIGE_STORIES_KEY: "Each story is text."})
            if len(text) > PRESTIGE_STORY_MAX_LENGTH:
                msg = f"A story can be at most {PRESTIGE_STORY_MAX_LENGTH} characters."
                raise serializers.ValidationError({PRESTIGE_STORIES_KEY: msg})

    def _validate_organizations(self, picks: object) -> None:
        """The organization a card seats the character in: one of the draft's choices, or
        null to take none (#4852)."""
        from world.character_creation.offers import organization_choices  # noqa: PLC0415

        picks = self._card_keyed(picks, ORGANIZATIONS_KEY)
        wanted = [org_id for org_id in picks.values() if org_id is not None]
        if not wanted:
            return
        allowed = {org.pk for org in organization_choices(self.instance)}
        for org_id in wanted:
            if not isinstance(org_id, int) or org_id not in allowed:
                msg = "Pick an organization from the list."
                raise serializers.ValidationError({ORGANIZATIONS_KEY: msg})

    @staticmethod
    def _validate_crime(crime: object) -> None:
        """Jailbird's crime (#4846): a crime kind from the justice list and an optional line.

        Not gated on the card being held: the leaf shows the prompt only while a held card
        asks it, and finalize writes the answer only then, so a player who unpicks Jailbird
        and picks it back keeps what they wrote.
        """
        from world.justice.models import CrimeKind  # noqa: PLC0415

        if not isinstance(crime, dict):
            raise serializers.ValidationError({CRIME_KEY: "Must be an object."})
        if set(crime) - {CRIME_KIND_ID, CRIME_LINE}:
            raise serializers.ValidationError({CRIME_KEY: "Unknown field."})
        kind_id = crime.get(CRIME_KIND_ID)
        if not isinstance(kind_id, int) or not CrimeKind.objects.filter(pk=kind_id).exists():
            raise serializers.ValidationError({CRIME_KEY: "Pick a crime from the list."})
        line = crime.get(CRIME_LINE, "")
        if not isinstance(line, str):
            raise serializers.ValidationError({CRIME_KEY: "The line must be text."})
        if len(line) > CRIME_LINE_MAX_LENGTH:
            msg = f"The line can be at most {CRIME_LINE_MAX_LENGTH} characters."
            raise serializers.ValidationError({CRIME_KEY: msg})

    @staticmethod
    def _validate_enemy_pick(enemy: object) -> None:
        from world.character_sheets.types import (  # noqa: PLC0415
            EnemyDegree,
            EnemyKind,
            EnemyPowerTier,
        )

        if not isinstance(enemy, dict):
            raise serializers.ValidationError(
                {"enemy": "Your enemy was not understood. Pick them again."}
            )
        if enemy.get("kind") not in EnemyKind.values:
            raise serializers.ValidationError(
                {"enemy": "Say whether your enemy is a person or a group."}
            )
        # Empty while it is unanswered: the stage saves as a whole, and a refusal here kept
        # everything else on it from being saved. ``resolve_enemy`` counts it as nobody.
        degree = enemy.get("degree", "")
        if degree and degree not in EnemyDegree.values:
            raise serializers.ValidationError({"enemy": "Pick how serious the quarrel is."})
        org_id = enemy.get("organization_id")
        if org_id is not None and not isinstance(org_id, int):
            raise serializers.ValidationError({"enemy": "Pick the group from the list."})
        tier = enemy.get("power_tier", "")
        if tier and tier not in EnemyPowerTier.values:
            raise serializers.ValidationError({"enemy": "Pick how powerful your enemy is."})
        for key in ("name", "why", "public_line"):
            if not isinstance(enemy.get(key, ""), str):
                raise serializers.ValidationError({"enemy": "Write your enemy's details as text."})
        reason_id = enemy.get("reason_id")
        if reason_id is not None and not isinstance(reason_id, int):
            raise serializers.ValidationError({"enemy": "Pick the reason from the list."})

    @staticmethod
    def _validate_introductions(intros: object) -> None:
        from world.character_creation.constants import (  # noqa: PLC0415
            INTRODUCTION_APPLICATION,
            INTRODUCTION_FIRST_JOURNAL,
            INTRODUCTION_WHISPERS,
        )

        if not isinstance(intros, dict):
            raise serializers.ValidationError({"introductions": "Must be an object."})
        for key in (INTRODUCTION_FIRST_JOURNAL, INTRODUCTION_APPLICATION):
            answers = intros.get(key, [])
            if not isinstance(answers, list) or not all(isinstance(a, str) for a in answers):
                msg = f"{key} must be a list of text answers."
                raise serializers.ValidationError({"introductions": msg})
        if not isinstance(intros.get(INTRODUCTION_WHISPERS, ""), str):
            raise serializers.ValidationError({"introductions": "whispers must be text."})

    @staticmethod
    def _validate_face(face: object, key: str) -> None:
        """A face (#4396, #4856): a face name and the guise texts, every one text. The same
        shape under ``officially_dead`` (the door) and ``alter_ego`` (the hidden face); neither
        is gated on the card being held, finalize writes a face only while a held card asks."""
        from world.character_creation.constants import (  # noqa: PLC0415
            OFFICIALLY_DEAD_FACE_NAME,
            OFFICIALLY_DEAD_TEXT_FIELDS,
        )

        if not isinstance(face, dict):
            raise serializers.ValidationError({key: "Must be an object."})
        allowed = {OFFICIALLY_DEAD_FACE_NAME, *OFFICIALLY_DEAD_TEXT_FIELDS}
        if set(face) - allowed:
            raise serializers.ValidationError({key: "Unknown field."})
        if not all(isinstance(value, str) for value in face.values()):
            raise serializers.ValidationError({key: "Every field must be text."})
        if len(face.get(OFFICIALLY_DEAD_FACE_NAME, "").strip()) > 255:  # noqa: PLR2004 - Persona.name
            raise serializers.ValidationError({key: "The face's name is too long."})

    def _validate_ties(self, ties: object) -> None:
        """A card's organization tie (#4856): an organization id and a ``TieKind``, or null to
        take none. The shape only: like every other card answer this is not gated on the card
        being held or the organization still offered (review on #4863: the leaf sends the whole
        map back on every save, and a stale entry must not refuse the stage), and
        ``_write_card_ties`` writes a tie only while it matches a live ask's choices."""
        ties = self._card_keyed(ties, TIES_KEY)
        for tie in ties.values():
            if tie is None:
                continue
            if not isinstance(tie, dict) or set(tie) - {TIE_ORGANIZATION_ID, TIE_KIND}:
                msg = "A tie names an organization and a kind."
                raise serializers.ValidationError({TIES_KEY: msg})
            if tie.get(TIE_KIND) not in TieKind.values:
                raise serializers.ValidationError({TIES_KEY: "Pick what the tie is."})
            if not isinstance(tie.get(TIE_ORGANIZATION_ID), int):
                raise serializers.ValidationError({TIES_KEY: "Pick an organization from the list."})

    def _validate_origin_choices(self, data: dict) -> None:
        """``origin_choices`` maps a str slot id to a picked choice id, or null (#3617)."""
        origin_choices = data.get("origin_choices")
        if origin_choices is None:
            return
        if not isinstance(origin_choices, dict):
            msg = "origin_choices must be a dictionary"
            raise serializers.ValidationError({"origin_choices": msg})
        for slot_id, choice_id in origin_choices.items():
            if not isinstance(slot_id, str):
                msg = "origin_choices keys must be strings"
                raise serializers.ValidationError({"origin_choices": msg})
            if choice_id is not None and not isinstance(choice_id, int):
                msg = "origin_choices values must be an integer choice id or null"
                raise serializers.ValidationError({"origin_choices": msg})

    def _validate_beats(self, data: dict) -> None:
        """``beats`` maps a str beat id to ``{taken, unknown, line}`` (#4124).

        The whole map is replaced on each PATCH (the draft merge is per top-level
        key), so the client sends every taken beat. A line is one short sentence.
        """
        beats = data.get("beats")
        if beats is None:
            return
        if not isinstance(beats, dict):
            msg = "beats must be a dictionary"
            raise serializers.ValidationError({"beats": msg})
        for beat_id, state in beats.items():
            self._validate_beat_state(beat_id, state)

    def _validate_beat_state(self, beat_id: str, state: object) -> None:
        """Validate one beat and its marks."""
        if not isinstance(beat_id, str) or not beat_id.isdecimal():
            msg = "beats keys must be beat ids as strings"
            raise serializers.ValidationError({"beats": msg})
        if not isinstance(state, dict):
            msg = "each beat is a dictionary"
            raise serializers.ValidationError({"beats": msg})
        for flag in ("taken", "unknown"):
            if flag in state and not isinstance(state[flag], bool):
                msg = f"beats.{flag} must be true or false"
                raise serializers.ValidationError({"beats": msg})
        line = state.get("line", "")
        if not isinstance(line, str) or len(line) > BEAT_LINE_MAX_LENGTH:
            msg = f"a beat's line is text of at most {BEAT_LINE_MAX_LENGTH} characters"
            raise serializers.ValidationError({"beats": msg})
        self._validate_beat_marks(state)

    @staticmethod
    def _validate_beat_marks(state: dict) -> None:
        """The life page's marks on a beat (#4872): ``secret_offer_ids`` a list of offer
        ids, ``cover_offer_id`` an offer id or null, ``figures`` a map of offer id to a
        name. Shape only, like the rest of the map: the leaf sends the whole map on
        every save, and finalize ignores a mark on an offer no longer picked."""
        ids = state.get(BEAT_SECRET_OFFER_IDS, [])
        if not isinstance(ids, list) or not all(
            isinstance(x, int) and not isinstance(x, bool) for x in ids
        ):
            msg = f"beats.{BEAT_SECRET_OFFER_IDS} is a list of offer ids"
            raise serializers.ValidationError({"beats": msg})
        cover = state.get(BEAT_COVER_OFFER_ID)
        if cover is not None and (not isinstance(cover, int) or isinstance(cover, bool)):
            msg = f"beats.{BEAT_COVER_OFFER_ID} is an offer id or null"
            raise serializers.ValidationError({"beats": msg})
        figures = state.get(BEAT_FIGURES, {})
        if not isinstance(figures, dict):
            msg = f"beats.{BEAT_FIGURES} maps offer ids to names"
            raise serializers.ValidationError({"beats": msg})
        for key, name in figures.items():
            if not (isinstance(key, str) and key.isdecimal()):
                msg = f"beats.{BEAT_FIGURES} keys are offer ids as strings"
                raise serializers.ValidationError({"beats": msg})
            if not isinstance(name, str) or len(name) > FIGURE_NAME_MAX_LENGTH:
                msg = f"a figure's name is text of at most {FIGURE_NAME_MAX_LENGTH} characters"
                raise serializers.ValidationError({"beats": msg})

    @staticmethod
    def _validate_background(data: dict) -> None:
        """``background`` is the one free text of the character's Background (#5178): a
        string of at most ``BACKGROUND_MAX_LENGTH`` characters, written at finalize as
        ``Profile.background``. The per-stage notes and Recent History it replaced are
        refused by name, so a client that still sends them is told."""
        for retired in RETIRED_BACKGROUND_KEYS:
            if retired in data:
                msg = f"{retired} is retired; the Background is draft_data.{BACKGROUND_KEY}"
                raise serializers.ValidationError({retired: msg})
        if BACKGROUND_KEY not in data:
            return
        text = data[BACKGROUND_KEY]
        if text is None:
            data[BACKGROUND_KEY] = ""
            return
        if not isinstance(text, str) or len(text) > BACKGROUND_MAX_LENGTH:
            msg = f"background is text of at most {BACKGROUND_MAX_LENGTH} characters"
            raise serializers.ValidationError({BACKGROUND_KEY: msg})

    @staticmethod
    def _validate_parent_fates(data: dict) -> None:
        """The named parents' fates (#4870): blank, alive, dead or missing, each."""
        from world.character_creation.constants import (  # noqa: PLC0415
            LINE_PARENT_FATE_KEY,
            OTHER_PARENT_FATE_KEY,
            ParentFate,
        )

        for key in (LINE_PARENT_FATE_KEY, OTHER_PARENT_FATE_KEY):
            fate = data.get(key)
            if fate is None or fate == "":
                continue
            if fate not in ParentFate.values:
                raise serializers.ValidationError({key: "A parent is alive, dead or missing."})

    def _validate_origin_anchors(self, data: dict) -> None:
        """``origin_anchors`` maps a str slot id to an organization id, or null (#3660)."""
        anchors = data.get("origin_anchors")
        if anchors is None:
            return
        if not isinstance(anchors, dict):
            raise serializers.ValidationError(
                {"origin_anchors": "origin_anchors must be a dictionary"}
            )
        for slot_id, org_id in anchors.items():
            if not isinstance(slot_id, str):
                raise serializers.ValidationError(
                    {"origin_anchors": "origin_anchors keys must be strings"}
                )
            if org_id is not None and not isinstance(org_id, int):
                raise serializers.ValidationError(
                    {
                        "origin_anchors": (
                            "origin_anchors values must be an integer organization id or null"
                        )
                    }
                )

    def _validate_origin_figures(self, data: dict) -> None:
        """``origin_figures`` maps a str slot id to a person's name, at most 120 chars (#3660)."""
        figures = data.get("origin_figures")
        if figures is None:
            return
        if not isinstance(figures, dict):
            raise serializers.ValidationError(
                {"origin_figures": "origin_figures must be a dictionary"}
            )
        max_length = CharacterOriginSlot._meta.get_field("figure_name").max_length  # noqa: SLF001
        for slot_id, name in figures.items():
            if not isinstance(slot_id, str) or not isinstance(name, str):
                raise serializers.ValidationError(
                    {"origin_figures": "origin_figures must map strings to strings"}
                )
            if len(name) > max_length:
                raise serializers.ValidationError(
                    {"origin_figures": f"A person's name is at most {max_length} characters"}
                )

    def _validate_new_family_name(self, data: dict) -> None:
        """``new_family_name`` must fit ``Family.name``'s column width (#3617)."""
        new_family_name = data.get("new_family_name")
        if new_family_name is None:
            return
        if not isinstance(new_family_name, str):
            msg = "new_family_name must be a string"
            raise serializers.ValidationError({"new_family_name": msg})
        max_length = Family._meta.get_field("name").max_length  # noqa: SLF001
        if len(new_family_name) > max_length:
            msg = f"new_family_name must be at most {max_length} characters"
            raise serializers.ValidationError({"new_family_name": msg})

    def _validate_family_facet_picks(self, data: dict) -> None:
        """``family_facet_picks`` maps an int-castable definition id to a list of
        int-castable option ids (#3648 review): a shape ``validators.py``'s
        ``_get_aspect_pick_errors`` can read without raising on a malformed PATCH.
        """
        picks = data.get("family_facet_picks")
        if picks is None:
            return
        msg = "family_facet_picks must map a definition id to a list of option ids"
        if not isinstance(picks, dict):
            raise serializers.ValidationError({"family_facet_picks": msg})
        for key, values in picks.items():
            if not isinstance(values, list):
                raise serializers.ValidationError({"family_facet_picks": msg})
            try:
                int(key)
                for value in values:
                    int(value)
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError({"family_facet_picks": msg}) from exc

    def _validate_family_patron_being_id(self, data: dict) -> None:
        """``family_patron_being_id`` is a god's id or null (#5110): the answer to the
        Family Template's patron question. Whether that god is one of the choices is
        ``validators.py``'s to say, as it is for the other family picks."""
        if FAMILY_PATRON_BEING_ID not in data or data[FAMILY_PATRON_BEING_ID] is None:
            return
        value = data[FAMILY_PATRON_BEING_ID]
        if isinstance(value, bool) or not isinstance(value, int):
            raise serializers.ValidationError({FAMILY_PATRON_BEING_ID: "Choose a patron."})

    def _validate_tarot_card_name(self, data: dict) -> None:
        """Validate that tarot_card_name refers to an existing TarotCard."""
        tarot_card_name = data.get("tarot_card_name")
        if tarot_card_name is not None:
            from world.tarot.models import TarotCard  # noqa: PLC0415

            if not TarotCard.objects.filter(name=tarot_card_name).exists():
                raise serializers.ValidationError(
                    {"tarot_card_name": f"Unknown tarot card: {tarot_card_name}"}
                )

    @staticmethod
    def _validate_goal(goal: object) -> dict:
        """One goal row, in the ``{title, description, points}`` shape
        ``finalize_character`` reads back (#5381). A draft's goals are one list, numbered
        in the order they are listed."""
        if not isinstance(goal, dict):
            msg = "Each goal must be a dictionary"
            raise serializers.ValidationError(msg)

        title = goal.get("title")
        if not isinstance(title, str) or not title.strip():
            msg = "Each goal must have a title"
            raise serializers.ValidationError(msg)
        title = title.strip()
        if len(title) > GOAL_TITLE_MAX_LENGTH:
            msg = f"A goal's title must be {GOAL_TITLE_MAX_LENGTH} characters or fewer"
            raise serializers.ValidationError(msg)

        description = goal.get("description") or ""
        if not isinstance(description, str):
            msg = "A goal's description must be text"
            raise serializers.ValidationError(msg)

        points = goal.get("points")
        # ``bool`` is an ``int`` to Python; a goal's points are a number.
        if not isinstance(points, int) or isinstance(points, bool):
            msg = "Goal points must be a whole number"
            raise serializers.ValidationError(msg)

        return {
            "title": title,
            "description": description.strip(),
            "points": points,
            **_clean_entry_visibility(goal),
        }

    @staticmethod
    def _validate_quirks(quirks: object) -> list[dict]:
        """The draft's likes and struggles (#5381), each stored as
        ``{kind, name, description, visibility, is_shareable, public_reach,
        secret_level}``, the shape ``finalize_character`` reads back. The name, the kind
        and the visibility pass the checks play runs (``world.quirks.services``,
        ``clean_visibility_choice``). A draft may hold any number.
        """
        from world.quirks.services import clean_quirk_kind, clean_quirk_name  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        if not isinstance(quirks, list):
            msg = "quirks must be a list"
            raise serializers.ValidationError(msg)
        cleaned: list[dict] = []
        for quirk in quirks:
            if not isinstance(quirk, dict):
                msg = "Each quirk must be a dictionary"
                raise serializers.ValidationError(msg)
            description = quirk.get("description") or ""
            if not isinstance(description, str):
                msg = "A quirk's description must be text"
                raise serializers.ValidationError(msg)
            try:
                kind = clean_quirk_kind(quirk.get("kind"))
                name = clean_quirk_name(quirk.get("name"))
            except QuirkError as exc:
                raise serializers.ValidationError(exc.user_message) from exc
            cleaned.append(
                {
                    "kind": kind,
                    "name": name,
                    "description": description.strip(),
                    **_clean_entry_visibility(quirk),
                }
            )
        return cleaned

    def _validate_goals(self, goals: list) -> list:
        """
        Validate goals data.

        Every goal a draft holds becomes an active goal at approval, so the points
        pass the one check play uses (``world.goals.services.validate_goal_points``,
        #5381): each goal holds at least 1 point and at most the limit for one goal,
        and together they hold at most the total. Both numbers come from the cards
        the draft already holds (``draft_goal_point_rules``).

        Args:
            goals: List of goal dicts with title, description, points

        Returns:
            The validated goals list, JSON-serializable

        Raises:
            serializers.ValidationError: If validation fails
        """
        from world.character_creation.validators import draft_goal_point_rules  # noqa: PLC0415
        from world.goals.services import (  # noqa: PLC0415
            goal_point_limit_for,
            total_goal_points_for,
            validate_goal_points,
        )
        from world.goals.types import GoalError, GoalPointRules  # noqa: PLC0415

        if not isinstance(goals, list):
            msg = "goals must be a list"
            raise serializers.ValidationError(msg)

        cleaned = [self._validate_goal(g) for g in goals]
        if not cleaned:
            return cleaned

        if self.instance is not None:
            rules = draft_goal_point_rules(self.instance)
        else:
            # A draft being created holds no card yet, so no lever moves either number.
            rules = GoalPointRules(total=total_goal_points_for(0), limit=goal_point_limit_for(0))
        try:
            validate_goal_points(
                [goal["points"] for goal in cleaned], total=rules.total, limit=rules.limit
            )
        except GoalError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        return cleaned

    def _check_height(self, attrs: dict[str, Any]) -> None:
        """Refuse sent inches outside the band's range for the draft's gender."""
        draft = self.instance
        band = attrs.get("height_band") or (draft.current_height_band() if draft else None)
        inches = attrs.get("height_inches")
        if inches is None or band is None:
            return
        gender = attrs.get("selected_gender", draft.selected_gender if draft else None)
        shortest, tallest = band.inches_for(gender)
        if not shortest <= inches <= tallest:
            raise serializers.ValidationError(
                {
                    "height_inches": (
                        f"Must be between {shortest} and {tallest} for {band.display_name}."
                    )
                }
            )

    def validate(self, attrs):
        """Cross-field validation."""
        picked_band = attrs.get("height_band")
        if picked_band is not None:
            offered = (
                self.instance.offered_height_bands()
                if self.instance
                else HeightBand.objects.filter(is_cg_selectable=True)
            )
            if not offered.filter(pk=picked_band.pk).exists():
                raise serializers.ValidationError(
                    {"height_band_id": f"{picked_band.display_name} is not open to you."}
                )
        self._check_height(attrs)

        # Birthday pair must name a real Gregorian date (#2756).
        month = attrs.get("birthday_month", self.instance.birthday_month if self.instance else None)
        day = attrs.get("birthday_day", self.instance.birthday_day if self.instance else None)
        if month is not None and day is not None:
            max_day = DAYS_IN_MONTH[month - 1]
            if day > max_day:
                msg = f"Month {month} has at most {max_day} days."
                raise serializers.ValidationError({"birthday_day": msg})

        self._refuse_held_picks(attrs)
        return attrs


class CharacterDraftCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating a new draft."""

    class Meta:
        model = CharacterDraft
        fields = ["id"]
        read_only_fields = ["id"]

    def create(self, validated_data):  # noqa: ARG002
        """Create a new draft for the current user."""
        request = self.context.get("request")
        return CharacterDraft.objects.create(account=request.user)


class DraftApplicationCommentSerializer(serializers.ModelSerializer):
    """Serializer for comments on draft applications."""

    author_name = serializers.SerializerMethodField()

    class Meta:
        model = DraftApplicationComment
        fields = ["id", "author", "author_name", "text", "comment_type", "created_at"]
        read_only_fields = ["id", "author", "author_name", "comment_type", "created_at"]

    def get_author_name(self, obj: DraftApplicationComment) -> str | None:
        if obj.author:
            return obj.author.username
        return None


class DraftApplicationSerializer(serializers.ModelSerializer):
    """Serializer for draft applications (list view)."""

    draft_name = serializers.SerializerMethodField()
    player_name = serializers.SerializerMethodField()
    reviewer_name = serializers.SerializerMethodField()

    class Meta:
        model = DraftApplication
        fields = [
            "id",
            "draft",
            "draft_name",
            "player_name",
            "status",
            "submitted_at",
            "reviewer",
            "reviewer_name",
            "reviewed_at",
            "submission_notes",
            "expires_at",
        ]
        read_only_fields = fields

    def get_draft_name(self, obj: DraftApplication) -> str:
        if obj.draft:
            return obj.draft.draft_data.get("first_name", "Unnamed")
        return obj.character_name or "Unknown"

    def get_player_name(self, obj: DraftApplication) -> str:
        if obj.draft:
            return obj.draft.account.username
        return obj.player_account.username if obj.player_account else "Unknown"

    def get_reviewer_name(self, obj: DraftApplication) -> str | None:
        if obj.reviewer:
            return obj.reviewer.username
        return None


class DraftApplicationDetailSerializer(DraftApplicationSerializer):
    """Serializer for draft application detail view with comments and draft summary."""

    comments = DraftApplicationCommentSerializer(
        source="cached_comments", many=True, read_only=True
    )
    draft_summary = serializers.SerializerMethodField()

    class Meta(DraftApplicationSerializer.Meta):
        fields = [*DraftApplicationSerializer.Meta.fields, "comments", "draft_summary"]

    def get_draft_summary(self, obj: DraftApplication) -> dict:
        draft = obj.draft
        if draft is None:
            return {
                "id": None,
                "first_name": obj.character_name or "Unknown",
                "description": "",
                "background": "",
                "concept": "",
                "quote": "",
                "species": None,
                "area": None,
                "beginnings": None,
                "family": None,
                "gender": None,
                "age": None,
                "stage_completion": {},
                "path": None,
                "tradition": None,
                "gift": None,
                "techniques": [],
                "stats": {},
                "skills": [],
                "cards": [],
            }
        return {
            "id": draft.id,
            "first_name": draft.draft_data.get("first_name", ""),
            "description": draft.draft_data.get("description", ""),
            "background": draft.draft_data.get("background", ""),
            "concept": draft.draft_data.get("concept", ""),
            "quote": draft.draft_data.get("quote", ""),
            "species": (
                layered_display_name(draft.selected_species, draft.layered_base_species)
                if draft.selected_species
                else None
            ),
            "area": draft.selected_area.name if draft.selected_area else None,
            "beginnings": draft.selected_beginnings.name if draft.selected_beginnings else None,
            "family": draft.family.name if draft.family else draft.defined_family_name() or None,
            "gender": draft.selected_gender.display_name if draft.selected_gender else None,
            "age": draft.age,
            "stage_completion": draft.get_stage_completion(),
            **self._sheet_summary(draft),
        }

    def _sheet_summary(self, draft: CharacterDraft) -> dict:
        """Path, magic, stats, skills and cards, read off the character the draft builds.

        The same payload as the player's Review stage (``build_waiting_sheet``), so the
        reviewer judges what the player checked (#5746).
        """
        from world.character_creation.sheet_preview import build_waiting_sheet  # noqa: PLC0415

        sheet = build_waiting_sheet(draft)
        magic = sheet["magic"]
        gift = magic["gifts"][0] if magic and magic["gifts"] else None
        skills = []
        for entry in sheet["skills"]:
            name = entry["skill"]["name"]
            if entry["value"] > 0:
                skills.append({"name": name, "value": entry["value"]})
            skills.extend(
                {"name": f"{name}: {spec['name']}", "value": spec["value"]}
                for spec in entry["specializations"]
            )
        return {
            "path": draft.selected_path.name if draft.selected_path else None,
            "tradition": draft.selected_tradition.name if draft.selected_tradition else None,
            "gift": gift["name"] if gift else None,
            "techniques": [t["name"] for t in gift["techniques"]] if gift else [],
            "stats": sheet["stats"],
            "skills": skills,
            "cards": [{"name": c["name"], "rank": c["rank"]} for c in sheet["distinctions"]],
        }


class CGExplanationsSerializer:
    """Serializes all CG explanatory text as a flat dict: {key: text, ...}."""

    @staticmethod
    def to_dict() -> dict[str, str]:
        explanations = {obj.key: obj.text for obj in CGExplanation.objects.all()}
        for key in PERSONALIZATION_COPY_KEYS:
            if key not in explanations or not explanations[key].strip():
                explanations[key] = PERSONALIZATION_COPY_DEFAULTS.get(key, "")
        return explanations


# ---------------------------------------------------------------------------
# House creator (#1884 Phase D) — claimable titles + claim status for CG
# ---------------------------------------------------------------------------


class HouseCharterOptionSerializer(serializers.ModelSerializer):
    """One authored answer in an aspect catalog (#2079).

    ``codex_entry_id`` (#2868) lets the CG option card link the option's lore
    write-up — Inferna's House Quiddities each have one. ``being_id``/``being_name``
    say what the option IS when it is a god or a totem (#4205), and
    ``target_entry_id`` is the one entry the card opens: the option's own, else
    the being's page.
    """

    codex_entry_id = serializers.IntegerField(read_only=True, allow_null=True)
    being_id = serializers.IntegerField(read_only=True, allow_null=True)
    being_name = serializers.CharField(source="being.name", read_only=True, default="")
    target_entry_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = HouseCharterOption
        fields = [
            "id",
            "name",
            "description",
            "codex_entry_id",
            "being_id",
            "being_name",
            "target_entry_id",
        ]


class HouseCharterQuestionSerializer(serializers.ModelSerializer):
    """A required catalog choice on a template, with its active options (#2079)."""

    options = serializers.SerializerMethodField()

    class Meta:
        model = HouseCharterQuestion
        fields = ["id", "name", "prompt", "min_picks", "max_picks", "sets_patron", "options"]

    @extend_schema_field(HouseCharterOptionSerializer(many=True))
    def get_options(self, obj):
        # The patron question offers gods, not authored options (#5110): the same
        # card shape, with ``id`` the god's, sent back as ``patron_being_id``.
        if obj.sets_patron:
            from world.societies.houses.creator import (  # noqa: PLC0415
                PATRON_ROWS_BY_TRADITION,
                patron_choice_rows,
            )

            # A list response resolves every patron question's gods once and hands
            # them down in context; a lone serializer with no such context asks.
            by_tradition = self.context.get(PATRON_ROWS_BY_TRADITION)
            if by_tradition is not None:
                return by_tradition.get(obj.patron_tradition_id, [])
            return patron_choice_rows(obj)
        active = [option for option in obj.options.all() if option.is_active]
        return HouseCharterOptionSerializer(active, many=True).data


class HouseFeatureSerializer(serializers.ModelSerializer):
    """A cultural fact houses of a template carry (#2079)."""

    class Meta:
        model = HouseFeature
        fields = ["id", "name", "slug", "description"]


class HoldingKindOptionSerializer(serializers.ModelSerializer):
    """A holding kind a template plants on the seat domain at finalization
    (#3983 Plan B) — lets the definer Lands leaf show what a rung produces."""

    class Meta:
        model = HoldingKind
        fields = ["id", "name"]


class SuccessionLawOptionSerializer(serializers.Serializer):
    """Mirrors ``almanach_reads``'s ``default_succession_law`` payload shape."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    codex_entry_id = serializers.IntegerField(allow_null=True)


class HouseTemplateOptionSerializer(serializers.ModelSerializer):
    """A realm template a CG house claim may build from."""

    charter_questions = HouseCharterQuestionSerializer(many=True, read_only=True)
    features = HouseFeatureSerializer(many=True, read_only=True)
    holdings = HoldingKindOptionSerializer(many=True, read_only=True)
    default_succession_law = serializers.SerializerMethodField()
    starting_kin_slots = serializers.IntegerField(read_only=True)

    class Meta:
        model = HouseTemplate
        fields = [
            "id",
            "name",
            "description",
            "kind",
            "name_pattern",
            "mercy_min",
            "mercy_max",
            "method_min",
            "method_max",
            "status_min",
            "status_max",
            "change_min",
            "change_max",
            "allegiance_min",
            "allegiance_max",
            "power_min",
            "power_max",
            "charter_questions",
            "features",
            "holdings",
            "default_succession_law",
            "starting_kin_slots",
        ]

    @extend_schema_field(SuccessionLawOptionSerializer(allow_null=True))
    def get_default_succession_law(self, obj: HouseTemplate) -> dict | None:
        law = obj.default_succession_law
        if law is None:
            return None
        return {"id": law.pk, "name": law.name, "codex_entry_id": law.codex_entry_id}


class FamilyTemplateSerializer(HouseTemplateOptionSerializer):
    """A Family Template the name path offers (#3648)."""

    kind_name = serializers.CharField(source="kind.name", read_only=True)
    served_house_choices = serializers.SerializerMethodField()

    class Meta(HouseTemplateOptionSerializer.Meta):
        fields = [
            *HouseTemplateOptionSerializer.Meta.fields,
            "kind_name",
            "org_type",
            "served_house_choices",
            "founds_a_crew",
            "crew_slots",
        ]

    crew_slots = serializers.SerializerMethodField()

    def get_crew_slots(self, obj) -> list[dict]:
        """The open corners a crew template may claim in its realm (#4061)."""
        if not obj.founds_a_crew:
            return []
        from world.societies.crew_slots import open_crew_slots  # noqa: PLC0415

        return [
            {
                "id": slot.pk,
                "name": slot.name,
                "gang": slot.gang.name,
                "rooms": [room.objectdb.key for room in slot.rooms.all()],
            }
            for slot in open_crew_slots(realm=obj.realm)
        ]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_served_house_choices(self, obj) -> list[dict]:
        return [{"id": org.id, "name": org.name} for org in obj.served_house_choices.all()]


class CGVacancySerializer(serializers.ModelSerializer):
    """An opening reachable from the draft, priced for it (#3648)."""

    basis = serializers.CharField(read_only=True)
    cost = serializers.SerializerMethodField()
    rank_name = serializers.CharField(source="rank.name", read_only=True, default="")
    organization = serializers.SerializerMethodField()
    kin_pool = KinSlotPoolSerializer(read_only=True, allow_null=True)
    kin_node = KinSlotSerializer(read_only=True, allow_null=True)

    class Meta:
        model = Vacancy
        fields = [
            "id",
            "name",
            "description",
            "basis",
            "importance",
            "presumed_importance",
            "cost",
            "rank_name",
            "count_remaining",
            "organization",
            "kin_pool",
            "kin_node",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.IntegerField())
    def get_cost(self, obj: Vacancy) -> int:
        family = obj.organization.family
        return obj.cost_for(family.influence if family is not None else 0)

    @extend_schema_field(serializers.DictField())
    def get_organization(self, obj: Vacancy) -> dict:
        family = obj.organization.family
        return {
            "id": obj.organization_id,
            "name": obj.organization.name,
            "family": None
            if family is None
            else {"id": family.id, "name": family.name, "influence": family.influence},
        }


# The submit body's principle-axis field names (#3983 Plan B); "status" here
# is the principle axis, never the claim's lifecycle status field — the two
# only collide on this literal, never on a model column
# (``submit_house_claim``'s ``_CLAIM_FIELD`` maps this "status" key onto
# ``HouseClaim.status_principle``).
_CLAIM_PRINCIPLE_AXES = ("mercy", "method", "status", "change", "allegiance", "power")


class ClaimAspectPickSerializer(serializers.Serializer):
    """One aspect definition's picked option(s), as the claim body sends them."""

    definition = serializers.PrimaryKeyRelatedField(queryset=HouseCharterQuestion.objects.all())
    options = serializers.ListField(
        child=serializers.PrimaryKeyRelatedField(queryset=HouseCharterOption.objects.all()),
        required=False,
        default=list,
    )


class ClaimKinDraftSerializer(serializers.Serializer):
    """One definer-written kin row (#3983 Plan B); converted to a
    ``ClaimKinDraft`` by ``HouseClaimSubmitSerializer.validate()``."""

    name = serializers.CharField(required=False, allow_blank=True, default="")
    relation = serializers.ChoiceField(choices=ClaimKinRelation.choices)
    gender = serializers.PrimaryKeyRelatedField(
        queryset=Gender.objects.all(), required=False, allow_null=True, default=None
    )
    age = serializers.IntegerField(required=False, allow_null=True, default=None, min_value=0)
    is_deceased = serializers.BooleanField(required=False, default=False)
    born_into = serializers.PrimaryKeyRelatedField(
        queryset=Family.objects.all(), required=False, allow_null=True, default=None
    )
    basis = serializers.ChoiceField(
        choices=MembershipBasis.choices, required=False, allow_blank=True, default=""
    )
    is_household = serializers.BooleanField(required=False, default=False)


class ClaimLandDraftSerializer(serializers.Serializer):
    """One definer-written land row for a rung of the claimed chain (#3983
    Plan B); converted to a ``ClaimLandDraft`` by
    ``HouseClaimSubmitSerializer.validate()``."""

    title = serializers.PrimaryKeyRelatedField(queryset=Title.objects.all())
    land_name = serializers.CharField(required=False, allow_blank=True, default="")
    description = serializers.CharField(required=False, allow_blank=True, default="")
    hall_name = serializers.CharField(required=False, allow_blank=True, default="")
    land_shapes = serializers.ListField(child=serializers.CharField(), required=False, default=list)


class ClaimObservanceDraftSerializer(serializers.Serializer):
    """One definer-written day of remembrance (#4206); converted to a
    ``ClaimObservanceDraft`` by ``HouseClaimSubmitSerializer.validate()``.
    Calendar bounds are checked by the service's shared gate."""

    ic_month = serializers.IntegerField()
    ic_day = serializers.IntegerField()
    name = serializers.CharField(max_length=120)
    lore = serializers.CharField(required=False, allow_blank=True, default="")


class ClaimEstateSerializer(serializers.Serializer):
    """The definer's optional estate pitch (#3983 Plan B)."""

    name = serializers.CharField(required=False, allow_blank=True, default="")
    description = serializers.CharField(required=False, allow_blank=True, default="")


class HouseClaimSubmitSerializer(serializers.Serializer):
    """The nested house-claim submit body (#3983 Plan B, Task 3): validates
    shape and pk references only — the automated thematic gates run inside
    ``submit_house_claim`` itself, dispatched by the view
    (``to_service_kwargs()``)."""

    title = serializers.PrimaryKeyRelatedField(queryset=Title.objects.all())
    template = serializers.PrimaryKeyRelatedField(queryset=HouseTemplate.objects.all())
    house_name = serializers.CharField()
    backstory = serializers.CharField()
    words = serializers.CharField(required=False, allow_blank=True, default="")
    colors = serializers.CharField(required=False, allow_blank=True, default="")
    sigil_description = serializers.CharField(required=False, allow_blank=True, default="")
    facets = ClaimAspectPickSerializer(many=True, required=False, default=list)
    # The god picked on the template's patron question (#5110); whether it is one of
    # the choices is ``submit_house_claim``'s gate, like the other thematic checks.
    patron_being_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    mercy = serializers.IntegerField(required=False, default=0)
    method = serializers.IntegerField(required=False, default=0)
    status = serializers.IntegerField(required=False, default=0)
    change = serializers.IntegerField(required=False, default=0)
    allegiance = serializers.IntegerField(required=False, default=0)
    power = serializers.IntegerField(required=False, default=0)
    founder_relation = serializers.ChoiceField(
        choices=ClaimKinRelation.choices, required=False, default=ClaimKinRelation.HEAD
    )
    founder_is_heir = serializers.BooleanField(required=False, default=False)
    kin = ClaimKinDraftSerializer(many=True, required=False, default=list)
    lands = ClaimLandDraftSerializer(many=True, required=False, default=list)
    estate = ClaimEstateSerializer(required=False, allow_null=True, default=None)
    observances = ClaimObservanceDraftSerializer(many=True, required=False, default=list)

    def validate(self, attrs: dict) -> dict:
        """Convert the nested kin/land/observance rows to dataclasses; no
        service calls here (the automated gates run in the view's
        ``submit_house_claim`` call, not in validation)."""
        attrs["observances"] = [
            ClaimObservanceDraft(
                ic_month=row["ic_month"],
                ic_day=row["ic_day"],
                name=row["name"],
                lore=row.get("lore", ""),
            )
            for row in attrs.get("observances", [])
        ]
        attrs["kin"] = [
            ClaimKinDraft(
                name=row["name"],
                relation=row["relation"],
                gender_id=row["gender"].pk if row.get("gender") else None,
                age=row.get("age"),
                is_deceased=row.get("is_deceased", False),
                born_into_id=row["born_into"].pk if row.get("born_into") else None,
                basis=row.get("basis", ""),
                is_household=row.get("is_household", False),
            )
            for row in attrs.get("kin", [])
        ]
        attrs["lands"] = [
            ClaimLandDraft(
                title_id=row["title"].pk,
                land_name=row.get("land_name", ""),
                description=row.get("description", ""),
                hall_name=row.get("hall_name", ""),
                land_shape_names=tuple(row.get("land_shapes", [])),
            )
            for row in attrs.get("lands", [])
        ]
        return attrs

    def to_service_kwargs(self) -> dict:
        """The kwargs ``submit_house_claim`` takes, built from validated data."""
        data = self.validated_data
        principles = {axis: data[axis] for axis in _CLAIM_PRINCIPLE_AXES}
        facet_picks: dict[int, list[int]] = {}
        for pick in data.get("facets", []):
            facet_picks[pick["definition"].pk] = [option.pk for option in pick.get("options", [])]
        estate = data.get("estate") or {}
        return {
            "title": data["title"],
            "template": data["template"],
            "house_name": data["house_name"],
            "backstory": data["backstory"],
            "principles": principles,
            "words": data.get("words", ""),
            "colors": data.get("colors", ""),
            "sigil_description": data.get("sigil_description", ""),
            "facet_picks": facet_picks,
            "patron_being_id": data.get("patron_being_id"),
            "kin": data.get("kin", []),
            "lands": data.get("lands", []),
            "estate_name": estate.get("name", ""),
            "estate_description": estate.get("description", ""),
            "founder_relation": data.get("founder_relation", ClaimKinRelation.HEAD),
            "founder_is_heir": data.get("founder_is_heir", False),
            "observances": data.get("observances", []),
        }


class ClaimableTitleSerializer(serializers.ModelSerializer):
    """A vacant set-aside title open to CG house definition (#1884 Phase D)."""

    realm_name = serializers.CharField(source="realm.name", read_only=True)
    seat_domain_name = serializers.CharField(source="seat_domain.name", read_only=True, default="")
    templates = serializers.SerializerMethodField()

    class Meta:
        model = Title
        fields = ["id", "name", "tier", "realm_name", "seat_domain_name", "templates"]

    @extend_schema_field(HouseTemplateOptionSerializer(many=True))
    def get_templates(self, obj):
        from world.societies.houses.creator import templates_for_title  # noqa: PLC0415

        return HouseTemplateOptionSerializer(
            templates_for_title(obj), many=True, context=self.context
        ).data


class HouseClaimKinSerializer(serializers.ModelSerializer):
    """One definer-written kin row, as CG echoes it back (#3983 Plan B)."""

    gender_id = serializers.IntegerField(read_only=True, allow_null=True)
    born_into_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = HouseClaimKin
        fields = [
            "name",
            "relation",
            "gender_id",
            "age",
            "is_deceased",
            "born_into_id",
            "basis",
            "is_household",
            "sort_order",
        ]


class HouseClaimLandSerializer(serializers.ModelSerializer):
    """One definer-written land row, as CG echoes it back (#3983 Plan B)."""

    title_id = serializers.IntegerField(read_only=True)
    land_shapes = serializers.SerializerMethodField()

    class Meta:
        model = HouseClaimLand
        fields = ["title_id", "land_name", "description", "hall_name", "land_shapes"]

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_land_shapes(self, obj: HouseClaimLand) -> list[str]:
        return [shape.name for shape in obj.land_shapes.all()]


class HouseClaimObservanceSerializer(serializers.ModelSerializer):
    """One definer-written day of remembrance, as CG echoes it back (#4206)."""

    class Meta:
        model = HouseClaimObservance
        fields = ["ic_month", "ic_day", "name", "lore", "sort_order"]


class HouseClaimStatusSerializer(serializers.ModelSerializer):
    """The draft's house claim, as CG shows it (#1884 Phase D, #2079, #3983 Plan B)."""

    title_name = serializers.CharField(source="title.name", read_only=True)
    facets = serializers.SerializerMethodField()
    kin = HouseClaimKinSerializer(many=True, read_only=True)
    lands = HouseClaimLandSerializer(many=True, read_only=True)
    observances = HouseClaimObservanceSerializer(many=True, read_only=True)
    estate_district_id = serializers.IntegerField(read_only=True, allow_null=True)
    patron_being_id = serializers.IntegerField(read_only=True, allow_null=True)
    patron_name = serializers.CharField(source="patron_being.name", read_only=True, default="")

    class Meta:
        model = HouseClaim
        fields = [
            "id",
            "house_name",
            "title_name",
            "status",
            "review_note",
            "words",
            "colors",
            "sigil_description",
            "facets",
            "kin",
            "lands",
            "observances",
            "estate_name",
            "estate_description",
            "estate_district_id",
            "founder_relation",
            "founder_is_heir",
            "patron_being_id",
            "patron_name",
        ]

    @extend_schema_field(serializers.ListField(child=serializers.DictField()))
    def get_facets(self, obj):
        return [
            {"definition": picked.definition.name, "option": picked.option.name}
            for picked in obj.facets.select_related("definition", "option")
        ]


class WaitingSheetSerializer(serializers.Serializer):
    """Response for ``GET /api/character-creation/drafts/{id}/sheet/`` (#5206).

    A submitted draft laid out as the in-game sheet (``CharacterSheetSerializer``) will read
    it, plus the waiting page's own keys; ``sheet_preview.build_waiting_sheet`` builds every
    key from the draft, reading only. The shape is ``WaitingSheetPayload`` in ``types.py``;
    like the in-game sheet's payload it is built in ``to_representation``, so the frontend
    types it by hand next to ``CharacterSheetPayload``.
    """

    def to_representation(self, instance: Any) -> dict[str, Any]:
        from world.character_creation.sheet_preview import build_waiting_sheet  # noqa: PLC0415

        return dict(build_waiting_sheet(instance, staff_edit=self.context.get("staff_edit")))
