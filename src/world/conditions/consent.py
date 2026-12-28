"""One consent rule for every behaviour-changing condition a cast lands (#5347).

Maintainer, 2026-11-29: "Consent needed." Maintainer, 2026-11-30: every behaviour-changing
condition, whether a vow perk's added effect, the technique's own applied conditions or the
caster's thread perk carries it, lands held and waits for its bearer's answer, and the
rest of the cast always resolves at once. No cast waits for consent because of one.

The condition is applied like any other, then held: ``is_suppressed`` keeps every reader of
the condition off it and ``awaiting_consent`` marks it as a held nudge, so an accept lifts
the hold and a decline removes the row. A decline removes only a held row, never a
condition the bearer already carries. An NPC, or the caster herself, gets it at once, with
no hold: NPCs are targets, and a caster who cast it on herself has already agreed to it.
``apply_technique_conditions`` holds every row it lands, so the scene cast, combat, the
thread perk and the vow rows all pass through the one rule here.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING

from django.db import transaction

from world.conditions.constants import NudgeSource
from world.conditions.control_loss import display_name_of
from world.conditions.models import ConditionConditionInteraction
from world.conditions.serializers import condition_display_name

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.conditions.models import ConditionInstance
    from world.conditions.types import AppliedConditionResult
    from world.magic.models import Technique


class ConsentNotPending(Exception):
    """The condition is not a nudge held for its bearer's answer."""

    user_message = "That is not a nudge waiting for your answer."


@dataclass(frozen=True)
class NudgeOffer:
    """Which part of the cast offers a held condition, and that part's name.

    ``name`` is the thread perk's or the vow perk's name, and empty for the technique itself.
    """

    source: NudgeSource = NudgeSource.TECHNIQUE
    name: str = ""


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
    """Whether a nudge landing on ``target`` waits for its answer.

    It waits for another character that answers for itself (``answers_for_itself``): a
    player character, or a story NPC a staff account plays (#5439). Any other NPC (NPCs are
    targets, not choosers) and the caster herself get it at once.
    """
    from world.roster.services.activity import answers_for_itself  # noqa: PLC0415

    if target.pk == source_character.pk:
        return False
    sheet = target.character_sheet
    return sheet is not None and answers_for_itself(sheet)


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


def offer_of(instance: ConditionInstance) -> NudgeOffer:
    """Which part of the cast offered a held condition, read back from its provenance.

    The condition is the technique's own when the source technique applies it, the
    thread perk's when an active perk on the caster's
    thread for that technique applies it, and a vow perk's otherwise (named by the caster's
    engaged vow, ``source_vow``). A condition that a merge or transform row gives as its result
    (#5854) is the technique's too. The web nudge card reads this, so it names the same part the
    telnet offer line named.
    """
    technique = instance.source_technique
    if technique is not None:
        if any(
            row.condition_id == instance.condition_id
            for row in technique.cached_condition_applications
        ):
            return NudgeOffer(source=NudgeSource.TECHNIQUE)
        caster = instance.source_character
        if caster is not None:
            from world.magic.services.perk_casts import perk_offering_condition  # noqa: PLC0415

            perk_name = perk_offering_condition(caster, technique, instance.condition_id)
            if perk_name is not None:
                return NudgeOffer(source=NudgeSource.THREAD_PERK, name=perk_name)
        if ConditionConditionInteraction.objects.filter(
            result_condition_id=instance.condition_id
        ).exists():
            return NudgeOffer(source=NudgeSource.TECHNIQUE)
    vow = instance.source_vow
    return NudgeOffer(source=NudgeSource.VOW, name=vow.name if vow is not None else "")


def offer_sentence(
    *,
    caster_name: str,
    technique_name: str,
    mend: bool,
    condition_name: str,
    offer: NudgeOffer,
) -> str:
    """The sentence that tells a bearer what offers her a held condition.

    "Aldric's Mending Light mended you. Their vow perk Hands That Lift also offers Calm." A
    technique that is not a heal "reached you"; a technique's own condition is offered by the
    technique ("Aldric's Honeyed Words reached you and offers Charmed."), a thread perk's by the
    perk ("Their perk Wolf's Hunger also offers Charmed.").
    """
    lead = f"{caster_name}'s {technique_name} {'mended you' if mend else 'reached you'}"
    if offer.source == NudgeSource.TECHNIQUE:
        return f"{lead} and offers {condition_name}."
    if offer.source == NudgeSource.THREAD_PERK:
        part = f"Their perk {offer.name}" if offer.name else "Their perk"
    else:
        part = f"Their vow perk {offer.name}" if offer.name else "Their vow perk"
    return f"{lead}. {part} also offers {condition_name}."


def hold_for_consent(
    instance: ConditionInstance,
    *,
    offered_by: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster, a character
    technique: Technique,
    offer: NudgeOffer,
) -> None:
    """Hold a just-applied behaviour-changing condition until its bearer answers, and tell her.

    Sets ``is_suppressed=True, suppressed_until=None, awaiting_consent=True`` and tells
    the bearer once the enclosing transaction commits, so a cast that rolls back tells
    nobody. ``offer`` names the part of the cast that offers it.

    The row then names this cast as its source. The result of a merge comes with the source of
    the stronger condition, which may be another player's, and the web card would name them.
    """
    from world.conditions.services import (  # noqa: PLC0415
        _invalidate_condition_handler,
        _refresh_room_if_concealing,
    )

    instance.is_suppressed = True
    instance.suppressed_until = None
    instance.awaiting_consent = True
    instance.source_character = offered_by
    instance.source_technique = technique
    instance.source_persona = instance.face_of_source()
    instance.save(
        update_fields=[
            "is_suppressed",
            "suppressed_until",
            "awaiting_consent",
            "source_character",
            "source_technique",
            "source_persona",
        ]
    )
    bearer = instance.target
    _invalidate_condition_handler(bearer)
    # A held condition is suppressed, so a concealment it carried no longer hides (#5534).
    _refresh_room_if_concealing(bearer, instance.condition)

    mend = _is_a_mend(technique)
    name = condition_display_name(instance)
    decline_note = (
        "Decline, and you keep the heal." if mend else "Decline, and the rest of the cast stays."
    )
    offered = offer_sentence(
        caster_name=display_name_of(offered_by),
        technique_name=technique.name,
        mend=mend,
        condition_name=name,
        offer=offer,
    )
    line = (
        f"{offered} "
        f"Type 'nudge accept {name}' to accept it or 'nudge decline {name}' to decline it. "
        f"{decline_note}"
    )
    transaction.on_commit(lambda: bearer.msg(line))


def hold_behaviour_changes(
    results: Sequence[AppliedConditionResult],
    *,
    since: datetime,
    offered_by: ObjectDB,  # noqa: OBJECTDB_PARAM - the caster, a character
    technique: Technique,
    offer: NudgeOffer,
) -> None:
    """Hold each newly landed behaviour-changing condition on another player character.

    A row created before ``since`` is one she already carried, which the apply only refreshed
    or stacked, so it is never held and a decline never removes it. A block or mute takes the
    change off again, as if declined, except in a fight both are in, which goes on as it is
    (``share_a_fight``, #5846).
    """
    from world.combat.cast_seed import share_a_fight  # noqa: PLC0415
    from world.conditions.services import end_conditions  # noqa: PLC0415
    from world.scenes.block_services import closed_request_targets  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415

    held = [
        result
        for result in results
        if result.success
        and result.instance is not None
        and result.instance.applied_at >= since
        and result.condition.category.alters_behavior
        and needs_consent_hold(result.target, source_character=offered_by)
    ]
    if not held:
        return
    scene = get_active_scene(offered_by.location)
    closed = closed_request_targets(
        sender_sheet=offered_by.sheet_data,
        target_sheets=[result.target.sheet_data for result in held],
        flag=True,
        scene=scene,
        unless=lambda sheet: share_a_fight(scene, offered_by.sheet_data, sheet),
    )
    # A block or mute answers for her: the change is not offered and does not land (#5846).
    end_conditions([each.instance for each in held if each.target.sheet_data in closed])
    for result in held:
        if result.target.sheet_data not in closed:
            hold_for_consent(
                result.instance, offered_by=offered_by, technique=technique, offer=offer
            )


def shown_nudges(
    bearer: ObjectDB,  # noqa: OBJECTDB_PARAM - any character that can be offered a nudge
    nudges: Iterable[ConditionInstance],
) -> list[ConditionInstance]:
    """The held nudges ``bearer`` is shown: none from across a block or mute (#5846), except
    from somebody she shares a fight with, since the fight goes on as it is.

    One held before the block stays held, and is still answered by its number.
    """
    from world.combat.cast_seed import share_a_fight  # noqa: PLC0415
    from world.scenes.block_services import closed_waiting_ids  # noqa: PLC0415
    from world.scenes.interaction_services import get_active_scene  # noqa: PLC0415
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

    nudges = list(nudges)
    if not nudges:
        return []
    face = active_persona_for_sheet(bearer.sheet_data)
    hidden = closed_waiting_ids((each.pk, each.source_persona, face) for each in nudges)
    scene = get_active_scene(bearer.location)
    return [
        each
        for each in nudges
        if each.pk not in hidden
        or share_a_fight(scene, each.source_persona.character_sheet, bearer.sheet_data)
    ]


@transaction.atomic
def answer_condition_consent(instance: ConditionInstance, *, accept: bool) -> ConsentAnswer:
    """Lift the hold on a nudge (accept) or remove it (decline).

    An instance that is not held for an answer is refused with ``ConsentNotPending``.
    """
    from world.conditions.services import (  # noqa: PLC0415
        _invalidate_condition_handler,
        _refresh_room_if_concealing,
        end_conditions,
        restart_cast_clock,
        tell_condition_landed,
    )

    if not instance.awaiting_consent:
        raise ConsentNotPending
    name = condition_display_name(instance)
    bearer = instance.target
    if not accept:
        end_conditions([instance])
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
    restart_cast_clock(instance)
    _invalidate_condition_handler(bearer)
    _refresh_room_if_concealing(bearer, instance.condition)
    # The line for a condition that lands was held back while she had not answered (#5560).
    tell_condition_landed(instance)
    return ConsentAnswer(accepted=True, line=f"You accept {name}. It takes hold of you.")
