"""Service functions for awarding development points from skill checks.

When a character performs a check through the fatigue pipeline, qualifying
effort levels earn development points toward the traits used in the check.
Points accumulate in :class:`DevelopmentPoints` and trigger automatic
skill level-ups when cumulative thresholds are crossed.

Also handles weekly skill development processing: audit trail creation for
earned dp and the one weekly rust pass, which spares a trait used or trained that
week (#5010). :func:`align_development_floors` keeps the ledger in step with a
rating written directly.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, cast

from django.db import IntegrityError, models as db_models, transaction
from django.db.models import F

from world.character_sheets.models import CharacterSheet
from world.classes.models import CharacterClassLevel
from world.game_clock.models import GameWeek
from world.game_clock.week_services import get_current_game_week
from world.progression.constants import (
    DP_BASE_LEVEL,
    EFFORT_DEV_BASE,
    PATH_LEVEL_DIVISOR,
    RUST_BASE_AMOUNT,
)
from world.progression.models.rewards import (
    DevelopmentPoints,
    DevelopmentTransaction,
    WeeklySkillUsage,
)
from world.progression.services.dev_cost import dp_cost_for_step
from world.progression.types import DevelopmentSource, ProgressionReason

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from evennia.objects.models import ObjectDB

    from world.checks.models import CheckType
    from world.checks.types import ExtraTraitTerm
    from world.traits.models import Trait

logger = logging.getLogger("world.progression.skill_development")


def get_character_path_level(character: ObjectDB) -> int:
    """Return the character's primary class level (or highest, or 1).

    Reads the sheet's ``cached_character_class_levels``, which a class level's save or
    delete clears. The sheet is the identity map's own, the one a level write clears;
    after a memory flush the character may still hold an older instance. 1 for an object
    with no sheet.
    """
    try:
        # A sheet shares its character's primary key.
        sheet = CharacterSheet.objects.get(pk=character.pk)
    except CharacterSheet.DoesNotExist:
        return 1
    rows = sheet.cached_character_class_levels
    primary = [row for row in rows if row.is_primary]
    return max((row.level for row in primary or rows), default=1)


def calculate_check_dev_points(effort_level: str, path_level: int) -> int:
    """Calculate dp earned from a single check.

    Args:
        effort_level: The :class:`EffortLevel` value for the check.
        path_level: The character's current path/class level.

    Returns:
        Development points earned (may be 0 for low-effort checks).
    """
    base = EFFORT_DEV_BASE.get(effort_level, 0)
    if base == 0:
        return 0
    multiplier = 1 + (path_level // PATH_LEVEL_DIVISOR)
    return base * multiplier


@transaction.atomic
def award_check_development(
    character_sheet: CharacterSheet,
    check_type: CheckType,
    effort_level: str | None,
    path_level: int,
    *,
    extra_traits: Sequence[ExtraTraitTerm] = (),
) -> list[tuple[str, int, int]]:
    """Award dp to traits used in a check.

    Called by the action pipeline after a check resolves. Updates both the
    :class:`WeeklySkillUsage` tracker (for summaries/rust prevention) and
    the :class:`DevelopmentPoints` accumulator (for level-ups).

    Args:
        character_sheet: The character's sheet.
        check_type: The :class:`CheckType` that was resolved.
        effort_level: The :class:`EffortLevel` value, or ``None`` if no effort.
        path_level: The character's current path/class level.
        extra_traits: (#4450) call-time skill terms. Each term's trait earns dp like a
            trait on the check type; a trait that appears more than once (on the check
            type and as a term, or as two terms) earns once per roll.

    Returns:
        List of ``(trait_name, old_level, new_level)`` for each level-up.
    """
    if effort_level is None:
        return []

    dp = calculate_check_dev_points(effort_level, path_level)
    if dp == 0:
        return []

    game_week = get_current_game_week()
    level_ups: list[tuple[str, int, int]] = []

    for trait in _developing_traits(check_type, extra_traits):
        # Upsert WeeklySkillUsage with atomic F() increments.
        # Try to create first; if a concurrent insert wins the race, fall
        # back to an atomic UPDATE with F() expressions.
        try:
            WeeklySkillUsage.objects.create(
                character_sheet=character_sheet,
                trait=trait,
                game_week=game_week,
                points_earned=dp,
                check_count=1,
            )
        except IntegrityError:
            WeeklySkillUsage.objects.filter(
                character_sheet=character_sheet,
                trait=trait,
                game_week=game_week,
            ).update_with_reason(
                reason="issue #3817: intentional atomic write",
                points_earned=F("points_earned") + dp,
                check_count=F("check_count") + 1,
            )

        # Apply dp to the development tracker (lock row to prevent concurrent updates)
        dev_tracker, _created = DevelopmentPoints.objects.select_for_update().get_or_create(
            character_sheet=character_sheet,
            trait=trait,
        )
        trait_level_ups = dev_tracker.award_points(dp)
        for old_lvl, new_lvl in trait_level_ups:
            level_ups.append((trait.name, old_lvl, new_lvl))

    return level_ups


def align_development_floors(sheet: CharacterSheet, ratings: Mapping[Trait, int]) -> None:
    """Bring each trait's ``DevelopmentPoints`` ledger in line with a rating written directly.

    A rating set outside development (character creation, a staff edit, an XP or
    language breakthrough, an NPC copy or preset) counts toward the cost curve:
    ``total_earned`` rises to ``cumulative_dp_for_level(rating)``, so the next level
    costs one level's points, not every level from the base (#5010). A rating set
    lower than the ledger already pays for brings the ledger down to that rating, so
    the next use does not walk it straight back up. Progress banked toward the next
    level is kept. Creates a missing row; ``rust_debt`` is untouched.
    """
    if not ratings:
        return
    existing = {
        row.trait_id: row
        for row in DevelopmentPoints.objects.filter(
            character_sheet=sheet, trait_id__in=[trait.pk for trait in ratings]
        )
    }
    new_rows: list[DevelopmentPoints] = []
    for trait, rating in ratings.items():
        row = existing.get(trait.pk)
        if row is None:
            row = DevelopmentPoints(character_sheet=sheet, trait=trait)
            row.align_to_rating(rating)
            new_rows.append(row)
            continue
        before = row.total_earned
        row.align_to_rating(rating)
        if row.total_earned != before:
            row.save(update_fields=["total_earned"])
    if new_rows:
        DevelopmentPoints.objects.bulk_create(new_rows)


def _developing_traits(
    check_type: CheckType, extra_traits: Sequence[ExtraTraitTerm]
) -> list[Trait]:
    """The traits a roll develops: the check type's, then each term's, each trait once.

    Points count a trait on both sides twice, but development is per roll, and
    ``WeeklySkillUsage`` has one row per character, trait and week.
    """
    by_pk: dict[int, Trait] = {}
    for check_trait in check_type.traits.select_related("trait").all():
        by_pk.setdefault(check_trait.trait.pk, check_trait.trait)
    for term in extra_traits:
        by_pk.setdefault(term.trait.pk, term.trait)
    return list(by_pk.values())


def apply_skill_rust(
    dev_points: DevelopmentPoints,
    character_level: int,
    trait_level: int,
) -> int:
    """Apply weekly rust debt to a single skill's development tracker.

    Rust amount is ``character_level + RUST_BASE_AMOUNT``, capped at the
    dp cost of the skill's current level (i.e. the cost from
    ``current_level - 1`` to ``current_level``), and outstanding debt stops at
    that same cost. Skills at or below the
    base CG level (10) have no maintenance cost and receive no rust.

    Args:
        dev_points: The :class:`DevelopmentPoints` row for this character+trait.
        character_level: The character's primary class level.
        trait_level: The trait's current value/level.

    Returns:
        The amount of rust debt actually applied (0 for low-level traits).
    """
    if trait_level <= DP_BASE_LEVEL:
        return 0

    rust_amount = character_level + RUST_BASE_AMOUNT
    # Cap rust at the cost that was paid to reach the current level from the previous one,
    # a step on the shared cost curve.
    max_rust = dp_cost_for_step(trait_level - 1)
    # Outstanding debt never exceeds that one level's cost either, however long the
    # skill sits idle (the training-side rule before #5010).
    rust_amount = min(rust_amount, max_rust - cast(int, dev_points.rust_debt))
    if rust_amount <= 0:
        return 0

    dev_points.rust_debt = cast(int, dev_points.rust_debt) + rust_amount
    dev_points.save(update_fields=["rust_debt"])
    return rust_amount


def _get_character_levels_batch(character_ids: set[int]) -> dict[int, int]:
    """Batch-fetch character class levels for a set of character IDs.

    Prefers the primary class level; falls back to the highest level.
    Returns 1 for characters with no class levels at all.
    """
    primary_levels = CharacterClassLevel.objects.filter(
        character_id__in=character_ids, is_primary=True
    ).values_list("character_id", "level")
    char_levels: dict[int, int] = dict(primary_levels)

    missing_ids = character_ids - set(char_levels.keys())
    if missing_ids:
        highest = (
            CharacterClassLevel.objects.filter(character_id__in=missing_ids)
            .values("character_id")
            .annotate(max_level=db_models.Max("level"))
        )
        for row in highest:
            char_levels[row["character_id"]] = row["max_level"]

    return char_levels


def _apply_weekly_rust(
    game_week: GameWeek,
    used_pairs: set[tuple[int, int]],
) -> int:
    """Apply rust to idle traits for a given week. Returns the number of rust applications.

    The one weekly rust pass (#5010). A character and trait is exempt when it was used
    in *game_week* (*used_pairs*) or trained in it (a ``TRAINING``
    ``DevelopmentTransaction`` stamped with that week). Languages never rust.

    Idempotent: checks for existing RUST transactions referencing the game week
    and skips processing if any are found.
    """
    from world.traits.models import CharacterTraitValue

    # Idempotency guard: skip rust if it was already applied for this week.
    already_rusted = DevelopmentTransaction.objects.filter(
        source=DevelopmentSource.RUST,
        game_week=game_week,
    ).exists()
    if already_rusted:
        logger.info(
            "Weekly skill development: rust already applied for %s, skipping.",
            game_week,
        )
        return 0

    # Exclude character+trait pairs that were used or trained this week.
    used_pairs = used_pairs | set(
        DevelopmentTransaction.objects.filter(
            source=DevelopmentSource.TRAINING, game_week=game_week
        ).values_list("character_sheet_id", "trait_id")
    )
    # NOTE: This builds an OR-chain of Q objects, which scales linearly with the
    # number of used pairs. For large player bases (1000+ active skill usages per
    # week), consider replacing with a subquery or raw SQL NOT IN clause. For MVP
    # scale this is acceptable.
    from world.roster.models import RosterEntry
    from world.traits.models import TraitType

    # Only characters in active play rust, as training-side rust did before #5010:
    # dormant rosters and NPCs (which now carry ledger rows from creation) are spared.
    active_sheets = RosterEntry.objects.active_rosters().exclude_dormant().values("character_sheet")
    rust_qs = DevelopmentPoints.objects.select_related("trait").filter(
        character_sheet__in=active_sheets
    )

    # #2993: languages don't rust - you don't forget your native tongue in a
    # quiet month (ratified default #5).
    rust_qs = rust_qs.exclude(trait__trait_type=TraitType.LANGUAGE)

    if used_pairs:
        from django.db.models import Q

        exclusions = Q()
        for sheet_id, trait_id in used_pairs:
            exclusions |= Q(character_sheet_id=sheet_id, trait_id=trait_id)
        rust_qs = rust_qs.exclude(exclusions)

    all_dev_points = list(rust_qs)
    # CharacterSheet PK == ObjectDB PK, so these IDs work for both models
    character_ids = {dp.character_sheet_id for dp in all_dev_points}
    char_levels = _get_character_levels_batch(character_ids)

    # Build a map of (character_sheet_id, trait_id) -> current trait level
    # CharacterTraitValue uses ObjectDB FK but the PK values are identical
    trait_values = CharacterTraitValue.objects.filter(
        character_id__in=character_ids,
    ).values_list("character_id", "trait_id", "value")
    trait_level_map: dict[tuple[int, int], int] = {
        (char_id, trait_id): value for char_id, trait_id, value in trait_values
    }

    rust_transactions: list[DevelopmentTransaction] = []
    for dp in all_dev_points:
        pair = (dp.character_sheet_id, dp.trait_id)
        trait_level = trait_level_map.get(pair, DP_BASE_LEVEL)
        if trait_level <= DP_BASE_LEVEL:
            continue

        char_level = char_levels.get(dp.character_sheet_id, 1)
        rust_applied = apply_skill_rust(dp, char_level, trait_level)
        if rust_applied > 0:
            rust_transactions.append(
                DevelopmentTransaction(
                    character_sheet_id=dp.character_sheet_id,
                    trait_id=dp.trait_id,
                    source=DevelopmentSource.RUST,
                    amount=rust_applied,
                    reason=ProgressionReason.SYSTEM_AWARD,
                    game_week=game_week,
                    description=f"Skill rust: {rust_applied} dp debt from inactivity",
                )
            )

    if rust_transactions:
        DevelopmentTransaction.objects.bulk_create(rust_transactions)

    return len(rust_transactions)


def process_weekly_skill_development(game_week: GameWeek) -> None:
    """Process all skill development for a completed week.

    1. For every :class:`WeeklySkillUsage` row for *game_week*, create a
       single :class:`DevelopmentTransaction` audit record per character+trait
       and mark the usage row as processed.
    2. For every :class:`DevelopmentPoints` row whose character+trait was
       neither used nor trained this week (and the trait level is above the CG
       base, and the trait is not a language), apply rust debt.

    Args:
        game_week: The GameWeek to process.
    """
    # --- Step 1: Audit transactions for earned dp ---
    unprocessed = WeeklySkillUsage.objects.filter(
        game_week=game_week, processed=False
    ).select_related("trait")

    # Collect character+trait pairs that were used this week
    used_pairs: set[tuple[int, int]] = set()
    audit_records: list[DevelopmentTransaction] = []
    usage_pks: list[int] = []

    for usage in unprocessed:
        used_pairs.add((usage.character_sheet_id, usage.trait_id))
        usage_pks.append(usage.pk)
        audit_records.append(
            DevelopmentTransaction(
                character_sheet_id=usage.character_sheet_id,
                trait_id=usage.trait_id,
                source=DevelopmentSource.SCENE,
                amount=usage.points_earned,
                reason=ProgressionReason.SYSTEM_AWARD,
                description=(
                    f"Earned {usage.points_earned} dp from {usage.check_count} "
                    f"skill checks this week"
                ),
            )
        )

    if audit_records:
        DevelopmentTransaction.objects.bulk_create(audit_records)
    if usage_pks:
        WeeklySkillUsage.objects.filter(pk__in=usage_pks).update_with_reason(
            reason="issue #3817: intentional atomic write",
            processed=True,
        )

    # --- Step 2: Apply rust to unused skills ---
    rust_count = _apply_weekly_rust(game_week, used_pairs)

    logger.info(
        "Weekly skill development: %d audit records, %d rust applications for %s",
        len(audit_records),
        rust_count,
        game_week,
    )


def weekly_skill_development_task() -> None:
    """Cron wrapper: process skill development for the previous week.

    Looks for the most recent non-current GameWeek (i.e. the one that just ended).
    """
    current = get_current_game_week()
    previous = (
        GameWeek.objects.filter(ended_at__isnull=False)
        .exclude(pk=current.pk)
        .order_by("-started_at")
        .first()
    )
    if previous is None:
        logger.info("No previous game week found; skipping skill development processing.")
        return
    process_weekly_skill_development(previous)
