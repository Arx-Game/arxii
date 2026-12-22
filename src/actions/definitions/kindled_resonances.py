"""Kindled resonances listing (#5124, #5350): the "Your resonances" panel as lines.

``ShowKindledResonancesAction`` lists each resonance the character holds, whether it is
kindled, how strongly (in the strength's own word) and why. It is the same read the web
panel makes (``kindled_resonances_now``); no numbers and no game logic live in the command.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from collections.abc import Mapping

    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.magic.services.impulses import Impulse
    from world.magic.types.kindling import KindledResonance

NO_SHEET = "You have no character sheet."
NO_RESONANCES = "You hold no resonances."
NOT_KINDLED = "Not kindled"


def kindled_lines(
    rows: list[KindledResonance], waiting: Mapping[int, int] | None = None
) -> list[str]:
    """One block per resonance: name and affinity, its state, then why it is kindled. A
    resonance whose days have piled up a trickle (``waiting``, resonance id to amount) says
    how much waits for the next anima ritual (#5308), as the web panel does."""
    from world.magic.services.aura_picture import resonance_line  # noqa: PLC0415

    lines: list[str] = []
    for row in rows:
        state = row.tier.name if row.tier is not None else NOT_KINDLED
        lines.append(resonance_line(row.resonance.name, row.resonance.affinity.name, state))
        if row.tier is not None:
            lines.extend(f"  {reason}" for reason in row.reasons)
        trickle = waiting.get(row.resonance.pk, 0) if waiting else 0
        if trickle > 0:
            lines.append(f"  {trickle} waiting for your anima ritual")
    return lines


def impulse_lines(impulses: list[Impulse]) -> list[str]:
    """The Impulses section: the pull of corruption the character carries (#5177). Each
    impulse names its resonance, says whether something it cares about is here, and shows the
    words staff wrote for it while it is."""
    lines = ["|wImpulses|n"]
    for impulse in impulses:
        state = "here now" if impulse.present else "not here"
        lines.append(f"{impulse.label} - {state}")
        if impulse.present:
            lines.extend(f"  {reason}" for reason in impulse.reasons)
            if impulse.text:
                lines.append(f"  {impulse.text}")
    return lines


@dataclass
class ShowKindledResonancesAction(Action):
    """See which of your resonances are kindled, how strongly, and why. A listing: it changes
    nothing."""

    key: str = "show_kindled_resonances"
    name: str = "Kindled Resonances"
    icon: str = "flame"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.gain import waiting_trickles  # noqa: PLC0415
        from world.magic.services.impulses import (  # noqa: PLC0415
            safe_refresh_impulses_for_character,
        )
        from world.magic.services.kindling import kindled_resonances_now  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=NO_SHEET)
        rows = kindled_resonances_now(sheet)
        refreshed = safe_refresh_impulses_for_character(actor)
        impulses = list(refreshed.impulses) if refreshed is not None else []
        if not rows and not impulses:
            return ActionResult(success=True, message=NO_RESONANCES)
        lines = kindled_lines(rows, waiting_trickles(sheet)) if rows else [NO_RESONANCES]
        if impulses:
            lines = [*lines, "", *impulse_lines(impulses)]
        return ActionResult(success=True, message="\n".join(lines))
