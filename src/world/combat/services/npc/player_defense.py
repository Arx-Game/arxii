"""A player's defense against an NPC blow, in levels (#5424).

An NPC never rolls (``damage_level.npc_damage_level``). The defender makes the rolls:

1. **The defense roll.** Success or better avoids the hit. Missing by one step counts as an NPC
   Success and missing by two or more as an NPC crit (``npc_attack_grade``).
2. **The toughness roll.** A hit that lands is met by the defender's own impact roll, a toughness
   roll against the blow's damage level on the toughness lane. The NPC's grade caps it
   (``toughness_ceiling``: an NPC Success caps it at Success, an NPC crit at Partial Success),
   and the capped grade then takes ``impact_share`` of a level off the blow, the way an
   attacker's impact roll adds one.
3. **The barrier.** A barrier defender's defense roll does not avoid the hit. A critical roll
   deflects it free; any other result lets her pool absorb the blow, and a share of what it
   absorbs, set by the roll, leaks (``resolve_barrier_hit``). What gets through meets the flat
   share of mitigation.

The vow's defense bonuses and pulls are modifiers on the defense roll and fight intensity is a
modifier on both rolls (``roll_boost_contributions``), each read at the defender's own level width.
Her toughness boosts and worn armor set her toughness level, which sets how much of the blow
that lands is mitigated, so each is counted once.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING

from world.checks.constants import CRITICAL_SUCCESS_TIER_MIN_LEVEL, LevelTarget
from world.checks.types import ModifierBreakdown, ModifierContribution
from world.combat import services as _svc
from world.combat.constants import DEFENSE_AVOIDS_HIT_LEVEL
from world.combat.services.damage.blow import FightHarm
from world.combat.services.reactions import dodge_roll_active
from world.covenants.constants import DefenseStyle
from world.covenants.defense import barrier_answered, defense_style_for

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from decimal import Decimal

    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.checks.types import CheckResult, ExtraTraitTerm
    from world.combat.models import CombatOpponentAction, CombatParticipant
    from world.conditions.models import ConditionInstance, DamageType


@dataclass(frozen=True)
class LandedBlow:
    """What an NPC blow comes to on a defender: the harm to deal, and whether a barrier
    deflected it."""

    harm: FightHarm
    final_damage: int
    deflected: bool = False


def npc_attack_grade(defense_success_level: int) -> int | None:
    """The grade an NPC's attack counts as against a defense roll of ``defense_success_level``.

    None when the roll avoids the hit. Missing by one step counts as an NPC Success (1), and
    by two or more as an NPC crit (the lowest critical level).
    """
    if defense_success_level >= DEFENSE_AVOIDS_HIT_LEVEL:
        return None
    if defense_success_level == DEFENSE_AVOIDS_HIT_LEVEL - 1:
        return 1
    return CRITICAL_SUCCESS_TIER_MIN_LEVEL


def barrier_pool_for(character: ObjectDB) -> ConditionInstance | None:  # noqa: OBJECTDB_PARAM - the defender's own character object, as barrier_pool_instance takes it
    """The defender's live barrier pool when her style is the barrier, else None."""
    if defense_style_for(character).style != DefenseStyle.BARRIER:
        return None
    from world.magic.services.effect_handlers import barrier_pool_instance  # noqa: PLC0415

    pool = barrier_pool_instance(character)
    if pool is None or not pool.absorb_remaining:
        return None
    return pool


def roll_boost_contributions(
    participant: CombatParticipant,
    check_type: CheckType,
    *,
    target: str,
    damage_type: DamageType | None,
) -> list[ModifierContribution]:
    """What boosts add to one of her defending rolls, each as a labelled point line (#5424).

    ``target`` is ``LevelTarget.DEFENSE`` (the defense roll) or ``LevelTarget.TOUGHNESS`` (the
    toughness roll). The defense roll's lines are the vow's role and level bonuses and the
    round's pulls, each term of ``collect_level_terms`` read at her own level width. Both rolls
    add her fight intensity (``intensity_defense_contribution``). Her toughness boosts and worn
    armor are not lines on the toughness roll: they set her toughness level, which sets the
    blow's mitigation (``toughness_level``), so counting them on the roll as well would count
    each twice. The pull is matched against the use the roll is
    (``strike_pull_use``: the traits it rolls and the combat style's skill while it counts).
    """
    from world.checks.levels import levels_to_points  # noqa: PLC0415
    from world.combat.pull_helpers import strike_pull_use  # noqa: PLC0415
    from world.combat.services.techniques.intensity import (  # noqa: PLC0415
        intensity_defense_contribution,
    )
    from world.mechanics.level_terms import (  # noqa: PLC0415
        LevelTermContext,
        collect_level_terms,
        holder_level_of,
    )

    sheet = participant.character_sheet
    holder_level = holder_level_of(sheet)
    context = LevelTermContext(
        encounter=participant.encounter,
        damage_type=damage_type,
        pull_use=strike_pull_use(participant, check_type=check_type),
    )
    contributions: list[ModifierContribution | None] = []
    if target == LevelTarget.DEFENSE:
        contributions = [
            ModifierContribution(
                source_kind=term.source_kind,
                source_label=term.label,
                value=levels_to_points(term.levels, holder_level=holder_level),
            )
            for term in collect_level_terms(sheet, target=target, context=context)
        ]
    intensity = intensity_defense_contribution(participant)
    if intensity is not None:
        contributions.append(intensity)
    return [line for line in contributions if line is not None and line.value]


def toughness_modifiers_total(
    breakdown: ModifierBreakdown,
    defense_contributions: list[ModifierContribution],
    toughness_contributions: list[ModifierContribution],
) -> int:
    """The modifier points of the toughness roll: the defense roll's gathered lines with the
    ones that belong to the defense roll alone taken out and the toughness lines put in, so
    every other source (bonds, wind, edges, conditions) counts once on each roll and the taper
    is worked over the lines this roll really holds."""
    own = [
        line
        for line in breakdown.contributions
        if all(line is not defense for defense in defense_contributions)
    ]
    return ModifierBreakdown(
        contributions=[*own, *toughness_contributions], tapers=breakdown.tapers
    ).extra_modifiers_total


def no_landed_blow(opponent_action: CombatOpponentAction, *, deflected: bool = False) -> LandedBlow:
    """An NPC attack that did nothing: cancelled, evaded, deflected or fully absorbed."""
    harm = FightHarm(
        amount=0,
        damage_type=opponent_action.threat_entry.damage_type,
        cause=opponent_action.opponent.objectdb,
    )
    return LandedBlow(harm=harm, final_damage=0, deflected=deflected)


@contextlib.contextmanager
def _defended(*, behind_barrier: bool) -> Iterator[None]:
    """Mark the enclosed blow as already met by her dodge roll and, with one up, her barrier."""
    answered = barrier_answered() if behind_barrier else contextlib.nullcontext()
    with dodge_roll_active(), answered:
        yield


def _defended_levels(  # noqa: PLR0913 - one blow and every roll that answers it
    opponent_action: CombatOpponentAction,
    participant: CombatParticipant,
    check_type: CheckType | None,
    *,
    npc_grade: int | None,
    toughness_modifiers: int,
    style_traits: tuple[ExtraTraitTerm, ...],
    perform_check_fn: Callable[..., CheckResult] | None,
) -> Decimal:
    """The levels of a blow the defender's toughness answers, rolled and held to the ceiling
    the NPC's grade lets her roll. A flat blow (no check authored) is held at that ceiling."""
    from world.checks.services import cap_check_outcome  # noqa: PLC0415
    from world.combat.services.damage_level import (  # noqa: PLC0415
        impact_share,
        npc_damage_level,
        toughness_ceiling,
        toughness_difficulty_points,
    )
    from world.combat.stat_mapping import DEFENSE_STAT  # noqa: PLC0415

    ceiling = toughness_ceiling(npc_grade or 0)
    if check_type is None or perform_check_fn is None:
        return impact_share(ceiling or 0)
    entry = opponent_action.threat_entry
    toughness_roll = perform_check_fn(
        participant.character_sheet.character,
        check_type,
        target_difficulty=toughness_difficulty_points(
            npc_damage_level(opponent_action.opponent, entry).total
        ),
        extra_modifiers=toughness_modifiers,
        stat_override=DEFENSE_STAT,
        extra_traits=style_traits,
    )
    if ceiling is not None:
        toughness_roll = cap_check_outcome(toughness_roll, ceiling)
    return impact_share(toughness_roll.success_level or 0)


def land_npc_blow(  # noqa: PLR0913 - one blow and every roll that answers it
    opponent_action: CombatOpponentAction,
    participant: CombatParticipant,
    check_type: CheckType | None,
    *,
    defense_success_level: int,
    npc_grade: int | None,
    barrier: ConditionInstance | None,
    is_area: bool,
    toughness_modifiers: int = 0,
    style_traits: tuple[ExtraTraitTerm, ...] = (),
    perform_check_fn: Callable[..., CheckResult] | None = None,
) -> LandedBlow:
    """A blow that was not avoided: the defender's toughness roll, her barrier, and the damage.

    ``npc_grade`` is what the miss margin made the NPC's attack (None for a barrier defender
    whose Success or better did not avoid it), and caps her toughness roll. ``is_area`` says
    the blow reaches a place or several targets, which cover and interception read.

    ``check_type`` None is a flat blow, an entry with no defense check authored: nothing is
    rolled for her toughness either, and she is held to the best its grade lets her roll (the
    ceiling), so a flat blow lands exactly as the same blow does against a defender whose roll
    came out at that ceiling, whatever share staff author for it.
    """
    from world.combat.services.damage.form_resistance import blow_form_shift  # noqa: PLC0415
    from world.combat.services.damage_level import npc_blow  # noqa: PLC0415
    from world.conditions.services import scaled_outgoing_damage  # noqa: PLC0415
    from world.magic.services.effect_handlers import resolve_barrier_hit  # noqa: PLC0415

    entry = opponent_action.threat_entry
    opponent = opponent_action.opponent
    sheet = participant.character_sheet
    if barrier is not None and defense_success_level >= CRITICAL_SUCCESS_TIER_MIN_LEVEL:
        return no_landed_blow(opponent_action, deflected=True)  # free: no damage, no anima

    defended_levels = _defended_levels(
        opponent_action,
        participant,
        check_type,
        npc_grade=npc_grade,
        toughness_modifiers=toughness_modifiers,
        style_traits=style_traits,
        perform_check_fn=perform_check_fn,
    )
    blow = npc_blow(
        opponent,
        entry,
        sheet,
        damage_scale=opponent_action.damage_scale,
        defended_levels=defended_levels,
    )
    hit = None
    if barrier is not None:
        # The attacker's own damage-dealt rows (#4742): a smoke-form NPC's steel barely lands.
        incoming = scaled_outgoing_damage(opponent.objectdb, blow.unmitigated, entry.damage_type)
        hit = resolve_barrier_hit(barrier, incoming, defense_success_level=defense_success_level)
        if hit.through <= 0:
            return no_landed_blow(opponent_action)
    # A blow that reaches her is the one her forms soften: each is cast as it lands, and the
    # resistance it did not soften comes back into her toughness (#5066 decision 18).
    form_shift = blow_form_shift(participant, entry.damage_type)
    if form_shift:
        blow = npc_blow(
            opponent,
            entry,
            sheet,
            damage_scale=opponent_action.damage_scale,
            defended_levels=defended_levels,
            resistance_shift=form_shift,
        )
    if hit is None:
        amount = scaled_outgoing_damage(opponent.objectdb, blow.damage, entry.damage_type)
    else:
        amount = blow.mitigate(hit.through)
    if amount <= 0:
        return no_landed_blow(opponent_action)

    defended = partial(_defended, behind_barrier=barrier is not None)
    with defended():
        harm = _svc.blow_at(
            participant,
            amount,
            damage_type=entry.damage_type,
            source=opponent,
            source_character=opponent.objectdb,
            on_hit_pool=entry.on_hit_consequence_pool,
            delivery=entry.delivery,
            is_area=is_area,
            mitigation_ratio=blow.unmitigated_ratio,
            reacting=defended,
        )
    return LandedBlow(harm=harm, final_damage=amount)
