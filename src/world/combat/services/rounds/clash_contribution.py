"""Declaring a clash contribution."""

from __future__ import annotations

from typing import TYPE_CHECKING

from django.db import transaction

from world.combat.models import Clash, ClashContributionDeclaration, CombatParticipant

if TYPE_CHECKING:
    from world.magic.models import Technique


# ---------------------------------------------------------------------------
# Player-facing clash contribution declaration (Task 7.1a)
# ---------------------------------------------------------------------------


@transaction.atomic
def declare_clash_contribution(
    *,
    participant: CombatParticipant,
    clash: Clash,
    action_slot: str,
    technique: Technique,
    effort_level: int = 0,
) -> ClashContributionDeclaration:
    """Write (or overwrite) a PC's clash contribution declaration for the current round.

    Performs the atomic write.  User input is checked earlier in the dispatch, in
    ``actions.player_interface``: ``_find_combat_player_action_for_ref`` accepts only an
    active clash in the character's fight, and ``_dispatch_clash_contribution`` accepts
    only one of the character's own combat techniques.  This function trusts its inputs
    and performs only defensive programmer-error assertions.

    The declaration is keyed on ``(encounter, round_number, participant, clash)``.
    Calling a second time in the same round replaces the prior declaration
    (idempotent re-declaration).

    Args:
        participant: The PC participant making the contribution.
        clash: The active ``Clash`` the contribution targets.
        action_slot: ``ClashActionSlot`` value (FOCUSED or PASSIVE).
        technique: The ``Technique`` the PC commits to the clash.
        effort_level: How many ``MODERATE`` shares of a level the PC puts into the roll, and
            into the anima cost (#5424). 0 puts in none.

    Returns:
        The created-or-updated ``ClashContributionDeclaration`` instance.

    Raises:
        ValueError: If ``clash.encounter`` does not match ``participant.encounter``
            (programmer error — the dispatch enforces this for user input).
    """
    round_number = participant.encounter.round_number

    # Defensive assertion: catches programmer errors where the wrong clash or
    # participant is passed (the dispatch already validates this for user input).
    if clash.encounter_id != participant.encounter_id:
        msg = (
            f"declare_clash_contribution: clash.encounter_id ({clash.encounter_id}) "
            f"does not match participant.encounter_id ({participant.encounter_id}). "
            "This is a programmer error — pass clashes and participants from the same encounter."
        )
        raise ValueError(msg)

    declaration, _ = ClashContributionDeclaration.objects.update_or_create(
        encounter=participant.encounter,
        round_number=round_number,
        participant=participant,
        clash=clash,
        defaults={
            "action_slot": action_slot,
            "technique": technique,
            "effort_level": effort_level,
        },
    )
    return declaration
