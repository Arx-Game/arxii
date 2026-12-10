"""The roll a lesson makes after its unlock, and the development points it awards (#4456).

A weaving lesson and a taught Gift unlock charge a fixed XP price (ADR-0053). After the unlock
is written they roll one learning check. The result reads ``LessonOutcomeAward`` and sets how
many development points go to the skills staff mapped to that kind of lesson
(``MagicActivity.THREAD_WEAVING`` or ``GIFT_LEARNING``). The roll never touches the XP price.
Technique training is the model: the same check type, the same teacher help. It is not the
same table, because a lesson invests no action points for a multiplier to scale. Nothing here
names a skill.
"""

from __future__ import annotations

from decimal import ROUND_FLOOR, Decimal
from typing import TYPE_CHECKING

from world.checks.models import CheckType
from world.checks.outcome_tiers import nearest_tier_row
from world.checks.services import compute_check_rating, difficulty_points, perform_check
from world.checks.types import ExtraTraitTerm
from world.magic.constants import MagicActivity
from world.magic.models import LessonOutcomeAward
from world.magic.services.gift_acquisition import get_gift_acquisition_config
from world.magic.services.magic_skills import activity_skill_terms
from world.magic.services.technique_training import TECHNIQUE_TRAINING_CHECK_TYPE_NAME
from world.magic.types.training import (
    NO_LESSON_BONUS,
    LessonBonus,
    LessonSkillPoints,
)
from world.progression.services.awards import award_development_points
from world.progression.types import DevelopmentSource, ProgressionReason

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.roster.models import RosterTenure


def _split_points(
    points: int, terms: tuple[ExtraTraitTerm, ...]
) -> list[tuple[ExtraTraitTerm, int]]:
    """``points`` shared out across the mapped skills by weight, summing to exactly ``points``.

    Each skill gets its weight's share rounded down. The heaviest skill (the lowest row
    among equals) takes the leftover. An empty result when the weights add to nothing.
    """
    ordered = sorted(terms, key=lambda term: (-term.weight, term.trait.pk))
    total_weight = sum((term.weight for term in ordered), Decimal(0))
    if total_weight <= 0:
        return []
    shares = [
        int((Decimal(points) * term.weight / total_weight).to_integral_value(ROUND_FLOOR))
        for term in ordered
    ]
    shares[0] += points - sum(shares)
    return list(zip(ordered, shares, strict=True))


def _roll_terms(
    check_type: CheckType, terms: tuple[ExtraTraitTerm, ...]
) -> tuple[ExtraTraitTerm, ...]:
    """``terms`` less what ``check_type`` already weights, so no skill counts twice in the roll.

    The roll adds a mapped skill on top of the check type's own rows. A skill the check type
    also weights keeps the larger of the two weights: the extra term carries only the part of the
    mapped weight above the check type's, and none when the check type's weight is as large.
    The points still go to the mapped skills by their mapped weights, so this changes only the roll.
    """
    own: dict[int, Decimal] = {}
    for trait_id, weight in check_type.traits.values_list("trait_id", "weight"):  # type: ignore[attr-defined]
        own[trait_id] = own.get(trait_id, Decimal(0)) + weight
    rolled = []
    for term in terms:
        extra = term.weight - own.get(term.trait.pk, Decimal(0))
        if extra > 0:
            rolled.append(ExtraTraitTerm(trait=term.trait, weight=extra))
    return tuple(rolled)


def _teacher_help(
    teacher: RosterTenure | None,
    check_type: CheckType,
    terms: tuple[ExtraTraitTerm, ...],
    divisor: int,
) -> int:
    """How far the teacher's own rating lowers the difficulty; 0 with no teacher on a sheet."""
    if teacher is None or teacher.character is None:
        return 0
    return compute_check_rating(teacher.character, check_type, extra_traits=terms) // divisor


def award_lesson_bonus(
    learner: CharacterSheet,
    activity: MagicActivity,
    *,
    teacher: RosterTenure | None,
    label: str,
) -> LessonBonus:
    """Roll a lesson's check and award its bonus development points (#4456).

    Rolls nothing and awards nothing when staff mapped no skill to ``activity``, when there is
    no teacher (a Gift unlock bought alone is not a lesson), or when the "Technique Training"
    check type is not authored. Otherwise the roll is that check type with the mapped skills
    as its terms against ``GiftAcquisitionConfig.lesson_difficulty_level``, lowered by the
    teacher's rating over ``training_teacher_skill_divisor``. The tier's
    ``LessonOutcomeAward`` row sets the points (none when it has no row), split across the
    mapped skills by weight. The roll passes no effort level, so it develops nothing itself.
    A mapped skill the check type also weights counts once, at the larger of the two weights
    (``_roll_terms``); the Required content dashboard still lists such check types, because
    that weight is then the check type's, not the mapping's.
    Points go through ``award_development_points``, so the learner's rate modifiers apply.
    ``label`` names the lesson on each ``DevelopmentTransaction``.
    """
    terms = activity_skill_terms(activity)
    if not terms or teacher is None:
        return NO_LESSON_BONUS
    check_type = CheckType.objects.filter(name=TECHNIQUE_TRAINING_CHECK_TYPE_NAME).first()
    if check_type is None:
        return NO_LESSON_BONUS

    roll_terms = _roll_terms(check_type, terms)
    config = get_gift_acquisition_config()
    difficulty = difficulty_points(config.lesson_difficulty_level) - _teacher_help(
        teacher, check_type, roll_terms, config.training_teacher_skill_divisor
    )
    result = perform_check(
        learner.character,
        check_type=check_type,
        target_difficulty=max(0, difficulty),
        extra_traits=roll_terms,
    )
    outcome = result.outcome
    if outcome is None:
        return NO_LESSON_BONUS
    award = nearest_tier_row(LessonOutcomeAward.objects.all(), outcome)
    points = award.bonus_development_points if award is not None else 0
    gained: list[LessonSkillPoints] = []
    for term, share in _split_points(points, terms):
        if share <= 0:
            continue
        transaction = award_development_points(
            learner,
            term.trait,
            DevelopmentSource.TRAINING,
            share,
            reason=ProgressionReason.SYSTEM_AWARD,
            description=label,
        )
        gained.append(LessonSkillPoints(skill_name=term.trait.name, points=transaction.amount))
    return LessonBonus(outcome_name=outcome.name, skill_points=tuple(gained))


def lesson_bonus_clause(bonus: LessonBonus) -> str:
    """The plain sentence telling a player what their lesson's roll gave, or "".

    "Weaving gains 12 development points." One clause for each skill that
    gained, joined as a list. Empty when nothing was awarded, so a lesson with nothing
    configured reads exactly as it did.
    """
    if not bonus.skill_points:
        return ""
    parts = [
        f"{entry.skill_name} gains {entry.points} development "
        f"{'point' if entry.points == 1 else 'points'}"
        for entry in bonus.skill_points
    ]
    joined = parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"
    return f"{joined}."
