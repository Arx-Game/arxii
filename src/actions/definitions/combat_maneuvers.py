"""Combat maneuver actions on the shared dispatch seam (#1453, #1452).

Each verb a player can take in a fight that is not a technique cast or a clash
commit — flee, cover, interpose, succor, ready, join/leave the encounter, and the
combo upgrade/revert — is a real ``Action`` here. Telnet (``CmdCombat``) and the web
``CombatEncounterViewSet`` both reach them through ``dispatch_player_action``;
each ``execute()`` resolves the actor's combat state and calls the existing
service. No new game logic lives here.

``MarkAction`` (#4603) is the free-act exception: it declares no round action.

``yield`` is intentionally absent: ``YieldAction`` (``definitions/duels.py``)
already exists and is reused by the ``combat yield`` subverb.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from django.core.exceptions import ObjectDoesNotExist

from actions.base import Action
from actions.constants import ActionCategory
from actions.definitions.fight_shapes import ActiveAlly, ActiveOpponent, StrikeableThing
from actions.definitions.magic_shapes import AnyResonance
from actions.definitions.maneuver_inputs import (
    AnyFighter,
    RedirectDestination,
    StrikeWeapon,
    combo_named,
    destination_wire,
    fighter_wire,
    item_wire,
    soulfray_wire,
    weapon_wire,
)
from actions.inputs.kinds import Flag, IdUnder, InputKind, Record, Target, Text, Tool
from actions.inputs.shapes import Carried, KnownTechnique
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionContext, ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.combat.models import (
        CombatEncounter,
        CombatOpponent,
        CombatParticipant,
        CombatRoundAction,
    )
    from world.combat.types import DigDeepResult
    from world.magic.models import Resonance, Technique

# Repeated ActionResult failure messages, extracted to satisfy S1192.
NOT_IN_ACTIVE_ROUND_MESSAGE = "You are not in an active combat round."
NO_ACTION_DECLARED_MESSAGE = "You have not declared an action yet."
_NO_SUCH_OPPONENT_MSG = "No such opponent in this encounter."
_NO_SUCH_ALLY_MSG = "No such ally in this encounter."
_TAUNT_ONE_TARGET_MSG = "Name one target to taunt: an opponent or an ally."
JOINED_FIGHT_MESSAGE = "You join the fight."
RALLY_DECLARED_MESSAGE = "You rally your ally."


def _sheet(actor: ObjectDB) -> CharacterSheet | None:
    """Return *actor*'s CharacterSheet, or None if absent."""
    try:
        return actor.sheet_data
    except (AttributeError, ObjectDoesNotExist):
        return None


def _active_combat_participant(
    actor: ObjectDB,
    statuses: set[str],
) -> CombatParticipant | None:
    """Return *actor*'s ACTIVE participant whose encounter is in *statuses*, newest first."""
    from world.combat.constants import ParticipantStatus  # noqa: PLC0415
    from world.combat.models import CombatParticipant  # noqa: PLC0415

    sheet = _sheet(actor)
    if sheet is None:
        return None
    return (
        CombatParticipant.objects.filter(
            character_sheet=sheet,
            status=ParticipantStatus.ACTIVE,
            encounter__status__in=statuses,
        )
        .select_related("encounter")
        .order_by("-encounter__created_at")
        .first()
    )


def not_in_round_message(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> str:
    """A declaring gate's refusal: what the actor's fight is doing, else that they are in none.

    For a fighter whose round is resolving or between rounds the fight says so (#5848).
    """
    from world.combat.services.declarations.declaration_validation import (  # noqa: PLC0415
        fight_moment_sentence,
    )
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    fighting = _active_combat_participant(
        actor, {RoundStatus.RESOLVING, RoundStatus.BETWEEN_ROUNDS}
    )
    if fighting is None:
        return NOT_IN_ACTIVE_ROUND_MESSAGE
    return fight_moment_sentence(fighting.encounter.status)


def _resolve_ally(
    participant: CombatParticipant,
    ally_participant_id: int | None,
) -> CombatParticipant | None:
    """Resolve an ally pk to a CombatParticipant scoped to *participant*'s encounter."""
    if ally_participant_id is None:
        return None
    from world.combat.models import CombatParticipant  # noqa: PLC0415

    return CombatParticipant.objects.filter(
        pk=ally_participant_id,
        encounter=participant.encounter,
    ).first()


def _resolve_technique(technique_id: int | None) -> Technique | None:
    """Resolve a technique pk to a Technique instance, or None when not supplied."""
    if technique_id is None:
        return None
    from world.magic.models import Technique  # noqa: PLC0415

    return Technique.objects.filter(pk=technique_id).first()


def _resolve_opponent(
    participant: CombatParticipant,
    opponent_id: int | None,
) -> CombatOpponent | None:
    """Resolve an opponent pk to a CombatOpponent scoped to *participant*'s encounter."""
    if opponent_id is None:
        return None
    from world.combat.models import CombatOpponent  # noqa: PLC0415

    return CombatOpponent.objects.filter(
        pk=opponent_id,
        encounter=participant.encounter,
    ).first()


def _resolve_object(object_id: int | None) -> ObjectDB | None:
    """Resolve an ObjectDB pk (#2210 redirect_object_target_id) to an instance.

    The REST dispatch path passes raw ids straight to ``execute()`` — this is the id
    resolver both the telnet command and web dispatch converge on.
    """
    if object_id is None:
        return None
    from evennia.objects.models import ObjectDB  # noqa: PLC0415

    return ObjectDB.objects.filter(pk=object_id).first()


def _resolve_redirect_targets(
    participant: CombatParticipant,
    redirect_opponent_target_id: int | None,
    redirect_object_target_id: int | None,
) -> tuple[CombatOpponent | None, ObjectDB | None, str | None]:
    """Resolve interpose's two redirect-destination kwargs (#2210).

    Returns ``(opponent, obj, error_message)`` — a non-``None`` error means the
    supplied id didn't resolve; the caller returns a failure ``ActionResult``
    with it. Extracted from ``InterposeAction.execute()`` to keep its branch
    count in check.
    """
    redirect_opponent = _resolve_opponent(participant, redirect_opponent_target_id)
    if redirect_opponent_target_id is not None and redirect_opponent is None:
        return None, None, _NO_SUCH_OPPONENT_MSG
    redirect_object = _resolve_object(redirect_object_target_id)
    if redirect_object_target_id is not None and redirect_object is None:
        return None, None, "No such object."
    return redirect_opponent, redirect_object, None


def _current_round_action(participant: CombatParticipant) -> CombatRoundAction | None:
    """Return *participant*'s CombatRoundAction for its encounter's current round, or None."""
    from world.combat.models import CombatRoundAction  # noqa: PLC0415

    return CombatRoundAction.objects.filter(
        participant=participant,
        round_number=participant.encounter.round_number,
    ).first()


@dataclass
class FleeAction(Action):
    """Declare a desperate flee — passives-only, auto-ready (wraps ``declare_flee``)."""

    key: str = "combat_flee"
    name: str = "Flee"
    icon: str = "running"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_flee  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        try:
            declare_flee(participant)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You declare a desperate flee.")


@dataclass
class CoverAction(Action):
    """Cover an ally — passives-only, auto-ready (wraps ``declare_cover``)."""

    key: str = "combat_cover"
    name: str = "Cover"
    icon: str = "shield"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "ally": Target(
            ActiveAlly(), kwarg_for_web="ally_participant_id", wire=IdUnder("ally_participant_id")
        )
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        ally_participant_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_cover  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        if ally_participant_id is None:
            return ActionResult(success=False, message="Cover requires an ally to protect.")
        ally = _resolve_ally(participant, ally_participant_id)
        if ally is None:
            return ActionResult(success=False, message=_NO_SUCH_ALLY_MSG)
        try:
            declare_cover(participant, ally)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You move to cover your ally.")


@dataclass
class InterposeAction(Action):
    """Interpose to guard an ally (or any ally) — passives-only (wraps ``declare_interpose``)."""

    key: str = "combat_interpose"
    name: str = "Interpose"
    icon: str = "shield-half"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "ally": Target(
            ActiveAlly(),
            optional=True,
            kwarg_for_web="ally_participant_id",
            wire=IdUnder("ally_participant_id"),
        ),
        "technique": Tool(
            KnownTechnique(),
            optional=True,
            kwarg_for_web="technique_id",
            wire=IdUnder("technique_id"),
        ),
        "destination": Target(RedirectDestination(), optional=True, wire=destination_wire),
        "soulfray": Flag(wire=soulfray_wire),
    }

    def execute(  # noqa: PLR0913
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        ally_participant_id: int | None = None,
        technique_id: int | None = None,
        redirect_opponent_target_id: int | None = None,
        redirect_object_target_id: int | None = None,
        confirm_soulfray_risk: bool = False,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_interpose  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        ally = _resolve_ally(participant, ally_participant_id)
        if ally_participant_id is not None and ally is None:
            return ActionResult(success=False, message=_NO_SUCH_ALLY_MSG)
        technique = _resolve_technique(technique_id)
        if technique_id is not None and technique is None:
            return ActionResult(success=False, message="No such technique.")
        redirect_opponent, redirect_object, redirect_error = _resolve_redirect_targets(
            participant, redirect_opponent_target_id, redirect_object_target_id
        )
        if redirect_error is not None:
            return ActionResult(success=False, message=redirect_error)
        try:
            declare_interpose(
                participant,
                ally,
                technique=technique,
                redirect_opponent_target=redirect_opponent,
                redirect_object_target=redirect_object,
                confirm_soulfray_risk=confirm_soulfray_risk,
            )
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You stand ready to interpose.")


@dataclass
class ChargeAction(Action):
    """Declare a mounted charge — close distance to an opponent, then attack (#1843).

    Requires a technique the way a normal attack declaration would (wraps
    ``declare_charge``, which forwards it to the normal weapon-attack
    pipeline with CHARGE bonuses folded in at resolution).
    """

    key: str = "combat_charge"
    name: str = "Charge"
    icon: str = "horse"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "opponent": Target(
            ActiveOpponent(), kwarg_for_web="opponent_id", wire=IdUnder("opponent_id")
        ),
        "technique": Tool(
            KnownTechnique(), kwarg_for_web="technique_id", wire=IdUnder("technique_id")
        ),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        opponent_id: int | None = None,
        technique_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_charge  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        opponent = _resolve_opponent(participant, opponent_id)
        if opponent is None:
            return ActionResult(success=False, message=_NO_SUCH_OPPONENT_MSG)
        technique = _resolve_technique(technique_id)
        if technique is None:
            return ActionResult(success=False, message="Charge with which technique?")
        try:
            declare_charge(participant, technique, opponent)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You spur your mount into a charge!")


# What a telnet player may type for a bare-handed Strike (#4858).
_BARE_HANDS_WORDS = frozenset({"hands", "bare hands", "fists", "fist", "bare"})


def _resolve_strike_item(actor: ObjectDB, weapon_id: int | None, weapon_name: str | None) -> Any:
    """The equipped item a Strike names: by id (web) or by name (telnet); None for bare
    hands. Returns ``False`` when a weapon was named and none of the actor's equipped
    weapons matches it."""
    from world.combat.services import strike_weapon_options  # noqa: PLC0415

    if weapon_id is None and not weapon_name:
        return None
    items = [w.item_instance for w in strike_weapon_options(actor) if w.item_instance is not None]
    if weapon_id is not None:
        return next((item for item in items if item.pk == int(weapon_id)), False)
    wanted = (weapon_name or "").strip().lower()
    if wanted in _BARE_HANDS_WORDS:
        return None
    exact = next((item for item in items if item.display_name.lower() == wanted), None)
    if exact is not None:
        return exact
    return next((item for item in items if item.display_name.lower().startswith(wanted)), False)


def _strike_ready_line(
    actor: ObjectDB,
    opponent_name: str,
    item: Any,
    thrown: bool,
    technique: Technique | None,
) -> str:
    """ "You ready a throw at Bandit with your dagger, enchanted with Wreathe the blade."."""
    weapon = item.display_name if item is not None else "bare hands"
    line = f"You ready a {'throw' if thrown else 'strike'} at {opponent_name} with your {weapon}"
    if technique is not None:
        from world.magic.services.technique_personalization import (  # noqa: PLC0415
            technique_display_name,
        )

        line = f"{line}, enchanted with {technique_display_name(actor, technique)}"
    return f"{line}."


@dataclass
class StrikeAction(Action):
    """Declare a basic Strike at an opponent (#4858).

    ``opponent_id`` names the target; ``weapon_id`` (web) or ``weapon_name`` (telnet)
    names one of the actor's equipped weapons, and neither means bare hands. ``thrown``
    throws a weapon that can be thrown (#5026). ``technique_id`` casts a weapon technique
    into the Strike (#5026), paid when it resolves; ``confirm_soulfray_risk`` is the
    soulfray accept box. Wraps ``declare_strike``; the Strike is the round's one action.
    """

    key: str = "combat_strike"
    name: str = "Strike"
    icon: str = "sword"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "opponent": Target(
            ActiveOpponent(), kwarg_for_web="opponent_id", wire=IdUnder("opponent_id")
        ),
        "weapon": Tool(StrikeWeapon(), optional=True, kwarg_for_web="weapon_id", wire=weapon_wire),
        "technique": Tool(
            KnownTechnique(),
            optional=True,
            kwarg_for_web="technique_id",
            wire=IdUnder("technique_id"),
        ),
        "thrown": Flag(),
        "soulfray": Flag(wire=soulfray_wire),
    }

    def execute(  # noqa: PLR0913 - the Strike's picks arrive as kwargs
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        opponent_id: int | None = None,
        weapon_id: int | None = None,
        weapon_name: str | None = None,
        thrown: bool = False,
        technique_id: int | None = None,
        confirm_soulfray_risk: bool = False,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.kwarg_parsing import truthy_kwarg  # noqa: PLC0415
        from world.combat.services import declare_strike  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        opponent = _resolve_opponent(participant, opponent_id)
        if opponent is None:
            return ActionResult(success=False, message=_NO_SUCH_OPPONENT_MSG)
        item = _resolve_strike_item(actor, weapon_id, weapon_name)
        if item is False:
            return ActionResult(success=False, message="You have no such weapon equipped.")
        technique = _resolve_technique(technique_id)
        if technique_id is not None and technique is None:
            return ActionResult(success=False, message="You know no such technique.")
        throw = truthy_kwarg(thrown)
        try:
            declare_strike(
                participant,
                opponent,
                item,
                thrown=throw,
                technique=technique,
                confirm_soulfray_risk=truthy_kwarg(confirm_soulfray_risk),
            )
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(
            success=True, message=_strike_ready_line(actor, opponent.name, item, throw, technique)
        )


@dataclass
class StrikeThingAction(Action):
    """Declare a Strike at a thing that can take damage (#5350): a conjured wall, a door.

    ``thing_id`` names it; ``weapon_id`` (web) or ``weapon_name`` (telnet) names one of the
    actor's equipped weapons, and neither means bare hands. A thing makes no defense roll, so
    the round resolves the blow's damage into the thing's pool; the strike that empties it
    breaks it. Wraps ``declare_strike_thing``; the Strike is the round's one action.
    """

    key: str = "combat_strike_thing"
    name: str = "Strike a thing"
    icon: str = "hammer"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "thing": Target(StrikeableThing(), kwarg_for_web="thing_id", wire=IdUnder("thing_id")),
        "weapon": Tool(StrikeWeapon(), optional=True, kwarg_for_web="weapon_id", wire=weapon_wire),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        thing_id: int | None = None,
        weapon_id: int | None = None,
        weapon_name: str | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_strike_thing  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        thing = _resolve_object(id_kwarg(thing_id))
        if thing is None:
            return ActionResult(success=False, message="There is nothing like that to strike.")
        item = _resolve_strike_item(actor, weapon_id, weapon_name)
        if item is False:
            return ActionResult(success=False, message="You have no such weapon equipped.")
        try:
            declare_strike_thing(participant, thing, item)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        weapon = item.display_name if item is not None else "bare hands"
        return ActionResult(
            success=True, message=f"You ready a strike at {thing.key} with your {weapon}."
        )


@dataclass
class AwaitOpeningAction(Action):
    """Declare a waiting strike: hold a melee technique for an enemy's approach (#4608).

    Wraps ``declare_await_opening``. The strike is this round's one action and fires at
    most once, when an enemy ends a hop in reach or attacks the waiter.
    """

    key: str = "combat_await_opening"
    name: str = "Wait for an opening"
    icon: str = "hourglass"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "technique": Tool(
            KnownTechnique(), kwarg_for_web="technique_id", wire=IdUnder("technique_id")
        ),
        "soulfray": Flag(wire=soulfray_wire),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        technique_id: int | None = None,
        confirm_soulfray_risk: bool = False,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.kwarg_parsing import truthy_kwarg  # noqa: PLC0415
        from world.combat.services import declare_await_opening  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        technique = _resolve_technique(technique_id)
        if technique is None:
            return ActionResult(success=False, message="Wait with which technique?")
        try:
            declare_await_opening(
                participant, technique, confirm_soulfray_risk=truthy_kwarg(confirm_soulfray_risk)
            )
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        from world.magic.services.technique_personalization import (  # noqa: PLC0415
            technique_display_name,
        )

        shown = technique_display_name(actor, technique)
        return ActionResult(success=True, message=f"You wait for an opening, ready with {shown}.")


@dataclass
class JoustAction(Action):
    """Declare a joust — a mounted, lance-armed opposed pass (#1843).

    Only declarable in a 2-participant DUEL where both duelists are Mounted
    and wielding a LANCE (wraps ``declare_joust``, validated there).
    """

    key: str = "combat_joust"
    name: str = "Joust"
    icon: str = "horse"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "technique": Tool(
            KnownTechnique(), kwarg_for_web="technique_id", wire=IdUnder("technique_id")
        )
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        technique_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_joust  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        technique = _resolve_technique(technique_id)
        if technique is None:
            return ActionResult(success=False, message="Joust with which technique?")
        try:
            declare_joust(participant, technique)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You level your lance for the joust!")


@dataclass
class SuccorAction(Action):
    """Shelter a specific ally from environmental hazards (wraps ``declare_succor``)."""

    key: str = "combat_succor"
    name: str = "Succor"
    icon: str = "umbrella"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "ally": Target(
            ActiveAlly(), kwarg_for_web="ally_participant_id", wire=IdUnder("ally_participant_id")
        )
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        ally_participant_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_succor  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        if ally_participant_id is None:
            return ActionResult(success=False, message="Succor requires an ally to shelter.")
        ally = _resolve_ally(participant, ally_participant_id)
        if ally is None:
            return ActionResult(success=False, message=_NO_SUCH_ALLY_MSG)
        try:
            declare_succor(participant, ally)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You move to shelter your ally.")


def _resolve_held_item_instance(
    actor: ObjectDB,
    item_name: str | None,
    item_instance_id: int | None,
) -> Any:
    """Resolve the item to use — by explicit id (web) or held-item name (telnet, #2120).

    ``item_instance_id`` (web) is looked up directly; ``item_name`` (telnet) is
    resolved by searching only the actor's own held items -- mirrors ``CmdUse``'s
    held-item input (``evennia_overrides/items.py``), but scoped to
    ``location=actor`` rather than the room+inventory default, since a used item
    must be held. Returns ``None`` when nothing resolves; actual possession is
    re-validated by ``declare_use_item``.
    """
    from actions.definitions.item_helpers import resolve_item_instance  # noqa: PLC0415
    from world.items.models import ItemInstance  # noqa: PLC0415

    if item_instance_id is not None:
        return ItemInstance.objects.filter(pk=item_instance_id).first()
    if not item_name:
        return None
    found = actor.search(item_name, location=actor, quiet=True)
    if isinstance(found, list):
        found = found[0] if found else None
    if found is None:
        return None
    return resolve_item_instance(found)


@dataclass
class UseItemManeuverAction(Action):
    """Declare using a held on-use item as this round's action (wraps ``declare_use_item``, #2120).

    A primary maneuver -- mutually exclusive with a declared focused technique,
    unlike the passives-only FLEE/COVER/INTERPOSE/SUCCOR maneuvers above. The item
    is resolved either by ``item_instance_id`` (web) or by ``item_name`` (telnet,
    searched among the actor's own held items). The optional target may be an
    ally (``ally_participant_id``) or an opponent (``opponent_id``); at most one
    should be supplied.
    """

    key: str = "combat_use"
    name: str = "Use Item"
    icon: str = "flask-conical"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "item": Tool(Carried(), optional=True, wire=item_wire),
        "who": Target(AnyFighter(), optional=True, wire=fighter_wire),
    }

    def execute(  # noqa: PLR0913
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        item_name: str | None = None,
        item_instance_id: int | None = None,
        ally_participant_id: int | None = None,
        opponent_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_use_item  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))

        item_instance = _resolve_held_item_instance(actor, item_name, item_instance_id)
        if item_instance is None:
            return ActionResult(success=False, message="Use what?")

        target: object | None = None
        if ally_participant_id is not None:
            target = _resolve_ally(participant, ally_participant_id)
            if target is None:
                return ActionResult(success=False, message=_NO_SUCH_ALLY_MSG)
        elif opponent_id is not None:
            target = _resolve_opponent(participant, opponent_id)
            if target is None:
                return ActionResult(success=False, message=_NO_SUCH_OPPONENT_MSG)

        try:
            declare_use_item(participant, item_instance, target=target)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message=f"You use {item_instance}.")


@dataclass
class ReadyAction(Action):
    """Toggle your declared action's ready flag (wraps ``toggle_action_ready``)."""

    key: str = "combat_ready"
    name: str = "Ready"
    icon: str = "check"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import toggle_action_ready  # noqa: PLC0415
        from world.combat.services.declarations.round_action import (  # noqa: PLC0415
            has_joined_a_clash,
            object_action_participant_ids,
        )
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        action = _current_round_action(participant)
        round_number = participant.encounter.round_number
        if action is None and has_joined_a_clash(participant, round_number):
            # A clash has no ready flag; an empty round row holds it (#5753).
            action = participant.round_actions.create(round_number=round_number)
        # A declared object action (a set-off) is the round's action and counts as ready
        # (#4154); a rider row beside it (a Rally) is marked ready with it.
        declared_object_action = participant.pk in object_action_participant_ids(
            participant.encounter, round_number
        )
        if action is None and not declared_object_action:
            return ActionResult(success=False, message=NO_ACTION_DECLARED_MESSAGE)
        if declared_object_action:
            if action is not None and not action.is_ready:
                toggle_action_ready(action)
        else:
            toggle_action_ready(action)
            if not action.is_ready:
                return ActionResult(success=True, message="You are no longer ready.")
        # The dispatcher asks whether this was the last fighter the round waited for (#5753).
        return ActionResult(success=True, message="You are ready.")


@dataclass
class UpgradeComboAction(Action):
    """Chain your declared action into a combo (#1452, wraps ``upgrade_action_to_combo``)."""

    key: str = "combat_combo"
    name: str = "Combo"
    icon: str = "layers"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "combo": Record(combo_named(), kwarg_for_web="combo_id", wire=IdUnder("combo_id"))
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        combo_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.models import ComboDefinition  # noqa: PLC0415
        from world.combat.services import upgrade_action_to_combo  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        action = _current_round_action(participant)
        if action is None:
            return ActionResult(success=False, message=NO_ACTION_DECLARED_MESSAGE)
        combo = ComboDefinition.objects.filter(pk=combo_id).first() if combo_id else None
        if combo is None:
            return ActionResult(success=False, message="No such combo.")
        try:
            upgrade_action_to_combo(action, combo)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        # Changing the declared action un-readies it (mirrors the former inline view logic).
        action.is_ready = False
        action.save(update_fields=["is_ready"])
        return ActionResult(success=True, message=f"You chain into {combo.name}.")


@dataclass
class RevertComboAction(Action):
    """Revert a combo upgrade on your declared action (wraps ``revert_combo_upgrade``)."""

    key: str = "combat_revert"
    name: str = "Revert Combo"
    icon: str = "undo"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import revert_combo_upgrade  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        action = _current_round_action(participant)
        if action is None:
            return ActionResult(success=False, message=NO_ACTION_DECLARED_MESSAGE)
        try:
            revert_combo_upgrade(action)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        action.is_ready = False
        action.save(update_fields=["is_ready"])
        return ActionResult(success=True, message="You revert the combo.")


def _active_encounter_in_room(actor: ObjectDB) -> CombatEncounter | None:
    """Return the newest joinable encounter in *actor*'s room, or None (telnet join path)."""
    from world.combat.models import CombatEncounter  # noqa: PLC0415
    from world.scenes.constants import RoundStatus  # noqa: PLC0415

    room = actor.location
    if room is None:
        return None
    return (
        CombatEncounter.objects.filter(
            room=room,
            status__in={RoundStatus.DECLARING, RoundStatus.BETWEEN_ROUNDS},
        )
        .order_by("-created_at")
        .first()
    )


@dataclass
class JoinEncounterAction(Action):
    """Join an active combat encounter (wraps ``join_encounter``).

    ``encounter_id`` / ``character_sheet_id`` are supplied by the web (the URL pk
    and the request-validated sheet); telnet omits both and the encounter is the
    one in the caller's room, joined as the caller's own character. A sheet id
    other than the actor's own is refused (#5403): a client can send any number.
    """

    key: str = "combat_join"
    name: str = "Join Combat"
    icon: str = "user-plus"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        encounter_id: int | None = None,
        character_sheet_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.models import CombatEncounter  # noqa: PLC0415
        from world.combat.services import join_encounter  # noqa: PLC0415

        sheet = _sheet(actor)
        if sheet is None or (
            character_sheet_id is not None and id_kwarg(character_sheet_id) != sheet.pk
        ):
            return ActionResult(success=False, message="You have no character to join with.")

        if encounter_id is not None:
            encounter = CombatEncounter.objects.filter(pk=encounter_id).first()
        else:
            encounter = _active_encounter_in_room(actor)
        if encounter is None:
            return ActionResult(success=False, message="There is no encounter to join here.")

        try:
            join_encounter(encounter, sheet)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message=JOINED_FIGHT_MESSAGE)


@dataclass
class LeaveEncounterAction(Action):
    """Leave an open encounter between rounds (wraps ``leave_encounter``)."""

    key: str = "combat_leave"
    name: str = "Leave Combat"
    icon: str = "user-minus"
    category: str = "combat"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import leave_encounter  # noqa: PLC0415
        from world.combat.services.encounter.participant import (  # noqa: PLC0415
            NOT_IN_A_FIGHT_TO_LEAVE_MESSAGE,
            leave_refusal,
        )
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.BETWEEN_ROUNDS})
        if participant is None:
            sheet = _sheet(actor)
            message = NOT_IN_A_FIGHT_TO_LEAVE_MESSAGE if sheet is None else leave_refusal(sheet)
            return ActionResult(success=False, message=message)
        try:
            leave_encounter(participant)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))

        # Encounter exit is one of the three dismount triggers (#1843, alongside
        # voluntary dismount and companion defeat) — a mount doesn't carry over
        # into whatever the rider does next outside the fight.
        from world.companions.services import MountError, dismount_companion  # noqa: PLC0415

        with contextlib.suppress(MountError):
            dismount_companion(participant.character_sheet)

        return ActionResult(success=True, message="You withdraw from the fight.")


@dataclass
class EngageAction(Action):
    """Challenge an NPC — adds threat to trigger an engagement lock (#2020).

    The PC calls ``accumulate_threat`` with ``amount = opponent.auto_lock_threshold + 1``,
    guaranteeing the pairing crosses threshold on the next ``select_npc_actions``
    pass. The NPC "accepts" by the threshold crossing.
    """

    key: str = "combat_engage"
    name: str = "Engage"
    icon: str = "swords"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "opponent": Target(
            ActiveOpponent(), kwarg_for_web="opponent_id", wire=IdUnder("opponent_id")
        )
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.engagement_locks import (  # noqa: PLC0415
            create_engagement_lock_for_challenge,
        )
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))

        opponent_id = kwargs.get("opponent_id")
        if opponent_id is None:
            return ActionResult(success=False, message="Name an opponent to engage.")

        try:
            create_engagement_lock_for_challenge(participant, opponent_id)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You challenge your opponent to a duel!")


@dataclass
class DisengageAction(Action):
    """Break your active engagement lock (#2020)."""

    key: str = "combat_disengage"
    name: str = "Disengage"
    icon: str = "shield-off"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.constants import (  # noqa: PLC0415
            EngagementLockStatus,
            LockBreakReason,
        )
        from world.combat.engagement_locks import break_engagement_lock  # noqa: PLC0415
        from world.combat.models import EngagementLock  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))

        active_lock = EngagementLock.objects.filter(
            participant=participant,
            status=EngagementLockStatus.ACTIVE,
        ).first()
        if active_lock is None:
            return ActionResult(success=False, message="You are not engaged in a duel.")
        break_engagement_lock(active_lock, reason=LockBreakReason.DISENGAGE)
        return ActionResult(success=True, message="You disengage from the duel.")


_NO_SUCH_RESONANCE_MSG = "There is no such resonance."


def _resolve_resonance(resonance_id: int | None) -> Resonance | None:
    """The resonance with this pk, or None (a Rally or Dig deep names it; the rules check it)."""
    if resonance_id is None:
        return None
    from world.magic.models import Resonance  # noqa: PLC0415

    return Resonance.objects.filter(pk=resonance_id).first()


@dataclass
class DigDeepAction(Action):
    """Dig deep: roll resolve to raise your own intensity (wraps ``dig_deep``).

    An immediate act, once a round; it is not the round's declared action (#4738).
    """

    key: str = "combat_dig_deep"
    name: str = "Dig deep"
    icon: str = "shield"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.MENTAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "resonance": Record(
            AnyResonance(),
            optional=True,
            kwarg_for_web="resonance_id",
            wire=IdUnder("resonance_id"),
        )
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        resonance_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.dig_deep import DigDeepRefusedError, dig_deep  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        resonance = _resolve_resonance(resonance_id)
        if resonance_id is not None and resonance is None:
            return ActionResult(success=False, message=_NO_SUCH_RESONANCE_MSG)
        try:
            result = dig_deep(participant, resonance)
        except DigDeepRefusedError as err:
            return ActionResult(success=False, message=err.user_message)
        return ActionResult(success=True, message=_dig_deep_message(result))


def _dig_deep_message(result: DigDeepResult) -> str:
    """The line the player reads after digging deep: the outcome and what it cost."""
    gain = (
        f"Intensity +{result.surge_amount}." if result.surge_amount else "The roll gave no surge."
    )
    outcome = f"{result.outcome.name}. " if result.outcome is not None else ""
    if result.used_free_dig_deep:
        cost = "a free dig deep"
    else:
        cost = f"{result.fatigue_spent} {result.fatigue_category} fatigue"
    drew = (
        f" Your {result.kindled_resonance} is kindled, so the surge is larger."
        if result.kindled_resonance
        else ""
    )
    return f"You dig deep. {outcome}{gain}{drew} Cost: {cost}."


@dataclass
class DemoralizeAction(Action):
    """Demoralize an opponent — break their nerve (wraps ``declare_demoralize``)."""

    key: str = "combat_demoralize"
    name: str = "Demoralize"
    icon: str = "frown"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "opponent": Target(
            ActiveOpponent(), kwarg_for_web="opponent_id", wire=IdUnder("opponent_id")
        )
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        opponent_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_demoralize  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        opponent = _resolve_opponent(participant, opponent_id)
        if opponent is None:
            return ActionResult(success=False, message=_NO_SUCH_OPPONENT_MSG)
        try:
            declare_demoralize(participant, opponent)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You move to demoralize your foe.")


@dataclass
class ParleyAction(Action):
    """Parley with an opponent — talk them down (wraps ``declare_parley``)."""

    key: str = "combat_parley"
    name: str = "Parley"
    icon: str = "comments"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "opponent": Target(
            ActiveOpponent(), kwarg_for_web="opponent_id", wire=IdUnder("opponent_id")
        )
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        opponent_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_parley  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        opponent = _resolve_opponent(participant, opponent_id)
        if opponent is None:
            return ActionResult(success=False, message=_NO_SUCH_OPPONENT_MSG)
        try:
            declare_parley(participant, opponent)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message="You attempt to parley with your foe.")


@dataclass
class MarkAction(Action):
    """Mark an opponent for covenant-mates this round (wraps ``declare_mark``).

    A mark is a free act (ADR-0003): it writes a ``CombatMark`` and never a
    ``CombatRoundAction``, so it uses none of the marker's declared action.
    """

    key: str = "combat_mark"
    name: str = "Mark"
    icon: str = "crosshair"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.SOCIAL
    target_type: TargetType = TargetType.SINGLE

    inputs: ClassVar[dict[str, InputKind]] = {
        "opponent": Target(
            ActiveOpponent(), kwarg_for_web="opponent_id", wire=IdUnder("opponent_id")
        )
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        opponent_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.combat.services import declare_mark  # noqa: PLC0415
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        opponent = _resolve_opponent(participant, opponent_id)
        if opponent is None:
            return ActionResult(success=False, message=_NO_SUCH_OPPONENT_MSG)
        try:
            declare_mark(participant, opponent)
        except ValueError as err:
            return ActionResult(success=False, message=str(err))
        return ActionResult(success=True, message=f"You mark {opponent.name}.")


_DODGE_KWARG = "dodge"
# ``dodge off`` turns magic off in defense; ``dodge here`` dodges in place.
_DODGE_OFF_WORD = "off"
_DODGE_HERE_WORD = "here"
_NO_DODGE_MSG = "Nothing you have lets you dodge."
_DODGE_OFF_MSG = "Your magic won't help you defend until you turn it on again."
_DODGE_IN_PLACE_MSG = "If you're attacked, you'll dodge in place."
_DODGE_TO_MSG = "If you're attacked, you'll dodge to {place}."
_DODGE_CANNOT_REACH_MSG = "Your dodge can't reach {place}."
_DODGE_NO_SUCH_PLACE_MSG = "There is no such place here."


@dataclass
class DodgePlanAction(Action):
    """Set this round's dodge plan while declaring (#4676).

    The dodge itself is automatic (``world.combat.services.reactions``); this only
    says whether magic helps her defend and where to land. Kwargs: ``dodge`` (false turns
    magic off in defense: techniques, the Phase Step ward and anima-paid gear stop, while
    trained movement and plain gear keep moving her), and ``position_id`` (web) or ``place``
    (telnet name) for the landing; with neither she dodges in place. A plan is private. The
    magic switch is a stance held across rounds (#5424); the landing is the round's own and
    resets each round.
    """

    key: str = "combat_dodge"
    name: str = "Dodge plan"
    icon: str = "wind"
    category: str = "combat"
    action_category: ActionCategory = ActionCategory.PHYSICAL
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"place": Text(optional=True)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from actions.kwarg_parsing import truthy_kwarg  # noqa: PLC0415
        from world.combat.services.reactions import (  # noqa: PLC0415
            dodge_landing_options,
            dodge_sources,
        )
        from world.scenes.constants import RoundStatus  # noqa: PLC0415

        participant = _active_combat_participant(actor, {RoundStatus.DECLARING})
        if participant is None:
            return ActionResult(success=False, message=not_in_round_message(actor))
        typed_place = (kwargs.get("place") or "").strip().lower()
        if typed_place == _DODGE_OFF_WORD:
            kwargs = {**kwargs, _DODGE_KWARG: False}
        elif typed_place == _DODGE_HERE_WORD:
            kwargs = {**kwargs, "place": ""}
        if _DODGE_KWARG in kwargs and not truthy_kwarg(kwargs[_DODGE_KWARG]):
            participant.dodge_enabled = False
            participant.dodge_landing = None
            participant.save(update_fields=["dodge_enabled", "dodge_landing"])
            return ActionResult(success=True, message=_DODGE_OFF_MSG)
        if not dodge_sources(participant):
            return ActionResult(success=False, message=_NO_DODGE_MSG)
        options = dodge_landing_options(participant)
        landing = _dodge_landing_from(options, kwargs)
        if isinstance(landing, str):
            return ActionResult(success=False, message=landing)
        current = options[0] if options else None
        participant.dodge_enabled = True
        participant.dodge_landing = None if landing is None or landing == current else landing
        participant.save(update_fields=["dodge_enabled", "dodge_landing"])
        if participant.dodge_landing is None:
            return ActionResult(success=True, message=_DODGE_IN_PLACE_MSG)
        return ActionResult(success=True, message=_DODGE_TO_MSG.format(place=landing.name))


def _dodge_landing_from(options: list, kwargs: dict[str, Any]) -> Any:
    """The planned landing among ``options``; None for in place; a refusal line as a str."""
    from world.areas.positioning.models import Position  # noqa: PLC0415

    position_id = kwargs.get("position_id")
    place = (kwargs.get("place") or "").strip()
    if position_id in (None, "") and not place:
        return None
    by_pk = {p.pk: p for p in options}
    if position_id not in (None, ""):
        try:
            chosen = by_pk.get(int(position_id))
        except (TypeError, ValueError):
            return _DODGE_NO_SUCH_PLACE_MSG
        if chosen is not None:
            return chosen
        named = Position.objects.filter(pk=position_id).first()
        if named is None:
            return _DODGE_NO_SUCH_PLACE_MSG
        return _DODGE_CANNOT_REACH_MSG.format(place=named.name)
    for option in options:
        if option.name.lower() == place.lower():
            return option
    return _DODGE_CANNOT_REACH_MSG.format(place=place)
