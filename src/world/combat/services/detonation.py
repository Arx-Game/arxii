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
import logging
from typing import TYPE_CHECKING

from django.core.exceptions import ObjectDoesNotExist
from django.db import transaction

from world.areas.positioning.services import position_of
from world.checks.consequence_resolution import clamp_tier_to_pool, resolve_pool_consequences
from world.checks.constants import EffectTarget, EffectType
from world.checks.text import outcome_words
from world.checks.types import ResolutionContext
from world.combat.constants import CombatAllegiance, OpponentStatus
from world.combat.models import CombatEncounter, CombatOpponent
from world.combat.types import OpponentDamageResult
from world.scenes.name_search import shown_name

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.areas.positioning.models import Position
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import Consequence, ConsequenceEffect
    from world.combat.models import CombatParticipant, CombatRoundAction
    from world.conditions.models import DamageType
    from world.magic.models import Technique
    from world.magic.services.cast_observation import CastAudience
    from world.mechanics.models import ObjectProperty
    from world.mechanics.types import AvailableAction
    from world.scenes.models import Persona
    from world.traits.models import CheckOutcome

logger = logging.getLogger(__name__)

#: Effects that change the place itself, so they apply once at the blast's spot whatever
#: their ``target`` says. Every other effect aimed at a creature (``target`` SELF or
#: TARGET) lands on each caught enemy; a LOCATION effect applies once at the spot.
_SPOT_EFFECT_TYPES = frozenset(
    {
        EffectType.CREATE_POSITION,
        EffectType.SEVER_EDGE,
        EffectType.CONNECT_EDGE,
        EffectType.LEGEND_AWARD,
    }
)

#: What a setter is told privately when the object they meant to set off is gone (#4154).
ALREADY_GONE_LINE = "{object} has already gone up."
#: What a setter is told privately when they can no longer reach the object (#4154).
OUT_OF_REACH_LINE = "{object} is out of reach."
#: The blast line a lower concealment tier reads: the event, never who caused it (#4154).
UNATTRIBUTED_LINE = "{object} goes up: {caught}."
#: The blast line when a person set it off by hand (#4154).
ATTRIBUTED_LINE = "{persona} sets off {object}: {caught}."
#: The blast line when a person set it off with a technique (#4154).
ATTRIBUTED_TECHNIQUE_LINE = "{persona} sets off {object} with {technique}: {caught}."


def _caught_phrase(n: int) -> str:
    """ "1 enemy caught" or "2 enemies caught": the count the blast lines end on."""
    return f"{n} {'enemy' if n == 1 else 'enemies'} caught"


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


def fight_available_actions(
    participant: CombatParticipant,
    location: ObjectDB,  # noqa: OBJECTDB_PARAM - a room, whatever its typeclass
) -> list[AvailableAction]:
    """The object actions *participant* can take in a fight, from where they stand (#4154).

    ``get_available_actions`` with two fight rules on top, the one availability every reader
    in a fight uses (the action list, dispatch, and the round's re-check at resolution):

    - A capability a technique grants does not set a volatile object off here: the
      technique's door is the cast (aimed at the object), so for an application on a
      volatile property (one with a ``PropertyDetonation``) the technique sources are
      dropped before the action picks the strongest source it rolls with. Every other
      challenge (a climb over a conjured barrier) keeps its technique sources.
    - The character has to reach the object (``drop_unreachable_object_actions``).
    """
    from world.mechanics.constants import CapabilitySourceType  # noqa: PLC0415
    from world.mechanics.models import Application  # noqa: PLC0415
    from world.mechanics.services import (  # noqa: PLC0415
        get_available_actions,
        get_capability_sources_for_character,
    )

    character = participant.character_sheet.character
    sources = get_capability_sources_for_character(character)
    available = get_available_actions(character, location, sources)
    volatile_application_ids = set(
        Application.objects.filter(
            pk__in={action.application_id for action in available},
            target_property__detonation__isnull=False,
        ).values_list("pk", flat=True)
    )
    if volatile_application_ids:
        # Re-pick a volatile set-off's source from the non-technique ones only.
        other_sources = [s for s in sources if s.source_type != CapabilitySourceType.TECHNIQUE]
        available = [
            action for action in available if action.application_id not in volatile_application_ids
        ] + [
            action
            for action in get_available_actions(character, location, other_sources)
            if action.application_id in volatile_application_ids
        ]
    return drop_unreachable_object_actions(participant, available)


def object_in_reach(
    participant: CombatParticipant,
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM - the target can be any object
) -> bool:
    """Whether *participant* can reach *obj* for an object action: the rule
    :func:`drop_unreachable_object_actions` applies to a list, for one object."""
    from world.mechanics.models import ObjectProperty  # noqa: PLC0415

    spot = position_of(obj)
    if spot is None:
        return not ObjectProperty.objects.filter(
            object=obj, property__detonation__isnull=False
        ).exists()
    origin = position_of(participant.character_sheet.character)
    if origin is None:
        return True
    from world.areas.positioning.services import position_reachable  # noqa: PLC0415
    from world.magic.constants import TechniqueReach  # noqa: PLC0415

    return position_reachable(origin, spot, TechniqueReach.ADJACENT)


def drop_unreachable_object_actions(
    participant: CombatParticipant, available: list[AvailableAction]
) -> list[AvailableAction]:
    """Keep only the object actions *participant* can reach from where they stand.

    In a fight every action aimed at an object that has a spot needs the character at that
    spot or one step away (``position_reachable`` with ADJACENT), whether the action is on
    a bare object, a challenge an earlier attempt minted, or an authored challenge. An
    object with no spot: a volatile one is not offered (a blast needs a spot to centre on,
    as a cast at it is refused), any other stays offered. A character with no spot is not
    held back. The spots are read in one query.
    """
    from world.areas.positioning.models import ObjectPosition  # noqa: PLC0415
    from world.areas.positioning.services import position_reachable  # noqa: PLC0415
    from world.magic.constants import TechniqueReach  # noqa: PLC0415
    from world.mechanics.models import ObjectProperty  # noqa: PLC0415

    targets = [_object_action_target(action) for action in available]
    object_ids = {obj.pk for obj in targets if obj is not None}
    if not object_ids:
        return available
    spots = {
        row.objectdb_id: row.position
        for row in ObjectPosition.objects.filter(objectdb_id__in=object_ids).select_related(
            "position"
        )
    }
    volatile_ids = set(
        ObjectProperty.objects.filter(
            object_id__in=object_ids - spots.keys(), property__detonation__isnull=False
        ).values_list("object_id", flat=True)
    )
    origin = position_of(participant.character_sheet.character)
    reachable: list[AvailableAction] = []
    for action, obj in zip(available, targets, strict=True):
        if obj is not None:
            spot = spots.get(obj.pk)
            if spot is None and obj.pk in volatile_ids:
                continue
            if (
                spot is not None
                and origin is not None
                and not position_reachable(origin, spot, TechniqueReach.ADJACENT)
            ):
                continue
        reachable.append(action)
    return reachable


@dataclass(frozen=True)
class VolatileCastTarget:
    """A volatile object a technique can be cast at: what a target picker row shows."""

    object_id: int | None
    object_name: str
    position_id: int
    position_name: str
    # The face a web client names instead, for a character it is sent no number for (#5403).
    persona_id: int | None = None


def volatile_objects_in_room(encounter: CombatEncounter) -> list[ObjectProperty]:
    """Each volatile object's ``ObjectProperty`` in the encounter's room, in one query.

    One row per object: the first volatile row by pk, the same one
    ``volatile_object_property`` (every other reader, and the detonation) uses, so an
    object carrying two volatile properties is offered as the one it goes off as.
    """
    from world.mechanics.models import ObjectProperty  # noqa: PLC0415

    rows: dict[int, ObjectProperty] = {}
    for row in (
        ObjectProperty.objects.filter(
            object__db_location_id=encounter.room_id, property__detonation__isnull=False
        )
        .select_related("object", "property__detonation__consequence_pool")
        .order_by("pk")
    ):
        rows.setdefault(row.object_id, row)
    return list(rows.values())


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
                        object_name=shown_name(row.object),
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
    from world.magic.services.technique_personalization import (  # noqa: PLC0415
        technique_display_name,
    )
    from world.mechanics.services import volatile_object_property  # noqa: PLC0415

    invalid_msg = "That technique cannot set that object off."
    technique_name = technique_display_name(participant.character_sheet.character, technique)
    invalid = DeclarationRefusedError(
        invalid_msg,
        code=ActionDispatchError.VOLATILE_TARGET_INVALID,
        user_message=f"{technique_name} cannot be used to set off {shown_name(obj)}.",
    )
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


def volatile_target_of(
    action: CombatRoundAction,
) -> ObjectDB | None:  # noqa: OBJECTDB_PARAM - the declared object can be any object
    """The object *action*'s cast is aimed at, loaded by id; None when it names none or the
    object no longer exists.

    The column is ``SET_NULL``, but a round action held in the identity map keeps the id it
    had when the object was deleted. Every reader goes through here, so a vanished object
    reads as "gone", the same as one already spent.
    """
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    if action.volatile_object_target_id is None:
        return None
    return ObjectDB.objects.filter(pk=action.volatile_object_target_id).first()


def volatile_target_name(action: CombatRoundAction) -> str | None:
    """The name of the object *action* was aimed at, even once it is gone; None if unknown.

    A deleted object is still named while the action holds it in hand (the declaration
    loaded it); otherwise there is no name, and the caller says nothing rather than
    naming it by id.
    """
    if action.volatile_object_target_id is None:
        return None
    try:
        return shown_name(action.volatile_object_target)
    except ObjectDoesNotExist:
        return None


def tell_setter(
    character: ObjectDB,  # noqa: OBJECTDB_PARAM - the setter's own body
    line: str,
    object_name: str | None,
) -> None:
    """Tell the setter privately why nothing went off, once the round commits (#4154).

    Nothing is said when the object has no name to give.
    """
    if not object_name:
        return
    text = line.format(object=object_name)
    transaction.on_commit(lambda: character.msg(text))


def _damage_effects(consequences: list[Consequence]) -> list[tuple[int, DamageType | None]]:
    """Each positive DEAL_DAMAGE effect across *consequences*, as (amount, damage_type)."""
    return [
        (effect.damage_amount, effect.damage_type)
        for consequence in consequences
        for effect in consequence.effects.filter(effect_type=EffectType.DEAL_DAMAGE)
        if effect.damage_amount and effect.damage_amount > 0
    ]


def _is_spot_effect(effect: ConsequenceEffect) -> bool:
    """Whether *effect* applies once at the blast's spot rather than to each caught enemy."""
    return effect.target == EffectTarget.LOCATION or effect.effect_type in _SPOT_EFFECT_TYPES


def _apply_logged(effect: ConsequenceEffect, context: ResolutionContext) -> None:
    """Apply one effect; a skip, or an award with no one to credit, is logged, never raised."""
    from world.mechanics.effect_handlers import apply_effect  # noqa: PLC0415
    from world.societies.exceptions import LegendAwardParticipantMissingError  # noqa: PLC0415

    try:
        applied = apply_effect(effect, context)
    except LegendAwardParticipantMissingError:
        logger.warning("Detonation skipped legend award effect %s: no one to credit.", effect.pk)
        return
    if not applied.applied:
        logger.info(
            "Detonation effect %s (%s) skipped: %s",
            effect.pk,
            effect.effect_type,
            applied.skip_reason,
        )


def _apply_to_each_caught(
    effect: ConsequenceEffect,
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM - the volatile object can be any object
    caught: list[CombatOpponent],
    *,
    setter: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the setter's own body
    participants: list[Persona] | None,
) -> None:
    """Apply one creature-aimed effect to each caught enemy.

    A SELF effect has the enemy as its actor; a TARGET effect has the object (a push goes
    away from the blast).
    """
    for opponent in caught:
        enemy = opponent.objectdb
        actor = enemy if effect.target == EffectTarget.SELF else obj
        _apply_logged(
            effect,
            ResolutionContext(
                character=actor,
                target=enemy,
                source_character=setter,
                participants=participants,
            ),
        )


def _apply_non_damage_effects(
    obj: ObjectDB,  # noqa: OBJECTDB_PARAM - the volatile object can be any object
    consequences: list[Consequence],
    caught: list[CombatOpponent],
    *,
    setter: ObjectDB | None,  # noqa: OBJECTDB_PARAM - the setter's own body
    participants: list[Persona] | None,
) -> None:
    """Apply every non-damage effect, routed by the effect's own target.

    DEAL_DAMAGE is left to :func:`_damage_each_caught`, so the normal handler never hurts a
    character at the spot. An effect aimed at a creature (``target`` SELF or TARGET: a
    condition, its removal, a push, a property on a creature) lands on each caught enemy,
    never on the object, a player character or an ally; a TARGET effect has the object as
    its actor (a push goes away from the blast), a SELF effect the enemy. An effect on the
    place (``target`` LOCATION, a cut or new path, a new spot, a legend award) applies once,
    with the object as actor, so it lands on its room and starts from its spot. The setter
    is the source and the one a legend award credits; a skipped effect is logged.
    """
    spot_context = ResolutionContext(
        character=obj, target=obj, source_character=setter, participants=participants
    )
    for consequence in consequences:
        for effect in consequence.effects.order_by("execution_order", "pk"):
            if effect.effect_type == EffectType.DEAL_DAMAGE:
                continue
            if _is_spot_effect(effect):
                _apply_logged(effect, spot_context)
                continue
            _apply_to_each_caught(effect, obj, caught, setter=setter, participants=participants)


def _damage_each_caught(  # noqa: PLR0913 - keyword-only trigger options
    caught: list[CombatOpponent],
    consequences: list[Consequence],
    *,
    pool_damage: bool,
    cast_damage: Callable[[CombatOpponent], list[OpponentDamageResult]] | None,
    source_sheet: CharacterSheet | None,
    bypass_pre_apply: bool,
) -> list[OpponentDamageResult]:
    """Damage every caught enemy: the pool's DEAL_DAMAGE effects, or the cast's own damage.

    A cast can hurt one enemy more than once (a technique with several damage profiles), so
    ``cast_damage`` returns every result it landed on that enemy. Pool damage runs each
    enemy's own pre-apply band and credits ``source_sheet``, unless ``bypass_pre_apply``
    (the guardian redirect's loop guard). An enemy an earlier hit already took out of the
    fight takes nothing more.
    """
    from world.combat.services import apply_damage_to_opponent  # noqa: PLC0415

    if not pool_damage:
        if cast_damage is None:
            return []
        return [result for opponent in caught for result in cast_damage(opponent)]
    results: list[OpponentDamageResult] = []
    for amount, damage_type in _damage_effects(consequences):
        for opponent in caught:
            opponent.refresh_from_db()
            if opponent.status != OpponentStatus.ACTIVE:
                continue
            results.append(
                apply_damage_to_opponent(
                    opponent,
                    amount,
                    bypass_pre_apply=bypass_pre_apply,
                    damage_type=damage_type,
                    source_sheet=source_sheet,
                    flat=True,
                )
            )
    return results


def _pool_for_tier(
    obj_property: ObjectProperty, outcome_tier: CheckOutcome | None
) -> list[Consequence]:
    """The pool's consequences for *outcome_tier*: the authored tier the roll lands on.

    ``None`` is untiered (the guardian redirect): every consequence in the pool. Otherwise
    the tier is clamped to the pool (``clamp_tier_to_pool``), as every graded pool is: a
    pool that authors only Success fires its Success row for a roll above it.
    """
    pool = obj_property.property.detonation.consequence_pool
    consequences = resolve_pool_consequences(pool)
    if outcome_tier is None:
        return consequences
    tier = clamp_tier_to_pool(pool, outcome_tier)
    if tier is None:
        return []
    return [c for c in consequences if c.outcome_tier_id == tier.pk]


def detonate_volatile_object(  # noqa: PLR0913 - keyword-only trigger options
    encounter: CombatEncounter,
    obj_property: ObjectProperty,
    *,
    outcome_tier: CheckOutcome | None,
    actor_label: str,
    with_technique: str | None = None,
    setter_sheet: CharacterSheet | None = None,
    from_redirect: bool = False,
    pool_damage: bool = True,
    cast_damage: Callable[[CombatOpponent], list[OpponentDamageResult]] | None = None,
    audience: CastAudience | None = None,
) -> DetonationResult:
    """Set off the object carrying *obj_property*: damage who is caught, spend it, report it.

    The detonation pool's consequences are selected for *outcome_tier*, clamped to what the
    pool authors (``None`` means untiered, as the guardian redirect does: every consequence
    in the pool). Their DEAL_DAMAGE effects never go through the normal effect handler,
    which would hurt the characters at the spot; this service applies them to each caught
    enemy through ``apply_damage_to_opponent`` instead (``pool_damage=True``), or skips them
    and takes each enemy's damage from ``cast_damage`` (``pool_damage=False``, the technique
    trigger, where the cast supplies the damage). The other effects are routed by their own
    target (:func:`_apply_non_damage_effects`). Effects, damage and spending the object
    share one transaction.

    *actor_label* is the persona who set it off; *with_technique* names the technique they
    used, when they used one, and the room line says so.

    *setter_sheet* is who set it off: the damage is credited to them, they are the effects'
    source and a legend award's participant. *from_redirect* is the guardian redirect: its
    pool damage skips each enemy's pre-apply band (the redirect's loop guard) and credits no
    one.

    The object is spent: its ``ObjectProperty`` row is deleted and any active
    ``ChallengeInstance`` aimed at it is deactivated. An object with no ``Position``
    returns an empty result and is not spent. One room line reports "n caught", then the
    staff-authored label of each fired consequence. *audience* is a cast's concealment
    audience: the attributed line reaches only those who can name the caster, and the lower
    tiers read the blast with no one named in it.
    """
    from world.combat.interaction_services import broadcast_action_outcome  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    obj = obj_property.object
    position = position_of(obj)
    if position is None:
        return DetonationResult(caught=[], damage_results=[], consequence=None)

    caught = caught_by_detonation(encounter, position)
    # The pool is read once: the same list is applied, damaged from and narrated.
    consequences = _pool_for_tier(obj_property, outcome_tier)
    setter = setter_sheet.character if setter_sheet is not None else None
    participants = [active_persona_for_sheet(setter_sheet)] if setter_sheet is not None else None

    with transaction.atomic():
        _apply_non_damage_effects(
            obj, consequences, caught, setter=setter, participants=participants
        )
        damage_results = _damage_each_caught(
            caught,
            consequences,
            pool_damage=pool_damage,
            cast_damage=cast_damage,
            source_sheet=None if from_redirect else setter_sheet,
            bypass_pre_apply=from_redirect,
        )
        _spend(obj_property)

    caught_phrase = _caught_phrase(len(caught))
    # A character who can be set off is told of by the face worn (#5403).
    object_name = shown_name(obj)
    if with_technique is None:
        narration = ATTRIBUTED_LINE.format(
            persona=actor_label, object=object_name, caught=caught_phrase
        )
    else:
        narration = ATTRIBUTED_TECHNIQUE_LINE.format(
            persona=actor_label,
            object=object_name,
            technique=with_technique,
            caught=caught_phrase,
        )
    # Posted inside the round's own transaction, like every round outcome line (#4091
    # ordering): a round that rolls back would leave this line behind, as it would theirs.
    broadcast_action_outcome(
        encounter=encounter,
        narration=narration,
        audience=audience,
        unattributed_narration=UNATTRIBUTED_LINE.format(object=object_name, caught=caught_phrase),
    )
    for consequence in consequences:
        words = outcome_words(consequence.label)
        if words:
            broadcast_action_outcome(encounter=encounter, narration=words)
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
