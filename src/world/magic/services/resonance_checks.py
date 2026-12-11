"""The bonus resonance check (#5308).

Every earned resonance gain rolls one check per affinity it pays, and every pull and
kindled cast rolls one for its worth. The check type is ``ResonanceGainConfig.bonus_check_type``;
the act's own stat replaces its stat and the affinity's skill is added. What the result is
worth comes from the staff table ``ResonanceCheckAward``. Nothing here names a skill: the skill
is reached only through ``Affinity.skill`` (ADR-4450).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING

from world.checks.models import CheckTypeTrait
from world.checks.outcome_tiers import nearest_tier_row
from world.checks.types import ExtraTraitTerm
from world.magic.models import Affinity, ResonanceCheckAward, ResonanceGainSourceStat
from world.magic.types.resonance_checks import NO_GAIN_BONUS, GainBonus
from world.traits.constants import TraitType

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckOutcome, CheckType
    from world.skills.models import Skill
    from world.traits.models import Trait

FULL_WORTH_PERCENT = 100


def active_affinity_skill(affinity: Affinity) -> Skill | None:
    """The skill of ``affinity`` when it has one and staff have not switched it off, else None.

    An inactive skill is off everywhere a magical roll names a skill, so the affinity's roll and
    the lines that name its skill both read it through here.
    """
    skill = affinity.skill
    return skill if skill is not None and skill.is_active else None


def affinity_skill_terms(affinity: Affinity) -> tuple[ExtraTraitTerm, ...]:
    """The affinity's skill as the one extra term a roll carries, or none (#5308).

    None when staff linked no skill to the affinity or the skill is inactive.
    """
    skill = active_affinity_skill(affinity)
    return (ExtraTraitTerm(trait=skill, weight=Decimal(1)),) if skill is not None else ()


def act_stat(check_type: CheckType, extra_traits: Sequence[ExtraTraitTerm] = ()) -> Trait | None:
    """The stat an act's own roll weighed most, or None when it weighed no stat.

    The STAT-type trait with the highest weight among the rows on ``check_type`` and the
    call-time terms the roll added (``extra_traits``); ties go to the lowest trait row.
    A magic check carries its Path's stats as terms and none on its check type (#5394), so
    a caller with a ``CastCheck`` passes its ``extra_traits``. The bonus check swaps this
    in for its own stat.
    """
    weighed = [
        (row.weight, row.trait)
        for row in CheckTypeTrait.objects.filter(check_type=check_type).select_related("trait")
        if row.trait.trait_type == TraitType.STAT
    ]
    weighed.extend(
        (term.weight, term.trait)
        for term in extra_traits
        if term.trait.trait_type == TraitType.STAT
    )
    if not weighed:
        return None
    return max(weighed, key=lambda pair: (pair[0], -pair[1].pk))[1]


def _source_stat(source: str) -> Trait | None:
    """The stat staff set for ``source`` when the act rolled none of its own, else None."""
    row = ResonanceGainSourceStat.objects.filter(source=source).select_related("stat").first()
    return row.stat if row is not None else None


def _roll_bonus_check(
    sheet: CharacterSheet,
    affinity: Affinity,
    *,
    stat: Trait | None,
    source: str | None,
) -> CheckOutcome | None:
    """Roll the configured bonus check once; None when it is not configured.

    The stat is ``stat`` when given, else the stat staff set for ``source``, else the check
    type's own. No effort level is passed, so the roll develops nothing.
    """
    from world.checks.services import difficulty_points, perform_check  # noqa: PLC0415
    from world.magic.services.gain import get_resonance_gain_config  # noqa: PLC0415

    cfg = get_resonance_gain_config()
    if cfg.bonus_check_type_id is None:
        return None
    if stat is None and source is not None:
        stat = _source_stat(source)
    result = perform_check(
        sheet.character,
        check_type=cfg.bonus_check_type,
        target_difficulty=difficulty_points(cfg.bonus_difficulty_level),
        stat_override=stat.name if stat is not None else None,
        extra_traits=affinity_skill_terms(affinity),
    )
    return result.outcome


def _award_for(outcome: CheckOutcome | None) -> ResonanceCheckAward | None:
    """The staff award row for ``outcome``'s tier, or None for no outcome or no row. A
    tier above Critical Success with no row reads the nearest lower success tier's (#5381)."""
    if outcome is None:
        return None
    return nearest_tier_row(ResonanceCheckAward.objects.all(), outcome)


def roll_gain_bonus(
    sheet: CharacterSheet,
    affinity: Affinity,
    *,
    source: str,
    stat: Trait | None = None,
) -> GainBonus:
    """Roll the bonus check for one earned gain in ``affinity`` and say what it adds.

    ``stat`` is the stat of the act's own roll; without it the stat staff set for ``source``
    is used. With no bonus check configured nothing rolls and the bonus is 0. A result with
    no award row adds 0.
    """
    outcome = _roll_bonus_check(sheet, affinity, stat=stat, source=source)
    if outcome is None:
        return NO_GAIN_BONUS
    award = _award_for(outcome)
    return GainBonus(outcome=outcome, percent=award.gain_bonus_percent if award else 0)


def roll_imbue_bonus(sheet: CharacterSheet, affinity: Affinity) -> GainBonus:
    """Roll the bonus check once for a Rite of Imbuing paid in affinity (#4456).

    Imbuing is not an act with a roll of its own, so the check keeps its own stat and adds
    the paying resonance's affinity skill. The result reads the same ``gain_bonus_percent``
    an earned gain does and only ever adds: a result with no award row adds 0, and with no
    bonus check configured nothing rolls.
    """
    outcome = _roll_bonus_check(sheet, affinity, stat=None, source=None)
    if outcome is None:
        return NO_GAIN_BONUS
    award = _award_for(outcome)
    return GainBonus(outcome=outcome, percent=award.gain_bonus_percent if award else 0)


def roll_spend_worth(
    sheet: CharacterSheet,
    affinity: Affinity,
    *,
    stat: Trait | None = None,
) -> int:
    """Roll the bonus check for one pull or kindled cast in ``affinity``; its worth in percent.

    The result is the awarded worth (100 with no award row), never below the affinity's own
    floor. With no bonus check configured nothing rolls and the worth is 100, with no floor.
    """
    outcome = _roll_bonus_check(sheet, affinity, stat=stat, source=None)
    if outcome is None:
        return FULL_WORTH_PERCENT
    award = _award_for(outcome)
    worth = award.spend_worth_percent if award else FULL_WORTH_PERCENT
    return max(worth, affinity.spend_worth_floor_percent)


def _check_name(affinity: Affinity) -> str:
    """What a player calls the bonus check: its active skill's name, else the affinity's own."""
    skill = active_affinity_skill(affinity)
    return skill.name if skill is not None else affinity.name


def gain_bonus_clause(affinity: Affinity, percent: int) -> str:
    """The plain sentence telling a player what their check added to a gain, or "".

    "Your Villainy check added 30 percent." names the affinity's skill while it is active and
    the affinity itself otherwise. Empty when the check added nothing, so a gain with nothing
    configured reads exactly as it did.
    """
    if percent <= 0:
        return ""
    return f"Your {_check_name(affinity)} check added {percent} percent."


def worth_clause(worth_by_affinity: Mapping[int, int]) -> str:
    """The plain sentence telling a player what their check made a pull worth, or "".

    One sentence per affinity whose worth was not 100 percent, named by the affinity's skill
    ("Your Villainy check made it worth 130 percent."). Empty when every worth is 100, so a
    pull with nothing configured reads exactly as it did.
    """
    changed = {
        pk: percent for pk, percent in worth_by_affinity.items() if percent != FULL_WORTH_PERCENT
    }
    if not changed:
        return ""
    affinities = Affinity.objects.filter(pk__in=changed).select_related("skill").order_by("pk")
    return " ".join(
        f"Your {_check_name(a)} check made it worth {changed[a.pk]} percent." for a in affinities
    )
