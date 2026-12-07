"""Resolving a combat technique and building its result."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.constants import PullBurnAction
from world.combat.models import CombatParticipant, CombatRoundAction
from world.combat.services.damage.vulnerability import _vulnerability_intensity_bonus
from world.combat.services.techniques.intensity import _sum_active_flat_bonuses
from world.combat.services.techniques.technique_resolver import CombatTechniqueResolver
from world.combat.services.techniques.technique_targets import (
    _build_affected_targets,
    _check_combat_target_prerequisites,
    _resolve_primary_target_sheet,
    stored_cast_resonance,
)
from world.combat.types import CombatTechniqueResolution, CombatTechniqueResult

if TYPE_CHECKING:
    from collections.abc import Callable

    from world.checks.types import CheckResult
    from world.magic.models import FuryTier
    from world.magic.types import CastCheck, TechniqueUseResult
    from world.quirks.types import OpenedCheckContext

    PerformCheckFn = Callable[..., CheckResult]


def _build_combat_result(
    technique_use_result: TechniqueUseResult,
    resolver: CombatTechniqueResolver | None,  # noqa: ARG001 - kept for future extensibility
    fury_committed: FuryTier | None = None,
) -> CombatTechniqueResult:
    """Translate use_technique's outcome into the adapter's return shape."""
    if not technique_use_result.confirmed:
        return CombatTechniqueResult(
            damage_results=[],
            applied_conditions=[],
            technique_use_result=technique_use_result,
            fury_committed=fury_committed,
        )

    resolution = technique_use_result.resolution_result
    # Defensive assertion against programmer error — service contract
    # is that combat resolvers return CombatTechniqueResolution.
    if not isinstance(resolution, CombatTechniqueResolution):
        msg = f"Expected CombatTechniqueResolution, got {type(resolution).__name__}"
        raise TypeError(msg)

    return CombatTechniqueResult(
        damage_results=list(resolution.damage_results),
        applied_conditions=list(resolution.applied_conditions),
        technique_use_result=technique_use_result,
        power_ledger=resolution.power_ledger,
        fury_committed=fury_committed,
        removed_conditions=list(resolution.removed_conditions),
    )


def resolve_combat_technique(  # noqa: PLR0913 - the cast, its check and the player's context
    *,
    participant: CombatParticipant,
    action: CombatRoundAction,
    fatigue_category: str,
    cast_check: CastCheck,
    offense_check_fn: PerformCheckFn | None,
    check_context: OpenedCheckContext | None = None,
) -> CombatTechniqueResult:
    """Route a damage-path combat technique through use_technique.

    Builds a CombatTechniqueResolver and passes it to use_technique as
    resolve_fn. The magic envelope handles anima, soulfray, mishap,
    PRE_CAST/CAST events, reactive scar interception, and corruption.
    The resolver does the offense check + damage application inside
    that envelope.

    ``cast_check`` is the caster's resolved cast: the check type the offense roll uses and
    the skill terms (the technique skill) it adds (#4450).

    ``check_context`` is the player's check context for this action, already opened by the
    caller (#5381): the offense roll adds its goal bonus, moves its difficulty and lifts
    its result. The caller settles it; None rolls exactly as before.

    Soulfray warning is auto-confirmed at round resolution time —
    frontend handles preview before submission.

    TECHNIQUE_AFFECTED fires per target via _build_affected_targets:
    opponent target → opp.objectdb; ally target → ally character ObjectDB.

    Other pull effect kinds are deferred:
    - INTENSITY_BUMP: needs runtime stats to accept combat context
    - CAPABILITY_GRANT: tied to non-attack pipeline
    - NARRATIVE_ONLY: cosmetic surfacing
    - VITAL_BONUS: already wired through recompute_max_health_with_threads
    """
    from world.combat.round_context import CombatRoundContext  # noqa: PLC0415
    from world.magic.services import use_technique  # noqa: PLC0415
    from world.magic.services.fury import fury_cast_for  # noqa: PLC0415

    encounter = participant.encounter
    pull_flat_bonus = _sum_active_flat_bonuses(
        participant, technique=action.focused_action, cast_check=cast_check
    )

    # The resonance the player chose at declaration (#5231). The Gift's thread may have lost
    # it since, and a round never fails on that: the cast is then worked in the default.
    from world.magic.specialization.services import cast_resonance_for  # noqa: PLC0415

    character = participant.character_sheet.character
    chosen_resonance = stored_cast_resonance(participant, action)
    cast_resonance = cast_resonance_for(character, action.focused_action, chosen_resonance)

    resolver = CombatTechniqueResolver(
        participant=participant,
        action=action,
        pull_flat_bonus=pull_flat_bonus,
        fatigue_category=fatigue_category,
        offense_check_type=cast_check.check_type,
        offense_check_fn=offense_check_fn,
        offense_extra_traits=cast_check.extra_traits,
        cast_resonance=cast_resonance,
        check_context=check_context,
    )

    targets = _build_affected_targets(participant, action)
    _check_combat_target_prerequisites(
        action.focused_action, participant.character_sheet.character, targets
    )

    # Runs inside use_technique, after its gates, so only a cast that goes off pays (#4738).
    fury = fury_cast_for(
        character=participant.character_sheet.character,
        fury_commitment=action.fury_commitment,
        fury_resonance=action.fury_resonance,
        source_technique=action.focused_action,
    )

    # Thread perks (#4458): the active perks' flat intensity deltas on the technique's thread
    # fold into power derivation, exactly as in the standalone cast path (0 with none).
    from world.magic.services.perk_casts import perk_intensity_delta  # noqa: PLC0415

    perk_delta = perk_intensity_delta(participant.character_sheet.character, action.focused_action)

    technique_use_result = use_technique(
        character=participant.character_sheet.character,
        technique=action.focused_action,
        preferred_resonance=chosen_resonance,
        resolve_fn=resolver,
        confirm_soulfray_risk=action.confirm_soulfray_risk,
        # #4736: a burn declared with this focused cast's pull strains it, once.
        combat_burn_for=PullBurnAction.CAST,
        targets=targets,
        lethal=encounter.is_lethal,
        # #5347: the Abyss burned past the safe amount costs only resonance in a fight
        # nobody can die in.
        surplus_waived=not encounter.is_lethal,
        cast_check=cast_check,
        fury=fury,
        power_intensity_bonus=perk_delta + _vulnerability_intensity_bonus(action),
        # #2536 Task 4: thread the live round context so situational-perk
        # POWER_BONUS providers can read combat-positioning situations
        # (AT_RANGE/IN_MELEE/SURROUNDED/...). Cheap to build — CombatRoundContext
        # just wraps the already-resolved participant (its encounter rides the
        # SharedMemoryModel identity map), no extra query.
        situation_ctx=CombatRoundContext(participant),
        # #3771: a strike the compulsion declared is not the player's cast, so a place
        # that tests casts does not test it.
        deliberate=not action.declared_by_compulsion,
        # #2536 Task 4 review fix: thread the cast's primary target's
        # CharacterSheet so target-keyed situational-perk POWER_BONUS
        # providers (TARGET_DISTRACTED/TARGET_SWAYED_BY_ALLY/
        # TARGET_FOCUSED_ELSEWHERE/TARGET_FAVORABLY_DISPOSED) can fire.
        target_sheet=_resolve_primary_target_sheet(action),
        # #5436: a Mend cast's edge reads the wound the heal names.
        chosen_wound=action.focused_wound,
    )

    return _build_combat_result(
        technique_use_result, resolver, fury_committed=fury.realized_tier if fury else None
    )
