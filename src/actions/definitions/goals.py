"""Goal authoring actions — set goals, log progress, complete a goal (#1350, #5381).

Thin REGISTRY Actions over the extracted ``world.goals.services`` write
functions; the web ViewSet and telnet ``CmdGoal`` converge on ``action.run()``
(ADR-0001).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class SetCharacterGoalsAction(Action):
    """Set a character's active goals, with no limit on how often (#5381)."""

    key: str = "set_character_goals"
    name: str = "Set Character Goals"
    icon: str = "target"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.goals.services import set_character_goals  # noqa: PLC0415
        from world.goals.types import GoalError  # noqa: PLC0415

        goals = kwargs.get("goals")
        # An empty list is a real save: it drops every active goal.
        if goals is None:
            return ActionResult(success=False, message="No goals provided.")
        try:
            active = set_character_goals(character=actor.sheet_data, goals=goals)
        except GoalError as exc:
            return ActionResult(success=False, message=exc.user_message)

        total_points = sum(g.points for g in active)
        return ActionResult(
            success=True,
            message=f"Goals set — {total_points} points allocated across {len(active)} goals.",
            data={"goal_ids": [g.pk for g in active], "total_points": total_points},
        )


@dataclass
class LogGoalProgressAction(Action):
    """Log a journal entry about progress on one goal (weekly-capped XP, #3004).

    Grants 1 XP for each of the first three entries a character logs per
    game week; entries past the cap are recorded but grant nothing.
    """

    key: str = "log_goal_progress"
    name: str = "Log Goal Progress"
    icon: str = "book-open"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.goals.services import log_goal_progress  # noqa: PLC0415
        from world.goals.types import GoalError  # noqa: PLC0415

        title = kwargs.get("title")
        content = kwargs.get("content")
        if not title or not content:
            return ActionResult(success=False, message="A title and content are required.")
        try:
            journal = log_goal_progress(
                character=actor.sheet_data,
                goal=kwargs.get("goal"),
                title=title,
                content=content,
                is_public=bool(kwargs.get("is_public", False)),
            )
        except GoalError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"You log progress: {journal.title}.",
            data={"journal_id": journal.pk},
        )


@dataclass
class CompleteGoalAction(Action):
    """Mark one of the character's active goals completed (#5381).

    No GM signs off. The first goal completed in a calendar month of real time pays
    XP, and the player reads the owner's line for it; a later one that month pays none.
    """

    key: str = "complete_goal"
    name: str = "Complete Goal"
    icon: str = "check-circle"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.goals.constants import GOAL_COMPLETION_XP_MESSAGE  # noqa: PLC0415
        from world.goals.models import CharacterGoal  # noqa: PLC0415
        from world.goals.services import complete_goal  # noqa: PLC0415
        from world.goals.types import GoalError  # noqa: PLC0415

        goal = CharacterGoal.objects.filter(
            pk=kwargs.get("goal_id"), character=actor.sheet_data
        ).first()
        try:
            if goal is None:
                raise GoalError.unknown_goal()
            completion = complete_goal(goal)
        except GoalError as exc:
            return ActionResult(success=False, message=exc.user_message)
        if completion.xp_awarded:
            message = GOAL_COMPLETION_XP_MESSAGE.format(xp=completion.xp_awarded)
        else:
            message = f"You complete a goal: {goal.title}."
        return ActionResult(
            success=True,
            message=message,
            data={"goal_id": goal.pk, "xp_awarded": completion.xp_awarded},
        )
