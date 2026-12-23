"""Effective intensity for a technique or clash."""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.combat.models import CombatParticipant, CombatRoundAction
from world.combat.types import CombatTechniqueResolution, CombatTechniqueResult
from world.magic.constants import EffectKind

if TYPE_CHECKING:
    from world.checks.types import ModifierContribution
    from world.magic.models import Technique
    from world.magic.types.magic_skills import CastCheck


def _sum_active_flat_bonuses(
    participant: CombatParticipant,
    *,
    technique: Technique,
    cast_check: CastCheck | None,
) -> int:
    """What this round's committed pulls and the vow's attack bonuses add, as points, to one
    use of ``technique`` (#5424).

    A pull's boost reaches only the uses its threads relate to (#5066): the pull terms are
    matched against this use by the test that decided what could be pulled, and read as level
    terms at the holder's width (``pull_roll_points``). The vow's sized ATTACK bonuses count
    on a use that is an attack aimed at an opponent (``is_attack_on_opponent``), read as level
    terms at the holder's width (``covenant_roll_points``) since the modifier seam adds them as
    nothing.
    """
    from world.checks.constants import LevelTarget  # noqa: PLC0415
    from world.combat.pull_helpers import pull_roll_points  # noqa: PLC0415
    from world.mechanics.level_terms import covenant_roll_points  # noqa: PLC0415

    points = pull_roll_points(participant, technique=technique, cast_check=cast_check)
    action = CombatRoundAction.objects.filter(
        participant=participant, round_number=participant.encounter.round_number
    ).first()
    if action is not None and is_attack_on_opponent(action):
        points += covenant_roll_points(participant.character_sheet, target=LevelTarget.ATTACK)
    return points


def compute_intensity_for_clash(
    participant: CombatParticipant,
    action: CombatRoundAction,
) -> int:
    """Return technique.intensity + related INTENSITY_BUMP pull bonuses for the clash floor gate.

    Used exclusively to gate the clash-open check (intensity_floor). Only pull effects
    whose threads relate to this action's technique count (#5066). Future
    intensity-ramp contributions (conditions, items, environment) can be added
    here and they will tighten the floor automatically.
    """
    from world.combat.pull_helpers import round_pull_bonus  # noqa: PLC0415
    from world.magic.services.magic_skills import resolve_cast_check  # noqa: PLC0415

    technique = action.focused_action
    if technique is None:
        return 0
    character = participant.character_sheet.character
    if not character.combat_pulls.active_for_encounter(participant.encounter):
        return technique.intensity  # no pull this round: no cast check to resolve
    pull_bonus = round_pull_bonus(
        participant,
        kind=EffectKind.INTENSITY_BUMP,
        technique_id=technique.pk,
        cast_check=resolve_cast_check(participant.character_sheet.character, technique),
    )
    return technique.intensity + pull_bonus


# ---------------------------------------------------------------------------
# Misses build intensity, and intensity adds to hit (#4858)
# ---------------------------------------------------------------------------


def is_attack_on_opponent(action: CombatRoundAction) -> bool:
    """Whether ``action``'s roll is an attack aimed at an opponent (#4858).

    Intensity helps attacks only: the to-hit bonus and the miss surge both ask this. A
    Strike, a technique or charge at an opponent, and a joust pass are attacks, and so is
    a cast at a volatile object (#4154: its blast catches the enemies at the object's
    spot); a heal, a ward, a buff, or a cast at oneself or an ally is not.
    """
    from world.combat.constants import CombatManeuver  # noqa: PLC0415

    return (
        action.focused_opponent_target_id is not None
        or action.volatile_object_target_id is not None
        or action.maneuver == CombatManeuver.JOUST
    )


def intensity_points(participant: CombatParticipant) -> int:
    """What her engagement intensity is worth on one roll, and in a hit's damage or a heal
    (``fight_intensity_level_terms``, #5671): the points per point of intensity times her
    intensity, never below 0 (``intensity_modifier`` on her COMBAT engagement for this
    encounter, the one a miss raises, ``combat_engagement_of``).

    The rate is the maneuver effect catalog's "Intensity: to hit per point" (its base plus
    modifiers scoped to that effect alone; a broad to-hit modifier is a flat bonus, not a rate).
    """
    from world.combat.dig_deep import combat_engagement_of  # noqa: PLC0415
    from world.mechanics.constants import ManeuverEffectKey  # noqa: PLC0415
    from world.mechanics.effect_targets import effect_modifier_total  # noqa: PLC0415
    from world.mechanics.maneuver_effects import get_maneuver_effect  # noqa: PLC0415

    engagement = combat_engagement_of(participant)
    intensity = engagement.intensity_modifier if engagement is not None else 0
    if intensity <= 0:
        return 0
    key = ManeuverEffectKey.INTENSITY_TO_HIT
    per_point = max(
        0,
        get_maneuver_effect(key).base_value
        + effect_modifier_total(participant.character_sheet, key, kind_wide=False),
    )
    return intensity * per_point


def intensity_to_hit_contribution(
    participant: CombatParticipant, action: CombatRoundAction
) -> ModifierContribution | None:
    """What the attacker's engagement intensity adds to an attack roll, or None.

    Only an attack aimed at an opponent (``is_attack_on_opponent``) gains it. Each point
    of ``intensity_modifier`` on her COMBAT engagement for this encounter adds "Intensity: to hit
    per point". Nothing at 0 or below.
    """
    if not is_attack_on_opponent(action):
        return None
    return _intensity_contribution(intensity_points(participant))


def intensity_defense_contribution(participant: CombatParticipant) -> ModifierContribution | None:
    """What her engagement intensity adds to a defense roll and to a toughness roll, or None.

    Fight intensity boosts defense as it boosts attacks (#5424, ruling 42), at the same rate
    per point (``intensity_points``). An NPC's defense never ramps.
    """
    return _intensity_contribution(intensity_points(participant))


def _intensity_contribution(points: int) -> ModifierContribution | None:
    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415
    from world.checks.types import ModifierContribution  # noqa: PLC0415
    from world.combat.constants import INTENSITY_MODIFIER_LABEL  # noqa: PLC0415

    if points <= 0:
        return None
    return ModifierContribution(
        source_kind=ModifierSourceKind.CHARACTER,
        source_label=INTENSITY_MODIFIER_LABEL,
        value=points,
    )


def cast_missed(combat_result: CombatTechniqueResult | CombatTechniqueResolution | None) -> bool:
    """Whether the cast's attack roll missed: it failed (success level below 1).

    A cast with no attack roll (a pipeline that did not run, or one that rolled none) did
    not miss, so what rides on a landed attack or a successful cast still applies to it.
    """
    if not isinstance(combat_result, CombatTechniqueResult):
        return False
    use = combat_result.technique_use_result
    check = use.resolution_result.check_result if use.resolution_result else None
    if check is None:
        return False
    return is_miss(check.success_level)


def is_miss(success_level: int | None) -> bool:
    """Whether an attack's hit roll missed: it failed (success level below 1).

    Read off the roll alone, never the damage table, so an empty damage-multiplier table
    does not turn every roll into a miss.
    """
    return (success_level or 0) < 1


def record_miss_intensity(participant: CombatParticipant) -> None:
    """A missed attack raises the attacker's intensity (#4858), once a round.

    The amount is "Miss: intensity gained" (the maneuver effect catalog, with her
    modifiers). Written through ``apply_dramatic_surge``, the one intensity seam: a MISSED
    surge for this round, with no room line. Nothing without a combat engagement here.
    """
    from world.combat.constants import SurgeTriggerKind  # noqa: PLC0415
    from world.combat.escalation import apply_dramatic_surge  # noqa: PLC0415
    from world.mechanics.constants import ManeuverEffectKey  # noqa: PLC0415
    from world.mechanics.effect_targets import effect_value  # noqa: PLC0415

    amount = effect_value(participant.character_sheet, ManeuverEffectKey.MISS_INTENSITY)
    if amount <= 0:
        return
    encounter = participant.encounter
    apply_dramatic_surge(
        encounter=encounter,
        participant=participant,
        amount=amount,
        trigger_kind=SurgeTriggerKind.MISSED,
        repeat_round=encounter.round_number,
        narrate=False,
        cause="A missed attack.",
    )
