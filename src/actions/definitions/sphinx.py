"""The Sphinx of Black Quartz's verdict on a vow (#2640, #5350): a thin action.

Diegetic Shroudwatch Academy fixture, invoked *"Sphinx of Black Quartz, judge my vow:
<vow>."* Read-only parity for the REST endpoint (``CovenantRoleViewSet.sphinx``): both call
the same ``world.covenants.sphinx.judge_vow``, no parallel logic. v1 judgment call:
invocable anywhere (the Academy-room gating is presentation/content, not mechanics). Soft
gate: the Sphinx informs, it never blocks.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.errors import TARGET_MISSING_MESSAGE
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.covenants.models import CovenantRole

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.covenants.sphinx import SphinxVerdict

_NO_IDENTITY = "You have no active character for the Sphinx to judge."


def _all_vows(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return CovenantRole.objects.all()


#: Any vow by name or number: the Sphinx judges any the Academy teaches.
ANY_VOW = NamedRow(CovenantRole, _all_vows)


@dataclass
class SphinxVerdictAction(Action):
    """Ask the Sphinx of Black Quartz to judge a vow. A read; it changes nothing."""

    key: str = "sphinx_verdict"
    name: str = "Ask the Sphinx"
    icon: str = "scale"
    category: str = "covenants"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"vow": Record(ANY_VOW)}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=_NO_IDENTITY)
        role = kwargs.get("vow")
        if role is None:
            return ActionResult(success=False, message=TARGET_MISSING_MESSAGE)
        return ActionResult(success=True, message=_render_verdict(sheet, role))


def _render_verdict(sheet: CharacterSheet, role: CovenantRole) -> str:
    from world.covenants.constants import SphinxTier  # noqa: PLC0415
    from world.covenants.sphinx import judge_vow  # noqa: PLC0415

    verdict = judge_vow(sheet, role)
    lines = [f"|wSphinx of Black Quartz, judge my vow: {role.name}.|n"]

    if verdict.tier == SphinxTier.TAKES:
        lines.append("The vow will take.")
        lines.extend(_style_line(verdict))
        lines.extend(_answered_lines(verdict))
    elif verdict.tier == SphinxTier.DORMANT:
        lines.append("The vow would lie dormant in places:")
        lines.extend(_uncovered_lines(verdict))
        lines.extend(_style_line(verdict))
    else:
        lines.append("The vow will not take. Yet.")
        lines.extend(_style_line(verdict))
        lines.extend(_uncovered_lines(verdict))
        lines.extend(_shopping_lines(verdict))

    return "\n".join(lines)


def _style_line(verdict: SphinxVerdict) -> list[str]:
    """Whether the character's combat style suits the vow (#4921); none without one."""
    if verdict.style is None:
        return []
    if verdict.style.suits:
        return ["Your style suits it."]
    return ["Your style does not suit it: no style benefits while it is active."]


def _answered_lines(verdict: SphinxVerdict) -> list[str]:
    names = sorted(
        {
            name
            for demand in verdict.demands
            if demand.covered
            for name in demand.qualifying_technique_names
        }
    )
    if not names:
        return []
    return [f"  Answered by: {', '.join(names)}."]


def _uncovered_lines(verdict: SphinxVerdict) -> list[str]:
    uncovered = [demand for demand in verdict.demands if not demand.covered]
    if not uncovered:
        return []
    return [f"  {demand.function} ({demand.source}) — unanswered." for demand in uncovered]


def _shopping_lines(verdict: SphinxVerdict) -> list[str]:
    if not verdict.shopping_list:
        return ["  No learnable technique would change this today."]
    lines = ["  Seek:"]
    lines.extend(
        f"    {item.technique_name} ({item.gift_name}) — answers {item.function}."
        for item in verdict.shopping_list
    )
    return lines
