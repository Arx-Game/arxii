"""A PC's defense roll against an NPC blow, recorded and laid out as rows (#4884).

``resolve_npc_attack`` records the defender's roll as one ``ConsequenceOutcome`` on the NPC
action's Narrator ACTION interaction (``create_npc_action_interaction``, the anchor the
survivability rolls already use), for the defender's own character. Everything the
breakdown names is kept at roll time: who the blow came from, the defense skill's rating,
the combat style's name, skill rating or lapse reason, and its armor share. A later change
to the character, the style or the opponent never rewrites the record.

The breakdown follows demo screen 5, "Defending in plate": a heading naming the attacker,
the defense skill and its rating, the style skill (or the style struck through with the
reason it lapsed), "Armor, N% effective" with "the style's armor share" when the defender has a
style, then the result. A barrier's re-roll of the same check is not recorded: one roll,
one row.

A row is a defense roll when its ``combat_roll_kind`` is ``DEFENSE``; a Strike's rows are
``HIT`` and ``DAMAGE``, so this builder and ``strike_roll_breakdowns`` never claim the same
row.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from world.checks.constants import CombatRollKind

#: The row an automatic dodge's bonus shows as on the defense roll.
DODGE_LABEL = "Dodge"

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from world.checks.models import CheckType
    from world.checks.outcome_models import ConsequenceOutcome
    from world.checks.types import CheckResult, ModifierBreakdown, RollBreakdown
    from world.combat.models import CombatParticipant
    from world.covenants.style_fit import StyleFit
    from world.scenes.models import Interaction


def defense_result_line(result: CheckResult, damage: int) -> str:
    """The defense roll's result line: the outcome the roll got, then what landed.

    "Partial Success, 8 damage", "Critical Success, no damage". A roll with no recorded
    outcome (a stand-in result) is named by the canonical outcome for its success level.
    """
    from world.traits.constants import CANONICAL_OUTCOME_LEVELS  # noqa: PLC0415
    from world.traits.models import CheckOutcome  # noqa: PLC0415

    outcome = result.outcome
    if isinstance(outcome, CheckOutcome):
        name = outcome.name
    else:
        level = result.success_level or 0
        name = next(
            (label for label, at in CANONICAL_OUTCOME_LEVELS.items() if at == level),
            "Defense roll",
        )
    landed = f"{damage} damage" if damage > 0 else "no damage"
    return f"{name}, {landed}"


def _defense_skill_rating(participant: CombatParticipant, check_type: CheckType) -> int | None:
    """The defender's rating in the skill ``check_type`` weights, now; None with no skill."""
    from world.combat.services.declarations.strike import strike_check_traits  # noqa: PLC0415
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415

    skill, _stats = strike_check_traits({check_type.pk})[check_type.pk]
    if skill is None:
        return None
    return (
        CharacterTraitValue.objects.filter(character=participant.character_sheet, trait__name=skill)
        .values_list("value", flat=True)
        .first()
    ) or 0


def _style_skill_rating(participant: CombatParticipant, style_fit: StyleFit) -> int | None:
    from world.traits.models import CharacterTraitValue  # noqa: PLC0415

    if not style_fit.counts:
        return None
    return (
        CharacterTraitValue.objects.filter(
            character=participant.character_sheet, trait_id=style_fit.style.skill.pk
        )
        .values_list("value", flat=True)
        .first()
    ) or 0


def record_defense_roll(  # noqa: PLR0913 - one record, its parts
    participant: CombatParticipant,
    damage: int,
    *,
    attacker_name: str,
    check_type: CheckType,
    breakdown: ModifierBreakdown,
    style_fit: StyleFit,
    row: Callable[[], Interaction],
    combat_round: int,
    check_result: CheckResult,
    dodge_modifier: int = 0,
    dodge_line: str = "",
    dodge_roll: CheckResult | None = None,
) -> ConsequenceOutcome:
    """Record ``participant``'s defense roll on the NPC action's Interaction, which ``row`` returns.

    ``damage`` is what landed, for the result line (``defense_result_line``).
    ``dodge_modifier`` is what an automatic dodge added to the roll (its strength less the
    reaction penalty); it is recorded as a "Dodge" contribution, so the card shows what
    the dice used. ``dodge_line`` labels it with what answered: the strength it gave and the
    anima and Soulfray it cost (#5066). ``dodge_roll`` is a technique dodge's own roll; it is
    recorded on the same Interaction first, so the feed row reads two check lines,
    the dodge and then the defense.
    """
    from dataclasses import replace  # noqa: PLC0415

    from world.checks.constants import ModifierSourceKind  # noqa: PLC0415
    from world.checks.services import record_consequence_outcome  # noqa: PLC0415
    from world.checks.types import ModifierContribution, RollSnapshot  # noqa: PLC0415

    interaction = row()

    if dodge_modifier or dodge_line:
        breakdown = replace(
            breakdown,
            contributions=[
                *breakdown.contributions,
                ModifierContribution(
                    source_kind=ModifierSourceKind.CHARACTER,
                    source_label=dodge_line or DODGE_LABEL,
                    value=dodge_modifier,
                ),
            ],
        )

    style = style_fit.style
    has_style_term = style_fit.has_skill_term
    snapshot = RollSnapshot(
        weapon_label="",
        weapon_kind="",
        stat_label="",
        style_name=style.name if has_style_term else "",
        style_skill_rating=_style_skill_rating(participant, style_fit),
        style_lapse_note=style_fit.lapse_note if has_style_term else "",
        against_label=attacker_name,
        armor_share_tenths=style.armor_share_tenths if style is not None else None,
    )
    if dodge_roll is not None:
        from world.combat.interaction_services import combat_roll_recorder  # noqa: PLC0415

        combat_roll_recorder(participant.character_sheet, dodge_roll)(interaction)
    return record_consequence_outcome(
        participant.character_sheet,
        check_type,
        None,
        None,
        breakdown,
        combat_interaction=interaction,
        summary=defense_result_line(check_result, damage)[:255],
        skill_rating=_defense_skill_rating(participant, check_type),
        snapshot=snapshot,
        combat_round=combat_round,
        combat_roll_kind=CombatRollKind.DEFENSE,
        check_result=check_result,
    )


def defense_roll_breakdowns(outcomes: Sequence[ConsequenceOutcome]) -> dict[int, RollBreakdown]:
    """The rows of each defense roll among ``outcomes``, keyed by outcome pk.

    One query (the check types' skills) when any defense roll is present, none otherwise.
    """
    from world.checks.types import RollBreakdown, RollLine  # noqa: PLC0415
    from world.combat.services.declarations.strike import (  # noqa: PLC0415
        strike_check_traits,
        style_roll_line,
    )

    defenses = [o for o in outcomes if o.combat_roll_kind == CombatRollKind.DEFENSE]
    if not defenses:
        return {}
    traits = strike_check_traits({o.check_type_id for o in defenses})
    breakdowns: dict[int, RollBreakdown] = {}
    for o in defenses:
        skill, _stats = traits[o.check_type_id]
        lines: list[RollLine] = []
        if skill is not None:
            rating = str(o.skill_rating) if o.skill_rating is not None else ""
            lines.append(RollLine(skill, rating, "defense skill"))
        style_line = style_roll_line(o)
        if style_line is not None:
            lines.append(style_line)
        if o.armor_share_tenths is not None:
            label = f"Armor, {o.armor_share_tenths * 10}% effective"
            lines.append(RollLine(label, "", "the style's armor share"))
        breakdowns[o.pk] = RollBreakdown(
            heading=f"Defense against {o.against_label}" if o.against_label else "Defense roll",
            lines=lines,
            result=o.summary,
        )
    return breakdowns
