"""Setting off a volatile object in a fight: the one detonation every trigger shares (#4154).

A volatile object (an ``ObjectProperty`` whose property has a ``PropertyDetonation``) goes
off when the guardian redirect hurls a blow into it, when a capability attempt succeeds
against it, and when a technique is cast at it. All three call
:func:`detonate_volatile_object`, so the answer to "who is caught" and "what happens to the
object" is one answer.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import transaction

from world.areas.positioning.services import position_of
from world.checks.consequence_resolution import resolve_pool_consequences
from world.checks.constants import EffectType
from world.checks.types import ResolutionContext
from world.combat.constants import CombatAllegiance, OpponentStatus
from world.combat.models import CombatEncounter, CombatOpponent
from world.combat.types import OpponentDamageResult

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.areas.positioning.models import Position
    from world.checks.models import Consequence
    from world.combat.models import CombatParticipant
    from world.conditions.models import DamageType
    from world.magic.models import Technique
    from world.mechanics.models import ObjectProperty
    from world.mechanics.types import AvailableAction
    from world.traits.models import CheckOutcome


@dataclass(frozen=True)
class DetonationResult:
    """What a detonation did: who was caught, the damage each took, the consequence fired.

    ``consequence`` is the first consequence the pool fired, or None when it fired none
    (a tier usually authors one; the redirect's untiered detonation can fire several).
    """

    caught: list[CombatOpponent]
    damage_results: list[OpponentDamageResult]
    consequence: Consequence | None


def caught_by_detonation_at(
    encounter: CombatEncounter, positions: Iterable[Position]
) -> dict[int, list[CombatOpponent]]:
    """For each of *positions*, the opponents a detonation there would catch, in one query.

    The one "who is caught" step for every detonation (owner ruling C): only ACTIVE,
    ENEMY-allegiance opponents whose game object occupies the spot are caught. Player
    characters and ALLY-allegiance opponents at the spot never are. Every position asked
    about is a key, with an empty list when nobody is caught there.
    """
    caught: dict[int, list[CombatOpponent]] = {position.pk: [] for position in positions}
    opponents = CombatOpponent.objects.filter(
        encounter=encounter,
        status=OpponentStatus.ACTIVE,
        allegiance=CombatAllegiance.ENEMY,
        objectdb__object_position__position_id__in=caught.keys(),
    ).select_related("objectdb__object_position")
    for opponent in opponents:
        caught[opponent.objectdb.object_position.position_id].append(opponent)
    return caught


def caught_by_detonation(encounter: CombatEncounter, position: Position) -> list[CombatOpponent]:
    """Every ACTIVE, ENEMY-allegiance opponent whose objectdb occupies *position*."""
    return caught_by_detonation_at(encounter, [position])[position.pk]


def drop_unreachable_object_actions(
    participant: CombatParticipant, available: list[AvailableAction]
) -> list[AvailableAction]:
    """Keep only the object actions *participant* can reach from where they stand.

    In a fight a bare-object action (one with no authored challenge yet) and any action
    aimed at a volatile object needs the character at the object's spot or one step away
    (``position_reachable`` with ADJACENT). Actions on an authored challenge at a
    non-volatile object, and actions whose object or actor has no spot, are left alone.
    A challenge minted for a volatile object counts too, so one a nearby ally's attempt
    created cannot be set off from across the room.
    """
    from world.areas.positioning.services import position_reachable  # noqa: PLC0415
    from world.magic.constants import TechniqueReach  # noqa: PLC0415
    from world.mechanics.models import ObjectProperty  # noqa: PLC0415

    origin = position_of(participant.character_sheet.character)
    if origin is None:
        return available

    targets = [_object_action_target(action) for action in available]
    volatile_ids = set(
        ObjectProperty.objects.filter(
            object_id__in={obj.pk for obj in targets if obj is not None},
            property__detonation__isnull=False,
        ).values_list("object_id", flat=True)
    )
    reachable: list[AvailableAction] = []
    for action, obj in zip(available, targets, strict=True):
        if obj is not None and (action.challenge_instance_id is None or obj.pk in volatile_ids):
            spot = position_of(obj)
            if spot is not None and not position_reachable(origin, spot, TechniqueReach.ADJACENT):
                continue
        reachable.append(action)
    return reachable


@dataclass(frozen=True)
class VolatileCastTarget:
    """A volatile object a technique can be cast at: what a target picker row shows."""

    object_id: int
    object_name: str
    position_id: int
    position_name: str


def volatile_objects_in_room(encounter: CombatEncounter) -> list[ObjectProperty]:
    """Every volatile object's ``ObjectProperty`` in the encounter's room, in one query."""
    from world.mechanics.models import ObjectProperty  # noqa: PLC0415

    return list(
        ObjectProperty.objects.filter(
            object__db_location_id=encounter.room_id, property__detonation__isnull=False
        )
        .select_related("object", "property__detonation__consequence_pool")
        .order_by("pk")
    )


def techniques_that_set_off(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the capability walk takes the character's body
    volatile_property_ids: Iterable[int],
) -> dict[int, set[int]]:
    """For each technique *character* knows, the volatile properties it can set off.

    A technique can set off a property when one of the capability sources the technique
    itself grants reaches an ``Application`` on that property, by the same test every
    capability use shares (``source_matches_application``). A capability the character gets
    from a trait, a condition or anywhere else is not the technique's: it sets the object
    off by its own door, not by a cast.
    """
    from world.mechanics.constants import CapabilitySourceType  # noqa: PLC0415
    from world.mechanics.models import Application  # noqa: PLC0415
    from world.mechanics.services import (  # noqa: PLC0415
        get_capability_sources_for_character,
        source_matches_application,
    )

    property_ids = set(volatile_property_ids)
    if not property_ids:
        return {}
    sources = [
        source
        for source in get_capability_sources_for_character(character)
        if source.source_type == CapabilitySourceType.TECHNIQUE
    ]
    if not sources:
        return {}
    applications = list(Application.objects.filter(target_property_id__in=property_ids))
    settable: dict[int, set[int]] = {}
    for source in sources:
        for application in applications:
            if source_matches_application(source, application):
                settable.setdefault(source.source_id, set()).add(application.target_property_id)
    return settable


def _spot_in_reach(
    participant: CombatParticipant,
    technique: Technique,
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM
) -> Position | None:
    """The object's spot when the technique reaches it from where the caster stands, else None.

    An object with no spot has nothing for a blast to be centred on, so it is never in
    reach. A caster with no spot is not held back (the same leniency every cast has).
    """
    from world.combat.reach import technique_can_reach  # noqa: PLC0415

    spot = position_of(obj)
    if spot is None:
        return None
    if not technique_can_reach(participant.character_sheet.character, technique, obj):
        return None
    return spot


def volatile_cast_targets(
    participant: CombatParticipant, techniques: Iterable[Technique]
) -> dict[int, list[VolatileCastTarget]]:
    """The volatile objects each technique can be cast at, from where *participant* stands.

    One entry per technique that has at least one: the object is in the fight's room, the
    technique grants a capability with an ``Application`` on its volatile property, and the
    technique's reach covers the object's spot. The combat screen lists these as "Set off"
    rows under the technique.
    """
    volatile = volatile_objects_in_room(participant.encounter)
    if not volatile:
        return {}
    settable = techniques_that_set_off(
        participant.character_sheet.character, {row.property_id for row in volatile}
    )
    options: dict[int, list[VolatileCastTarget]] = {}
    for technique in techniques:
        property_ids = settable.get(technique.pk)
        if not property_ids:
            continue
        for row in volatile:
            if row.property_id not in property_ids:
                continue
            spot = _spot_in_reach(participant, technique, row.object)
            if spot is not None:
                options.setdefault(technique.pk, []).append(
                    VolatileCastTarget(
                        object_id=row.object_id,
                        object_name=row.object.db_key,
                        position_id=spot.pk,
                        position_name=spot.name,
                    )
                )
    return options


def refuse_unsettable_volatile_target(
    participant: CombatParticipant,
    technique: Technique,
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM - the declared object can be any object
) -> None:
    """Refuse a cast aimed at *obj* unless *technique* can set it off from where she stands.

    One answer for "can this cast be aimed at that object": it is in the fight's room, it is
    volatile, the technique grants a capability with an ``Application`` on its volatile
    property, and the technique's reach covers its spot. The first three refuse with
    ``VOLATILE_TARGET_INVALID`` (one player-safe line, whichever failed), the last with
    ``TARGET_OUT_OF_REACH``.
    """
    from actions.errors import ActionDispatchError  # noqa: PLC0415
    from world.combat.services.declarations.declaration_validation import (  # noqa: PLC0415
        DeclarationRefusedError,
    )
    from world.mechanics.services import volatile_object_property  # noqa: PLC0415

    invalid_msg = "That technique cannot set that object off."
    invalid = DeclarationRefusedError(invalid_msg, code=ActionDispatchError.VOLATILE_TARGET_INVALID)
    if obj.db_location_id != participant.encounter.room_id:
        raise invalid
    obj_property = volatile_object_property(obj)
    if obj_property is None or position_of(obj) is None:
        raise invalid
    settable = techniques_that_set_off(
        participant.character_sheet.character, [obj_property.property_id]
    )
    if obj_property.property_id not in settable.get(technique.pk, set()):
        raise invalid
    if _spot_in_reach(participant, technique, obj) is None:
        out_of_reach_msg = "That object is out of reach for this technique."
        raise DeclarationRefusedError(
            out_of_reach_msg, code=ActionDispatchError.TARGET_OUT_OF_REACH
        )


def _object_action_target(action: AvailableAction) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM
    """The object an availability entry is aimed at: a bare target, or its challenge's."""
    if action.target_object is not None:
        return action.target_object
    instance = action.resolved_challenge_instance
    return instance.target_object if instance is not None else None


def _damage_effects(consequences: list[Consequence]) -> list[tuple[int, DamageType | None]]:
    """Each positive DEAL_DAMAGE effect across *consequences*, as (amount, damage_type)."""
    return [
        (effect.damage_amount, effect.damage_type)
        for consequence in consequences
        for effect in consequence.effects.filter(effect_type=EffectType.DEAL_DAMAGE)
        if effect.damage_amount and effect.damage_amount > 0
    ]


def _apply_non_damage_effects(
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM - the volatile object can be any object
    consequences: list[Consequence],
    caught: list[CombatOpponent],
) -> None:
    """Apply every non-damage effect: conditions to each caught enemy, the rest at the spot.

    DEAL_DAMAGE is left to :func:`_damage_each_caught`, so the normal handler never hurts a
    character at the spot. An APPLY_CONDITION effect lands on each caught enemy's objectdb
    (never the object, a player character or an ally). Every other effect applies once with
    the object as actor and target, so a LOCATION effect lands on its room and a
    position-anchored one (SEVER_EDGE) starts from its spot.
    """
    from world.mechanics.effect_handlers import apply_effect  # noqa: PLC0415

    spot_context = ResolutionContext(character=obj, target=obj)
    for consequence in consequences:
        for effect in consequence.effects.order_by("execution_order", "pk"):
            if effect.effect_type == EffectType.DEAL_DAMAGE:
                continue
            if effect.effect_type != EffectType.APPLY_CONDITION:
                apply_effect(effect, spot_context)
                continue
            for opponent in caught:
                enemy = opponent.objectdb
                apply_effect(effect, ResolutionContext(character=enemy, target=enemy))


def _damage_each_caught(
    caught: list[CombatOpponent],
    consequences: list[Consequence],
    *,
    pool_damage: bool,
    cast_damage: Callable[[CombatOpponent], list[OpponentDamageResult]] | None,
) -> list[OpponentDamageResult]:
    """Damage every caught enemy: the pool's DEAL_DAMAGE effects, or the cast's own damage.

    A cast can hurt one enemy more than once (a technique with several damage profiles), so
    ``cast_damage`` returns every result it landed on that enemy.
    """
    from world.combat.services import apply_damage_to_opponent  # noqa: PLC0415

    if pool_damage:
        return [
            apply_damage_to_opponent(
                opponent, amount, bypass_pre_apply=True, damage_type=damage_type
            )
            for amount, damage_type in _damage_effects(consequences)
            for opponent in caught
        ]
    if cast_damage is None:
        return []
    return [result for opponent in caught for result in cast_damage(opponent)]


def detonate_volatile_object(  # noqa: PLR0913 - keyword-only trigger options
    encounter: CombatEncounter,
    obj_property: ObjectProperty,
    *,
    outcome_tier: CheckOutcome | None,
    actor_label: str,
    pool_damage: bool = True,
    cast_damage: Callable[[CombatOpponent], list[OpponentDamageResult]] | None = None,
) -> DetonationResult:
    """Set off the object carrying *obj_property*: damage who is caught, spend it, report it.

    The detonation pool's consequences are selected for *outcome_tier* (``None`` means
    untiered, as the guardian redirect does: every consequence in the pool). Their
    DEAL_DAMAGE effects never go through the normal effect handler, which would hurt the
    characters at the spot; this service applies them to each caught enemy through
    ``apply_damage_to_opponent`` instead (``pool_damage=True``), or skips them and takes
    each enemy's damage from ``cast_damage`` (``pool_damage=False``, the technique
    trigger, where the cast supplies the damage). A condition effect applies to each caught
    enemy; the other effects (cut a path, add a property to the spot) apply once, against
    the object's own spot. Effects, damage and spending the object share one transaction.

    The object is spent: its ``ObjectProperty`` row is deleted and any active
    ``ChallengeInstance`` aimed at it is deactivated. An object with no ``Position``
    returns an empty result and is not spent. One room line reports "n caught", then the
    staff-authored label of each fired consequence.
    """
    from world.combat.interaction_services import broadcast_action_outcome  # noqa: PLC0415

    obj = obj_property.object
    position = position_of(obj)
    if position is None:
        return DetonationResult(caught=[], damage_results=[], consequence=None)

    caught = caught_by_detonation(encounter, position)
    # The pool is read once: the same list is applied, damaged from and narrated.
    consequences = resolve_pool_consequences(obj_property.property.detonation.consequence_pool)
    if outcome_tier is not None:
        consequences = [c for c in consequences if c.outcome_tier_id == outcome_tier.pk]

    with transaction.atomic():
        _apply_non_damage_effects(obj, consequences, caught)
        damage_results = _damage_each_caught(
            caught, consequences, pool_damage=pool_damage, cast_damage=cast_damage
        )
        _spend(obj_property)

    broadcast_action_outcome(
        encounter=encounter,
        narration=f"{actor_label} sets off {obj.db_key}: {len(caught)} caught.",
    )
    for consequence in consequences:
        if consequence.label:
            broadcast_action_outcome(encounter=encounter, narration=consequence.label)
    return DetonationResult(
        caught=caught,
        damage_results=damage_results,
        consequence=consequences[0] if consequences else None,
    )


def _spend(obj_property: ObjectProperty) -> None:
    """Delete the object's volatile property and deactivate challenges aimed at it."""
    from world.mechanics.models import ChallengeInstance  # noqa: PLC0415

    for instance in ChallengeInstance.objects.filter(
        target_object=obj_property.object, is_active=True
    ):
        instance.is_active = False
        instance.save(update_fields=["is_active"])
    obj_property.delete()
