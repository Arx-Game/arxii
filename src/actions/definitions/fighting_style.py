"""Choosing a fighting style (#6214): the character sheet and the ``fightingstyle`` verb."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.inputs.kinds import InputKind, Record
from actions.inputs.shapes import NamedRow
from actions.types import ActionResult, TargetType
from world.covenants.models import CombatStyle
from world.covenants.style_profile import vow_names_by_style

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext

_NO_SHEET = "Only a character with a sheet can choose a fighting style."


def _all_styles(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - a scope takes the actor
    return CombatStyle.objects.all()


@dataclass
class ListFightingStylesAction(Action):
    """List every fighting style and the vows each works with."""

    key: str = "list_fighting_styles"
    name: str = "List fighting styles"
    icon: str = "swords"
    category: str = "covenants"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=_NO_SHEET)
        lines = ["Fighting styles:"]
        vows_by_style = vow_names_by_style()
        for style in CombatStyle.objects.all():
            mark = " (yours)" if style.pk == sheet.combat_style_id else ""
            vows = ", ".join(vows_by_style.get(style.pk, []))
            lines.append(f"  {style.name}{mark}. Vows: {vows or 'none'}.")
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ChooseFightingStyleAction(Action):
    """Choose or change the actor's fighting style."""

    key: str = "choose_fighting_style"
    name: str = "Choose a fighting style"
    icon: str = "swords"
    category: str = "covenants"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"style": Record(NamedRow(CombatStyle, _all_styles))}

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        from world.covenants.exceptions import CombatStyleChoiceError  # noqa: PLC0415
        from world.covenants.services import choose_combat_style  # noqa: PLC0415

        sheet = actor.character_sheet
        if sheet is None:
            return ActionResult(success=False, message=_NO_SHEET)
        style = kwargs["style"]
        try:
            choose_combat_style(sheet, style)
        except CombatStyleChoiceError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(success=True, message=f"Your fighting style is now {style.name}.")
