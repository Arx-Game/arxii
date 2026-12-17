"""The rite of settling action (#5124, replacing #4733's atone and decline actions).

``PerformSettlingRiteAction`` carries out every waiting reflection with one offering and one
roll. Telnet ``aura settle <offering>`` and the REST ``/api/magic/settling-rite/`` endpoint
converge here. ``ShowAuraAction`` is the bare ``aura``: the aura in words and what the rite
would take.

World imports are lazy inside ``execute()``: the action registry is imported very early and
the magic models pull in much of the world graph.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.errors import TARGET_INVALID_MESSAGE
from actions.inputs.kinds import InputKind, Target
from actions.inputs.requirements import IsItem, Miss, Requirement
from actions.inputs.shapes import Carried, item_of
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.items.models import ItemInstance

_NO_SHEET = "You have no aura to settle."
_NOT_CARRIED = "You are not carrying everything you offered."
NO_CHARACTER_SHEET = "You don't have a character sheet."


def _as_components(value: Any) -> Mapping[str, Any]:
    """The one offering a typed line names, as the list of items the rite takes."""
    item = item_of(value)
    return {} if item is None else {"components_provided": [item]}


@dataclass(frozen=True)
class CountsAsOffering(Requirement):
    """The offering counts toward what the rite moves for the reflections waiting.

    Held back while nothing waits or staff have not set the rite up: the rite refuses those in
    its own words, and nothing is an offering to a rite that cannot be performed.
    """

    line: ClassVar[str] = TARGET_INVALID_MESSAGE

    def check(
        self,
        actor: ObjectDB,  # noqa: OBJECTDB_PARAM - the acting character
        value: object,
    ) -> Miss | None:
        from world.magic.services.drift_correction import (  # noqa: PLC0415
            offerings_for,
            rite_is_ready,
            waiting_reflections,
        )

        sheet = actor.character_sheet
        item = item_of(value)
        if sheet is None or item is None:
            return None
        reflections = waiting_reflections(sheet)
        if not reflections or not rite_is_ready():
            return None
        counted = {each.component.item.pk for each in offerings_for(sheet, reflections, [item])}
        return None if item.pk in counted else (None, {})


@dataclass
class PerformSettlingRiteAction(Action):
    """Perform the rite of settling: one offering, one roll, every waiting reflection.

    inputs:
        offering: the carried item a typed line offers up. It is also written as
            ``components_provided``, which the REST view sends as a list.

    kwargs:
        components_provided: ``ItemInstance`` rows the actor offers up; each must be held by
            the actor's own sheet.

    Refused, writing nothing, with no waiting reflection or no qualifying offering. The
    result lines are the actor's alone. A Sinner whose Sineater succumbed or fell at the rite is
    told privately once the rite has committed (``result.notices``, #5177).
    """

    key: str = "perform_settling_rite"
    name: str = "Settle your aura"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF
    inputs: ClassVar[dict[str, InputKind]] = {
        "offering": Target(
            Carried(),
            optional=True,
            needs=(IsItem(), CountsAsOffering()),
            wire=_as_components,
        ),
    }

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        components_provided: list[Any] | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.items.models import ItemInstance  # noqa: PLC0415
        from world.magic.exceptions import (  # noqa: PLC0415
            DriftCorrectionError,
            RitualComponentError,
        )
        from world.magic.services.drift_correction import (  # noqa: PLC0415
            perform_settling_rite,
        )
        from world.magic.services.soul_tether import send_stored_notice  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=_NO_SHEET)
        components = components_provided if components_provided is not None else []
        # A generic dispatch can hand over raw ids or a non-list; only the actor's own items count.
        if not isinstance(components, list | tuple) or not all(
            isinstance(item, ItemInstance) and item.holder_character_sheet_id == sheet.pk
            for item in components
        ):
            return ActionResult(success=False, message=_NOT_CARRIED)
        components = list(components)
        try:
            result = perform_settling_rite(sheet, components=components)
        except (DriftCorrectionError, RitualComponentError) as exc:
            return ActionResult(success=False, message=exc.user_message)
        for notice in result.notices:
            send_stored_notice(notice.sheet, notice.line, ooc_note="Settling the Mire")
        message = "\n".join((f"{result.outcome_name}.", *result.lines))
        return ActionResult(success=True, message=message, data={"settling_rite_result": result})


def _carried_rows(actor: ObjectDB, sheet: CharacterSheet) -> list[ItemInstance]:
    """The actor's own items among what they carry (as ``CmdRitual`` gathers them).

    Only items the actor's sheet holds: an unrelated object in their hands is not an offering,
    and would make the rite refuse the whole list.
    """
    items = []
    for obj in actor.contents:
        instance = obj.item_instance_or_none
        if instance is not None and instance.holder_character_sheet_id == sheet.pk:
            items.append(instance)
    return items


@dataclass
class ShowAuraAction(Action):
    """See the aura in words, whether the character is unsettled, the reflections waiting for
    the rite, the deeds not yet reflected on and the open chance to atone (#4733, #5123, #5124).

    A listing: it changes nothing.
    """

    key: str = "show_aura"
    name: str = "Aura"
    icon: str = "sparkles"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.drift import (  # noqa: PLC0415
            aura_in_words,
            drift_for,
            unsettled_line,
        )

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=NO_CHARACTER_SHEET)
        lines = []
        held = aura_in_words(sheet.aura_or_none)
        if held:
            lines.append(f"Your aura: {held}.")
        else:
            lines.append("Your aura has not taken shape yet.")
        unsettled = unsettled_line(drift_for(sheet))
        if unsettled:
            lines.append(unsettled)
        lines.extend(self._describe_rite(actor, sheet))
        return ActionResult(success=True, message="\n".join(lines))

    @staticmethod
    def _describe_rite(actor: ObjectDB, sheet: CharacterSheet) -> list[str]:
        """The waiting reflections, the offerings that count, the deeds not yet reflected on."""
        from world.magic.services.reflection import reflectable_for  # noqa: PLC0415
        from world.magic.services.settling_preview import (  # noqa: PLC0415
            open_cap_line,
            settling_rite_reading,
        )

        reading = settling_rite_reading(sheet, _carried_rows(actor, sheet))
        lines = []
        if reading.reflections:
            lines.append("Your reflections, waiting for the rite of settling:")
            for row in reading.reflections:
                where = f" ({row.where})" if row.where else ""
                lines.append(f"  {row.title}{where}. {row.effect_line}")
            if not reading.rite_ready:
                lines.append(reading.not_ready_message)
            elif reading.offerings:
                names = ", ".join(o.component.item.display_name for o in reading.offerings)
                lines.append(f"Offering you carry: {names}. Use |waura settle <offering>|n.")
            else:
                lines.append("You carry nothing that counts as the offering.")
        else:
            lines.append("You have no reflections waiting.")
        deeds = reflectable_for(sheet).deeds
        if deeds:
            lines.append("Deeds not yet reflected on:")
            lines.extend(f"  #{deed.grant.pk} {deed.label}" for deed in deeds)
        chance = open_cap_line(sheet)
        if chance:
            lines.append(chance)
        return lines
