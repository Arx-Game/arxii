"""Goal authoring telnet command — the ``goal <subverb>`` namespace (#1350, #5381).

A single ``ArxCommand`` routes the goal verbs through ``action.run()`` — the
same seam the web ``CharacterGoalViewSet`` / ``GoalJournalViewSet`` use.

A goal is named by its number, as the list shows it: ``1``, ``2``. A character's
goals are one list (the owner's ruling of 2026-12-06 removed short term and long
term), and a goal keeps its number.

- ``goal add title=<text> points=<n> [description=<text>]``
- ``goal set <goal> [title=<text>] [points=<n>] [description=<text>]`` — change one goal
- ``goal drop <goal>``                          — remove one goal
- ``goal complete <goal>``                      — mark one goal completed
- ``goal log [goal=<goal>] title=<text> content=<text> [public]``
  (``like=<n>`` or ``struggle=<n>`` in place of ``goal=`` writes about a like or a
  struggle, #5381; the two words come from the kinds' own names)
- ``goal private <goal> [shareable]`` / ``goal rumor <goal> [level=<1-4>]`` /
  ``goal wellknown <goal>``                     — who can see one goal (#5381)
- ``goal record [<goal>]``                      — each use of one goal, or of every entry
- ``goal note <record number>=<text>``          — write the note on one use
- bare ``goal``                                 — the goals + points used of the total
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from commands.command import ArxCommand
from commands.exceptions import CommandError
from commands.parsing import parse_kv_and_flags
from commands.quirks import (
    RECORD_SUBVERBS,
    SUBVERB_NOTE,
    SUBVERB_RECORD,
    VISIBILITY_SUBVERBS,
    kind_words,
    quirk_by_number,
    record_lines,
    visibility_kwargs,
    visibility_mark,
    write_record_note,
)
from world.secrets.constants import LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet
    from world.goals.models import CharacterGoal
    from world.quirks.models import Quirk

_SUBVERB_ADD = "add"
_SUBVERB_SET = "set"
_SUBVERB_DROP = "drop"
_SUBVERB_COMPLETE = "complete"
_SUBVERB_LOG = "log"
_SUBVERB_LIST = "list"
_VALID_SUBVERBS = (
    frozenset(
        {_SUBVERB_ADD, _SUBVERB_SET, _SUBVERB_DROP, _SUBVERB_COMPLETE, _SUBVERB_LOG, _SUBVERB_LIST}
    )
    | VISIBILITY_SUBVERBS
    | RECORD_SUBVERBS
)

_KEY_GOAL = "goal"
_KEY_POINTS = "points"
_KEY_DESCRIPTION = "description"
_KEY_TITLE = "title"
_KEY_CONTENT = "content"
_FLAG_PUBLIC = "public"

# Multi-word value keys — their value runs until the next ``key=`` token or a
# known bare flag (so ``content=Hello public`` does not swallow ``public``).
_MULTIWORD_KEYS = frozenset({_KEY_TITLE, _KEY_CONTENT, _KEY_DESCRIPTION})

# Bare-token flags — a multi-word value terminates when one appears.
_KNOWN_FLAGS = frozenset({_FLAG_PUBLIC})

_GOAL_REF_USAGE = "Name a goal by its number, as the list shows it."


def _require(value: str | None, name: str) -> str:
    if value is None or value == "":
        msg = f"{name} is required."
        raise CommandError(msg)
    return value


def _require_int(value: str | None, name: str) -> int:
    raw = _require(value, name)
    try:
        return int(raw)
    except ValueError as exc:
        msg = f"{name} must be a number."
        raise CommandError(msg) from exc


def _goal_ref(goal: CharacterGoal) -> str:
    """How the list names a goal and a player names it back: its number."""
    return str(goal.ordinal)


def _goal_line(goal: CharacterGoal, levels: dict[int, int]) -> str:
    """One goal as the list prints it: its name, its points, who can see it when that is
    not private (#5381), and its status when that is not active."""
    from world.goals.constants import GoalStatus  # noqa: PLC0415

    status = "" if goal.status == GoalStatus.ACTIVE else f" ({goal.get_status_display()})"
    seen_by = visibility_mark(goal, levels)
    return f"  [{_goal_ref(goal)}] {goal.title} - {goal.points} pts{seen_by}{status}"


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
        lines.append(_goal_line(goal, levels))
        if goal.description:
            lines.append(f"      {goal.description}")
    return lines


def _goal_row(goal: CharacterGoal) -> dict[str, Any]:
    return {
        "id": goal.pk,
        "title": goal.title,
        "description": goal.description,
        "points": goal.points,
    }


def goal_help() -> str:
    """The help a player reads for ``goal``; its last line names the two quirk commands
    by the words their kinds are typed as."""
    like, struggle = LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES
    return f"""Set character goals and log progress toward them.

    Usage:
        goal                            - list goals + points used of the total
        goal list                       - same as bare ``goal``
        goal add title=<text> points=<n> [description=<text>]
        goal set <goal> [title=<text>] [points=<n>] [description=<text>]
        goal drop <goal>
        goal complete <goal>
        goal log [goal=<goal>] title=<text> content=<text> [public]
        goal log {like.typed_word}=<n> title=<text> content=<text> [public]
        goal log {struggle.typed_word}=<n> title=<text> content=<text> [public]
        goal private <goal> [shareable]
        goal rumor <goal> [level=<1-4>]
        goal wellknown <goal>
        goal record [<goal>]            - each use of one goal, or of every entry
        goal note <record number>=<text>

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
    action = None

    def func(self) -> None:
        try:
            raw = (self.args or "").strip()
            if not raw or raw.lower() == _SUBVERB_LIST:
                self._show_goals()
                return
            parts = raw.split(maxsplit=1)
            subverb = parts[0].lower()
            rest = parts[1].strip() if len(parts) > 1 else ""
            if subverb not in _VALID_SUBVERBS:
                self.msg(self._usage())
                return
            if subverb in VISIBILITY_SUBVERBS:
                self._visibility(subverb, rest)
                return
            {
                _SUBVERB_LIST: lambda _rest: self._show_goals(),
                _SUBVERB_ADD: self._add,
                _SUBVERB_SET: self._set,
                _SUBVERB_DROP: self._drop,
                _SUBVERB_COMPLETE: self._complete,
                _SUBVERB_LOG: self._log,
                SUBVERB_RECORD: self._record,
                SUBVERB_NOTE: self._note,
            }[subverb](rest)
        except CommandError as err:
            self.msg(str(err))

    # -- write verbs ----------------------------------------------------------

    def _add(self, rest: str) -> None:
        kwargs, _flags = parse_kv_and_flags(
            rest, multiword_keys=_MULTIWORD_KEYS, known_flags=_KNOWN_FLAGS
        )
        goals = [_goal_row(goal) for goal in self._active_goals()]
        goals.append(
            {
                "title": _require(kwargs.get(_KEY_TITLE), _KEY_TITLE),
                "description": kwargs.get(_KEY_DESCRIPTION, ""),
                "points": _require_int(kwargs.get(_KEY_POINTS), _KEY_POINTS),
            }
        )
        self._dispatch_set(goals)

    def _set(self, rest: str) -> None:
        ref, _, changes = rest.partition(" ")
        if not ref:
            msg = "Usage: goal set <goal> [title=<text>] [points=<n>] [description=<text>]"
            raise CommandError(msg)
        active = self._active_goals()
        goal = self._resolve_goal(ref, active)
        kwargs, _flags = parse_kv_and_flags(
            changes, multiword_keys=_MULTIWORD_KEYS, known_flags=_KNOWN_FLAGS
        )
        goals = []
        for held in active:
            row = _goal_row(held)
            if held.pk == goal.pk:
                if _KEY_TITLE in kwargs:
                    row["title"] = _require(kwargs.get(_KEY_TITLE), _KEY_TITLE)
                if _KEY_POINTS in kwargs:
                    row["points"] = _require_int(kwargs.get(_KEY_POINTS), _KEY_POINTS)
                if _KEY_DESCRIPTION in kwargs:
                    row["description"] = kwargs[_KEY_DESCRIPTION]
            goals.append(row)
        self._dispatch_set(goals)

    def _drop(self, rest: str) -> None:
        active = self._active_goals()
        goal = self._resolve_goal(rest, active)
        self._dispatch_set([_goal_row(held) for held in active if held.pk != goal.pk])

    def _visibility(self, subverb: str, rest: str) -> None:
        """``goal private|rumor|wellknown <goal> [...]``: who can see one goal (#5381).
        The other goals are sent as they are, and a row that names no visibility keeps
        the one its goal has."""
        ref, _, options = rest.partition(" ")
        if not ref:
            msg = f"Usage: goal {subverb} <goal>"
            raise CommandError(msg)
        active = self._active_goals()
        goal = self._resolve_goal(ref, active)
        chosen = visibility_kwargs(subverb, options)
        goals = []
        for held in active:
            row = _goal_row(held)
            if held.pk == goal.pk:
                row.update(chosen)
            goals.append(row)
        if self._dispatch_set(goals):
            # Say what the goal now reads as, in the list's own line.
            from world.goals.models import CharacterGoal  # noqa: PLC0415
            from world.secrets.entry_visibility import rumor_levels  # noqa: PLC0415

            saved = CharacterGoal.objects.get(pk=goal.pk)
            self.msg(_goal_line(saved, rumor_levels([saved])))

    def _complete(self, rest: str) -> None:
        from actions.registry import get_action  # noqa: PLC0415

        goal = self._resolve_goal(rest, self._active_goals())
        result = get_action("complete_goal").run(actor=self.caller, goal_id=goal.pk)
        if result.message:
            self.msg(result.message)

    def _log(self, rest: str) -> None:
        kwargs, flags = parse_kv_and_flags(
            rest, multiword_keys=_MULTIWORD_KEYS, known_flags=_KNOWN_FLAGS
        )
        from actions.registry import get_action  # noqa: PLC0415

        goal_value = kwargs.get(_KEY_GOAL)
        goal = self._resolve_goal(goal_value, self._all_goals()) if goal_value else None
        quirk = self._logged_quirk(kwargs)
        title = _require(kwargs.get(_KEY_TITLE), _KEY_TITLE)
        content = _require(kwargs.get(_KEY_CONTENT), _KEY_CONTENT)
        result = get_action("log_goal_progress").run(
            actor=self.caller,
            goal=goal,
            quirk=quirk,
            title=title,
            content=content,
            is_public=_FLAG_PUBLIC in flags,
        )
        if result.message:
            self.msg(result.message)

    def _logged_quirk(self, kwargs: dict[str, str]) -> Quirk | None:
        """The like or struggle a ``goal log`` line names (``like=2``), or None. Each
        kind's key is the word its own command is typed as. The action refuses an entry
        that names a goal as well, and one that names both kinds is refused here."""
        named = [(word, kind) for word, kind in kind_words().items() if kwargs.get(word)]
        if not named:
            return None
        if len(named) > 1:
            from world.quirks.types import QuirkError  # noqa: PLC0415

            raise CommandError(QuirkError.entry_about_one().user_message)
        from world.quirks.models import Quirk  # noqa: PLC0415

        word, kind = named[0]
        number = kwargs[word].strip()
        quirks = list(Quirk.objects.filter(character=self.caller.sheet_data).order_by("kind", "id"))
        return quirk_by_number(quirks, kind, number, typed=f"{word}:{number}")

    def _record(self, rest: str) -> None:
        """The uses of one goal, or of every entry when no goal is named."""
        goal = self._resolve_goal(rest, self._all_goals()) if rest else None
        self.msg("\n".join(record_lines(self.caller.sheet_data, goal=goal)))

    def _note(self, rest: str) -> None:
        self.msg(write_record_note(self.caller, rest))

    def _dispatch_set(self, goals: list[dict[str, Any]]) -> bool:
        """Save the goals and say what the action said; True when the save was taken."""
        from actions.registry import get_action  # noqa: PLC0415

        result = get_action("set_character_goals").run(actor=self.caller, goals=goals)
        if result.message:
            self.msg(result.message)
        return result.success

    # -- read -----------------------------------------------------------------

    def _show_goals(self) -> None:
        self.msg("\n".join(goal_list_lines(self.caller.sheet_data, self._all_goals())))

    # -- helpers --------------------------------------------------------------

    def _all_goals(self) -> list[CharacterGoal]:
        from world.goals.models import CharacterGoal  # noqa: PLC0415

        return list(CharacterGoal.objects.filter(character=self.caller.sheet_data))

    def _active_goals(self) -> list[CharacterGoal]:
        from world.goals.constants import GoalStatus  # noqa: PLC0415

        return [goal for goal in self._all_goals() if goal.status == GoalStatus.ACTIVE]

    def _resolve_goal(self, value: str | None, goals: list[CharacterGoal]) -> CharacterGoal:
        """One of ``goals`` by its number, as the list shows it."""
        raw = (value or "").strip()
        if not raw.isdigit():
            raise CommandError(_GOAL_REF_USAGE)
        for goal in goals:
            if goal.ordinal == int(raw):
                return goal
        msg = f"No goal '{raw}' found."
        raise CommandError(msg)

    def _usage(self) -> str:
        # Spaces around every separator: a bare ``|a`` or ``|s`` is an Evennia colour
        # code, and the unspaced line lost those letters on telnet.
        like, struggle = LIKE_ENTRY_NAMES, STRUGGLE_ENTRY_NAMES
        return (
            "Usage: goal [list | "
            "add title=<text> points=<n> [description=<text>] | "
            "set <goal> [title=<text>] [points=<n>] [description=<text>] | "
            "drop <goal> | complete <goal> | "
            f"log [goal=<goal>] [{like.typed_word}=<n>] [{struggle.typed_word}=<n>] "
            "title=<text> content=<text> [public] | "
            "private <goal> [shareable] | rumor <goal> [level=<1-4>] | wellknown <goal> | "
            "record [<goal>] | note <record number>=<text>]"
        )
