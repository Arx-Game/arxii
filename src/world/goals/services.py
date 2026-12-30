"""
Goals Service Functions

Service layer for goals: the points a character may place, the one check every save
path runs on them, the bonus a goal gives a check, written progress and completion.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from world.covenants.perks.constants import Situation
from world.goals.constants import (
    DEFAULT_APPLICATIONS_PER_DAY,
    DEFAULT_GOAL_POINT_LIMIT,
    DEFAULT_GOAL_POINTS,
    EDITABLE_GOAL_STATUSES,
    GOAL_LOG_XP,
    GOAL_LOG_XP_DESCRIPTION,
    JOURNAL_ENTRY_XP_DESCRIPTION,
    MIN_ACTIVE_GOAL_POINTS,
    GoalStatus,
)
from world.goals.models import CharacterGoal, GoalBonusUsage, GoalJournal
from world.goals.types import GoalCompletion, GoalError, GoalPointRules
from world.mechanics.constants import (
    GOAL_PERCENT_ALL_TARGET_NAME,
    GOAL_PERCENT_CATEGORY_NAME,
    GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME,
    GOAL_POINTS_CATEGORY_NAME,
    GOAL_POINTS_FLAT_BONUS_TARGET_NAME,
    GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME,
    GOAL_POINTS_TOTAL_TARGET_NAME,
)
from world.mechanics.levers import lever_total, scale_by_percent
from world.secrets.entry_visibility import (
    EntryVisibilityError,
    VisibilityChoice,
    clean_visibility_choice,
    has_visibility_keys,
    retire_entry_secret,
    set_entry_visibility,
    sync_rumor_secret,
)

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.goals.types import GoalInputData


# --- Goal points: the total, the limit for one goal, and the one check ----------------


def get_total_goal_points(character: "CharacterSheet") -> int:
    """
    The goal points a character may place on active goals.

    Base is ``DEFAULT_GOAL_POINTS`` (30), moved by the ``goal_points/total_points``
    lever a card pulls, and never below 0.
    """
    lever = lever_total(character, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_TOTAL_TARGET_NAME)
    return max(0, DEFAULT_GOAL_POINTS + lever)


def get_goal_point_limit(character: "CharacterSheet") -> int:
    """
    The most points one of the character's goals may hold (#5381).

    Base is ``DEFAULT_GOAL_POINT_LIMIT`` (30), moved by the
    ``goal_points/per_goal_limit`` lever a card pulls, and never below the 1 point an
    active goal must hold.
    """
    lever = lever_total(
        character, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_PER_GOAL_LIMIT_TARGET_NAME
    )
    return goal_point_limit_for(lever)


def goal_point_limit_for(lever: int) -> int:
    """The limit for one goal given its lever's total; shared with a draft, which has
    no sheet to read a lever from yet."""
    return max(MIN_ACTIVE_GOAL_POINTS, DEFAULT_GOAL_POINT_LIMIT + lever)


def total_goal_points_for(lever: int) -> int:
    """The total of goal points given its lever's total; shared with a draft."""
    return max(0, DEFAULT_GOAL_POINTS + lever)


def get_goal_point_rules(character: "CharacterSheet") -> GoalPointRules:
    """The total and the limit for one goal, as ``validate_goal_points`` takes them."""
    return GoalPointRules(
        total=get_total_goal_points(character),
        limit=get_goal_point_limit(character),
    )


def validate_goal_points(active_points: Iterable[int], *, total: int, limit: int) -> None:
    """The one check on goal points, run by the draft, by finalize and by play (#5381).

    ``active_points`` is the points of each ACTIVE goal the character would hold after
    the save. Every one holds at least 1 point and at most ``limit``, and together they
    hold at most ``total``. A goal that is not active (inactive, completed, failed or
    abandoned) is a record: it is left out of ``active_points`` and counts toward
    nothing.

    Raises:
        GoalError: naming the first rule the set breaks.
    """
    used = 0
    for points in active_points:
        if points < MIN_ACTIVE_GOAL_POINTS:
            raise GoalError.under_minimum(MIN_ACTIVE_GOAL_POINTS)
        if points > limit:
            raise GoalError.over_limit(limit)
        used += points
    if used > total:
        raise GoalError.over_total(total)


def active_goal_points_used(character: "CharacterSheet") -> int:
    """The points the character's active goals hold together."""
    return sum(
        CharacterGoal.objects.filter(character=character, status=GoalStatus.ACTIVE).values_list(
            "points", flat=True
        )
    )


# --- Setting goals ---------------------------------------------------------------------


@dataclass
class _GoalRow:
    """One cleaned input row: the goal it changes (None for a new goal) and its fields."""

    goal: CharacterGoal | None
    title: str
    description: str
    points: int
    #: Who can see the goal, when the row says; None keeps what the goal has.
    visibility: VisibilityChoice | None


def _row_visibility(goal_data: "GoalInputData") -> VisibilityChoice | None:
    """The visibility a row names, or None when it names none (#5381).

    Raises:
        GoalError: a choice the shared rule refuses.
    """
    if not has_visibility_keys(goal_data):
        return None
    try:
        return clean_visibility_choice(goal_data)
    except EntryVisibilityError as exc:
        raise GoalError.from_visibility(exc) from exc


def _clean_goal_rows(
    goals: list["GoalInputData"], held: dict[int, CharacterGoal]
) -> list[_GoalRow]:
    """Resolve each input row against the goals the character holds.

    Raises:
        GoalError: for an ``id`` that is not one of the character's editable goals (or is
            named twice), a row with no title, or a visibility the shared rule refuses.
    """
    rows: list[_GoalRow] = []
    named: set[int] = set()
    for goal_data in goals:
        goal_id = goal_data.get("id")
        goal = None
        if goal_id is not None:
            goal = held.get(goal_id)
            if goal is None or goal.status not in EDITABLE_GOAL_STATUSES or goal_id in named:
                raise GoalError.unknown_goal()
            named.add(goal_id)
        title = (goal_data.get("title") or "").strip()
        if not title:
            raise GoalError.title_required()
        rows.append(
            _GoalRow(
                goal=goal,
                title=title,
                description=goal_data.get("description") or "",
                points=goal_data.get("points", 0),
                visibility=_row_visibility(goal_data),
            )
        )
    return rows


def _retire_unlisted(held: dict[int, CharacterGoal], kept_ids: set[int]) -> None:
    """Drop the active goals a save left out of its list.

    A goal with a record on it (a journal entry, or a use on a check) is never deleted
    (#5381 ruling 15): it is made inactive, so the record stays and a later player of the
    character can take the goal up again. A goal with no record is deleted. ``held`` loses
    the deleted goals.
    """
    dropped = [
        goal
        for goal in held.values()
        if goal.status == GoalStatus.ACTIVE and goal.pk not in kept_ids
    ]
    if not dropped:
        return
    from world.quirks.models import TaggedCheck  # noqa: PLC0415

    dropped_ids = [goal.pk for goal in dropped]
    with_record = set(
        GoalJournal.objects.filter(goal_id__in=dropped_ids).values_list("goal_id", flat=True)
    ) | set(TaggedCheck.objects.filter(goal_id__in=dropped_ids).values_list("goal_id", flat=True))
    for goal in dropped:
        if goal.pk in with_record:
            goal.status = GoalStatus.INACTIVE
            goal.save(update_fields=["status", "updated_at"])
        else:
            del held[goal.pk]
            # A deleted goal's rumor goes with it (#5381).
            retire_entry_secret(goal)
            goal.delete()


def set_character_goals(
    *,
    character: "CharacterSheet",
    goals: list["GoalInputData"],
) -> list[CharacterGoal]:
    """Set the character's active goals to ``goals``, with no limit on how often (#5381).

    Each row is ``GoalInputData``. A row with an ``id`` changes that goal in place, so
    its journal entries and record stay with it, and makes an inactive goal active again.
    A row without one is a new goal. An active goal the list leaves out is deleted, or
    made inactive when it has a record on it. Completed, failed and abandoned goals are
    never touched. The points are checked by ``validate_goal_points`` against the
    character's total and limit for one goal.

    A goal keeps its number; a new goal takes the number after the highest the
    character holds, records included.

    Raises:
        GoalError: an unknown ``id``, a row with no title, or points the check refuses.

    Returns:
        The character's active goals, in number order.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    with transaction.atomic():
        # One writer at a time for this character: the check reads the held goals and
        # then writes, and two saves at once could each pass and together exceed the total.
        CharacterSheet.objects.select_for_update().filter(pk=character.pk).exists()

        held = {goal.pk: goal for goal in CharacterGoal.objects.filter(character=character)}
        rows = _clean_goal_rows(goals, held)
        rules = get_goal_point_rules(character)
        validate_goal_points([row.points for row in rows], total=rules.total, limit=rules.limit)

        _retire_unlisted(held, {row.goal.pk for row in rows if row.goal is not None})

        # The highest number among every goal still held (records included), counted
        # once, so a new goal never lands on a taken number.
        last_ordinal = max((goal.ordinal for goal in held.values()), default=0)

        for row in rows:
            goal = row.goal
            if goal is None:
                last_ordinal += 1
                goal = CharacterGoal(character=character, ordinal=last_ordinal)
            goal.title = row.title
            goal.description = row.description
            goal.points = row.points
            goal.status = GoalStatus.ACTIVE
            if row.visibility is not None:
                # The one writer of the visibility columns saves the goal, and with it
                # a rumor's secret (#5381).
                set_entry_visibility(goal, row.visibility)
            else:
                goal.save()
                # A rumor repeats the goal's words, so an edit rewrites it (call 94).
                sync_rumor_secret(goal)

    return list(
        CharacterGoal.objects.filter(character=character, status=GoalStatus.ACTIVE).order_by(
            "ordinal"
        )
    )


# --- Written progress and completion ---------------------------------------------------


def log_goal_progress(
    *,
    character: "CharacterSheet",
    goal: CharacterGoal | None,
    title: str,
    content: str,
    is_public: bool = False,
) -> GoalJournal:
    """Create a goal-progress journal entry and grant weekly-capped XP.

    The entry records progress on one goal (#5381); ``goal`` may be ``None`` for a
    reflection that names none. The first ``len(GOAL_LOG_XP)`` entries each game week
    grant XP to the character's account; entries past the cap are recorded with
    ``xp_awarded=0``.

    This is the one journal and the one XP path for a character's personal entries. A
    caller that writes an entry about something other than a goal passes ``goal=None``
    and links the entry from its own side (``world.quirks.services.log_quirk_entry``
    does, for a like or a struggle). Such an entry counts against the same weekly cap,
    earns no reverie, and reads "Journal entry: <title>" in the XP record, where an entry
    that names a goal reads "Goal progress: <title>".

    Written progress on a goal is one of the three sources of a reverie (#5381 ruling
    38): an entry that names a goal asks ``earn_reverie`` for the goal source's reverie,
    which pays the week's first and, while the character holds their limit, waits for a
    later entry (ruling 41). A reflection that names no goal earns none.

    Raises:
        GoalError: ``goal`` is another character's.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415
    from world.magic.services.gain import account_for_sheet  # noqa: PLC0415
    from world.progression.services.awards import award_xp  # noqa: PLC0415
    from world.quirks.constants import EntryKind  # noqa: PLC0415
    from world.quirks.services import earn_reverie  # noqa: PLC0415

    if goal is not None and goal.character_id != character.pk:
        raise GoalError.unknown_goal()

    game_week = get_current_game_week()
    # The roster tenure names the player, so a writer nobody is logged in as still earns (#5288).
    account = account_for_sheet(character)

    with transaction.atomic():
        # Serialize concurrent grants for this character so the weekly cap can't
        # be exceeded by simultaneous requests (the count below is otherwise a
        # read-then-write race — #3004 fix round 1). Locking the count query
        # itself would not work: SELECT ... FOR UPDATE over zero matching rows
        # locks nothing, which is exactly the case on a character's first entry
        # of the week. There is no weekly tracker row to lock (unlike
        # world.journals's WeeklyJournalXP), so lock the character's own row.
        CharacterSheet.objects.select_for_update().filter(pk=character.pk).exists()

        already_awarded = GoalJournal.objects.filter(
            character=character,
            game_week=game_week,
            xp_awarded__gt=0,
        ).count()

        if account is not None and already_awarded < len(GOAL_LOG_XP):
            xp_amount = GOAL_LOG_XP[already_awarded]
        else:
            xp_amount = 0

        journal = GoalJournal.objects.create(
            character=character,
            goal=goal,
            title=title,
            content=content,
            is_public=is_public,
            xp_awarded=xp_amount,
            game_week=game_week,
        )

        if xp_amount > 0 and account is not None:
            award_xp(
                account=account,
                amount=xp_amount,
                description=(
                    GOAL_LOG_XP_DESCRIPTION if goal is not None else JOURNAL_ENTRY_XP_DESCRIPTION
                ).format(title=title),
                character=character,
            )

        if goal is not None:
            earn_reverie(character, EntryKind.GOAL)

    return journal


def complete_goal(goal: CharacterGoal) -> GoalCompletion:
    """Mark an active goal completed, and pay the month's first completion (#5381).

    No GM signs off: the player says the goal is done. The first goal a character
    completes in a calendar month of real time pays ``QuirkConfig.goal_completion_xp``
    (10) through ``award_xp``; later completions that month pay none. Which is first is read from
    ``completed_at`` on the character's other goals, and a completed goal can be neither
    edited nor deleted, so a month pays once.

    Completing a goal is a moment (#5618): it kindles her victory where she is.

    Raises:
        GoalError: the goal is not active.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415
    from world.magic.services.gain import account_for_sheet  # noqa: PLC0415
    from world.magic.services.kindling_moments import kindle_situation  # noqa: PLC0415
    from world.progression.services.awards import award_xp  # noqa: PLC0415
    from world.quirks.models import QuirkConfig  # noqa: PLC0415

    sheet = goal.character
    account = account_for_sheet(sheet)
    completion_xp = QuirkConfig.get_singleton().goal_completion_xp

    with transaction.atomic():
        # One completion at a time for this character, so two at once cannot both read
        # "none yet this month" and both pay.
        CharacterSheet.objects.select_for_update().filter(pk=sheet.pk).exists()

        if not CharacterGoal.objects.filter(pk=goal.pk, status=GoalStatus.ACTIVE).exists():
            raise GoalError.not_active()

        now = timezone.now()
        month_start = timezone.localtime(now).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        completed_this_month = (
            CharacterGoal.objects.filter(
                character=sheet,
                status=GoalStatus.COMPLETED,
                completed_at__gte=month_start,
            )
            .exclude(pk=goal.pk)
            .exists()
        )

        goal.status = GoalStatus.COMPLETED
        goal.completed_at = now
        goal.save(update_fields=["status", "completed_at", "updated_at"])

        xp_awarded = 0
        if not completed_this_month and account is not None and completion_xp > 0:
            award_xp(
                account=account,
                amount=completion_xp,
                description=f"Goal completed: {goal.title}",
                character=sheet,
            )
            xp_awarded = completion_xp

    # Outside the transaction, so only a goal that became completed is a moment.
    kindle_situation([sheet], Situation.GOAL_COMPLETED)
    return GoalCompletion(goal=goal, xp_awarded=xp_awarded)


# --- The bonus a goal gives a check ----------------------------------------------------


def get_goal_bonus(goal: CharacterGoal) -> int:
    """
    The bonus one goal gives a check its owner says is about it (#5381 ruling 44), in
    percent of a rank at the owner's level (#6099).

    The goal's own points, plus the flat ``goal_points/flat_bonus`` lever, then scaled by
    the ``goal_percent/all`` lever, in whole percents and never below 0. Goals are never
    added together. A goal that is not active gives nothing.
    """
    if goal.status != GoalStatus.ACTIVE:
        return 0
    sheet = goal.character
    flat = lever_total(sheet, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_FLAT_BONUS_TARGET_NAME)
    percent = lever_total(sheet, GOAL_PERCENT_CATEGORY_NAME, GOAL_PERCENT_ALL_TARGET_NAME)
    return scale_by_percent(max(0, goal.points + flat), percent)


def get_daily_application_budget(character: "CharacterSheet") -> int:
    """How many rolls a day this character may make with a goal's bonus (#940, #5381 call 92).

    One budget for the character across all goals: ``DEFAULT_APPLICATIONS_PER_DAY`` (1)
    plus the ``goal_points/applications_per_day`` lever. The check context
    (``world.quirks.check_context.open_check_context``) asks ``use_goal_bonus`` for each
    roll, and the uses are counted on ``GoalBonusUsage``.
    """
    return DEFAULT_APPLICATIONS_PER_DAY + lever_total(
        character, GOAL_POINTS_CATEGORY_NAME, GOAL_POINTS_APPLICATIONS_PER_DAY_TARGET_NAME
    )


def _goal_bonus_day() -> date:
    """The day a goal bonus used now is counted on: this server date."""
    return timezone.now().date()


def goal_bonuses_used_today(character: "CharacterSheet") -> int:
    """How many goal bonuses the character has used this server date (#5381).

    Read from ``GoalBonusUsage``. A character with no row, or whose row is for an earlier
    date, has used none; reading never writes the row.
    """
    usage = GoalBonusUsage.objects.filter(pk=character.pk).values_list("day", "used").first()
    if usage is None or usage[0] != _goal_bonus_day():
        return 0
    return usage[1]


def use_goal_bonus(character: "CharacterSheet") -> bool:
    """Count one use of a goal's bonus against the day's budget, when the budget allows.

    A goal's bonus is used when a check is rolled with it (the owner's ruling of
    2026-12-06), wherever the roll is made: in a stored scene, an ephemeral one, a very
    private interaction or outside any interaction. So the roll's own code calls this
    immediately before the roll, in the roll's transaction, and rolls with the bonus only
    on True. A roll that is then stopped before it is made calls
    ``return_goal_bonus_use``.

    The count and the budget are read and written under the character sheet's row lock,
    which is held until the roll's transaction ends. Two rolls at once therefore cannot
    both pass: the second waits, then reads the first one's use.

    Returns:
        True when a use was counted, False when the day's budget is already used.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    budget = get_daily_application_budget(character)
    with transaction.atomic():
        CharacterSheet.objects.select_for_update().filter(pk=character.pk).exists()
        # Read from the database under the lock and written back as a whole value, never
        # as "one more than the row in memory": a row in the identity map keeps a value an
        # enclosing transaction rolled back.
        used = goal_bonuses_used_today(character)
        if used >= budget:
            return False
        GoalBonusUsage.objects.update_or_create(
            character=character, defaults={"day": _goal_bonus_day(), "used": used + 1}
        )
    return True


def return_goal_bonus_use(character: "CharacterSheet") -> None:
    """Give back one use counted for a roll that then did not happen (#5381).

    Only ``world.quirks.check_context.release_check_context`` calls this, for a check
    context that was opened with a goal's bonus and whose roll was stopped before it was
    made. A use counted on an earlier date is not given back: that day's budget is over.
    """
    from world.character_sheets.models import CharacterSheet  # noqa: PLC0415

    with transaction.atomic():
        CharacterSheet.objects.select_for_update().filter(pk=character.pk).exists()
        used = goal_bonuses_used_today(character)
        if used <= 0:
            return
        GoalBonusUsage.objects.update_or_create(
            character=character, defaults={"day": _goal_bonus_day(), "used": used - 1}
        )
