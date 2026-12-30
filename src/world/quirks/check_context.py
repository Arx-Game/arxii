"""The check context: saying which goal or quirk a roll is about, and spending a reverie
on it (#5381 step 3).

A quirk or a goal never calls for a check of its own. The player is already making a check,
and says it is about one goal, one like or struggle, or both (ruling 22), and may spend a
reverie on it (ruling 35). Every roll path calls the same pair:

1. ``open_check_context`` before the roll. It checks the entries are the roller's own and
   active, uses the goal's bonus within the day's budget, reads the tag's difficulty
   lever, and takes the reverie. The caller adds the three numbers it returns to its roll.
2. ``settle_check_context`` after the roll, with the result. It writes the ``TaggedCheck``,
   pays a reverie earning on a success, and runs the crashout on a failure
   (``run_crashout``: fatigue, Dismay, the conditions the roller's cards name, and one
   line to the player alone).

A roll with no context calls neither, and behaves exactly as it did before.

A tagged roll is also a moment that kindles a resonance (#5618), for the roller alone and
only where she holds a resonance with a row for it (``kindle_situation``):

* **A roll about a goal** (victory) is kindled as the context opens, so a cast already has
  the power of it. A success raises it to what the result gives, a partial success leaves it,
  and a failure takes back what this try lit and nothing earned before (ruling 32).
* **Another try** (determination): a try that follows a failed roll about the same goal or
  quirk in this room kindles as it opens and stays whatever the result. The failure itself
  kindles nothing. The room remembers the failure in memory (``LineCooldowns``), per character
  and per entry, until a success at that entry or the end of the scene.
* **A like** (joy) is kindled only by a success.

A stopped roll takes back everything opening it lit, and is not remembered as a failure.

The day's budget of goal bonuses is counted from use, never from a ``TaggedCheck`` (the
owner's ruling of 2026-12-06): ``world.goals.services.use_goal_bonus`` counts one as the
context opens, whether or not the scene stores anything, and ``release_check_context``
gives it back for a roll that was stopped before it was made.

An action declared now and rolled later (a scene action waiting for its target, a combat
action waiting for the round) keeps its context in a ``StoredCheckContext``:
``store_check_context`` when it is declared, ``open_stored_check_context`` when it rolls.
A combat round row is rewritten by every declaration, so combat also reads a context to
keep it across a passive call (``read_stored_check_context``), carries it to the row a
held technique rolls from (``move_stored_check_context``), and drops what a resolved round
or an ended fight left unrolled (``release_unrolled_combat_contexts``).

For every rule here a roll succeeds when its FINAL result, after any lift, is Success or
better and fails when it is Failure or worse. A Partial Success neither earns nor costs
(ruling 28).
"""

from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from django.db import transaction
from django.utils import timezone

from actions.constants import ActionCategory
from world.checks.constants import FAILURE_TIER_MAX_LEVEL, SUCCESS_TIER_MIN_LEVEL
from world.checks.services import own_level_points
from world.covenants.perks.constants import Situation
from world.goals.constants import GoalStatus
from world.mechanics.constants import (
    CRASHOUT_CATEGORY_NAME,
    CRASHOUT_FATIGUE_PERCENT_TARGET_NAME,
    TAGGED_CHECK_TIER_CATEGORY_NAME,
    TAGGED_CHECK_TIER_LIKE_TARGET_NAME,
    TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME,
)
from world.mechanics.levers import lever_total, scale_by_percent
from world.narrative.line_cooldowns import FAILED_TRY_MINUTES, failed_try_key
from world.progression.services.skill_development import get_character_path_level
from world.quirks.constants import CRASHOUT_LINE, CRASHOUT_POOL_WORDS, QuirkKind, QuirkStatus
from world.quirks.models import Quirk, QuirkConfig, StoredCheckContext, TaggedCheck
from world.quirks.services import earn_reverie, return_reverie, spend_reverie
from world.quirks.types import CheckContext, OpenedCheckContext, QuirkError
from world.scenes.action_constants import DIFFICULTY_BAND_STEP

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.character_sheets.models import CharacterSheet
    from world.checks.models import CheckType
    from world.checks.outcome_models import ConsequenceOutcome
    from world.checks.types import CheckResult
    from world.combat.models import CombatEncounter, CombatRoundAction
    from world.conditions.models import ConditionTemplate
    from world.goals.models import CharacterGoal
    from world.magic.models import RecordedAct
    from world.narrative.line_cooldowns import LineCooldowns
    from world.scenes.action_models import SceneActionRequest
    from world.scenes.models import Interaction

#: The three fields every roll path's request names the same way.
TAG_GOAL_FIELD = "tag_goal_id"
TAG_QUIRK_FIELD = "tag_quirk_id"
SPEND_REVERIE_FIELD = "spend_reverie"

#: Each quirk kind's difficulty lever target.
_TIER_LEVER_TARGET: dict[str, str] = {
    QuirkKind.LIKE: TAGGED_CHECK_TIER_LIKE_TARGET_NAME,
    QuirkKind.STRUGGLE: TAGGED_CHECK_TIER_STRUGGLE_TARGET_NAME,
}


# --- Reading a request ------------------------------------------------------------------


def _entry_id(raw: object) -> int | None:
    """An id as a request sends it: an int on the web, a string on telnet, or nothing."""
    if raw in (None, ""):
        return None
    try:
        return int(raw)  # type: ignore[call-overload]
    except (TypeError, ValueError):
        return -1


def check_context_from_ids(
    sheet: CharacterSheet,
    *,
    goal_id: object = None,
    quirk_id: object = None,
    spend_reverie: bool = False,
) -> CheckContext | None:
    """The context a request names, or None when it names nothing.

    Reads the three request fields every roll path shares (``tag_goal_id``,
    ``tag_quirk_id``, ``spend_reverie``) for ``sheet``, the character rolling.

    Raises:
        QuirkError: the goal or the quirk is not this character's, or is not active.
    """
    from world.goals.models import CharacterGoal  # noqa: PLC0415

    goal_pk = _entry_id(goal_id)
    quirk_pk = _entry_id(quirk_id)
    goal = None
    if goal_pk is not None:
        goal = CharacterGoal.objects.filter(pk=goal_pk, character=sheet).first()
        if goal is None:
            raise QuirkError.unknown_goal()
    quirk = None
    if quirk_pk is not None:
        quirk = Quirk.objects.filter(pk=quirk_pk, character=sheet).first()
        if quirk is None:
            raise QuirkError.unknown_quirk()
    context = CheckContext(goal=goal, quirk=quirk, spend_reverie=bool(spend_reverie))
    if context.is_empty:
        return None
    validate_check_context(sheet, context)
    return context


def validate_check_context(sheet: CharacterSheet, context: CheckContext) -> None:
    """Refuse a context whose goal or quirk is not the roller's own, or is not active.

    Raises:
        QuirkError: naming the first entry that fails.
    """
    goal = context.goal
    if goal is not None:
        if goal.character_id != sheet.pk:
            raise QuirkError.unknown_goal()
        if goal.status != GoalStatus.ACTIVE:
            raise QuirkError.goal_not_active()
    quirk = context.quirk
    if quirk is not None:
        if quirk.character_id != sheet.pk:
            raise QuirkError.unknown_quirk()
        if quirk.status != QuirkStatus.ACTIVE:
            raise QuirkError.quirk_not_active()


# --- Before the roll --------------------------------------------------------------------


def _use_goal_bonus(sheet: CharacterSheet, goal: CharacterGoal | None) -> int:
    """The points the named goal gives this roll: its percent of a rank at the character's
    own level (#6099), while the day's budget has a use
    left, and that use is counted here (call 92, as the owner corrected it on 2026-12-06).

    One budget for the character across all goals, counted by
    ``world.goals.services.use_goal_bonus`` under the sheet's row lock. A goal whose bonus
    comes to 0 uses nothing, and a roll made after the budget is used gets 0.
    """
    from world.goals.services import get_goal_bonus, use_goal_bonus  # noqa: PLC0415

    if goal is None:
        return 0
    percent = get_goal_bonus(goal)
    bonus = own_level_points(Decimal(percent) / 10, get_character_path_level(sheet.character))
    if bonus <= 0 or not use_goal_bonus(sheet):
        return 0
    return bonus


def _tag_difficulty_shift(sheet: CharacterSheet, quirk: Quirk | None) -> int:
    """Points a tagged quirk adds to the roll's difficulty: one band for each tier of the
    kind's lever (``tagged_check_tier/like`` or ``/struggle``). 0 with no card."""
    if quirk is None:
        return 0
    tiers = lever_total(sheet, TAGGED_CHECK_TIER_CATEGORY_NAME, _TIER_LEVER_TARGET[quirk.kind])
    return DIFFICULTY_BAND_STEP * tiers


def _newest_recorded_act_id(sheet: CharacterSheet) -> int:
    """The id of the newest act recorded for ``sheet`` (#5327), or 0 when there is none."""
    from world.magic.models import RecordedAct  # noqa: PLC0415

    newest = (
        RecordedAct.objects.filter(character_sheet=sheet)
        .order_by("-pk")
        .values_list("pk", flat=True)
        .first()
    )
    return newest or 0


def _act_recorded_since(opened: OpenedCheckContext) -> RecordedAct | None:
    """The act the roll recorded for a resonance mark, when it has already written one:
    the roller's first act newer than the one that was newest when the context opened."""
    from world.magic.models import RecordedAct  # noqa: PLC0415

    return (
        RecordedAct.objects.filter(character_sheet=opened.sheet, pk__gt=opened.last_recorded_act_id)
        .order_by("pk")
        .first()
    )


def _entry_keys(
    sheet: CharacterSheet, goal: CharacterGoal | None, quirk: Quirk | None
) -> list[tuple[str, int, str, int]]:
    """The key each tagged entry's failed try waits under in a room (#5618)."""
    return [
        failed_try_key(sheet.pk, kind, entry.pk)
        for kind, entry in (("goal", goal), ("quirk", quirk))
        if entry is not None
    ]


def _room_cooldowns(sheet: CharacterSheet) -> LineCooldowns | None:
    """The in-memory record of the room ``sheet``'s character is in, or None."""
    character = sheet.character
    room = character.location if character is not None else None
    if room is None or not hasattr(room, "line_cooldowns"):
        return None
    return room.line_cooldowns


def open_check_context(
    sheet: CharacterSheet,
    context: CheckContext,
    *,
    check_type: CheckType | None,
) -> OpenedCheckContext:
    """Make ``context`` ready for ``sheet``'s roll, and take what it costs (#5381 step 3).

    Call it immediately before the roll, in the roll's own transaction, and pass the
    result to ``settle_check_context`` after it.

    - The goal and the quirk must be the roller's own and active.
    - The goal's bonus (``get_goal_bonus``) is used when the day's budget allows: one
      use a day for the character across all goals, moved by the
      ``goal_points/applications_per_day`` lever. The use is counted here, under the
      sheet's row lock, for a roll anywhere: a scene that stores nothing counts as a
      stored one does. With the budget used the tag still counts, and the bonus is 0
      (call 92).
    - A like or a struggle moves the difficulty one band for each tier of its lever.
    - A reverie is taken now, when the roll happens. If the character holds none the roll
      goes ahead without the lift, and the record says no reverie was spent.
    - Kindles (#5618), before the roll so that the roll's own power has it: another try
      first, when a tagged entry's failure is remembered here, then the goal. What changed
      is kept on the result for the settle or the release.

    Raises:
        QuirkError: the goal or the quirk is not the roller's own, or is not active.
    """
    from world.magic.services.kindling_moments import kindle_situation  # noqa: PLC0415

    validate_check_context(sheet, context)
    cooldowns = _room_cooldowns(sheet)
    now = timezone.now()
    is_another_try = cooldowns is not None and any(
        cooldowns.is_waiting(key, now) for key in _entry_keys(sheet, context.goal, context.quirk)
    )
    try_again = kindle_situation([sheet], Situation.TRIED_AGAIN) if is_another_try else []
    goal_lit = kindle_situation([sheet], Situation.GOAL_ROLL) if context.goal else []
    return OpenedCheckContext(
        sheet=sheet,
        check_type=check_type,
        goal=context.goal,
        quirk=context.quirk,
        goal_bonus=_use_goal_bonus(sheet, context.goal),
        difficulty_shift=_tag_difficulty_shift(sheet, context.quirk),
        reverie_requested=context.spend_reverie,
        reverie_spent=context.spend_reverie and spend_reverie(sheet),
        last_recorded_act_id=_newest_recorded_act_id(sheet),
        is_another_try=is_another_try,
        try_again_moments=tuple(try_again),
        goal_moments=tuple(goal_lit),
    )


# --- After the roll ---------------------------------------------------------------------


def _stored_outcome_for(
    sheet: CharacterSheet, interaction: Interaction | None
) -> ConsequenceOutcome | None:
    """The roll most recently recorded for ``sheet`` against ``interaction``.

    A roll path records its main step last, so the newest row of the roller on the
    interaction is the roll the context rode.
    """
    if interaction is None:
        return None
    rows = [
        row
        for row in (
            *interaction.cached_combat_check_outcomes,
            *interaction.cached_action_check_outcomes,
        )
        if row.character_id == sheet.pk
    ]
    return max(rows, key=lambda row: row.pk) if rows else None


def _rolled_check_type(opened: OpenedCheckContext, check_result: CheckResult) -> CheckType | None:
    """The check the roll made, for the record: the result's own, else the one the context
    was opened for. A hand-built result may name none, and then the record keeps none."""
    from world.checks.models import CheckType  # noqa: PLC0415

    for candidate in (check_result.check_type, opened.check_type):
        if isinstance(candidate, CheckType):
            return candidate
    return None


# --- The crashout -----------------------------------------------------------------------


def crashout_pool(check_type: CheckType | None) -> str:
    """The fatigue pool a crashout on ``check_type`` lands in (ruling 25, call 96).

    The social pool when the check's category is marked social
    (``CheckCategory.is_social``), the mental pool for every other check. Never the
    physical pool.
    """
    if check_type is not None and check_type.category.is_social:
        return ActionCategory.SOCIAL
    return ActionCategory.MENTAL


def crashout_fatigue_for(sheet: CharacterSheet) -> int:
    """The fatigue one crashout adds to ``sheet`` (ruling 25).

    ``QuirkConfig.crashout_fatigue`` (a flat 10, never a share of capacity), more or less
    by the character's ``crashout/fatigue_percent`` lever. Percentages add: a card at -50
    makes it 5, a card at +200 makes it 30, and both together 25. A part of a point is
    dropped, and a total of -100 or lower makes it 0.
    """
    return scale_by_percent(
        QuirkConfig.get_singleton().crashout_fatigue,
        lever_total(sheet, CRASHOUT_CATEGORY_NAME, CRASHOUT_FATIGUE_PERCENT_TARGET_NAME),
    )


def crashout_line(pool: str, zone: str) -> str:
    """The one line a crashout tells its player (ruling 26), for ``pool`` now in ``zone``.

    The owner's wording: "You become more socially fatigued. <New state>." with the
    fatigue zone's own name as the new state, and "mentally" for the mental pool. It
    names no goal, no quirk and no reason.
    """
    from world.fatigue.constants import FatigueZone  # noqa: PLC0415

    return CRASHOUT_LINE.format(pool_word=CRASHOUT_POOL_WORDS[pool], zone=FatigueZone(zone).label)


def _crashout_condition_amounts(
    sheet: CharacterSheet, *, about_a_goal: bool
) -> list[tuple[ConditionTemplate, int]]:
    """Each condition one crashout builds on ``sheet``, with its amount before any build rate.

    Dismay first: ``QuirkConfig.crashout_dismay`` points of the condition the config links,
    and nothing while staff have linked none. Then every row of a card the character holds
    (``DistinctionCrashoutCondition``; a cover story grants nothing, so its card is not
    read). A row that needs a goal applies only when the failed roll was ``about_a_goal``.
    Amounts for one condition are added together, so it is built once: Hubris's row names
    Dismay itself, and its 10 joins the 2.
    """
    from world.distinctions.models import DistinctionCrashoutCondition  # noqa: PLC0415

    config = QuirkConfig.get_singleton()
    conditions: dict[int, ConditionTemplate] = {}
    amounts: dict[int, int] = {}

    def add(condition: ConditionTemplate, amount: int) -> None:
        if amount <= 0:
            return
        conditions[condition.pk] = condition
        amounts[condition.pk] = amounts.get(condition.pk, 0) + amount

    if config.dismay_condition is not None:
        add(config.dismay_condition, config.crashout_dismay)
    rows = DistinctionCrashoutCondition.objects.filter(
        distinction__character_grants__character=sheet,
        distinction__character_grants__is_cover=False,
    )
    if not about_a_goal:
        rows = rows.filter(needs_goal_tag=False)
    for row in rows.select_related("condition").order_by("distinction__name", "pk"):
        add(row.condition, row.amount)
    return [(conditions[pk], amount) for pk, amount in amounts.items()]


def _build_condition(character: ObjectDB, condition: ConditionTemplate, amount: int) -> None:
    """Add ``amount`` of ``condition`` to ``character``, as a dose of drink is added
    (``world.conditions.intoxication_service.imbibe``).

    A character with no instance has the condition applied at ``amount``; one who has it
    has it advanced by ``amount``, and climbs its stages by their thresholds. Each gain
    takes exactly one of the two branches, so the bearer's build rate for the condition
    scales it once. An application that lands nothing (a build rate of -100 or lower, a
    resist, a prevention) returns no instance, and there is nothing further to do.

    A first application reads its stage from the points that landed
    (``set_stage_from_severity``), as every later gain does: ``apply_condition`` alone
    starts a staged condition at its first stage whatever the points, which would put a
    first crashout's 2 Dismay at Alas, below Alas's own threshold.
    """
    from world.conditions.services import (  # noqa: PLC0415
        advance_condition_severity,
        apply_condition,
        get_condition_instance,
        set_stage_from_severity,
    )

    active = get_condition_instance(character, condition)
    if active is not None:
        advance_condition_severity(active, amount)
        return
    applied = apply_condition(character, condition, severity=amount).instance
    if applied is not None:
        set_stage_from_severity(applied)


@transaction.atomic
def run_crashout(
    sheet: CharacterSheet,
    tagged_check: TaggedCheck,
    check_result: CheckResult,
) -> None:
    """The crashout: what a failed roll about a goal, a like or a struggle costs (ruling 25).

    ``settle_check_context`` calls it once for a tagged roll whose final result is Failure
    or worse, never for a Partial Success and never twice for one stored action.
    ``tagged_check`` holds the goal and the quirk; in an ephemeral scene it is an unsaved
    row (``pk`` is None), because nothing is stored there, and the crashout still runs.
    ``check_result`` is the final result, and its check type's category says whether the
    roll was social.

    In order:

    1. Fatigue (``crashout_fatigue_for``) goes into the social pool for a social check
       and the mental pool for any other (``crashout_pool``), as flat points with no
       cost scaling and no collapse check.
    2. Each condition the crashout builds (``_crashout_condition_amounts``: Dismay, then
       the roller's cards) is added through the conditions services, so the bearer's
       build rate applies to each.
    3. The player, and nobody else, is told the owner's line with the pool's new zone
       (``crashout_line``), once the roll's transaction commits. It is sent whether or
       not the zone changed, and only when fatigue was added: the line says the
       character is more fatigued. Nothing is sent to the room and nothing is added to
       any frame another player receives (ruling 26); the fatigue and the conditions
       show through their own surfaces.
    """
    from world.fatigue.services import add_fatigue_points, get_fatigue_zone  # noqa: PLC0415
    from world.magic.services.gain_fatigue import tell_player  # noqa: PLC0415

    pool = crashout_pool(check_result.check_type)
    fatigue = crashout_fatigue_for(sheet)
    if fatigue > 0:
        add_fatigue_points(sheet, pool, fatigue)

    character = sheet.character
    about_a_goal = tagged_check.goal_id is not None
    for condition, amount in _crashout_condition_amounts(sheet, about_a_goal=about_a_goal):
        _build_condition(character, condition, amount)

    if fatigue > 0:
        tell_player(sheet, crashout_line(pool, get_fatigue_zone(sheet, pool)))


def _unsaved_tagged_check(  # noqa: PLR0913 - the settle call's own arguments, passed on
    opened: OpenedCheckContext,
    check_result: CheckResult,
    interaction: Interaction | None,
    consequence_outcome: ConsequenceOutcome | None,
    recorded_act: RecordedAct | None,
    *,
    unstored: bool,
) -> TaggedCheck:
    """The ``TaggedCheck`` ``settle_check_context`` writes, built and not yet saved."""
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415

    sheet = opened.sheet
    linked = None if unstored or interaction is None else interaction
    return TaggedCheck(
        character=sheet,
        goal=opened.goal,
        quirk=opened.quirk,
        consequence_outcome=(
            None if unstored else consequence_outcome or _stored_outcome_for(sheet, linked)
        ),
        outcome=check_result.outcome,
        check_type=_rolled_check_type(opened, check_result),
        interaction=linked,
        interaction_timestamp=linked.timestamp if linked is not None else None,
        recorded_act=None if unstored else recorded_act or _act_recorded_since(opened),
        goal_bonus=opened.goal_bonus,
        reverie_spent=opened.reverie_spent,
        game_week=get_current_game_week(),
    )


def _settle_moments(opened: OpenedCheckContext, check_result: CheckResult) -> None:
    """What the roll's final result does to the moments of its tags (#5618).

    The strength of a moment raised here comes from the roll. The failure or success is
    remembered last, so a settle that raises on the way remembers nothing.
    """
    from world.magic.services.kindling_moments import (  # noqa: PLC0415
        kindle_situation,
        take_back_moments,
    )

    sheet = opened.sheet
    outcome = check_result.outcome
    level = check_result.success_level
    if level <= FAILURE_TIER_MAX_LEVEL:
        take_back_moments(opened.goal_moments)
    elif level >= SUCCESS_TIER_MIN_LEVEL:
        if opened.goal is not None:
            kindle_situation([sheet], Situation.GOAL_ROLL, outcome=outcome)
        if opened.quirk is not None and opened.quirk.kind == QuirkKind.LIKE:
            kindle_situation([sheet], Situation.LIKE_SUCCEEDED, outcome=outcome)
    if opened.is_another_try:
        kindle_situation([sheet], Situation.TRIED_AGAIN, outcome=outcome)

    cooldowns = _room_cooldowns(sheet)
    if cooldowns is None:
        return
    for key in _entry_keys(sheet, opened.goal, opened.quirk):
        if level <= FAILURE_TIER_MAX_LEVEL:
            cooldowns.start(key, timezone.now(), FAILED_TRY_MINUTES)
        elif level >= SUCCESS_TIER_MIN_LEVEL:
            cooldowns.forget(key)


def settle_check_context(  # noqa: PLR0913 - one keyword per thing a roll path may hold
    opened: OpenedCheckContext,
    check_result: CheckResult,
    *,
    interaction: Interaction | None = None,
    consequence_outcome: ConsequenceOutcome | None = None,
    recorded_act: RecordedAct | None = None,
    ephemeral: bool = False,
) -> TaggedCheck | None:
    """Record a roll made with an opened context, and pay or charge for its result.

    Call it once the roll has its final result and, where the path stores one, the roll's
    ``ConsequenceOutcome`` and interaction exist.

    - Writes one ``TaggedCheck``, pointing at the stored roll and the interaction, and
      keeping the result tier and the check that was rolled (the weekly run pays a card's
      development to that check's skills, ``world.quirks.rewards``). With no
      ``consequence_outcome`` given, the roller's newest recorded roll on ``interaction``
      is used, and with no ``recorded_act`` given, the act the roller recorded since the
      context opened. A path whose award runs after this calls ``link_recorded_act_on``.
      Nothing is written in an ephemeral scene (``ephemeral``, or an interaction
      that is never stored): the role-play is not kept, so neither is its record (call 89).
      The goal's bonus was already counted against the day's budget when the context
      opened, so it is counted there too.
    - Pays ``earn_reverie`` for a like or a struggle when the final result is Success or
      better (rulings 28, 38 and 40). A goal earns from written progress, never here.
    - Calls ``run_crashout`` when the roll was tagged and the final result is Failure or
      worse.
    - Settles the moments of a tagged roll (#5618, ``_settle_moments``), in an ephemeral
      scene too: a failure takes back what the goal lit, a success raises the goal's and
      kindles a like's, and another try's is raised whatever the result. A Partial Success
      does none of the first two and leaves the remembered failures as they were.

    Returns:
        The row written, or None when nothing was stored.
    """
    if not opened.has_record:
        return None
    sheet = opened.sheet
    unstored = ephemeral or (interaction is not None and interaction.is_unstored)
    tagged_check = _unsaved_tagged_check(
        opened,
        check_result,
        interaction,
        consequence_outcome,
        recorded_act,
        unstored=unstored,
    )
    if not unstored:
        tagged_check.save(force_insert=True)

    level = check_result.success_level
    if opened.quirk is not None and level >= SUCCESS_TIER_MIN_LEVEL:
        earn_reverie(sheet, opened.quirk.kind)
    if opened.is_tagged and level <= FAILURE_TIER_MAX_LEVEL:
        run_crashout(sheet, tagged_check, check_result)
    if opened.is_tagged:
        _settle_moments(opened, check_result)
    return None if unstored else tagged_check


def link_recorded_act_on(sheet: CharacterSheet, interaction: Interaction) -> None:
    """Point ``sheet``'s tagged check on ``interaction`` at the act the same roll recorded
    for a resonance mark, when it recorded one (call 89).

    A roll path calls this after its kindled deed award, which runs after the roll has
    settled. The act is the character's newest one written at or after the tagged check;
    a roll that earned no award row wrote none, and the link stays empty.
    """
    from world.magic.models import RecordedAct  # noqa: PLC0415

    tagged_check = next(
        (
            row
            for row in reversed(interaction.cached_tagged_checks)
            if row.character_id == sheet.pk
            and row.consequence_outcome_id is not None
            and row.recorded_act_id is None
        ),
        None,
    )
    if tagged_check is None:
        return
    act = (
        RecordedAct.objects.filter(character_sheet=sheet, created_at__gte=tagged_check.created_at)
        .order_by("-pk")
        .first()
    )
    if act is None:
        return
    tagged_check.recorded_act = act
    tagged_check.save(update_fields=["recorded_act"])


# --- A tag with no roll -----------------------------------------------------------------


def tag_interaction(
    sheet: CharacterSheet, context: CheckContext, interaction: Interaction | None
) -> TaggedCheck | None:
    """Record that an interaction with no roll is about a goal, a like or a struggle.

    It rides the pose submit (call 95). The row has no stored roll: it shows in the entry's
    record with no result, uses no bonus, takes no reverie, earns nothing and costs
    nothing. Nothing is written for an interaction that is never stored.

    Raises:
        QuirkError: the goal or the quirk is not the writer's own, or is not active.
    """
    from world.game_clock.week_services import get_current_game_week  # noqa: PLC0415

    validate_check_context(sheet, context)
    if context.goal is None and context.quirk is None:
        return None
    if interaction is None or interaction.is_unstored:
        return None
    return TaggedCheck.objects.create(
        character=sheet,
        goal=context.goal,
        quirk=context.quirk,
        interaction=interaction,
        interaction_timestamp=interaction.timestamp,
        game_week=get_current_game_week(),
    )


# --- An action declared now and rolled later --------------------------------------------


def store_check_context(
    context: CheckContext | None,
    *,
    scene_action_request: SceneActionRequest | None = None,
    combat_round_action: CombatRoundAction | None = None,
) -> StoredCheckContext | None:
    """Keep ``context`` with a stored action until its roll happens.

    Exactly one stored action is given. A new declaration replaces the whole action, so
    whatever the action carried before is replaced, and None or an empty context leaves it
    carrying nothing. The caller has already checked the entries
    (``check_context_from_ids``); nothing is used or taken until the roll.
    """
    if (scene_action_request is None) == (combat_round_action is None):
        msg = "store_check_context takes exactly one stored action."
        raise ValueError(msg)
    lookup = (
        {"scene_action_request": scene_action_request}
        if scene_action_request is not None
        else {"combat_round_action": combat_round_action}
    )
    if context is None or context.is_empty:
        StoredCheckContext.objects.filter(**lookup).delete()
        return None
    stored, _ = StoredCheckContext.objects.update_or_create(
        **lookup,
        defaults={
            "goal": context.goal,
            "quirk": context.quirk,
            "spend_reverie": context.spend_reverie,
        },
    )
    return stored


def read_stored_check_context(*, combat_round_action: CombatRoundAction) -> CheckContext | None:
    """The context a stored combat action carries, left where it is. None when it has none.

    A combat declaration arrives as several calls that each rewrite the round's row (the
    focused action, then each passive), and a rewrite drops the row's context. A passive
    call reads it here first and stores it again, so the focused action keeps the context
    the player gave it. Nothing is checked, used or taken.
    """
    stored = (
        StoredCheckContext.objects.filter(combat_round_action=combat_round_action)
        .select_related("goal", "quirk")
        .first()
    )
    if stored is None:
        return None
    return CheckContext(goal=stored.goal, quirk=stored.quirk, spend_reverie=stored.spend_reverie)


def move_stored_check_context(*, source: CombatRoundAction, target: CombatRoundAction) -> None:
    """Carry a stored context from one combat round row to the row that will roll it.

    A technique held over several rounds is declared on one round's row and rolled from a
    copy of it in a later round. The context was given to that one action, so it goes with
    the copy: still one tagged check, on the action's first roll.
    """
    stored = StoredCheckContext.objects.filter(combat_round_action=source).first()
    if stored is None:
        return
    stored.combat_round_action = target
    stored.save(update_fields=["combat_round_action"])


def release_unrolled_combat_contexts(encounter: CombatEncounter) -> None:
    """Drop every context still stored on ``encounter``'s round rows: their rolls never came.

    A stored context is deleted as its roll opens it, so one that is left when a round has
    resolved, or when the fight has ended, belonged to an action that did not roll (the
    target left reach, the character was taken out first, the fight ended). Nothing was
    used or taken for it, so there is nothing to give back. A technique still being held
    for a later round keeps its context.
    """
    from world.combat.models import SustainedAction  # noqa: PLC0415

    held = SustainedAction.objects.filter(
        encounter=encounter, declared_action__isnull=False
    ).values("declared_action_id")
    StoredCheckContext.objects.filter(
        combat_round_action__participant__encounter=encounter
    ).exclude(combat_round_action__in=held).delete()


def open_stored_check_context(
    sheet: CharacterSheet,
    *,
    check_type: CheckType | None,
    scene_action_request: SceneActionRequest | None = None,
    combat_round_action: CombatRoundAction | None = None,
) -> OpenedCheckContext | None:
    """Open the context a stored action carries, as its roll happens. None when it has none.

    The stored row is deleted here, in the roll's transaction, so one stored action is one
    tagged check on its first roll: a second target of the same action finds nothing and
    rolls plain. An entry that was made inactive, or deleted, between the declaration and
    the roll is dropped without a refusal: the target has already answered, and the roll
    must go ahead.

    The day's goal bonus is asked for here and never at the declaration, so an action that
    is refused or never answered uses none. When two actions wait at once and the first to
    roll uses the day's last bonus, the second still rolls: without the bonus, tagged with
    its goal, and with 0 as the bonus on its record.
    """
    lookup = (
        {"scene_action_request": scene_action_request}
        if scene_action_request is not None
        else {"combat_round_action": combat_round_action}
    )
    stored = StoredCheckContext.objects.filter(**lookup).select_related("goal", "quirk").first()
    if stored is None:
        return None
    goal, quirk = stored.goal, stored.quirk
    if goal is not None and (goal.character_id != sheet.pk or goal.status != GoalStatus.ACTIVE):
        goal = None
    if quirk is not None and (quirk.character_id != sheet.pk or quirk.status != QuirkStatus.ACTIVE):
        quirk = None
    context = CheckContext(goal=goal, quirk=quirk, spend_reverie=stored.spend_reverie)
    stored.delete()
    if context.is_empty:
        return None
    return open_check_context(sheet, context, check_type=check_type)


def release_check_context(
    opened: OpenedCheckContext,
    *,
    scene_action_request: SceneActionRequest | None = None,
    combat_round_action: CombatRoundAction | None = None,
) -> None:
    """Undo ``open_check_context`` for a roll that was stopped before it was made.

    A reverie is taken and a goal's bonus is used when the roll happens, so a roll that
    does not happen takes and uses none: the reverie goes back, and so does the use of the
    day's goal bonus. What the open kindled is taken back too (#5618), and no failure is
    remembered. When a stored action is given, the context goes back onto it for the
    action's next roll.
    """
    from world.goals.services import return_goal_bonus_use  # noqa: PLC0415
    from world.magic.services.kindling_moments import take_back_moments  # noqa: PLC0415

    # Newest first: the goal's was kindled after the other try's.
    take_back_moments(opened.goal_moments)
    take_back_moments(opened.try_again_moments)

    if opened.reverie_spent:
        return_reverie(opened.sheet)
    if opened.goal_bonus > 0:
        return_goal_bonus_use(opened.sheet)
    if scene_action_request is None and combat_round_action is None:
        return
    store_check_context(
        CheckContext(
            goal=opened.goal,
            quirk=opened.quirk,
            # What the player asked for, not what was held: the next roll asks again.
            spend_reverie=opened.reverie_requested,
        ),
        scene_action_request=scene_action_request,
        combat_round_action=combat_round_action,
    )


# --- The player's own writing on a record -------------------------------------------------


def set_tagged_check_note(tagged_check: TaggedCheck, note: str) -> TaggedCheck:
    """Write the player's note on one use of an entry (ruling 16): free text of any length,
    replaced whole. The caller has checked the record is the player's own."""
    tagged_check.note = note.strip()
    tagged_check.save(update_fields=["note"])
    return tagged_check
