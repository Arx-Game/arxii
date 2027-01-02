"""Validators run on a declaration."""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.errors import ActionDispatchError
from world.combat.constants import ActionCategory, ParticipantStatus, SustainedKind
from world.combat.models import (
    CombatEncounter,
    CombatOpponent,
    CombatParticipant,
    CombatRoundAction,
    SustainedAction,
)
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Technique
    from world.vitals.models import Wound


class DeclarationRefusedError(ValueError):
    """A declaration refused for a reason the player can meet and should be told (#4796).

    ``code`` is an ``ActionDispatchError`` code; the web dispatch turns it into a 400
    with that code's fixed message. It stays a ``ValueError`` so callers that already
    catch one keep working.

    ``user_message`` is an optional player-safe line the raiser composed from names it
    knows (a technique, an object); the web dispatch shows it instead of the code's fixed
    message.
    """

    def __init__(self, msg: str, *, code: str, user_message: str | None = None) -> None:
        super().__init__(msg)
        self.code = code
        self.user_message = user_message


def refuse_own_body(participant: CombatParticipant, opponent: CombatOpponent | None) -> None:
    """Refuse a round action the fighter aims at herself as an opponent.

    In a duel her own body is one of the opponents, and so is the body a cast at her put in
    the fight, so the rival can hit it. Her sheet and her game object share a key.
    """
    if opponent is not None and opponent.objectdb_id == participant.character_sheet_id:
        msg = "You cannot be your own opponent."
        raise DeclarationRefusedError(
            msg, code=ActionDispatchError.TARGET_CONFLICT, user_message=msg
        )


class RoundStepRefusedError(ValueError):
    """A round that cannot be opened or resolved as things stand (#5838).

    ``user_message`` is the sentence the GM reads, on the web as at the command line.
    """

    def __init__(self, user_message: str) -> None:
        super().__init__(user_message)
        self.user_message = user_message


# What a declaration or a round step says to someone unfit to act: the web's own line.
CANNOT_ACT_SENTENCE = ActionDispatchError(ActionDispatchError.CANNOT_ACT).user_message


_FIGHT_MOMENT_SENTENCES: dict[str, str] = {
    RoundStatus.DECLARING: "The fight is taking declarations right now.",
    RoundStatus.RESOLVING: "The round is being resolved right now.",
    RoundStatus.BETWEEN_ROUNDS: "The fight is between rounds.",
    RoundStatus.COMPLETED: "The fight is over.",
}


def fight_moment_sentence(status: str) -> str:
    """What a fight in ``status`` is doing, for a refusal made at the wrong moment (#5848)."""
    return _FIGHT_MOMENT_SENTENCES[status]


def refuse_closed_declaration(encounter: CombatEncounter) -> None:
    """Refuse a declaration in a fight that is not taking them right now."""
    if encounter.status != RoundStatus.DECLARING:
        raise ValueError(fight_moment_sentence(encounter.status))


def refuse_who_cannot_act(character_sheet: CharacterSheet) -> None:
    """Refuse a declaration by a character who is dead or unconscious (#6236)."""
    from world.vitals.services import can_act  # noqa: PLC0415

    if not can_act(character_sheet):
        raise ValueError(CANNOT_ACT_SENTENCE)


def refuse_who_cannot_declare(participant: CombatParticipant, verb: str) -> None:
    """Refuse a maneuver unless the fight takes declarations and its maker is fit to act.

    ``verb`` names the maneuver in the refusal of someone who has left the fight.
    """
    refuse_closed_declaration(participant.encounter)
    if participant.status != ParticipantStatus.ACTIVE:
        msg = f"Cannot {verb}: participant is no longer active in this encounter."
        raise ValueError(msg)
    refuse_who_cannot_act(participant.character_sheet)


def _validate_no_pending_sustained(
    participant: CombatParticipant, encounter: CombatEncounter
) -> None:
    """Raise if *participant* is still holding a SustainedAction together (#2705, D2).

    Sustaining occupies your action: you cannot hold a ritual together or wind
    up a technique and also declare something new. This is structural, not
    merely thematic — ``CombatRoundAction``'s ``unique_action_per_participant_
    per_round`` constraint means maturation (which clones the declaring action
    into the maturation round) would collide with a same-round declaration if
    this were allowed.

    Filters ``resolves_round__gte`` (not ``__gt``): the round lifecycle is
    DECLARING(R) *then* ``resolve_round(R)`` — a row maturing THIS round is
    NOT yet consumed while declaration is happening, because maturation only
    runs from ``resolve_round``, during RESOLVING. A ``__gt`` filter would
    therefore let a second action be declared for the maturing participant's
    own maturation round; ``update_or_create`` would create a
    ``CombatRoundAction(participant, round_number)`` row, and
    ``_mature_sustained_technique``'s bare ``.objects.create()`` for that same
    ``(participant, round_number)`` would then collide with
    ``unique_action_per_participant_per_round`` and raise an uncaught
    ``IntegrityError`` that aborts ``resolve_round`` for the entire encounter
    (#2705 adversarial review, Fix 1). ``__gte`` closes the gap: a row with
    ``resolves_round == round_number`` blocks declaration exactly like one
    still further out.

    Excludes a TECHNIQUE row with ``declared_round == round_number``: that row
    is THIS round's own in-progress commitment, not a prior one blocking a new
    declaration — a player amending their current round's declaration must
    pass this gate, and ``upsert_round_action`` then deletes that row. A RITUAL row is
    never excluded this way even when ``declared_round == round_number``: a ritual is
    declared through ``try_declare_sustained_ritual`` (``PerformRitualAction``), and
    nothing here replaces it, so a same-round ritual commitment must still block a
    combat declaration (Fix 2b; conducting a ritual and swinging a sword in the
    same round is not allowed, D2).
    """
    pending = (
        SustainedAction.objects.filter(
            participant=participant,
            resolves_round__gte=encounter.round_number,
        )
        .exclude(
            declared_round=encounter.round_number,
            sustained_kind=SustainedKind.TECHNIQUE,
        )
        .first()
    )
    if pending is not None:
        msg = f"Cannot declare an action: you are still holding {pending.subject_name} together."
        raise DeclarationRefusedError(msg, code=ActionDispatchError.STILL_SUSTAINING)


def _validate_passive_slot(
    focused_category: str | None,
    *,
    held: CombatRoundAction | None,
    physical_passive: Technique | None,
    social_passive: Technique | None,
    mental_passive: Technique | None,
) -> None:
    """Raise unless each passive slot's technique belongs there.

    A passive slot takes a technique of its own ``action_category`` (#5848). ``held`` is
    this round's declaration so far: a passive it already holds is left alone. The slot
    matching ``focused_category`` must also be empty.
    """
    passive_map = {
        ActionCategory.PHYSICAL: physical_passive,
        ActionCategory.SOCIAL: social_passive,
        ActionCategory.MENTAL: mental_passive,
    }
    held_ids = {}
    if held is not None:
        held_ids = {
            ActionCategory.PHYSICAL: held.physical_passive_id,
            ActionCategory.SOCIAL: held.social_passive_id,
            ActionCategory.MENTAL: held.mental_passive_id,
        }
    for slot, technique in passive_map.items():
        if technique is None or technique.pk == held_ids.get(slot):
            continue
        if technique.action_category != slot:
            sentence = (
                f"{technique.name} is a {technique.action_category} technique, "
                f"so it cannot be your {slot} passive."
            )
            raise DeclarationRefusedError(
                sentence,
                code=ActionDispatchError.PASSIVE_WRONG_CATEGORY,
                user_message=sentence,
            )
    if focused_category is not None and passive_map.get(focused_category) is not None:
        msg = (
            f"Cannot declare action: {focused_category} passive must be "
            f"None when focused_category is {focused_category}."
        )
        raise ValueError(msg)


def _supplied_target_kind(
    participant: CombatParticipant,
    focused_ally_target: CombatParticipant | None,
    focused_opponent_target: CombatOpponent | None,
) -> object | None:
    """Map the supplied target to its ConditionTargetKind, or None if no target."""
    from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415

    if focused_ally_target is not None:
        if focused_ally_target == participant:
            return ConditionTargetKind.SELF
        return ConditionTargetKind.ALLY
    if focused_opponent_target is not None:
        return ConditionTargetKind.ENEMY
    return None


def _validate_target_kind_alignment(
    participant: CombatParticipant,
    focused_action: Technique,
    focused_ally_target: CombatParticipant | None,
    focused_opponent_target: CombatOpponent | None,
) -> None:
    """Raise if the supplied target's kind is not accepted by the technique."""
    from world.magic.models.techniques import ConditionTargetKind  # noqa: PLC0415

    rows = list(focused_action.condition_applications.all())
    has_base_power = focused_action.effect_type.base_power is not None

    if rows:
        kinds = {row.target_kind for row in rows}
        target_supplied_kind = _supplied_target_kind(
            participant, focused_ally_target, focused_opponent_target
        )
        # Accept SELF/ALLY interchangeably for ally-targets
        accepted = kinds.copy()
        if ConditionTargetKind.ALLY in accepted:
            accepted.add(ConditionTargetKind.SELF)
        if ConditionTargetKind.SELF in accepted:
            accepted.add(ConditionTargetKind.ALLY)
        if target_supplied_kind is not None and target_supplied_kind not in accepted:
            msg = (
                f"Technique target_kinds {sorted(kinds)} do not match supplied "
                f"target kind '{target_supplied_kind}'."
            )
            raise DeclarationRefusedError(msg, code=ActionDispatchError.TARGET_KIND_MISMATCH)

    if has_base_power and not rows and focused_opponent_target is None:
        msg = "Damage technique requires focused_opponent_target."
        raise DeclarationRefusedError(msg, code=ActionDispatchError.TARGET_REQUIRED)


def _validate_technique_reach(
    participant: CombatParticipant,
    focused_action: Technique,
    *,
    focused_opponent_target: CombatOpponent | None,
    focused_ally_target: CombatParticipant | None,
) -> None:
    """Raise ValueError if the technique's reach cannot cover the declared target.

    Resolves the target's ObjectDB from either ``focused_opponent_target.objectdb``
    (for NPC/opponent targets) or ``focused_ally_target.character_sheet.character``
    (for participant/ally targets). Delegates to ``technique_can_reach``, which is
    lenient when either combatant is unpositioned.

    Only runs when a target is actually provided; skips self/no-target declarations.
    """
    from world.combat.reach import technique_can_reach  # noqa: PLC0415

    attacker_objectdb = participant.character_sheet.character

    target_objectdb = None
    if focused_opponent_target is not None:
        target_objectdb = focused_opponent_target.objectdb
    elif focused_ally_target is not None and focused_ally_target != participant:
        target_objectdb = focused_ally_target.character_sheet.character

    if target_objectdb is None:
        # No external target (self-buff or no target) — reach is not constraining.
        return

    if not technique_can_reach(attacker_objectdb, focused_action, target_objectdb):
        raise ActionDispatchError(ActionDispatchError.TARGET_OUT_OF_REACH)


def _validate_volatile_target(
    participant: CombatParticipant,
    focused_action: Technique | None,
    volatile_object_target: ObjectDB | None,  # noqa: OBJECTDB_PARAM - any object may be volatile
    *,
    has_other_target: bool,
) -> None:
    """Raise unless the focused technique can be cast at the volatile object (#4154).

    Nothing to check when the declaration names no object. The object is the cast's one
    target, so an opponent or ally target beside it is a conflict; a declaration with no
    focused technique has nothing to cast at it.
    """
    from world.combat.services.detonation import refuse_unsettable_volatile_target  # noqa: PLC0415

    if volatile_object_target is None:
        return
    if has_other_target:
        msg = "Cannot target both an object and an opponent or ally."
        raise DeclarationRefusedError(msg, code=ActionDispatchError.VOLATILE_TARGET_CONFLICT)
    if focused_action is None:
        msg = "Cannot set an object off without a focused technique."
        raise DeclarationRefusedError(msg, code=ActionDispatchError.VOLATILE_TARGET_INVALID)
    refuse_unsettable_volatile_target(participant, focused_action, volatile_object_target)


def _validate_focused_wound(
    focused_ally_target: CombatParticipant | None,
    focused_wound: Wound | None,
) -> None:
    """Raise unless the wound a declared heal names is the ally's and a heal can reach it (#5436).

    Nothing to check when the declaration names no wound. A wound needs an ally to belong to;
    it must be that ally's, open, and not a minor wound still filling in this round. A wound
    that closes between now and the resolution is not an error: the round then mends the ally's
    most healable wound instead.
    """
    from world.vitals.wounds import wound_aim_refusal  # noqa: PLC0415

    if focused_wound is None:
        return
    if focused_ally_target is None:
        msg = "Cannot name a wound without an ally target."
        raise DeclarationRefusedError(msg, code=ActionDispatchError.TARGET_MISSING)
    code = wound_aim_refusal(focused_wound, focused_ally_target.character_sheet_id)
    if code is not None:
        msg = "That wound cannot be mended by this heal: not the ally's, or not open."
        raise DeclarationRefusedError(msg, code=code)
