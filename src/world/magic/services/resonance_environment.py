"""Services for the resonance-environment primitive."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import TYPE_CHECKING, NamedTuple

from django.db import models, transaction

from actions.types import WeightedConsequence
from evennia_extensions.models import RoomProfile
from world.areas.models import AreaClosure
from world.checks.consequence_resolution import apply_resolution, select_consequence_from_result
from world.checks.constants import EffectType
from world.checks.models import CheckType
from world.checks.services import (
    difficulty_points,
    difficulty_step_points,
    perform_check_with_modifiers,
)
from world.checks.types import ResolutionContext
from world.conditions.services import apply_condition, remove_condition
from world.covenants.perks.constants import Situation
from world.locations.constants import KeyType
from world.locations.models import LocationValueModifier
from world.locations.services import effective_value, effective_values_for_rooms
from world.magic.constants import (
    ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME,
    AffinityInteractionKind,
    MagicActivity,
    ResonanceDirection,
    ResonanceValence,
)
from world.magic.models import (
    AffinityInteraction,
    KindlingSituation,
    ResonanceEnvironmentConfig,
)
from world.magic.models.affinity import Affinity, Resonance
from world.magic.models.aura import CharacterAura
from world.magic.models.resonance_environment import ResonanceAlignmentBoonTier
from world.magic.services.acting_aura import acting_aura, working_affinities
from world.magic.services.magic_skills import activity_skill_terms
from world.magic.types.aura import ActingAura

if TYPE_CHECKING:
    from evennia.objects.objects import DefaultObject

    from world.character_sheets.models import CharacterSheet
    from world.conditions.models import ConditionInstance
    from world.magic.models.techniques import Technique


#: The ``source_description`` a tier condition is applied with, so it can be cleared by where it
#: came from and not only by which template it is (#3771): staff editing a tier cannot strand a
#: condition the cleared-template cache has not heard of.
RESONANCE_ALIGNMENT_SOURCE = "resonance environment alignment"


@dataclass(frozen=True)
class ResonanceEnvironmentEffect:
    """Result of evaluate_resonance_environment.

    valence:              ResonanceValence value, or "" when inert.
    kind:                 AffinityInteractionKind value, or "" when inert.
    direction:            ResonanceDirection value.
    magnitude:            0 when inert; >0 scales boon or harm.
    source_affinity:      The caster's working affinity, or None when inert.
    environment_affinity: The place's dominant affinity, or None when inert.
    interaction:          The resolved AffinityInteraction row, or None when inert.
                          Carried from the primitive so consumers never re-query it.
    backfire_difficulty:  Precomputed check difficulty for OPPOSED backfire.
                          0 when inert or when valence is not OPPOSED.
                          Formula: baseline(backfire_base_difficulty_level) + magnitude *
                          backfire_difficulty_per_magnitude_tenths of a level's width.
    """

    valence: str
    kind: str
    direction: str
    magnitude: int
    source_affinity: Affinity | None
    environment_affinity: Affinity | None
    interaction: AffinityInteraction | None
    backfire_difficulty: int


def magical_profile(character_sheet: CharacterSheet) -> CharacterAura | None:
    """Return the character's CharacterAura, or None if not magically active.

    Magically active == the sheet's character has a related CharacterAura
    (every finalized PC; created unconditionally at CG by finalize_magic_data).
    A CharacterSheet may exist without an aura (NPC sheet / not-yet-finalized)
    → Quiescent. Sole magic-capability gate; stores nothing, not granted.
    """
    try:
        return character_sheet.character.aura
    except CharacterAura.DoesNotExist:
        return None


def _inert(direction: str = ResonanceDirection.BALANCED) -> ResonanceEnvironmentEffect:
    """Return an inert effect with no interaction."""
    return ResonanceEnvironmentEffect(
        valence="",
        kind="",
        direction=direction,
        magnitude=0,
        source_affinity=None,
        environment_affinity=None,
        interaction=None,
        backfire_difficulty=0,
    )


def _get_room_resonances(room: DefaultObject) -> list[Resonance]:
    """Return all Resonance objects with any cascade contribution to this room.

    Queries LocationValueModifier rows where key_type=RESONANCE for the
    room's cascade (room-profile level + ancestor area levels). Returns
    distinct Resonance instances. Returns empty list if the room has no
    RoomProfile.
    """
    try:
        profile = room.room_profile
    except RoomProfile.DoesNotExist:
        return []

    area = profile.area
    ancestor_ids: list[int] = []
    if area is not None:
        ancestor_ids = list(
            AreaClosure.objects.filter(descendant_id=area.pk).values_list("ancestor_id", flat=True)
        )

    modifier_qs = LocationValueModifier.objects.filter(
        key_type=KeyType.RESONANCE,
    ).filter(models.Q(room_profile=profile) | models.Q(area_id__in=ancestor_ids))

    resonance_ids = modifier_qs.values_list("resonance_id", flat=True).distinct()
    return list(Resonance.objects.filter(pk__in=resonance_ids).select_related("affinity"))


def _dominant_place_affinity(room: DefaultObject, resonances: list[Resonance]) -> Affinity | None:
    """Determine the place's dominant affinity.

    Over the room's cascade resonances, the affinity whose summed
    effective_value(room, resonance=r) is largest. Tiebreak on equal
    sums by Affinity.name ascending (deterministic).

    Returns None if resonances is empty or all effective values are 0.
    """
    # Sum effective_value per affinity
    affinity_sums: dict[int, tuple[int, Affinity]] = {}
    for resonance in resonances:
        aff = resonance.affinity
        val = effective_value(room, resonance=resonance)
        if aff.pk not in affinity_sums:
            affinity_sums[aff.pk] = (0, aff)
        current_sum, _ = affinity_sums[aff.pk]
        affinity_sums[aff.pk] = (current_sum + val, aff)

    if not affinity_sums:
        return None

    # Find max; tiebreak by Affinity.name ascending
    best_sum = max(v for v, _ in affinity_sums.values())
    candidates = [(aff.name, aff) for total, aff in affinity_sums.values() if total == best_sum]
    candidates.sort(key=lambda pair: pair[0])
    return candidates[0][1]


class ResonanceReading(NamedTuple):
    """One resolved cascade resonance at a place (#3534 — the builder panel's row)."""

    name: str
    affinity: str | None
    magnitude: int


def room_resonance_values(room: DefaultObject) -> dict[Resonance, int]:
    """Every cascade resonance holding at a room with its resolved magnitude, one fixed read.

    ``_get_room_resonances`` for the candidate set, then ``effective_values_for_rooms`` for
    the resolved magnitudes in one batch (override-beats-modifiers, most-specific-wins: the
    same resolution every mechanical consumer uses), so the staff panel and the room's sensed
    charge share one read whose cost does not grow with the number of resonances (#3771).
    Zero-magnitude rows are dropped; a room with no profile holds none.
    """
    resonances = _get_room_resonances(room)
    if not resonances:
        return {}
    values = effective_values_for_rooms([room], resonances=resonances)[room.pk]
    return {resonance: value for resonance, value in values.items() if value != 0}


def room_resonance_readings(room: DefaultObject) -> list[ResonanceReading]:
    """Every cascade resonance holding at a room with its resolved magnitude (#3534).

    The builder Resonance panel's read, built on ``room_resonance_values``. Zero-magnitude
    rows are dropped; sorted strongest-first, name ascending on ties.
    """
    readings = [
        ResonanceReading(
            name=resonance.name,
            affinity=resonance.affinity.name if resonance.affinity_id else None,
            magnitude=magnitude,
        )
        for resonance, magnitude in room_resonance_values(room).items()
    ]
    readings.sort(key=lambda r: (-r.magnitude, r.name))
    return readings


def area_resonance_readings(area: object) -> list[ResonanceReading]:
    """Every cascade resonance an area's chain contributes, with magnitudes (#3534).

    The area-document panel's read. Resolution mirrors the room path's
    area arm: a chain override wins (most-specific — lowest area level);
    otherwise modifier ``current_value`` sums across the chain. A room
    beneath may still override locally — this is what the AREA hands down,
    not any single room's final value.
    """
    from world.locations.models import (  # noqa: PLC0415
        LocationValueModifier,
        LocationValueOverride,
    )

    chain_ids = list(
        AreaClosure.objects.filter(descendant_id=area.pk).values_list("ancestor_id", flat=True)
    )
    if area.pk not in chain_ids:
        chain_ids.append(area.pk)

    overrides = list(
        LocationValueOverride.objects.filter(
            key_type=KeyType.RESONANCE, area_id__in=chain_ids
        ).select_related("resonance__affinity", "area")
    )
    modifiers = list(
        LocationValueModifier.objects.filter(
            key_type=KeyType.RESONANCE, area_id__in=chain_ids
        ).select_related("resonance__affinity")
    )

    override_by_resonance: dict[int, object] = {}
    for override in overrides:
        held = override_by_resonance.get(override.resonance_id)
        if held is None or override.area.level < held.area.level:
            override_by_resonance[override.resonance_id] = override

    sums: dict[int, int] = {}
    rows: dict[int, object] = {}
    for modifier in modifiers:
        rows[modifier.resonance_id] = modifier.resonance
        sums[modifier.resonance_id] = sums.get(modifier.resonance_id, 0) + modifier.current_value()
    for override in overrides:
        rows[override.resonance_id] = override.resonance

    readings = []
    for resonance_id, resonance in rows.items():
        override = override_by_resonance.get(resonance_id)
        magnitude = override.value if override is not None else sums.get(resonance_id, 0)
        if magnitude == 0:
            continue
        readings.append(
            ResonanceReading(
                name=resonance.name,
                affinity=resonance.affinity.name if resonance.affinity_id else None,
                magnitude=magnitude,
            )
        )
    readings.sort(key=lambda r: (-r.magnitude, r.name))
    return readings


def get_room_dominant_affinity(room: DefaultObject) -> Affinity | None:
    """Return the dominant cascade affinity for a room, or None if inert.

    Wraps ``_get_room_resonances`` + ``_dominant_place_affinity`` as a public
    entry point for callers outside this module (e.g. ``Room.dominant_affinity``).
    Returns None when the room has no RoomProfile, no tagged resonances, or
    all effective values are zero.
    """
    resonances = _get_room_resonances(room)
    return _dominant_place_affinity(room, resonances)


def _place_magnitude(
    room: DefaultObject,
    place_affinity: Affinity,
    resonances: list[Resonance],
) -> int:
    """Sum effective_value(room, resonance=r) over place-affinity resonances."""
    return sum(
        effective_value(room, resonance=r) for r in resonances if r.affinity_id == place_affinity.pk
    )


def _all_place_affinity_magnitudes(
    room: DefaultObject,
    resonances: list[Resonance],
) -> dict[Affinity, int]:
    """Sum effective_value per distinct Affinity across all cascade resonances.

    Used by the enriched formula to weight contributions from every place affinity,
    not only the dominant one. Affinities whose total is zero are excluded.
    """
    sums: dict[int, tuple[Affinity, int]] = {}
    for r in resonances:
        aff = r.affinity
        val = effective_value(room, resonance=r)
        if aff.pk not in sums:
            sums[aff.pk] = (aff, 0)
        aff_obj, current = sums[aff.pk]
        sums[aff.pk] = (aff_obj, current + val)
    return {aff_obj: total for aff_obj, total in sums.values() if total > 0}


def _working_affinities_for_raw(
    technique: Technique | None,
    working_affinity: Affinity,
    *,
    caster: DefaultObject,
    cast_resonance: Resonance | None = None,
) -> list[Affinity]:
    """Return the ordered list of working affinities for the enriched raw sum.

    Cast-time: the cast's working affinities (``working_affinities`` of
    ``cast_working_resonances``: the affinity of the one resonance the cast is worked in, or
    the worn alternate self's, #4731, #5231), preserving encounter order (the caller's loop
    is deterministic). Presence-time: just the single dominant aura affinity.
    """
    if technique is None:
        return [working_affinity]
    from world.magic.specialization.services import cast_working_resonances  # noqa: PLC0415

    return working_affinities(
        caster.character_sheet, cast_working_resonances(caster, technique, cast_resonance)
    )


def _enriched_raw(
    aura: ActingAura,
    all_working: list[Affinity],
    place_magnitudes: dict[Affinity, int],
    primary_valence: str,
    config: ResonanceEnvironmentConfig,
) -> Decimal:
    """Compute the enriched raw severity by summing all same-valence (G, P) pair contributions.

    For each (working-affinity G, place-affinity P) pair whose AffinityInteraction shares
    ``primary_valence``:
        contribution = place_magnitude_P × caster_alignment_G × severity_G→P × base_coefficient

    Technique-resonance opposition weighting: ``all_working`` contains the distinct affinity
    from the character's GIFT-thread resonance (cast-time) or just the dominant aura affinity
    (presence-time).
    Multi-resonance place weighting: ``place_magnitudes`` covers every place affinity, so
    secondary affinities contribute in proportion to their magnitude and interaction severity.
    Pairs whose interaction row is absent or has a different valence are skipped.
    """
    raw = Decimal(0)
    for g_aff in all_working:
        g_alignment = aura.percent_for(g_aff) / Decimal(100)
        for p_aff, p_mag in place_magnitudes.items():
            g_p = AffinityInteraction.objects.interaction_for(g_aff, p_aff)
            if g_p is None or g_p.valence != primary_valence:
                continue
            raw += Decimal(p_mag) * g_alignment * g_p.severity_multiplier * config.base_coefficient
    return raw


def _working_affinity_cast_time(
    technique: Technique,
    place_affinity: Affinity,
    *,
    caster: DefaultObject,
    cast_resonance: Resonance | None = None,
) -> tuple[Affinity | None, AffinityInteraction | None]:
    """Determine working affinity for cast-time evaluation.

    Collect the cast's working affinities (``working_affinities`` of
    ``cast_working_resonances``: the affinity of the one resonance the cast is worked in, or
    the worn alternate self's, #4731, #5231). For each, look up AffinityInteraction vs
    place_affinity. Pick the interaction with the highest severity_multiplier; tiebreak by
    Affinity.name ascending.

    Returns (chosen_affinity, chosen_interaction). Returns (None, None) if
    no interactions are found.
    """
    from world.magic.specialization.services import cast_working_resonances  # noqa: PLC0415

    affinities = working_affinities(
        caster.character_sheet, cast_working_resonances(caster, technique, cast_resonance)
    )

    if not affinities:
        return None, None

    # Gather (sort_key, interaction, affinity) tuples for pairs that have a row
    # Sort key: highest severity first (negated), then name ascending for tiebreak
    candidates: list[tuple[Decimal, str, AffinityInteraction, Affinity]] = []
    for aff in affinities:
        interaction = AffinityInteraction.objects.interaction_for(aff, place_affinity)
        if interaction is None:
            continue
        candidates.append((-interaction.severity_multiplier, aff.name, interaction, aff))

    if not candidates:
        return None, None

    candidates.sort(key=lambda t: (t[0], t[1]))
    _, _, chosen_interaction, chosen_affinity = candidates[0]
    return chosen_affinity, chosen_interaction


def _caster_acting_aura(caster: DefaultObject) -> ActingAura | None:
    """The aura ``caster`` acts with (alternate self if active), None without a sheet."""
    sheet = caster.character_sheet
    if sheet is None:
        return None
    return acting_aura(sheet)


def _working_affinity_presence_time(
    aura: ActingAura | None,
    place_affinity: Affinity,
) -> tuple[Affinity | None, AffinityInteraction | None]:
    """Determine working affinity for presence-time evaluation (technique=None).

    Uses the caster's acting-aura dominant affinity. Returns (None, None)
    if the caster has no CharacterAura or no interaction row exists.
    """
    if aura is None or not aura.has_shares:
        return None, None
    working_affinity = aura.dominant_affinity

    interaction = AffinityInteraction.objects.interaction_for(working_affinity, place_affinity)
    if interaction is None:
        return None, None

    return working_affinity, interaction


def _compute_direction(
    interaction: AffinityInteraction,
    caster_alignment: Decimal,
    place_magnitude: int,
    config: ResonanceEnvironmentConfig,
) -> str:
    """Compute direction from caster strength vs place magnitude.

    The strength comparison runs when the interaction is flagged
    ``caster_dominance_defiles`` OR its kind is CORRUPT (the ``OR CORRUPT``
    preserves pair #8's existing computed direction). In that case:
      caster_strength = caster_alignment * 100 * config.caster_power_scalar
      caster_strength - place_magnitude > balanced_band → CASTER_DOMINANT
      place_magnitude - caster_strength > balanced_band → ENVIRONMENT_DOMINANT
      else → BALANCED

    Otherwise (non-flagged AMPLIFY / REJECT / REPEL): ENVIRONMENT_DOMINANT — the
    environment acts on the working; the caster can never overpower the place.
    """
    if interaction.caster_dominance_defiles or interaction.kind == AffinityInteractionKind.CORRUPT:
        caster_strength = caster_alignment * Decimal(100) * config.caster_power_scalar
        diff_caster = caster_strength - Decimal(place_magnitude)
        diff_env = Decimal(place_magnitude) - caster_strength
        if diff_caster > Decimal(config.balanced_band):
            return ResonanceDirection.CASTER_DOMINANT
        if diff_env > Decimal(config.balanced_band):
            return ResonanceDirection.ENVIRONMENT_DOMINANT
        return ResonanceDirection.BALANCED

    return ResonanceDirection.ENVIRONMENT_DOMINANT


def evaluate_resonance_environment(
    *,
    caster: DefaultObject,
    room: DefaultObject,
    technique: Technique | None = None,
    cast_resonance: Resonance | None = None,
) -> ResonanceEnvironmentEffect:
    """How a place of power's resonance reacts to a caster/working.

    ``technique=None`` → presence-time evaluation (no technique-resonance
    factor; uses caster's dominant CharacterAura affinity). ``technique=...``
    → cast-time evaluation, which reacts to the affinity of the one resonance the cast is
    worked in (``cast_resonance``, #5231); a caller that is not a cast and names none gets
    every resonance the Gift manifests as for the caster.

    Mechanism only. Returns the interaction; never applies effects. The
    reactive flow branches on the result and applies authored content.

    Missing CharacterAura → inert (valence="", magnitude=0). Documented
    so callers know NPCs and constructs without aura records are always
    inert in this mechanism.
    """
    # Step 1a: Enumerate the room's cascade resonances.
    room_resonances = _get_room_resonances(room)
    if not room_resonances:
        return _inert()

    # Step 2: Determine place's dominant affinity.
    place_affinity = _dominant_place_affinity(room, room_resonances)
    if place_affinity is None:
        return _inert()

    # Step 1b: Determine working affinity and look up AffinityInteraction. The aura the
    # caster acts with is resolved once and used by every later step.
    aura = _caster_acting_aura(caster)
    if technique is not None:
        working_affinity, interaction = _working_affinity_cast_time(
            technique, place_affinity, caster=caster, cast_resonance=cast_resonance
        )
    else:
        # Presence-time: _working_affinity_presence_time handles missing aura gracefully.
        working_affinity, interaction = _working_affinity_presence_time(aura, place_affinity)

    # Step 3: Missing interaction row → inert.
    if interaction is None or working_affinity is None:
        return _inert()

    # Step 4: place_magnitude = sum of effective_value over place-affinity resonances.
    p_magnitude = _place_magnitude(room, place_affinity, room_resonances)

    # Step 5: caster_alignment for the primary working affinity (used in direction, Step 7).
    if aura is None:
        return _inert()

    caster_aura_value: Decimal = aura.percent_for(working_affinity)
    caster_alignment = caster_aura_value / Decimal(100)

    # Step 6 (enriched): see _enriched_raw for formula details.
    # Technique-resonance opposition weighting: all distinct gift affinities contribute.
    # Multi-resonance place weighting: all place affinities contribute, not only dominant.
    config = get_resonance_environment_config()
    all_working = _working_affinities_for_raw(
        technique, working_affinity, caster=caster, cast_resonance=cast_resonance
    )
    place_magnitudes = _all_place_affinity_magnitudes(room, room_resonances)
    raw = _enriched_raw(aura, all_working, place_magnitudes, interaction.valence, config)

    # Step 7: direction.
    direction = _compute_direction(interaction, caster_alignment, p_magnitude, config)

    # Step 8: magnitude = round(raw). 0 → inert.
    magnitude = round(raw)
    if magnitude <= 0:
        return _inert(direction)

    # Step 9: backfire_difficulty — only for OPPOSED valence.
    # Formula mirrors the (now-deleted) flow adapter: base + round(magnitude * per_magnitude).
    backfire_difficulty = 0
    if interaction.valence == ResonanceValence.OPPOSED:
        backfire_difficulty = difficulty_points(
            config.backfire_base_difficulty_level
        ) + difficulty_step_points(
            magnitude * config.backfire_difficulty_per_magnitude_tenths,
            config.backfire_base_difficulty_level,
        )

    return ResonanceEnvironmentEffect(
        valence=interaction.valence,
        kind=interaction.kind,
        direction=direction,
        magnitude=magnitude,
        source_affinity=working_affinity,
        environment_affinity=place_affinity,
        interaction=interaction,
        backfire_difficulty=backfire_difficulty,
    )


def get_resonance_environment_config() -> ResonanceEnvironmentConfig:
    """Get-or-create the resonance environment config singleton (pk=1)."""
    with transaction.atomic():
        cfg = ResonanceEnvironmentConfig.objects.cached_singleton()
    if cfg is None:
        cfg, _ = ResonanceEnvironmentConfig.objects.get_or_create(pk=1)
    return cfg


def place_kindles(affinity: Affinity) -> bool:
    """Whether an active ``PLACE_CHARGED`` kindling row covers ``affinity`` (#3771): a row
    for the whole affinity, or one naming a resonance of it."""
    return KindlingSituation.objects.filter(
        models.Q(for_affinity=affinity) | models.Q(resonance__affinity=affinity),
        situation=Situation.PLACE_CHARGED,
        is_active=True,
    ).exists()


def kindling_replaces_alignment(effect: ResonanceEnvironmentEffect) -> bool:
    """Whether place kindling does the aligned job for this effect (#3771).

    True when the caster's affinity is the place's own and a place kindling row covers it.
    Such a caster gets no aligned power line and no aligned arrival boon.
    """
    source = effect.source_affinity
    place = effect.environment_affinity
    if source is None or place is None or source.pk != place.pk:
        return False
    return place_kindles(place)


def clear_resonance_alignment(*, character_sheet: CharacterSheet) -> None:
    """Remove any resonance-alignment buff ConditionInstance from this character.

    Membership is data-derived from
    ``ResonanceAlignmentBoonTier.objects.boon_condition_templates()``
    (the cached accessor), plus any instance this module applied (``RESONANCE_ALIGNMENT_SOURCE``).
    A tier's condition is removed from a character whenever she moves, so staff give a tier a
    condition of its own. Every other ConditionInstance is untouched. Idempotent — no-op if no
    buff is present.

    Hot path, called on every character move (``at_post_move``) and on logout. The tier
    templates come from a process-cached set, and ``character.conditions`` is the cached
    ConditionHandler: once it is warm the match is a Python filter over its active list. The
    first call after the handler is cold (or after ``remove_condition`` invalidates it) reads
    the character's active conditions once. A character carrying none of ours costs that read
    and no write.
    """
    boon_templates = ResonanceAlignmentBoonTier.objects.boon_condition_templates()
    character = character_sheet.character

    # instances_for_templates: Python filter over the cached active list — zero DB queries
    # after the handler is warm. ``remove_condition`` invalidates the handler so the
    # next ``active()`` call re-queries; that is correct and intentional. A condition is also
    # ours when it was applied by this module (its source), so a tier staff added or changed
    # after the template cache loaded is still cleared when she leaves.
    to_remove = {
        instance.condition
        for instance in character.conditions.active()
        if instance.condition in boon_templates
        or instance.source_description == RESONANCE_ALIGNMENT_SOURCE
    }

    for template in to_remove:
        remove_condition(character, template)


def hold_until_she_leaves(instance: ConditionInstance) -> None:
    """Drop the round count and the clock on a condition a place lays: the place holds her.

    ``apply_condition`` always falls back to the template's own duration, so the expiry it
    set is cleared here; the next move or logout removes the condition instead.
    """
    if instance.rounds_remaining is None and instance.expires_at is None:
        return
    instance.rounds_remaining = None
    instance.expires_at = None
    instance.save(update_fields=["rounds_remaining", "expires_at"])


def refresh_resonance_alignment(*, character_sheet: CharacterSheet) -> None:
    """Apply (or refresh) the presence-tied ALIGNED resonance-environment buff.

    Integration-point B from the resonance-environment spec. Steps:

    1. Clear any existing tier condition (idempotent reconcile), then reconcile the place
       conditions, which test casts and so apply whatever the steps below decide (#3771).
    2. Gate: character must be magically active (CharacterAura exists).
    3. Gate: character must have a location with a RoomProfile.
    4. Evaluate presence-time resonance environment (technique=None).
    5. Gate: effect must be ALIGNED with magnitude > 0, and place kindling must not do its
       job (``kindling_replaces_alignment``, #3771).
    6. Band-select the highest authored tier whose min_magnitude <= magnitude (in Python,
       using the ascending-ordered cached_alignment_boon_tiers list on the interaction).
    7. Apply the tier's ConditionTemplate to the character and strip its expiry, so it lasts
       until she leaves whatever duration the template carries for other uses (it is cleared
       on the next move or logout).
    """
    # Step 1: idempotent clear, then the place conditions, ahead of every gate below.
    clear_resonance_alignment(character_sheet=character_sheet)
    # Imported here: the place service reads charge steps through this module.
    from world.magic.services.place_conditions import (  # noqa: PLC0415
        reconcile_place_conditions,
    )
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    reconcile_place_conditions(
        character_sheet, scene=get_active_scene(character_sheet.character.location)
    )

    # Step 2: magic-activity gate.
    aura = magical_profile(character_sheet)
    if aura is None:
        return

    # Step 3: location + room-profile gate.
    character = character_sheet.character
    room_obj = character.location
    if room_obj is None:
        return

    try:
        room_obj.room_profile  # noqa: B018  # access for existence check
    except RoomProfile.DoesNotExist:
        return

    # Step 4: presence-time evaluation.
    effect = evaluate_resonance_environment(caster=character, room=room_obj, technique=None)

    # Step 5: must be ALIGNED with non-zero magnitude.
    if effect.valence != ResonanceValence.ALIGNED or effect.magnitude == 0:
        return
    if kindling_replaces_alignment(effect):
        return

    # Step 6: band-select highest tier whose min_magnitude <= effect.magnitude.
    # interaction is carried on the effect (no re-query).
    interaction = effect.interaction
    if interaction is None:
        return

    tier = max(
        (t for t in interaction.cached_alignment_boon_tiers if t.min_magnitude <= effect.magnitude),
        key=lambda t: t.min_magnitude,
        default=None,
    )
    if tier is None:
        return

    # Step 7: apply; idempotent by construction (step 1 cleared all prior tier conditions).
    applied = apply_condition(
        character,
        tier.condition_template,
        source_description=RESONANCE_ALIGNMENT_SOURCE,
    )
    if applied.success and applied.instance is not None:
        hold_until_she_leaves(applied.instance)


@dataclass(frozen=True)
class ResonanceEnvironmentCastResult:
    """Result of resonance_environment_for_cast.

    valence:  ResonanceValence value, or "" when inert.
    applied:  Tuple of ConditionTemplate names applied during this call.
              Empty when inert or when no effects fired.
    """

    valence: str
    applied: tuple[str, ...]


_INERT_CAST_RESULT = ResonanceEnvironmentCastResult(valence="", applied=())


def _get_endure_hallowed_ground_check_type() -> CheckType:
    """Return the seeded 'endure_hallowed_ground' CheckType.

    Uses get() — never get_or_create — because this is authored content seeded
    with a ResultChart; fabricating a chartless row would silently break the
    resolution pipeline. If the seed is missing, CheckType.DoesNotExist propagates
    loudly (a real misconfiguration), not masked.
    """
    return CheckType.objects.get(name=ENDURE_HALLOWED_GROUND_CHECK_TYPE_NAME)


def _is_opposed_backfire(effect: ResonanceEnvironmentEffect) -> bool:
    """Return True when the effect should trigger the OPPOSED backfire pipeline.

    Suppressed when defilement fires: a CASTER_DOMINANT caster on a
    ``caster_dominance_defiles`` interaction overpowers the place and defiles it
    instead of suffering the reject/repel backfire (e.g. a strong Abyssal caster
    defiles a Celestial place rather than taking Hallowed Burn). A weak caster
    (ENVIRONMENT_DOMINANT) still backfires normally.
    """
    return (
        effect.kind != AffinityInteractionKind.CORRUPT
        and effect.valence == ResonanceValence.OPPOSED
        and effect.kind in (AffinityInteractionKind.REJECT, AffinityInteractionKind.REPEL)
        and effect.interaction is not None
        and effect.interaction.consequence_pool is not None
        and not (
            effect.direction == ResonanceDirection.CASTER_DOMINANT
            and effect.interaction.caster_dominance_defiles
        )
    )


def _resolve_effect(
    effect: ResonanceEnvironmentEffect | None,
    *,
    caster: DefaultObject,
    room: DefaultObject,
    technique: Technique | None,
) -> ResonanceEnvironmentEffect:
    """Return the supplied ``effect`` or evaluate the primitive on demand (#722).

    Hoists the "use cached effect or compute it ourselves" branch out of every
    consumer so each consumer body stays linear (avoids C901 complexity bumps
    on the consumer wrappers).
    """
    if effect is not None:
        return effect
    return evaluate_resonance_environment(caster=caster, room=room, technique=technique)


def resonance_environment_for_cast(
    *,
    caster_sheet: CharacterSheet,
    room_profile: RoomProfile,
    technique: Technique | None,
    effect: ResonanceEnvironmentEffect | None = None,
) -> ResonanceEnvironmentCastResult:
    """Apply resonance-environment backfire for OPPOSED casts.

    Called from the technique-use orchestrator after accrue_corruption_for_cast.
    Emits no events and runs no flows — this is a direct core-service call.

    When ``effect`` is passed in, the call skips its own
    ``evaluate_resonance_environment`` (the orchestrator computes it once at
    Step 10 and feeds the same value into ``defile_place_for_cast`` — saves
    ~4-5 queries per cast). ``effect=None`` keeps the standalone behaviour
    for any future caller that doesn't already have the primitive result.

    Branch behaviour
    ----------------
    - No CharacterAura         → inert (Quiescent caster; NPCs, unfinalized PCs)
    - magnitude == 0           → inert
    - pairing has a place condition → inert (the resist of the place replaces it, #3771)
    - kind == CORRUPT          → inert (deferred; direction computed but not acted on here)
    - ALIGNED                  → inert (presence-tied boon; handled by T7)
    - OPPOSED + no pool        → inert (no authored content for this pairing yet)
    - OPPOSED + pool           → perform_check at effect.backfire_difficulty, select
                                  from pool.cached_consequences, apply to caster

    Check/select/apply path
    -----------------------
    Uses perform_check → select_consequence_from_result → apply_resolution.
    select_consequence_from_result is used (not select_consequence) because
    pool.cached_consequences is list[WeightedConsequence], which is the type
    select_consequence_from_result is documented and typed to accept.
    select_consequence expects list[Consequence] and is incompatible without
    an unsafe cast. This matches the spec's net behaviour: endurance check at
    backfire_difficulty → weighted select by outcome tier → apply authored condition.
    """
    # Gate: must be magically active.
    aura = magical_profile(caster_sheet)
    if aura is None:
        return _INERT_CAST_RESULT

    # Down-convert at the primitive boundary (localized, not widened public type).
    caster = caster_sheet.character
    room = room_profile.objectdb

    effect = _resolve_effect(effect, caster=caster, room=room, technique=technique)

    if not _is_opposed_backfire(effect):
        return _INERT_CAST_RESULT
    # #3771: a pairing with a place condition tests the cast with a resist instead.
    if effect.interaction is not None and effect.interaction.place_condition_id is not None:
        return _INERT_CAST_RESULT

    # Interaction instance is carried on the primitive result — no re-query.
    # _is_opposed_backfire already confirmed interaction and pool are non-None.
    interaction = effect.interaction  # type: ignore[union-attr]
    pool = interaction.consequence_pool

    # Perform the endurance check at the config-derived difficulty.
    check_type = _get_endure_hallowed_ground_check_type()
    check_result = perform_check_with_modifiers(
        caster,
        check_type,
        effect.backfire_difficulty,
        extra_traits=activity_skill_terms(MagicActivity.ENDURING_HOSTILE_RESONANCE),
    )

    # Select from the pool using the existing check result (pool holds WeightedConsequence).
    weighted_consequences = pool.cached_consequences
    pending = select_consequence_from_result(caster, check_result, weighted_consequences)

    # Derive applied condition names BEFORE apply_resolution, from the selected consequence's
    # APPLY_CONDITION effects. This gives a deterministic source immune to prose formatting.
    # Unwrap WeightedConsequence to the underlying Consequence (mirrors apply_resolution's
    # own isinstance unwrap so both paths agree on which Consequence is in play).
    raw_consequence = pending.selected_consequence
    if isinstance(raw_consequence, WeightedConsequence):
        raw_consequence = raw_consequence.consequence

    applied_names = tuple(
        effect.condition_template.name
        for effect in raw_consequence.effects.all()
        if effect.effect_type == EffectType.APPLY_CONDITION
        and effect.condition_template_id is not None
    )

    # Apply effects to the caster.
    context = ResolutionContext(character=caster)
    apply_resolution(pending, context)

    return ResonanceEnvironmentCastResult(
        valence=effect.valence,
        applied=applied_names,
    )
