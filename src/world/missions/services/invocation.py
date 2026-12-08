"""Invoking a being's favor on a mission option's check (#4333, design 1).

The option's Attempt (solo) and a group pick accept an invocation request; the
invocation rolls first, inside ``resolve_option``, and its bonus joins the
option's ``extra_modifiers`` as support easing does. The lines go to the mission
log: every participant's narrative feed, the acting player with their own line.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from world.checks.text import check_line_text
from world.missions.constants import OptionKind
from world.missions.types import BeatInvocation
from world.narrative.constants import NarrativeCategory
from world.narrative.services import send_narrative_message
from world.worship.exceptions import FavorInvocationRefused

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.missions.models import MissionInstance, MissionParticipant
    from world.missions.types import PresentedOption
    from world.worship.types import InvocationOutcome, InvocationRequest

#: Option kinds whose resolution rolls a check a bonus can land on.
ROLLED_OPTION_KINDS = frozenset({OptionKind.CHECK, OptionKind.CONTEST})


def option_rolls_check(presented: PresentedOption) -> bool:
    """True when resolving ``presented`` rolls a check (no auto-success approach)."""
    if presented.kind not in ROLLED_OPTION_KINDS:
        return False
    return not (presented.approach is not None and presented.approach.auto_succeeds)


def roll_mission_invocation(
    instance: MissionInstance, actor: MissionParticipant, request: InvocationRequest
) -> InvocationOutcome | None:
    """Roll ``actor``'s invocation for an option check (#4333).

    Returns None, rolling nothing, when the invocation is refused at roll time:
    a group pick's invocation is checked when picked but rolls when the node
    resolves, and the week's uses may be spent by then. The lines are posted
    once the option's own check has rolled (``deliver_invocation_to_mission_log``).
    """
    from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415
    from world.worship.invocation_services import invoke_favor  # noqa: PLC0415

    sheet = actor.character
    try:
        return invoke_favor(
            sheet,
            request.being,
            # The party is told the face the actor was invited as, if they were (#5403).
            actor_name=(actor.persona or active_persona_for_sheet(sheet)).name,
            player_line=request.player_line,
            mission_instance=instance,
        )
    except FavorInvocationRefused:
        return None


def deliver_invocation_to_mission_log(
    instance: MissionInstance,
    actor_sheet: CharacterSheet,
    outcome: InvocationOutcome,
) -> None:
    """Post the invocation to every participant's feed, on commit (design 1 strings).

    The acting player gets their own call line, the outcome line and the favor roll's
    line; the rest of the party gets the public call line and
    the outcome line, which for a secret faith name no being and omit the line.
    Deferred to commit so a group resolution that rolls back posts nothing.
    """
    note = f"Mission invocation (instance #{instance.pk})."
    private_body = "\n".join(
        (
            outcome.private_call_line,
            outcome.outcome_line,
            format_invocation_breakdown(beat_invocation(outcome)),
        )
    )
    public_body = f"{outcome.call_line}\n{outcome.outcome_line}"
    others = [
        participant.character
        for participant in instance.participants.select_related("character")
        if participant.character_id != actor_sheet.pk
    ]

    def _post() -> None:
        send_narrative_message(
            recipients=[actor_sheet],
            body=private_body,
            category=NarrativeCategory.STORY,
            ooc_note=note,
            frame_tags={"roll_result": True},
        )
        if others:
            send_narrative_message(
                recipients=others,
                body=public_body,
                category=NarrativeCategory.STORY,
                ooc_note=note,
                frame_tags={"roll_result": True},
            )

    transaction.on_commit(_post)


def format_invocation_breakdown(invocation: BeatInvocation) -> str:
    """The acting player's one-line result of the favor roll, in the shared line shape.

    "[Faith · Hard (-1)] You: Success." The head is the check's name with the word and gap
    of the chart the roll was read on, or the name alone when no chart was found. Never
    the d100 roll.
    """
    return check_line_text(invocation.check_line, who="You")


def beat_invocation(outcome: InvocationOutcome) -> BeatInvocation:
    """The acting player's view of an invocation: its lines, its bonus word and its roll."""
    contribution = outcome.contribution
    from world.checks.serializers import rolled_check_line  # noqa: PLC0415
    from world.worship.invocation_services import favor_bonus_word  # noqa: PLC0415

    sheet = outcome.invocation.character_sheet
    return BeatInvocation(
        call_line=outcome.private_call_line,
        outcome_line=outcome.outcome_line,
        bonus_size=favor_bonus_word(sheet, outcome.bonus),
        bonus_label=contribution.source_label if contribution is not None else "",
        check_line=rolled_check_line(outcome.check_result, sheet),
    )
