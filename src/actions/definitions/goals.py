"""Goal authoring actions — set goals, log progress, complete a goal (#1350, #5381).

Thin REGISTRY Actions over the extracted ``world.goals.services`` write
functions; the web ViewSet and telnet ``CmdGoal`` converge on ``action.run()``
(ADR-0001). The journal entry action also writes an entry about a like or a
struggle, through ``world.quirks.services.log_quirk_entry``: there is one journal.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import Flag, InputKind, Number, Record, Text
from actions.inputs.shapes import Shape, best_named
from actions.kwarg_parsing import id_kwarg
from actions.types import ActionResult, TargetType
from world.goals.constants import GoalStatus
from world.goals.models import CharacterGoal
from world.quirks.constants import QuirkKind
from world.quirks.models import Quirk, TaggedCheck

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.goals.types import GoalInputData


@dataclass(frozen=True)
class OwnGoal(Shape):
    """One of the character's own goals, by its number as the list shows it, else by the start
    of its title. ``active_only`` keeps to goals still being worked on. The web sends the
    goal's row number under ``<name>_id``."""

    active_only: bool = True

    def _rows(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[CharacterGoal]:
        rows = CharacterGoal.objects.filter(character=actor.sheet_data)
        if self.active_only:
            rows = rows.filter(status=GoalStatus.ACTIVE)
        return list(rows)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, CharacterGoal) and any(
            row.pk == value.pk for row in self._rows(actor)
        )

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip()
        rows = self._rows(actor)
        if typed.isascii() and typed.isdigit():
            return [row for row in rows if row.ordinal == int(typed)]
        return best_named(typed, rows, lambda each: [each.title])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        pk = id_kwarg(raw_id)
        return next((row for row in self._rows(actor) if row.pk == pk), None)


@dataclass(frozen=True)
class OwnQuirk(Shape):
    """One of the character's own likes or struggles, by its number among those of its kind as
    the quirk list shows it, else by the start of its name. The web sends the row number."""

    kind: str

    def _rows(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> list[Quirk]:
        return list(Quirk.objects.filter(character=actor.sheet_data, kind=self.kind).order_by("id"))

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, Quirk) and any(row.pk == value.pk for row in self._rows(actor))

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip()
        rows = self._rows(actor)
        if typed.isascii() and typed.isdigit():
            position = int(typed)
            return [rows[position - 1]] if 1 <= position <= len(rows) else []
        return best_named(typed, rows, lambda each: [each.name])

    def offered(self, actor: ObjectDB, bound: dict[str, Any]) -> list[Any] | None:
        return self._rows(actor)

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        pk = id_kwarg(raw_id)
        return next((row for row in self._rows(actor) if row.pk == pk), None)


@dataclass(frozen=True)
class OwnRecord(Shape):
    """One use in the character's own record, by the number ``goal record`` prints for it."""

    def _rows(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    ) -> Any:
        return TaggedCheck.objects.filter(character=actor.sheet_data)

    def admits(self, actor: ObjectDB, value: object, bound: dict[str, Any]) -> bool:
        return isinstance(value, TaggedCheck) and self._rows(actor).filter(pk=value.pk).exists()

    def named(self, actor: ObjectDB, text: str, bound: dict[str, Any]) -> list[Any]:
        typed = text.strip().lstrip("#")
        if not (typed.isascii() and typed.isdigit()):
            return []
        return list(self._rows(actor).filter(pk=int(typed)))

    def lookup_id(self, actor: ObjectDB, raw_id: object, suffix: str = "id") -> object | None:
        pk = id_kwarg(raw_id)
        return None if pk is None else self._rows(actor).filter(pk=pk).first()


_ACTIVE_GOAL = OwnGoal()
_ANY_GOAL = OwnGoal(active_only=False)


def _goal_row(goal: CharacterGoal) -> GoalInputData:
    """One held goal as ``set_character_goals`` reads it back, so a save keeps it."""
    return {
        "id": goal.pk,
        "title": goal.title,
        "description": goal.description,
        "points": goal.points,
    }


def _active_goal_rows(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
) -> list[GoalInputData]:
    goals = CharacterGoal.objects.filter(character=actor.sheet_data, status=GoalStatus.ACTIVE)
    return [_goal_row(goal) for goal in goals]


def _save_goals(
    actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
    goals: list[GoalInputData],
) -> ActionResult:
    """Save the character's active goals as ``goals`` and say what was saved."""
    from world.goals.services import set_character_goals  # noqa: PLC0415
    from world.goals.types import GoalError  # noqa: PLC0415

    try:
        active = set_character_goals(character=actor.sheet_data, goals=goals)
    except GoalError as exc:
        return ActionResult(success=False, message=exc.user_message)
    total_points = sum(g.points for g in active)
    return ActionResult(
        success=True,
        message=f"Goals set: {total_points} points across {len(active)} goals.",
        data={"goal_ids": [g.pk for g in active], "total_points": total_points},
    )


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
        goals = kwargs.get("goals")
        # An empty list is a real save: it drops every active goal.
        if goals is None:
            return ActionResult(success=False, message="No goals provided.")
        return _save_goals(actor, goals)


@dataclass
class LogGoalProgressAction(Action):
    """Log a journal entry about one goal, like or struggle (weekly-capped XP, #3004).

    Grants 1 XP for each of the first three entries a character logs per
    game week; entries past the cap are recorded but grant nothing. The cap is one
    count across every entry, whatever it is about.

    Kwargs: ``title``, ``content``, ``is_public``, and at most one of ``goal`` (a
    ``CharacterGoal``) and ``quirk`` (a ``Quirk``, #5381: a player writes about a like or
    a struggle as about a goal). An entry is about at most one thing, so a request that
    names both is refused; one that names neither is a reflection.
    """

    key: str = "log_goal_progress"
    name: str = "Log Goal Progress"
    icon: str = "book-open"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    # Typed: ``goal=2 title=... content=...``, with ``like=1`` or ``struggle=1`` in place of the
    # goal and ``/public`` to publish it. The web names the goal or the quirk under ``goal`` and
    # ``quirk``, and says ``is_public``; those are the same things, not inputs.
    inputs: ClassVar[dict[str, InputKind]] = {
        "goal": Record(_ANY_GOAL, optional=True),
        "like": Record(OwnQuirk(QuirkKind.LIKE), optional=True),
        "struggle": Record(OwnQuirk(QuirkKind.STRUGGLE), optional=True),
        "title": Text(),
        "content": Text(),
        "public": Flag(),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.goals.services import log_goal_progress  # noqa: PLC0415
        from world.goals.types import GoalError  # noqa: PLC0415
        from world.quirks.constants import QuirkKind  # noqa: PLC0415
        from world.quirks.services import log_quirk_entry  # noqa: PLC0415
        from world.quirks.types import QuirkError  # noqa: PLC0415

        title = kwargs.get("title")
        content = kwargs.get("content")
        if not title or not content:
            return ActionResult(success=False, message="A title and content are required.")
        goal = kwargs.get("goal")
        quirks = [
            each
            for each in (kwargs.get("quirk"), kwargs.get("like"), kwargs.get("struggle"))
            if each is not None
        ]
        quirk = quirks[0] if quirks else None
        is_public = bool(kwargs.get("is_public") or kwargs.get("public"))
        if len(quirks) > 1 or (goal is not None and quirk is not None):
            return ActionResult(success=False, message=QuirkError.entry_about_one().user_message)
        try:
            if quirk is not None:
                journal = log_quirk_entry(
                    character=actor.sheet_data,
                    quirk=quirk,
                    title=title,
                    content=content,
                    is_public=is_public,
                )
                kind = QuirkKind(quirk.kind).names.lower
                message = f"You write about your {kind}: {journal.title}."
            else:
                journal = log_goal_progress(
                    character=actor.sheet_data,
                    goal=goal,
                    title=title,
                    content=content,
                    is_public=is_public,
                )
                message = f"You log progress: {journal.title}."
        except (GoalError, QuirkError) as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=message, data={"journal_id": journal.pk})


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

    inputs: ClassVar[dict[str, InputKind]] = {"goal": Record(_ACTIVE_GOAL)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.goals.constants import GOAL_COMPLETION_XP_MESSAGE  # noqa: PLC0415
        from world.goals.services import complete_goal  # noqa: PLC0415
        from world.goals.types import GoalError  # noqa: PLC0415

        goal = kwargs["goal"]
        try:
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


@dataclass
class ListGoalsAction(Action):
    """List the character's goals and the points used of the total."""

    key: str = "list_goals"
    name: str = "Your Goals"
    icon: str = "list"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from commands.goals import goal_list_lines  # noqa: PLC0415

        sheet = actor.sheet_data
        goals = list(CharacterGoal.objects.filter(character=sheet))
        return ActionResult(success=True, message="\n".join(goal_list_lines(sheet, goals)))


@dataclass
class AddGoalAction(Action):
    """Add one goal to the character's active goals; the rest are kept as they are."""

    key: str = "add_goal"
    name: str = "Add a Goal"
    icon: str = "plus"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "title": Text(),
        "points": Number(minimum=0),
        "description": Text(optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        goals = _active_goal_rows(actor)
        goals.append(
            {
                "title": kwargs["title"],
                "description": kwargs.get("description") or "",
                "points": kwargs["points"],
            }
        )
        return _save_goals(actor, goals)


@dataclass
class ChangeGoalAction(Action):
    """Change the title, points or description of one active goal; the rest are kept."""

    key: str = "change_goal"
    name: str = "Change a Goal"
    icon: str = "pencil"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "goal": Record(_ACTIVE_GOAL),
        "title": Text(optional=True),
        "description": Text(optional=True),
        "points": Number(minimum=0, optional=True),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        chosen = kwargs["goal"]
        goals = _active_goal_rows(actor)
        for row in goals:
            if row["id"] != chosen.pk:
                continue
            for key in ("title", "description", "points"):
                if kwargs.get(key) is not None:
                    row[key] = kwargs[key]
        return _save_goals(actor, goals)


@dataclass
class DropGoalAction(Action):
    """Remove one active goal; the rest are kept."""

    key: str = "drop_goal"
    name: str = "Drop a Goal"
    icon: str = "trash"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"goal": Record(_ACTIVE_GOAL)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        chosen = kwargs["goal"]
        return _save_goals(
            actor, [row for row in _active_goal_rows(actor) if row["id"] != chosen.pk]
        )


@dataclass
class _GoalVisibilityAction(Action):
    """Who can see one active goal (#5381). The other goals are saved as they are, and the
    answer is the goal's own line in the list."""

    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"goal": Record(_ACTIVE_GOAL)}

    def visibility(self, **kwargs: Any) -> dict[str, Any]:
        raise NotImplementedError

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from commands.goals import goal_line  # noqa: PLC0415
        from world.secrets.entry_visibility import rumor_levels  # noqa: PLC0415

        chosen = kwargs["goal"]
        goals = _active_goal_rows(actor)
        for row in goals:
            if row["id"] == chosen.pk:
                row.update(self.visibility(**kwargs))
        saved = _save_goals(actor, goals)
        if not saved.success:
            return saved
        goal = CharacterGoal.objects.get(pk=chosen.pk)
        line = goal_line(goal, rumor_levels([goal]))
        return ActionResult(success=True, message=f"{saved.message}\n{line}", data=saved.data)


@dataclass
class MakeGoalPrivateAction(_GoalVisibilityAction):
    """Keep one goal private, or let the people you share with read it (``/shareable``)."""

    key: str = "make_goal_private"
    name: str = "Make a Goal Private"
    icon: str = "lock"

    inputs: ClassVar[dict[str, InputKind]] = {
        "goal": Record(_ACTIVE_GOAL),
        "shareable": Flag(),
    }

    def visibility(self, **kwargs: Any) -> dict[str, Any]:
        from world.secrets.constants import EntryVisibility  # noqa: PLC0415

        return {
            "visibility": EntryVisibility.PRIVATE,
            "is_shareable": bool(kwargs.get("shareable")),
        }


@dataclass
class MakeGoalRumorAction(_GoalVisibilityAction):
    """Let one goal be heard as a rumor, at a level from 1 to 4 when one is given."""

    key: str = "make_goal_rumor"
    name: str = "Make a Goal a Rumor"
    icon: str = "ear"

    inputs: ClassVar[dict[str, InputKind]] = {
        "goal": Record(_ACTIVE_GOAL),
        "level": Number(minimum=1, maximum=4, optional=True),
    }

    def visibility(self, **kwargs: Any) -> dict[str, Any]:
        from world.secrets.constants import EntryVisibility, PublicReach  # noqa: PLC0415

        chosen: dict[str, Any] = {
            "visibility": EntryVisibility.PUBLIC,
            "public_reach": PublicReach.RUMOR,
        }
        if kwargs.get("level") is not None:
            chosen["secret_level"] = kwargs["level"]
        return chosen


@dataclass
class MakeGoalWellKnownAction(_GoalVisibilityAction):
    """Make one goal well known."""

    key: str = "make_goal_well_known"
    name: str = "Make a Goal Well Known"
    icon: str = "megaphone"

    def visibility(self, **kwargs: Any) -> dict[str, Any]:
        from world.secrets.constants import EntryVisibility, PublicReach  # noqa: PLC0415

        return {
            "visibility": EntryVisibility.PUBLIC,
            "public_reach": PublicReach.WELL_KNOWN,
        }


@dataclass
class ListGoalRecordAction(Action):
    """Each use of one goal, or of every entry when no goal is named, newest first."""

    key: str = "list_goal_record"
    name: str = "Goal Record"
    icon: str = "list"
    category: str = "goals"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"goal": Record(_ANY_GOAL, optional=True)}

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from commands.quirks import record_lines  # noqa: PLC0415

        lines = record_lines(actor.sheet_data, goal=kwargs.get("goal"))
        return ActionResult(success=True, message="\n".join(lines))
