"""Serializers for combat API endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from django.core.exceptions import ObjectDoesNotExist
from django.db.models import Prefetch
from drf_spectacular.utils import extend_schema_field
from evennia.accounts.models import AccountDB
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from actions.serializers import SoulfrayWarningSerializer
from actions.target_resolution import web_ids_of
from world.areas.positioning.serializers import (
    HeldPositionSerializer,
    PositionAdjacencyItemSerializer,
    PositionEdgeSerializer,
    PositionNodeSerializer,
    PositionSummarySerializer,
    SquareSerializer,
)
from world.checks.serializers import ConsequenceOutcomeSerializer
from world.combat.clash import MAX_CLASH_EFFORT
from world.combat.constants import (
    ENTITY_TYPE_PC,
    SIGNIFICANT_NPC_TIERS,
    ActionCategory,
    ClashActionSlot,
    ClashStatus,
    EncounterOutcome,
    EncounterType,
    OpponentStatus,
    OpponentTier,
    PaceMode,
    ParticipantStatus,
    RiskLevel,
    StakesLevel,
    SurgeTriggerKind,
)
from world.combat.models import (
    Clash,
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    ConsiderReading,
    CreatureTemplate,
    DramaticSurgeRecord,
    DuelChallenge,
    EscalationCurve,
    PendingSelection,
    RoundChallengeDeclaration,
    SurgeTuning,
    ThreatPool,
)
from world.combat.services.detonation import volatile_target_of
from world.combat.services.encounter.participant import may_join_after_attack
from world.combat.services.encounter.pause import waiting_for
from world.conditions.serializers import (
    GEAR_SOURCE_CONTEXT_KEY,
    SCAR_EYE_ROWS_CONTEXT_KEY,
    CompulsionSerializer,
    ConditionInstanceSerializer,
    condition_display_name,
    serialize_compulsion_summary,
)
from world.conditions.services import get_active_conditions
from world.conditions.thumbnail_services import persona_face_url
from world.fatigue.services import get_fatigue_capacities
from world.magic.constants import AudereCeremony
from world.magic.models import CharacterTechnique, Technique
from world.magic.serializers_primum import OpponentHarvestOfferSerializer
from world.magic.serializers_substance import ConjureOfferSerializer
from world.magic.services.sight_reading import (
    any_condition_sight_hides,
    mage_scar_ids,
    scars_the_eye_reads,
)
from world.mechanics.meters.serializers import ChallengeMeterSerializer
from world.scenes.constants import InteractionVisibility, RoundStatus
from world.scenes.models import Scene
from world.scenes.name_search import (
    shown_name,
    worn_name,
    worn_persona,
    worn_persona_of_sheet,
)
from world.scenes.persona_display import sheet_id_for_viewer
from world.standoffs.serializers import (
    GMStandoffViewSerializer,
    StandoffSummarySerializer,
    StandoffViewSerializer,
)
from world.standoffs.services.gm_view import build_gm_standoff_view, build_standoff_summary
from world.standoffs.services.view import build_standoff_view
from world.stories.permissions import user_leads_story
from world.stories.services.beats import beat_for_scene_conclusion
from world.stories.services.climax import climax_line, climax_of

if TYPE_CHECKING:
    from collections.abc import Sequence

    from evennia.objects.models import ObjectDB

    from web.api.mixins import ActingPersonaMixin
    from world.character_sheets.models import CharacterSheet
    from world.combat.models import ClashContribution
    from world.combat.types import ComboSlotFill
    from world.mechanics.engagement import CharacterEngagement
    from world.scenes.models import Persona

# ---------------------------------------------------------------------------
# Condition helpers
# ---------------------------------------------------------------------------


# Serializer-context key holding the active ConditionInstances for every target
# in the payload, ``{object id: [ConditionInstance, ...]}``. The viewset loads it
# once per request (ADR-0260); a bare ``Prefetch(to_attr=...)`` on the
# idmapper-shared ObjectDB would outlive the request and go stale (ADR-0263).
ACTIVE_CONDITIONS_CONTEXT_KEY = "active_conditions_by_object_id"

# Serializer-context key holding, per slain opponent pk, the Primum offers the viewer's played
# characters have on it (#5125). The viewset computes it once per request; a serializer built
# without it (websocket push, tests) reports no offers.
HARVEST_OFFERS_CONTEXT_KEY = "harvest_offers_by_opponent_id"

# Serializer-context key holding ``mage_scar_ids`` for every condition in the payload, asked
# once per request. A serializer built without it asks for each target.
MAGE_SCARS_CONTEXT_KEY = "mage_scar_ids"


def _context_active_conditions(target: ObjectDB, context: dict[str, Any]) -> list | None:
    """The request's preloaded active ConditionInstances on ``target``, or None.

    None means the caller built the serializer outside the viewset (websocket
    push, telnet, unit tests) and the caller falls back to a query.
    """
    by_object_id = context.get(ACTIVE_CONDITIONS_CONTEXT_KEY)
    if by_object_id is None:
        return None
    return by_object_id.get(target.pk, [])


def _serialize_active_conditions(
    target: ObjectDB,
    *,
    can_view_hidden: bool,
    context: dict[str, Any],
    encounter: CombatEncounter,
    hide_unaware: bool = False,
) -> list[dict[str, Any]]:
    """Serialize a target's active conditions, filtered by visibility.

    Public conditions (``is_visible_to_others=True``) are always included;
    hidden ones only when ``can_view_hidden`` is True (owner/GM/staff).
    Results are ordered by the template's ``display_priority`` (highest
    first). Reuses ``ConditionInstanceSerializer``. ``hide_unaware`` leaves out
    the ones the target does not know of, for a viewer reading as its bearer.
    A viewer who may not see hidden ones reads a Mage Scar only where the eye does,
    as its eye line and without its name (#5403).

    Prefers the viewset's per-request ``ACTIVE_CONDITIONS_CONTEXT_KEY`` dict
    (built with the same select_related + suppression filter as
    ``get_active_conditions``) — visibility filter + priority ordering run
    in Python over that list, so no per-row query fires.
    Falls back to ``get_active_conditions`` for callers that build the
    serializer directly (e.g. unit tests).
    """
    cached = _context_active_conditions(target, context)
    if cached is not None:
        instances = [
            inst for inst in cached if can_view_hidden or inst.condition.is_visible_to_others
        ]
        instances.sort(key=lambda inst: inst.condition.display_priority, reverse=True)
    else:
        qs = get_active_conditions(target)
        if not can_view_hidden:
            qs = qs.filter(condition__is_visible_to_others=True)
        instances = list(qs.order_by("-condition__display_priority"))
    if hide_unaware:
        instances = [inst for inst in instances if inst.is_aware]
    # A worn item's name shows only to those who may see hidden conditions (the owner, GM,
    # staff), never to another participant (#5074).
    shown = {**context, GEAR_SOURCE_CONTEXT_KEY: can_view_hidden}
    if not can_view_hidden:
        scars = context.get(MAGE_SCARS_CONTEXT_KEY)
        if scars is None:
            scars = mage_scar_ids(inst.condition_id for inst in instances)
        if any_condition_sight_hides(instances, scars):
            # What one character has seen through is not another's (#5403).
            seat = _acting_seat(encounter, context)
            instances, shown[SCAR_EYE_ROWS_CONTEXT_KEY] = scars_the_eye_reads(
                instances,
                viewer_sheet=None if seat is None else seat.character_sheet,
                target=target,
                scars=scars,
            )
    return ConditionInstanceSerializer(instances, many=True, context=shown).data


def _acting_seat(encounter: CombatEncounter, context: dict[str, Any]) -> CombatParticipant | None:
    """The seat of the character the request acts as, or None (#5593).

    The one the fight's own actions act for. A tab naming a character the account can
    no longer act as still reads the fight, as an onlooker.
    """
    persona = _acting_persona(context)
    return None if persona is None else encounter.seat_of(persona.character_sheet_id)


def _acting_persona(context: dict[str, Any]) -> Persona | None:
    """The face the request acts under, or None, as for a character it may no longer act as."""
    view = context.get("view")
    if view is None:
        return None
    try:
        return view.acting_persona
    except PermissionDenied:
        return None


def _audere_state(
    target: ObjectDB,
    *,
    can_view_hidden: bool,
    context: dict[str, Any],
) -> str | None:
    """``"audere_majora"`` / ``"audere"`` / ``None`` for a participant's character (#4739).

    Found by the AudereThreshold's designated templates, never by name, so the web
    client's Audere strip does not care what staff call the conditions. Majora wins
    when both hold. Reads the same per-request active-condition list (and visibility
    rule) as ``_serialize_active_conditions``; falls back to a query without one.
    """
    from world.magic.audere import AudereThreshold  # noqa: PLC0415

    cached = _context_active_conditions(target, context)
    if cached is None:
        cached = list(get_active_conditions(target).select_related("condition"))
    held = {
        inst.condition_id
        for inst in cached
        if can_view_hidden or inst.condition.is_visible_to_others
    }
    if not held:
        return None
    threshold = AudereThreshold.objects.cached_singleton()
    if threshold is None:
        return None
    majora_id = threshold.audere_majora_condition_id
    audere_id = threshold.audere_condition_id
    if majora_id is not None and majora_id in held:
        return AudereCeremony.AUDERE_MAJORA.value
    if audere_id is not None and audere_id in held:
        return AudereCeremony.AUDERE.value
    return None


# ---------------------------------------------------------------------------
# Nested read serializers
# ---------------------------------------------------------------------------


def _web_target_ids(
    context: dict[str, Any],
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM - a prop or a character
) -> tuple[int | None, int | None]:
    """``(object_id, persona_id)`` for ``obj`` as this viewer is sent them (#5403).

    The one rule is ``web_ids_of``; the scene's GM and staff always get the object id.
    """
    persona = cast("ActingPersonaMixin", context["view"]).acting_persona
    sheet = persona.character_sheet if persona is not None else None
    object_id, persona_id = web_ids_of(None if sheet is None else sheet.character, obj)
    if object_id is None and context.get("is_gm", False):
        object_id = obj.pk
    return object_id, persona_id


def _square_payload(
    objectdb: ObjectDB | None,  # noqa: OBJECTDB_PARAM - a PC or an NPC's game object
) -> dict[str, int] | None:
    """The ``{x, y}`` of the battle-map square an object stands on, or None (#4651)."""
    from world.areas.positioning.services import square_of  # noqa: PLC0415

    square = square_of(objectdb) if objectdb is not None else None
    return {"x": square[0], "y": square[1]} if square is not None else None


# Surges written with no room line (``narrate=False``): their beats render no narration
# and never reach a bystander (#4739 emotional-condition feed, #4858 missed attack).
_UNANNOUNCED_SURGE_KINDS = frozenset({SurgeTriggerKind.CONDITION_FED, SurgeTriggerKind.MISSED})


class OpponentSerializer(serializers.ModelSerializer):
    """Read serializer for combat opponents.

    Soak value and probing threshold are GM-only — players discover
    these through gameplay (probing attacks, combo availability).

    ``level`` (#2707) is GM-only on the same gate (#5405): it can carry a named
    NPC's own level or a scene level players are not shown, and players see
    words, never numbers.

    Boss/morale readouts (phase count, damage multiplier, break bar, morale)
    are GM-only on the same gate (#3552); ``is_enraged`` and ``is_wall_broken``
    are public derived booleans, since the room narration has already told
    everyone the boss enraged or its wall broke.
    """

    level = serializers.SerializerMethodField()
    soak_value = serializers.SerializerMethodField()
    probing_threshold = serializers.SerializerMethodField()
    # GM-only boss/morale readouts (#3552) - None for everyone else, the same
    # gate as soak_value / probing_threshold. Public badges derive from state
    # the room has already been narrated (phase line, enrage line, break
    # celebration), never from surge records (curve-gated, ADR-0098).
    phase_count = serializers.SerializerMethodField()
    damage_multiplier = serializers.SerializerMethodField()
    break_bar_current = serializers.SerializerMethodField()
    break_bar_threshold = serializers.SerializerMethodField()
    vulnerability_rounds_remaining = serializers.SerializerMethodField()
    morale = serializers.SerializerMethodField()
    max_morale = serializers.SerializerMethodField()
    morale_state = serializers.SerializerMethodField()
    is_enraged = serializers.SerializerMethodField()
    is_wall_broken = serializers.SerializerMethodField()
    active_conditions = serializers.SerializerMethodField()
    thumbnail_url = serializers.SerializerMethodField()
    thumbnail_media_url = serializers.SerializerMethodField()
    # Viewer-relative (#5125): the Primum this slain foe holds that the viewer's characters
    # perceive and nobody has harvested yet, one row per character who can take it.
    harvest_offers = serializers.SerializerMethodField()
    # Viewer-relative: this row is the body of the character the request acts as. A duel or a
    # cast at them put it here so that somebody can strike it.
    is_viewer = serializers.SerializerMethodField()
    # Viewer-relative: a companion or a summon of that same character. Each one is stored as an
    # ally, whoever it belongs to, so in a fight between players this tells whose it is.
    belongs_to_viewer = serializers.SerializerMethodField()
    current_position = PositionSummarySerializer(read_only=True, allow_null=True)
    current_square = serializers.SerializerMethodField()
    # The in-world ObjectDB pk, distinct from this opponent's own pk (``id``).
    # ``id`` is the CombatOpponent PK the focused-target dispatch sends as
    # ``focused_opponent_target_id``. Null for opponents with no backing ObjectDB, and
    # for a character who wears a face (GM and staff excepted): ``persona_id`` names
    # that one (#5403).
    objectdb_id = serializers.SerializerMethodField()
    persona_id = serializers.SerializerMethodField()
    # Public combat-side classification lets target pickers omit friendly summons.
    # Optional here keeps cached clients compatible while exposing the public side.
    allegiance = serializers.CharField(required=False, allow_null=True, default=None)
    # Duel mirror: FK PK column — no query. Non-null iff this opponent is a
    # passive surface mirroring a PC participant (is_duel_mirror == True).
    # The UI uses this to render the opponent as the opposing duelist rather
    # than a generic NPC.
    mirrors_participant_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = CombatOpponent
        fields = [
            "id",
            "objectdb_id",
            "persona_id",
            "name",
            "description",
            "tier",
            "level",
            "health",
            "max_health",
            "soak_value",
            "probing_current",
            "probing_threshold",
            "current_phase",
            "phase_count",
            "damage_multiplier",
            "break_bar_current",
            "break_bar_threshold",
            "vulnerability_rounds_remaining",
            "morale",
            "max_morale",
            "morale_state",
            "is_enraged",
            "is_wall_broken",
            "status",
            "allegiance",
            "active_conditions",
            "thumbnail_url",
            "thumbnail_media_url",
            "harvest_offers",
            "current_position",
            "current_square",
            "mirrors_participant_id",
            "is_viewer",
            "belongs_to_viewer",
        ]

    def get_is_viewer(self, obj: CombatOpponent) -> bool:
        # A sheet and its game object share a key.
        persona = _acting_persona(self.context)
        return persona is not None and persona.character_sheet_id == obj.objectdb_id

    def get_belongs_to_viewer(self, obj: CombatOpponent) -> bool:
        persona = _acting_persona(self.context)
        return persona is not None and persona.character_sheet_id == obj.summoned_by_id

    @extend_schema_field(SquareSerializer(allow_null=True))
    def get_current_square(self, obj: CombatOpponent) -> dict[str, int] | None:
        return _square_payload(obj.objectdb)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_objectdb_id(self, obj: CombatOpponent) -> int | None:
        if obj.objectdb_id is None:
            return None
        if self._is_gm_or_staff() or worn_persona(obj.objectdb) is None:
            return obj.objectdb_id
        return None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_persona_id(self, obj: CombatOpponent) -> int | None:
        """The face worn, only while the row still carries that face's name.

        A row keeps the name it was added under. Naming a different face beside it
        would tie the two together (#5403).
        """
        face = None if obj.objectdb is None else worn_persona(obj.objectdb)
        return face.pk if face is not None and face.name == obj.name else None

    @extend_schema_field(OpponentHarvestOfferSerializer(many=True))
    def get_harvest_offers(self, obj: CombatOpponent) -> list[dict[str, Any]]:
        """The Primum the viewer's characters can extract from this slain foe (#5125)."""
        offers = self.context.get(HARVEST_OFFERS_CONTEXT_KEY, {}).get(obj.pk, [])
        return OpponentHarvestOfferSerializer(offers, many=True).data

    def _is_gm_or_staff(self) -> bool:
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        return self.context.get("is_gm", False)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_level(self, obj: CombatOpponent) -> int | None:
        """The opponent's level - GM/staff only (#5405)."""
        return obj.level if self._is_gm_or_staff() else None

    def get_soak_value(self, obj: CombatOpponent) -> int | None:
        """Soak value — GM/staff only."""
        return obj.soak_value if self._is_gm_or_staff() else None

    def get_probing_threshold(self, obj: CombatOpponent) -> int | None:
        """Probing threshold — GM/staff only."""
        return obj.probing_threshold if self._is_gm_or_staff() else None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_phase_count(self, obj: CombatOpponent) -> int | None:
        """How many authored phases this boss has - GM/staff, BOSS tier only."""
        if not self._is_gm_or_staff() or obj.tier != OpponentTier.BOSS:
            return None
        return obj.phases.count()

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_damage_multiplier(self, obj: CombatOpponent) -> str | None:
        return str(obj.damage_multiplier) if self._is_gm_or_staff() else None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_break_bar_current(self, obj: CombatOpponent) -> int | None:
        return obj.break_bar_current if self._is_gm_or_staff() else None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_break_bar_threshold(self, obj: CombatOpponent) -> int | None:
        return obj.break_bar_threshold if self._is_gm_or_staff() else None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_vulnerability_rounds_remaining(self, obj: CombatOpponent) -> int | None:
        return obj.vulnerability_rounds_remaining if self._is_gm_or_staff() else None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_morale(self, obj: CombatOpponent) -> int | None:
        return obj.morale if self._is_gm_or_staff() else None

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_max_morale(self, obj: CombatOpponent) -> int | None:
        return obj.max_morale if self._is_gm_or_staff() else None

    def get_morale_state(self, obj: CombatOpponent) -> str:
        """Derived STEADY/FALTER/BREAK - pure arithmetic, no query.

        Public: the derived state is observable behaviour; the number stays
        GM-only (#4147).
        """
        from world.combat.morale import morale_state_for  # noqa: PLC0415

        return morale_state_for(obj).value

    def get_is_enraged(self, obj: CombatOpponent) -> bool:
        """Public: the enrage line has fired (a transition raised the multiplier)."""
        return obj.current_phase > 1 and obj.damage_multiplier > 1

    def get_is_wall_broken(self, obj: CombatOpponent) -> bool:
        """Public: the break celebration named this boss and the window is open."""
        return obj.vulnerability_rounds_remaining > 0

    def get_active_conditions(self, obj: CombatOpponent) -> list[dict[str, Any]]:
        """Active conditions on this opponent's in-world ObjectDB.

        Public conditions (``is_visible_to_others=True``) are shown to
        everyone; hidden conditions only to GM/staff. Ordered by
        ``display_priority`` (highest first). Opponents with no backing
        ObjectDB (or none applied) serialize to ``[]``.
        """
        target = obj.objectdb
        if target is None:
            return []
        return _serialize_active_conditions(
            target,
            can_view_hidden=self._is_gm_or_staff(),
            context=self.context,
            encounter=obj.encounter,
        )

    def get_thumbnail_url(self, obj: CombatOpponent) -> str | None:
        """Direct portrait URL, resolved through the opponent's persona.

        Mirrors ``PersonaSerializer.thumbnail_url`` (``persona_face_url``: the persona's
        picture, the placeholder for a mask, ``""`` for a true face with none). Persona-less
        opponents (``persona=None``) return ``None``.
        """
        if obj.persona_id is None:
            return None
        return persona_face_url(obj.persona)

    def get_thumbnail_media_url(self, obj: CombatOpponent) -> str | None:
        """Media portrait URL, dynamically resolved (#2196).

        Uses ``resolve_thumbnail()`` when the opponent has a persona (character).
        For persona-less (generic/ephemeral) NPCs, falls back to the opponent's
        own ``portrait`` FK via ``fallback_media``.
        """
        from world.conditions.thumbnail_services import resolve_thumbnail  # noqa: PLC0415

        if obj.persona_id is not None:
            try:
                character = obj.persona.character_sheet.character
            except AttributeError:
                character = None
            target = character or obj.objectdb
            # #2196: use prefetched conditions from the view (on objectdb)
            # Suppression justified: live/time-derived set on identity-mapped parent; (#2401) — a
            # context-over-cache never cached_property.
            cached_conditions = getattr(obj.objectdb, "active_condition_instances", None)  # noqa: GETATTR_LITERAL
            return resolve_thumbnail(
                target,
                persona=obj.persona,
                fallback_media=obj.portrait,
                cached_conditions=cached_conditions,
            )
        # Persona-less NPC — use portrait FK directly
        if obj.portrait_id is not None:
            return obj.portrait.cloudinary_url
        return None


class AftermathRecognitionSerializer(serializers.Serializer):
    """Safe causal label shape; source ids and check quality are never exposed."""

    key = serializers.CharField()
    label = serializers.CharField()
    description = serializers.CharField()


class AftermathLegendSerializer(serializers.Serializer):
    """Schema-only shape of one legend line in an aftermath digest (#3551)."""

    title = serializers.CharField()
    description = serializers.CharField()
    base_value = serializers.IntegerField()
    recognition = AftermathRecognitionSerializer(many=True)


class AftermathBeatSerializer(serializers.Serializer):
    """Schema-only shape of the beat line in an aftermath digest (#3551)."""

    outcome = serializers.CharField()
    tier_name = serializers.CharField(allow_null=True)
    resolution_text = serializers.CharField()


class ObjectiveBranchSerializer(serializers.Serializer):
    """Safe read shape for an authored objective branch (#3916)."""

    key = serializers.CharField()
    column = serializers.CharField(allow_null=True)
    outcome = serializers.CharField(required=False)
    label = serializers.CharField()


class ObjectiveSnapshotSerializer(serializers.Serializer):
    """Safe read shape for the existing objective routing primitives (#3916)."""

    key = serializers.CharField()
    source = serializers.ChoiceField(choices=["scenario", "stakes"])
    label = serializers.CharField(allow_blank=True)
    clock = serializers.DictField(allow_null=True)
    branches = ObjectiveBranchSerializer(many=True)


class WonOverRowSerializer(serializers.Serializer):
    """Schema-only shape of one AftermathDigest.won_over row (#4091).

    Never instantiated for output.
    """

    opponent_id = serializers.IntegerField()
    name = serializers.CharField()
    verb = serializers.CharField()
    source_label = serializers.CharField()
    nameless = serializers.BooleanField()
    persona_id = serializers.IntegerField(allow_null=True)
    present = serializers.BooleanField()
    condition = ConditionInstanceSerializer(allow_null=True)
    holds_until_settled = serializers.BooleanField()
    strength = serializers.IntegerField()
    can_bind = serializers.BooleanField()
    can_take_into_service = serializers.BooleanField()
    can_send_away = serializers.BooleanField()
    can_settle = serializers.BooleanField()
    bind_window_open = serializers.BooleanField()


class AftermathDigestSerializer(serializers.Serializer):
    """Schema-only shape of ParticipantSerializer.aftermath (#3551).

    Never instantiated for output.
    """

    outcome = serializers.CharField()
    consequence = ConsequenceOutcomeSerializer(allow_null=True)
    conditions = ConditionInstanceSerializer(many=True)
    legend = AftermathLegendSerializer(many=True)
    beat = AftermathBeatSerializer(allow_null=True)
    objective = ObjectiveSnapshotSerializer(allow_null=True)
    peril_round_active = serializers.BooleanField()
    won_over = WonOverRowSerializer(many=True)


class DodgeLandingSerializer(serializers.Serializer):
    """One place a dodge can land in (#4676)."""

    id = serializers.IntegerField()
    name = serializers.CharField()


def _warning_payload(warning: Any) -> dict[str, Any] | None:
    """A ``SoulfrayWarning`` as the wire carries it, or None."""
    if warning is None:
        return None
    return {
        "stage_name": warning.stage_name,
        "stage_description": warning.stage_description,
        "has_death_risk": warning.has_death_risk,
        "loss_risk": warning.loss_risk,
        "loss_risk_line": warning.loss_risk_line,
    }


class DodgeTechniqueSerializer(serializers.Serializer):
    """One technique of hers that can answer her dodges (#5066)."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    cost_line = serializers.CharField(help_text="What one dodge with it costs now.")
    is_default = serializers.BooleanField(help_text="Her saved default for every fight.")


class DodgePlanSerializer(serializers.Serializer):
    """Schema-only shape of the viewer's own dodge plan (#4676, #5066). Private to its owner."""

    enabled = serializers.BooleanField()
    has_magic = serializers.BooleanField(
        help_text=(
            "Whether any way she has to defend is magic: the switch that turns magic off in "
            "defense, and Soulfray with it, only shows when it is true."
        )
    )
    landing_id = serializers.IntegerField(allow_null=True)
    options = DodgeLandingSerializer(many=True)
    cost_line = serializers.CharField()
    techniques = DodgeTechniqueSerializer(many=True)
    technique_id = serializers.IntegerField(
        allow_null=True, help_text="The technique answering her dodges this fight, if any."
    )
    into_soulfray = serializers.BooleanField(
        help_text="Keep dodging when a dodge's cast would overspend into Soulfray."
    )
    auto_pull = serializers.BooleanField(help_text="Pull threads for defense when attacked.")
    auto_pull_tier = serializers.IntegerField(allow_null=True)
    soulfray_check_in = SoulfrayWarningSerializer(
        allow_null=True,
        help_text=(
            "Her Soulfray stage when her technique dodges would cast into it: the turn's "
            "check-in to keep or stop dodging into Soulfray (#5066)."
        ),
    )


class StrikeWeaponOptionSerializer(serializers.Serializer):
    """One thing the viewer's own character can Strike with (#4858); read-only."""

    item_instance_id = serializers.IntegerField(
        allow_null=True, help_text="The equipped weapon's item id; null for bare hands."
    )
    name = serializers.CharField(help_text="The weapon's name, or 'bare hands'.")
    gear_kind = serializers.CharField(help_text="The weapon's gear kind, as players read it.")
    strike_skill = serializers.CharField(
        help_text="The strike skill its hit roll weights, or the check's name when it has none."
    )
    thrown = serializers.BooleanField(
        help_text="The weapon thrown rather than held (#5026); the same item is offered both ways."
    )
    damage_share = serializers.IntegerField(
        allow_null=True,
        help_text="Percent of the weapon's damage a throw deals (#5026); null when not thrown.",
    )


class ConjureFightOfferSerializer(serializers.Serializer):
    """Her gift's substance she can conjure this round, beside Dig deep (#5018); read-only."""

    offers = ConjureOfferSerializer(many=True)
    conjured_this_round = serializers.BooleanField(
        help_text="Whether she has already conjured her gift this round (once a round)."
    )


class DigDeepOfferSerializer(serializers.Serializer):
    """What digging deep costs the viewer's own character right now (#4738); read-only."""

    free_dig_deeps = serializers.IntegerField(help_text="Free dig deeps she holds.")
    fatigue_category = serializers.CharField(help_text="Fatigue pool a dig deep is paid from.")
    fatigue_cost = serializers.IntegerField(
        help_text="Fatigue a dig deep costs without a free one."
    )
    dug_deep_this_round = serializers.BooleanField(
        help_text="Whether she has already dug deep this round."
    )
    given_by = serializers.CharField(
        allow_null=True,
        help_text="Name of the ally whose encouragement gave her free dig deeps, if any.",
    )


class RallyResonanceChoiceSerializer(serializers.Serializer):
    """One of an ally's resonances a Rally may name (#5124), read from a ``KindledResonance``.

    The name, and whether it is kindled for the ally now: never how strongly.
    """

    id = serializers.IntegerField(
        source="resonance.pk", help_text="The resonance's id, sent back as resonance_id."
    )
    name = serializers.CharField(source="resonance.name", help_text="The resonance's name.")
    kindled = serializers.BooleanField(
        source="is_kindled",
        help_text="Whether it is kindled for the ally now (a Rally then surges more).",
    )


class RallyResonancesQuerySerializer(serializers.Serializer):
    """Query for the Rally picker's resonance read: the ally's participant id."""

    ally = serializers.IntegerField(min_value=1, help_text="The ally's participant id.")


class _ParticipantListSerializer(serializers.ListSerializer):
    """Reads the face every listed participant presents in one batch (#4802).

    The personas go to ``context["participant_personas"]`` for the name and the portrait,
    so a roster of any size costs the same two queries.
    """

    def to_representation(self, data: Any) -> list[Any]:
        from django.db.models.manager import BaseManager  # noqa: PLC0415

        from world.scenes.services import personas_for_sheets  # noqa: PLC0415

        participants = list(data.all() if isinstance(data, BaseManager) else data)
        self.context["participant_personas"] = personas_for_sheets(
            [participant.character_sheet_id for participant in participants]
        )
        self.context["chosen_participant_ids"] = _chosen_ids(participants)
        return super().to_representation(participants)


def _chosen_ids(participants: list[CombatParticipant]) -> set[int]:
    """Which of one fight's participants have made their choice this round."""
    from world.combat.services.encounter.readiness import (  # noqa: PLC0415
        participants_who_have_chosen,
    )

    if not participants:
        return set()
    return participants_who_have_chosen(participants[0].encounter, participants)


class ParticipantSerializer(serializers.ModelSerializer):
    """Read serializer for combat participants.

    Vitals (health, max_health, character_status) are private by default.
    Only visible to staff, the scene GM, or the player who owns the
    character — same visibility rules as character sheets.
    """

    character_name = serializers.SerializerMethodField(
        help_text="The persona name the room lines use, never the character key.",
    )
    character_sheet_id = serializers.SerializerMethodField(
        help_text=(
            "The fighter's character sheet, on the viewer's own row and for staff or the "
            "encounter's GM; null on every other row, so a mask is never tied to a sheet."
        ),
    )
    persona_id = serializers.SerializerMethodField(
        help_text="The persona the fighter presents now (a mask when disguised), or null.",
    )
    is_ready = serializers.SerializerMethodField(
        help_text=(
            "Whether the fighter has made their choice this round. It says nothing about "
            "what they chose."
        ),
    )
    health = serializers.SerializerMethodField()
    max_health = serializers.SerializerMethodField()
    character_status = serializers.SerializerMethodField()
    fatigue = serializers.SerializerMethodField()
    active_conditions = serializers.SerializerMethodField()
    audere_state = serializers.SerializerMethodField()
    thumbnail_url = serializers.SerializerMethodField()
    thumbnail_media_url = serializers.SerializerMethodField()
    escalation_level = serializers.SerializerMethodField()
    intensity_modifier = serializers.SerializerMethodField()
    control_modifier = serializers.SerializerMethodField()
    fury_control_surrendered = serializers.SerializerMethodField()
    current_position = PositionSummarySerializer(read_only=True, allow_null=True)
    current_square = serializers.SerializerMethodField()
    aftermath = serializers.SerializerMethodField()
    reactions_used = serializers.SerializerMethodField(required=False)
    dodge_plan = serializers.SerializerMethodField()
    compulsion = serializers.SerializerMethodField()
    dig_deep = serializers.SerializerMethodField()
    conjure = serializers.SerializerMethodField()
    strike_weapons = serializers.SerializerMethodField()
    rally_eases = serializers.SerializerMethodField(
        help_text=(
            "The name of the place condition a Rally that lands on this fighter would ease "
            "by one level, when others can see it; else null."
        ),
    )

    class Meta:
        model = CombatParticipant
        list_serializer_class = _ParticipantListSerializer
        fields = [
            "id",
            "character_sheet_id",
            "character_name",
            "persona_id",
            "is_ready",
            "status",
            "health",
            "max_health",
            "character_status",
            "fatigue",
            "active_conditions",
            "audere_state",
            "thumbnail_url",
            "thumbnail_media_url",
            "escalation_level",
            "intensity_modifier",
            "control_modifier",
            "fury_control_surrendered",
            "current_position",
            "current_square",
            "aftermath",
            "reactions_used",
            "dodge_plan",
            "compulsion",
            "dig_deep",
            "conjure",
            "strike_weapons",
            "rally_eases",
        ]

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_rally_eases(self, obj: CombatParticipant) -> str | None:
        """The place condition a Rally on this fighter would move (#3771).

        The combat Rally moves the worse place condition. It is named only when others see
        it and its bearer knows of it, as the persona menu's Rally item lists conditions.
        """
        from world.magic.services.place_conditions import (  # noqa: PLC0415
            worst_place_instance,
        )

        character = obj.character_sheet.character
        instances = _context_active_conditions(character, self.context)
        if instances is None:
            instances = character.conditions.active()
        if not any(instance.condition.is_visible_to_others for instance in instances):
            return None
        eased = worst_place_instance(instances)
        if eased is None or not (eased.is_aware and eased.condition.is_visible_to_others):
            return None
        return condition_display_name(eased)

    @extend_schema_field(StrikeWeaponOptionSerializer(many=True, allow_null=True))
    def get_strike_weapons(self, obj: CombatParticipant) -> list[dict[str, Any]] | None:
        """What the viewer's own character can Strike with (#4858); None for anyone else."""
        if not self._is_viewers_own(obj):
            return None
        from world.combat.services import strike_weapon_options  # noqa: PLC0415
        from world.combat.services.declarations.strike import (  # noqa: PLC0415
            strike_skill_names,
            thrown_share,
        )
        from world.items.constants import GearArchetype  # noqa: PLC0415

        weapons = strike_weapon_options(obj.character_sheet.character)
        skills = strike_skill_names({weapon.check_type_name for weapon in weapons})
        share = (
            thrown_share(obj.character_sheet) if any(weapon.thrown for weapon in weapons) else None
        )
        return [
            {
                "item_instance_id": (
                    weapon.item_instance.pk if weapon.item_instance is not None else None
                ),
                "name": weapon.name,
                "gear_kind": GearArchetype(weapon.gear_archetype).label,
                "strike_skill": skills[weapon.check_type_name],
                "thrown": weapon.thrown,
                "damage_share": share if weapon.thrown else None,
            }
            for weapon in weapons
        ]

    def get_character_name(self, obj: CombatParticipant) -> str:
        """The persona name others know the fighter by: a disguise shows, the key never does."""
        persona = self._presented_persona(obj)
        return persona.name if persona is not None else obj.character_sheet.character.db_key

    def get_character_sheet_id(self, obj: CombatParticipant) -> int | None:
        """The sheet id, to its owner, staff and the GM only (#4802, Ruling 50).

        A sheet id beside a mask name would tie the mask to the character behind it, so
        every other viewer gets None; the same viewers who see the vitals see this.
        """
        return obj.character_sheet_id if self._can_view_vitals(obj) else None

    def get_is_ready(self, obj: CombatParticipant) -> bool:
        """Whether the fighter has made their choice this round; public, like the roster."""
        chosen = self.context.get("chosen_participant_ids")
        if chosen is None:
            chosen = _chosen_ids([obj])
        return obj.pk in chosen

    def get_persona_id(self, obj: CombatParticipant) -> int | None:
        """The presented persona's id: the face the room already sees, never the sheet."""
        persona = self._presented_persona(obj)
        return persona.pk if persona is not None else None

    def _presented_persona(self, obj: CombatParticipant) -> Persona | None:
        """The face the participant presents now (``active_persona_for_sheet``), or None.

        A list of participants reads every face in one batch into
        ``context["participant_personas"]`` (``_ParticipantListSerializer``); alone, this
        reads the one sheet.
        """
        personas = self.context.get("participant_personas")
        if personas is None:
            from world.scenes.services import personas_for_sheets  # noqa: PLC0415

            personas = personas_for_sheets([obj.character_sheet_id])
        return personas.get(obj.character_sheet_id)

    @extend_schema_field(DigDeepOfferSerializer(allow_null=True))
    def get_dig_deep(self, obj: CombatParticipant) -> dict[str, Any] | None:
        """What digging deep costs the viewer's own character (#4738); None for anyone else."""
        if not self._is_viewers_own(obj):
            return None
        from world.combat.services.encounter.config import get_strain_config  # noqa: PLC0415

        engagement = self._combat_engagement(obj)
        config = get_strain_config()
        return {
            "free_dig_deeps": engagement.free_dig_deeps if engagement is not None else 0,
            "fatigue_category": config.dig_deep_fatigue_category,
            "fatigue_cost": config.dig_deep_fatigue_cost,
            "dug_deep_this_round": engagement is not None
            and engagement.last_dug_deep_round == obj.encounter.round_number,
            "given_by": self._dig_deep_giver_name(engagement),
        }

    @extend_schema_field(ConjureFightOfferSerializer(allow_null=True))
    def get_conjure(self, obj: CombatParticipant) -> dict[str, Any] | None:
        """Her gift's substance she can conjure this round (#5018); None for anyone else,
        and None when she holds no gift with a substance."""
        if not self._is_viewers_own(obj):
            return None
        from world.magic.services.substance import conjure_offers  # noqa: PLC0415

        offers = conjure_offers(obj.character_sheet.character, lethal=obj.encounter.is_lethal)
        if not offers:
            return None
        engagement = self._combat_engagement(obj)
        return {
            "offers": ConjureOfferSerializer(offers, many=True).data,
            "conjured_this_round": engagement is not None
            and engagement.last_conjured_round == obj.encounter.round_number,
        }

    @staticmethod
    def _dig_deep_giver_name(engagement: CharacterEngagement | None) -> str | None:
        """The name others know the free dig deeps' giver by, or None."""
        if engagement is None or engagement.free_dig_deeps <= 0:
            return None
        giver_id = engagement.free_dig_deeps_given_by_id
        if giver_id is None:
            return None
        from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

        return persona_names_for_sheets([giver_id]).get(giver_id)

    @extend_schema_field(SquareSerializer(allow_null=True))
    def get_current_square(self, obj: CombatParticipant) -> dict[str, int] | None:
        return _square_payload(obj.character_sheet.character)

    @extend_schema_field(DodgePlanSerializer(allow_null=True))
    def get_dodge_plan(self, obj: CombatParticipant) -> dict[str, Any] | None:
        """The viewer's own dodge plan and choices (#4676); None for anyone else.

        Never shown to other players or to a GM: where she means to land shows only
        when it happens. None also when nothing she has lets her dodge.
        """
        if not self._is_viewers_own(obj):
            return None
        from world.combat.services.dodge_check_in import soulfray_check_in  # noqa: PLC0415
        from world.combat.services.reactions import (  # noqa: PLC0415
            dodge_cost_line,
            dodge_landing_options,
            dodge_sources,
            is_magic_source,
        )
        from world.magic.models import CharacterTechnique  # noqa: PLC0415

        sources = dodge_sources(obj)
        if not sources:
            return None
        default_ids = set(
            CharacterTechnique.objects.filter(
                character_id=obj.character_sheet_id, default_dodge=True
            ).values_list("technique_id", flat=True)
        )
        techniques = [
            {
                "id": source.technique_id,
                "name": source.name,
                "cost_line": dodge_cost_line(obj, source),
                "is_default": source.technique_id in default_ids,
            }
            for source in sources
            if source.technique_id is not None
        ]
        return {
            "enabled": obj.dodge_enabled,
            "has_magic": any(is_magic_source(obj, source) for source in sources),
            "landing_id": obj.dodge_landing_id,
            "options": [{"id": p.pk, "name": p.name} for p in dodge_landing_options(obj)],
            "cost_line": dodge_cost_line(obj, sources[0]),
            "techniques": techniques,
            "technique_id": sources[0].technique_id,
            "into_soulfray": obj.dodge_into_soulfray,
            "auto_pull": obj.auto_pull_defense,
            "auto_pull_tier": obj.defense_pull_tier,
            "soulfray_check_in": _warning_payload(soulfray_check_in(obj)),
        }

    @extend_schema_field(CompulsionSerializer(allow_null=True))
    def get_compulsion(self, obj: CombatParticipant) -> dict[str, Any] | None:
        """What the viewer's compulsion wants and costs (#4802); None for anyone else."""
        if not self._is_viewers_own(obj):
            return None
        from world.combat.compulsion import compulsion_summary  # noqa: PLC0415

        character = obj.character_sheet.character
        summary = compulsion_summary(obj, _context_active_conditions(character, self.context))
        return serialize_compulsion_summary(summary)

    def _is_viewers_own(self, obj: CombatParticipant) -> bool:
        """True when the requesting account plays this participant's character."""
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return False
        viewer_character_ids = self.context.get("viewer_character_ids")
        if viewer_character_ids is None:
            try:
                viewer_character_ids = request.user.played_character_sheet_ids
            except AttributeError:
                viewer_character_ids = frozenset()
            self.context["viewer_character_ids"] = viewer_character_ids
        return obj.character_sheet.character_id in viewer_character_ids

    def _reads_as_bearer(self, obj: CombatParticipant) -> bool:
        """True when the viewer sees this row as its own player and nothing more: not as
        staff or the encounter's GM.
        """
        if not self._is_viewers_own(obj):
            return False
        user = self.context["request"].user
        if user.is_staff:
            return False
        is_gm = self.context.get("is_gm")
        if is_gm is None:
            scene = obj.encounter.scene
            is_gm = scene.is_gm(user) if scene else False
        return not is_gm

    def _can_view_vitals(self, obj: CombatParticipant) -> bool:
        """Check if the requesting user can see this participant's vitals.

        Allowed for: staff, scene GMs, or the player who owns the character.
        """
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return False
        if request.user.is_staff:
            return True
        # Check if viewer owns this character. Reads the context entry
        # populated by EncounterDetailSerializer._build_serializer_context,
        # falling back to the Account-level cached property.
        viewer_character_ids = self.context.get("viewer_character_ids")
        if viewer_character_ids is None:
            try:
                viewer_character_ids = request.user.played_character_sheet_ids
            except AttributeError:
                viewer_character_ids = frozenset()
            self.context["viewer_character_ids"] = viewer_character_ids
        if obj.character_sheet.character_id in viewer_character_ids:
            return True
        # Check GM status — prefer cached value, fall back to model method
        is_gm = self.context.get("is_gm")
        if is_gm is None:
            encounter = obj.encounter
            is_gm = encounter.scene.is_gm(request.user) if encounter.scene else False
        return is_gm

    def get_reactions_used(self, obj: CombatParticipant) -> int | None:
        """Return spent reactions only to the owner, GM, or staff."""
        return obj.reactions_used if self._can_view_vitals(obj) else None

    def get_health(self, obj: CombatParticipant) -> int | None:
        """Return current health — only if viewer has permission."""
        if not self._can_view_vitals(obj):
            return None
        try:
            return obj.character_sheet.vitals.health
        except AttributeError:
            return None

    def get_max_health(self, obj: CombatParticipant) -> int | None:
        """Return max health — only if viewer has permission."""
        if not self._can_view_vitals(obj):
            return None
        try:
            return obj.character_sheet.vitals.max_health
        except AttributeError:
            return None

    def get_character_status(self, obj: CombatParticipant) -> str | None:
        """Return a coarse, read-only life status — only if viewer has permission.

        Derived at read time from life_state + active conditions + agency (there
        is no persisted status field anymore). "unknown" when the level row it reads is
        missing. The richer frontend status surface is tracked by #521/#522.
        """
        if not self._can_view_vitals(obj):
            return None
        from world.vitals.services import derive_status_for_a_page  # noqa: PLC0415

        try:
            character_sheet = obj.character_sheet
        except AttributeError:
            return None
        if character_sheet is None:
            return None
        # A level row nobody has authored makes the status unknown, not a 500 (#5350).
        return derive_status_for_a_page(
            character_sheet, source="the combat detail", context=self.context
        )

    def get_fatigue(self, obj: CombatParticipant) -> dict[str, dict[str, int]] | None:
        """Return the three fatigue pools (physical/social/mental).

        Each pool is ``{"current": N, "capacity": M}``. ``current`` reads the
        persisted ``FatiguePool`` row (0 when no row exists yet); ``capacity``
        is derived from the character's endurance stats via
        ``get_fatigue_capacities``. Gated by the same vitals-visibility rules as
        health/strain — outsiders get ``None``.

        The frontend's VitalPools component reads this to render fatigue bars
        (replacing the ``0/10`` placeholder). See #552.
        """
        if not self._can_view_vitals(obj):
            return None
        try:
            character_sheet = obj.character_sheet
        except AttributeError:
            return None
        if character_sheet is None:
            return None

        # Read the prefetched OneToOne (select_related on the viewset queryset)
        # exactly once — no per-category re-query. None when no row exists yet.
        fatigue_pool = character_sheet.fatigue_or_none
        capacities = get_fatigue_capacities(character_sheet)
        pools: dict[str, dict[str, int]] = {}
        for category in ActionCategory:
            current = fatigue_pool.get_current(category.value) if fatigue_pool else 0
            pools[category.value] = {
                "current": current,
                "capacity": capacities[category.value],
            }
        return pools

    def get_active_conditions(self, obj: CombatParticipant) -> list[dict[str, Any]]:
        """Active conditions on this participant's character ObjectDB.

        Public conditions (``is_visible_to_others=True``) are shown to
        everyone; hidden conditions only to the character's owner, GMs, or
        staff — reusing the same ownership gate as vitals
        (``_can_view_vitals``). The owner is not shown one the character does not
        know of (``_reads_as_bearer``). Ordered by ``display_priority`` (highest
        first). No conditions → ``[]``.
        """
        try:
            character_sheet = obj.character_sheet
        except AttributeError:
            return []
        if character_sheet is None:
            return []
        return _serialize_active_conditions(
            character_sheet.character,
            can_view_hidden=self._can_view_vitals(obj),
            context=self.context,
            encounter=obj.encounter,
            hide_unaware=self._reads_as_bearer(obj),
        )

    @extend_schema_field(serializers.ChoiceField(choices=AudereCeremony.choices, allow_null=True))
    def get_audere_state(self, obj: CombatParticipant) -> str | None:
        """Which Audere ceremony the participant's character is in, if any (#4739)."""
        character_sheet = obj.character_sheet
        if character_sheet is None:
            return None
        return _audere_state(
            character_sheet.character,
            can_view_hidden=self._can_view_vitals(obj),
            context=self.context,
        )

    def _combat_engagement(self, obj: CombatParticipant) -> CharacterEngagement | None:
        """Resolve the participant's COMBAT CharacterEngagement, if any.

        Delegates to ``world.combat.services.active_combat_engagement_for``
        (#3573), which reads the reverse OneToOne accessor
        (``character.engagement``) rather than a fresh ``.filter()`` - the
        descriptor caches the result (even the no-row case) on the
        identity-mapped ObjectDB instance, so the three escalation fields
        share at most one query per character and the warm API path pays
        zero (no prefetch machinery; the idmapper is the cache layer).

        A participant whose ``character_sheet`` descriptor raises (bare or
        partially-constructed row) resolves to None here, before delegating.
        """
        from world.combat.services import active_combat_engagement_for  # noqa: PLC0415

        try:
            character = obj.character_sheet.character
        except AttributeError:
            return None
        return active_combat_engagement_for(character)

    def get_escalation_level(self, obj: CombatParticipant) -> int | None:
        """Escalation pressure on this combatant — public dramatic state."""
        engagement = self._combat_engagement(obj)
        return engagement.escalation_level if engagement else None

    @staticmethod
    def _any_engagement(obj: CombatParticipant) -> CharacterEngagement | None:
        """The participant's engagement whatever its type (#4738).

        The Pressure figures read this: a fight that starts while she holds a challenge
        or mission engagement runs on that row, and Fury's trade lands there.
        """
        from world.combat.services import engagement_of_any_type_for  # noqa: PLC0415

        try:
            character = obj.character_sheet.character
        except AttributeError:
            return None
        return engagement_of_any_type_for(character)

    def get_intensity_modifier(self, obj: CombatParticipant) -> int | None:
        """Her own process-derived intensity and the fight's, whatever her engagement's type."""
        engagement = self._any_engagement(obj)
        return engagement.intensity if engagement else None

    def get_control_modifier(self, obj: CombatParticipant) -> int | None:
        """Process-derived control bonus from her engagement, whatever its type."""
        engagement = self._any_engagement(obj)
        return engagement.control_modifier if engagement else None

    def get_fury_control_surrendered(self, obj: CombatParticipant) -> int | None:
        """Control surrendered to Fury in her engagement so far, whatever its type (#4738)."""
        engagement = self._any_engagement(obj)
        return engagement.fury_control_surrendered if engagement else None

    def get_thumbnail_url(self, obj: CombatParticipant) -> str | None:
        """Direct portrait URL via the presented persona (mirrors OpponentSerializer).

        ``persona_face_url`` of the presented persona (the placeholder for a mask, ``""`` for a
        true face with none); ``None`` when the character has no persona. A mask shows its own
        portrait, never the true face (#4802). Portrait is public identity, so it is not gated
        by ``_can_view_vitals``.
        """
        persona = self._presented_persona(obj)
        return None if persona is None else persona_face_url(persona)

    def get_thumbnail_media_url(self, obj: CombatParticipant) -> str | None:
        """Media portrait URL, dynamically resolved (#2196).

        Uses ``resolve_thumbnail()`` with the presented persona (#4802).
        ``None`` when there is no persona.
        """
        from world.conditions.thumbnail_services import resolve_thumbnail  # noqa: PLC0415

        persona = self._presented_persona(obj)
        if persona is None:
            return None
        character = obj.character_sheet.character
        # #2196: use the view's per-request conditions dict to avoid N+1 when
        # serializing multiple participants; None outside the viewset.
        cached_conditions = _context_active_conditions(character, self.context)
        return resolve_thumbnail(character, persona=persona, cached_conditions=cached_conditions)

    def _can_view_secret_aftermath(self, encounter: CombatEncounter) -> bool:
        request = self.context.get("request")
        is_gm = self.context.get("is_gm")
        if is_gm is None:
            is_gm = encounter.scene.is_gm(request.user) if encounter.scene else False
        return bool(is_gm or (request is not None and request.user.is_staff))

    @extend_schema_field(AftermathDigestSerializer(allow_null=True))
    def get_aftermath(self, obj: CombatParticipant) -> dict[str, Any] | None:
        """What the fight changed for this participant (#3551).

        Only on a COMPLETED encounter, only for the owner, scene GM, or staff;
        None otherwise.
        """
        encounter = obj.encounter
        if encounter.status != RoundStatus.COMPLETED or encounter.completed_at is None:
            return None
        if not self._can_view_vitals(obj):
            return None

        from world.combat.aftermath import build_aftermath_digest  # noqa: PLC0415
        from world.combat.objective_branches import objective_snapshot  # noqa: PLC0415

        digest = build_aftermath_digest(encounter, obj)

        is_gm_or_staff = self._can_view_secret_aftermath(encounter)
        beat = None
        if digest.beat_completion is not None and (digest.beat_visible_to_player or is_gm_or_staff):
            completion = digest.beat_completion
            beat = {
                "outcome": completion.outcome,
                "tier_name": completion.outcome_tier.name if completion.outcome_tier_id else None,
                "resolution_text": completion.beat.player_resolution_text,
            }

        conditions = digest.conditions
        if self._reads_as_bearer(obj):
            conditions = [instance for instance in conditions if instance.is_aware]

        consequence = None
        if digest.consequence is not None:
            consequence = ConsequenceOutcomeSerializer(
                digest.consequence, context=self.context
            ).data

        return {
            "outcome": digest.outcome,
            "consequence": consequence,
            "conditions": ConditionInstanceSerializer(
                conditions, many=True, context=self.context
            ).data,
            "legend": [
                {
                    "title": entry.title,
                    "description": entry.description,
                    "base_value": entry.base_value,
                    "recognition": digest.legend_recognitions.get(entry.pk, []),
                }
                for entry in digest.legend_entries
            ],
            "beat": beat,
            "objective": objective_snapshot(encounter, include_secret=True)
            if is_gm_or_staff
            else digest.objective,
            "peril_round_active": digest.peril_round_active,
            "won_over": WonOverRowSerializer(digest.won_over, many=True, context=self.context).data,
        }


class RoundActionSerializer(serializers.ModelSerializer):
    """Read serializer for declared actions."""

    participant_name = serializers.SerializerMethodField()
    volatile_object_target = serializers.SerializerMethodField()
    volatile_object_target_persona_id = serializers.SerializerMethodField()

    class Meta:
        model = CombatRoundAction
        fields = [
            "id",
            "participant",
            "participant_name",
            "round_number",
            "focused_category",
            "effort_level",
            "focused_action",
            "focused_opponent_target",
            "focused_ally_target",
            # #5436: the ally's wound a declared heal names, so the picker re-selects it.
            "focused_wound",
            # #3771: a declared Rally is this ally beside the round's action, never a maneuver.
            "rally_target",
            "physical_passive",
            "social_passive",
            "mental_passive",
            "combo_upgrade",
            "is_ready",
            "maneuver",
            "item_instance",
            "strike_thrown",
            "cast_destination",
            "cast_position_a",
            "cast_position_b",
            # #4154: the volatile object a declared cast is aimed at (an ObjectDB pk), or the
            # face when that number would say who is under it (#5403).
            "volatile_object_target",
            "volatile_object_target_persona_id",
        ]

    # ---------------------------------------------------------------------------
    # Clash state serializer (for EncounterDetailSerializer.clashes)
    # ---------------------------------------------------------------------------

    def get_participant_name(self, obj: CombatRoundAction) -> str:
        """The name of the face the declaring fighter wears (#5403)."""
        return worn_name(obj.participant.character_sheet)

    def _volatile_target_ids(self, obj: CombatRoundAction) -> tuple[int | None, int | None]:
        target = volatile_target_of(obj)
        return (None, None) if target is None else _web_target_ids(self.context, target)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_volatile_object_target(self, obj: CombatRoundAction) -> int | None:
        return self._volatile_target_ids(obj)[0]

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_volatile_object_target_persona_id(self, obj: CombatRoundAction) -> int | None:
        return self._volatile_target_ids(obj)[1]


class ClashContributorSerializer(serializers.Serializer):
    """Schema-only shape of get_contributors rows on ClashStateSerializer.

    Never instantiated for serialization — exists so drf-spectacular emits a
    concrete component instead of {[key: string]: unknown} (#2423). Mirrors
    the frontend ``ClashContributor`` interface (combat/types.ts).
    """

    participant_id = serializers.IntegerField(allow_null=True)
    character_name = serializers.CharField()
    action_slot = serializers.CharField()
    progress_delta = serializers.IntegerField()
    anima = serializers.IntegerField()


class ClashStateSerializer(serializers.ModelSerializer):
    """Compact read serializer for an active Clash, surfaced on EncounterDetail.

    Exposes the fields needed by the frontend ActiveState rail section:
    - id, flavor, status, progress, pc_win_threshold, npc_win_threshold
    - npc_opponent_id (for labelling the clash target)
    - contributors: per-PC contribution rollup (latest round)
    - side_favored: "PC" / "NPC" / "EVEN" computed from progress vs thresholds.
    """

    contributors = serializers.SerializerMethodField()
    side_favored = serializers.SerializerMethodField()
    meter = serializers.SerializerMethodField()

    @extend_schema_field(ChallengeMeterSerializer(allow_null=True))
    def get_meter(self, obj: Clash) -> dict | None:
        from world.combat.clash_meters import projection  # noqa: PLC0415

        return projection(obj)

    def to_representation(self, instance: Clash) -> dict:
        data = super().to_representation(instance)
        if instance.rampart_id or instance.grip_id:
            if data["meter"] is None:
                data.update(progress=0, pc_win_threshold=0, side_favored="EVEN", contributors=[])
            else:
                data.update(progress=data["meter"]["value"], pc_win_threshold=data["meter"]["high"])
        return data

    class Meta:
        model = Clash
        fields = [
            "id",
            "flavor",
            "status",
            "progress",
            "pc_win_threshold",
            "npc_win_threshold",
            "npc_opponent",
            "contributors",
            "side_favored",
            "meter",
        ]
        # This serializer is read-only (constructed directly for output, never bound
        # to request data — see get_clashes below), but ModelSerializer infers
        # `required=False` from the model's `default=`/`null=True` on `status`,
        # `progress`, and `npc_win_threshold`. Every response always includes them
        # (drf-spectacular otherwise marks them optional, which surfaces as `?` on
        # the generated frontend type even though the field is never actually
        # missing — #2423 follow-up, caught by dropping the `as unknown as` casts).
        extra_kwargs = {
            "status": {"required": True},
            "progress": {"required": True},
            "npc_win_threshold": {"required": True},
        }

    @extend_schema_field(ClashContributorSerializer(many=True))
    def get_contributors(self, obj: Clash) -> list[dict[str, object]]:
        """Per-PC contribution rollup across all rounds of the clash.

        Sums each contributor's progress_delta + anima_committed. Returns
        a list of dicts shaped for the frontend ActiveState card:
            {participant_id, character_name, action_slot, progress_delta, anima}

        ``participant_id`` is the contributor's seat in the encounter, the id the roster
        rows carry; the sheet id is never sent, since it would tie a mask to the real
        character for every other viewer (#4802, Ruling 49).

        What hidden magic added, whoever added it, is one row named "Someone" with no
        ``participant_id`` for a viewer who may not read that contribution's own row in the
        scene log (#5659, ``_unnamed_contributions``).

        """
        from collections import defaultdict  # noqa: PLC0415

        from world.scenes.services import persona_names_for_sheets  # noqa: PLC0415

        totals: dict[int | None, dict[str, object]] = defaultdict(
            lambda: {
                "participant_id": None,
                "character_name": "",
                "action_slot": "",
                "progress_delta": 0,
                "anima": 0,
            }
        )

        contributions = self._contributions_in_order(obj)
        # The face each contributor wears, never the key (#4802): the encounter hands the
        # roster's names over in context; alone, they are read once for the clash.
        sheet_ids = {c.character_id for c in contributions if c.character_id}
        names = self.context.get("participant_names")
        if names is None:
            names = persona_names_for_sheets(sheet_ids)
        seats = self.context.get("participant_ids")
        if seats is None:
            seats = dict(
                CombatParticipant.objects.filter(
                    encounter_id=obj.encounter_id, character_sheet_id__in=sheet_ids
                ).values_list("character_sheet_id", "pk")
            )
        unnamed = self._unnamed_contributions(contributions)
        for c in contributions:
            if c.pk in unnamed:
                bucket = totals[None]
                bucket["character_name"] = self.UNNAMED_CONTRIBUTOR
            else:
                bucket = totals[c.character_id]
                bucket["participant_id"] = seats.get(c.character_id)
                bucket["character_name"] = (
                    names.get(c.character_id, c.character.character.db_key)
                    if c.character_id
                    else ""
                )
            # Most-recent action_slot wins (each round may use a different slot).
            bucket["action_slot"] = c.action_slot
            bucket["progress_delta"] = int(bucket["progress_delta"]) + c.progress_delta
            bucket["anima"] = int(bucket["anima"]) + c.anima_committed
        return list(totals.values())

    @staticmethod
    def _contributions_in_order(clash: Clash) -> list[ClashContribution]:
        """Every contribution of the clash, round by round.

        Reads ``cached_rounds`` / ``cached_contributions`` when the EncounterCombatHandler
        prefetch is in play and queries otherwise.
        """
        if hasattr(clash, "cached_rounds"):
            rounds = clash.cached_rounds
        else:
            from world.combat.models import ClashContribution  # noqa: PLC0415

            rounds = clash.rounds.all().prefetch_related(
                Prefetch(
                    "contributions",
                    queryset=ClashContribution.objects.select_related("character", "technique"),
                    to_attr="cached_contributions",
                ),
            )
        contributions: list[ClashContribution] = []
        for clash_round in rounds:
            if hasattr(clash_round, "cached_contributions"):
                contributions.extend(clash_round.cached_contributions)
            else:
                contributions.extend(
                    clash_round.contributions.select_related("character", "technique")
                )
        return contributions

    #: What the panel calls whoever pushed hidden magic, to a viewer who missed it (#5659).
    UNNAMED_CONTRIBUTOR = "Someone"

    def _unnamed_contributions(self, contributions: list[ClashContribution]) -> set[int]:
        """The pks of the contributions this viewer may not put a name to (#5659).

        A hidden contribution's stored row is readable by those who noticed it, so the panel
        names whoever the scene log names. With no stored row (an ephemeral fight) one that
        could have been hidden is named to its own player, the GM and staff alone.
        """
        from world.magic.services.cast_observation import cast_could_be_hidden  # noqa: PLC0415
        from world.scenes.models import Interaction  # noqa: PLC0415

        rows = Interaction.objects.filter(
            pk__in={c.interaction_id for c in contributions if c.interaction_id is not None}
        )
        hidden = set(
            rows.exclude(visibility=InteractionVisibility.DEFAULT).values_list("pk", flat=True)
        )
        request = self.context.get("request")
        viewer = request.user if request is not None else None
        if hidden:
            # A hidden row reaches its receivers by account, so no persona ids are needed.
            hidden -= set(
                Interaction.objects.filter(pk__in=hidden)
                .readable_by(viewer)
                .values_list("pk", flat=True)
            )
        sees_all = self.context.get("is_gm") or (viewer is not None and viewer.is_staff)
        own = self.context.get("viewer_character_ids") or frozenset()
        return {
            c.pk
            for c in contributions
            if c.interaction_id in hidden
            or (
                c.interaction_id is None
                and c.technique is not None
                and not sees_all
                and c.character_id not in own
                and cast_could_be_hidden(c.character.character, c.technique)
            )
        }

    # Side-favored values surfaced to the frontend.
    SIDE_FAVORED_PC = "PC"
    SIDE_FAVORED_NPC = "NPC"
    SIDE_FAVORED_EVEN = "EVEN"

    def get_side_favored(self, obj: Clash) -> str:
        """PC / NPC / EVEN — computed from current progress vs thresholds.

        Heuristic: a side is "favored" when progress is past 75% of that side's
        win threshold. Else "EVEN."
        """
        pc_threshold = obj.pc_win_threshold or 0
        npc_threshold = obj.npc_win_threshold

        if pc_threshold > 0 and obj.progress >= pc_threshold * 0.75:
            return self.SIDE_FAVORED_PC
        if npc_threshold is not None and obj.progress <= npc_threshold * 0.75:
            return self.SIDE_FAVORED_NPC
        return self.SIDE_FAVORED_EVEN


# ---------------------------------------------------------------------------
# Duel-identity nested serializer
# ---------------------------------------------------------------------------


class DuelWinnerSerializer(serializers.Serializer):
    """Lightweight identity for a duel winner: the face worn, and the sheet if linkable."""

    id = serializers.SerializerMethodField()
    name = serializers.SerializerMethodField()

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_id(self, obj: CharacterSheet) -> int | None:
        return sheet_id_for_viewer(
            self.context.get("view"), sheet_id=obj.pk, face=worn_persona_of_sheet(obj)
        )

    def get_name(self, obj: object) -> str:
        """The name of the face ``obj`` (a CharacterSheet) wears."""
        # Import at runtime so spectacular can resolve the annotation
        # without a NameError (see reference-typechecking-annotation-breaks-spectacular).
        from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

        if isinstance(obj, CharacterSheet):
            return worn_name(obj)
        return ""


# ---------------------------------------------------------------------------
# DuelChallenge serializer
# ---------------------------------------------------------------------------


class _DuelParticipantIdentitySerializer(serializers.Serializer):
    """Compact identity for one side of a DuelChallenge (CharacterSheet id + face name).

    ``id`` is null unless the viewer may link the face to its character (#5403).
    """

    id = serializers.IntegerField(allow_null=True, read_only=True)
    name = serializers.CharField(read_only=True)


class DuelChallengeSerializer(serializers.ModelSerializer):
    """Read serializer for the DuelChallenge pending-challenge inbox.

    Exposes challenger/challenged identities (id + name), status, timestamps,
    and the resulting_encounter FK PK. Intended for a player's incoming or
    outgoing challenge list.

    N+1-safe when the queryset uses ``select_related("challenger_sheet__character",
    "challenged_sheet__character")``.

    ``is_lethal``/``opponent_name``/``opponent_tier`` (#3068): a GM-initiated
    lethal challenge has no PC challenger — ``challenger`` renders ``null`` for
    those rows (DRF's default None-attribute handling), so the frontend reads
    ``opponent_name`` instead whenever ``is_lethal`` is true.
    """

    challenger = serializers.SerializerMethodField()
    challenged = serializers.SerializerMethodField()

    class Meta:
        model = DuelChallenge
        fields = [
            "id",
            "challenger",
            "challenged",
            "status",
            "is_lethal",
            "opponent_name",
            "opponent_tier",
            "created_at",
            "resolved_at",
            "resulting_encounter",
        ]
        read_only_fields = fields

    # allow_null=True (#3068): challenger_sheet is null for a GM-initiated lethal
    # challenge, so the OpenAPI schema (and the TS type) says `| null`.
    @extend_schema_field(_DuelParticipantIdentitySerializer(allow_null=True))
    def get_challenger(self, obj: DuelChallenge) -> dict[str, object] | None:
        if obj.challenger_sheet_id is None:
            return None
        return self._duellist(obj.challenger_sheet, obj.challenger_persona)

    @extend_schema_field(_DuelParticipantIdentitySerializer())
    def get_challenged(self, obj: DuelChallenge) -> dict[str, object]:
        return self._duellist(obj.challenged_sheet, obj.challenged_persona)

    def _duellist(self, sheet: CharacterSheet, face: Persona | None) -> dict[str, object]:
        """The face the challenge was made with (#5403), never whoever it turns out to be.

        A row with no stored face (made before it was recorded) reads the face worn now.
        """
        face = face or worn_persona_of_sheet(sheet)
        sheet_id = sheet_id_for_viewer(self.context.get("view"), sheet_id=sheet.pk, face=face)
        return {"id": sheet_id, "name": face.name if face is not None else sheet.character.db_key}


class ThreatPoolSerializer(serializers.ModelSerializer):
    """Read serializer for the ThreatPool catalog (#3067).

    ThreatPool is authored content (a named NPC move-set — e.g. "Goblin
    Raiders"), never a per-encounter/per-scene row, so this is a flat
    id/name/description listing for the GM's add-opponent picker — no
    encounter-scoped fields to compute.
    """

    class Meta:
        model = ThreatPool
        fields = ["id", "name", "description"]
        read_only_fields = fields


class CreatureTemplateSerializer(serializers.ModelSerializer):
    """Read-only bestiary catalog listing for the GM spawn-from-template picker (#3424).

    Deliberately thin — no phase/break-bar internals (leak table in the #3424
    spec: a player reading this payload would learn boss-phase mechanics and
    weakness windows ahead of Consider/weakness-research discovery). ``has_phases``
    only signals presence, never the phase count or triggers.
    """

    has_phases = serializers.SerializerMethodField()
    threat_pool_name = serializers.SerializerMethodField()

    class Meta:
        model = CreatureTemplate
        fields = ["id", "name", "tier", "description", "has_phases", "threat_pool_name"]
        read_only_fields = fields

    def get_has_phases(self, obj: CreatureTemplate) -> bool:
        # The ViewSet's Prefetch(to_attr="cached_phase_templates") fills this for
        # a whole page of rows, so there is no .exists() per row.
        return len(obj.cached_phase_templates) > 0

    def get_threat_pool_name(self, obj: CreatureTemplate) -> str | None:
        return obj.threat_pool.name if obj.threat_pool_id else None


class EscalationCurveSerializer(serializers.ModelSerializer):
    """Read-only escalation curve catalog row for the GM settings picker (#3552).

    GM-gated at the viewset (curve names and descriptions are authored
    encounter design, the same reasoning as the bestiary catalog, #3424).
    """

    class Meta:
        model = EscalationCurve
        fields = ["id", "name", "description", "start_round"]
        read_only_fields = fields


# ---------------------------------------------------------------------------
# List and detail serializers
# ---------------------------------------------------------------------------


class EncounterListSerializer(serializers.ModelSerializer):
    """Lightweight listing serializer for combat encounters."""

    participant_count = serializers.SerializerMethodField()
    opponent_count = serializers.SerializerMethodField()
    # Declared explicitly so the generated OpenAPI type admits the pre-completion
    # blank value the API serves until the encounter completes (#959).
    outcome = serializers.ChoiceField(
        choices=EncounterOutcome.choices, allow_blank=True, read_only=True
    )

    class Meta:
        model = CombatEncounter
        fields = [
            "id",
            "scene",
            "encounter_type",
            "status",
            "outcome",
            "completed_at",
            "round_number",
            "pace_mode",
            "pace_timer_minutes",
            "is_paused",
            "participant_count",
            "opponent_count",
        ]
        extra_kwargs = {
            "completed_at": {"read_only": True},
        }

    def get_participant_count(self, obj: CombatEncounter) -> int:
        """Return participant count, from the cached payload list."""
        return len(obj.participants_cached)

    def get_opponent_count(self, obj: CombatEncounter) -> int:
        """Return opponent count, from the cached payload list."""
        return len(obj.opponents_cached)


class VolatileObjectSerializer(serializers.Serializer):
    """A detonatable object in the encounter room, for the redirect destination picker (#2210)."""

    # Null for a character whose number would say who is under the face (#5403);
    # ``persona_id``, set for every character, names that one.
    id = serializers.IntegerField(read_only=True, allow_null=True)
    persona_id = serializers.IntegerField(read_only=True, allow_null=True)
    name = serializers.CharField(read_only=True)
    position_id = serializers.IntegerField(read_only=True, allow_null=True)
    position_name = serializers.CharField(read_only=True, allow_null=True)
    # The Property's short description (#4154), shown beside the object on the combat screen.
    description = serializers.CharField(read_only=True)
    # Who setting it off would catch (#4154): the presented names of the active enemies at its
    # spot, the same names the combat list shows. Empty when no enemy is there.
    caught_names = serializers.ListField(child=serializers.CharField(), read_only=True)


class DeclaredSetOffSerializer(serializers.Serializer):
    """The volatile object the viewer's own declared challenge is aimed at (#4154)."""

    object_id = serializers.IntegerField(read_only=True, allow_null=True)
    persona_id = serializers.IntegerField(read_only=True, allow_null=True)
    object_name = serializers.CharField(read_only=True)


class CombatMarkSerializer(serializers.Serializer):
    """Schema-only shape of get_marks rows on EncounterDetailSerializer (#4603).

    Never instantiated for serialization - exists so drf-spectacular emits a
    concrete component instead of {[key: string]: unknown}, mirroring
    EngagementLockSerializer below. Field shape matches the dict ``get_marks``
    builds verbatim.
    """

    id = serializers.IntegerField()
    participant_id = serializers.IntegerField()
    opponent_id = serializers.IntegerField()
    round_number = serializers.IntegerField()


class EngagementLockSerializer(serializers.Serializer):
    """Schema-only shape of get_engagement_locks rows on EncounterDetailSerializer (#3386).

    Never instantiated for serialization — exists so drf-spectacular emits a
    concrete component instead of {[key: string]: unknown}, mirroring
    ClashContributorSerializer above. Field shape matches the dict
    ``get_engagement_locks`` builds verbatim.
    """

    id = serializers.IntegerField()
    opponent_id = serializers.IntegerField()
    participant_id = serializers.IntegerField()
    status = serializers.CharField()
    initiated_by = serializers.CharField()
    started_round = serializers.IntegerField()


class PendingAttackSerializer(serializers.Serializer):
    """Schema-only shape of get_pending_attacks rows on EncounterDetailSerializer (#3572).

    Never instantiated for serialization (same idiom as EngagementLockSerializer):
    exists so drf-spectacular emits a concrete component. Threat-entry internals
    (damage, defense check, cooldown) are deliberately absent; the row carries only
    what the telegraph already announced plus the downgrade state.
    """

    id = serializers.IntegerField()
    opponent_id = serializers.IntegerField()
    opponent_name = serializers.CharField()
    target_participant_id = serializers.IntegerField(allow_null=True)
    target_name = serializers.CharField(allow_null=True)
    declared_round = serializers.IntegerField()
    resolves_round = serializers.IntegerField()
    rounds_until_landing = serializers.IntegerField()
    downgrades = serializers.IntegerField()
    called_out = serializers.BooleanField()
    damage_scale = serializers.FloatField()
    cancelled = serializers.BooleanField()
    attack_name = serializers.CharField()
    covered_position_id = serializers.IntegerField(allow_null=True)
    covered_position_name = serializers.CharField(allow_null=True)


class PendingSelectionOptionSerializer(serializers.Serializer):
    """A safe, authored choice shown only to its owning participant."""

    id = serializers.CharField()
    label = serializers.CharField()
    description = serializers.CharField(allow_blank=True)


class PendingSelectionSerializer(serializers.Serializer):
    """Read shape for a deferred specialist choice (#3915)."""

    id = serializers.IntegerField()
    participant_id = serializers.IntegerField()
    selection_type = serializers.CharField()
    options = PendingSelectionOptionSerializer(many=True, source="options_json")
    selected_option_id = serializers.CharField(allow_null=True)
    target_opponent_id = serializers.IntegerField(allow_null=True)
    target_opponent_name = serializers.CharField(allow_null=True)
    created_at = serializers.DateTimeField()
    resolved = serializers.BooleanField(source="is_resolved")


class SustainedActionSerializer(serializers.Serializer):
    """Observable countdown and erosion for a multi-round commitment."""

    id = serializers.IntegerField()
    participant_id = serializers.IntegerField()
    participant_name = serializers.CharField()
    kind = serializers.CharField(source="sustained_kind")
    subject = serializers.CharField(source="subject_name")
    declared_round = serializers.IntegerField()
    resolves_round = serializers.IntegerField()
    rounds_until_resolution = serializers.IntegerField()
    downgrades = serializers.IntegerField()
    broken = serializers.BooleanField()


class ProtectionCommitmentSerializer(serializers.Serializer):
    """Public ally-protection declaration, without private action details."""

    participant_id = serializers.IntegerField()
    participant_name = serializers.CharField()
    maneuver = serializers.CharField()
    protected_participant_id = serializers.IntegerField(allow_null=True)
    protected_participant_name = serializers.CharField(allow_null=True)


class CompanionOrderSummarySerializer(serializers.Serializer):
    """Current-round companion directive exposed on an encounter read."""

    companion_id = serializers.IntegerField()
    companion_name = serializers.CharField()
    order_kind = serializers.CharField()
    target_opponent_id = serializers.IntegerField(allow_null=True)
    defending_participant_id = serializers.IntegerField(allow_null=True)


class SurgeBeatSerializer(serializers.Serializer):
    """Shape of one dramatic-surge beat in a round payload (#2013, #4737); read-only.

    Everyone gets ``id`` and ``narration``. The rest appear only for the surged
    participant's owner, GMs and staff, and the roll fields only for a rolled surge.
    """

    id = serializers.IntegerField()
    narration = serializers.CharField()
    trigger_kind = serializers.CharField(required=False)
    amount = serializers.IntegerField(required=False)
    participant = serializers.IntegerField(required=False)
    outcome = serializers.CharField(required=False, help_text="Name of the roll's outcome.")
    potency = serializers.IntegerField(
        required=False, allow_null=True, help_text="What the roll was made against, if anything."
    )
    control_change = serializers.IntegerField(required=False)
    condition = serializers.CharField(
        required=False,
        allow_null=True,
        help_text="Name of the condition the surge actually applied.",
    )
    roll = serializers.CharField(
        required=False,
        help_text="The roll caption the surged player was shown, e.g. "
        "'[Composure · Hard (-1)] · Partial · Intensity +5'.",
    )
    cause = serializers.CharField(
        required=False,
        help_text="What caused the surge, e.g. 'Mira taunts Tomas.'. Only the surged player, "
        "GMs and staff get it; everyone else reads the generic narration.",
    )


def _surge_roll_fields(records: Sequence[DramaticSurgeRecord]) -> dict[int, dict[str, Any]]:
    """The roll fields of each rolled surge record, keyed by record pk (#4737).

    A record with no ``outcome`` (a kind that is not rolled) has no entry. The outcome,
    potency, control change, amount and the condition the surge applied all come from the
    record, so a later retune of the band changes none of them. The ``roll`` line is the
    shared ``roll_line`` over those and the check type name of the surge tuning authored for
    the record's kind; with that tuning gone there is no ``roll``. One query however many
    records, none when no record is rolled.
    """
    from world.combat.surge_rolls import roll_line  # noqa: PLC0415

    rolled = [record for record in records if record.outcome is not None]
    if not rolled:
        return {}
    tunings = {
        tuning.trigger_kind: tuning
        for tuning in SurgeTuning.objects.select_related("check_type").filter(
            trigger_kind__in={record.trigger_kind for record in rolled}
        )
    }
    fields: dict[int, dict[str, Any]] = {}
    for record in rolled:
        outcome = record.outcome
        condition_name = record.condition.name if record.condition is not None else None
        entry: dict[str, Any] = {
            "outcome": outcome.name,
            "potency": record.potency,
            "control_change": record.control_change,
            "condition": condition_name,
        }
        tuning = tunings.get(record.trigger_kind)
        if tuning is not None:
            entry["roll"] = roll_line(
                check_type=tuning.check_type,
                trigger_kind=record.trigger_kind,
                outcome=outcome,
                amount=record.amount,
                control_change=record.control_change,
                condition_name=condition_name or "",
                vow_scaling=record.vow_scaling,
                rank_gap=record.rank_gap,
            )
        fields[record.pk] = entry
    return fields


class EncounterDetailSerializer(serializers.ModelSerializer):
    """Full encounter state with covenant-filtered action visibility."""

    participants = ParticipantSerializer(
        many=True,
        read_only=True,
        source="participants_cached",
    )
    opponents = OpponentSerializer(
        many=True,
        read_only=True,
        source="opponents_cached",
    )
    current_round_actions = serializers.SerializerMethodField()
    surge_beats = serializers.SerializerMethodField()
    is_participant = serializers.SerializerMethodField()
    may_join_after_attack = serializers.SerializerMethodField()
    is_gm = serializers.SerializerMethodField()
    clashes = serializers.SerializerMethodField()
    engagement_locks = serializers.SerializerMethodField()
    marks = serializers.SerializerMethodField()
    pending_attacks = serializers.SerializerMethodField()
    companion_orders = serializers.SerializerMethodField()
    resolution_order = serializers.SerializerMethodField()
    position_adjacency = serializers.SerializerMethodField()
    position_nodes = serializers.SerializerMethodField()
    position_edges = serializers.SerializerMethodField()
    held_positions = serializers.SerializerMethodField()
    declared_set_off = serializers.SerializerMethodField()
    volatile_objects = serializers.SerializerMethodField()
    objective = serializers.SerializerMethodField(required=False)
    pending_selections = serializers.SerializerMethodField(required=False)
    sustained_actions = serializers.SerializerMethodField(required=False)
    protection_commitments = serializers.SerializerMethodField(required=False)
    standoff = serializers.SerializerMethodField()
    gm_standoff = serializers.SerializerMethodField()
    gm_climax = serializers.SerializerMethodField()
    standoff_summary = serializers.SerializerMethodField()
    escalation_curve = serializers.PrimaryKeyRelatedField(
        queryset=EscalationCurve.objects.all(),
        required=False,
        allow_null=True,
    )
    # The GM's pick or the suggested curve. null = the fight has neither; tick_narration "" =
    # a curve with no narration authored.
    escalation_curve_name = serializers.SerializerMethodField()
    escalation_start_round = serializers.SerializerMethodField()
    escalation_tick_narration = serializers.SerializerMethodField()
    forced_escape = serializers.BooleanField(read_only=True)
    # Declared explicitly so the generated OpenAPI type admits the pre-completion
    # blank value the API serves until the encounter completes (#959).
    outcome = serializers.ChoiceField(
        choices=EncounterOutcome.choices, allow_blank=True, read_only=True
    )
    # Duel fields — derived / FK; no additional queries when the viewset queryset
    # uses select_related("duel_winner__character").
    waiting_for = serializers.SerializerMethodField()
    other_duelist_away = serializers.SerializerMethodField()
    is_lethal = serializers.BooleanField(read_only=True)
    duel_winner = DuelWinnerSerializer(read_only=True, allow_null=True)

    class Meta:
        model = CombatEncounter
        fields = [
            "id",
            "scene",
            "room",
            "encounter_type",
            "status",
            "outcome",
            "completed_at",
            "round_number",
            "risk_level",
            "stakes_level",
            "pace_mode",
            "pace_timer_minutes",
            "is_paused",
            "waiting_for",
            "other_duelist_away",
            "round_started_at",
            "created_at",
            "participants",
            "opponents",
            "current_round_actions",
            "surge_beats",
            "is_participant",
            "may_join_after_attack",
            "is_gm",
            "clashes",
            "engagement_locks",
            "marks",
            "pending_attacks",
            "companion_orders",
            "resolution_order",
            "escalation_curve",
            "escalation_curve_name",
            "escalation_start_round",
            "escalation_tick_narration",
            "forced_escape",
            "position_adjacency",
            "position_nodes",
            "position_edges",
            "held_positions",
            "volatile_objects",
            "declared_set_off",
            "objective",
            "pending_selections",
            "sustained_actions",
            "protection_commitments",
            "standoff",
            "gm_standoff",
            "gm_climax",
            "standoff_summary",
            "is_lethal",
            "duel_winner",
        ]
        extra_kwargs = {
            "completed_at": {"read_only": True},
        }

    def to_representation(self, instance: CombatEncounter) -> dict[str, Any]:
        """Inject is_gm into context before nested serializers run.

        NOTE: This serializer must NOT be used with many=True — the is_gm
        value would leak across encounters. Use EncounterListSerializer
        for list views.
        """
        self.context["is_gm"] = self._compute_is_gm(instance)
        self.context["curve"] = instance.curve
        return super().to_representation(instance)

    def get_waiting_for(self, obj: CombatEncounter) -> list[str]:
        """The names of the fighters a paused fight waits for (#5770)."""
        return waiting_for(obj)

    @extend_schema_field(serializers.BooleanField())
    def get_other_duelist_away(self, obj: CombatEncounter) -> bool:
        """For a duelist: whether the other duelist is away (#5840). False for anyone else."""
        from world.combat.duels import duelist_is_away, other_duelist  # noqa: PLC0415

        request = self.context.get("request")
        if obj.encounter_type != EncounterType.DUEL or obj.status == RoundStatus.COMPLETED:
            return False
        if not request or not request.user.is_authenticated:
            return False
        participant = _acting_seat(obj, self.context)
        if participant is None:
            return False
        other = other_duelist(participant)
        return other is not None and duelist_is_away(other)

    def get_is_participant(self, obj: CombatEncounter) -> bool:
        """Whether the character the request acts as has a seat in this encounter."""
        return _acting_seat(obj, self.context) is not None

    def get_may_join_after_attack(self, obj: CombatEncounter) -> bool:
        """Whether a cast struck the acting character, who has no seat and may still take one."""
        persona = _acting_persona(self.context)
        return persona is not None and may_join_after_attack(obj, persona.character_sheet)

    @extend_schema_field(StandoffViewSerializer(allow_null=True))
    def get_standoff(self, obj: CombatEncounter) -> dict[str, Any] | None:
        """The standoff as the viewer's own participant sees it; None for anyone else.

        Built per viewer (angles, faction rule detail and unread things are private), so a
        viewer whose acting character has no seat, or an encounter past its standoff, gets
        None.
        """
        # Round 0 is the only standoff window; a fight in progress costs no query.
        # build_standoff_view does the authoritative is_in_standoff check.
        if obj.round_number != 0:
            return None
        participant = _acting_seat(obj, self.context)
        if participant is None:
            return None
        view = build_standoff_view(obj, participant.character_sheet)
        return None if view is None else StandoffViewSerializer(view).data

    @extend_schema_field(GMStandoffViewSerializer(allow_null=True))
    def get_gm_standoff(self, obj: CombatEncounter) -> dict[str, Any] | None:
        """The whole standoff for the scene's GMs and staff; None for anyone else (#4354).

        Carries every group's cause, drives, faction rules and matches, so it must never
        reach a player or an onlooker.
        """
        if obj.round_number != 0:
            return None
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return None
        if not (self.context.get("is_gm", False) or request.user.is_staff):
            return None
        view = build_gm_standoff_view(obj)
        return None if view is None else GMStandoffViewSerializer(view).data

    def get_escalation_curve_name(self, _obj: CombatEncounter) -> str | None:
        """The fight's curve, for its GMs and staff: the name can say what the fight decides."""
        request = self.context.get("request")
        is_staff = request is not None and request.user.is_staff
        curve = self.context.get("curve")
        if curve is None or not (is_staff or self.context.get("is_gm", False)):
            return None
        return curve.name

    def get_escalation_start_round(self, _obj: CombatEncounter) -> int | None:
        curve = self.context.get("curve")
        return curve.start_round if curve is not None else None

    def get_escalation_tick_narration(self, _obj: CombatEncounter) -> str | None:
        curve = self.context.get("curve")
        return curve.tick_narration if curve is not None else None

    def get_gm_climax(self, obj: CombatEncounter) -> str | None:
        """Before round one, for the scene's GMs and staff: whether this fight decides anything.

        It explains the suggested curve, so a fight whose GM picked one has no line.
        It names other beats and stakes of the story, so a scene GM who does not lead it gets
        None.
        """
        if obj.round_number != 0 or obj.escalation_curve_id is not None:
            return None
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return None
        user = request.user
        beat = beat_for_scene_conclusion(obj.scene, obj.story_beat)
        if not user.is_staff and not (
            self.context.get("is_gm", False)
            and (beat is None or user_leads_story(user, beat.episode.chapter.story))
        ):
            return None
        return climax_line(climax_of(beat))

    @extend_schema_field(StandoffSummarySerializer(allow_null=True))
    def get_standoff_summary(self, obj: CombatEncounter) -> dict[str, Any] | None:
        """Public facts about the standoff for an onlooker (#4354).

        A participant gets their own ``standoff`` view and a GM gets ``gm_standoff``, so
        this is built only for a viewer who has neither.
        """
        if obj.round_number != 0 or self.context.get("is_gm", False):
            return None
        if _acting_seat(obj, self.context) is not None:
            return None
        summary = build_standoff_summary(obj)
        return None if summary is None else StandoffSummarySerializer(summary).data

    @extend_schema_field(PendingSelectionSerializer(many=True))
    def get_pending_selections(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Expose specialist choices only to the acting character's seat or a GM."""
        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return []
        is_gm = bool(self.context.get("is_gm", False) or request.user.is_staff)
        rows = (
            PendingSelection.objects.filter(encounter=obj)
            .select_related("participant__character_sheet__character", "target_opponent")
            .order_by("created_at", "pk")
        )
        if not is_gm:
            seat = _acting_seat(obj, self.context)
            rows = rows.none() if seat is None else rows.filter(participant=seat)
        return PendingSelectionSerializer(rows, many=True).data  # type: ignore[return-value]

    @extend_schema_field(SustainedActionSerializer(many=True))
    def get_sustained_actions(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Return public countdown/erosion state, never the private budget."""
        return [
            {
                "id": row.pk,
                "participant_id": row.participant_id,
                "participant_name": worn_name(row.participant.character_sheet),
                "kind": row.sustained_kind,
                "subject": row.subject_name,
                "declared_round": row.declared_round,
                "resolves_round": row.resolves_round,
                "rounds_until_resolution": max(row.resolves_round - obj.round_number, 0),
                "downgrades": row.downgrades,
                "broken": row.downgrades >= row.absorption_budget,
            }
            for row in obj.cached_sustained_actions
        ]

    @extend_schema_field(ProtectionCommitmentSerializer(many=True))
    def get_protection_commitments(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Expose current-round cover/interpose intent for ally coordination."""
        rows = CombatRoundAction.objects.filter(
            participant__encounter=obj,
            round_number=obj.round_number,
            maneuver__in=["cover", "interpose"],
        ).select_related(
            "participant__character_sheet__character",
            "focused_ally_target__character_sheet__character",
        )
        return [
            {
                "participant_id": row.participant_id,
                "participant_name": worn_name(row.participant.character_sheet),
                "maneuver": row.maneuver,
                "protected_participant_id": row.focused_ally_target_id,
                "protected_participant_name": (
                    worn_name(row.focused_ally_target.character_sheet)
                    if row.focused_ally_target_id
                    else None
                ),
            }
            for row in rows
        ]

    @extend_schema_field(ObjectiveSnapshotSerializer(allow_null=True))
    def get_objective(self, obj: CombatEncounter) -> dict[str, Any] | None:
        """Expose the active authored objective and selected branch (#3916)."""
        from world.combat.objective_branches import objective_snapshot  # noqa: PLC0415

        request = self.context.get("request")
        is_staff = request is not None and request.user.is_staff
        return objective_snapshot(obj, include_secret=is_staff or self.get_is_gm(obj))

    def get_resolution_order(self, obj: CombatEncounter) -> list[int]:
        """ACTIVE PC participant PKs in initiative (speed-rank) order.

        Computed from ``participants_cached`` (which already select_relateds
        ``covenant_role`` and the character) through the same ``effective_speed_ranks``
        that ``services.get_resolution_order`` sorts on, so the chips and the real
        order agree for ACTIVE PCs (effective rank asc, then pk). Costs one query for
        the turn order conditions. The frontend RoundFlow orders its initiative chips
        by this and marks the first not-yet-acted participant as the on-deck actor.

        The resolution path additionally applies a ``can_act`` filter (excluding a
        downed-but-not-removed PC); that is omitted here to keep the query count down,
        so such a PC may still appear in the display order. Acceptable for a display field.
        """
        from world.combat.services.combos.resolution_order import (  # noqa: PLC0415
            effective_speed_ranks,
        )

        active = [p for p in obj.participants_cached if p.status == ParticipantStatus.ACTIVE]
        ranks = effective_speed_ranks(active)
        active.sort(key=lambda p: (ranks[(ENTITY_TYPE_PC, p.pk)], p.pk))
        return [p.pk for p in active]

    def get_is_gm(self, obj: CombatEncounter) -> bool:
        """Check whether the requesting user is GM of the linked scene."""
        cached = self.context.get("is_gm")
        if cached is not None:
            return cached
        return self._compute_is_gm(obj)

    def _compute_is_gm(self, obj: CombatEncounter) -> bool:
        """Compute GM status for the requesting user.

        Uses the select_related scene and Scene.is_gm() which reads
        from participations_cached — no extra queries.
        """
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return False
        return obj.scene.is_gm(request.user)

    def get_current_round_actions(
        self,
        obj: CombatEncounter,
    ) -> list[dict[str, Any]]:
        """Return actions visible to the requesting user.

        Covenant-scoped: participants see own covenant's actions.
        GMs and staff see all.
        """
        request = self.context.get("request")
        if not request or not request.user.is_authenticated:
            return []

        actions = CombatRoundAction.objects.filter(
            participant__encounter=obj,
            round_number=obj.round_number,
        ).select_related(
            "participant__character_sheet__character",
        )

        # Staff and GMs see all actions
        if request.user.is_staff or self.context.get("is_gm", False):
            return RoundActionSerializer(actions, many=True, context=self.context).data  # type: ignore[return-value]

        # Participants see their covenant's actions.
        # For now (covenants not fully built), show own actions only.
        character_ids = self.context.get("viewer_character_ids", set())
        own_actions = actions.filter(
            participant__character_sheet__character_id__in=character_ids,
        )
        return RoundActionSerializer(own_actions, many=True, context=self.context).data  # type: ignore[return-value]

    @extend_schema_field(SurgeBeatSerializer(many=True))
    def get_surge_beats(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Return this round's dramatic-surge beats (#2013).

        Every viewer sees the generic ``narration`` line (never names the
        bond/track/subject — the leak rule). ``trigger_kind``/``amount`` and, when the
        surge stored one, the ``cause`` line (who taunted or rallied, or the wound) are
        added only for the surging participant's own owner, GMs, and staff —
        mirrors ``get_current_round_actions``'s covenant-scoped pattern. A rolled surge
        (#4737) adds the same way ``outcome``, ``potency``, ``control_change``,
        ``condition`` and the ready-made ``roll`` line; a beat of a kind that is not rolled
        carries none of them. A surge that was never announced to the room (it added no
        intensity) has an empty ``narration`` and is left out for everyone but those same
        viewers, and so is an emotional condition's feed (``CONDITION_FED``, #4739), which
        is never announced to the room.
        """
        request = self.context.get("request")
        records = list(
            DramaticSurgeRecord.objects.filter(
                encounter=obj,
                round_number=obj.round_number,
            ).select_related(
                "participant__character_sheet__character",
                "outcome",
                "condition",
            )
        )

        is_gm_or_staff = self.context.get("is_gm", False) or (
            request is not None and request.user.is_staff
        )
        viewer_character_ids = self.context.get("viewer_character_ids", set())

        rolls = _surge_roll_fields(records)
        personas = self._participant_personas(obj)
        beats: list[dict[str, Any]] = []
        for record in records:
            persona = personas.get(record.participant.character_sheet_id)
            name = (
                persona.name
                if persona is not None
                else record.participant.character_sheet.character.db_key
            )
            beat: dict[str, Any] = {
                "id": record.pk,
                "narration": self._render_surge_beat_narration(record, name),
            }
            character_id = record.participant.character_sheet.character_id
            sees_detail = is_gm_or_staff or character_id in viewer_character_ids
            if not sees_detail and (
                not beat["narration"] or record.trigger_kind in _UNANNOUNCED_SURGE_KINDS
            ):
                # Nothing was announced to the room (a control-only or condition-only
                # surge, an emotional condition's feed, #4739, or a missed attack's
                # intensity, #4858, neither ever announced), so a bystander has no beat.
                continue
            if sees_detail:
                beat["trigger_kind"] = record.trigger_kind
                beat["amount"] = record.amount
                beat["participant"] = record.participant_id
                beat.update(rolls.get(record.pk, {}))
                if record.cause:
                    beat["cause"] = record.cause
            beats.append(beat)
        return beats

    def _render_surge_beat_narration(self, record: DramaticSurgeRecord, character_name: str) -> str:
        """Re-render the generic narration line from the curve template.

        The record itself stores only trigger_kind/amount/subject (audit
        data) — narration is derived at read time from the encounter's
        current curve, same as the live broadcast at write time. A record that
        added no intensity (a control-only or condition-only surge) was never
        announced, so it renders nothing. ``character_name`` is the face the fighter
        wears now, never the key (#4802).
        """
        from world.combat.escalation import _render_surge_narration  # noqa: PLC0415

        curve = self.context.get("curve")
        if curve is None or record.amount == 0 or record.trigger_kind in _UNANNOUNCED_SURGE_KINDS:
            return ""
        return _render_surge_narration(curve, character_name)

    @extend_schema_field(ClashStateSerializer(many=True))
    def get_clashes(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Return active Clash records for this encounter.

        Phase 8, Task 8.4 — exposes clash state to the frontend ActiveState
        rail section. Returns only ACTIVE clashes so resolved ones don't litter
        the UI after the clash is done.

        Reads ``CombatEncounter.clashes_cached``, which the viewset's
        ``_base_queryset`` pre-fills so no extra query fires here.
        """
        names = {sheet_id: p.name for sheet_id, p in self._participant_personas(obj).items()}
        seats = {p.character_sheet_id: p.pk for p in obj.participants_cached}
        return ClashStateSerializer(  # type: ignore[return-value]
            obj.clashes_cached,
            many=True,
            context={**self.context, "participant_names": names, "participant_ids": seats},
        ).data

    def _participant_personas(self, obj: CombatEncounter) -> dict[int, Persona]:
        """The face every participant presents, read once per payload (#4802).

        The participant list fills ``context["participant_personas"]``; a field that
        runs before it reads them here and leaves them for the rest.
        """
        personas = self.context.get("participant_personas")
        if personas is None:
            from world.scenes.services import personas_for_sheets  # noqa: PLC0415

            personas = personas_for_sheets(
                [participant.character_sheet_id for participant in obj.participants_cached]
            )
            self.context["participant_personas"] = personas
        return personas

    @extend_schema_field(EngagementLockSerializer(many=True))
    def get_engagement_locks(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Return active EngagementLock records for this encounter (#2020).

        Exposes foil pairings (who is dueling whom) to the frontend combat UI.
        Returns only ACTIVE locks so resolved ones don't appear after breaking.

        Reads ``CombatEncounter.engagement_locks_cached``, which the viewset's
        ``_base_queryset`` pre-fills so no extra query fires here.
        """
        return [
            {
                "id": lock.pk,
                "opponent_id": lock.opponent_id,
                "participant_id": lock.participant_id,
                "status": lock.status,
                "initiated_by": lock.initiated_by,
                "started_round": lock.started_round,
            }
            for lock in obj.engagement_locks_cached
        ]

    @extend_schema_field(CombatMarkSerializer(many=True))
    def get_marks(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Return this round's marks (#4603): who marked which foe.

        Marks are public to every reader of the encounter (participants, the GM,
        staff). One flat query, scoped to the current round so an earlier round's
        mark never shows.
        """
        from world.combat.models import CombatMark  # noqa: PLC0415

        marks = CombatMark.objects.filter(encounter=obj, round_number=obj.round_number).order_by(
            "pk"
        )
        return [
            {
                "id": mark.pk,
                "participant_id": mark.participant_id,
                "opponent_id": mark.opponent_id,
                "round_number": mark.round_number,
            }
            for mark in marks
        ]

    @extend_schema_field(PendingAttackSerializer(many=True))
    def get_pending_attacks(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Pending wind-ups on this encounter, soonest-landing first (#3572).

        Rows are deleted on maturation, so presence means pending. One query.
        """
        from world.combat.constants import WINDUP_FIZZLE_DOWNGRADES  # noqa: PLC0415
        from world.combat.models import PendingOpponentAttack  # noqa: PLC0415
        from world.combat.services import windup_damage_scale  # noqa: PLC0415

        rows = (
            PendingOpponentAttack.objects.filter(encounter=obj)
            .select_related(
                "opponent",
                "threat_entry",
                "covered_position",
                "target__character_sheet__character",
            )
            .order_by("resolves_round", "id")
        )
        return [
            {
                "id": row.pk,
                "opponent_id": row.opponent_id,
                "opponent_name": row.opponent.name,
                "target_participant_id": row.target_id,
                "target_name": (worn_name(row.target.character_sheet) if row.target_id else None),
                "declared_round": row.declared_round,
                "resolves_round": row.resolves_round,
                "rounds_until_landing": max(row.resolves_round - obj.round_number, 0),
                "downgrades": row.downgrades,
                "called_out": row.called_out,
                "damage_scale": windup_damage_scale(row.downgrades),
                "cancelled": row.downgrades >= WINDUP_FIZZLE_DOWNGRADES,
                # A place-covering wind-up (#4676): the place it lands on.
                "attack_name": row.threat_entry.name,
                "covered_position_id": row.covered_position_id,
                "covered_position_name": (
                    row.covered_position.name if row.covered_position_id else None
                ),
            }
            for row in rows
        ]

    @extend_schema_field(CompanionOrderSummarySerializer(many=True))
    def get_companion_orders(self, obj: CombatEncounter) -> list[dict[str, Any]]:
        """Return current-round companion directives for the encounter."""
        return [
            {
                "companion_id": order.companion_id,
                "companion_name": order.companion.name,
                "order_kind": order.order_kind,
                "target_opponent_id": order.target_opponent_id,
                "defending_participant_id": order.defending_participant_id,
            }
            for order in obj.companion_orders_cached
        ]

    @extend_schema_field(PositionAdjacencyItemSerializer(many=True))
    def get_position_adjacency(self, obj: CombatEncounter) -> list[dict[str, object]]:
        """Return ADJACENT-reach position adjacency for the encounter's room.

        Each entry is ``{position_id: int, adjacent_position_ids: [int]}``.
        Returns an empty list when the encounter has no room.

        Uses ``room_position_adjacency`` from the positioning services, which
        reads from ``room.positions_cached`` / per-position
        ``passable_edges_as_a`` / ``passable_edges_as_b`` attrs when they
        were prefetched by the viewset's ``_base_queryset`` — zero extra
        queries on the warm path.
        """
        if obj.room_id is None:
            return []
        from world.areas.positioning.services import room_position_adjacency  # noqa: PLC0415

        entries = room_position_adjacency(obj.room)
        return PositionAdjacencyItemSerializer(entries, many=True).data  # type: ignore[return-value]

    @extend_schema_field(PositionNodeSerializer(many=True))
    def get_position_nodes(self, obj: CombatEncounter) -> list[dict[str, object]]:
        """Return the full position-node list for the encounter's room (#2006).

        Unlike ``positions`` (id+name only), carries kind/elevation/layout for
        spatial rendering. Empty list when the encounter has no room.
        """
        if obj.room_id is None:
            return []
        from world.areas.positioning.services import position_graph  # noqa: PLC0415

        graph = position_graph(obj.room)
        return PositionNodeSerializer(graph.nodes, many=True).data  # type: ignore[return-value]

    @extend_schema_field(PositionEdgeSerializer(many=True))
    def get_position_edges(self, obj: CombatEncounter) -> list[dict[str, object]]:
        """Return every edge (obstacle/gate visibility) for the encounter's room (#2006).

        Unlike ``position_adjacency`` (the reach graph — passable edges only,
        gating ignored), carries is_passable/flight_ward_level/gating_challenge_name
        for every edge. Empty list when the encounter has no room.
        """
        if obj.room_id is None:
            return []
        from world.areas.positioning.services import position_graph  # noqa: PLC0415

        graph = position_graph(obj.room)
        return PositionEdgeSerializer(graph.edges, many=True).data  # type: ignore[return-value]

    @extend_schema_field(HeldPositionSerializer(many=True))
    def get_held_positions(self, obj: CombatEncounter) -> list[dict[str, object]]:
        """Places a ready enemy holds and who holds them (#4670); the same for every viewer."""
        from world.combat.services.held_ground import enemy_held_places  # noqa: PLC0415

        held = enemy_held_places(obj)
        return [
            {"position_id": position_id, "holder_names": names}
            for position_id, names in sorted(held.items())
        ]

    @extend_schema_field(DeclaredSetOffSerializer(allow_null=True))
    def get_declared_set_off(self, obj: CombatEncounter) -> dict[str, object] | None:
        """The object the acting character's challenge declaration is aimed at (#4154).

        Read from the participant's ``RoundChallengeDeclaration``, so a set-off that is not a
        cast (which has no round action to carry it) still shows what was declared, and it
        survives a refetch or a reload. None for a viewer with no participant here, for a
        participant who declared no challenge, and for a declared action that sets nothing
        off (an object action whose approach is not aimed at a volatile property). Never
        another participant's declaration.
        """
        seat = _acting_seat(obj, self.context)
        if seat is None:
            return None
        declaration = (
            RoundChallengeDeclaration.objects.filter(
                encounter=obj,
                round_number=obj.round_number,
                participant=seat,
                challenge_approach__application__target_property__detonation__isnull=False,
            )
            .select_related("challenge_instance__target_object")
            .first()
        )
        if declaration is None:
            return None
        target = declaration.challenge_instance.target_object
        object_id, persona_id = _web_target_ids(self.context, target)
        return {
            "object_id": object_id,
            "persona_id": persona_id,
            "object_name": shown_name(target),
        }

    @extend_schema_field(VolatileObjectSerializer(many=True))
    def get_volatile_objects(self, obj: CombatEncounter) -> list[dict[str, object]]:
        """Return every volatile (detonatable) object in the encounter room (#2210).

        Objects carrying an ``ObjectProperty`` whose ``Property`` has a
        ``PropertyDetonation`` row — the redirect destination picker's data
        source. One query with ``select_related`` across the OneToOne position
        link and the property, plus one naming the enemies caught at every spot
        (#4154); empty list when the encounter has no room.
        """
        if obj.room_id is None:
            return []
        from world.combat.services.detonation import caught_by_detonation_at  # noqa: PLC0415
        from world.mechanics.models import ObjectProperty  # noqa: PLC0415

        rows = list(
            ObjectProperty.objects.filter(
                object__db_location_id=obj.room_id,
                property__detonation__isnull=False,
            ).select_related("object", "object__object_position__position", "property")
        )
        spots = {}
        for row in rows:
            try:
                spots[row.pk] = row.object.object_position.position
            except ObjectDoesNotExist:
                spots[row.pk] = None
        # One read names the enemies at every spot at once, never one per object.
        caught = (
            caught_by_detonation_at(obj, [spot for spot in spots.values() if spot is not None])
            if rows
            else {}
        )
        entries = []
        for row in rows:
            position = spots[row.pk]
            object_id, persona_id = _web_target_ids(self.context, row.object)
            entries.append(
                {
                    "id": object_id,
                    "persona_id": persona_id,
                    "name": shown_name(row.object),
                    "position_id": position.pk if position is not None else None,
                    "position_name": position.name if position is not None else None,
                    "description": row.property.description,
                    "caught_names": (
                        [opponent.name for opponent in caught[position.pk]]
                        if position is not None
                        else []
                    ),
                }
            )
        return VolatileObjectSerializer(entries, many=True).data  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Write serializers
# ---------------------------------------------------------------------------


class RemoveParticipantSerializer(serializers.Serializer):
    """Write serializer for removing a participant from an encounter."""

    participant_id = serializers.IntegerField()


class RemoveOpponentSerializer(serializers.Serializer):
    """Write serializer for removing an NPC opponent from an encounter (#3382)."""

    opponent_id = serializers.IntegerField()


class ComboSlotFillSerializer(serializers.Serializer):
    """One slot of a combo taking shape this round (#3553): the ask, and who fills it.

    Reads a ``ComboSlotFill``. The filler fields are null while the slot is open.
    """

    slot_number = serializers.IntegerField(source="slot.slot_number")
    effect_type = serializers.CharField(source="slot.required_action_type.name")
    resonance = serializers.SerializerMethodField()
    archetype = serializers.CharField(source="slot.required_archetype")
    participant_id = serializers.IntegerField(allow_null=True)
    character_name = serializers.CharField(allow_null=True)
    technique_name = serializers.CharField(allow_null=True)

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_resonance(self, fill: ComboSlotFill) -> str | None:
        if fill.slot.resonance_requirement_id is None:
            return None
        return fill.slot.resonance_requirement.name


class RoundComboSerializer(serializers.Serializer):
    """A combo taking shape this round, with its slot composition and rider (#3553).

    Reads a ``RoundCombo``. ``complete`` is the upgrade condition; a partial
    fill is listed so the party can see what would complete it.
    """

    combo_id = serializers.IntegerField(source="combo.pk")
    combo_name = serializers.CharField(source="combo.name")
    known_by_participant = serializers.BooleanField()
    slot_count = serializers.IntegerField()
    filled_count = serializers.IntegerField()
    complete = serializers.BooleanField()
    bonus_damage = serializers.IntegerField(source="combo.bonus_damage")
    bypass_soak = serializers.BooleanField(source="combo.bypass_soak")
    slots = ComboSlotFillSerializer(source="slot_fills", many=True)


class UpgradeComboSerializer(serializers.Serializer):
    """Write serializer for upgrading an action to a combo."""

    combo_id = serializers.IntegerField()


class AddParticipantSerializer(serializers.Serializer):
    """Write serializer for adding a participant to an encounter."""

    character_sheet_id = serializers.IntegerField()
    covenant_role_id = serializers.IntegerField(
        required=False,
        allow_null=True,
    )


def _running_scene(scene: Scene) -> Scene:
    """``scene``, unless it is finished: no fight is started or proposed in one (#5993)."""
    if scene.is_finished:
        msg = "This scene has ended."
        raise serializers.ValidationError(msg)
    return scene


class ProposeLethalDuelSerializer(serializers.Serializer):
    """Write serializer for a GM proposing a lethal duel (#3068).

    ``scene`` is read by ``IsEncounterGMOrStaff.has_permission`` (the same
    field name the ``CombatEncounter`` create gate reads) to authorize the
    GM; the view resolves the room from the scene's location. ``tier`` is
    restricted to the significant-NPC tiers ``create_lethal_duel_challenge``
    accepts — validated here so a bad tier 400s with a clean message instead
    of surfacing a raw exception.
    """

    scene = serializers.PrimaryKeyRelatedField(queryset=Scene.objects.all())
    challenged_sheet_id = serializers.IntegerField(min_value=1)
    opponent_name = serializers.CharField(max_length=200)
    tier = serializers.ChoiceField(choices=[(t, t) for t in SIGNIFICANT_NPC_TIERS])
    threat_pool_id = serializers.IntegerField(min_value=1)

    def validate_scene(self, value: Scene) -> Scene:
        return _running_scene(value)


class CoverSerializer(serializers.Serializer):
    """Write serializer for declaring a covering maneuver.

    Requires ``ally_participant_id`` — the PK of the ``CombatParticipant``
    this character intends to cover. Ownership and encounter-membership
    validation happens in the view (``get_object_or_404``) and service
    (``declare_cover``).
    """

    ally_participant_id = serializers.IntegerField(min_value=1)


class RallySerializer(CoverSerializer):
    """Write serializer for declaring a rally: the ally, and optionally one of their resonances.

    ``resonance_id`` names a resonance the ALLY holds (#5124); a Rally that names one kindles
    it for the fight, or surges more when it is already kindled.
    """

    resonance_id = serializers.IntegerField(min_value=1, required=False)


class DigDeepSerializer(serializers.Serializer):
    """Write serializer for digging deep: optionally one of her own resonances (#5124)."""

    resonance_id = serializers.IntegerField(min_value=1, required=False)


class InterposeSerializer(serializers.Serializer):
    """Write serializer for declaring an interposing maneuver.

    ``ally_participant_id`` is optional: omitting it (or passing ``null``)
    means the participant will guard any ally hit this round. When provided,
    ownership and encounter-membership validation happens in the service
    (``declare_interpose``).
    """

    ally_participant_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)


class UseItemSerializer(serializers.Serializer):
    """Write serializer for declaring a USE_ITEM maneuver (#2023, #2120).

    ``item_instance_id`` is the PK of the held ``ItemInstance`` to use — a
    primary maneuver, unlike the passives-only cover/interpose declarations
    above. At most one of ``target_participant_id`` (an ally) /
    ``target_opponent_id`` (an NPC opponent) may be supplied; possession and
    encounter-membership validation happens in the view (``get_object_or_404``)
    and service (``declare_use_item``).
    """

    item_instance_id = serializers.IntegerField(min_value=1)
    target_participant_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    target_opponent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)

    def validate(self, attrs: dict) -> dict:
        if attrs.get("target_participant_id") and attrs.get("target_opponent_id"):
            msg = "Supply at most one of target_participant_id / target_opponent_id."
            raise serializers.ValidationError(msg)
        return attrs


class OpponentTargetSerializer(serializers.Serializer):
    """Write serializer for social-combat verbs that target an NPC opponent (#2015).

    Requires ``opponent_id`` — the PK of the ``CombatOpponent`` this character
    intends to demoralize/taunt/parley. Encounter-membership validation happens
    in the view (``get_object_or_404``) and service (``declare_<verb>``).
    """

    opponent_id = serializers.IntegerField(min_value=1)


class TauntTargetSerializer(serializers.Serializer):
    """Write serializer for declaring a taunt (#2015, #4737).

    Name exactly one target: ``opponent_id`` (a ``CombatOpponent``, draws its aggro) or
    ``participant_id`` (a ``CombatParticipant``, who rolls Composure against the taunt).
    Encounter membership is checked in the view (``get_object_or_404``) and in
    ``declare_taunt``.
    """

    opponent_id = serializers.IntegerField(min_value=1, required=False)
    participant_id = serializers.IntegerField(min_value=1, required=False)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        has_opponent = attrs.get("opponent_id") is not None
        has_participant = attrs.get("participant_id") is not None
        if has_opponent == has_participant:
            msg = "Name exactly one target to taunt: an opponent or a participant."
            raise serializers.ValidationError(msg)
        return attrs


class PhaseSpecSerializer(serializers.Serializer):
    """Read-only serializer for a single PhaseSpec dataclass (boss phase budget)."""

    phase_number = serializers.IntegerField()
    health_trigger_percentage = serializers.FloatField(allow_null=True)
    soak_value = serializers.IntegerField()
    probing_threshold = serializers.IntegerField(allow_null=True)


class OpponentStatBlockSerializer(serializers.Serializer):
    """Read-only serializer for the OpponentStatBlock dataclass.

    All fields are derived from the scaling formula — never writable.
    The ``phases`` list is non-empty only for BOSS tier.
    """

    max_health = serializers.IntegerField()
    soak_value = serializers.IntegerField()
    probing_threshold = serializers.IntegerField(allow_null=True)
    swarm_count = serializers.IntegerField(allow_null=True)
    body_toughness = serializers.IntegerField(allow_null=True)
    bodies_per_attack = serializers.IntegerField(allow_null=True)
    barrier_strength = serializers.IntegerField(allow_null=True)
    phases = PhaseSpecSerializer(many=True)


class OpponentDefaultsResponseSerializer(serializers.Serializer):
    """Read-only response serializer for the opponent-defaults preview endpoint.

    Contains all ``OpponentStatBlock`` scalar fields + ``phases`` + the two
    stakes-gate advisory fields + ``blank_level``.  Used only for ``@extend_schema`` so that
    drf-spectacular emits the correct component instead of inferring the
    viewset's default ``EncounterDetail`` schema.
    """

    max_health = serializers.IntegerField()
    soak_value = serializers.IntegerField()
    probing_threshold = serializers.IntegerField(allow_null=True)
    swarm_count = serializers.IntegerField(allow_null=True)
    body_toughness = serializers.IntegerField(allow_null=True)
    bodies_per_attack = serializers.IntegerField(allow_null=True)
    barrier_strength = serializers.IntegerField(allow_null=True)
    phases = PhaseSpecSerializer(many=True)
    stakes_ok = serializers.BooleanField()
    stakes_message = serializers.CharField(allow_blank=True)
    blank_level = serializers.IntegerField(
        help_text="The level the opponent takes if the level is left blank (#5405)."
    )


class AddOpponentSerializer(serializers.Serializer):
    """Write serializer for adding an opponent to an encounter.

    ``tier`` is required.  ``max_health`` is optional — when omitted the scaling
    formula fills every stat field automatically (Task 5 auto-fill mode).
    All other stat fields are optional overrides.

    ``position_id`` (#2005) is optional; when supplied it must name a Position
    in the encounter's own room — validated against the encounter's room here
    so a mismatched position never reaches the service layer.

    Expects ``encounter`` and ``request`` in serializer context (provided by the
    view) so that ``validate()`` can run the stakes gate.
    """

    name = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    tier = serializers.ChoiceField(choices=OpponentTier.choices)
    persona_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        help_text="A named NPC the story uses, to stand as this opponent (#4373).",
    )
    max_health = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    level = serializers.IntegerField(min_value=1, max_value=30, required=False, allow_null=True)
    threat_pool_id = serializers.IntegerField()
    # The Add Opponent dialog always sends a description, blank when none was typed.
    description = serializers.CharField(required=False, default="", allow_blank=True)
    soak_value = serializers.IntegerField(required=False)
    probing_threshold = serializers.IntegerField(
        required=False,
        allow_null=True,
    )
    position_id = serializers.IntegerField(required=False, allow_null=True)

    def validate_level(self, value: int | None) -> int | None:
        """A typed level is held to the GM's rank limit (#5405)."""
        from world.gm.services import check_level_refusal  # noqa: PLC0415

        refusal = check_level_refusal(self.context["request"].user, value)
        if refusal:
            raise serializers.ValidationError(refusal)
        return value

    def validate(self, attrs: dict) -> dict:
        """Run stakes requirement gate + validate position_id against the encounter's room."""
        from world.areas.positioning.models import Position  # noqa: PLC0415
        from world.combat.scaling import (  # noqa: PLC0415
            StakesRequirementError,
            validate_stakes_requirement,
        )

        encounter = self.context.get("encounter")
        request = self.context.get("request")
        if encounter is not None and request is not None:
            try:
                validate_stakes_requirement(encounter, cast(AccountDB, request.user))
            except StakesRequirementError as exc:
                raise serializers.ValidationError({"non_field_errors": exc.user_message}) from exc

        position_id = attrs.get("position_id")
        if (
            position_id is not None
            and encounter is not None
            and not Position.objects.filter(pk=position_id, room=encounter.room).exists()
        ):
            raise serializers.ValidationError(
                {"position_id": "That position is not in this encounter's room."}
            )
        attrs["persona"] = self._named_npc(attrs.get("persona_id"), encounter, request)
        if not attrs.get("name"):
            if attrs["persona"] is None:
                raise serializers.ValidationError({"name": "A name is required."})
            attrs["name"] = attrs["persona"].name
        return attrs

    @staticmethod
    def _named_npc(persona_id: int | None, encounter: object, request: object) -> object:
        """The named NPC to stand, checked against the encounter's story (#4373)."""
        if persona_id is None:
            return None
        from world.combat.services.boss.opponent import (  # noqa: PLC0415
            _acting_story_for_encounter,
        )
        from world.scenes.models import Persona  # noqa: PLC0415
        from world.stories.services.cast import may_stand_persona  # noqa: PLC0415

        persona = Persona.objects.filter(pk=persona_id).first()
        if persona is None:
            raise serializers.ValidationError({"persona_id": "No such named NPC."})
        is_staff = bool(request is not None and request.user.is_staff)
        story = _acting_story_for_encounter(encounter) if encounter is not None else None
        if not may_stand_persona(story, persona, is_staff=is_staff):
            raise serializers.ValidationError(
                {"persona_id": f"{persona.name} is not a named NPC this story uses."}
            )
        if (
            encounter is not None
            and encounter.opponents.filter(persona=persona, status=OpponentStatus.ACTIVE).exists()
        ):
            raise serializers.ValidationError(
                {"persona_id": f"{persona.name} is already in this fight."}
            )
        return persona


class EncounterSettingsSerializer(serializers.Serializer):
    """Write serializer for the GM-driven settings update (#3383).

    Every field is optional so a PATCH may change any subset of
    ``stakes_level``/``risk_level``/``pace_mode``/``pace_timer_minutes``/
    ``escalation_curve`` - mirrors ``update_encounter_settings``'s
    all-optional-kwargs shape. ``escalation_curve`` is tri-state: omitted
    leaves it unchanged, ``null`` takes the suggested one, a pk picks it (#3552).
    """

    stakes_level = serializers.ChoiceField(choices=StakesLevel.choices, required=False)
    risk_level = serializers.ChoiceField(choices=RiskLevel.choices, required=False)
    pace_mode = serializers.ChoiceField(choices=PaceMode.choices, required=False)
    pace_timer_minutes = serializers.IntegerField(min_value=1, required=False)
    escalation_curve = serializers.PrimaryKeyRelatedField(
        queryset=EscalationCurve.objects.all(),
        required=False,
        allow_null=True,
        help_text="Pick the escalation curve; null takes the suggested one (#3552).",
    )

    def validate_risk_level(self, value: str) -> str:
        """A GM who is not staff may not set a risk above their level's cap (#4599).

        The risk sets what the fight pays in Legend, so this is the same check a GM's
        declared danger uses.
        """
        from world.combat.constants import COMBAT_RISK_TO_LEGEND  # noqa: PLC0415
        from world.gm.services import danger_problem  # noqa: PLC0415

        request = self.context.get("request")
        problem = danger_problem(
            request.user if request is not None else None, COMBAT_RISK_TO_LEGEND[value]
        )
        if problem:
            raise serializers.ValidationError(problem)
        return value


class EncounterCreateSerializer(EncounterSettingsSerializer):
    """What a GM may choose when starting an encounter (#5034).

    The scene, the kind of fight, and the settings the GM may change later, held to the
    same risk cap. The fight keeps every other field itself.
    """

    scene = serializers.PrimaryKeyRelatedField(queryset=Scene.objects.all())
    encounter_type = serializers.ChoiceField(choices=EncounterType.choices, required=False)

    def validate_scene(self, value: Scene) -> Scene:
        return _running_scene(value)

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """A scene's owner may start a fight, but only its GM or staff pick the curve (#6175)."""
        user = self.context["request"].user
        if attrs.get("escalation_curve") and not (user.is_staff or attrs["scene"].is_gm(user)):
            raise serializers.ValidationError(
                {"escalation_curve": "The scene's GM picks the escalation curve."}
            )
        return attrs

    def create(self, validated_data: dict[str, Any]) -> CombatEncounter:
        return CombatEncounter.objects.create(**validated_data)


class DeclareClashContributionSerializer(serializers.Serializer):
    """Write serializer for declaring a PC's clash contribution for the current round.

    Expects ``participant`` (a ``CombatParticipant`` instance) in serializer context.
    Validates clash state, ownership, and the passive anima cap.  Resolves FK PKs to
    model instances so the service function receives clean, typed inputs.
    """

    clash = serializers.IntegerField()
    action_slot = serializers.ChoiceField(choices=ClashActionSlot.choices)
    technique = serializers.IntegerField()
    effort_level = serializers.IntegerField(
        min_value=0, max_value=MAX_CLASH_EFFORT, required=False, default=0
    )

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        """Resolve FKs and enforce clash-state and ownership rules."""
        participant: CombatParticipant = self.context["participant"]

        # --- Resolve Clash ---
        try:
            clash = Clash.objects.get(pk=attrs["clash"])
        except Clash.DoesNotExist as exc:
            raise serializers.ValidationError({"clash": "Clash not found."}) from exc

        # Clash must be ACTIVE.
        if clash.status != ClashStatus.ACTIVE:
            raise serializers.ValidationError(
                {"clash": "Clash is not active and cannot accept contributions."}
            )

        # Clash must belong to the participant's encounter.
        if clash.encounter_id != participant.encounter_id:
            raise serializers.ValidationError(
                {"clash": "Clash does not belong to the participant's encounter."}
            )

        # --- Resolve Technique ---
        try:
            technique = Technique.objects.get(pk=attrs["technique"])
        except Technique.DoesNotExist as exc:
            raise serializers.ValidationError({"technique": "Technique not found."}) from exc

        # Participant must own the technique.
        owns = CharacterTechnique.objects.filter(
            character=participant.character_sheet,
            technique=technique,
        ).exists()
        if not owns:
            raise serializers.ValidationError({"technique": "You do not know this technique."})

        return {
            "clash": clash,
            "action_slot": attrs["action_slot"],
            "technique": technique,
            "effort_level": attrs["effort_level"],
        }


class ConsiderReadingSerializer(serializers.Serializer):
    """Read serializer for a cached consider reading (#2716).

    Exposes only ``prose``, ``assessed_at``, and ``is_cached`` — never the
    check mechanics (success_level, true_band_index, reported_band_index).
    """

    prose = serializers.CharField(read_only=True)
    assessed_at = serializers.DateTimeField(read_only=True, source="created_at")
    is_cached = serializers.SerializerMethodField()

    def get_is_cached(self, obj: ConsiderReading) -> bool:  # noqa: ARG002
        """True when this is a re-fetch of an existing reading."""
        return self.context.get("is_cached", False)
