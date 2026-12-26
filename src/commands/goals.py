"""Goal authoring telnet command — the ``goal <subverb>`` namespace (#1350, #5381).

Each sub-verb is a form over one thin action (``actions/definitions/goals.py``), the same
seam the web ``CharacterGoalViewSet`` / ``GoalJournalViewSet`` use.

A goal is named by its number, as the list shows it: ``1``, ``2``. A character's
goals are one list (the owner's ruling of 2026-12-06 removed short term and long
term), and a goal keeps its number. A use in the record is named by the number the
record prints for it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from actions.definitions.goals import (
    AddGoalAction,
    ChangeGoalAction,
    CompleteGoalAction,
    DropGoalAction,
    ListGoalRecordAction,
    ListGoalsAction,
    LogGoalProgressAction,
    MakeGoalPrivateAction,
    MakeGoalRumorAction,
    MakeGoalWellKnownAction,
)
from actions.definitions.quirks import AnnotateTaggedCheckAction
from commands.command import ArxCommand
from commands.quirks import visibility_mark
from commands.syntax.forms import Form
from world.secrets.constants import LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.goals.models import CharacterGoal


def goal_line(goal: CharacterGoal, levels: dict[int, int]) -> str:
    """One goal as the list prints it: its name, its points, who can see it when that is
    not private (#5381), and its status when that is not active."""
    from world.goals.constants import GoalStatus  # noqa: PLC0415

    status = "" if goal.status == GoalStatus.ACTIVE else f" ({goal.get_status_display()})"
    seen_by = visibility_mark(goal, levels)
    return f"  [{goal.ordinal}] {goal.title} - {goal.points} pts{seen_by}{status}"


def goal_list_lines(sheet: CharacterSheet, goals: list[CharacterGoal]) -> list[str]:
    """A character's goals as a list prints them, under the points used of the total.

    Called by bare ``goal`` and by the ``sheet`` overview, so both print one line for
    one goal. Only an active goal's points count toward the total used.
    """
    from world.goals.constants import GoalStatus  # noqa: PLC0415
    from world.goals.services import get_total_goal_points  # noqa: PLC0415
    from world.secrets.entry_visibility import rumor_levels  # noqa: PLC0415

    used = sum(goal.points for goal in goals if goal.status == GoalStatus.ACTIVE)
    lines = [f"|wGoals: {used}/{get_total_goal_points(sheet)} points allocated|n"]
    if not goals:
        lines.append("No goals set.")
        return lines
    levels = rumor_levels(goals)
    for goal in goals:
        lines.append(goal_line(goal, levels))
        if goal.description:
            lines.append(f"      {goal.description}")
    return lines


def goal_help() -> str:
    """The help a player reads for ``goal``; its last line names the two quirk commands
    by the words their kinds are typed as."""
    like, struggle = LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES
    return f"""Set character goals and log progress toward them.

    A goal is named by its number, as the list shows it: ``goal set 2
    points=5``. Every write routes through the same actions the web uses: ``goal
    add``, ``goal set`` and ``goal drop`` change one goal and keep the rest;
    the server checks the points against your total and the most one goal may
    hold. Goals can be changed as often as you like. A goal is private until
    you make it a rumor or well known; ``{like.typed_plural}`` and ``{struggle.typed_plural}``
    are written with the ``{like.typed_word}`` and ``{struggle.typed_word}`` commands.
    """


class CmdGoal(ArxCommand):
    # The help a player reads; ``goal_help`` writes it.
    __doc__ = goal_help()

    key = "goal"
    aliases: list[str] = []
    locks = "cmd:all()"
    forms = (
        Form("", ListGoalsAction),
        Form("", ListGoalsAction, sub_verb="list"),
        Form("[title=<title>] [description=<description>]", AddGoalAction, sub_verb="add"),
        Form(
            "<goal> [title=<title>] [description=<description>]", ChangeGoalAction, sub_verb="set"
        ),
        Form("<goal>", DropGoalAction, sub_verb="drop"),
        Form("<goal>", CompleteGoalAction, sub_verb="complete"),
        Form(
            "[goal=<goal>] [like=<like>] [struggle=<struggle>] [title=<title>] [content=<content>]",
            LogGoalProgressAction,
            sub_verb="log",
        ),
        Form("<goal>", MakeGoalPrivateAction, sub_verb="private"),
        Form("<goal>", MakeGoalRumorAction, sub_verb="rumor"),
        Form("<goal>", MakeGoalWellKnownAction, sub_verb="wellknown"),
        Form("", ListGoalRecordAction, sub_verb="record"),
        Form("<goal>", ListGoalRecordAction, sub_verb="record"),
        Form("<record>=<note>", AnnotateTaggedCheckAction, sub_verb="note"),
    )
