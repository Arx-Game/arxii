"""
Serializers for the magic system API.

This module provides serializers for both lookup tables (read-only)
and character-specific magic data.

Affinities and Resonances are proper domain models in the magic app.
"""

from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal
from typing import TYPE_CHECKING, ClassVar

from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from evennia.accounts.models import AccountDB
from rest_framework import serializers
from rest_framework.exceptions import NotFound

from actions.models import ConsequencePool
from actions.serializers import TargetSpecSerializer
from world.character_sheets.models import CharacterSheet
from world.checks.constants import AUTHORABLE_SIZE_CEILING, ModifierSize

if TYPE_CHECKING:
    from world.magic.audere import AudereThreshold
    from world.magic.types.aura_picture import AuraPictureData
    from world.magic.types.drift import DriftReading
    from world.magic.types.threads import ThreadResonanceOption
    from world.scenes.models import Interaction, Persona, Scene
from world.conditions.line_filler import persona_line_problem
from world.conditions.models import (
    CapabilityType,
    ConditionInstance,
    ConditionTemplate,
    DamageType,
    TreatmentTemplate,
)
from world.items.constants import BodyRegion
from world.items.models import ItemInstance
from world.magic.constants import (
    ALTERATION_TIER_CAPS,
    AnimaContributionKind,
    GlimpseTagAxis,
    PlaceStage,
    PowerLineKind,
    PreparedByRole,
    RestrictionKind,
    TargetKind,
    anima_band_for,
    is_imbuing_ritual,
)
from world.magic.models import (
    Affinity,
    AnimaRitualPerformance,
    CharacterAnima,
    CharacterAura,
    CharacterAuraShare,
    CharacterCrossingText,
    CharacterGift,
    CharacterResonance,
    CharacterScarLook,
    CharacterSurgeText,
    CharacterThreadWeavingUnlock,
    DriftConversionOffer,
    EffectType,
    Facet,
    Gift,
    MagicalAlterationTemplate,
    Motif,
    MotifResonance,
    MotifResonanceAssociation,
    MotifResonanceStyle,
    PendingAlteration,
    PoseEndorsement,
    Resonance,
    ResonanceGrant,
    Restriction,
    Ritual,
    SceneEntryEndorsement,
    StylePresentationEndorsement,
    Technique,
    TechniqueProgress,
    TechniqueStyle,
    Thread,
    ThreadLevelUnlock,
    ThreadResonance,
    ThreadWeavingTeachingOffer,
)
from world.magic.models.dramatic_moment import (
    DramaticMomentTag,
    DramaticMomentType,
)
from world.magic.models.endorsement import EndorsementBase
from world.magic.models.fall_redemption import ConversionType
from world.magic.models.sessions import RitualSession, RitualSessionParticipant
from world.magic.models.techniques import ConditionTargetKind
from world.magic.serializers_sineating import MireForSinnerSerializer
from world.magic.services.alterations import (
    SCAR_SIGHT_TEXT_MAX_LENGTH,
    worn_scar_sight_text,
    worn_scar_spot,
)
from world.magic.services.perks import CUSTOM_DESCRIPTION_MAX_LENGTH, CUSTOM_NAME_MAX_LENGTH
from world.magic.types.perks import RefundedPerkText
from world.magic.types.training import AcceptedTeachingOffer
from world.roster.models import RosterEntry
from world.roster.selectors import played_by
from world.scenes.known_faces import contact_face
from world.scenes.name_search import worn_name, worn_persona_of_sheet
from world.scenes.persona_display import sheet_id_for_request
from world.vitals.constants import NEVER_TO_FULL_FRACTION

# Error messages — module constants keep tests stable and satisfy STRING_LITERAL.
_ERR_CHARACTER_SHEET_NOT_OWNED = "character_sheet_id does not belong to the requesting account."
_ERR_CHARACTER_SHEET_NOT_FOUND = "CharacterSheet not found."
_SOURCE_RESONANCE_NAME = "resonance.name"


def _resolve_sheet_pk(value: int) -> CharacterSheet:
    """Resolve a CharacterSheet by PK, raising the shared not-found error."""
    try:
        return CharacterSheet.objects.get(pk=value)
    except CharacterSheet.DoesNotExist as exc:
        raise serializers.ValidationError(_ERR_CHARACTER_SHEET_NOT_FOUND) from exc


def _resolve_resonance_pk(value: int) -> "Resonance":
    """Resolve a Resonance by PK, raising the shared not-found error."""
    try:
        return Resonance.objects.get(pk=value)
    except Resonance.DoesNotExist as exc:
        raise serializers.ValidationError(_ERR_RESONANCE_NOT_FOUND) from exc


def _resolve_scene_pk(value: int) -> object:
    """Resolve a Scene by PK, raising the shared not-found error."""
    from world.scenes.models import Scene  # noqa: PLC0415

    try:
        return Scene.objects.get(pk=value)
    except Scene.DoesNotExist as exc:
        raise serializers.ValidationError(_ERR_SCENE_NOT_FOUND) from exc


def _resolve_account_sheet(
    sheet_id: int,
    request,
    *,
    exception_class: type[Exception] = serializers.ValidationError,
) -> CharacterSheet:
    """Resolve ``sheet_id`` to a CharacterSheet owned by ``request.user``.

    Staff bypass the ownership check. Raises ``exception_class`` on lookup miss or
    ownership violation. Every pre-existing caller keeps the default
    ``serializers.ValidationError`` (400, two distinct messages — not-found vs
    not-owned).

    #4098 fix round 1: the two ultimate serializers pass ``exception_class=NotFound``
    instead — there, ownership is a permission (404), not a validation error (400): a
    foreign account's sheet and a missing sheet must read identically, so the
    not-owned branch raises the SAME ``_ERR_CHARACTER_SHEET_NOT_FOUND`` body a
    ``NotFound`` caller gets on lookup miss, never revealing whether a sheet with
    that id exists at all. (Final review item 10 merged the former
    ``_resolve_account_sheet_or_404`` near-duplicate into this parameter.)
    """
    try:
        sheet = CharacterSheet.objects.get(pk=sheet_id)
    except CharacterSheet.DoesNotExist as exc:
        raise exception_class(_ERR_CHARACTER_SHEET_NOT_FOUND) from exc

    user = request.user if request is not None else None
    if user is not None and user.is_staff:
        return sheet

    not_owned_message = (
        _ERR_CHARACTER_SHEET_NOT_OWNED
        if exception_class is serializers.ValidationError
        else _ERR_CHARACTER_SHEET_NOT_FOUND
    )
    if user is None:
        raise exception_class(not_owned_message)

    owned_ids = set(RosterEntry.objects.for_account(user).character_ids())
    if sheet.pk not in owned_ids:
        raise exception_class(not_owned_message)
    return sheet


# =============================================================================
# Lookup Table Serializers (Read-Only)
# =============================================================================


def _check_persona_line(value: str) -> str:
    """Refuse a perk or scar line that could not be filled, as a field error."""
    problem = persona_line_problem(value)
    if problem:
        raise serializers.ValidationError(problem)
    return value


class AffinitySerializer(serializers.ModelSerializer):
    """Serializer for Affinity records (Celestial, Primal, Abyssal)."""

    class Meta:
        model = Affinity
        fields = ["id", "name", "description"]
        read_only_fields = fields


class ResonanceSerializer(serializers.ModelSerializer):
    """Serializer for Resonance records."""

    affinity_name = serializers.CharField(source="affinity.name", read_only=True)
    codex_entry_id = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta:
        model = Resonance
        fields = [
            "id",
            "name",
            "affinity",
            "affinity_name",
            "description",
            "codex_entry_id",
            "color_hex",
        ]
        read_only_fields = fields


class TechniqueStyleSerializer(serializers.ModelSerializer):
    """Serializer for TechniqueStyle lookup records."""

    class Meta:
        model = TechniqueStyle
        fields = ["id", "name", "description"]
        read_only_fields = fields


class ConsequencePoolCatalogSerializer(serializers.ModelSerializer):
    """Read-only serializer for the curated technique-cast consequence-pool catalog."""

    class Meta:
        model = ConsequencePool
        fields = ["id", "name", "description"]


class ConsequencePoolEntryOutcomeTierSerializer(serializers.Serializer):
    """The outcome-tier triple embedded in a ConsequencePoolDetailSerializer entry
    (#3562); schema typing only. ConsequencePoolDetailSerializer builds the dict
    directly rather than instantiating this serializer."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    success_level = serializers.IntegerField()


class ConsequencePoolEntrySerializer(serializers.Serializer):
    """One resolved Consequence row in a ConsequencePoolDetailSerializer's ``entries``
    list (#3562); schema typing only. See ``get_entries`` below for the builder."""

    consequence_id = serializers.IntegerField()
    name = serializers.CharField()
    outcome_tier = ConsequencePoolEntryOutcomeTierSerializer(allow_null=True)
    effect_types = serializers.ListField(child=serializers.CharField())
    character_loss = serializers.BooleanField()


class ConsequencePoolDetailSerializer(serializers.ModelSerializer):
    """Detail view of any ``ConsequencePool``'s resolved consequences (#3562), the
    beat-authoring picker's pool preview. ``entries`` is built from
    ``resolve_pool_consequences`` (parent inheritance plus the pool's own entries,
    minus anything excluded), not straight from ``ConsequencePoolEntry`` rows, so
    it matches what actually fires when the pool is applied."""

    entries = serializers.SerializerMethodField()

    class Meta:
        model = ConsequencePool
        fields = ["id", "name", "description", "entries"]

    @extend_schema_field(ConsequencePoolEntrySerializer(many=True))
    def get_entries(self, pool: ConsequencePool) -> list[dict]:
        """Two bulk queries replace one per-entry lookup each (#3562 review):
        ``resolve_pool_consequences`` returns bare ``Consequence`` rows that
        carry no prefetched ``outcome_tier``/``effects``, so reading
        ``consequence.outcome_tier`` or ``consequence.effects.all()`` per
        entry in a loop is O(entries) queries. Load both maps once instead."""
        from world.checks.consequence_resolution import resolve_pool_consequences  # noqa: PLC0415
        from world.checks.models import ConsequenceEffect  # noqa: PLC0415
        from world.traits.models import CheckOutcome  # noqa: PLC0415

        consequences = resolve_pool_consequences(pool)
        consequence_ids = [c.id for c in consequences]
        tier_ids = {c.outcome_tier_id for c in consequences if c.outcome_tier_id is not None}

        tiers_by_id = {tier.id: tier for tier in CheckOutcome.objects.filter(id__in=tier_ids)}

        effect_types_by_consequence: dict[int, list[str]] = defaultdict(list)
        effects = ConsequenceEffect.objects.filter(consequence_id__in=consequence_ids).order_by(
            "execution_order"
        )
        for effect in effects:
            effect_types_by_consequence[effect.consequence_id].append(effect.effect_type)

        entries = []
        for consequence in consequences:
            tier = tiers_by_id.get(consequence.outcome_tier_id)
            entries.append(
                {
                    "consequence_id": consequence.id,
                    "name": consequence.label,
                    "outcome_tier": (
                        None
                        if tier is None
                        else {"id": tier.id, "name": tier.name, "success_level": tier.success_level}
                    ),
                    "effect_types": effect_types_by_consequence.get(consequence.id, []),
                    "character_loss": consequence.character_loss,
                }
            )
        return entries


class EffectTypeSerializer(serializers.ModelSerializer):
    """Serializer for EffectType lookup records."""

    class Meta:
        model = EffectType
        fields = [
            "id",
            "name",
            "description",
            "base_power",
            "base_anima_cost",
            "has_power_scaling",
        ]
        read_only_fields = fields


class RestrictionSerializer(serializers.ModelSerializer):
    """Serializer for Restriction lookup records."""

    # Use cached property to work with Prefetch(to_attr=) for SharedMemoryModel
    allowed_effect_type_ids = serializers.SerializerMethodField()

    class Meta:
        model = Restriction
        fields = ["id", "name", "description", "power_bonus", "allowed_effect_type_ids"]
        read_only_fields = fields

    def get_allowed_effect_type_ids(self, obj) -> list[int]:
        """Get effect type IDs, using cached property if available."""
        return [et.id for et in obj.cached_allowed_effect_types]


# =============================================================================
# Technique Serializers
# =============================================================================


class ConditionEffectSerializer(serializers.Serializer):
    """One condition a technique applies or strips (#2898)."""

    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    target_kind = serializers.CharField(read_only=True)
    minimum_success_level = serializers.IntegerField(read_only=True)
    stack_count = serializers.IntegerField(read_only=True)


class DamageEffectSerializer(serializers.Serializer):
    """One damage profile a technique resolves (#2898)."""

    damage_type = serializers.CharField(read_only=True, allow_null=True)
    damage_size_label = serializers.CharField(read_only=True)
    uses_equipped_weapon = serializers.BooleanField(read_only=True)
    ignores_soak = serializers.BooleanField(read_only=True)
    resistance_shift = serializers.IntegerField(read_only=True)
    bypasses_wards = serializers.BooleanField(read_only=True)
    minimum_success_level = serializers.IntegerField(read_only=True)


class CapabilityEffectSerializer(serializers.Serializer):
    """One Capability a cast of the technique gives (#2898, #5503, ADR-5503).

    What one cast can do; knowing the technique gives none of it. The summary
    sentence names it ("Grants: Flight.").
    """

    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    base_value = serializers.IntegerField(read_only=True)


class TreatmentEffectSerializer(serializers.Serializer):
    """One treatment a technique performs on cast (#3682)."""

    name = serializers.CharField(read_only=True)
    description = serializers.CharField(read_only=True)
    treats = serializers.CharField(read_only=True)
    target_kind = serializers.CharField(read_only=True)
    minimum_success_level = serializers.IntegerField(read_only=True)


class TechniqueEffectSummarySerializer(serializers.Serializer):
    """What a technique does — the ONE shape every technique surface shares (#2898).

    Serializes ``Technique.cached_effect_summary``. CG, the magic API, the
    in-scene cast list and the character sheet all embed this block, so they
    cannot drift apart the way four independent payloads did; each keeps only its
    own surface-specific extras alongside it.
    """

    relationship = serializers.CharField(read_only=True)
    hostile = serializers.BooleanField(read_only=True)
    target_type = serializers.CharField(read_only=True)
    reach = serializers.CharField(read_only=True)
    reach_hops = serializers.IntegerField(read_only=True)
    arena = serializers.CharField(read_only=True)
    anima_cost = serializers.IntegerField(read_only=True)
    applies = ConditionEffectSerializer(many=True, read_only=True)
    removes = ConditionEffectSerializer(many=True, read_only=True)
    damage = DamageEffectSerializer(many=True, read_only=True)
    treatments = TreatmentEffectSerializer(many=True, read_only=True)
    grants = CapabilityEffectSerializer(many=True, read_only=True)
    summary = serializers.CharField(read_only=True)
    is_underspecified = serializers.BooleanField(read_only=True)


class TechniqueFormSerializer(serializers.Serializer):
    """One form of a technique a given caster can work (#2901).

    Serializes a ``TechniqueFormPayload`` from
    ``world.magic.services.technique_forms.available_technique_forms``. Shared by
    the character sheet (full catalogue, locked forms included) and the in-scene
    cast list (unlocked only), so the two cannot describe the same character's
    options differently.

    ``resonance_name`` doubles as the token a player passes to
    ``cast <technique> variant=<resonance>``; the base form (``variant_id`` null)
    is reached with ``cast <technique> base``.
    """

    variant_id = serializers.IntegerField(read_only=True, allow_null=True)
    name = serializers.CharField(read_only=True)
    resonance_id = serializers.IntegerField(read_only=True, allow_null=True)
    resonance_name = serializers.CharField(read_only=True)
    intensity = serializers.IntegerField(read_only=True)
    control = serializers.IntegerField(read_only=True)
    is_default = serializers.BooleanField(read_only=True)
    is_locked = serializers.BooleanField(read_only=True)
    unlock_thread_level = serializers.IntegerField(read_only=True)
    thread_level = serializers.IntegerField(read_only=True)
    #: True when this form applies because it was bought early (#4099), before the
    #: caster's own thread reached it.
    is_early = serializers.BooleanField(read_only=True)
    effect_summary = TechniqueEffectSummarySerializer(read_only=True)


class TechniqueSerializer(serializers.ModelSerializer):
    """Serializer for Technique records with intensity and control stats."""

    tier = serializers.IntegerField(read_only=True)
    effect_summary = TechniqueEffectSummarySerializer(
        source="cached_effect_summary",
        read_only=True,
    )
    restriction_ids = serializers.PrimaryKeyRelatedField(
        source="restrictions",
        many=True,
        queryset=Restriction.objects.filter(kind=RestrictionKind.DESIGN),
        required=False,
    )
    target_spec = serializers.SerializerMethodField()

    class Meta:
        model = Technique
        fields = [
            "id",
            "name",
            "gift",
            "effect_type",
            "restriction_ids",
            "level",
            "intensity",
            "control",
            "anima_cost",
            "description",
            "action_category",
            "target_type",
            "reach",
            "reach_hops",
            "has_perceptible_effect",
            "tier",
            "target_spec",
            "effect_summary",
        ]
        read_only_fields = ["target_type"]

    @extend_schema_field(TargetSpecSerializer)
    def get_target_spec(self, obj: Technique) -> dict | None:
        """Derive and serialize the TargetSpec for this technique.

        Returns None for SELF-targeting techniques (no picker needed). For other
        cardinalities, returns the same shape as TargetSpecSerializer.
        """
        from actions.player_interface import _target_spec_for_technique_action  # noqa: PLC0415

        spec = _target_spec_for_technique_action(obj.pk)
        if spec is None:
            return None
        return {"kind": spec.kind, "cardinality": spec.cardinality}


# =============================================================================
# Gift Serializers
# =============================================================================


class GiftSerializer(serializers.ModelSerializer):
    """Serializer for Gift records with nested techniques."""

    affinity_breakdown = serializers.SerializerMethodField()
    # Use cached properties to work with Prefetch(to_attr=) for SharedMemoryModel
    resonances = serializers.SerializerMethodField()
    techniques = serializers.SerializerMethodField()
    # Use annotated field from queryset (avoids N+1)
    technique_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Gift
        fields = [
            "id",
            "name",
            "affinity_breakdown",
            "description",
            "resonances",
            "techniques",
            "technique_count",
        ]
        read_only_fields = fields

    def get_affinity_breakdown(self, obj) -> dict[str, int]:
        """Derive affinity from resonances' affiliated affinities."""
        return obj.get_affinity_breakdown()

    def get_resonances(self, obj) -> list[dict]:
        """Get resonances using cached property."""
        return ResonanceSerializer(obj.cached_resonances, many=True).data

    def get_techniques(self, obj) -> list[dict]:
        """Get techniques using cached property."""
        return TechniqueSerializer(obj.cached_techniques, many=True).data


class GiftCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating Gift records."""

    MIN_RESONANCES = 1
    MAX_RESONANCES = 2

    resonance_ids = serializers.PrimaryKeyRelatedField(
        source="resonances",
        many=True,
        queryset=Resonance.objects.all(),
    )

    class Meta:
        model = Gift
        fields = ["id", "name", "resonance_ids", "description"]

    def validate_resonance_ids(self, value):
        """Validate that gift has 1-2 resonances."""
        if len(value) < self.MIN_RESONANCES:
            msg = "Gift must have at least 1 resonance."
            raise serializers.ValidationError(msg)
        if len(value) > self.MAX_RESONANCES:
            msg = "Gift can have at most 2 resonances."
            raise serializers.ValidationError(msg)
        return value


class GiftListSerializer(serializers.ModelSerializer):
    """Lightweight serializer for Gift list views."""

    affinity_breakdown = serializers.SerializerMethodField()
    # Use annotated field from queryset (avoids N+1)
    technique_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Gift
        fields = [
            "id",
            "name",
            "affinity_breakdown",
            "description",
            "technique_count",
        ]
        read_only_fields = fields

    def get_affinity_breakdown(self, obj) -> dict[str, int]:
        """Derive affinity from resonances' affiliated affinities."""
        return obj.get_affinity_breakdown()


# =============================================================================
# Character Magic State Serializers
# =============================================================================


class CharacterAuraShareSerializer(serializers.ModelSerializer):
    """One affinity's share of an aura."""

    affinity_name = serializers.CharField(source="affinity.name", read_only=True)

    class Meta:
        model = CharacterAuraShare
        fields = ["affinity_id", "affinity_name", "percent", "settled_percent"]
        read_only_fields = fields


def aura_drift_readings(auras: list[CharacterAura]) -> "dict[int, DriftReading]":
    """Each aura's drift reading, read once, for serializer ``context["drift_readings"]``."""
    from world.magic.services.drift import drift_for  # noqa: PLC0415

    return {aura.pk: drift_for(aura.character) for aura in auras}


class AuraColorSerializer(serializers.Serializer):
    """One resonance in the picture of an aura (``AuraColorData``)."""

    name = serializers.CharField()
    affinity_name = serializers.CharField()
    color_hex = serializers.CharField()
    percent = serializers.FloatField()
    strength = serializers.IntegerField()
    strength_name = serializers.CharField(allow_blank=True)


class AuraPictureSerializer(serializers.Serializer):
    """The picture of an aura (``AuraPictureData``), for the API schema."""

    colors = AuraColorSerializer(many=True)
    strengths = serializers.IntegerField()
    soulfray_stage = serializers.IntegerField()
    soulfray_stages = serializers.IntegerField()
    soulfray_name = serializers.CharField(allow_blank=True)


class CharacterAuraSerializer(serializers.ModelSerializer):
    """Serializer for CharacterAura records."""

    shares = CharacterAuraShareSerializer(source="cached_shares", many=True, read_only=True)
    dominant_affinity = serializers.SerializerMethodField()
    dominant_affinity_display = serializers.SerializerMethodField()
    # #5123: whether the character is unsettled and the sentence naming what made them so.
    unsettled = serializers.SerializerMethodField()
    unsettled_line = serializers.SerializerMethodField()
    unsettled_affinity_name = serializers.SerializerMethodField()
    # #5642: the live picture, with what is kindled now and how far Soulfray has gone.
    picture = serializers.SerializerMethodField()

    class Meta:
        model = CharacterAura
        fields = [
            "id",
            "character",
            "shares",
            "dominant_affinity",
            "dominant_affinity_display",
            "unsettled",
            "unsettled_line",
            "unsettled_affinity_name",
            "picture",
            "glimpse_state",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "shares",
            "dominant_affinity",
            "dominant_affinity_display",
            "unsettled",
            "unsettled_line",
            "unsettled_affinity_name",
            "picture",
            "glimpse_state",
            "updated_at",
        ]

    def _reading(self, obj: CharacterAura) -> "DriftReading":
        """The aura's drift reading: the view's, read once per aura, else read now.

        ``context["drift_readings"]`` maps an aura's pk to its reading (``aura_drift_readings``).
        Without it (a staff write answering with the row it saved) the reading is taken here.
        """
        from world.magic.services.drift import drift_for  # noqa: PLC0415

        reading = self.context.get("drift_readings", {}).get(obj.pk)
        return reading if reading is not None else drift_for(obj.character)

    @extend_schema_field(AuraPictureSerializer(allow_null=True))
    def get_picture(self, obj: CharacterAura) -> "AuraPictureData | None":
        """The live picture, for the character's own player alone.

        The view puts it in ``context["aura_pictures"]`` (aura pk to picture) for the auras
        the caller plays. Anyone else, staff included, reads null here.
        """
        return self.context.get("aura_pictures", {}).get(obj.pk)

    def get_unsettled(self, obj: CharacterAura) -> bool:
        """True when an affinity other than the main one has grown past who they are."""
        return self._reading(obj).steps_past > 0

    def get_unsettled_line(self, obj: CharacterAura) -> str:
        """The sentence naming the resonance that made them unsettled; blank when settled."""
        from world.magic.services.drift import unsettled_line  # noqa: PLC0415

        return unsettled_line(self._reading(obj))

    def get_unsettled_affinity_name(self, obj: CharacterAura) -> str:
        """The affinity of the resonance that grew most past who they are; blank when settled.

        The one embracing it ("You become more ...", ``accept_aura_change``) names.
        """
        reading = self._reading(obj)
        leading = reading.leading_excess_resonance
        if reading.steps_past <= 0 or leading is None:
            return ""
        return leading.affinity.name

    def get_dominant_affinity(self, obj: CharacterAura) -> str:
        """The dominant affinity's name, blank before the aura holds any share."""
        return obj.dominant_affinity.name if obj.cached_shares else ""

    def get_dominant_affinity_display(self, obj: CharacterAura) -> str:
        """The dominant affinity's name for display."""
        return self.get_dominant_affinity(obj)


class GlimpseAxisAnswerSerializer(serializers.Serializer):
    """The answer to one axis of the Glimpse; an empty ``tag_ids`` clears the axis."""

    axis = serializers.ChoiceField(choices=GlimpseTagAxis.choices)
    tag_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=True)


class GlimpseSetTagsSerializer(serializers.Serializer):
    """Input for CharacterAuraViewSet.set_glimpse_tags (#2427).

    The answers to one or more axes, saved together or not at all (#5292): the sheet's
    editor stages a player's picks and sends them on one confirm, because an answer is
    final for the player once it is saved.
    """

    answers = GlimpseAxisAnswerSerializer(many=True, allow_empty=False)

    def validate_answers(self, value: list[dict]) -> list[dict]:
        axes = [answer["axis"] for answer in value]
        if len(axes) != len(set(axes)):
            msg = "Each part of the Glimpse is answered once."
            raise serializers.ValidationError(msg)
        return value


class GlimpseSetProseSerializer(serializers.Serializer):
    """Input for CharacterAuraViewSet.set_glimpse_prose (#2427)."""

    text = serializers.CharField(allow_blank=True)


class GlimpseDistinctionLinkSerializer(serializers.Serializer):
    """Input for CharacterAuraViewSet.link/unlink_glimpse_distinction (#2427)."""

    character_distinction_id = serializers.IntegerField()


class CharacterResonanceSerializer(serializers.ModelSerializer):
    """Serializer for CharacterResonance records."""

    resonance_name = serializers.CharField(
        source=_SOURCE_RESONANCE_NAME,
        read_only=True,
    )
    resonance_detail = ResonanceSerializer(source="resonance", read_only=True)

    class Meta:
        model = CharacterResonance
        fields = [
            "id",
            "character_sheet",
            "resonance",
            "resonance_name",
            "resonance_detail",
            "balance",
            "lifetime_earned",
            "claimed_at",
            "flavor_text",
        ]
        read_only_fields = ["id", "claimed_at"]


class CharacterGiftSerializer(serializers.ModelSerializer):
    """Serializer for CharacterGift records."""

    gift_name = serializers.CharField(
        source="gift.name",
        read_only=True,
    )
    gift_detail = GiftSerializer(source="gift", read_only=True)

    class Meta:
        model = CharacterGift
        fields = [
            "id",
            "character",
            "gift",
            "gift_name",
            "gift_detail",
            "acquired_at",
        ]
        read_only_fields = ["id", "acquired_at"]


class CharacterAnimaSerializer(serializers.ModelSerializer):
    """Serializer for CharacterAnima records."""

    band = serializers.SerializerMethodField()

    class Meta:
        model = CharacterAnima
        fields = [
            "id",
            "character",
            "current",
            "maximum",
            "band",
            "last_recovery",
        ]
        read_only_fields = ["id", "last_recovery"]

    def get_band(self, obj: CharacterAnima) -> str:
        """Qualitative anima word for status surfaces (#1446)."""
        return anima_band_for(obj.current, obj.maximum)


# =============================================================================
# Facet Serializers
# =============================================================================


class FacetSerializer(serializers.ModelSerializer):
    """Serializer for the flat Facet vocabulary."""

    class Meta:
        model = Facet
        fields = ["id", "name", "description"]
        read_only_fields = ["id"]


_FACET_NEEDS_A_NAME = "A facet needs a name."


class FacetCreateSerializer(serializers.Serializer):
    """A staff pick that names a facet not yet in the vocabulary (#4197)."""

    name = serializers.CharField(max_length=100)

    def validate_name(self, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise serializers.ValidationError(_FACET_NEEDS_A_NAME)
        return cleaned


class FacetMatchSerializer(FacetSerializer):
    """A facet the create endpoint answered with, and whether it already existed."""

    matched = serializers.BooleanField(read_only=True)

    class Meta(FacetSerializer.Meta):
        fields = [*FacetSerializer.Meta.fields, "matched"]


# =============================================================================
# Motif Serializers
# =============================================================================


class MotifResonanceAssociationSerializer(serializers.ModelSerializer):
    """Serializer for MotifResonanceAssociation records."""

    facet_name = serializers.CharField(source="facet.name", read_only=True)

    class Meta:
        model = MotifResonanceAssociation
        fields = ["id", "facet", "facet_name"]
        read_only_fields = ["id", "facet_name"]


class MotifResonanceStyleSerializer(serializers.ModelSerializer):
    """Serializer for MotifResonanceStyle records."""

    style_name = serializers.CharField(source="style.name", read_only=True)

    class Meta:
        model = MotifResonanceStyle
        fields = ["id", "style", "style_name"]
        read_only_fields = ["id", "style_name"]


class MotifResonanceSerializer(serializers.ModelSerializer):
    """Serializer for MotifResonance records with nested facet and style assignments."""

    resonance_name = serializers.CharField(source=_SOURCE_RESONANCE_NAME, read_only=True)
    facet_assignments = MotifResonanceAssociationSerializer(many=True, read_only=True)
    style_assignments = MotifResonanceStyleSerializer(many=True, read_only=True)

    class Meta:
        model = MotifResonance
        fields = [
            "id",
            "resonance",
            "resonance_name",
            "is_from_gift",
            "facet_assignments",
            "style_assignments",
        ]
        read_only_fields = ["id", "resonance_name"]


class MotifSerializer(serializers.ModelSerializer):
    """Serializer for Motif records with nested resonances."""

    resonances = MotifResonanceSerializer(many=True, read_only=True)

    class Meta:
        model = Motif
        fields = ["id", "description", "resonances"]
        read_only_fields = ["id"]


# =============================================================================
# Alteration Serializers
# =============================================================================


class PendingAlterationSerializer(serializers.ModelSerializer):
    """Read-only serializer for pending alterations shown on character sheet."""

    character_id = serializers.IntegerField(source="character.pk", read_only=True)
    character_name = serializers.SerializerMethodField()
    origin_affinity_name = serializers.CharField(
        source="origin_affinity.name",
        read_only=True,
    )
    origin_resonance_name = serializers.CharField(
        source="origin_resonance.name",
        read_only=True,
    )
    tier_display = serializers.CharField(
        source="get_tier_display",
        read_only=True,
    )
    tier_caps = serializers.SerializerMethodField()

    class Meta:
        model = PendingAlteration
        fields = [
            "id",
            "character_id",
            "character_name",
            "status",
            "tier",
            "tier_display",
            "tier_caps",
            "is_cosmetic",
            "origin_affinity_name",
            "origin_resonance_name",
            "triggering_scene",
            "created_at",
        ]

    def get_character_name(self, obj: PendingAlteration) -> str:
        """Return the presented persona name for the pending's sheet (#981)."""
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        return active_persona_for_sheet(obj.character).name

    def get_tier_caps(self, obj: PendingAlteration) -> dict:
        caps = ALTERATION_TIER_CAPS.get(obj.tier, {})
        if obj.is_cosmetic:
            # A cosmetic scar has no drawbacks: the form shows no magnitude pickers (#4501).
            return {**caps, "social_cap": 0, "weakness_cap": 0, "resonance_cap": 0}
        return caps


class LibraryEntrySerializer(serializers.ModelSerializer):
    """Read-only serializer for library browse cards."""

    name = serializers.CharField(
        source="condition_template.name",
        read_only=True,
    )
    player_description = serializers.CharField(
        source="condition_template.player_description",
        read_only=True,
    )
    observer_description = serializers.CharField(
        source="condition_template.observer_description",
        read_only=True,
    )
    origin_affinity_name = serializers.CharField(
        source="origin_affinity.name",
        read_only=True,
    )

    class Meta:
        model = MagicalAlterationTemplate
        fields = [
            "id",
            "name",
            "tier",
            "player_description",
            "observer_description",
            "origin_affinity_name",
            "weakness_magnitude",
            "resonance_bonus_magnitude",
            "social_reactivity_magnitude",
            "is_visible_at_rest",
        ]


def _check_scar_entry_line(value: str) -> str:
    """Refuse a scar entry line that is too long or holds a brace it cannot fill (#5422)."""
    from world.magic.services.alterations import scar_entry_line_text_problem  # noqa: PLC0415

    problem = scar_entry_line_text_problem(value)
    if problem:
        raise serializers.ValidationError(problem)
    return value


class AlterationResolutionSerializer(serializers.Serializer):
    """Write serializer for resolving a PendingAlteration."""

    # Use-as-is path
    library_template_id = serializers.PrimaryKeyRelatedField(
        queryset=MagicalAlterationTemplate.objects.filter(is_library_entry=True),
        required=False,
        allow_null=True,
    )

    # Author-from-scratch path
    name = serializers.CharField(max_length=60, min_length=3, required=False)
    player_description = serializers.CharField(required=False)
    observer_description = serializers.CharField(required=False)
    weakness_damage_type_id = serializers.PrimaryKeyRelatedField(
        queryset=DamageType.objects.all(),
        required=False,
        allow_null=True,
    )
    weakness_magnitude = serializers.IntegerField(
        min_value=0,
        default=0,
    )
    resonance_bonus_magnitude = serializers.IntegerField(
        min_value=0,
        default=0,
    )
    social_reactivity_magnitude = serializers.IntegerField(
        min_value=0,
        default=0,
    )
    is_visible_at_rest = serializers.BooleanField(default=False)
    parent_template_id = serializers.PrimaryKeyRelatedField(
        queryset=MagicalAlterationTemplate.objects.all(),
        required=False,
        allow_null=True,
    )
    body_region = serializers.ChoiceField(
        choices=BodyRegion.choices, required=False, allow_blank=True, default=""
    )
    sight_text = serializers.CharField(
        max_length=SCAR_SIGHT_TEXT_MAX_LENGTH,
        required=False,
        allow_blank=True,
        default="",
        validators=[_check_persona_line],
    )
    # The scar's entry line (#5422): checked with the rest by validate_alteration_resolution.
    entry_line = serializers.CharField(
        required=False, allow_blank=True, default="", trim_whitespace=True
    )
    own_entry_line = serializers.CharField(
        required=False, allow_blank=True, default="", trim_whitespace=True
    )

    def validate_entry_line(self, value: str) -> str:
        return _check_scar_entry_line(value)

    def validate_own_entry_line(self, value: str) -> str:
        return _check_scar_entry_line(value)

    def validate(self, attrs):
        """Run tier schema validation against the pending's constraints."""
        from world.magic.services import validate_alteration_resolution  # noqa: PLC0415
        from world.magic.services.alterations import (  # noqa: PLC0415
            LIBRARY_KEEPS_ITS_ENTRY_LINE,
            OWN_ENTRY_LINE_ALONE,
        )

        pending = self.context["pending"]
        is_staff = self.context["request"].user.is_staff
        # The entry-line refusals sit under their own boxes (#5422).
        if attrs.get("library_template_id") is not None and (
            attrs.get("entry_line") or attrs.get("own_entry_line")
        ):
            raise serializers.ValidationError({"entry_line": [LIBRARY_KEEPS_ITS_ENTRY_LINE]})
        if attrs.get("own_entry_line") and not attrs.get("entry_line"):
            raise serializers.ValidationError({"own_entry_line": [OWN_ENTRY_LINE_ALONE]})

        # If library template, validate library entry exists and no duplicate
        library_template = attrs.get("library_template_id")  # noqa: STRING_LITERAL
        if library_template is not None:
            library_errors = validate_alteration_resolution(
                pending_tier=pending.tier,
                pending_affinity_id=pending.origin_affinity_id,
                pending_resonance_id=pending.origin_resonance_id,
                payload={
                    "library_entry_pk": library_template.pk,
                    "entry_line": attrs.get("entry_line", ""),
                    "own_entry_line": attrs.get("own_entry_line", ""),
                },
                is_staff=is_staff,
                character_sheet=self.context.get("character_sheet"),
                is_cosmetic=pending.is_cosmetic,
            )
            if library_errors:
                raise serializers.ValidationError(library_errors)
            return attrs

        # Author-from-scratch: inject tier + origin from pending (not client-supplied).
        # weakness_damage_type_id holds a DamageType instance after PrimaryKeyRelatedField
        # validation — the service checks this key for truthiness, so passing the instance
        # directly is safe.
        payload = {
            "tier": pending.tier,
            "origin_affinity_id": pending.origin_affinity_id,
            "origin_resonance_id": pending.origin_resonance_id,
            **attrs,
        }
        errors = validate_alteration_resolution(
            pending_tier=pending.tier,
            pending_affinity_id=pending.origin_affinity_id,
            pending_resonance_id=pending.origin_resonance_id,
            payload=payload,
            is_staff=is_staff,
            character_sheet=self.context.get("character_sheet"),
            is_cosmetic=pending.is_cosmetic,
        )
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class MageScarSerializer(serializers.ModelSerializer):
    """A Mage Scar its bearer may place on the body and write a sight text for.

    A row is the ConditionInstance the character bears. ``body_region`` and ``sight_text``
    are what this character shows: their own value, else the scar template's. The caller
    passes ``character_names`` (``primary_persona_names_for``) and ``scar_looks``
    (``scar_looks_for``) in the context.
    """

    character_id = serializers.IntegerField(source="target_id", read_only=True)
    character_name = serializers.SerializerMethodField()
    name = serializers.CharField(source="condition.name", read_only=True)
    marks_body = serializers.BooleanField(
        source="condition.magical_alteration.marks_body", read_only=True
    )
    body_region = serializers.SerializerMethodField()
    sight_text = serializers.SerializerMethodField()

    class Meta:
        model = ConditionInstance
        fields = [
            "id",
            "character_id",
            "character_name",
            "name",
            "marks_body",
            "body_region",
            "sight_text",
        ]

    def get_character_name(self, obj: ConditionInstance) -> str:
        return self.context["character_names"].get(obj.target_id, "")

    def _own_look(self, obj: ConditionInstance) -> CharacterScarLook | None:
        key = (obj.target_id, obj.condition.magical_alteration.pk)
        return self.context["scar_looks"].get(key)

    def get_body_region(self, obj: ConditionInstance) -> str:
        return worn_scar_spot(self._own_look(obj), obj.condition.magical_alteration)

    def get_sight_text(self, obj: ConditionInstance) -> str:
        return worn_scar_sight_text(self._own_look(obj), obj.condition)


class MageScarLookSerializer(serializers.Serializer):
    """The body of a change to a scar's spot and sight text. A field left out is kept."""

    body_region = serializers.ChoiceField(
        choices=BodyRegion.choices, required=False, allow_blank=True
    )
    sight_text = serializers.CharField(
        max_length=SCAR_SIGHT_TEXT_MAX_LENGTH,
        required=False,
        allow_blank=True,
        validators=[_check_persona_line],
    )


class AlterationResolutionResponseSerializer(serializers.Serializer):
    """Wire shape returned by the resolve action."""

    status = serializers.CharField()
    event_id = serializers.IntegerField()


# =============================================================================
# Resonance Pivot Spec A — Phase 16 API serializers (§4.5, §5.6)
# =============================================================================


class ThreadResonanceRowSerializer(serializers.ModelSerializer):
    """One resonance a thread holds, with how much of it went in and whether it leads (#5123)."""

    resonance_id = serializers.IntegerField(read_only=True)
    resonance_name = serializers.CharField(source="resonance.name", read_only=True)
    leads = serializers.SerializerMethodField()

    class Meta:
        model = ThreadResonance
        fields = ["resonance_id", "resonance_name", "amount", "leads"]
        read_only_fields = fields

    def get_leads(self, obj: ThreadResonance) -> bool:
        """True for the row ``Thread.resonance`` copies (the largest amount)."""
        leading_id = self.context.get("leading_resonance_id")
        if leading_id is None:
            leading_id = obj.thread.resonance_id
        return obj.resonance_id == leading_id


def thread_rows_by_thread(threads: list[Thread]) -> dict[int, list[ThreadResonance]]:
    """Every resonance row of ``threads``, grouped by thread id, in one query (#5123).

    A list endpoint passes this through serializer ``context=`` as ``thread_rows``. It is
    not a ``to_attr`` prefetch on the threads: they are identity-mapped instances,
    so a prefetched list would stick to the shared instance and go stale across requests
    (see ``CharacterThreadHandler._rows_by_thread``).
    """
    grouped: dict[int, list[ThreadResonance]] = {thread.pk: [] for thread in threads}
    rows = ThreadResonance.objects.filter(thread__in=list(grouped)).select_related("resonance")
    for row in rows:
        grouped[row.thread_id].append(row)
    return grouped


class ThreadSerializer(serializers.ModelSerializer):
    """Serializer for Thread records (Spec A §4.5).

    Read: returns level / developed_points / resonance detail for display.
    Write: accepts target_kind + target_id + resonance + character_sheet_id to
    weave a new thread; target_id is resolved to the typed FK via ``create``
    which delegates to ``weave_thread``. ``character_sheet_id`` must identify
    a CharacterSheet on an active roster tenure belonging to the requesting
    account (staff may pass any sheet).

    Read-only computed fields (SerializerMethodFields):
    - level_cap: the character-level cap (compute_level_cap)
    - anchor_cap: the anchor-side cap (compute_anchor_cap)
    - effective_cap: min(level_cap, anchor_cap)
    """

    resonance_name = serializers.CharField(source=_SOURCE_RESONANCE_NAME, read_only=True)
    # #5123: every resonance the thread holds, leading one first; ``resonance`` above stays
    # the leading resonance.
    resonances = serializers.SerializerMethodField()
    # Null when any resonance may be imbued; a restricted Gift thread lists its Gift's set.
    target_id = serializers.IntegerField(write_only=True, required=True)
    # The anchor of a TRAIT / TECHNIQUE thread, read back so a combat pull dialog can offer
    # the threads related to what she is using (#5066); null for every other kind.
    target_trait_id = serializers.IntegerField(read_only=True, allow_null=True)
    target_technique_id = serializers.IntegerField(read_only=True, allow_null=True)
    # RELATIONSHIP_TRACK only (#2159, #3957): names the partner persona. target_id for
    # that kind is the RelationshipType CATALOG id — resolved against the caller's OWN
    # side (CharacterRelationship) toward that persona, which must hold an open label
    # of that type. Same identifier convention as the relationship write serializers:
    # a Persona pk, and the side is the one about exactly that face (#5403).
    target_persona_id = serializers.IntegerField(write_only=True, required=False, allow_null=True)
    character_sheet_id = serializers.IntegerField(write_only=True, required=True)
    name = serializers.CharField(required=False, allow_blank=True, default="")
    # The name a player calls the thread by (#5123): its own name, else its anchor's, so a
    # Gift thread (minted with no name) reads as its Gift. The same text telnet prints.
    display_name = serializers.SerializerMethodField()
    description = serializers.CharField(required=False, allow_blank=True, default="")
    level_cap = serializers.SerializerMethodField()
    anchor_cap = serializers.SerializerMethodField()
    effective_cap = serializers.SerializerMethodField()

    class Meta:
        model = Thread
        fields = [
            "id",
            "owner",
            "resonance",
            "resonance_name",
            "resonances",
            "target_kind",
            "target_id",
            "target_trait_id",
            "target_technique_id",
            "target_persona_id",
            "character_sheet_id",
            "name",
            "display_name",
            "description",
            "level",
            "developed_points",
            "level_cap",
            "anchor_cap",
            "effective_cap",
            "retired_at",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "owner",
            "display_name",
            "level",
            "developed_points",
            "level_cap",
            "anchor_cap",
            "effective_cap",
            "retired_at",
            "created_at",
            "updated_at",
        ]

    @extend_schema_field(serializers.CharField())
    def get_display_name(self, obj: Thread) -> str:
        """The thread's own name, else its anchor's (``thread_display_name``).

        A list view passes each relationship thread's open label in one query as
        ``context["open_labels"]``; a single thread reads its own.
        """
        from world.magic.crossing.handlers import thread_display_name  # noqa: PLC0415

        return thread_display_name(obj, self.context.get("open_labels"))

    @extend_schema_field(ThreadResonanceRowSerializer(many=True))
    def get_resonances(self, obj: Thread) -> list[dict]:
        """Every resonance row of the thread, the leading one first (#5123).

        A list view passes every row in one query as ``context["thread_rows"]``
        (``thread_rows_by_thread``); a single thread reads its own.
        """
        rows = self.context.get("thread_rows", {}).get(obj.pk)
        if rows is None:
            rows = ThreadResonance.objects.filter(thread=obj).select_related("resonance")
        return ThreadResonanceRowSerializer(
            rows, many=True, context={"leading_resonance_id": obj.resonance_id}
        ).data

    def get_level_cap(self, obj: Thread) -> int:
        """Return the character-level cap for this thread's owner (#4585)."""
        from world.magic.services.threads import compute_level_cap  # noqa: PLC0415

        return compute_level_cap(obj.owner)

    def get_anchor_cap(self, obj: Thread) -> int:
        """Return the anchor-side cap for this thread."""
        from world.magic.services.threads import compute_anchor_cap  # noqa: PLC0415

        return compute_anchor_cap(obj)

    def get_effective_cap(self, obj: Thread) -> int:
        """Return min(level_cap, anchor_cap)."""
        from world.magic.services.threads import compute_effective_cap  # noqa: PLC0415

        return compute_effective_cap(obj)

    def validate_target_kind(self, value: str) -> str:
        """Ensure the discriminator is a valid TargetKind."""
        if value not in TargetKind.values:
            msg = f"Unknown target_kind: {value!r}."
            raise serializers.ValidationError(msg)
        return value

    def validate_character_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve + ownership-check the caller-supplied character_sheet_id."""
        request = self.context.get("request")
        return _resolve_account_sheet(value, request)

    def validate(self, attrs: dict) -> dict:
        """Resolve target_id → a target model instance matching target_kind."""
        target_kind = attrs.get("target_kind")
        target_id = attrs.get("target_id")
        if target_kind is None or target_id is None:
            return attrs
        # ``character_sheet_id`` is already resolved to a CharacterSheet instance by
        # validate_character_sheet_id (field-level validators run before this
        # object-level validate()). Required to scope the RELATIONSHIP_TRACK/
        # RELATIONSHIP_CAPSTONE lookup below to the requester's own rows (#2033).
        character_sheet = attrs.get("character_sheet_id")
        partner_face = None
        if target_kind == TargetKind.RELATIONSHIP_TRACK:
            partner_face = self._resolve_partner_face(attrs.get("target_persona_id"))
        attrs["_target"] = self._resolve_target(
            target_kind, target_id, character_sheet, partner_face
        )
        return attrs

    @staticmethod
    def _resolve_partner_face(target_persona_id: int | None) -> "Persona":
        """Resolve ``target_persona_id`` to exactly that face (#5403).

        Same identifier convention as the relationship write serializers: the request
        names a Persona pk. Required for RELATIONSHIP_TRACK: a thread anchors to the
        caller's own side of a tie with one face, and ``target_id`` names a
        ``RelationshipType``, not a relationship row, so the face must be named directly
        (#2159, #3957).
        """
        from world.scenes.known_faces import known_persona  # noqa: PLC0415

        if target_persona_id is None:
            msg = "target_persona_id is required to weave a RELATIONSHIP_TRACK thread."
            raise serializers.ValidationError(msg)
        persona = known_persona(target_persona_id)
        if persona is None:
            msg = "Target persona not found."
            raise serializers.ValidationError(msg)
        return persona

    @staticmethod
    def _resolve_target(
        target_kind: str,
        target_id: int,
        character_sheet: CharacterSheet | None,
        partner_face: "Persona | None" = None,
    ) -> object:
        """Look up the target model instance for a given (target_kind, target_id).

        For RELATIONSHIP_TRACK/RELATIONSHIP_CAPSTONE, the lookup is scoped to rows
        owned by ``character_sheet`` (mirrors the telnet resolvers
        ``_resolve_track_anchor``/``_resolve_capstone_anchor`` in ``commands/weave.py``).
        Without this, any authenticated player could probe foreign relationship rows
        by id and distinguish "doesn't exist" from "exists but isn't mine" from the
        error message/status alone — an existence/ownership oracle over other
        players' secret relationship rows (#2033). Scoping the query means a foreign
        row now 404s exactly like a nonexistent one.
        """
        # In-function imports avoid app-boot circular deps (magic ↔ traits ↔ relationships).
        from world.covenants.models import CovenantRole  # noqa: PLC0415
        from world.items.models import Mantle  # noqa: PLC0415
        from world.magic.models import (  # noqa: PLC0415
            Facet,
            Gift,
            Technique as TechniqueModel,
        )
        from world.relationships.models import (  # noqa: PLC0415
            RelationshipCapstone,
        )
        from world.traits.models import Trait  # noqa: PLC0415

        if target_kind == TargetKind.RELATIONSHIP_TRACK:
            return ThreadSerializer._resolve_relationship_track_target(
                target_id, character_sheet, partner_face
            )

        model_map: dict[str, type] = {
            TargetKind.TRAIT: Trait,
            TargetKind.TECHNIQUE: TechniqueModel,
            TargetKind.RELATIONSHIP_CAPSTONE: RelationshipCapstone,
            TargetKind.FACET: Facet,
            TargetKind.COVENANT_ROLE: CovenantRole,
            TargetKind.MANTLE: Mantle,
            TargetKind.GIFT: Gift,
        }
        model = model_map.get(target_kind)
        if model is None:
            msg = f"Unsupported target_kind: {target_kind!r}."
            raise serializers.ValidationError(msg)
        lookup: dict[str, object] = {"pk": target_id}
        if target_kind == TargetKind.RELATIONSHIP_CAPSTONE:
            lookup["relationship__source"] = character_sheet
        try:
            return model.objects.get(**lookup)
        except model.DoesNotExist as exc:
            msg = f"{target_kind} target with id={target_id} does not exist."
            raise serializers.ValidationError(msg) from exc

    @staticmethod
    def _resolve_relationship_track_target(
        target_id: int,
        character_sheet: CharacterSheet | None,
        partner_face: "Persona | None",
    ) -> object:
        """Resolve the caller's OWN side (``CharacterRelationship``) toward ``partner_face``.

        ``target_id`` is a ``RelationshipType`` **catalog** id (#3957). Mirrors telnet's
        ``CmdWeaveThread._resolve_track_anchor``: the caller's own side must hold an open
        label of that type toward the named partner, else a friendly, alt-safe refusal.
        """
        from world.relationships.faces import own_side_toward  # noqa: PLC0415
        from world.relationships.models import RelationshipType  # noqa: PLC0415

        if partner_face is None:
            msg = "target_persona_id is required to weave a RELATIONSHIP_TRACK thread."
            raise serializers.ValidationError(msg)

        rel_type = RelationshipType.objects.filter(pk=target_id).first()
        side = own_side_toward(character_sheet, partner_face)
        if (
            rel_type is None
            or side is None
            or not side.open_labels().filter(type=rel_type).exists()
        ):
            msg = "No relationship of that type toward that character."
            raise serializers.ValidationError(msg)
        return side

    def create(self, validated_data: dict) -> Thread:
        """Delegate thread creation to ``WeaveThreadAction`` (telnet + web converge).

        The action wraps the ``weave_thread`` service (still the source of truth)
        so the web POST path runs through the same ``action.run()`` machinery as
        telnet. Eligibility failures surface as a 400 with the action's message.
        """
        from actions.definitions.threads import WeaveThreadAction  # noqa: PLC0415

        # character_sheet_id was replaced by the CharacterSheet instance in
        # validate_character_sheet_id — pop it before building kwargs.
        character_sheet = validated_data.pop("character_sheet_id")
        target = validated_data.pop("_target")
        validated_data.pop("target_id", None)
        validated_data.pop("target_persona_id", None)

        result = WeaveThreadAction().run(
            actor=character_sheet.character,
            target_kind=validated_data["target_kind"],
            target=target,
            resonance=validated_data["resonance"],
            name=validated_data.get("name", ""),
            description=validated_data.get("description", ""),
        )
        if not result.success:
            raise serializers.ValidationError({"detail": result.message})
        return result.data["thread"]


class RitualCheckConfigSerializer(serializers.ModelSerializer):
    """Nested read-only serializer for RitualCheckConfig.

    Exposes the check specification for rituals so the frontend
    detail panel can display stat/skill/check_type information.
    """

    stat_name = serializers.CharField(source="stat.name", read_only=True)
    skill_name = serializers.CharField(source="skill.name", read_only=True)
    specialization_id = serializers.PrimaryKeyRelatedField(source="specialization", read_only=True)
    primal_resonance_id = serializers.PrimaryKeyRelatedField(
        source="primal_resonance", read_only=True
    )
    primal_resonance_name = serializers.CharField(
        source="primal_resonance.name", read_only=True, allow_null=True
    )
    outward_resonance_id = serializers.PrimaryKeyRelatedField(
        source="outward_resonance", read_only=True
    )
    outward_resonance_name = serializers.CharField(
        source="outward_resonance.name", read_only=True, allow_null=True
    )
    check_type_id = serializers.PrimaryKeyRelatedField(source="check_type", read_only=True)
    check_type_name = serializers.SerializerMethodField()

    class Meta:
        from world.magic.models.ritual_check_config import (  # noqa: PLC0415
            RitualCheckConfig,
        )

        model = RitualCheckConfig
        fields = [
            "id",
            "stat",
            "stat_name",
            "skill",
            "skill_name",
            "specialization_id",
            "primal_resonance_id",
            "primal_resonance_name",
            "outward_resonance_id",
            "outward_resonance_name",
            "check_type_id",
            "check_type_name",
            "target_difficulty_level",
            "non_founder_target_difficulty_level",
        ]
        read_only_fields = fields

    def get_check_type_name(self, obj) -> str | None:
        """Return the name of the check type, or None if not set."""
        if obj.check_type_id is None:
            return None
        return obj.check_type.name


class RitualSerializer(serializers.ModelSerializer):
    """Serializer for Ritual (read-only list/detail).

    Exposes name, description, narrative_prose, dispatch metadata, the
    `input_schema` blob the frontend uses to render its perform form,
    `author_account_id` for client-side "authored by you" filtering,
    and the nested `check_config` when present.
    """

    author_account_id = serializers.PrimaryKeyRelatedField(
        source="author_account", read_only=True, allow_null=True
    )
    check_config = serializers.SerializerMethodField()
    is_imbuing = serializers.SerializerMethodField()
    viewer_can_edit = serializers.SerializerMethodField()

    class Meta:
        model = Ritual
        fields = [
            "id",
            "name",
            "description",
            "narrative_prose",
            "hedge_accessible",
            "glimpse_eligible",
            "execution_kind",
            "input_schema",
            "author_account_id",
            "viewer_can_edit",
            "check_config",
            "client_hosted",
            "participation_rule",
            "min_participants",
            "max_participants",
            "is_imbuing",
        ]
        read_only_fields = fields

    def get_check_config(self, obj: Ritual) -> dict | None:
        """Return nested check_config when present, else None."""
        config = obj.check_config_or_none
        if config is None:
            return None
        return RitualCheckConfigSerializer(config).data

    def get_viewer_can_edit(self, obj: Ritual) -> bool:
        """Whether the requester may edit this ritual (#5280).

        Read through the character the requester acts as, not the authoring account: the view
        passes that character's known ritual ids once as ``known_ritual_ids`` in the context.
        Without a request in the context nobody is the viewer, so it is False.
        """
        from world.magic.permissions import can_edit_ritual  # noqa: PLC0415

        request = self.context.get("request")
        if request is None:
            return False
        return can_edit_ritual(
            request.user, obj, known_ritual_ids=self.context.get("known_ritual_ids", set())
        )

    def get_is_imbuing(self, obj: Ritual) -> bool:
        """True for the Rite of Imbuing (2026-07 audit).

        Web imbuing resolves the ritual by this flag — the serializer never
        exposes ``service_function_path`` (server-internal), and the old
        client-side path filter matched a field that was never sent, so the
        Imbue button could not succeed on any server.
        """
        return is_imbuing_ritual(name=obj.name, service_function_path=obj.service_function_path)


class RitualCheckConfigPatchSerializer(serializers.Serializer):
    """Write serializer for the nested check_config on a PATCH.

    Only fields that players can meaningfully update are included. ``check_type_id`` is
    deliberately absent (#5222): the roll's check type is built from ``stat_id`` and
    ``skill_id`` by ``change_anima_check``, and a client that sends it has it dropped.
    All are optional (partial update semantics). FK fields accept integer PKs
    and are resolved to model instances in validate().
    """

    stat_id = serializers.IntegerField(required=False)
    skill_id = serializers.IntegerField(required=False)
    specialization_id = serializers.IntegerField(required=False, allow_null=True)
    target_difficulty_level = serializers.IntegerField(min_value=0, required=False)

    @staticmethod
    def _resolve_nullable_fk(
        attrs: dict,
        key: str,
        model: type,
        field_name: str,
        resolved: dict,
    ) -> None:
        """Resolve an optional nullable FK id to its model instance.

        Writes the resolved instance (or None) into *resolved[field_name]*.
        Raises ``ValidationError`` when the PK is non-null but not found.
        """
        if key not in attrs:
            return
        pk = attrs[key]
        if pk is None:
            resolved[field_name] = None
            return
        try:
            resolved[field_name] = model.objects.get(pk=pk)
        except model.DoesNotExist as exc:
            raise serializers.ValidationError({key: f"{model.__name__} not found."}) from exc

    def validate(self, attrs: dict) -> dict:
        """Resolve integer PK fields to model instances."""
        from world.magic.exceptions import AnimaCheckChangeError  # noqa: PLC0415
        from world.magic.services.anima import validate_anima_check_picks  # noqa: PLC0415
        from world.skills.models import Skill, Specialization  # noqa: PLC0415
        from world.traits.models import Trait, TraitType  # noqa: PLC0415

        resolved: dict = {}

        # Required (non-nullable) FK fields — only resolve if provided.
        if (val := attrs.get("stat_id")) is not None:
            try:
                resolved["stat"] = Trait.objects.get(pk=val, trait_type=TraitType.STAT)
            except Trait.DoesNotExist as exc:
                raise serializers.ValidationError({"stat_id": "Stat trait not found."}) from exc
        if (val := attrs.get("skill_id")) is not None:
            try:
                resolved["skill"] = Skill.objects.get(pk=val)
            except Skill.DoesNotExist as exc:
                raise serializers.ValidationError({"skill_id": "Skill not found."}) from exc

        # Nullable FK fields — resolve via helper.
        self._resolve_nullable_fk(
            attrs, "specialization_id", Specialization, "specialization", resolved
        )

        if "target_difficulty_level" in attrs:  # noqa: STRING_LITERAL
            resolved["target_difficulty_level"] = attrs["target_difficulty_level"]
        # Refuse a Magic skill here, in validation (#5222): ``update`` then writes nothing
        # onto the identity-mapped ritual or config for a PATCH that is going to be refused.
        try:
            validate_anima_check_picks(resolved.get("stat"), resolved.get("skill"))
        except AnimaCheckChangeError as exc:
            raise serializers.ValidationError({exc.field: exc.user_message}) from exc
        return resolved


class RitualPatchSerializer(serializers.ModelSerializer):
    """Write serializer for partial PATCH of player-authored Rituals.

    Handles top-level Ritual fields (name, description, narrative_prose) and
    optional nested ``check_config`` when the ritual has one. Rituals without a
    config silently ignore check_config if supplied.
    """

    check_config = RitualCheckConfigPatchSerializer(required=False)

    class Meta:
        model = Ritual
        fields = ["name", "description", "narrative_prose", "check_config"]

    def update(self, instance: Ritual, validated_data: dict) -> Ritual:
        """Update top-level fields then optionally update the check config."""
        from world.magic.exceptions import AnimaCheckChangeError  # noqa: PLC0415
        from world.magic.services.anima import change_anima_check  # noqa: PLC0415

        config_data = validated_data.pop("check_config", None)
        with transaction.atomic():
            ritual = super().update(instance, validated_data)
            config = instance.check_config_or_none
            if config_data and config is not None:
                # The roll follows the statistic and skill, so they go through the service.
                # It runs first: it refuses before writing anything, so a refusal leaves the
                # identity-mapped config as stored, with no other field set on it.
                stat = config_data.pop("stat", None)
                skill = config_data.pop("skill", None)
                try:
                    change_anima_check(config, stat=stat, skill=skill)
                except AnimaCheckChangeError as exc:
                    raise serializers.ValidationError(
                        {"check_config": {exc.field: exc.user_message}}
                    ) from exc
                for field, value in config_data.items():
                    setattr(config, field, value)
                config.save()
        return ritual


class ThreadWeavingTeachingOfferSerializer(serializers.ModelSerializer):
    """Serializer for ThreadWeavingTeachingOffer records (Spec A §4.5)."""

    unlock_target_kind = serializers.CharField(source="unlock.target_kind", read_only=True)
    unlock_display_name = serializers.CharField(source="unlock.display_name", read_only=True)
    unlock_xp_cost = serializers.IntegerField(source="unlock.xp_cost", read_only=True)
    # Anonymity-respecting display from RosterTenure.display_name — e.g. "2nd
    # player of Ariel". Replaces the raw teacher PK in the UI (#540). Path:
    # teacher (RosterTenure) → roster_entry → character_sheet → character.
    # ViewSet's select_related extends through this chain to avoid N+1.
    teacher_display_name = serializers.CharField(source="teacher.display_name", read_only=True)
    effective_xp_cost_for_viewer = serializers.SerializerMethodField()

    class Meta:
        model = ThreadWeavingTeachingOffer
        fields = [
            "id",
            "teacher",
            "teacher_display_name",
            "unlock",
            "unlock_target_kind",
            "unlock_display_name",
            "unlock_xp_cost",
            "effective_xp_cost_for_viewer",
            "pitch",
            "gold_cost",
        ]
        read_only_fields = fields

    def _get_viewer_sheets(self, request) -> list:
        """Return the viewer's active CharacterSheets, cached on the request object.

        Called once per list response — caches the result on ``request`` so that
        N rows do not trigger N tenant-resolution queries.
        """
        cache_attr = "_cached_viewer_sheets"  # noqa: STRING_LITERAL
        if not hasattr(request, cache_attr):
            setattr(
                request,
                cache_attr,
                list(CharacterSheet.objects.filter(played_by(request.user, ""))),
            )
        return getattr(request, cache_attr)

    def get_effective_xp_cost_for_viewer(self, obj: ThreadWeavingTeachingOffer) -> int | None:
        """Compute the Path-multiplied XP cost for the requesting learner.

        Returns the integer cost when the viewer has exactly one active tenure
        OR provides a ``learner_sheet_id`` query param to disambiguate.
        Returns ``None`` for ambiguous (multi-tenure, no key) or no-tenure cases.

        Uses ``_get_viewer_sheets`` so the tenant-resolution query fires only once
        per list response, not once per row.
        """
        from world.magic.services.threads import compute_thread_weaving_xp_cost  # noqa: PLC0415

        request = self.context.get("request")
        if request is None:
            return None

        sheets = self._get_viewer_sheets(request)
        if not sheets:
            return None
        if len(sheets) == 1:
            learner = sheets[0]
        else:
            # Multi-tenure: require explicit learner_sheet_id query param.
            requested_pk = request.query_params.get(  # noqa: STRING_LITERAL
                "learner_sheet_id"
            )
            if requested_pk is None:
                return None
            try:
                learner = next(s for s in sheets if s.pk == int(requested_pk))
            except (StopIteration, ValueError):
                return None

        return compute_thread_weaving_xp_cost(obj.unlock, learner)


class AcceptTeachingOfferSerializer(serializers.Serializer):
    """Serializer for accepting a ThreadWeavingTeachingOffer (Spec A §6.1).

    Optional ``learner_sheet_id`` disambiguates the learner when the requesting
    account has multiple active tenures (alt-guard).  The view provides the
    offer instance via serializer context as ``"offer"``.
    """

    learner_sheet_id = serializers.IntegerField(required=False, allow_null=True)

    def validate(self, attrs: dict) -> dict:  # type: ignore[override]
        """Resolve the learner sheet using the alt-guard helper."""
        from world.magic.services.auth import _resolve_actor_sheet  # noqa: PLC0415

        request = self.context["request"]
        learner = _resolve_actor_sheet(request, body_key="learner_sheet_id")  # noqa: STRING_LITERAL
        attrs["learner"] = learner
        return attrs

    def create(self, validated_data: dict) -> AcceptedTeachingOffer:  # type: ignore[override]
        """Dispatch through AcceptThreadWeavingOfferAction — one seam, not three shapes (#2116).

        Re-pointed from calling ``accept_thread_weaving_unlock`` directly so telnet
        (``CmdLearn``) and web converge on the same Action. Returns the unlock row and the
        action's own message and bonus (#4456), so the view needs no memo of the result.
        """
        from actions.definitions.gift_acquisition import (  # noqa: PLC0415
            AcceptThreadWeavingOfferAction,
        )

        learner = validated_data["learner"]
        offer = self.context["offer"]
        result = AcceptThreadWeavingOfferAction().run(actor=learner.character, offer_id=offer.pk)
        if not result.success:
            raise serializers.ValidationError(result.message)
        return AcceptedTeachingOffer(
            unlock=CharacterThreadWeavingUnlock.objects.get(pk=result.data["purchase_id"]),
            message=result.message,
            bonus_development_points=result.data["bonus_development_points"],
        )


# ---------------------------------------------------------------------------
# Gift/technique acquisition (#2116) — request shapes only.
#
# Validation-only, mirroring EntryFlourishRespondSerializer's contract: the view
# resolves the acting CharacterSheet and dispatches through the Actions in
# actions/definitions/gift_acquisition.py — no service calls here.
# ---------------------------------------------------------------------------


class PurchaseGiftUnlockRequestSerializer(serializers.Serializer):
    """Request shape for POST /api/magic/gift-unlocks/purchase/."""

    gift_unlock_id = serializers.IntegerField()
    teacher_tenure_id = serializers.IntegerField(required=False, allow_null=True)
    learner_sheet_id = serializers.IntegerField(required=False, allow_null=True)


class AcceptTechniqueOfferRequestSerializer(serializers.Serializer):
    """Request shape for POST /api/magic/technique-offers/accept/."""

    offer_id = serializers.IntegerField()
    learner_sheet_id = serializers.IntegerField(required=False, allow_null=True)


# ---------------------------------------------------------------------------
# Thread-pull preview (Spec A §5.6)
# ---------------------------------------------------------------------------


class PullActionContextSerializer(serializers.Serializer):
    """Wire shape for the optional ``action_context`` block in a pull preview.

    ``combat_encounter_id`` and ``target_persona_id`` are consumed by the
    preview path — the rest of the fields are accepted for forward-compatibility
    with the eventual authoring UI (the pre-commit preview doesn't care about
    action_kind or anchors_in_play; the full commit path validates those).

    ``target_persona_id`` (#2035) names the Persona the pull's action would be
    directed at — the same identifier shape as ``ApplicablePullsRequestSerializer``.
    The view resolves it to the live ``ObjectDB`` target and feeds it to
    ``preview_resonance_pull`` so a relationship-bond/Court-regard modulated
    amount is visible in the preview, matching what the commit path
    (``spend_resonance_for_pull``) would grant. Resolution is gated by
    ``can_perceive`` (mirrors ``_relationship_pull_would_have_effect`` /
    ``_court_pull_would_have_effect`` in ``pull_applicability.py``) — this is a
    free, repeatable, uncommitted read, so it must not become an oracle for
    probing private regard/relationship facts about personas the requester
    cannot perceive (see ADR-0086).
    """

    action_kind = serializers.CharField(required=False, allow_blank=True)
    anchors_in_play = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        default=list,
    )
    combat_encounter_id = serializers.IntegerField(required=False, allow_null=True)
    target_persona_id = serializers.IntegerField(required=False, allow_null=True)


class BurnPartRequestSerializer(serializers.Serializer):
    """One resonance of a burn, and the points of it she asks to burn (#5347)."""

    resonance_id = serializers.IntegerField()
    points = serializers.IntegerField(min_value=0)


class ThreadPullPreviewRequestSerializer(serializers.Serializer):
    """Request serializer for POST /api/magic/thread-pull-preview/.

    ``character_sheet_id`` is required and must identify a CharacterSheet the
    requesting account owns (staff may pass any sheet).
    """

    character_sheet_id = serializers.IntegerField(required=True)
    tier = serializers.IntegerField(required=True, min_value=1, max_value=3)
    # The threads may mix resonances; each is paid from its own (#5066).
    thread_ids = serializers.ListField(
        child=serializers.IntegerField(),
        allow_empty=False,
    )
    # #5347: the burn she has set, one part per resonance (any she holds) with the points she
    # asks of it. Left out, the burn preview covers the pull's paying resonances at 0 points.
    burn_parts = BurnPartRequestSerializer(many=True, required=False, default=list)
    # #5347: the object the cast is aimed at (a character, or the game object an NPC opponent
    # stands on), read for the affinity edge. A heal also names the wound it mends.
    target_id = serializers.IntegerField(required=False, allow_null=True)
    wound_id = serializers.IntegerField(required=False, allow_null=True)
    # #5123: thread id -> the id of the resonance paying for that thread; a thread left out
    # is paid by its leading resonance.
    payers = serializers.DictField(child=serializers.IntegerField(), required=False, default=dict)
    action_context = PullActionContextSerializer(required=False)
    # #1919: Optional scene-scoped params for social-action pull previews.
    # scene_id: when provided, the preview computes the combat/DANGER state
    # on the scene and returns anima_cost=0 when waived.
    # exclude_gift: when True, GIFT threads are rejected at preview time
    # (matching the charge-time excluded_kinds behavior for social pulls).
    scene_id = serializers.IntegerField(required=False, allow_null=True)
    exclude_gift = serializers.BooleanField(required=False, default=False)
    # #4736: the technique the pull rides. When given, the response's ``burn`` carries
    # the burn ceiling and the strain value of one burned point.
    technique_id = serializers.IntegerField(required=False, allow_null=True)

    def validate_character_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve + ownership-check the caller-supplied character_sheet_id."""
        request = self.context.get("request")
        return _resolve_account_sheet(value, request)

    def validate_burn_parts(self, value: list[dict]) -> list[dict]:
        """Refuse a resonance named twice: a burn has one part per resonance."""
        from world.magic.exceptions import ResonanceBurnInvalid  # noqa: PLC0415

        if len({part["resonance_id"] for part in value}) != len(value):
            raise serializers.ValidationError(ResonanceBurnInvalid.user_message)
        return value


class ResolvedPullEffectSerializer(serializers.Serializer):
    """Wire shape for a single ResolvedPullEffect row."""

    kind = serializers.CharField()
    authored_value = serializers.IntegerField(allow_null=True)
    # The exact thread-level multiplier (0.9 at level 9), not the rounded int a combat row
    # stores, so authored x multiplier reads the same as scaled_value (#5123).
    level_multiplier = serializers.DecimalField(
        source="level_multiplier_exact", max_digits=5, decimal_places=1, coerce_to_string=False
    )
    scaled_value = serializers.IntegerField()
    vital_target = serializers.CharField(allow_null=True)
    source_thread_id = serializers.SerializerMethodField()
    source_thread_level = serializers.IntegerField()
    source_tier = serializers.IntegerField()
    narrative_snippet = serializers.CharField()
    inactive = serializers.BooleanField()
    inactive_reason = serializers.CharField(allow_null=True)
    # #5123: the perk row names what it grants. A CAPABILITY_GRANT carries the capability's
    # name and its curved magnitude; a RESISTANCE names the damage type (null = all types).
    capability_name = serializers.SerializerMethodField()
    capability_value = serializers.IntegerField(source="capability_grant_value", allow_null=True)
    resistance_damage_type_name = serializers.SerializerMethodField()

    def get_source_thread_id(self, obj) -> int:
        """Expose the source thread's PK (the dataclass carries the Thread instance)."""
        return obj.source_thread.pk

    def get_capability_name(self, obj) -> str | None:
        """The granted capability's name, or None for any other kind of effect."""
        return obj.granted_capability.name if obj.granted_capability is not None else None

    def get_resistance_damage_type_name(self, obj) -> str | None:
        """The damage type a RESISTANCE mitigates, or None (all types, or not a resistance)."""
        damage_type = obj.resistance_damage_type
        return damage_type.name if damage_type is not None else None


class BurnPartPreviewSerializer(serializers.Serializer):
    """Wire shape for one resonance's row of the burn preview (#5347).

    ``ceiling`` is the most of this resonance she may burn now (intensity ceiling capped
    by the balance left after the pull). ``strain_units_per_point`` is what one burned
    point adds to her strain. ``hasty_fall`` is True when the burn falls at the pair rate.
    ``off_affinity`` is True when the resonance is not of the caster's affinity;
    ``corruption_affinity_name`` names the affinity whose corruption the burn leaves
    (null when none). ``balance`` is what she holds of it once the pull is paid,
    ``requested`` the points asked of it, and ``capped`` what they come to after that
    balance and the one ceiling shared by every part.
    """

    resonance_id = serializers.IntegerField()
    resonance_name = serializers.CharField()
    balance = serializers.IntegerField()
    requested = serializers.IntegerField()
    capped = serializers.IntegerField()
    ceiling = serializers.IntegerField()
    strain_units_per_point = serializers.DecimalField(max_digits=8, decimal_places=4)
    hasty_fall = serializers.BooleanField()
    off_affinity = serializers.BooleanField()
    corruption_affinity_name = serializers.CharField(allow_null=True)


class BurnPreviewSerializer(serializers.Serializer):
    """Wire shape for the burn numbers of a pull preview (#4736, #5347).

    ``ceiling`` is the one most she may burn now across every resonance (the intensity
    ceiling). ``available`` is False when no strain check is designated, or a resonance
    asked about has no Fall rate, so a burn is refused. ``ceiling_tier_name`` is the
    intensity tier the ceiling is read at. ``parts`` has one row per resonance. ``capped``
    is the points every part comes to after the balances and the one ceiling.
    """

    ceiling = serializers.IntegerField()
    capped = serializers.IntegerField()
    available = serializers.BooleanField()
    ceiling_tier_name = serializers.CharField(allow_null=True)
    parts = BurnPartPreviewSerializer(many=True)


class PayerOptionSerializer(serializers.Serializer):
    """One resonance that could pay for a pulled thread, with its cost and balance (#5123)."""

    resonance_id = serializers.IntegerField(source="resonance.pk")
    resonance_name = serializers.CharField(source="resonance.name")
    cost = serializers.IntegerField()
    balance = serializers.IntegerField()
    affordable = serializers.BooleanField()
    effects = ResolvedPullEffectSerializer(many=True)
    level_read = serializers.IntegerField()
    # The strength word staff wrote for the tier; players never see the rank or its levels.
    kindled_strength = serializers.CharField(
        source="kindled_strength.name", allow_null=True, default=None
    )
    # True for the one option a kindled boost makes the strongest read on this thread.
    stronger = serializers.BooleanField()
    # The warning when a place tests this resonance's affinity here; blank otherwise (#3771).
    place_hint = serializers.CharField(allow_blank=True)
    # The stage that warning speaks about, which the web colours it by.
    place_hint_stage = serializers.ChoiceField(choices=PlaceStage.choices, allow_null=True)


class ThreadPayerPreviewSerializer(serializers.Serializer):
    """Every held resonance as a payer option for one pulled thread (#5123)."""

    thread_id = serializers.IntegerField()
    options = PayerOptionSerializer(many=True)


class SafeAmountSerializer(serializers.Serializer):
    """How much of the Abyss a cast may burn safely, and what is past it (#5347).

    ``thread_share_percent`` is the Abyss's share of everything imbued in the pulled threads
    and ``spare_control`` is her control over her intensity; ``safe`` is the safe points from
    both. ``abyss_reached`` is the Abyssal points the burn reaches and ``surplus`` is what is
    past ``safe`` (0 when ``waived``, a fight nobody can die in).
    """

    thread_share_percent = serializers.IntegerField()
    spare_control = serializers.IntegerField()
    safe = serializers.IntegerField()
    abyss_reached = serializers.IntegerField()
    surplus = serializers.IntegerField()
    waived = serializers.BooleanField()


class PowerPreviewLineSerializer(serializers.Serializer):
    """One line of the cast's power preview (#5347).

    ``detail`` is the formula behind the line when it has one (an edge's); ``name`` is the
    resonance or affinity the line belongs to, blank when it has none.
    """

    kind = serializers.ChoiceField(choices=PowerLineKind.choices)
    label = serializers.CharField()
    value = serializers.IntegerField()
    detail = serializers.CharField(allow_blank=True)
    name = serializers.CharField(allow_blank=True)


class CastPowerPreviewSerializer(serializers.Serializer):
    """What the cast would be worth, line by line, with every roll at its middle (#5347).

    ``lines`` add up to ``total``. ``primal_alone_total`` is the total with every burned
    point moved to the cast's own resonance (``primal_alone_affinity_name`` names its
    affinity, ``primal_alone_points`` is the points moved), null when no burned part is of
    another affinity. ``corruption_percent`` is the part of an ordinary tick of corruption the
    cast leaves her, and ``surplus_waived`` is True in a fight nobody can die in.
    """

    lines = PowerPreviewLineSerializer(many=True)
    total = serializers.IntegerField()
    primal_alone_total = serializers.IntegerField(allow_null=True)
    primal_alone_affinity_name = serializers.CharField(allow_null=True)
    primal_alone_points = serializers.IntegerField()
    surplus_waived = serializers.BooleanField()
    corruption_percent = serializers.IntegerField()
    # #5347: what a place that tests the cast's affinity warns of, the cast card's own words,
    # the stage they speak about, and whether a failed resist would force its Abyss past safe.
    place_lines = serializers.ListField(child=serializers.CharField())
    place_stage = serializers.CharField(allow_null=True)
    place_forces_abyss = serializers.BooleanField()


class ThreadPullPreviewResponseSerializer(serializers.Serializer):
    """Response serializer for POST /api/magic/thread-pull-preview/.

    ``safe`` and ``power`` are null without ``technique_id``.
    """

    resonance_cost = serializers.IntegerField()
    anima_cost = serializers.IntegerField()
    affordable = serializers.BooleanField()
    resolved_effects = ResolvedPullEffectSerializer(many=True)
    capped_intensity = serializers.BooleanField()
    burn = BurnPreviewSerializer(allow_null=True)
    safe = SafeAmountSerializer(source="power.safe", allow_null=True)
    power = CastPowerPreviewSerializer(allow_null=True)
    per_thread = ThreadPayerPreviewSerializer(many=True)


# ---------------------------------------------------------------------------
# Ritual perform (Spec A §4.5)
# ---------------------------------------------------------------------------


_SAFE_KWARG_TYPES: tuple[type, ...] = (int, str, bool)


class RitualPerformRequestSerializer(serializers.Serializer):
    """Request serializer for POST /api/magic/rituals/perform/.

    ``kwargs`` carries ritual-specific parameters forwarded to the dispatched
    service function or flow. To keep the surface safe we only accept
    primitive values (``int | str | bool | None``) — authored rituals are
    internally controlled and know how to resolve any model references from
    those primitive keys.
    """

    character_sheet_id = serializers.IntegerField(required=True)
    ritual_id = serializers.PrimaryKeyRelatedField(
        queryset=Ritual.objects.all(),
        required=True,
    )
    kwargs = serializers.DictField(
        child=serializers.JSONField(allow_null=True),
        required=False,
        default=dict,
    )
    components = serializers.ListField(
        child=serializers.IntegerField(),
        required=False,
        default=list,
    )

    def validate_character_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve + ownership-check the caller-supplied character_sheet_id."""
        request = self.context.get("request")
        return _resolve_account_sheet(value, request)

    def validate_kwargs(self, value: dict) -> dict:
        """Restrict kwargs values to primitive types (int | str | bool | None)."""
        for key, val in value.items():
            if not isinstance(key, str):
                msg = "Ritual kwargs keys must be strings."
                raise serializers.ValidationError(msg)
            if val is None:
                continue
            if not isinstance(val, _SAFE_KWARG_TYPES):
                msg = f"Ritual kwargs[{key!r}] must be a primitive (int, str, bool, or null)."
                raise serializers.ValidationError(msg)
        return value

    def validate_components(self, value: list[int]) -> list[ItemInstance]:
        """Resolve component PKs to ItemInstances; ownership checked in validate()."""
        if not value:
            return []
        instances = list(ItemInstance.objects.filter(pk__in=value).select_related("quality_tier"))
        found_pks = {inst.pk for inst in instances}
        missing = set(value) - found_pks
        if missing:
            msg = f"ItemInstance(s) not found: {sorted(missing)}."
            raise serializers.ValidationError(msg)
        return instances

    def validate(self, attrs: dict) -> dict:
        """Cross-field validation: ensure components belong to the acting sheet.

        ``ItemInstance`` has no ``owner`` field — items are body-scoped via
        ``holder_character_sheet`` (#684), mirroring the ownership check in
        ``views_sanctum.py``'s ``SanctumViewSet.install``.
        """
        actor = attrs.get("character_sheet_id")
        self._validate_imbuing_payer(attrs, actor)
        instances = attrs.get("components") or []
        if actor is not None and instances:
            not_owned = [
                inst.pk for inst in instances if inst.holder_character_sheet_id != actor.pk
            ]
            if not_owned:
                msg = f"ItemInstance(s) not in your inventory: {sorted(not_owned)}."
                raise serializers.ValidationError(msg)
        return attrs

    @staticmethod
    def _validate_imbuing_payer(attrs: dict, sheet: CharacterSheet | None) -> None:
        """An imbue's ``resonance_id`` names a resonance the character holds (#5123).

        Left alone when absent (the thread's leading resonance pays) or not an integer
        (the view refuses that on its own).
        """
        ritual = attrs.get("ritual_id")
        resonance_id = (attrs.get("kwargs") or {}).get("resonance_id")
        if (
            sheet is None
            or ritual is None
            or not isinstance(resonance_id, int)
            or isinstance(resonance_id, bool)
            or not is_imbuing_ritual(
                name=ritual.name, service_function_path=ritual.service_function_path
            )
        ):
            return
        if not CharacterResonance.objects.filter(
            character_sheet=sheet, resonance_id=resonance_id
        ).exists():
            msg = "You do not hold that resonance."
            raise serializers.ValidationError({"resonance_id": msg})


# =============================================================================
# Resonance Pivot Spec C — Pose Endorsement API serializer (Task 23)
# =============================================================================


class _EndorsementFacesMixin:
    """An endorsement row names each character only to a viewer who may link the face (#5403)."""

    context: dict

    def to_representation(self, instance: EndorsementBase) -> dict:
        data = super().to_representation(instance)
        request = self.context.get("request")
        data["endorsee_sheet"] = sheet_id_for_request(
            request, sheet_id=instance.endorsee_sheet_id, face=instance.persona_snapshot
        )
        # A row from before the endorser's face was recorded names them to nobody else.
        data["endorser_sheet"] = sheet_id_for_request(
            request, sheet_id=instance.endorser_sheet_id, face=instance.endorser_persona
        )
        return data


class PoseEndorsementSerializer(_EndorsementFacesMixin, serializers.ModelSerializer):
    """Serializer for PoseEndorsement create + read (Spec C Task 23).

    Write: accepts ``interaction`` + ``resonance`` PKs from the request body. ``resonance`` is
    optional when the pose's author reached for one (#5308), which is then the resonance
    endorsed; the action asks "Which resonance?" for a pose that did not. On a pose that
    named none, any resonance is saved waiting for the poser to accept it
    (``awaiting_acceptance`` is true on the row that comes back, #5327).
    The ``endorser_sheet`` is resolved from the requesting account in the
    view (``PoseEndorsementViewSet.perform_create``) and injected via
    ``serializer.save(endorser_sheet=sheet)``.

    Read: all fields are present; read-only fields cannot be supplied by the
    client.
    """

    class Meta:
        model = PoseEndorsement
        fields = [
            "id",
            "endorser_sheet",
            "endorsee_sheet",
            "interaction",
            "resonance",
            "persona_snapshot",
            "created_at",
            "settled_at",
            "granted_amount",
            "awaiting_acceptance",
        ]
        read_only_fields = [
            "endorser_sheet",
            "endorsee_sheet",
            "persona_snapshot",
            "created_at",
            "settled_at",
            "granted_amount",
            "awaiting_acceptance",
        ]
        extra_kwargs: ClassVar[dict[str, dict[str, bool]]] = {"resonance": {"required": False}}

    def create(self, validated_data: dict) -> PoseEndorsement:
        """Delegate to ``PoseEndorseAction`` (telnet + web converge on action.run())."""
        from actions.definitions.endorsements import PoseEndorseAction  # noqa: PLC0415

        endorser_sheet = validated_data.pop("endorser_sheet")
        result = PoseEndorseAction().run(
            actor=endorser_sheet.character,
            interaction=validated_data["interaction"],
            resonance=validated_data.get("resonance"),
            confirm=True,
        )
        if not result.success:
            raise serializers.ValidationError({"detail": result.message})
        return result.data["endorsement"]


class ChangePoseEndorsementSerializer(serializers.Serializer):
    """Body of ``POST /api/magic/pose-endorsements/<pk>/change/`` (#5327): the new pick."""

    resonance = serializers.PrimaryKeyRelatedField(queryset=Resonance.objects.all())


# =============================================================================
# Resonance Pivot Spec C — Scene Entry Endorsement API serializer (Task 24)
# =============================================================================


class SceneEntryEndorsementSerializer(_EndorsementFacesMixin, serializers.ModelSerializer):
    """Serializer for SceneEntryEndorsement create + read (Spec C Task 24).

    Write: accepts ``endorsee_sheet`` + ``scene`` + ``resonance`` PKs from the
    request body. The ``endorser_sheet`` is resolved from the requesting account
    in the view (``SceneEntryEndorsementViewSet.perform_create``) and injected
    via ``serializer.save(endorser_sheet=sheet)``.

    No DELETE — scene-entry endorsements are immutable at creation (grant fires
    immediately). Reversal is deferred to the ResonanceGrantReversal PR.
    """

    class Meta:
        model = SceneEntryEndorsement
        fields = [
            "id",
            "endorser_sheet",
            "endorsee_sheet",
            "scene",
            "entry_interaction",
            "resonance",
            "persona_snapshot",
            "granted_amount",
            "created_at",
        ]
        read_only_fields = [
            "endorser_sheet",
            "entry_interaction",
            "persona_snapshot",
            "granted_amount",
            "created_at",
        ]

    def create(self, validated_data: dict) -> SceneEntryEndorsement:
        """Delegate to ``SceneEntryEndorseAction`` (telnet + web converge on action.run())."""
        from actions.definitions.endorsements import SceneEntryEndorseAction  # noqa: PLC0415

        endorser_sheet = validated_data.pop("endorser_sheet")
        result = SceneEntryEndorseAction().run(
            actor=endorser_sheet.character,
            endorsee_sheet=validated_data["endorsee_sheet"],
            scene=validated_data["scene"],
            resonance=validated_data["resonance"],
        )
        if not result.success:
            raise serializers.ValidationError({"detail": result.message})
        return result.data["endorsement"]


# =============================================================================
# Magical-Aesthetic Axis Phase C — StylePresentationEndorsement (Task C3, #1152)
# =============================================================================


class StylePresentationEndorsementSerializer(_EndorsementFacesMixin, serializers.ModelSerializer):
    """Serializer for StylePresentationEndorsement create + read (Phase C Task C3, #1152).

    Write: accepts ``endorsee_sheet`` + ``scene`` + ``resonance`` PKs from the
    request body. The ``endorser_sheet`` is resolved from the requesting account
    in the view (``StylePresentationEndorsementViewSet.perform_create``) and
    injected via ``serializer.save(endorser_sheet=sheet)``.

    Mirrors ``SceneEntryEndorsementSerializer`` — no DELETE (grant fires immediately;
    reversal deferred to ResonanceGrantReversal).
    """

    class Meta:
        model = StylePresentationEndorsement
        fields = [
            "id",
            "endorser_sheet",
            "endorsee_sheet",
            "scene",
            "resonance",
            "persona_snapshot",
            "granted_amount",
            "created_at",
        ]
        read_only_fields = [
            "endorser_sheet",
            "persona_snapshot",
            "granted_amount",
            "created_at",
        ]

    def create(self, validated_data: dict) -> StylePresentationEndorsement:
        """Delegate to ``StylePresentationEndorseAction`` (telnet + web converge)."""
        from actions.definitions.endorsements import StylePresentationEndorseAction  # noqa: PLC0415

        endorser_sheet = validated_data.pop("endorser_sheet")
        result = StylePresentationEndorseAction().run(
            actor=endorser_sheet.character,
            endorsee_sheet=validated_data["endorsee_sheet"],
            scene=validated_data["scene"],
            resonance=validated_data["resonance"],
        )
        if not result.success:
            raise serializers.ValidationError({"detail": result.message})
        return result.data["endorsement"]


# =============================================================================
# Resonance Pivot Spec C — ResonanceGrant read-only ledger (Task 25)
# =============================================================================


class ResonanceGrantSerializer(serializers.ModelSerializer):
    """Read-only serializer for ResonanceGrant audit ledger rows (Spec C Task 25).

    ``bonus_percent`` and ``bonus_outcome`` (the outcome tier's name, null when the gain rolled
    no bonus check) say what the bonus check added to ``amount`` (#5308). ``nullified_at`` is
    when staff or the scene's GM undid the gain, null while it stands (#5327).
    """

    bonus_outcome = serializers.CharField(
        source="bonus_outcome.name", read_only=True, allow_null=True, default=None
    )

    class Meta:
        model = ResonanceGrant
        fields = [
            "id",
            "character_sheet",
            "resonance",
            "amount",
            "bonus_percent",
            "bonus_outcome",
            "source",
            "granted_at",
            "nullified_at",
            "source_room_profile",
            "source_staff_account",
            "source_pose_endorsement",
            "source_scene_entry_endorsement",
        ]
        read_only_fields = fields


# =============================================================================
# Resonance Pivot Spec B — Soul Tether API serializers (Phase 11)
# =============================================================================

# Error messages — module constants keep tests stable and satisfy STRING_LITERAL.
_ERR_SOUL_TETHER_NOT_FOUND = "Soul Tether relationship not found."
_ERR_RESONANCE_NOT_FOUND = "Resonance not found."
_ERR_MAX_UNITS_POSITIVE = "max_units must be a positive integer."
_ERR_UNITS_ACCEPTED_NON_NEGATIVE = "units_accepted must be zero or greater."
_ERR_SCENE_NOT_FOUND = "Scene not found."


class SoulTetherDetailSerializer(serializers.Serializer):
    """Read serializer for GET /api/magic/soul-tether/{relationship_id}/.

    Returns tether state: Hollow current/max, Thread levels, Sineater stats,
    and role information. Accepts a CharacterRelationship (either direction).
    """

    relationship_id = serializers.IntegerField(read_only=True, source="pk")
    is_soul_tether = serializers.BooleanField(read_only=True)
    soul_tether_role = serializers.CharField(read_only=True)

    # Derived state via SerializerMethodField
    sinner_sheet_id = serializers.SerializerMethodField()
    sineater_sheet_id = serializers.SerializerMethodField()
    hollow_current = serializers.SerializerMethodField()
    hollow_max = serializers.SerializerMethodField()
    sineater_lifetime_helped = serializers.SerializerMethodField()
    sinner_corruption_stage = serializers.SerializerMethodField()
    sineater_strain_stage = serializers.SerializerMethodField()
    mire = serializers.SerializerMethodField()

    def _resolve_directions(self, obj: object) -> tuple[object, object]:
        """Return (sinner_relationship, sineater_relationship) for this tether.

        Handles either direction being passed as ``obj``.
        """
        from world.magic.constants import SoulTetherRole  # noqa: PLC0415
        from world.relationships.models import CharacterRelationship  # noqa: PLC0415

        if obj.soul_tether_role == SoulTetherRole.SINNER:  # type: ignore[union-attr]
            outgoing = obj
            incoming = CharacterRelationship.objects.filter(
                source=obj.target,  # type: ignore[union-attr]
                target=obj.source,  # type: ignore[union-attr]
                is_soul_tether=True,
            ).first()
        else:
            incoming = obj
            outgoing = CharacterRelationship.objects.filter(
                source=obj.target,  # type: ignore[union-attr]
                target=obj.source,  # type: ignore[union-attr]
                is_soul_tether=True,
            ).first()
        return outgoing, incoming

    def get_sinner_sheet_id(self, obj: object) -> int | None:
        """Return the Sinner's CharacterSheet PK."""
        outgoing, _ = self._resolve_directions(obj)
        if outgoing is None:
            return None
        return outgoing.source_id  # type: ignore[union-attr]

    def get_sineater_sheet_id(self, obj: object) -> int | None:
        """Return the Sineater's CharacterSheet PK."""
        outgoing, _ = self._resolve_directions(obj)
        if outgoing is None:
            return None
        return outgoing.target_id  # type: ignore[union-attr]

    def get_hollow_current(self, obj: object) -> int:
        """Return the Sinner's current Hollow capacity (from the capstone Thread)."""
        from world.magic.constants import TargetKind  # noqa: PLC0415
        from world.magic.models import Thread  # noqa: PLC0415

        outgoing, _ = self._resolve_directions(obj)
        if outgoing is None:
            return 0
        sinner_sheet = outgoing.source  # type: ignore[union-attr]
        capstone = outgoing.capstones.filter(is_ritual_capstone=True).first()  # type: ignore[union-attr]
        if capstone is None:
            return 0
        thread = Thread.objects.filter(
            owner=sinner_sheet,
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            target_capstone=capstone,
            retired_at__isnull=True,
        ).first()
        return thread.hollow_current if thread is not None else 0

    def get_hollow_max(self, obj: object) -> int:
        """Return the Sinner's Hollow maximum (``_compute_hollow_max``, thread rung × mult)."""
        from world.magic.constants import TargetKind  # noqa: PLC0415
        from world.magic.models import Thread  # noqa: PLC0415

        outgoing, _ = self._resolve_directions(obj)
        if outgoing is None:
            return 0
        sinner_sheet = outgoing.source  # type: ignore[union-attr]
        capstone = outgoing.capstones.filter(is_ritual_capstone=True).first()  # type: ignore[union-attr]
        if capstone is None:
            return 0
        thread = Thread.objects.filter(
            owner=sinner_sheet,
            target_kind=TargetKind.RELATIONSHIP_CAPSTONE,
            target_capstone=capstone,
            retired_at__isnull=True,
        ).first()
        if thread is None:
            return 0
        from world.magic.services.soul_tether import _compute_hollow_max  # noqa: PLC0415

        return _compute_hollow_max(thread)

    def get_sineater_lifetime_helped(self, obj: object) -> int:
        """Return the Sineater's total lifetime_helped across all resonances for this bond."""
        from world.magic.models import CharacterResonance  # noqa: PLC0415

        outgoing, _ = self._resolve_directions(obj)
        if outgoing is None:
            return 0
        sineater_sheet = outgoing.target  # type: ignore[union-attr]
        result = CharacterResonance.objects.filter(
            character_sheet=sineater_sheet,
        ).values_list("lifetime_helped", flat=True)
        return sum(result)

    def get_sinner_corruption_stage(self, obj: object) -> int:
        """Return the Sinner's highest corruption stage across all resonances."""
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        outgoing, _ = self._resolve_directions(obj)
        if outgoing is None:
            return 0
        sinner_sheet = outgoing.source  # type: ignore[union-attr]
        # Find highest stage_order among all active Corruption ConditionInstances
        instances = ConditionInstance.objects.filter(
            target=sinner_sheet.character,
            condition__corruption_resonance__isnull=False,
        ).select_related("current_stage")
        stages = [
            inst.current_stage.stage_order for inst in instances if inst.current_stage is not None
        ]
        return max(stages) if stages else 0

    def get_sineater_strain_stage(self, obj: object) -> int:
        """Return the Sineater's current Tether Strain severity (or 0 if none)."""
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        _, incoming = self._resolve_directions(obj)
        if incoming is None:
            return 0
        sineater_sheet = incoming.source  # type: ignore[union-attr]
        strain = ConditionInstance.objects.filter(
            target=sineater_sheet.character,
            condition__name="Tether Strain",
        ).first()
        return strain.severity if strain is not None else 0

    @extend_schema_field(MireForSinnerSerializer(many=True))
    def get_mire(self, obj: object) -> list[dict]:
        """The Mire the viewing Sineater carries for this bond's Sinner (#5177).

        Empty unless the requester plays the Sineater: the Sinner is never told how much their
        Sineater carries for them. At most one entry, the bond's own Sinner.
        """
        from world.magic.services.mire import mire_for_sinner  # noqa: PLC0415

        outgoing, _ = self._resolve_directions(obj)
        request = self.context.get("request")
        if outgoing is None or request is None:
            return []
        plays_sineater = any(
            entry.character_sheet_id == outgoing.target_id
            for entry in request.user.cached_roster_entries
        )
        if not plays_sineater:
            return []
        carried = mire_for_sinner(outgoing.target, outgoing.source_id)
        if carried is None:
            return []
        return MireForSinnerSerializer([carried], many=True).data


class SoulTetherRescueSerializer(serializers.Serializer):
    """Write serializer for the rescue ritual (Spec B §9).

    The Sineater performs the ritual on the Sinner. Both must be in the same scene.
    """

    actor_sheet_id = serializers.IntegerField()
    sinner_sheet_id = serializers.IntegerField()
    resonance_id = serializers.IntegerField()
    scene_id = serializers.IntegerField()

    def validate_actor_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve Sineater sheet with ownership check."""
        request = self.context.get("request")
        return _resolve_account_sheet(value, request)

    def validate_sinner_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve Sinner sheet."""
        return _resolve_sheet_pk(value)

    def validate_resonance_id(self, value: int) -> "Resonance":
        """Resolve resonance by PK."""
        return _resolve_resonance_pk(value)

    def validate_scene_id(self, value: int) -> object:
        """Resolve scene by PK."""
        return _resolve_scene_pk(value)

    def create(self, validated_data: dict) -> object:
        """Delegate to perform_soul_tether_rescue; surface typed errors as 400."""
        from world.magic.exceptions import SoulTetherError  # noqa: PLC0415
        from world.magic.services.soul_tether import perform_soul_tether_rescue  # noqa: PLC0415

        try:
            return perform_soul_tether_rescue(
                sineater_sheet=validated_data["actor_sheet_id"],
                sinner_sheet=validated_data["sinner_sheet_id"],
                resonance=validated_data["resonance_id"],
                components=[],
                scene=validated_data["scene_id"],
            )
        except SoulTetherError as exc:
            raise serializers.ValidationError(exc.user_message) from exc


class RescueOutcomeSerializer(serializers.Serializer):
    """Read serializer for RescueOutcome payloads."""

    severity_reduced = serializers.IntegerField()
    sinner_stage_at_start = serializers.IntegerField()
    sinner_stage_at_end = serializers.IntegerField()
    sineater_strain_taken = serializers.IntegerField()
    protagonism_lock_lifted = serializers.BooleanField()
    audit_row_id = serializers.SerializerMethodField()

    def get_audit_row_id(self, obj: object) -> int:
        """Return the SoulTetherRescue audit row PK."""
        return obj.audit_row.pk  # type: ignore[union-attr]


class DissolveSerializer(serializers.Serializer):
    """Write serializer for dissolving a Soul Tether (Spec B §13).

    Either party may dissolve; ``actor_sheet_id`` is validated for ownership.
    ``relationship_id`` is the PK of *either* directional CharacterRelationship row.
    """

    actor_sheet_id = serializers.IntegerField()
    relationship_id = serializers.IntegerField()

    def validate_actor_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve actor sheet with ownership check."""
        request = self.context.get("request")
        return _resolve_account_sheet(value, request)

    def validate_relationship_id(self, value: int) -> object:
        """Resolve the CharacterRelationship, verifying it is an active Soul Tether."""
        from world.relationships.models import CharacterRelationship  # noqa: PLC0415

        try:
            rel = CharacterRelationship.objects.get(pk=value)
        except CharacterRelationship.DoesNotExist as exc:
            raise serializers.ValidationError(_ERR_SOUL_TETHER_NOT_FOUND) from exc
        if not rel.is_soul_tether:
            raise serializers.ValidationError(_ERR_SOUL_TETHER_NOT_FOUND)
        return rel

    def create(self, validated_data: dict) -> object:
        """Delegate to dissolve_soul_tether; surface typed errors as 400.

        Returns the relationship object post-dissolution as the DRF ``create()``
        contract requires a non-None return value from non-ModelSerializer.create().
        """
        from world.magic.exceptions import SoulTetherError  # noqa: PLC0415
        from world.magic.services.soul_tether import dissolve_soul_tether  # noqa: PLC0415

        relationship = validated_data["relationship_id"]
        actor_sheet: CharacterSheet = validated_data["actor_sheet_id"]
        try:
            dissolve_soul_tether(
                relationship_id=relationship.pk,
                initiator_sheet=actor_sheet,
            )
        except SoulTetherError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        return relationship


class SineatingPendingOfferSerializer(serializers.ModelSerializer):
    """Sineater-facing view of a pending Sineating offer (inbox UI).

    Read-only. Scoped to the authenticated user's character sheets as Sineater.
    """

    sinner_persona_name = serializers.SerializerMethodField()
    sinner_sheet_id = serializers.IntegerField(read_only=True)
    scene_name = serializers.CharField(source="scene.name", read_only=True)
    resonance_id = serializers.IntegerField(read_only=True)
    resonance_name = serializers.CharField(source="resonance.name", read_only=True)

    class Meta:
        from world.magic.models.soul_tether import (  # noqa: PLC0415
            SineatingPendingOffer,
        )

        model = SineatingPendingOffer
        fields = [
            "id",
            "sinner_sheet_id",
            "sinner_persona_name",
            "scene_id",
            "scene_name",
            "resonance_id",
            "resonance_name",
            "units_offered",
            "created_at",
        ]
        read_only_fields = fields

    def get_sinner_persona_name(self, obj: object) -> str:
        """Return the Sinner's IC display name via their primary persona."""
        return obj.sinner_sheet.display_ic()  # type: ignore[union-attr]


class PendingStageAdvanceOfferSerializer(serializers.ModelSerializer):
    """Sineater-facing view of a pending stage-advance bonus offer (Task 1.7).

    Read-only. Scoped to the authenticated user's character sheets as Sineater.
    The ``expires_at`` field lets the UI show a countdown before the offer lapses.
    """

    sinner_persona_name = serializers.SerializerMethodField()
    sinner_sheet_id = serializers.IntegerField(read_only=True)
    scene_id = serializers.IntegerField(read_only=True)
    scene_name = serializers.CharField(source="scene.name", read_only=True)
    resonance_id = serializers.IntegerField(read_only=True)

    class Meta:
        from world.magic.models.soul_tether import (  # noqa: PLC0415
            PendingStageAdvanceOffer,
        )

        model = PendingStageAdvanceOffer
        fields = [
            "id",
            "sinner_sheet_id",
            "sinner_persona_name",
            "scene_id",
            "scene_name",
            "resonance_id",
            "sinner_corruption_stage",
            "commit_units_max",
            "strain_cost_per_unit",
            "created_at",
            "expires_at",
        ]
        read_only_fields = fields

    def get_sinner_persona_name(self, obj: object) -> str:
        """Return the Sinner's IC display name via their primary persona."""
        return obj.sinner_sheet.display_ic()  # type: ignore[union-attr]


class StageAdvanceRespondSerializer(serializers.Serializer):
    """Write serializer for the Sineater's response to a stage-advance prompt (Spec B §8.1).

    The pending offer row is the canonical source of truth for resonance, max units,
    and expiry — the caller only needs to identify the pair and supply their choice.
    ``units_committed=0`` means decline.
    """

    sinner_sheet_id = serializers.IntegerField()
    sineater_sheet_id = serializers.IntegerField()
    units_committed = serializers.IntegerField(min_value=0)

    def validate_sineater_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve + ownership-check: caller must be the Sineater."""
        request = self.context.get("request")
        return _resolve_account_sheet(value, request)

    def validate_sinner_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve sinner sheet."""
        return _resolve_sheet_pk(value)

    def create(self, validated_data: dict) -> object:
        """Resolve from the persisted pending offer; surface typed errors as 400.

        Delegates to ``resolve_stage_advance_prompt_from_db`` which looks up the pending
        offer row, validates TTL + co-location, executes resolution, and deletes the row.
        """
        from world.magic.exceptions import SoulTetherError  # noqa: PLC0415
        from world.magic.services.soul_tether import (  # noqa: PLC0415
            resolve_stage_advance_prompt_from_db,
        )

        try:
            return resolve_stage_advance_prompt_from_db(
                sinner_sheet=validated_data["sinner_sheet_id"],
                sineater_sheet=validated_data["sineater_sheet_id"],
                units_committed=validated_data["units_committed"],
            )
        except SoulTetherError as exc:
            raise serializers.ValidationError(exc.user_message) from exc


class StageAdvanceBonusResultSerializer(serializers.Serializer):
    """Read serializer for StageAdvanceBonusResult payloads (Task 1.7)."""

    offer_id = serializers.CharField()
    units_committed = serializers.IntegerField()
    hollow_drained = serializers.IntegerField()
    strain_severity_added = serializers.IntegerField()
    declined = serializers.BooleanField()


_ERR_NO_PENDING_AUDERE = "No pending Audere offer found."


class _PendingOfferCharacterMixin:
    """Shared ``get_character_name`` and ``get_advisory_text`` for pending offer serializers.

    Both ``PendingAudereOfferSerializer`` and ``PendingAudereMajoraOfferSerializer``
    expose identical character-name and advisory-text methods.  This mixin
    centralises those two methods to eliminate the duplication.
    """

    def get_character_name(self, obj: object) -> str:
        """IC display name via the primary persona."""
        return obj.character_sheet.display_ic()  # type: ignore[union-attr]

    def get_advisory_text(self, obj: object) -> str:
        """Live corruption advisory; empty string when no stage-3+ corruption."""
        from world.magic.audere import corruption_advisory_for_character  # noqa: PLC0415

        return corruption_advisory_for_character(obj.character_sheet.character)  # type: ignore[union-attr]


class PendingAudereOfferSerializer(_PendingOfferCharacterMixin, serializers.ModelSerializer):
    """Player-facing view of a pending Audere offer (#873). Read-only.

    advisory_text is computed live (never stored) so the corruption
    "character loss" warning is always current.
    """

    character_name = serializers.SerializerMethodField()
    character_sheet_id = serializers.IntegerField(read_only=True)
    advisory_text = serializers.SerializerMethodField()
    intensity_bonus = serializers.SerializerMethodField()
    anima_pool_bonus = serializers.SerializerMethodField()
    reveal_framing_text = serializers.SerializerMethodField()
    offer_title = serializers.SerializerMethodField()
    offer_strip_label = serializers.SerializerMethodField()
    offer_body_text = serializers.SerializerMethodField()
    stages_lowered_by_control = serializers.SerializerMethodField()

    class Meta:
        from world.magic.audere import PendingAudereOffer  # noqa: PLC0415

        model = PendingAudereOffer
        fields = [
            "id",
            "character_sheet_id",
            "character_name",
            "fired_intensity",
            "soulfray_stage_order",
            "intensity_bonus",
            "anima_pool_bonus",
            "advisory_text",
            "reveal_framing_text",
            "offer_title",
            "offer_strip_label",
            "offer_body_text",
            "stages_lowered_by_control",
            "created_at",
        ]
        read_only_fields = fields

    def _threshold(self) -> "AudereThreshold | None":
        """The global threshold config.

        No memo on the serializer (ADR-0260) and none needed: ``cached_singleton()``
        stashes the discovered pk on the manager and serves ``get(pk=...)`` from the
        identity map afterwards, so repeat calls cost no SQL. (A raw ``.first()``
        would, which is what the manager method exists to solve.)
        """
        from world.magic.audere import AudereThreshold  # noqa: PLC0415

        return AudereThreshold.objects.cached_singleton()

    def get_intensity_bonus(self, obj: object) -> int:  # noqa: ARG002
        """Intensity bonus the offer would grant (from the global threshold config)."""
        threshold = self._threshold()
        return threshold.intensity_bonus if threshold else 0

    def get_anima_pool_bonus(self, obj: object) -> int:  # noqa: ARG002
        """Anima pool expansion the offer would grant (from the global threshold config)."""
        threshold = self._threshold()
        return threshold.anima_pool_bonus if threshold else 0

    def get_reveal_framing_text(self, obj: object) -> str:
        """The authored reveal promise, only when accepting would reveal something."""
        from world.magic.services.ultimates import has_reveal_cards  # noqa: PLC0415

        threshold = self._threshold()
        if threshold is None or not has_reveal_cards(obj.character_sheet):  # type: ignore[union-attr]
            return ""
        return threshold.reveal_framing_text

    def get_offer_title(self, obj: object) -> str:  # noqa: ARG002
        """The authored Audere offer dialog heading (#4101); '' when unconfigured."""
        threshold = self._threshold()
        return threshold.offer_title if threshold else ""

    def get_offer_strip_label(self, obj: object) -> str:  # noqa: ARG002
        """The authored Audere gate strip label (#4101); '' when unconfigured."""
        threshold = self._threshold()
        return threshold.offer_strip_label if threshold else ""

    def get_offer_body_text(self, obj: object) -> str:
        """The authored Audere offer line, with {intensity} substituted (#4101)."""
        threshold = self._threshold()
        if threshold is None:
            return ""
        return threshold.offer_body_text.replace("{intensity}", str(obj.fired_intensity))  # type: ignore[attr-defined]

    def get_stages_lowered_by_control(self, obj: object) -> int:
        """Soulfray stages the cast's control took off the requirement (#4740); 0 if none."""
        from world.magic.audere import stages_lowered_by_control  # noqa: PLC0415

        threshold = self._threshold()
        if threshold is None:
            return 0
        return stages_lowered_by_control(threshold, obj.fired_control)  # type: ignore[attr-defined]


# =============================================================================
# Audere ultimates REST surface (#4098)
# =============================================================================


class UltimateRevealCardSerializer(serializers.Serializer):
    """A reveal card. Name/description only for cards the player may see by name."""

    choice_key = serializers.CharField()
    kind = serializers.CharField()
    category = serializers.CharField()
    label = serializers.CharField()
    name = serializers.SerializerMethodField()
    description = serializers.SerializerMethodField()
    upgrade_of_name = serializers.SerializerMethodField()

    def get_name(self, card) -> str:
        return card.technique.name if card.technique is not None else ""

    def get_description(self, card) -> str:
        from world.magic.constants import UltimateCardKind  # noqa: PLC0415

        if card.kind == UltimateCardKind.KNOWN and card.technique is not None:
            return card.technique.description
        return ""

    def get_upgrade_of_name(self, card) -> str:
        return card.upgrade_of.name if card.upgrade_of is not None else ""


class UltimateRevealGroupSerializer(serializers.Serializer):
    source = serializers.CharField()
    path_name = serializers.SerializerMethodField()
    gift_name = serializers.SerializerMethodField()
    being_name = serializers.SerializerMethodField()
    companion_name = serializers.SerializerMethodField()
    alternate_self_name = serializers.SerializerMethodField()
    cards = UltimateRevealCardSerializer(many=True)

    def get_path_name(self, group) -> str:
        return group.path.name if group.path is not None else ""

    def get_gift_name(self, group) -> str:
        return group.gift.name if group.gift is not None else ""

    def get_being_name(self, group) -> str:
        return group.being.name if group.being is not None else ""

    def get_companion_name(self, group) -> str:
        return group.companion.name if group.companion is not None else ""

    def get_alternate_self_name(self, group) -> str:
        return group.alternate_self.shown_name if group.alternate_self is not None else ""


class UltimateRevealSerializer(serializers.Serializer):
    ceremony = serializers.CharField()
    framing_text = serializers.CharField(allow_blank=True)
    groups = UltimateRevealGroupSerializer(many=True)


class ReadiedUltimateSerializer(serializers.Serializer):
    """A KnownUltimate the player has chosen (Screen 3)."""

    technique_id = serializers.IntegerField(source="technique.pk")
    name = serializers.CharField(source="technique.name")
    description = serializers.CharField(source="technique.description")
    label = serializers.SerializerMethodField()

    def get_label(self, known) -> str:
        from world.magic.audere import AudereThreshold  # noqa: PLC0415

        threshold = AudereThreshold.objects.cached_singleton()
        if threshold is None:
            return ""
        return threshold.label_for_category(known.technique.archetype_alignment)


class AudereUltimateStateSerializer(serializers.Serializer):
    reveal = UltimateRevealSerializer(allow_null=True)
    readied = ReadiedUltimateSerializer(allow_null=True)
    deferred_death_text = serializers.CharField(allow_blank=True)


class AudereUltimateQuerySerializer(serializers.Serializer):
    character_sheet_id = serializers.IntegerField()

    def validate_character_sheet_id(self, value: int):
        from rest_framework.exceptions import NotFound  # noqa: PLC0415

        # #4098 fix round 1: ownership is a permission (404), not a validation
        # error (400) — a foreign sheet must read identically to a missing one.
        return _resolve_account_sheet(value, self.context.get("request"), exception_class=NotFound)


class ChooseUltimateSerializer(serializers.Serializer):
    character_sheet_id = serializers.IntegerField()
    choice_key = serializers.CharField(max_length=80)

    def validate_character_sheet_id(self, value: int):
        from rest_framework.exceptions import NotFound  # noqa: PLC0415

        # #4098 fix round 1: ownership is a permission (404), not a validation
        # error (400) — a foreign sheet must read identically to a missing one.
        return _resolve_account_sheet(value, self.context.get("request"), exception_class=NotFound)

    def create(self, validated_data: dict):
        from world.magic.exceptions import UltimateChoiceError  # noqa: PLC0415
        from world.magic.services.ultimates import choose_ultimate  # noqa: PLC0415

        try:
            return choose_ultimate(
                validated_data["character_sheet_id"], validated_data["choice_key"]
            )
        except UltimateChoiceError as exc:
            raise serializers.ValidationError(exc.user_message) from exc


class AudereRespondSerializer(serializers.Serializer):
    """Write serializer for the player's Audere decision. accept=false declines."""

    offer_id = serializers.IntegerField()
    accept = serializers.BooleanField()

    def validate_offer_id(self, value: int):
        """Resolve + ownership-check via the offer's character sheet."""
        from world.magic.audere import PendingAudereOffer  # noqa: PLC0415

        try:
            offer = PendingAudereOffer.objects.get(pk=value)
        except PendingAudereOffer.DoesNotExist as exc:
            raise serializers.ValidationError(_ERR_NO_PENDING_AUDERE) from exc
        request = self.context.get("request")
        _resolve_account_sheet(offer.character_sheet_id, request)
        return offer

    def create(self, validated_data: dict) -> object:
        """Delegate to resolve_audere_offer; surface typed errors as 400."""
        from world.magic.audere import resolve_audere_offer  # noqa: PLC0415
        from world.magic.exceptions import (  # noqa: PLC0415
            AudereOfferError,
            AudereOfferStaleError,
        )
        from world.mechanics.engagement import CharacterEngagement  # noqa: PLC0415

        offer = validated_data["offer_id"]
        try:
            return resolve_audere_offer(offer.pk, accept=validated_data["accept"])
        except CharacterEngagement.DoesNotExist as exc:
            # TOCTOU window: engagement deleted between the staleness re-check
            # and offer_audere's locked read — surface as stale, not a 500.
            raise serializers.ValidationError(AudereOfferStaleError.user_message) from exc
        except AudereOfferError as exc:
            raise serializers.ValidationError(exc.user_message) from exc


class AudereOfferResultSerializer(serializers.Serializer):
    """Read serializer for AudereOfferResult (audere.py dataclass)."""

    accepted = serializers.BooleanField()
    intensity_bonus_applied = serializers.IntegerField()
    anima_pool_expanded_by = serializers.IntegerField()
    advisory_text = serializers.CharField(allow_blank=True)


# =============================================================================
# Audere Majora REST surface (#543)
# =============================================================================

_ERR_NO_PENDING_AUDERE_MAJORA = "No pending Crossing offer found."


class EligiblePathSerializer(serializers.Serializer):
    """Read serializer for a single eligible crossing path."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    stage = serializers.IntegerField()
    stage_display = serializers.CharField()
    description = serializers.CharField()


class PendingAudereMajoraOfferSerializer(_PendingOfferCharacterMixin, serializers.ModelSerializer):
    """Player-facing view of a pending Audere Majora (Crossing) offer (#543). Read-only.

    advisory_text is computed live so the corruption warning is always current.
    eligible_paths is computed per-object and memoized to avoid N+1 queries.
    """

    character_name = serializers.SerializerMethodField()
    character_sheet_id = serializers.IntegerField(read_only=True)
    boundary_level = serializers.IntegerField(source="threshold.boundary_level", read_only=True)
    target_stage_display = serializers.SerializerMethodField()
    vision_text = serializers.SerializerMethodField()
    advisory_text = serializers.SerializerMethodField()
    risk_text = serializers.SerializerMethodField()
    eligible_paths = serializers.SerializerMethodField()
    intended_path_id = serializers.SerializerMethodField()
    offer_title = serializers.CharField(source="threshold.offer_title", read_only=True)
    offer_strip_label = serializers.CharField(source="threshold.offer_strip_label", read_only=True)

    def get_vision_text(self, obj) -> str:
        """Layered: prepared (character), else faith variant, else the threshold's (#4101).

        Empty while ``manifestation_withheld`` (#4101 fix round 1, controller
        ruling I3): a GM was present at gate-open, so the GM narrates or
        releases the vision -- the offer poll must never show it to the player
        first.
        """
        if obj.manifestation_withheld:
            return ""
        from world.magic.services.prepared_text import resolve_crossing_text  # noqa: PLC0415

        return resolve_crossing_text(obj.character_sheet, obj.threshold, obj.faith_variant).vision

    class Meta:
        from world.magic.audere_majora import PendingAudereMajoraOffer  # noqa: PLC0415

        model = PendingAudereMajoraOffer
        fields = [
            "id",
            "character_sheet_id",
            "character_name",
            "fired_intensity",
            "soulfray_stage_order",
            "boundary_level",
            "target_stage_display",
            "vision_text",
            "faith_variant_id",
            "advisory_text",
            "risk_text",
            "eligible_paths",
            "intended_path_id",
            "offer_title",
            "offer_strip_label",
            "created_at",
        ]
        read_only_fields = fields

    def get_target_stage_display(self, obj: object) -> str:
        """Human-readable label for the target PathStage."""
        return obj.threshold.get_target_stage_display()  # type: ignore[union-attr]

    def get_risk_text(self, obj: object) -> str:  # noqa: ARG002
        """Fixed risk copy (approved verbatim)."""
        return "This is permanent. The crossing cannot be undone — and survival is not promised."

    def _eligible_paths_for_obj(self, obj: object) -> list:
        """The active child paths this offer could cross into.

        Recomputed by each of the two callers below rather than cached on the
        serializer (ADR-0260). This endpoint lists a character's *pending* Crossing
        offers, so it renders one row at a time in practice; a second pass over a
        handful of candidate paths is not worth state whose lifetime is invisible.
        """
        from world.magic.audere_majora import eligible_paths_for_threshold  # noqa: PLC0415

        return eligible_paths_for_threshold(
            obj.character_sheet.character,  # type: ignore[union-attr]
            obj.threshold,  # type: ignore[union-attr]
        )

    @extend_schema_field(EligiblePathSerializer(many=True))
    def get_eligible_paths(self, obj: object) -> list:
        """Eligible child paths serialized through EligiblePathSerializer."""
        paths = self._eligible_paths_for_obj(obj)
        dicts = [
            {
                "id": p.pk,
                "name": p.name,
                "stage": p.stage,
                "stage_display": p.get_stage_display(),
                "description": p.description,
            }
            for p in paths
        ]
        return EligiblePathSerializer(dicts, many=True).data

    def get_intended_path_id(self, obj: object) -> int | None:
        """Return the PathIntent's intended_path_id if it is among eligible paths, else None."""
        intent = obj.character_sheet.path_intent_or_none
        if intent is None:
            return None
        eligible_pks = {p.pk for p in self._eligible_paths_for_obj(obj)}
        if intent.intended_path_id in eligible_pks:
            return intent.intended_path_id
        return None


class AudereMajoraRespondSerializer(serializers.Serializer):
    """Write serializer for the player's Crossing decision. accept=false declines."""

    offer_id = serializers.IntegerField()
    accept = serializers.BooleanField()
    path_id = serializers.IntegerField(required=False, allow_null=True)
    # No `default=""`: the validate()/create() `.get(..., "")` fallbacks already
    # cover omission, and a default would make drf-spectacular mark the field
    # required in the generated request schema (decline call-sites omit it).
    declaration_text = serializers.CharField(
        required=False,
        allow_blank=True,
        max_length=4000,
        trim_whitespace=True,
    )

    def validate_offer_id(self, value: int):
        """Resolve + ownership-check via the offer's character sheet."""
        from world.magic.audere_majora import PendingAudereMajoraOffer  # noqa: PLC0415

        try:
            offer = PendingAudereMajoraOffer.objects.get(pk=value)
        except PendingAudereMajoraOffer.DoesNotExist as exc:
            raise serializers.ValidationError(_ERR_NO_PENDING_AUDERE_MAJORA) from exc
        request = self.context.get("request")
        _resolve_account_sheet(offer.character_sheet_id, request)
        return offer

    def validate(self, attrs: dict) -> dict:
        """When accepting, path_id is required and declaration_text must be non-blank."""
        accept = attrs.get("accept", False)
        if accept:
            if attrs.get("path_id") is None:
                raise serializers.ValidationError({"path_id": "Choose the path you will become."})
            declaration = attrs.get("declaration_text", "")
            if not declaration.strip():
                raise serializers.ValidationError(
                    {"declaration_text": "Speak — the declaration cannot be empty."}
                )
        return attrs

    def create(self, validated_data: dict) -> object:
        """Delegate to resolve_audere_majora_offer; surface typed errors as 400."""
        from world.magic.audere_majora import resolve_audere_majora_offer  # noqa: PLC0415
        from world.magic.exceptions import (  # noqa: PLC0415
            AudereMajoraOfferError,
            GiftResonanceUnresolvable,
            ProtagonismLockedError,
        )
        from world.magic.types import AlterationGateError  # noqa: PLC0415

        offer = validated_data["offer_id"]
        try:
            return resolve_audere_majora_offer(
                offer.pk,
                accept=validated_data["accept"],
                path_id=validated_data.get("path_id"),
                declaration_text=validated_data.get("declaration_text", ""),
            )
        except ProtagonismLockedError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        except AlterationGateError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        except AudereMajoraOfferError as exc:
            raise serializers.ValidationError(exc.user_message) from exc
        except GiftResonanceUnresolvable as exc:
            raise serializers.ValidationError(exc.user_message) from exc


class AudereMajoraCrossingResultSerializer(serializers.Serializer):
    """Read serializer for AudereMajoraCrossingResult dataclass."""

    accepted = serializers.BooleanField()
    level_before = serializers.IntegerField()
    level_after = serializers.IntegerField()
    chosen_path_name = serializers.CharField(allow_blank=True)
    advisory_text = serializers.CharField(allow_blank=True)
    declaration_interaction_id = serializers.IntegerField(allow_null=True)
    faith_coupling_applied = serializers.BooleanField(default=False)
    faith_being_name = serializers.CharField(allow_blank=True, default="")


class CrossXPLockSerializer(serializers.Serializer):
    """Input + dispatch for ThreadViewSet.cross_xp_lock action (Spec A §3.2)."""

    boundary_level = serializers.IntegerField(min_value=1)

    def create(self, validated_data: dict) -> ThreadLevelUnlock:
        from world.magic.exceptions import (  # noqa: PLC0415
            AnchorCapExceeded,
            InvalidImbueAmount,
            ProtagonismLockedError,
            XPInsufficient,
        )
        from world.magic.services import cross_thread_xp_lock  # noqa: PLC0415
        from world.magic.types import AlterationGateError  # noqa: PLC0415

        thread = self.context["thread"]
        try:
            return cross_thread_xp_lock(
                character_sheet=thread.owner,
                thread=thread,
                boundary_level=validated_data["boundary_level"],
            )
        except (
            ProtagonismLockedError,
            AlterationGateError,
            XPInsufficient,
            AnchorCapExceeded,
            InvalidImbueAmount,
        ) as exc:
            raise serializers.ValidationError(exc.user_message) from exc


# =============================================================================
# Thread Hub Summary (GET /api/magic/thread-hub-summary/)
# =============================================================================


class _NearXPLockProspectSerializer(serializers.Serializer):
    """One entry in the near-xp-lock list returned by ThreadHubSummaryView."""

    thread_id = serializers.IntegerField()
    boundary_level = serializers.IntegerField()
    xp_cost = serializers.IntegerField()
    dev_points_to_boundary = serializers.IntegerField()


class _ResonanceBalanceSerializer(serializers.Serializer):
    """One resonance balance entry returned by ThreadHubSummaryView."""

    resonance_id = serializers.IntegerField()
    balance = serializers.IntegerField()
    lifetime_earned = serializers.IntegerField()
    flavor_text = serializers.CharField(allow_blank=True)


class _WeavableTraitSerializer(serializers.Serializer):
    """One entry in the weavable_traits list."""

    trait_id = serializers.IntegerField()
    name = serializers.CharField()
    trait_type = serializers.CharField()
    # The stored value, the one every trait shows (#5091).
    value = serializers.IntegerField()


class _WeavableTechniqueSerializer(serializers.Serializer):
    """One entry in the weavable_techniques list."""

    technique_id = serializers.IntegerField()
    name = serializers.CharField()
    gift_id = serializers.IntegerField()
    gift_name = serializers.CharField()


# =============================================================================
# Magic Progression Dashboard (GET /api/magic/progression/)
# =============================================================================


class ProgressionMilestoneSerializer(serializers.Serializer):
    """One milestone entry in a progression stage."""

    kind = serializers.CharField()
    tier = serializers.CharField()
    title = serializers.CharField()
    summary = serializers.CharField(allow_blank=True)
    eligibility = serializers.CharField(allow_null=True)
    missing = serializers.ListField(child=serializers.CharField())
    xp_cost = serializers.IntegerField(allow_null=True)
    route_name = serializers.CharField(allow_null=True)
    codex_entry_id = serializers.IntegerField(allow_null=True)


class ProgressionStageSerializer(serializers.Serializer):
    """One stage row in the magic progression dashboard response."""

    stage = serializers.IntegerField()
    stage_label = serializers.CharField()
    is_current = serializers.BooleanField()
    has_undiscovered = serializers.BooleanField()
    milestones = ProgressionMilestoneSerializer(many=True)


class ThreadHubSummarySerializer(serializers.Serializer):
    """Response serializer for GET /api/magic/thread-hub-summary/."""

    balances = _ResonanceBalanceSerializer(many=True)
    ready_thread_ids = serializers.ListField(child=serializers.IntegerField())
    near_xp_lock_thread_ids = _NearXPLockProspectSerializer(many=True)
    blocked_thread_ids = serializers.ListField(child=serializers.IntegerField())
    weaving_eligibility = serializers.DictField(child=serializers.BooleanField())
    weavable_traits = _WeavableTraitSerializer(many=True)
    weavable_techniques = _WeavableTechniqueSerializer(many=True)
    weavable_relationship_type_ids = serializers.ListField(child=serializers.IntegerField())


# =============================================================================
# Response serializers for @extend_schema decorators
# =============================================================================


class CrossXPLockResponseSerializer(serializers.Serializer):
    """Response shape for ThreadViewSet.cross_xp_lock (Spec A §3.2).

    Returned by POST /api/magic/threads/{id}/cross-xp-lock/ on success.
    """

    thread_id = serializers.IntegerField()
    unlocked_level = serializers.IntegerField()
    xp_spent = serializers.IntegerField()


class AcceptTeachingOfferResponseSerializer(serializers.Serializer):
    """Response shape for ThreadWeavingTeachingOfferViewSet.accept (Spec A §6.1).

    Returned by POST /api/magic/teaching-offers/{id}/accept/ on success.
    """

    id = serializers.IntegerField()
    unlock_id = serializers.IntegerField()
    xp_spent = serializers.IntegerField()
    message = serializers.CharField()
    bonus_development_points = serializers.IntegerField()


# =============================================================================
# Ritual Session serializers (Covenants Slice B §4.12)
# =============================================================================


def _shown_sheet_id(request: object, sheet: CharacterSheet | None) -> int | None:
    """``sheet``'s id when the viewer may link the face it wears to it (#5403)."""
    if sheet is None:
        return None
    return sheet_id_for_request(request, sheet_id=sheet.pk, face=worn_persona_of_sheet(sheet))


def _initiator_row(session: RitualSession) -> RitualSessionParticipant | None:
    return next(
        (p for p in session.participants_cached if p.character_sheet_id == session.initiator_id),
        None,
    )


def _initiator_name(session: RitualSession) -> str:
    """The initiator's face on the session; with no row of their own, the one worn."""
    row = _initiator_row(session)
    if row is not None:
        return row.name_shown()
    return "" if session.initiator is None else worn_name(session.initiator)


class RitualSessionParticipantSummarySerializer(serializers.Serializer):
    """Brief participant row used inside list/detail session serializers."""

    character_sheet_id = serializers.SerializerMethodField()
    character_name = serializers.SerializerMethodField()
    state = serializers.CharField()
    responded_at = serializers.DateTimeField(allow_null=True)

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_character_sheet_id(self, obj: object) -> int | None:
        """Null for a viewer who may not link the row's face to the character (#5403)."""
        return sheet_id_for_request(
            self.context.get("request"), sheet_id=obj.character_sheet_id, face=obj.persona
        )

    def get_character_name(self, obj: object) -> str:
        """The face on the row: the one invited, whatever is worn since (#5403)."""
        return obj.name_shown()


class RitualSessionListSerializer(serializers.ModelSerializer):
    """Read-only serializer for listing RitualSessions (list endpoints).

    Exposes ritual name, initiator name, proposed terms, expiry,
    participant count summary, and the requesting user's role in this session.
    """

    ritual_name = serializers.CharField(source="ritual.name", read_only=True)
    participation_rule = serializers.CharField(source="ritual.participation_rule", read_only=True)
    initiator_name = serializers.SerializerMethodField()
    participant_count = serializers.SerializerMethodField()
    my_role = serializers.SerializerMethodField()

    class Meta:
        model = RitualSession
        fields = [
            "id",
            "ritual_name",
            "participation_rule",
            "initiator_name",
            "proposed_terms",
            "expires_at",
            "created_at",
            "participant_count",
            "my_role",
        ]
        read_only_fields = fields

    def get_initiator_name(self, obj: object) -> str:
        """The face the initiator drafted the session as (#5403)."""
        return _initiator_name(obj)

    def get_participant_count(self, obj: object) -> dict[str, int]:
        """Return counts by state. Uses participants_cached if prefetched."""
        from world.magic.constants import ParticipantState  # noqa: PLC0415

        # Use participants_cached (populated by Prefetch to_attr) when available.
        # participants_cached is a cached_property (never None) — the shared
        # Prefetch/query interface, #2386.
        participants = obj.participants_cached
        return {
            "invited": sum(1 for p in participants if p.state == ParticipantState.INVITED),
            "accepted": sum(1 for p in participants if p.state == ParticipantState.ACCEPTED),
            "declined": sum(1 for p in participants if p.state == ParticipantState.DECLINED),
            "total": len(participants),
        }

    def get_my_role(self, obj: object) -> dict[str, object]:
        """Return {role: 'initiator'|'participant', state: <ParticipantState|None>}."""
        from world.magic.constants import ParticipantState  # noqa: PLC0415

        request = self.context.get("request")
        if request is None or not request.user.is_authenticated:
            return {"role": "unknown", "state": None}
        user = request.user
        initiator = obj.initiator
        # Prefer the per-request sheet-id set the viewset seeds into context
        # (2026-07 audit) — falls back to a direct query for other callers.
        my_sheet_ids = self.context.get("my_sheet_ids")
        if my_sheet_ids is None:
            my_sheet_ids = set(RosterEntry.objects.for_account(user).character_ids())
        if initiator is not None and initiator.pk in my_sheet_ids:
            return {"role": "initiator", "state": None}
        # Check participant rows. Use participants_cached when prefetched. Somebody invited
        # under two faces has two rows: having joined outranks one still waiting (#5403).
        mine = {p.state for p in obj.participants_cached if p.character_sheet_id in my_sheet_ids}
        for state in (ParticipantState.ACCEPTED, ParticipantState.INVITED, *mine):
            if state in mine:
                return {"role": "participant", "state": state}
        return {"role": "unknown", "state": None}


class RitualSessionDetailSerializer(serializers.ModelSerializer):
    """Read-only serializer for the RitualSession detail endpoint.

    Exposes all participants with per-participant state and responded_at,
    plus session_kwargs and a summary of session_references.
    """

    ritual_name = serializers.CharField(source="ritual.name", read_only=True)
    participation_rule = serializers.CharField(source="ritual.participation_rule", read_only=True)
    initiator_id = serializers.SerializerMethodField()
    initiator_name = serializers.SerializerMethodField()
    participants = RitualSessionParticipantSummarySerializer(
        source="participants_cached", many=True, read_only=True
    )
    session_references = serializers.SerializerMethodField()
    participant_fields = serializers.SerializerMethodField()
    anima_requirement = serializers.IntegerField(source="ritual.anima_requirement", read_only=True)
    anima_pool_total = serializers.SerializerMethodField()

    class Meta:
        model = RitualSession
        fields = [
            "id",
            "ritual_name",
            "participation_rule",
            "initiator_id",
            "initiator_name",
            "proposed_terms",
            "session_kwargs",
            "expires_at",
            "created_at",
            "participants",
            "session_references",
            "participant_fields",
            "anima_requirement",
            "anima_pool_total",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_initiator_id(self, obj: object) -> int | None:
        row = _initiator_row(obj)
        if row is None:
            return _shown_sheet_id(self.context.get("request"), obj.initiator)
        return sheet_id_for_request(
            self.context.get("request"), sheet_id=obj.initiator_id, face=row.persona
        )

    def get_initiator_name(self, obj: object) -> str:
        return _initiator_name(obj)

    def get_anima_pool_total(self, obj: object) -> int:
        from world.magic.services.ritual_pool import pool_total  # noqa: PLC0415

        return pool_total(obj)

    def get_session_references(self, obj: object) -> list[dict[str, object]]:
        """Summarise session-level references (participant=None).

        references_cached is a cached_property (never None) — the shared
        Prefetch/query interface, #2386 — so we always filter in Python.
        """
        result = []
        refs_iter = [r for r in obj.references_cached if r.participant_id is None]
        for ref in refs_iter:
            entry: dict[str, object] = {"kind": ref.kind}
            if ref.ref_covenant_id is not None:
                entry["ref_covenant_id"] = ref.ref_covenant_id
            if ref.ref_covenant_role_id is not None:
                entry["ref_covenant_role_id"] = ref.ref_covenant_role_id
            if ref.ref_organization_id is not None:
                entry["ref_organization_id"] = ref.ref_organization_id
            result.append(entry)
        return result

    def get_participant_fields(self, obj: object) -> list[dict[str, object]]:
        """Return the ritual's authored participant_fields blob (or [])."""
        schema = getattr(obj.ritual, "input_schema", None)  # noqa: GETATTR_LITERAL
        if not isinstance(schema, dict):
            return []
        fields = schema.get("participant_fields", [])
        return fields if isinstance(fields, list) else []


# Error messages for RitualSessionDraftSerializer.
_ERR_RITUAL_NOT_FOUND = "Ritual not found."
_ERR_RITUAL_SINGLE_ACTOR = "Single-actor rituals do not use sessions."
_ERR_INVITEE_NOT_FOUND = "One or more invitee IDs do not match known CharacterSheets."
_ERR_REFERENCE_SPEC_INVALID = (
    "Each reference spec must have 'kind' and exactly one of 'ref_covenant_id', "
    "'ref_covenant_role_id', or 'ref_organization_id'."
)
_ERR_EXPIRES_AT_IN_PAST = "expires_at must be in the future."
_ERR_NO_ACTIVE_CHARACTER = "You must have an active character to draft a ritual session."
_ERR_REQUEST_CONTEXT_REQUIRED = "Request context is required."


def _fetch_reference(model, pk, error_field: str):
    """Resolve one reference FK, naming the field that pointed at a missing row."""
    try:
        return model.objects.get(pk=pk)
    except model.DoesNotExist:
        msg = f"{model.__name__} {pk} not found."
        raise serializers.ValidationError({error_field: msg}) from None


def _parse_reference_spec(raw: dict, valid_kinds: set):
    """One reference spec: a kind, and exactly one of the three ref FKs."""
    from world.covenants.models import Covenant, CovenantRole  # noqa: PLC0415
    from world.magic.types.sessions import RitualSessionReferenceSpec  # noqa: PLC0415
    from world.societies.models import Organization  # noqa: PLC0415

    candidates = [
        (Covenant, raw.get("ref_covenant_id"), "ref_covenant_id"),
        (CovenantRole, raw.get("ref_covenant_role_id"), "ref_covenant_role_id"),
        (Organization, raw.get("ref_organization_id"), "ref_organization_id"),
    ]
    given = [(model, pk, field) for model, pk, field in candidates if pk is not None]
    kind = raw.get("kind")
    if kind not in valid_kinds or len(given) != 1:
        raise serializers.ValidationError(_ERR_REFERENCE_SPEC_INVALID)

    model, pk, error_field = given[0]
    referent = _fetch_reference(model, pk, error_field)
    return RitualSessionReferenceSpec(
        kind=kind,
        ref_covenant=referent if model is Covenant else None,
        ref_covenant_role=referent if model is CovenantRole else None,
        ref_organization=referent if model is Organization else None,
    )


def _parse_reference_specs(raw_specs: list[dict]) -> list:
    """Convert raw dicts to RitualSessionReferenceSpec instances.

    Validates that each spec has a kind and exactly one ref FK. Raises
    serializers.ValidationError if any spec is malformed.
    """
    from world.magic.constants import ReferenceKind  # noqa: PLC0415

    valid_kinds = {
        ReferenceKind.COVENANT,
        ReferenceKind.COVENANT_ROLE,
        ReferenceKind.ORGANIZATION,
    }
    return [_parse_reference_spec(raw, valid_kinds) for raw in raw_specs]


class RitualSessionDraftSerializer(serializers.Serializer):
    """Write-only serializer for POST /api/rituals/sessions/ (draft a session).

    Validates inputs and resolves PKs to model instances. The view calls
    draft_session(**validated_data) with the resolved data.
    """

    ritual_id = serializers.IntegerField()
    proposed_terms = serializers.CharField(default="", allow_blank=True)
    session_kwargs = serializers.DictField(
        child=serializers.JSONField(binary=False),
        required=False,
        default=dict,
    )
    invitee_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list
    )
    invitee_persona_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list
    )
    session_references = serializers.ListField(
        child=serializers.DictField(), required=False, default=list
    )
    initiator_participant_kwargs = serializers.DictField(
        child=serializers.JSONField(binary=False),
        required=False,
        default=dict,
    )
    initiator_references = serializers.ListField(
        child=serializers.DictField(), required=False, default=list
    )
    expires_at = serializers.DateTimeField(required=False, default=None)

    def validate_ritual_id(self, value: int) -> "Ritual":  # type: ignore[override]
        """Resolve to a Ritual instance; reject SINGLE_ACTOR rituals."""
        from world.magic.constants import ParticipationRule  # noqa: PLC0415

        try:
            ritual = Ritual.objects.get(pk=value)
        except Ritual.DoesNotExist:
            raise serializers.ValidationError(_ERR_RITUAL_NOT_FOUND) from None
        if ritual.participation_rule == ParticipationRule.SINGLE_ACTOR:
            raise serializers.ValidationError(_ERR_RITUAL_SINGLE_ACTOR)
        return ritual

    def validate_invitee_ids(self, value: list[int]) -> "list[CharacterSheet]":  # type: ignore[override]
        """Resolve to CharacterSheet instances."""
        if not value:
            return []
        sheets = list(CharacterSheet.objects.filter(pk__in=value))
        if len(sheets) != len(set(value)):
            raise serializers.ValidationError(_ERR_INVITEE_NOT_FOUND)
        return sheets

    def validate_session_references(self, value: list[dict]) -> list:  # type: ignore[override]
        """Parse and validate reference spec dicts."""
        return _parse_reference_specs(value)

    def validate_initiator_references(self, value: list[dict]) -> list:  # type: ignore[override]
        """Parse and validate initiator reference spec dicts."""
        return _parse_reference_specs(value)

    def validate(self, attrs: dict) -> dict:
        """Resolve initiator from request, set expires_at default, remap keys."""
        import datetime as _dt  # noqa: PLC0415

        from django.utils import timezone  # noqa: PLC0415

        request = self.context.get("request")
        if request is None:
            raise serializers.ValidationError(_ERR_REQUEST_CONTEXT_REQUIRED)
        user = request.user
        owned_ids = set(RosterEntry.objects.for_account(user).character_ids())
        if not owned_ids:
            raise serializers.ValidationError(_ERR_NO_ACTIVE_CHARACTER)
        # Pick the first active sheet for the initiator.
        # The spec does not require explicit initiator selection — the user's
        # active character is implicit. If a user has multiple active tenures,
        # the caller should specify via context; for now, take the lowest PK.
        initiator_sheet = CharacterSheet.objects.filter(pk__in=owned_ids).order_by("pk").first()
        if initiator_sheet is None:
            raise serializers.ValidationError(_ERR_NO_ACTIVE_CHARACTER)
        if attrs.get("expires_at") is None:
            attrs["expires_at"] = timezone.now() + _dt.timedelta(hours=24)
        expires_at = attrs["expires_at"]
        if expires_at <= timezone.now():
            raise serializers.ValidationError({"expires_at": _ERR_EXPIRES_AT_IN_PAST})
        # Remap field names to match draft_session keyword arguments.
        invitees = attrs.pop("invitee_ids")
        # An invitation is contact and reaches a person wherever they are: it is kept under
        # the face named, whatever they show now (#5403). A number names their roster page,
        # which is the primary face.
        # Every face named is its own invitation, two faces of one character included.
        faces = [sheet.primary_persona for sheet in invitees]
        for persona_id in attrs.pop("invitee_persona_ids"):
            face = contact_face(persona_id)
            if face is None:
                raise serializers.ValidationError({"invitee_ids": [_ERR_INVITEE_NOT_FOUND]})
            faces.append(face)
        attrs["invitee_faces"] = faces
        attrs["ritual"] = attrs.pop("ritual_id")
        attrs["initiator"] = initiator_sheet
        attrs["invitee_sheets"] = []
        return attrs


class RitualSessionAcceptSerializer(serializers.Serializer):
    """Write-only serializer for POST /api/rituals/sessions/{id}/accept/.

    Validates the shape of participant_kwargs and references. Deep schema
    validation against participant_fields is future work — services raise
    RequiredReferenceMissingError for missing required choices.
    """

    participant_kwargs = serializers.DictField(
        child=serializers.JSONField(binary=False),
        required=False,
        default=dict,
    )
    references = serializers.ListField(child=serializers.DictField(), required=False, default=list)

    def validate_references(self, value: list[dict]) -> list:  # type: ignore[override]
        """Validate reference spec shape (well-formedness only)."""
        return _parse_reference_specs(value)


class RitualSessionContributeSerializer(serializers.Serializer):
    """POST /api/magic/ritual-sessions/{id}/contribute/ (#3001).

    ``kind`` picks the contribution route; CHANNEL requires ``amount``;
    SACRIFICE requires ``victim_sheet_id`` naming an NPC sheet (PLACEHOLDER
    consent rail: player-account victims are rejected outright — PC sacrifice
    waits on a consent flow).
    """

    kind = serializers.ChoiceField(choices=AnimaContributionKind.choices)
    amount = serializers.IntegerField(required=False, min_value=1)
    victim_sheet_id = serializers.IntegerField(required=False)
    lethal = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs: dict) -> dict:
        kind = attrs["kind"]
        if kind == AnimaContributionKind.CHANNEL and attrs.get("amount") is None:
            raise serializers.ValidationError({"amount": "Channeling requires an amount."})
        if kind == AnimaContributionKind.SACRIFICE:
            victim_id = attrs.get("victim_sheet_id")
            if victim_id is None:
                raise serializers.ValidationError(
                    {"victim_sheet_id": "A sacrifice requires a victim."}
                )
            victim = CharacterSheet.objects.filter(pk=victim_id).first()
            if victim is None:
                raise serializers.ValidationError({"victim_sheet_id": "No such character."})
            character = victim.character
            from world.roster.services.activity import is_player_character  # noqa: PLC0415

            if character is not None and is_player_character(victim):
                raise serializers.ValidationError(
                    {"victim_sheet_id": "Only NPCs may be offered as sacrifices."}
                )
            attrs["victim_sheet"] = victim
        return attrs


# =============================================================================
# Applicable-pulls API (unified combat UI §5)
# =============================================================================


class ApplicablePullsRequestSerializer(serializers.Serializer):
    """Request serializer for POST /api/magic/applicable-pulls/.

    ``character_sheet_id`` is required and must identify a CharacterSheet the
    requesting account owns (staff may pass any sheet). All other fields are
    optional context that narrows which threads are applicable.
    """

    character_sheet_id = serializers.IntegerField()
    technique_id = serializers.IntegerField(required=False, allow_null=True)
    effect_type_id = serializers.IntegerField(required=False, allow_null=True)
    target_persona_id = serializers.IntegerField(required=False, allow_null=True)
    scene_id = serializers.IntegerField(required=False, allow_null=True)
    # #5363: a social action's pull charges no Gift thread, so its picker does not offer one.
    exclude_gift = serializers.BooleanField(required=False, default=False)

    def validate_character_sheet_id(self, value: int) -> CharacterSheet:
        """Resolve + ownership-check the caller-supplied character_sheet_id."""
        request = self.context.get("request")
        return _resolve_account_sheet(value, request)


class ThreadApplicabilitySerializer(serializers.Serializer):
    """One row in the applicable-pulls response.

    Response shape: ``{thread_id, applicable, inapplicable_reason, inapplicable_reason_label}``.
    Both reason fields are null when ``applicable`` is true. The code is for logic; the label
    is the sentence the picker shows, the same one a refused cast names.
    """

    thread_id = serializers.IntegerField(source="thread.pk")
    applicable = serializers.BooleanField()
    inapplicable_reason = serializers.CharField(
        source="reason",
        allow_null=True,
        required=False,
    )
    inapplicable_reason_label = serializers.CharField(
        source="reason_label",
        allow_null=True,
        required=False,
    )


# =============================================================================
# Technique Builder serializers (#537) — policy-aware design input
# =============================================================================


class _CapabilityGrantSpecSerializer(serializers.Serializer):
    capability_id = serializers.PrimaryKeyRelatedField(queryset=CapabilityType.objects.all())
    base_value = serializers.IntegerField(default=0)
    intensity_multiplier = serializers.FloatField(default=0.0)


class _DamageProfileSpecSerializer(serializers.Serializer):
    damage_type_id = serializers.PrimaryKeyRelatedField(
        queryset=DamageType.objects.all(), allow_null=True, required=False
    )
    damage_size = serializers.ChoiceField(
        choices=[(s.value, s.label) for s in ModifierSize if s <= AUTHORABLE_SIZE_CEILING],
        allow_null=True,
        required=False,
        default=None,
    )
    ignores_soak = serializers.BooleanField(default=False)
    resistance_shift = serializers.IntegerField(min_value=0, default=0)
    bypasses_wards = serializers.BooleanField(default=False)


class _AppliedConditionSpecSerializer(serializers.Serializer):
    condition_id = serializers.PrimaryKeyRelatedField(queryset=ConditionTemplate.objects.all())
    base_severity = serializers.IntegerField(default=1)
    base_duration_rounds = serializers.IntegerField(allow_null=True, required=False)


class _RemovedConditionSpecSerializer(serializers.Serializer):
    """A dispel/cleanse payload row for technique authoring (#1585)."""

    condition_id = serializers.PrimaryKeyRelatedField(queryset=ConditionTemplate.objects.all())
    target_kind = serializers.ChoiceField(choices=ConditionTargetKind.choices, default="enemy")
    minimum_success_level = serializers.IntegerField(min_value=0, default=1)
    remove_all_stacks = serializers.BooleanField(default=True)


class _MoraleEffectSpecSerializer(serializers.Serializer):
    """The morale payload row for technique authoring (#4619)."""

    minimum_success_level = serializers.IntegerField(min_value=0, default=1)
    base_morale = serializers.IntegerField(min_value=0, default=0)
    morale_intensity_multiplier = serializers.FloatField(min_value=0, default=0.0)
    morale_per_extra_sl = serializers.IntegerField(min_value=0, default=0)

    def validate(self, attrs: dict) -> dict:
        # One source for the rule: the model's own clean() (an all-zero row removes no morale).
        from django.core.exceptions import ValidationError as DjangoValidationError  # noqa: PLC0415

        from world.magic.models import TechniqueMoraleEffect  # noqa: PLC0415

        try:
            TechniqueMoraleEffect(**attrs).clean()
        except DjangoValidationError as exc:
            raise serializers.ValidationError(exc.messages) from exc
        return attrs


class _TreatmentSpecSerializer(serializers.Serializer):
    """A treatment payload row for technique authoring (#2668)."""

    treatment_template_id = serializers.PrimaryKeyRelatedField(
        queryset=TreatmentTemplate.objects.all()
    )
    target_kind = serializers.ChoiceField(choices=ConditionTargetKind.choices, default="ally")
    minimum_success_level = serializers.IntegerField(min_value=0, default=1)
    # How far the technique may heal a wound, as a share of its damage (#4600). Above
    # 0 and at most the never-to-full ceiling, the same rule the model's field validators hold.
    mend_cap_fraction = serializers.DecimalField(
        max_digits=3,
        decimal_places=2,
        min_value=Decimal("0.01"),
        max_value=NEVER_TO_FULL_FRACTION,
        default=NEVER_TO_FULL_FRACTION,
    )


class TechniqueDesignSerializer(serializers.Serializer):
    """Policy-aware write input for the technique builder.

    Expects ``policy`` (an ``AuthoringPolicy`` instance) and optionally
    ``character`` (a ``CharacterSheet``) in ``context``.  The serializer
    validates FK existence, enforces player gift-ownership, derives
    ``level`` from the tier's ``representative_level``, and stores the
    built ``TechniqueDesignInput`` in ``validated_data["_design"]``.
    """

    name = serializers.CharField(max_length=200)
    description = serializers.CharField(allow_blank=True, default="")
    gift_id = serializers.IntegerField()
    effect_type_id = serializers.PrimaryKeyRelatedField(queryset=EffectType.objects.all())
    action_category = serializers.CharField(max_length=10)
    tier = serializers.IntegerField(min_value=1, max_value=5)
    intensity = serializers.IntegerField(min_value=0)
    control = serializers.IntegerField(min_value=0)
    anima_cost = serializers.IntegerField(min_value=0)
    restriction_ids = serializers.PrimaryKeyRelatedField(
        queryset=Restriction.objects.all(),
        many=True,
        required=False,
        default=list,
    )
    capability_grants = _CapabilityGrantSpecSerializer(many=True, required=False, default=list)
    damage_profiles = _DamageProfileSpecSerializer(many=True, required=False, default=list)
    applied_conditions = _AppliedConditionSpecSerializer(many=True, required=False, default=list)
    removed_conditions = _RemovedConditionSpecSerializer(many=True, required=False, default=list)
    treatments = _TreatmentSpecSerializer(many=True, required=False, default=list)
    morale_effect = _MoraleEffectSpecSerializer(required=False, allow_null=True, default=None)
    consequence_pool_id = serializers.IntegerField(required=False, allow_null=True, default=None)

    def validate(self, attrs):
        from world.magic.exceptions import InvalidConsequencePoolChoice, MagicError  # noqa: PLC0415
        from world.magic.services.technique_builder import (  # noqa: PLC0415
            resolve_cast_action_template,
            validate_design_for_character,
        )

        policy = self.context["policy"]
        character = self.context.get("character")

        attrs["_design"] = self._to_design(attrs)

        # Delegate the player gate (gift existence + ownership) to the shared
        # validate_design_for_character so both telnet and web enforce the same rule.
        try:
            validate_design_for_character(attrs["_design"], policy, character)
        except MagicError as exc:
            raise serializers.ValidationError({"gift_id": exc.user_message}) from exc

        try:
            resolve_cast_action_template(
                attrs["_design"].consequence_pool_id,
                action_category=attrs["_design"].action_category,
            )
        except InvalidConsequencePoolChoice as exc:
            raise serializers.ValidationError({"consequence_pool_id": exc.user_message}) from exc

        return attrs

    def _to_design(self, attrs):
        from world.magic.services.technique_builder import (  # noqa: PLC0415
            get_technique_tier_budget,
        )
        from world.magic.types.technique_builder import (  # noqa: PLC0415
            AppliedConditionSpec,
            CapabilityGrantSpec,
            DamageProfileSpec,
            MoraleEffectSpec,
            RemovedConditionSpec,
            TechniqueDesignInput,
            TreatmentSpec,
        )

        tier = attrs["tier"]
        level = get_technique_tier_budget(tier).representative_level
        return TechniqueDesignInput(
            name=attrs["name"],
            description=attrs["description"],
            gift_id=attrs["gift_id"],
            effect_type_id=attrs["effect_type_id"].id,
            action_category=attrs["action_category"],
            tier=tier,
            intensity=attrs["intensity"],
            control=attrs["control"],
            anima_cost=attrs["anima_cost"],
            level=level,
            restriction_ids=tuple(r.id for r in attrs["restriction_ids"]),
            capability_grants=tuple(
                CapabilityGrantSpec(
                    capability_id=c["capability_id"].id,
                    base_value=c["base_value"],
                    intensity_multiplier=c["intensity_multiplier"],
                )
                for c in attrs["capability_grants"]
            ),
            damage_profiles=tuple(
                DamageProfileSpec(
                    damage_type_id=(
                        d["damage_type_id"].id if d["damage_type_id"] is not None else None
                    ),
                    damage_size=d["damage_size"],
                    ignores_soak=d["ignores_soak"],
                    resistance_shift=d["resistance_shift"],
                    bypasses_wards=d["bypasses_wards"],
                )
                for d in attrs["damage_profiles"]
            ),
            applied_conditions=tuple(
                AppliedConditionSpec(
                    condition_id=a["condition_id"].id,
                    base_severity=a["base_severity"],
                    base_duration_rounds=a.get("base_duration_rounds"),
                )
                for a in attrs["applied_conditions"]
            ),
            removed_conditions=tuple(
                RemovedConditionSpec(
                    condition_id=r["condition_id"].id,
                    target_kind=r["target_kind"],
                    minimum_success_level=r["minimum_success_level"],
                    remove_all_stacks=r["remove_all_stacks"],
                )
                for r in attrs["removed_conditions"]
            ),
            treatments=tuple(
                TreatmentSpec(
                    treatment_template_id=t["treatment_template_id"].id,
                    target_kind=t["target_kind"],
                    minimum_success_level=t["minimum_success_level"],
                    mend_cap_fraction=t["mend_cap_fraction"],
                )
                for t in attrs["treatments"]
            ),
            morale_effect=(
                MoraleEffectSpec(**attrs["morale_effect"])
                if attrs.get("morale_effect") is not None
                else None
            ),
            consequence_pool_id=attrs.get("consequence_pool_id"),
        )


# =============================================================================
# Dramatic Moment Tagging — GM/staff endpoint (#1139)
# =============================================================================


_ERR_TAG_POSE_UNAVAILABLE = "That pose is not available to tag."
_ERR_TAG_SCENE_MISMATCH = "That pose belongs to a different scene."
_ERR_TAG_NOT_IN_SCENE = "That character is not part of this scene."


class DramaticMomentTypeSerializer(serializers.ModelSerializer):
    """Read-only catalog of authored dramatic-moment types (for the tag picker)."""

    class Meta:
        model = DramaticMomentType
        fields = ["id", "label", "description", "resonance", "resonance_amount", "per_scene_cap"]


class DramaticMomentTagSerializer(serializers.ModelSerializer):
    """Create + read dramatic-moment tags (#1139).

    Write: accepts ``moment_type`` plus EITHER ``interaction`` (pose) — from which
    ``character_sheet`` and ``scene`` are derived — OR explicit ``character_sheet`` + ``scene``.
    ``tagged_by`` is injected from the requesting account in the view; never client-supplied.
    ``resonance`` (write-only, optional, #5327) names the resonance the tag pays: the scene's GM
    and staff may name any, anyone else's counts only when the character already has it.

    The view has already checked the requester may tag in the scene before this validates
    anything, so a refusal here never tells a stranger whether an id exists. A pose fixes the
    scene (a different ``scene`` is refused), and the character must be the pose's author or
    take part in the scene. What comes back never names the real character or the account
    behind a pose, except to staff.
    """

    resonance = serializers.PrimaryKeyRelatedField(
        queryset=Resonance.objects.all(),
        required=False,
        write_only=True,
        help_text=(
            "The resonance this tag pays. The scene's GM and staff may name any resonance, "
            "whether or not it is in the tagged character's aura; for anyone else it counts "
            "only when she already has it. Omit it to let the moment type and her gifts "
            "decide. The tagged player is told which resonance it paid."
        ),
    )

    class Meta:
        model = DramaticMomentTag
        fields = [
            "id",
            "moment_type",
            "character_sheet",
            "scene",
            "interaction",
            "resonance",
            "tagged_by",
            "tagged_at",
        ]
        read_only_fields = ["tagged_by", "tagged_at"]
        extra_kwargs = {
            "character_sheet": {"required": False},
            "scene": {"required": False},
            "interaction": {"required": False},
        }

    def to_representation(self, instance: DramaticMomentTag) -> dict:
        """Leave out the real character and the account unless the reader is staff."""
        data = super().to_representation(instance)
        request = self.context.get("request")
        if request is None or not request.user.is_staff:
            data.pop("character_sheet", None)
            data.pop("tagged_by", None)
        return data

    def validate(self, attrs: dict) -> dict:
        interaction = attrs.get("interaction")
        if interaction is not None:
            self._settle_pose_anchor(attrs, interaction)
        if attrs.get("character_sheet") is None:
            raise serializers.ValidationError(
                {"character_sheet": "Provide interaction or character_sheet."}
            )
        if interaction is None:
            self._require_in_scene(attrs["character_sheet"], attrs.get("scene"))
        return attrs

    def _require_readable_pose(self, interaction: "Interaction") -> None:
        """Refuse a pose the requester cannot read (staff may tag any)."""
        from world.scenes.models import Interaction  # noqa: PLC0415

        request = self.context.get("request")
        if request is None or request.user.is_staff:
            return
        if not Interaction.objects.readable_by(request.user).filter(pk=interaction.pk).exists():
            raise serializers.ValidationError({"interaction": _ERR_TAG_POSE_UNAVAILABLE})

    def _settle_pose_anchor(self, attrs: dict, interaction: "Interaction") -> None:
        """Take the scene and, when none was named, the poser from the pose being tagged."""
        self._require_readable_pose(interaction)
        if attrs.get("scene") is not None and attrs["scene"].pk != interaction.scene_id:
            raise serializers.ValidationError({"scene": _ERR_TAG_SCENE_MISMATCH})
        attrs["scene"] = interaction.scene
        persona = interaction.persona
        sheet = persona.character_sheet if persona is not None else None
        if attrs.get("character_sheet") is not None:
            if sheet is None or attrs["character_sheet"].pk != sheet.pk:
                self._require_in_scene(attrs["character_sheet"], attrs["scene"])
            return
        if sheet is None:
            raise serializers.ValidationError(
                {"character_sheet": "Pose has no character sheet; supply character_sheet."}
            )
        attrs["character_sheet"] = sheet

    def _require_in_scene(self, sheet: CharacterSheet, scene: "Scene | None") -> None:
        """Refuse a character who is not part of the scene being tagged in (staff may tag any)."""
        from world.scenes.services import sheet_is_in_scene  # noqa: PLC0415

        request = self.context.get("request")
        if request is not None and request.user.is_staff:
            return
        if scene is not None and not sheet_is_in_scene(sheet, scene):
            raise serializers.ValidationError({"character_sheet": _ERR_TAG_NOT_IN_SCENE})

    def create(self, validated_data: dict) -> DramaticMomentTag:
        from world.magic.exceptions import (  # noqa: PLC0415
            DramaticMomentCapExceeded,
            EndorsementValidationError,
        )
        from world.magic.services.gain import create_dramatic_moment_tag  # noqa: PLC0415

        try:
            return create_dramatic_moment_tag(
                character_sheet=validated_data["character_sheet"],
                moment_type=validated_data["moment_type"],
                tagged_by=validated_data["tagged_by"],
                scene=validated_data.get("scene"),
                interaction=validated_data.get("interaction"),
                resonance=validated_data.get("resonance"),
            )
        except (EndorsementValidationError, DramaticMomentCapExceeded) as exc:
            raise serializers.ValidationError({"detail": exc.user_message}) from exc


# =============================================================================
# Prepared per-character Audere text (#4101)
# =============================================================================

_ERR_CANNOT_PREPARE_TEXT = "You may not prepare text for that character."
_ERR_TEXT_ALREADY_USED = "That text was used by a crossing and is now a record."
_ERR_DEED_TITLE_DASH = "Use a hyphen, not a dash, in a deed title."


def _character_name_for(sheet: CharacterSheet) -> str:
    """The sheet's primary-persona IC name, or '' if somehow absent.

    Single-object fallback only (retrieve/create/update) — ``CharacterSheet
    .primary_persona`` is a ``.get()``, which is NOT prefetch-cacheable, so
    calling this once per row in a list response is an N+1. List actions
    must batch via ``primary_persona_names_for`` instead (never a ``to_attr``
    prefetch on the idmapper-cached ``CharacterSheet``/``Persona`` models).
    """
    from world.scenes.models import Persona  # noqa: PLC0415

    try:
        return sheet.primary_persona.name
    except Persona.DoesNotExist:
        return ""


def primary_persona_names_for(sheet_ids: Iterable[int]) -> dict[int, str]:
    """Batch ``{character_sheet_id: primary_persona_name}`` for a set of sheets.

    The N+1-avoidance seam for a prepared-text list response: one query for
    the whole page instead of one ``CharacterSheet.primary_persona`` lookup
    per row.
    """
    from world.scenes.constants import PersonaType  # noqa: PLC0415
    from world.scenes.models import Persona  # noqa: PLC0415

    rows = Persona.objects.filter(
        character_sheet_id__in=list(sheet_ids), persona_type=PersonaType.PRIMARY
    ).values_list("character_sheet_id", "name")
    return dict(rows)


def _prepared_by_role(prepared_by: AccountDB | None) -> str:
    if prepared_by is not None and prepared_by.is_staff:
        return PreparedByRole.STAFF
    return PreparedByRole.TABLE_GM


class PreparedCrossingTextSerializer(serializers.ModelSerializer):
    """A character's own prepared Audere Majora crossing text (#4101).

    Authored by staff or the character's table GM (``may_prepare_text_for``).
    Never readable by the crossing player themselves — the vision is a spoiler —
    nor by an unrelated GM; the viewset's queryset is the read-side gate.
    """

    character_name = serializers.SerializerMethodField()
    prepared_by_role = serializers.SerializerMethodField()

    class Meta:
        model = CharacterCrossingText
        fields = [
            "id",
            "character_sheet",
            "character_name",
            "vision_text",
            "manifestation_text",
            "deed_title",
            "prepared_by_role",
            "crossing",
            "updated_at",
        ]
        read_only_fields = ["id", "character_name", "prepared_by_role", "crossing", "updated_at"]

    def get_character_name(self, obj: CharacterCrossingText) -> str:
        names = self.context.get("character_names")
        if names is not None:
            return names.get(obj.character_sheet_id, "")
        return _character_name_for(obj.character_sheet)

    def get_prepared_by_role(self, obj: CharacterCrossingText) -> str:
        return _prepared_by_role(obj.prepared_by)

    def validate_character_sheet(self, sheet: CharacterSheet) -> CharacterSheet:
        from world.magic.services.prepared_text import may_prepare_text_for  # noqa: PLC0415

        request = self.context.get("request")
        if request is None or not may_prepare_text_for(request.user, sheet):
            raise serializers.ValidationError(_ERR_CANNOT_PREPARE_TEXT)
        return sheet

    def validate_deed_title(self, deed_title: str) -> str:
        if "—" in deed_title or "–" in deed_title:
            raise serializers.ValidationError(_ERR_DEED_TITLE_DASH)
        return deed_title

    def validate(self, attrs: dict) -> dict:
        if self.instance is not None and self.instance.crossing_id is not None:
            raise serializers.ValidationError(_ERR_TEXT_ALREADY_USED)
        return attrs

    def create(self, validated_data: dict) -> CharacterCrossingText:
        validated_data["prepared_by"] = self.context["request"].user
        return super().create(validated_data)


class PreparedSurgeTextSerializer(serializers.ModelSerializer):
    """A character's own prepared Audere surge line (#4101). No patron layer."""

    character_name = serializers.SerializerMethodField()
    prepared_by_role = serializers.SerializerMethodField()

    class Meta:
        model = CharacterSurgeText
        fields = [
            "id",
            "character_sheet",
            "character_name",
            "surge_text",
            "prepared_by_role",
            "updated_at",
        ]
        read_only_fields = ["id", "character_name", "prepared_by_role", "updated_at"]

    def get_character_name(self, obj: CharacterSurgeText) -> str:
        names = self.context.get("character_names")
        if names is not None:
            return names.get(obj.character_sheet_id, "")
        return _character_name_for(obj.character_sheet)

    def get_prepared_by_role(self, obj: CharacterSurgeText) -> str:
        return _prepared_by_role(obj.prepared_by)

    def validate_character_sheet(self, sheet: CharacterSheet) -> CharacterSheet:
        from world.magic.services.prepared_text import may_prepare_text_for  # noqa: PLC0415

        request = self.context.get("request")
        if request is None or not may_prepare_text_for(request.user, sheet):
            raise serializers.ValidationError(_ERR_CANNOT_PREPARE_TEXT)
        return sheet

    def create(self, validated_data: dict) -> CharacterSurgeText:
        validated_data["prepared_by"] = self.context["request"].user
        return super().create(validated_data)


# =============================================================================
# Entry flourish REST surface (#1140)
# =============================================================================

_ERR_NO_PENDING_ENTRY_FLOURISH = "No pending entry flourish offer found."


class PendingEntryFlourishOfferSerializer(serializers.ModelSerializer):
    """Player-facing view of a pending entry-flourish offer (#1140). Read-only."""

    class Meta:
        from world.magic.entry_flourish import PendingEntryFlourishOffer  # noqa: PLC0415

        model = PendingEntryFlourishOffer
        fields = ["id", "character_sheet_id", "scene_id", "created_at"]
        read_only_fields = fields


class EntryFlourishRespondSerializer(serializers.Serializer):
    """Request shape for the player's entry-flourish resonance pick.

    Validation-only — the view resolves and ownership-checks the objects
    directly via get_object_or_404 and delegates to ResolveFlourishOfferAction.
    """

    offer_id = serializers.IntegerField()
    resonance_id = serializers.IntegerField()


class EntryFlourishResultSerializer(serializers.Serializer):
    """Read serializer for EntryFlourishResult (entry_flourish.py dataclass)."""

    resonance_id = serializers.IntegerField()
    resonance_name = serializers.CharField()
    granted_amount = serializers.IntegerField()
    scene_id = serializers.IntegerField(allow_null=True)


# =============================================================================
# Drift correction REST surface (#4733, slice 4 of #4672)
# =============================================================================


class DriftQualifyingComponentSerializer(serializers.Serializer):
    """A carried item that counts toward a target-resonance offering, and its route (read-only)."""

    item_id = serializers.IntegerField(source="item.pk")
    name = serializers.CharField(source="item.display_name")
    mode = serializers.CharField()


class DriftTargetResonanceSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    affinity = serializers.CharField(source="affinity.name")


class DriftConversionCapSerializer(serializers.Serializer):
    """One cap of an open chance to atone: what may still be turned toward a resonance."""

    target_resonance = DriftTargetResonanceSerializer()
    cap_remaining = serializers.IntegerField(source="cap")


class DriftConversionOfferSerializer(serializers.ModelSerializer):
    """The character's open chance to atone (read-only): where it opened and its caps."""

    # The offer's character: the aura the sheet reads (a CharacterAura's ``character`` is the
    # same sheet pk, #5123).
    character_id = serializers.IntegerField(source="character_sheet_id", read_only=True)
    caps = serializers.SerializerMethodField()

    class Meta:
        model = DriftConversionOffer
        fields = ["id", "scene_id", "character_id", "caps"]
        read_only_fields = fields

    @extend_schema_field(DriftConversionCapSerializer(many=True))
    def get_caps(self, offer: DriftConversionOffer) -> list[dict]:
        caps = offer.caps.select_related("target_resonance__affinity")
        return DriftConversionCapSerializer(caps, many=True).data


class RiteReflectionSerializer(serializers.Serializer):
    """One waiting reflection as the rite shows it (read-only)."""

    id = serializers.IntegerField()
    choice = serializers.CharField()
    kind = serializers.CharField()
    title = serializers.CharField()
    where = serializers.CharField(allow_blank=True)
    from_line = serializers.CharField(allow_blank=True)
    excerpt = serializers.CharField(allow_blank=True)
    effect_line = serializers.CharField()


class RiteOfferingSerializer(serializers.Serializer):
    """A carried item that can be the rite's offering (read-only)."""

    item_id = serializers.IntegerField(source="component.item.pk")
    name = serializers.CharField(source="component.item.display_name")
    mode = serializers.CharField(source="component.mode")
    resonance_name = serializers.CharField(source="resonance.name")
    focus_bonus = serializers.IntegerField()


class SettlingRiteReadingSerializer(serializers.Serializer):
    """What the rite of settling would take and ask for (read-only)."""

    reflections = RiteReflectionSerializer(many=True)
    offerings = RiteOfferingSerializer(many=True)
    rite_ready = serializers.BooleanField()
    not_ready_message = serializers.CharField(allow_blank=True)
    check_name = serializers.CharField(allow_blank=True)


class _OwnSheetSerializer(serializers.Serializer):
    """Resolves a character sheet id the caller plays, else 404 (never another's)."""

    def _own_sheet(self, sheet_id: int) -> CharacterSheet:
        own = RosterEntry.objects.for_account(self.context["request"].user).character_ids()
        sheet = CharacterSheet.objects.filter(pk=sheet_id, pk__in=own).first()
        if sheet is None:
            msg = "You have no such character."
            raise NotFound(msg)
        return sheet


class SettlingRiteReadQuerySerializer(_OwnSheetSerializer):
    """Query shape for GET /api/magic/settling-rite/."""

    character_sheet = serializers.IntegerField()

    def validate(self, attrs: dict) -> dict:
        return {"sheet": self._own_sheet(attrs["character_sheet"])}


class SettlingRitePerformSerializer(_OwnSheetSerializer):
    """Request shape for POST /api/magic/settling-rite/.

    ``validate`` resolves the caller's own character and the offered items, each of which must
    be held by that character (a foreign or stray pk is a 400, never passed on).
    """

    character_sheet_id = serializers.IntegerField()
    component_ids = serializers.ListField(
        child=serializers.IntegerField(), required=False, default=list
    )

    def validate(self, attrs: dict) -> dict:
        sheet = self._own_sheet(attrs["character_sheet_id"])
        wanted = list(dict.fromkeys(attrs["component_ids"]))
        held = {
            item.pk: item
            for item in ItemInstance.objects.filter(
                pk__in=wanted, holder_character_sheet_id=sheet.pk
            ).select_related("template", "quality_tier")
        }
        components = [held[pk] for pk in wanted if pk in held]
        if len(components) != len(wanted):
            msg = "You are not carrying everything you offered."
            raise serializers.ValidationError({"component_ids": msg})
        return {"sheet": sheet, "components": components}


class SettlingRiteResultSerializer(serializers.Serializer):
    """What the rite did, for the one who performed it (read serializer for the result type)."""

    outcome_name = serializers.CharField()
    success_level = serializers.IntegerField()
    focus_bonus = serializers.IntegerField()
    lines = serializers.ListField(child=serializers.CharField())


# =============================================================================
# Technique progress meters — web surface for check-based training (#2739)
# =============================================================================


class TechniqueProgressSerializer(serializers.ModelSerializer):
    """Read serializer for a learner's ``TechniqueProgress`` meter (#2739 Task 2).

    ``weekly_remaining`` is populated only when the view supplies a
    ``weekly_remaining_by_technique_id`` mapping in the serializer context — a
    single batched query the view runs once per request (never per-row) — so
    it degrades to ``None`` rather than firing an N+1 query when omitted.
    """

    technique_id = serializers.IntegerField(read_only=True)
    technique_name = serializers.CharField(source="technique.name", read_only=True)
    teacher_name = serializers.SerializerMethodField()
    is_self_study = serializers.SerializerMethodField()
    source_label = serializers.SerializerMethodField()
    weekly_remaining = serializers.SerializerMethodField()

    class Meta:
        model = TechniqueProgress
        fields = [
            "id",
            "technique_id",
            "technique_name",
            "points_accumulated",
            "total_required",
            "teacher_name",
            "is_self_study",
            "source_label",
            "weekly_remaining",
        ]
        read_only_fields = fields

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_teacher_name(self, obj: TechniqueProgress) -> str | None:
        """The teacher's anonymity-respecting display name, or ``None`` for self-study."""
        if obj.teacher_tenure_id is None:
            return None
        return obj.teacher_tenure.display_name

    def get_is_self_study(self, obj: TechniqueProgress) -> bool:
        """False for a meter a player teacher or an Academy trainer opened (#2741)."""
        from world.magic.services.technique_training import is_academy_instructed  # noqa: PLC0415

        return obj.teacher_tenure_id is None and not is_academy_instructed(obj)

    def get_source_label(self, obj: TechniqueProgress) -> str:
        return obj.get_source_display()

    @extend_schema_field(serializers.IntegerField(allow_null=True))
    def get_weekly_remaining(self, obj: TechniqueProgress) -> int | None:
        remaining_by_id = self.context.get("weekly_remaining_by_technique_id")
        if remaining_by_id is None:
            return None
        return remaining_by_id.get(obj.technique_id)


class TrainTechniqueRequestSerializer(serializers.Serializer):
    """Request shape for ``POST .../technique-progress/<technique_id>/train/``."""

    ap_to_invest = serializers.IntegerField(required=False, min_value=1)


# =============================================================================
# Thread resonance change (slice 6 of #4672)
# =============================================================================


class ThreadResonanceOptionSerializer(serializers.Serializer):
    """One resonance a thread may move to, with the carried items that pay the rite (read-only).

    ``qualifying`` reads ``context["qualifying"]``: the carried items that pay, keyed by
    resonance pk, worked out once for every option by the view
    (``qualifying_components_by_target``), so this serializer queries nothing per option.
    ``conversion_type`` is null for a retune within the source resonance's own affinity.
    ``projected_points`` is what the target's row would gain from the amount being moved.
    """

    resonance_id = serializers.IntegerField(source="resonance.pk")
    resonance_name = serializers.CharField(source=_SOURCE_RESONANCE_NAME)
    affinity_name = serializers.CharField(source="resonance.affinity.name")
    conversion_type = serializers.ChoiceField(choices=ConversionType.choices, allow_null=True)
    projected_points = serializers.IntegerField()
    qualifying = serializers.SerializerMethodField()

    @extend_schema_field(DriftQualifyingComponentSerializer(many=True))
    def get_qualifying(self, option: "ThreadResonanceOption") -> list[dict]:
        components = self.context["qualifying"].get(option.resonance.pk, [])
        return DriftQualifyingComponentSerializer(components, many=True).data


class ThreadResonanceOptionsSerializer(serializers.Serializer):
    """GET /api/magic/threads/{id}/resonance-options/ response (read-only).

    ``ritual_id`` is the authored retune rite to perform, null while staff have not made one.
    ``offering_required`` / ``offering_count``: whether the rite asks for target-resonance
    offerings and how many units (the web pays only those). ``unavailable_reason`` is the
    refusal to show in place of the options, "" when the thread can move.
    """

    ritual_id = serializers.IntegerField(allow_null=True)
    offering_required = serializers.BooleanField()
    offering_count = serializers.IntegerField()
    unavailable_reason = serializers.CharField(allow_blank=True)
    options = ThreadResonanceOptionSerializer(many=True)


# =============================================================================
# The anima ritual's two resonance picks (#5280)
# =============================================================================


class AnimaRitualResonanceSerializer(serializers.ModelSerializer):
    """One resonance a pick may take (read-only): enough to list it and name its affinity."""

    affinity_name = serializers.CharField(source="affinity.name", read_only=True)

    class Meta:
        model = Resonance
        fields = ["id", "name", "affinity_name"]
        read_only_fields = fields


class AnimaRitualAttunementSerializer(serializers.Serializer):
    """What changing the picks costs, read from the ``AnimaConfig`` singleton (read-only).

    ``check_type_name`` is null while no check is set, and then the attunement rolls nothing.
    """

    anima_cost = serializers.IntegerField(source="attunement_anima_cost", read_only=True)
    resonance_cost = serializers.IntegerField(source="attunement_resonance_cost", read_only=True)
    ap_cost = serializers.IntegerField(source="attunement_ap_cost", read_only=True)
    check_type_name = serializers.SerializerMethodField()

    def get_check_type_name(self, config: object) -> str | None:
        check_type = config.attunement_check_type
        return check_type.name if check_type is not None else None


class AnimaRitualChoicesSerializer(serializers.Serializer):
    """The ritual's choices and picks, with the attunement's costs (read-only).

    Built over an ``AnimaRitualChoices``. ``primal`` and ``outward`` list the resonances the
    character holds that each slot may take; ``primal_pick`` and ``outward_pick`` are what the
    ritual carries (null when unset); ``locked`` is true once either is set.
    """

    primal = AnimaRitualResonanceSerializer(many=True, read_only=True)
    outward = AnimaRitualResonanceSerializer(many=True, read_only=True)
    primal_pick = AnimaRitualResonanceSerializer(read_only=True, allow_null=True)
    outward_pick = AnimaRitualResonanceSerializer(read_only=True, allow_null=True)
    locked = serializers.BooleanField(read_only=True)
    attunement = serializers.SerializerMethodField()

    @extend_schema_field(AnimaRitualAttunementSerializer)
    def get_attunement(self, _choices: object) -> dict:
        from world.magic.models import AnimaConfig  # noqa: PLC0415

        config = AnimaConfig.get_singleton()
        return AnimaRitualAttunementSerializer(config).data


class AnimaRitualChoicesQuerySerializer(serializers.Serializer):
    """Query shape for GET /api/magic/anima-ritual/resonances/.

    ``character_sheet_id`` is resolved the way a ritual perform resolves it: the requester
    must play that character (staff may name any).
    """

    character_sheet_id = serializers.IntegerField()

    def validate_character_sheet_id(self, value: int) -> CharacterSheet:
        return _resolve_account_sheet(value, self.context.get("request"))


class AnimaRitualSetUpSerializer(serializers.Serializer):
    """Request shape for POST /api/magic/anima-ritual/set-up/.

    ``character_sheet_id`` is resolved the way a ritual perform resolves it: the requester must
    play that character (staff may name any). Each pick is a resonance id or null, and the
    service decides whether the picks are held and of the right affinity.
    """

    character_sheet_id = serializers.IntegerField()
    primal_resonance_id = serializers.PrimaryKeyRelatedField(
        queryset=Resonance.objects.select_related("affinity"), allow_null=True, required=False
    )
    outward_resonance_id = serializers.PrimaryKeyRelatedField(
        queryset=Resonance.objects.select_related("affinity"), allow_null=True, required=False
    )

    def validate_character_sheet_id(self, value: int) -> CharacterSheet:
        return _resolve_account_sheet(value, self.context.get("request"))


class AnimaRitualDefineSerializer(serializers.Serializer):
    """Request shape for POST /api/magic/anima-ritual/define/ (#5210).

    ``character_sheet_id`` must name a character the requester plays (staff may name any);
    any other answers 404, the same as a sheet that does not exist. ``stat_id`` and
    ``skill_id`` resolve to their rows here; ``define_anima_ritual`` decides whether they are
    a statistic and a skill outside Magic, and whether the resonance picks are held.
    """

    character_sheet_id = serializers.IntegerField()
    name = serializers.CharField(max_length=120)
    description = serializers.CharField(max_length=2000)
    stat_id = serializers.IntegerField()
    skill_id = serializers.IntegerField()
    primal_resonance_id = serializers.PrimaryKeyRelatedField(
        queryset=Resonance.objects.select_related("affinity"), allow_null=True, required=False
    )
    outward_resonance_id = serializers.PrimaryKeyRelatedField(
        queryset=Resonance.objects.select_related("affinity"), allow_null=True, required=False
    )

    def validate_character_sheet_id(self, value: int) -> CharacterSheet:
        return _resolve_account_sheet(value, self.context.get("request"), exception_class=NotFound)

    def validate_stat_id(self, value: int) -> object:
        from world.traits.models import Trait  # noqa: PLC0415

        try:
            return Trait.objects.get(pk=value)
        except Trait.DoesNotExist as exc:
            msg = "That is not a statistic."
            raise serializers.ValidationError(msg) from exc

    def validate_skill_id(self, value: int) -> object:
        from world.skills.models import Skill  # noqa: PLC0415

        try:
            return Skill.objects.get(pk=value, is_active=True)
        except Skill.DoesNotExist as exc:
            msg = "That is not a skill."
            raise serializers.ValidationError(msg) from exc


class AnimaRitualDefinedSerializer(serializers.Serializer):
    """Reply to POST /api/magic/anima-ritual/define/: the new ritual's id and name (#5210)."""

    id = serializers.IntegerField()
    name = serializers.CharField()


class AnimaRitualAttuneSerializer(serializers.Serializer):
    """Request shape for POST /api/magic/anima-ritual/attune/.

    ``character_sheet_id`` is resolved the way a ritual perform resolves it: the requester must
    play that character (staff may name any). Both picks are required, each a resonance id or
    null (null clears that slot), because an attunement writes both. The service decides whether
    they are held, of the right affinity and paid for.
    """

    character_sheet_id = serializers.IntegerField()
    primal_resonance_id = serializers.PrimaryKeyRelatedField(
        queryset=Resonance.objects.select_related("affinity"), allow_null=True
    )
    outward_resonance_id = serializers.PrimaryKeyRelatedField(
        queryset=Resonance.objects.select_related("affinity"), allow_null=True
    )

    def validate_character_sheet_id(self, value: int) -> CharacterSheet:
        return _resolve_account_sheet(value, self.context.get("request"))


class AnimaRitualAttunedSerializer(serializers.Serializer):
    """The reply to an attunement (read-only): the ritual's choices as they stand now, the line
    the player reads, and whether the picks changed (false when the roll failed)."""

    choices = AnimaRitualChoicesSerializer(read_only=True)
    message = serializers.CharField(read_only=True)
    changed = serializers.BooleanField(read_only=True)


# =============================================================================
# A partner's answer to an anima ritual (#5280)
# =============================================================================


class AnimaRitualEndorsementSerializer(serializers.ModelSerializer):
    """A ritual that reached for the requester's character and waits for their answer.

    ``performer_name`` is the persona the performer wore for the ritual, ``prompt`` the
    question the partner is asked, and ``partner_line`` the sentence about what the ritual
    already did to the partner's fatigue, in the past tense (blank when it did nothing).
    """

    performer_name = serializers.CharField(source="performer_persona.name", read_only=True)
    prompt = serializers.SerializerMethodField()
    partner_line = serializers.SerializerMethodField()

    class Meta:
        model = AnimaRitualPerformance
        fields = ["id", "performer_name", "prompt", "partner_line"]
        read_only_fields = fields

    def get_prompt(self, performance: AnimaRitualPerformance) -> str:
        from world.magic.services.ritual_bond import partner_endorsement_prompt  # noqa: PLC0415

        return partner_endorsement_prompt(
            performance.performer_persona.name, performance.outward_resonance
        )

    def get_partner_line(self, performance: AnimaRitualPerformance) -> str:
        from world.magic.services.ritual_bond import partner_card_line  # noqa: PLC0415

        return partner_card_line(performance.outward_resonance, performance.performer_persona.name)


class AnimaRitualAnswerSerializer(serializers.Serializer):
    """The body of an answer: true to endorse the ritual, false to withhold."""

    endorse = serializers.BooleanField()


# ---------------------------------------------------------------------------
# Thread perks (#4458): what the perk screen reads, and the three things it writes


class PerkTagSerializer(serializers.Serializer):
    """A resonance or an affinity shown as a chip: its id and its name."""

    id = serializers.IntegerField(read_only=True)
    name = serializers.CharField(read_only=True)


def _perk_tag(row) -> dict[str, object] | None:
    """The chip for a perk's resonance or affinity, or None when the perk names neither."""
    return None if row is None else {"id": row.pk, "name": row.name}


class OwnedThreadPerkSerializer(serializers.Serializer):
    """One perk a thread holds: staff's text beside the player's own, and whether it works.

    ``display_name`` and ``display_description`` are her own text, else the text she wrote for
    the perk this one upgrades, else staff's. ``effects`` are the perk's effect lines.
    ``inherited_look_text`` and ``inherited_sight_text`` are what she wrote for the perk this
    one upgrades. ``shown_persona_ids`` are the personas the perk is switched on for.
    """

    holding_id = serializers.IntegerField(source="holding.pk", read_only=True)
    perk_id = serializers.IntegerField(source="holding.perk_id", read_only=True)
    staff_name = serializers.CharField(source="holding.perk.name", read_only=True)
    staff_description = serializers.CharField(source="holding.perk.description", read_only=True)
    description_guidance = serializers.CharField(
        source="holding.perk.description_guidance", read_only=True
    )
    custom_name = serializers.CharField(source="holding.custom_name", read_only=True)
    custom_description = serializers.CharField(source="holding.custom_description", read_only=True)
    staff_look_text = serializers.CharField(source="holding.perk.look_text", read_only=True)
    staff_sight_text = serializers.CharField(source="holding.perk.sight_text", read_only=True)
    custom_look_text = serializers.CharField(source="holding.custom_look_text", read_only=True)
    custom_sight_text = serializers.CharField(source="holding.custom_sight_text", read_only=True)
    inherited_look_text = serializers.CharField(read_only=True)
    inherited_sight_text = serializers.CharField(read_only=True)
    shown_persona_ids = serializers.ListField(child=serializers.IntegerField(), read_only=True)
    display_name = serializers.CharField(read_only=True)
    display_description = serializers.CharField(read_only=True)
    resonance = serializers.SerializerMethodField()
    affinity = serializers.SerializerMethodField()
    effects = serializers.ListField(child=serializers.CharField(), read_only=True)
    points_spent = serializers.IntegerField(source="holding.points_spent", read_only=True)
    active = serializers.BooleanField(read_only=True)
    inactive_reason = serializers.CharField(read_only=True)
    requires_name = serializers.CharField(read_only=True)

    @extend_schema_field(PerkTagSerializer(allow_null=True))
    def get_resonance(self, state) -> dict[str, object] | None:
        return _perk_tag(state.holding.perk.resonance)

    @extend_schema_field(PerkTagSerializer(allow_null=True))
    def get_affinity(self, state) -> dict[str, object] | None:
        return _perk_tag(state.holding.perk.affinity)


class AvailableThreadPerkSerializer(serializers.Serializer):
    """One perk a thread is offered: its cost, what stands in the way and any kept text.

    The ``refunded_custom_*`` fields are what the player wrote the last time this thread held
    the perk, so buying it again can bring the text back. ``inherited_look_text`` and
    ``inherited_sight_text`` are what she wrote for the held perk this one upgrades.
    ``blocked_reason`` is the line a buy would refuse with when her Motif lacks the perk's facet
    or the thread is not her primary vow, and empty otherwise. ``effects`` are the perk's effect
    lines.
    """

    perk_id = serializers.IntegerField(source="perk.pk", read_only=True)
    staff_name = serializers.CharField(source="perk.name", read_only=True)
    staff_description = serializers.CharField(source="perk.description", read_only=True)
    description_guidance = serializers.CharField(source="perk.description_guidance", read_only=True)
    resonance = serializers.SerializerMethodField()
    affinity = serializers.SerializerMethodField()
    cost = serializers.IntegerField(read_only=True)
    can_buy = serializers.BooleanField(read_only=True)
    blocked_reason = serializers.CharField(read_only=True)
    effects = serializers.ListField(child=serializers.CharField(), read_only=True)
    points_short = serializers.IntegerField(read_only=True)
    resonance_points_needed = serializers.IntegerField(read_only=True)
    resonance_points_have = serializers.IntegerField(read_only=True)
    requires_name = serializers.SerializerMethodField()
    requires_held = serializers.BooleanField(read_only=True)
    refunded_custom_name = serializers.SerializerMethodField()
    refunded_custom_description = serializers.SerializerMethodField()
    refunded_custom_look_text = serializers.SerializerMethodField()
    refunded_custom_sight_text = serializers.SerializerMethodField()
    staff_look_text = serializers.CharField(source="perk.look_text", read_only=True)
    staff_sight_text = serializers.CharField(source="perk.sight_text", read_only=True)
    inherited_look_text = serializers.SerializerMethodField()
    inherited_sight_text = serializers.SerializerMethodField()

    @extend_schema_field(PerkTagSerializer(allow_null=True))
    def get_resonance(self, row) -> dict[str, object] | None:
        return _perk_tag(row.perk.resonance)

    @extend_schema_field(PerkTagSerializer(allow_null=True))
    def get_affinity(self, row) -> dict[str, object] | None:
        return _perk_tag(row.perk.affinity)

    def get_requires_name(self, row) -> str:
        """The required perk under the name its holder reads: hers when held, else staff's."""
        if row.requires is None:
            return ""
        return self.context["held_names"].get(row.requires.pk, row.requires.name)

    def _refunded(self, row) -> RefundedPerkText:
        return self.context["refunded_text"].get(row.perk.pk, RefundedPerkText())

    def get_refunded_custom_name(self, row) -> str:
        return self._refunded(row).name

    def get_refunded_custom_description(self, row) -> str:
        return self._refunded(row).description

    def get_refunded_custom_look_text(self, row) -> str:
        return self._refunded(row).look_text

    def get_refunded_custom_sight_text(self, row) -> str:
        return self._refunded(row).sight_text

    def _required_holding(self, row):
        """Her held row of the perk this one upgrades, or None."""
        if row.requires is None:
            return None
        return self.context["held_rows"].get(row.requires.pk)

    def get_inherited_look_text(self, row) -> str:
        holding = self._required_holding(row)
        return holding.custom_look_text if holding else ""

    def get_inherited_sight_text(self, row) -> str:
        holding = self._required_holding(row)
        return holding.custom_sight_text if holding else ""


class PerkPointsSerializer(serializers.Serializer):
    """A thread's perk points: earned from its level, spent on held perks, and what is free."""

    earned = serializers.IntegerField(read_only=True)
    spent = serializers.IntegerField(read_only=True)
    free = serializers.IntegerField(read_only=True)


class ThreadPerkListSerializer(serializers.Serializer):
    """One thread's perk screen: its points, the perks it holds and the perks it is offered.

    ``refund_ap_cost`` is the action points one refund costs; 0 means it costs none.
    """

    points = PerkPointsSerializer(read_only=True)
    refund_ap_cost = serializers.IntegerField(read_only=True)
    owned = OwnedThreadPerkSerializer(many=True, read_only=True)
    available = serializers.SerializerMethodField()

    @extend_schema_field(AvailableThreadPerkSerializer(many=True))
    def get_available(self, listing) -> list[dict[str, object]]:
        held_names = {state.holding.perk_id: state.display_name for state in listing.owned}
        held_rows = {state.holding.perk_id: state.holding for state in listing.owned}
        return AvailableThreadPerkSerializer(
            listing.available,
            many=True,
            context={
                "refunded_text": listing.refunded_text,
                "held_names": held_names,
                "held_rows": held_rows,
            },
        ).data


class HeldThreadPerksSerializer(serializers.Serializer):
    """Every held perk on one live thread, for the character sheet's read-only list."""

    thread_id = serializers.IntegerField(source="thread.pk", read_only=True)
    thread_name = serializers.CharField(read_only=True)
    target_kind = serializers.CharField(source="thread.target_kind", read_only=True)
    owned = OwnedThreadPerkSerializer(source="perks", many=True, read_only=True)


class ThreadPerkRenameSerializer(serializers.Serializer):
    """The body of a rename: the player's own words for a held perk.

    The look and sight texts carry no default: a text left out keeps what is saved, and a
    blank one clears it.
    """

    custom_name = serializers.CharField(
        max_length=CUSTOM_NAME_MAX_LENGTH, required=False, allow_blank=True, default=""
    )
    custom_description = serializers.CharField(
        max_length=CUSTOM_DESCRIPTION_MAX_LENGTH, required=False, allow_blank=True, default=""
    )
    custom_look_text = serializers.CharField(
        max_length=CUSTOM_DESCRIPTION_MAX_LENGTH,
        required=False,
        allow_blank=True,
        validators=[_check_persona_line],
    )
    custom_sight_text = serializers.CharField(
        max_length=CUSTOM_DESCRIPTION_MAX_LENGTH,
        required=False,
        allow_blank=True,
        validators=[_check_persona_line],
    )


class ThreadPerkBuySerializer(ThreadPerkRenameSerializer):
    """The body of a buy: the thread, the perk and the player's own text for it.

    The thread and the perk are named by id. The action refuses a thread that is not the
    character's own, and a perk the thread is not offered, with the same line.
    """

    thread = serializers.IntegerField(min_value=1)
    perk = serializers.IntegerField(min_value=1)


class ThreadPerkPreviewSerializer(serializers.Serializer):
    """The body of a preview: the thread, the perk and the two texts as typed so far."""

    thread = serializers.IntegerField(min_value=1)
    perk = serializers.IntegerField(min_value=1)
    custom_look_text = serializers.CharField(
        max_length=CUSTOM_DESCRIPTION_MAX_LENGTH, required=False, allow_blank=True, default=""
    )
    custom_sight_text = serializers.CharField(
        max_length=CUSTOM_DESCRIPTION_MAX_LENGTH, required=False, allow_blank=True, default=""
    )


class PerkPreviewSerializer(serializers.Serializer):
    """How a perk's texts read on the persona its owner is wearing; blank when nothing does."""

    persona_name = serializers.CharField(read_only=True)
    look_line = serializers.CharField(read_only=True)
    sight_line = serializers.CharField(read_only=True)


class ThreadPerkShowSerializer(serializers.Serializer):
    """The body of a switch: one of the character's personas, and on or off."""

    persona = serializers.IntegerField(min_value=1)
    shown = serializers.BooleanField()
