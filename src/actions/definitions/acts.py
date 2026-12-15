"""``acts``: the acts a character can point a mark at, as numbered lines (#5327, #5350).

Lists the character's newest 20 unmarked acts, each behind its own id, with its age and what
situations suggested for it, the same read the web "Pointing at" list makes
(``pointable_acts_page``). ``pose/reach <resonance>:<id>=<text>`` marks the act with that id; an
id never shifts when a newer act lands.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from django.utils import timezone
from django.utils.timesince import timesince

from actions.base import Action
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.magic.models import RecordedAct

NO_SHEET = "You have no character sheet."
NO_ACTS = "You have no acts to mark. Take an action and it will be listed here."
HEADER = "Your acts you have not marked:"
FOOTER = "Mark one with: pose/reach <resonance>:<act number>=<text>"
SHOWN_ACTS = 20
MORE_ACTS = "  And {count} older {noun} not shown."
NO_SUGGESTION = "No resonance suggested."
JUST_NOW = "just now"


def _age(act: RecordedAct) -> str:
    """How long ago the act happened: "2 minutes ago", or "just now" within the first minute."""
    # Django joins the number and its unit with a no-break space; a terminal wants a plain one.
    since = timesince(act.created_at, timezone.now(), depth=1).replace(" ", " ")
    return JUST_NOW if since.startswith("0 ") else f"{since} ago"


def act_lines(acts: list[RecordedAct], older: int = 0) -> list[str]:
    """The lines for ``acts``: each act's own id, label and age, then each suggestion (a
    resonance and the reason a situation gave) or the line saying none was suggested, and how
    many older acts the list leaves out."""
    lines = [HEADER]
    for act in acts:
        lines.append(f"  {act.pk}. {act.label} ({_age(act)})")
        suggestions = act.cached_suggestions
        if not suggestions:
            lines.append(f"     {NO_SUGGESTION}")
        lines.extend(
            f"     {row.resonance.name}: {row.reason}"
            if row.reason
            else f"     {row.resonance.name}"
            for row in suggestions
        )
    if older:
        lines.append(MORE_ACTS.format(count=older, noun="act is" if older == 1 else "acts are"))
    lines.append(FOOTER)
    return lines


@dataclass
class ListActsAction(Action):
    """List the acts the actor has not marked, newest first, with what was suggested."""

    key: str = "list_acts"
    name: str = "Acts"
    icon: str = "list"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.marking import pointable_acts_page  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=NO_SHEET)
        acts, older = pointable_acts_page(sheet, SHOWN_ACTS)
        if not acts:
            return ActionResult(success=True, message=NO_ACTS)
        return ActionResult(success=True, message="\n".join(act_lines(acts, older)))
