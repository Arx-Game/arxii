"""Resonance balances and grant history (#2032, #5350): two thin listings.

``ListResonancesAction`` is the telnet ``resonance`` listing and ``ResonanceHistoryAction``
is ``resonance history [<resonance>]``. Both read what the sheet and the web audit ledger
read (``_build_magic_resonances`` and ``resonance_grant_history_for_sheet``), so there is no
second query pipeline. Neither changes anything.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.magic.models import Resonance

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.magic.models import ResonanceGrant

HISTORY_LIMIT = 10
_NO_IDENTITY = "You have no active character to check resonance with."


def _all_resonances(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return Resonance.objects.all()


#: Any resonance by name or number: a grant may be of one she no longer has claimed.
ANY_RESONANCE = NamedRow(Resonance, _all_resonances)


def _grant_note(grant: ResonanceGrant) -> str:
    """The parenthesis after a history line: the source, and what the bonus check added (#5308).

    "Marked act: Intimidated Hale, +30% from Villainy" when the bonus check grew the gain,
    naming the affinity's skill while it is active and leaving the name off otherwise. A grant
    with no bonus reads as its source alone, and a deed names the act (``deed_label``). A
    reward staff or the scene's GM undid ends with ", undone" (#5327).
    """
    from world.magic.services.resonance_checks import active_affinity_skill  # noqa: PLC0415

    note = grant.get_source_display()
    if grant.deed_label:
        note = f"{note}: {grant.deed_label}"
    if grant.bonus_percent > 0:
        skill = active_affinity_skill(grant.resonance.affinity)
        named = f" from {skill.name}" if skill is not None else ""
        note = f"{note}, +{grant.bonus_percent}%{named}"
    if grant.nullified_at is not None:
        note = f"{note}, undone"
    return note


@dataclass
class ListResonancesAction(Action):
    """List your claimed resonances with balance and lifetime earned. A listing."""

    key: str = "list_resonances"
    name: str = "Your Resonances"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.character_sheets.serializers import _build_magic_resonances  # noqa: PLC0415

        if actor.character_sheet is None:
            return ActionResult(success=False, message=_NO_IDENTITY)
        entries = _build_magic_resonances(actor)
        if not entries:
            return ActionResult(success=True, message="You have not claimed any resonance yet.")
        lines = ["|wYour resonance:|n"]
        lines.extend(
            f"  {entry['name']}: {entry['balance']} (lifetime {entry['lifetime_earned']})"
            for entry in entries
        )
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ResonanceHistoryAction(Action):
    """Your last ten resonance grants, newest first, or those of one resonance. A listing."""

    key: str = "resonance_history"
    name: str = "Resonance History"
    icon: str = "scroll"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "resonance": Record(ANY_RESONANCE, optional=True),
    }

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.magic.services.gain import resonance_grant_history_for_sheet  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=_NO_IDENTITY)
        resonance = kwargs.get("resonance")
        grants = resonance_grant_history_for_sheet(sheet, resonance=resonance, limit=HISTORY_LIMIT)
        if not grants:
            scope = f" for {resonance.name}" if resonance else ""
            return ActionResult(
                success=True, message=f"You have not received any resonance{scope} yet."
            )
        header = (
            f"|wYour resonance history ({resonance.name}):|n"
            if resonance
            else "|wYour resonance history:|n"
        )
        lines = [header]
        lines.extend(
            f"  {grant.granted_at:%Y-%m-%d %H:%M} — {grant.resonance.name} "
            f"+{grant.amount} ({_grant_note(grant)})"
            for grant in grants
        )
        return ActionResult(success=True, message="\n".join(lines))
