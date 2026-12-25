"""Service functions for the skills training system."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

from django.db import transaction
from django.db.models import Max, Sum

from world.action_points.models import ActionPointConfig, ActionPointPool
from world.classes.models import CharacterClassLevel
from world.progression.constants import DP_BASE_LEVEL
from world.progression.models.rewards import (
    DevelopmentPoints,
    DevelopmentTransaction,
)
from world.progression.services.dev_cost import cumulative_dp_for_level, dp_cost_for_step
from world.progression.types import DevelopmentSource, ProgressionReason
from world.relationships.helpers import get_relationship_tier
from world.relationships.services import standing_tie_ap
from world.roster.models import RosterEntry
from world.skills.mentoring import (
    ask_mentor,
    mentor_has_agreed,
    mentor_is_waiting,
    tell_mentor_student_left,
)
from world.skills.models import (
    CharacterSpecializationValue,
    Skill,
    SkillPointBudget,
    Specialization,
    TrainingAllocation,
)
from world.skills.types import SkillTrainingResult
from world.traits.models import (
    CharacterTraitChange,
    CharacterTraitValue,
    TraitCategory,
    TraitChangeSource,
    TraitType,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.magic.types.tradition_teaching import TeachingContext
    from world.scenes.models import Persona
    from world.traits.models import Trait

logger = logging.getLogger(__name__)

_UNSET = object()

# XP boundaries: skill values where advancement is blocked until XP purchase.
# Values ending in 9 within each decade represent mastery gates.
_XP_BOUNDARY_DIGIT = 9
_XP_BOUNDARY_MIN = 19
_XP_BOUNDARY_MAX = 49


def _get_path_level(character: ObjectDB) -> int:
    """Get the character's highest class level.

    Looks up all CharacterClassLevel rows for the character and returns the
    maximum ``level`` value. Defaults to 1 if the character has no class levels.

    Args:
        character: The character whose path level to look up.

    Returns:
        The highest class level, or 1 if none exist.
    """
    levels = CharacterClassLevel.objects.filter(character_id=character.pk)
    if not levels:
        return 1
    return max(entry.level for entry in levels)


def _bulk_path_levels(character_pks: set[int]) -> dict[int, int]:
    """Batch-fetch path levels for multiple characters in a single query.

    Args:
        character_pks: Set of character primary keys to look up.

    Returns:
        Dict mapping character PK to highest class level (default 1).
    """
    qs = (
        CharacterClassLevel.objects.filter(character_id__in=character_pks)
        .values("character_id")
        .annotate(max_level=Max("level"))
    )
    levels = {row["character_id"]: row["max_level"] for row in qs}
    return {pk: levels.get(pk, 1) for pk in character_pks}


def _get_skill_value(character: CharacterSheet, skill: Skill) -> int:
    """Look up a character's value for a given skill.

    Args:
        character: The character to look up.
        skill: The skill to query.

    Returns:
        The raw skill value, or 0 if the character has no value for this skill.
    """
    return skill_rating(character, skill)


def _get_spec_value(character: ObjectDB, specialization: Specialization) -> int:
    """Look up a character's value for a given specialization.

    Args:
        character: The character to look up.
        specialization: The specialization to query.

    Returns:
        The raw specialization value, or 0 if the character has no value for it.
    """
    try:
        return CharacterSpecializationValue.objects.get(
            character_id=character.pk, specialization=specialization
        ).value
    except CharacterSpecializationValue.DoesNotExist:
        return 0


def get_specialization_value(character: ObjectDB, specialization: Specialization) -> int:
    """A character's raw value for a specialization, 0 if unowned (#1688).

    The public read the check engine uses to fold a specialization into a roll. Public wrapper
    over ``_get_spec_value`` so callers outside the skills cron don't reach a private helper.
    """
    return _get_spec_value(character, specialization)


def has_specialization(
    character: ObjectDB, specialization: Specialization, *, minimum_value: int = 10
) -> bool:
    """Whether a character owns a specialization at ``minimum_value`` or better (#1688).

    Compared on the stored value, the one players see (#5091). Gates surfacing of
    spec-only options (e.g. the gossip option only appears at Gossip 10 or more).
    """
    return _get_spec_value(character, specialization) >= minimum_value


def _get_teaching_skill() -> Skill | None:
    """Look up the Teaching skill from the skill config.

    Returns:
        The Teaching Skill instance, or None if not configured.
    """
    budget = SkillPointBudget.get_active_budget()
    return budget.teaching_skill


def _get_teaching_value(
    mentor_character: ObjectDB,
    teaching_skill: Skill | None = _UNSET,  # type: ignore[assignment]
) -> int:
    """Look up the mentor's Teaching skill value.

    Args:
        mentor_character: The mentor character to look up.
        teaching_skill: Pre-fetched Teaching skill instance for batch use.
            Pass ``_UNSET`` (default) to look it up automatically.

    Returns:
        The mentor's Teaching skill value, or 0 if the Teaching skill does not
        exist or the mentor has no value for it.
    """
    if teaching_skill is _UNSET:
        teaching_skill = _get_teaching_skill()
    if teaching_skill is None:
        return 0
    return _get_skill_value(mentor_character, teaching_skill)


def calculate_training_development(
    allocation: TrainingAllocation,
    *,
    _teaching_skill: Skill | None = _UNSET,  # type: ignore[assignment]
    _path_levels: dict[int, int] | None = None,
) -> int:
    """Calculate development points earned from a training allocation.

    Formula::

        base_gain = 5 * AP_spent * path_level

        If a mentor who has agreed (a mentor who has not counts as none, #5326):
            mentor_skill_total = mentor_skill + teaching (+ parent if spec)
            student_skill_total = student_skill (+ parent if spec)
            ratio = mentor_skill_total / student_skill_total
            effective_AP = AP_spent + teaching
            mentor_bonus = effective_AP * ratio * (relationship_tier + 1)

        dev_points = base_gain + mentor_bonus

    Args:
        allocation: The TrainingAllocation record to calculate for.
        _teaching_skill: Pre-fetched Teaching skill for batch use (internal).
        _path_levels: Pre-built {character_pk: level} dict for batch use (internal).

    Returns:
        Development points as an integer (truncated).
    """
    character = allocation.character
    ap_spent = allocation.ap_amount

    if _path_levels is not None:
        path_level = _path_levels.get(character.pk, 1)
    else:
        path_level = _get_path_level(character)
    base_gain = 5 * ap_spent * path_level

    if not mentor_has_agreed(allocation):
        return base_gain

    mentor_character = allocation.mentor.character_sheet
    teaching = _get_teaching_value(mentor_character, teaching_skill=_teaching_skill)

    if allocation.specialization:
        # Specialization training: include parent skill in totals
        spec = allocation.specialization
        parent_skill = spec.parent_skill

        student_parent = _get_skill_value(character, parent_skill)
        student_spec = _get_spec_value(character, spec)
        student_total = student_parent + student_spec

        mentor_parent = _get_skill_value(mentor_character, parent_skill)
        mentor_spec = _get_spec_value(mentor_character, spec)
        mentor_total = mentor_parent + mentor_spec + teaching
    else:
        # Skill training
        skill = allocation.skill
        student_total = _get_skill_value(character, skill)
        mentor_total = _get_skill_value(mentor_character, skill) + teaching

    # Prevent division by zero
    if student_total == 0:
        student_total = 1

    effective_ap = ap_spent + teaching
    relationship_tier = get_relationship_tier(character, mentor_character, face_b=allocation.mentor)
    # Whole numbers, divided once at the end: a ratio held as a float lost a point (#5828).
    mentor_bonus = effective_ap * mentor_total * (relationship_tier + 1) // student_total

    return base_gain + mentor_bonus


def total_allocated_training_ap(character_id: int, exclude_pk: int | None = None) -> int:
    """Get total AP currently allocated across all training for a character.

    Public because ties spend from the same weekly purse and must count this total in
    their own budget check (``world.relationships.services.standing_weekly_ap``, #3957
    final review). Takes the id rather than the character: ``TrainingAllocation.character``
    is the ``CharacterSheet``, which shares ``ObjectDB``'s pk, so a caller holding either
    passes ``.pk`` and no row is fetched to ask the question.

    Args:
        character_id: pk of the character (or their sheet) whose allocations to sum.
        exclude_pk: Optional allocation PK to exclude from the total (used when
            validating an update).

    Returns:
        Total AP allocated, or 0 if none.
    """
    qs = TrainingAllocation.objects.filter(character_id=character_id)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    return qs.aggregate(total=Sum("ap_amount"))["total"] or 0


def remaining_weekly_training_ap(character_id: int) -> int:
    """What is left of the week's budget for training, after training and ties (#5828).

    The one read behind the training card, the serializer and the telnet list, so none of
    them offers action points that the server then refuses.
    """
    committed = total_allocated_training_ap(character_id) + standing_tie_ap(character_id)
    return max(0, ActionPointConfig.get_weekly_regen() - committed)


def _trains_without_a_mentor(student_sheet_id: int, mentor: Persona | None) -> bool:
    """Whether the allocation has no mentor, her own persona counting as none (#5326)."""
    return mentor is None or mentor.character_sheet_id == student_sheet_id


def _persona_pk(persona: Persona | None) -> int | None:
    """The persona's id, or None for no persona."""
    return None if persona is None else persona.pk


def _training_refusal(
    sheet: CharacterSheet,
    skill: Skill | Specialization,
    mentor: Persona | None,
) -> str | None:
    """The line that refuses naming this mentor on this training, or None (#5326).

    Naming a mentor only asks her, so nothing about her Tradition or rating is read here and
    the student learns nothing about the character she named. She is refused for no mentor on
    a Magic skill she may not teach herself, and for naming another character her own player
    plays (any skill). Builds a one-character teaching context, so a caller allocating one
    row asks once; the weekly run builds its own context for every row.
    """
    from world.magic.services.tradition_teaching import (  # noqa: PLC0415
        build_teaching_context,
        training_asking_refusal,
    )

    parent = skill.parent_skill if isinstance(skill, Specialization) else skill
    alone = _trains_without_a_mentor(sheet.pk, mentor)
    if alone and parent.category != TraitCategory.MAGIC:
        return None
    sheet_ids = {sheet.pk}
    if mentor is not None:
        sheet_ids.add(mentor.character_sheet_id)
    context = build_teaching_context(
        sheet_ids,
        lever_sheet_ids=[sheet.pk] if alone else [],
        player_sheet_ids=[] if alone else sheet_ids,
    )
    return training_asking_refusal(context, sheet, skill, mentor)


def create_training_allocation(
    character: ObjectDB,
    ap_amount: int,
    *,
    skill: Skill | None = None,
    specialization: Specialization | None = None,
    mentor: Persona | None = None,
) -> TrainingAllocation:
    """Create a new training allocation for a character.

    Args:
        character: The character to create the allocation for.
        ap_amount: Action points to allocate.
        skill: The skill to train (mutually exclusive with specialization).
        specialization: The specialization to train (mutually exclusive with skill).
        mentor: Optional mentor persona for the training. Naming one only asks her: the
            allocation is saved with ``mentor_accepted_at`` empty and the mentor's character
            is told (#5326). Nothing about the mentor is checked.

    Returns:
        The created TrainingAllocation instance.

    Raises:
        ValueError: If ap_amount is <= 0, this skill or specialization already has
            training, the character's standing allocations —
            training AND ties, which share one weekly purse (#3957) — would exceed the
            weekly AP budget, or the Tradition rule refuses naming this mentor: a Magic
            skill needs a mentor, unless a distinction lets her teach herself, and the
            mentor is never her own character or another character her player plays
            (#5326). The message is the refusal line.
    """
    if ap_amount <= 0:
        msg = "AP amount must be greater than 0."
        raise ValueError(msg)

    if TrainingAllocation.objects.filter(
        character_id=character.pk, skill=skill, specialization=specialization
    ).exists():
        msg = (
            f"You are already training {(skill or specialization).name}. "
            "Change that training instead."
        )
        raise ValueError(msg)

    refusal = _training_refusal(character.sheet_data, skill or specialization, mentor)
    if refusal is not None:
        raise ValueError(refusal)

    budget = ActionPointConfig.get_weekly_regen()
    current_total = total_allocated_training_ap(character.pk) + standing_tie_ap(character.pk)
    if current_total + ap_amount > budget:
        msg = (
            f"Total allocated AP ({current_total + ap_amount}) would exceed "
            f"weekly budget ({budget})."
        )
        raise ValueError(msg)

    _refuse_closed_mentor(character.sheet_data, mentor)

    allocation = TrainingAllocation.objects.create(
        character=character.sheet_data,
        skill=skill,
        specialization=specialization,
        mentor=mentor,
        ap_amount=ap_amount,
    )
    if mentor_is_waiting(allocation):
        ask_mentor(allocation)
    return allocation


def _refuse_closed_mentor(student: CharacterSheet, mentor: Persona | None) -> None:
    """A block or mute refuses naming a mentor, before anything is saved or said (#5846)."""
    from world.scenes.action_services import NOT_RECEPTIVE_REFUSAL  # noqa: PLC0415
    from world.scenes.block_services import closed_request_targets  # noqa: PLC0415

    if mentor is not None and closed_request_targets(
        sender_sheet=student, target_sheets=[mentor.character_sheet], flag=True
    ):
        raise ValueError(NOT_RECEPTIVE_REFUSAL.format(target=mentor.name))


def update_training_allocation(
    allocation: TrainingAllocation,
    *,
    ap_amount: int | None = None,
    mentor: Persona | None = _UNSET,  # type: ignore[assignment]
) -> TrainingAllocation:
    """Update an existing training allocation.

    Args:
        allocation: The allocation to update.
        ap_amount: New AP amount (if provided).
        mentor: New mentor persona, or None to remove mentor. Pass the sentinel
            ``_UNSET`` (default) to leave unchanged. A different mentor clears the
            agreement and asks the new one; the same mentor, or only the action points,
            keeps the agreement (#5326).

    Returns:
        The updated TrainingAllocation instance.

    Raises:
        ValueError: If ap_amount is <= 0, the character's standing allocations —
            training AND ties, which share one weekly purse (#3957) — would exceed the
            weekly AP budget, or the Tradition rule refuses naming this mentor as the
            allocation would stand after the update, clearing a mentor on a Magic skill
            included (#5326). Nothing is saved when it raises.
    """
    new_mentor = allocation.mentor if mentor is _UNSET else mentor
    refusal = _training_refusal(
        allocation.character, allocation.skill or allocation.specialization, new_mentor
    )
    if refusal is not None:
        raise ValueError(refusal)

    mentor_changed = mentor is not _UNSET and _persona_pk(mentor) != allocation.mentor_id
    if mentor_changed:
        # Before anything is changed: the allocation is a shared instance (#5846).
        _refuse_closed_mentor(allocation.character, mentor)

    if ap_amount is not None:
        if ap_amount <= 0:
            msg = "AP amount must be greater than 0."
            raise ValueError(msg)

        budget = ActionPointConfig.get_weekly_regen()
        current_total = total_allocated_training_ap(
            allocation.character_id, exclude_pk=allocation.pk
        ) + standing_tie_ap(allocation.character_id)
        if current_total + ap_amount > budget:
            msg = (
                f"Total allocated AP ({current_total + ap_amount}) would exceed "
                f"weekly budget ({budget})."
            )
            raise ValueError(msg)
        allocation.ap_amount = ap_amount

    if mentor_changed:
        tell_mentor_student_left(allocation)
        allocation.mentor = mentor
        allocation.mentor_accepted_at = None

    allocation.save()
    if mentor_changed and mentor_is_waiting(allocation):
        ask_mentor(allocation)
    return allocation


def remove_training_allocation(allocation: TrainingAllocation) -> None:
    """Delete a training allocation.

    An agreed mentor is told the student no longer trains with her (#5326).

    Args:
        allocation: The allocation to remove.
    """
    tell_mentor_student_left(allocation)
    allocation.delete()


def skill_rating(sheet: CharacterSheet, skill: Skill) -> int:
    """The character's stored rating in ``skill``, else 0.

    A skill's rating has one store, the skill trait's ``CharacterTraitValue`` (#5010),
    read through the character's trait handler (``character.traits``), which caches
    every value and is kept current by ``CharacterTraitValue.save``.
    """
    return sheet.character.traits.get_base_trait_value(skill.name)


def set_skill_trait(sheet: CharacterSheet, skill: Skill, value: int, source: str) -> None:
    """Set a skill's rating directly: its ``CharacterTraitValue`` (#2894), stamped (#3055).

    The trait row is a skill's one rating store (#5010). Writers that set a rating
    outright come through here: character creation and staff edit (``set_skill_values``)
    and the XP breakthrough. Development (use, training, GM awards) levels the row in
    ``DevelopmentPoints.award_points``. A row that changes, or is new, gets a
    ``CharacterTraitChange`` with ``source``, and the skill's ``DevelopmentPoints``
    ledger is aligned to the new rating, so development continues from the rating
    written here rather than from the base level.
    """
    from world.progression.services.skill_development import (  # noqa: PLC0415
        align_development_floors,
    )

    row = sheet.character.traits.get_trait_object(skill.name)
    if not isinstance(row, CharacterTraitValue):
        row = None
    old = row.value if row else 0
    if row is None:
        CharacterTraitValue.objects.create(character=sheet, trait=skill, value=value)
    elif row.value != value:
        row.value = value
        row.save(update_fields=["value"])
    else:
        return
    CharacterTraitChange.objects.create(
        character_sheet=sheet, trait=skill, old_value=old, new_value=value, source=source
    )
    align_development_floors(sheet, {skill: value})


def _is_at_xp_boundary(value: int) -> bool:
    """Check whether a skill value is at an XP boundary.

    XP boundaries are values ending in 9 within each decade (19, 29, 39, 49).
    At these boundaries, further training development is blocked until XP is
    spent to break through.

    Args:
        value: The current skill value to check.

    Returns:
        True if the value is at an XP boundary.
    """
    return value % 10 == _XP_BOUNDARY_DIGIT and _XP_BOUNDARY_MIN <= value <= _XP_BOUNDARY_MAX


def is_skill_at_xp_boundary(value: int) -> bool:
    """Public wrapper for :func:`_is_at_xp_boundary` (#2115).

    Lets other apps (e.g. character-sheet serialization) check boundary state
    without reaching into a private helper.
    """
    return _is_at_xp_boundary(value)


def next_xp_boundary(value: int) -> int | None:
    """The first XP boundary at or above *value* (19, 29, 39, 49), ``None`` above 49.

    Where a skill's development parks until its breakthrough is bought
    (``DevelopmentPoints.award_points``, #5010).
    """
    return next(
        (
            v
            for v in range(max(value, _XP_BOUNDARY_MIN), _XP_BOUNDARY_MAX + 1)
            if _is_at_xp_boundary(v)
        ),
        None,
    )


def stored_skill_cap(sheet: CharacterSheet) -> int | None:
    """The highest stored value the sheet's level band lets a skill reach (#4585).

    ``MaturationStatCap.skill_cap`` (stored units, #5091), or ``None`` when the band
    has no row or its skill cap is blank. Applies to skills and their specializations.
    """
    from world.progression.services.maturation import skill_cap_for  # noqa: PLC0415

    return skill_cap_for(sheet)


def skill_cap_message(name: str, stored_cap: int) -> str:
    """Message shown when development stops at the band's skill cap (#4585)."""
    return (
        f"{name} is at {stored_cap}, the cap for your current "
        "level band. Development maintains it but cannot raise it further."
    )


def _boundary_message(skill: Skill, next_rating: int) -> str:
    """Plateau message shown when dev points dissipate at an XP boundary (#2115)."""
    return boundary_message(skill.name, next_rating)


def boundary_message(name: str, next_rating: int) -> str:
    """The XP-boundary plateau message for a skill named ``name`` (#2115, #5010)."""
    return (
        f"{name} is at threshold {next_rating} — training maintains, "
        "does not advance until the breakthrough is unlocked."
    )


def points_to_next_boundary(tracker: DevelopmentPoints) -> int | None:
    """Development the skill can take before it parks at its next XP boundary.

    Reads the skill trait's ``DevelopmentPoints`` ledger (#5010): unpaid rust first
    (rust is paid before any level), then what the levels from the current rating up to
    the next boundary (19, 29, 39, 49) cost, less the progress already banked toward
    them. A skill already sitting at a boundary can take only its rust, since anything
    more dissipates. The band's skill cap (#4585) is a stop like a boundary: the count
    ends there, and a skill at its cap takes only its rust. Returns ``None`` above 49
    with no cap set, where no stop lies ahead. A caller that must not lose any
    development to dissipation clamps what it applies to this number.
    """
    value = (
        tracker.character_sheet.character.traits.get_base_trait_value(tracker.trait.name)
        or DP_BASE_LEVEL
    )
    cap = stored_skill_cap(tracker.character_sheet)
    if _is_at_xp_boundary(value) or (cap is not None and value >= cap):
        return tracker.rust_debt
    boundary = next_xp_boundary(value)
    if cap is not None:
        boundary = cap if boundary is None else min(boundary, cap)
    if boundary is None:
        return None
    banked = max(tracker.total_earned, cumulative_dp_for_level(value))
    return tracker.rust_debt + max(cumulative_dp_for_level(boundary) - banked, 0)


def train_skill(
    sheet: CharacterSheet,
    skill: Skill,
    dev_points: int,
    *,
    description: str,
    stop_at_boundary: bool = False,
) -> SkillTrainingResult:
    """Develop a skill from training and record the audit transaction.

    The one writer for development from training: weekly training and an Academy course
    both come through here. The points go into the skill trait's ``DevelopmentPoints``
    ledger through ``award_points`` (#5010), the same ledger use and GM awards feed, so
    rust is paid first and the skill parks at an XP boundary or the band's skill cap.
    One ``DevelopmentTransaction`` records the points applied, stamped with the current
    game week (a trained skill is exempt from that week's rust), with any plateau message
    appended to ``description``. With
    ``stop_at_boundary`` the points are clamped to :func:`points_to_next_boundary`, so
    none dissipates at a boundary; the excess is simply not applied and the caller
    keeps it.
    """
    with transaction.atomic():
        # A skill the character has no rating in starts at the base level.
        old_value = skill_rating(sheet, skill) or DP_BASE_LEVEL
        tracker, _created = DevelopmentPoints.objects.select_for_update().get_or_create(
            character_sheet=sheet, trait=skill
        )
        tracker.align_to_rating(old_value)
        points_applied = dev_points
        if stop_at_boundary:
            room = points_to_next_boundary(tracker)
            if room is not None:
                points_applied = min(dev_points, room)
        expected_total = tracker.total_earned + max(points_applied - tracker.rust_debt, 0)
        tracker.award_points(points_applied)
        new_value = skill_rating(sheet, skill)
        plateau_message = None
        if tracker.total_earned < expected_total:
            plateau_message = _skill_plateau_message(skill, new_value, stored_skill_cap(sheet))
        _record_training_transaction(sheet, skill, points_applied, description, plateau_message)
    return SkillTrainingResult(
        old_value=old_value,
        new_value=new_value,
        points_applied=points_applied,
        plateau_message=plateau_message,
    )


def _record_training_transaction(  # noqa: PLR0913 - one audit row's fields
    sheet: CharacterSheet,
    trait: Trait,
    amount: int,
    description: str,
    plateau_message: str | None,
    *,
    source: str = DevelopmentSource.TRAINING,
) -> None:
    """Write the ``DevelopmentTransaction`` audit row for a training award.

    Stamped with the current game week: the weekly rust pass reads it to exempt a
    trait trained that week (#5010). ``source`` is ``TRAINING`` for training; a
    specialization developed from another source (``develop_specialization``) names
    its own, and is not exempted from rust by this row.
    """
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415

    if plateau_message:
        description = f"{description} — {plateau_message}"
    DevelopmentTransaction.objects.create(
        character_sheet=sheet,
        trait=trait,
        source=source,
        amount=amount,
        reason=ProgressionReason.SYSTEM_AWARD,
        description=description,
        game_week=get_current_game_week(),
    )


def _skill_plateau_message(skill: Skill, value: int, cap: int | None) -> str | None:
    """Describe the stop a skill at *value* has reached (band cap first), if any."""
    if cap is not None and value >= cap:
        return skill_cap_message(skill.name, cap)
    if _is_at_xp_boundary(value):
        return _boundary_message(skill, value + 1)
    return None


def purchase_skill_breakthrough(character: ObjectDB, skill: Skill) -> tuple[bool, str]:
    """Spend XP to break through a skill's XP-boundary plateau (#2115).

    Wires the pre-existing but never-called ``TraitRatingUnlock`` model through
    the same ``purchase_unlock`` seam as class-level/thread unlocks
    (``spend_xp_on_unlock``'s pattern). The purchase does not itself grant a
    level (ADR-0053: XP buys the unlock that gates, never the grant) — it just
    clears the gate. Because dev points earned while gated dissipate rather than
    bank (the 2026-07-09 ephemerality ruling), there is nothing to retroactively
    apply: the new rating is written through :func:`set_skill_trait`, which raises
    the ``DevelopmentPoints`` ledger to it, so development resumes from zero toward
    the next level (#5010).

    Args:
        character: The character purchasing the breakthrough.
        skill: The gated skill.

    Returns:
        ``(success, message)`` — mirrors ``spend_xp_on_unlock``'s contract.
    """
    from world.progression.exceptions import (  # noqa: PLC0415
        InsufficientXPError,
        NoAccountForCharacterError,
    )
    from world.progression.models import TraitRatingUnlock  # noqa: PLC0415
    from world.progression.services.xp_ledger import spend_xp_for_character  # noqa: PLC0415

    skill_value = character.traits.get_trait_object(skill.name)
    if not isinstance(skill_value, CharacterTraitValue):
        return False, f"{skill.name} has no recorded value for this character."

    if not _is_at_xp_boundary(skill_value.value):
        return False, f"{skill.name} is not at a breakthrough boundary."

    target_rating = skill_value.value + 1
    cap = stored_skill_cap(character.sheet_data)
    if cap is not None and target_rating > cap:
        return False, skill_cap_message(skill.name, cap)
    try:
        unlock = TraitRatingUnlock.objects.get(trait=skill, target_rating=target_rating)
    except TraitRatingUnlock.DoesNotExist:
        return (
            False,
            f"No breakthrough authored for {skill.name} at this level — contact staff.",
        )

    xp_cost = unlock.get_xp_cost_for_character(character)

    with transaction.atomic():
        # Re-read under lock: another purchase (or training) may have moved the value
        # between the read above and this transaction, so re-check the boundary still
        # holds before spending XP (double-spend guard). Write through the locked
        # instance so the identity map isn't left holding the stale, unlocked one.
        skill_value = CharacterTraitValue.objects.select_for_update().get(pk=skill_value.pk)
        if skill_value.value + 1 != target_rating:
            return False, f"{skill.name} is not at a breakthrough boundary."

        try:
            spend_xp_for_character(
                character.sheet_data,
                xp_cost,
                f"Breakthrough: {skill.name} to {target_rating}",
            )
        except InsufficientXPError as exc:
            return False, f"Insufficient XP (need {exc.required}, have {exc.available})."
        except NoAccountForCharacterError as exc:
            return False, exc.user_message

        set_skill_trait(
            character.sheet_data, skill, target_rating, TraitChangeSource.XP_BREAKTHROUGH
        )

    return (
        True,
        f"Breakthrough! {skill.name} rises to {target_rating} — training resumes.",
    )


@dataclass(frozen=True)
class SkillBreakthroughProspect:
    """A skill parked at an XP boundary, with its breakthrough cost if authored (#2115)."""

    skill: Skill
    next_rating: int
    xp_cost: int | None
    authored: bool


def skills_at_boundary(character: ObjectDB) -> list[SkillBreakthroughProspect]:
    """Return the character's skills currently parked at an XP boundary (#2115).

    Reads each skill trait's ``CharacterTraitValue`` (the rating a check reads).

    Feeds the ``progression unlock`` listing and the sheet skills section's
    ``at_boundary`` flag — so a player sees why a skill stalled, and what the
    breakthrough costs, before burning a session wondering.

    Args:
        character: The character whose skills to check.

    Returns:
        One :class:`SkillBreakthroughProspect` per gated skill; ``authored`` is
        False (and ``xp_cost`` is None) when staff hasn't authored a
        ``TraitRatingUnlock`` for that boundary yet.
    """
    from world.progression.models import TraitRatingUnlock  # noqa: PLC0415

    gated = {
        row.trait_id: row.value
        for row in character.traits.get_traits_by_type(TraitType.SKILL).values()
        if _is_at_xp_boundary(row.value)
    }
    if not gated:
        return []

    skills = list(Skill.objects.filter(pk__in=list(gated)).order_by("pk"))
    unlocks = {
        (u.trait_id, u.target_rating): u
        for u in TraitRatingUnlock.objects.filter(
            trait_id__in=list(gated), target_rating__in={v + 1 for v in gated.values()}
        )
    }

    prospects: list[SkillBreakthroughProspect] = []
    for skill in skills:
        next_rating = gated[skill.pk] + 1
        unlock = unlocks.get((skill.pk, next_rating))
        prospects.append(
            SkillBreakthroughProspect(
                skill=skill,
                next_rating=next_rating,
                xp_cost=unlock.get_xp_cost_for_character(character) if unlock else None,
                authored=unlock is not None,
            )
        )
    return prospects


def _apply_development_to_specialization(
    spec_value: CharacterSpecializationValue, dev_points: int
) -> str | None:
    """Apply development points to a specialization, handling level-ups.

    Specializations have no XP boundaries, but the band's skill cap (#4585) binds
    them as it binds their parent skill: development stops at it and the surplus
    dissipates. Mutates the ``spec_value`` instance in place and saves it.

    Args:
        spec_value: The CharacterSpecializationValue to develop.
        dev_points: Development points to apply.

    Returns:
        A message naming the cap when points dissipated there, else ``None``.
    """
    cap = stored_skill_cap(spec_value.character)
    name = spec_value.specialization.name
    if cap is not None and spec_value.value >= cap:
        spec_value.development_points = 0
        spec_value.save()
        return skill_cap_message(name, cap) if dev_points > 0 else None

    spec_value.development_points += dev_points

    message = None
    cost = dp_cost_for_step(spec_value.value)
    while spec_value.development_points >= cost:
        spec_value.development_points -= cost
        spec_value.value += 1
        if cap is not None and spec_value.value >= cap:
            if spec_value.development_points > 0:
                message = skill_cap_message(name, cap)
            spec_value.development_points = 0
            break
        cost = dp_cost_for_step(spec_value.value)

    spec_value.save()
    return message


def develop_specialization(
    sheet: CharacterSheet,
    specialization: Specialization,
    dev_points: int,
    *,
    description: str,
    source: str = DevelopmentSource.TRAINING,
) -> str | None:
    """Develop a specialization and record the audit transaction: the public door (#5381).

    The one writer for development on a specialization: weekly training comes through
    here, and so does a card's development for a successful check
    (``world.quirks.rewards``). A specialization the character has no value in yet starts
    at the base level, as weekly training has always started one. The points level it
    with no XP boundary and stop at the band's skill cap
    (``_apply_development_to_specialization``). One ``DevelopmentTransaction`` records
    the points against the PARENT skill, because the ledger's trait column holds traits
    and a specialization is not one; ``description`` should name the specialization.

    Args:
        sheet: The character developing the specialization.
        specialization: The specialization to develop.
        dev_points: Development points to apply.
        description: The audit row's line.
        source: The ``DevelopmentSource`` of the points. Only ``TRAINING`` exempts the
            parent skill from that week's rust.

    Returns:
        A message naming the cap when points dissipated there, else ``None``.
    """
    with transaction.atomic():
        spec_value, _created = CharacterSpecializationValue.objects.get_or_create(
            character=sheet,
            specialization=specialization,
            defaults={"value": DP_BASE_LEVEL, "development_points": 0},
        )
        cap_message = _apply_development_to_specialization(spec_value, dev_points)
        _record_training_transaction(
            sheet,
            specialization.parent_skill,
            dev_points,
            description,
            cap_message,
            source=source,
        )
    return cap_message


def _allocation_skill(allocation: TrainingAllocation) -> Skill | Specialization:
    """The allocation's skill, or its specialization when it trains one."""
    return allocation.skill or allocation.specialization  # type: ignore[return-value]


def _allocation_parent_skill(allocation: TrainingAllocation) -> Skill:
    """The skill the allocation trains, or the parent skill of the specialization it trains."""
    return allocation.skill or allocation.specialization.parent_skill  # type: ignore[union-attr]


def training_teaching_context(allocations: list[TrainingAllocation]) -> TeachingContext:
    """One teaching context for every allocation the weekly run, or a page of them, loaded (#5326).

    It holds every student and every mentor. A mentor who has not agreed counts as no mentor,
    so the self-teaching lever is read for a student with an allocation on a Magic skill that
    has no mentor or a waiting one, and a run after the first reads it for prodigies only. The
    players are read once, in bulk, for the student and the mentor of each allocation whose
    mentor agreed.
    """
    from world.magic.services.tradition_teaching import build_teaching_context  # noqa: PLC0415

    sheet_ids = {a.character_id for a in allocations}
    sheet_ids.update(a.mentor.character_sheet_id for a in allocations if a.mentor is not None)
    lever_sheet_ids = set()
    player_sheet_ids = set()
    for allocation in allocations:
        if _allocation_parent_skill(allocation).category != TraitCategory.MAGIC:
            continue
        if not mentor_has_agreed(allocation):
            lever_sheet_ids.add(allocation.character_id)
        else:
            player_sheet_ids.update({allocation.character_id, allocation.mentor.character_sheet_id})
    return build_teaching_context(
        sheet_ids, lever_sheet_ids=lever_sheet_ids, player_sheet_ids=player_sheet_ids
    )


def _weekly_refusal(teaching: TeachingContext, allocation: TrainingAllocation) -> str | None:
    """The line that refuses this standing allocation this week, or None when it is allowed."""
    from world.magic.services.tradition_teaching import training_verdict  # noqa: PLC0415

    verdict = training_verdict(
        teaching,
        allocation.character,
        _allocation_skill(allocation),
        allocation.mentor,
        mentor_agreed=mentor_has_agreed(allocation),
    )
    return verdict.refusal


def mentor_needed_line(teaching: TeachingContext, allocation: TrainingAllocation) -> str | None:
    """The line saying this allocation needs a mentor, or None (#5326).

    Set exactly when the weekly run would skip the allocation for want of a mentor: it has no
    mentor (her own persona counts as none), the skill, or a specialization's parent, is a Magic
    skill, and she does not hold the self-teaching lever. It is the weekly run's own verdict, so
    the two cannot disagree. A mentor who is waiting or agreed is never this case (the waiting
    mentor has her own line). ``teaching`` is ``training_teaching_context`` for the page.
    """
    if mentor_is_waiting(allocation) or mentor_has_agreed(allocation):
        return None
    return _weekly_refusal(teaching, allocation)


def _skip_refused_allocation(allocation: TrainingAllocation, refusal: str) -> None:
    """Tell the character one line why this week's training did not run (#5326).

    The allocation row stays so she can fix it, and no development is paid and no action
    points are spent.
    """
    from world.narrative.constants import NarrativeCategory  # noqa: PLC0415
    from world.narrative.services import send_narrative_message  # noqa: PLC0415

    target = _allocation_skill(allocation)
    send_narrative_message(
        recipients=[allocation.character],
        body=f"Your weekly training in {target.name} did not run, and no action points were "
        f"spent. {refusal}",
        category=NarrativeCategory.SYSTEM,
        sender_account=None,
    )


@transaction.atomic
def process_weekly_training() -> None:
    """Process all training allocations for the weekly tick.

    Iterates every ``TrainingAllocation``, calculates development points,
    applies them to the relevant skill or specialization, consumes AP
    from the character's action point pool, and records a
    ``DevelopmentTransaction`` audit trail entry for each allocation. Those
    transactions carry the game week, which exempts the trained skill (or a trained
    specialization's parent skill) from that week's rust (#5010).
    """
    # Pre-fetch the Teaching skill once for all mentor calculations.
    teaching_skill = _get_teaching_skill()

    active_characters = (
        RosterEntry.objects.active_rosters().exclude_dormant().values("character_sheet")
    )
    allocations = list(
        TrainingAllocation.objects.filter(
            character__in=active_characters,
        ).select_related(
            "character",
            "skill",
            "skill",
            "specialization",
            "specialization__parent_skill",
            "specialization__parent_skill",
            "mentor",
            "mentor__character_sheet__character",
        )
    )

    # Batch-fetch path levels for all involved characters (1 query).
    character_pks = {a.character_id for a in allocations}
    path_levels = _bulk_path_levels(character_pks)
    teaching = training_teaching_context(allocations)

    for allocation in allocations:
        character = allocation.character
        refusal = _weekly_refusal(teaching, allocation)
        if refusal is not None:
            _skip_refused_allocation(allocation, refusal)
            continue
        dev_points = calculate_training_development(
            allocation, _teaching_skill=teaching_skill, _path_levels=path_levels
        )

        description = f"Weekly training: {allocation}"
        if allocation.skill:
            train_skill(character, allocation.skill, dev_points, description=description)
        elif allocation.specialization:
            develop_specialization(
                character, allocation.specialization, dev_points, description=description
            )
        else:
            continue  # pragma: no cover — XOR constraint prevents this

        # Consume AP. Training still processes if pool is missing or has
        # insufficient AP — allocations represent reserved budget, and the
        # weekly AP regen is assumed to have run before training processing.
        try:
            pool = ActionPointPool.objects.get(character_id=character.pk)
            if not pool.spend(allocation.ap_amount):
                logger.warning(
                    "Insufficient AP for %s: wanted %d, pool has %d",
                    str(character),
                    allocation.ap_amount,
                    pool.current,
                )
        except ActionPointPool.DoesNotExist:
            logger.warning(
                "No AP pool for %s during training processing",
                str(character),
            )


def run_weekly_skill_cron() -> None:
    """Run the weekly skill training cycle: process every training allocation.

    Rust is not applied here. The one weekly rust pass is the progression rollover's
    (``world.progression.services.skill_development._apply_weekly_rust``), which exempts
    a skill trained or used that week (#5010).
    """
    process_weekly_training()
