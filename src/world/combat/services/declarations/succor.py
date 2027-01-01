"""Declaring and dispatching succor."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.constants import CombatManeuver, ParticipantStatus
from world.combat.models import CombatParticipant, CombatRoundAction
from world.combat.services.declarations.declaration_validation import (
    CANNOT_ACT_SENTENCE,
    fight_moment_sentence,
)
from world.combat.services.declarations.round_action import upsert_round_action
from world.fatigue.constants import EffortLevel
from world.mechanics.types import ChallengeResolutionResult
from world.scenes.constants import RoundStatus

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.covenants.style_fit import StyleFit


def declare_succor(
    participant: CombatParticipant,
    ally: CombatParticipant,
) -> CombatRoundAction:
    """Declare a sheltering maneuver for a specific ally — passives-only, auto-ready.

    Unlike Interpose (which can guard "any ally" against whichever attack lands),
    Succor always names a specific ally: environmental shelter is "I'm sheltering
    THIS person," not "I'll block whichever hazard lands on someone." Resolution
    happens later, at round-tick DoT application (#1744).
    """
    from world.vitals.services import can_act  # noqa: PLC0415

    encounter = participant.encounter
    if encounter.status != RoundStatus.DECLARING:
        msg = fight_moment_sentence(encounter.status)
        raise ValueError(msg)
    if participant.status != ParticipantStatus.ACTIVE:
        msg = "Cannot succor: participant is no longer active in this encounter."
        raise ValueError(msg)
    if not can_act(participant.character_sheet):
        msg = CANNOT_ACT_SENTENCE
        raise ValueError(msg)
    if ally.pk == participant.pk:
        msg = "Cannot succor yourself."
        raise ValueError(msg)
    if ally.encounter_id != encounter.pk or ally.status != ParticipantStatus.ACTIVE:
        msg = "Succor target must be an active participant in this encounter."
        raise ValueError(msg)

    action, _ = upsert_round_action(
        participant,
        encounter.round_number,
        defaults={
            "focused_action": None,
            "focused_category": None,
            "effort_level": EffortLevel.VERY_LOW,
            "focused_opponent_target": None,
            "focused_ally_target": ally,
            "maneuver": CombatManeuver.SUCCOR,
            "physical_passive": None,
            "social_passive": None,
            "mental_passive": None,
            "combo_upgrade": None,
            "cast_resonance": None,  # a re-declaration drops the last cast's resonance (#5231)
            "is_ready": True,
            "succor_resolution": None,
        },
    )
    return action


def dispatch_succor(  # noqa: PLR0913 - the roll's difficulty and style extend the signature
    succorer: ObjectDB,  # noqa: OBJECTDB_PARAM
    protected: ObjectDB,  # noqa: OBJECTDB_PARAM
    *,
    approach: str | None,
    partial_protection: int,
    extra_modifiers: int = 0,
    target_difficulty: int | None = None,
    style_fit: StyleFit | None = None,
) -> float:
    """Resolve *succorer*'s Succor attempt against *protected* and return the multiplier.

    Thin wrapper over dispatch_capability_reaction, mirroring dispatch_interpose.
    *partial_protection* is the percentage a partial shelter stops (the succorer's catalog
    value, see ``apply_succor_outcome``).
    *target_difficulty* (#5424, call 74) is the points the shelter rolls against: the level of the
    hazard it answers (``None`` keeps the challenge's own band). *style_fit* adds the succorer's
    combat style skill to the roll while it counts.
    Returns 1.0 (no cover) when no active Succor challenge is bound to *protected*.
    """
    from world.combat.succor_content import SUCCOR_CHALLENGE_NAME  # noqa: PLC0415
    from world.mechanics.reactions import dispatch_capability_reaction  # noqa: PLC0415
    from world.mechanics.succor_shared import apply_succor_outcome  # noqa: PLC0415

    outcome = {"multiplier": 1.0}

    def _capture(result: ChallengeResolutionResult) -> None:
        outcome["multiplier"] = apply_succor_outcome(result, partial_protection)

    result = dispatch_capability_reaction(
        succorer,
        protected,
        challenge_name=SUCCOR_CHALLENGE_NAME,
        approach=approach,
        error_msg=(
            f"No succor approach is available to {succorer!r} for protected target {protected!r}."
        ),
        outcome_fn=_capture,
        extra_modifiers=extra_modifiers,
        target_difficulty=target_difficulty,
        style_fit=style_fit,
    )
    if result is None:
        return 1.0
    return outcome["multiplier"]
