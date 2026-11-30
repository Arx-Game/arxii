"""One consent rule for a vow perk's behaviour-changing nudge (#5347).

Maintainer, 2026-11-29: "Consent needed." A vow perk, a technique and a signature follow
one consent rule, and the ban on behaviour-changing conditions in a vow's added effects
goes. A heal mends at once. Only the nudge riding it waits for the patient's answer.

The nudge is applied like any other condition, then held: ``is_suppressed`` keeps every
reader of the condition off it and ``awaiting_consent`` marks it as a held nudge, so an
accept lifts the hold and a decline removes the row. A decline removes only a held row,
never a condition the patient already carries. An NPC, or the caster herself, gets the
nudge at once, with no hold: NPCs are targets, and a caster who picked her own vow
perk has already agreed to it.

A technique's and a signature's own behaviour-changing conditions keep the whole-cast
consent they have today (``world.magic.services.targeting``); only a vow row is held.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from django.db import transaction

from world.conditions.control_loss import display_name_of
from world.conditions.serializers import condition_display_name

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.models import ConditionInstance
    from world.magic.models import Technique


class ConsentNotPending(Exception):
    """The condition is not a nudge held for its bearer's answer."""

    user_message = "That is not a nudge waiting for your answer."


@dataclass(frozen=True)
class ConsentAnswer:
    """What the patient chose and the line they are told about it."""

    accepted: bool
    line: str


def needs_consent_hold(
    target: ObjectDB,  # noqa: OBJECTDB_PARAM - any object a cast lands on, sheetless ones too
    *,
    source_character: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster, a character
) -> bool:
    """Whether a nudge landing on ``target`` waits for its answer: another player character.

    An NPC (NPCs are targets, not choosers) and the caster herself get it at once.
    """
    from world.roster.services.activity import is_player_character  # noqa: PLC0415

    if target.pk == source_character.pk:
        return False
    sheet = target.character_sheet
    return sheet is not None and is_player_character(sheet)


def _is_a_mend(technique: Technique | None) -> bool:
    """Whether the cast that offered a nudge was a mend, by ``is_mend_technique``: the test the
    web card's ``source_technique_is_mend`` reads, so telnet and the card say the same (#5347)."""
    from world.magic.services.edges import is_mend_technique  # noqa: PLC0415

    return technique is not None and is_mend_technique(technique)


def held_nudges(
    bearer: ObjectDB,  # noqa: OBJECTDB_PARAM - any character that can be offered a nudge
) -> list[ConditionInstance]:
    """The nudges held for ``bearer``'s answer, oldest first."""
    from world.conditions.services import get_active_conditions  # noqa: PLC0415

    return list(
        get_active_conditions(bearer, include_suppressed=True)
        .filter(awaiting_consent=True)
        .order_by("applied_at", "pk")
    )


def hold_for_consent(
    instance: ConditionInstance,
    *,
    offered_by: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster, a character
    technique: Technique,
    perk_name: str = "",
) -> None:
    """Hold a just-applied nudge until its bearer answers, and tell the bearer.

    Sets ``is_suppressed=True, suppressed_until=None, awaiting_consent=True`` and tells
    the bearer once the enclosing transaction commits, so a cast that rolls back tells
    nobody. ``perk_name`` names the vow that offers it.
    """
    from world.conditions.services import _invalidate_condition_handler  # noqa: PLC0415
    from world.magic.services.edges import is_mend_technique  # noqa: PLC0415

    instance.is_suppressed = True
    instance.suppressed_until = None
    instance.awaiting_consent = True
    instance.save(update_fields=["is_suppressed", "suppressed_until", "awaiting_consent"])
    bearer = instance.target
    _invalidate_condition_handler(bearer)

    healer = display_name_of(offered_by)
    mend = is_mend_technique(technique)
    reached = "mended you" if mend else "reached you"
    decline_note = (
        "Decline, and you keep the heal." if mend else "Decline, and the rest of the cast stays."
    )
    offer = f"{perk_name} also offers" if perk_name else "also offers"
    name = condition_display_name(instance)
    line = (
        f"{healer}'s {technique.name} {reached}. Their vow perk {offer} {name}. "
        f"Type 'nudge accept {name}' to accept it or 'nudge decline {name}' to decline it. "
        f"{decline_note}"
    )
    transaction.on_commit(lambda: bearer.msg(line))


@transaction.atomic
def answer_condition_consent(instance: ConditionInstance, *, accept: bool) -> ConsentAnswer:
    """Lift the hold on a nudge (accept) or remove it (decline).

    An instance that is not held for an answer is refused with ``ConsentNotPending``.
    """
    from world.conditions.services import (  # noqa: PLC0415
        _invalidate_condition_handler,
        _register_unseen_observer_if_concealing,
        _teardown_removed_condition_instance,
    )

    if not instance.awaiting_consent:
        raise ConsentNotPending
    name = condition_display_name(instance)
    bearer = instance.target
    if not accept:
        _teardown_removed_condition_instance(bearer, instance)
        kept = (
            "keep the heal"
            if _is_a_mend(instance.source_technique)
            else "the rest of the cast stays"
        )
        return ConsentAnswer(accepted=False, line=f"You decline {name}, and {kept}.")
    instance.is_suppressed = False
    instance.suppressed_until = None
    instance.awaiting_consent = False
    instance.save(update_fields=["is_suppressed", "suppressed_until", "awaiting_consent"])
    _invalidate_condition_handler(bearer)
    _register_unseen_observer_if_concealing(bearer, instance.condition)
    return ConsentAnswer(accepted=True, line=f"You accept {name}. It takes hold of you.")
