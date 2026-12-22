"""Applying spectacle for an action."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.constants import SpectacleKind
from world.combat.models import CombatParticipant
from world.combat.services.damage.damage_totals import _opponent_damage_totals
from world.combat.types import ActionOutcome, CombatTechniqueResult

if TYPE_CHECKING:
    from world.combat.models import SpectacleConfig
    from world.magic.models import Technique
    from world.magic.services.cast_observation import CastAudience


def _maybe_apply_spectacle_for_action(  # noqa: PLR0913 - one action's facts
    participant: CombatParticipant,
    technique: Technique,
    combat_result: CombatTechniqueResult | None,
    outcome: ActionOutcome,
    health_before: dict[int, int],
    *,
    audience: CastAudience,
) -> None:
    """Earned displays shake the witnesses (#4147).

    ``audience`` is who perceived this action, as resolved for its outcome line (#5618).

    Deliberately unguarded: a failure here is a bug and should fail loudly.
    """
    from world.combat.models import SpectacleConfig  # noqa: PLC0415
    from world.combat.spectacle import classify_cast  # noqa: PLC0415

    config = SpectacleConfig.load()
    kind = None
    success_level = 0
    cast_technique = None
    if isinstance(combat_result, CombatTechniqueResult):
        use = combat_result.technique_use_result
        check = use.resolution_result.check_result if use.resolution_result else None
        success_level = check.success_level if check is not None else 0
        if success_level >= 1:
            kind = classify_cast(
                technique=technique,
                runtime_intensity=use.runtime_intensity,
                success_level=success_level,
                config=config,
            )
            cast_technique = technique
    if kind is None:
        kind = _devastating_kind(outcome, health_before, config)
    if kind is None:
        return
    _deliver_earned_spectacle(
        participant,
        kind=kind,
        display_name=technique.name,
        success_level=success_level,
        technique=cast_technique,
        audience=audience,
    )


def _maybe_apply_spectacle_for_blast(
    participant: CombatParticipant,
    display_name: str,
    outcome: ActionOutcome,
    health_before: dict[int, int],
) -> None:
    """A blast no cast carried (a set-off volatile object) can still be devastating (#4154).

    The same test a cast's damage faces (``is_devastating`` over the action's opponent
    damage), without the cast-only kinds: there is no technique to be an ultimate or a
    critical one.
    """
    from world.combat.models import SpectacleConfig  # noqa: PLC0415

    kind = _devastating_kind(outcome, health_before, SpectacleConfig.load())
    if kind is None:
        return
    _deliver_earned_spectacle(
        participant, kind=kind, display_name=display_name, success_level=0, technique=None
    )


def _devastating_kind(
    outcome: ActionOutcome, health_before: dict[int, int], config: SpectacleConfig
) -> str | None:
    """``DEVASTATING_ACTION`` when the action's damage removed enough enemy health."""
    from world.combat.spectacle import is_devastating  # noqa: PLC0415

    damage = _opponent_damage_totals(outcome)
    if is_devastating(damage_by_opponent=damage, health_before=health_before, config=config):
        return SpectacleKind.DEVASTATING_ACTION
    return None


def _deliver_earned_spectacle(  # noqa: PLR0913 - one display's facts
    participant: CombatParticipant,
    *,
    kind: str,
    display_name: str,
    success_level: int,
    technique: Technique | None,
    audience: CastAudience | None = None,
) -> None:
    """Shake the witnesses for an earned display and post its lines."""
    from world.combat.spectacle import apply_spectacle, deliver_spectacle  # noqa: PLC0415

    result = apply_spectacle(
        encounter=participant.encounter,
        caster_sheet=participant.character_sheet,
        kind=kind,
        display_name=display_name,
        success_level=success_level,
        technique=technique,
        audience=audience,
    )
    deliver_spectacle(participant.encounter, result, audience=audience)
