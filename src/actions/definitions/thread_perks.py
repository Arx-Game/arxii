"""Thread perk actions: buy, refund and rename a perk on one of the actor's own threads (#4458),
and switch a held perk on or off for one of the actor's personas (#5403).

Telnet (``threads perk ...``), the web dispatcher and the REST ``ThreadPerkViewSet`` all converge
on ``action.run()``. Each action names its thread or held perk by number (``thread_id``,
``perk_id``, ``holding_id``), checks in its prerequisites that the thread or holding is the
actor's own, and calls the matching function in ``world.magic.services.perks``. A
``ThreadPerkError`` becomes the action's refusal, carrying the error's own ``user_message``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.kwarg_parsing import truthy_kwarg
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite, resolve_actor_sheet
from actions.types import ActionResult, TargetType
from world.magic.exceptions import PerkDoesNotFit, PerkNotHeld, ThreadPerkError
from world.magic.perk_text import counted

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext
    from world.character_sheets.models import CharacterSheet
    from world.magic.models import Thread
    from world.magic.models.perks import ThreadPerkHolding

#: The kwargs that carry the player's own text. A rename keeps the text of one left out.
CUSTOM_NAME_KWARG = "custom_name"
CUSTOM_DESCRIPTION_KWARG = "custom_description"
CUSTOM_LOOK_TEXT_KWARG = "custom_look_text"
CUSTOM_SIGHT_TEXT_KWARG = "custom_sight_text"


def _number(value: Any) -> int | None:
    """A kwarg as an id: an int, or digits typed on telnet; anything else is no id."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)
    return None


def own_thread(sheet: CharacterSheet, thread_id: Any) -> Thread | None:
    """The live thread ``thread_id`` when the sheet owns it, else None."""
    from world.magic.models import Thread  # noqa: PLC0415

    number = _number(thread_id)
    if number is None:
        return None
    return (
        Thread.objects.filter(pk=number, owner=sheet, retired_at__isnull=True)
        .select_related("owner", "resonance")
        .first()
    )


def own_holding(sheet: CharacterSheet, holding_id: Any) -> ThreadPerkHolding | None:
    """The perk holding ``holding_id`` when one of the sheet's threads holds it, else None."""
    from world.magic.models.perks import ThreadPerkHolding  # noqa: PLC0415

    number = _number(holding_id)
    if number is None:
        return None
    return (
        ThreadPerkHolding.objects.filter(pk=number, thread__owner=sheet)
        .select_related("thread", "thread__owner", "thread__resonance", "perk")
        .first()
    )


@dataclass
class OwnsThreadPrerequisite(Prerequisite):
    """The ``thread_id`` kwarg names a live thread of the actor's own."""

    required_input_names: ClassVar[frozenset[str]] = frozenset({"thread_id"})

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        sheet = resolve_actor_sheet(actor)
        thread_id = (context or {}).get("kwargs", {}).get("thread_id")
        if sheet is None or own_thread(sheet, thread_id) is None:
            return False, PerkDoesNotFit.user_message
        return True, ""


@dataclass
class OwnsHoldingPrerequisite(Prerequisite):
    """The ``holding_id`` kwarg names a perk held on a thread of the actor's own."""

    required_input_names: ClassVar[frozenset[str]] = frozenset({"holding_id"})

    def is_met(
        self,
        actor: ObjectDB,
        target: ObjectDB | None = None,
        context: dict | None = None,
    ) -> tuple[bool, str]:
        sheet = resolve_actor_sheet(actor)
        holding_id = (context or {}).get("kwargs", {}).get("holding_id")
        if sheet is None or own_holding(sheet, holding_id) is None:
            return False, PerkNotHeld.user_message
        return True, ""


@dataclass
class ThreadPerkAction(Action):
    """Shared shape of the thread perk verbs."""

    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    @staticmethod
    def _text(kwargs: dict[str, Any]) -> tuple[str, str]:
        """The custom name and description sent, trimmed; either may be left out."""
        return (
            str(kwargs.get(CUSTOM_NAME_KWARG) or "").strip(),
            str(kwargs.get(CUSTOM_DESCRIPTION_KWARG) or "").strip(),
        )

    @staticmethod
    def _line(kwargs: dict[str, Any], name: str) -> str | None:
        """A look or sight text sent, trimmed, or None when the kwarg is left out."""
        value = kwargs.get(name)
        return None if value is None else str(value).strip()


@dataclass
class BuyThreadPerkAction(ThreadPerkAction):
    """Buy a perk for one of the actor's threads with the thread's free perk points.

    Kwargs: ``thread_id``, ``perk_id`` and optionally ``custom_name``, ``custom_description``,
    ``custom_look_text`` and ``custom_sight_text``.
    A perk the thread is not offered (above its level, for a resonance it lacks, behind an unmet
    requirement, or no perk at all) is refused as one that does not fit, so the refusal never
    says that a hidden perk exists.
    """

    key: str = "buy_thread_perk"
    name: str = "Buy Thread Perk"
    icon: str = "sparkles"
    required_input_names: ClassVar[frozenset[str]] = frozenset({"thread_id"})

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite(), OwnsThreadPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.models.perks import ThreadPerk  # noqa: PLC0415
        from world.magic.services.perks import (  # noqa: PLC0415
            buy_thread_perk,
            check_custom_text,
            display_text,
            perk_is_offered,
        )

        thread = own_thread(actor.sheet_data, kwargs.get("thread_id"))
        perk_id = _number(kwargs.get("perk_id"))
        perk = ThreadPerk.objects.filter(pk=perk_id).first() if perk_id is not None else None
        custom_name, custom_description = self._text(kwargs)
        look_text = self._line(kwargs, CUSTOM_LOOK_TEXT_KWARG) or ""
        sight_text = self._line(kwargs, CUSTOM_SIGHT_TEXT_KWARG) or ""
        try:
            if thread is None or perk is None or not perk_is_offered(thread, perk):
                raise PerkDoesNotFit
            check_custom_text(custom_name, custom_description, look_text, sight_text)
            holding = buy_thread_perk(
                thread,
                perk,
                custom_name,
                custom_description,
                custom_look_text=look_text,
                custom_sight_text=sight_text,
            )
        except ThreadPerkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        name = display_text(holding)[0]
        return ActionResult(
            success=True,
            message=f"Bought {name}.",
            data={
                "holding_id": holding.pk,
                "perk_id": perk.pk,
                "thread_id": thread.pk,
                "points_spent": holding.points_spent,
            },
        )


@dataclass
class RefundThreadPerkAction(ThreadPerkAction):
    """Refund a held perk and return its points to the thread. Kwarg: ``holding_id``.

    Refused while a scene runs in the actor's room or she is in a fight, and while a held perk on
    the thread requires this one. The row and the text she wrote stay.
    """

    key: str = "refund_thread_perk"
    name: str = "Refund Thread Perk"
    icon: str = "undo"
    required_input_names: ClassVar[frozenset[str]] = frozenset({"holding_id"})

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite(), OwnsHoldingPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.perks import refund_thread_perk  # noqa: PLC0415

        holding = own_holding(actor.sheet_data, kwargs.get("holding_id"))
        try:
            if holding is None:
                raise PerkNotHeld
            returned = refund_thread_perk(holding)
        except ThreadPerkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"{counted(returned, 'perk point')} come back.",
            data={
                "holding_id": holding.pk,
                "perk_id": holding.perk_id,
                "thread_id": holding.thread_id,
                "points_returned": returned,
            },
        )


@dataclass
class RenameThreadPerkAction(ThreadPerkAction):
    """Set the words she gave a held perk, at no cost.

    Kwargs: ``holding_id``, ``custom_name``, ``custom_description``, ``custom_look_text`` and
    ``custom_sight_text``. A blank field shows staff's own text again. A field that is not
    sent keeps the text she already wrote.
    """

    key: str = "rename_thread_perk"
    name: str = "Rename Thread Perk"
    icon: str = "pencil"
    required_input_names: ClassVar[frozenset[str]] = frozenset({"holding_id"})

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite(), OwnsHoldingPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.perks import (  # noqa: PLC0415
            check_custom_text,
            display_text,
            rename_thread_perk,
        )

        holding = own_holding(actor.sheet_data, kwargs.get("holding_id"))
        custom_name, custom_description = self._text(kwargs)
        look_text = self._line(kwargs, CUSTOM_LOOK_TEXT_KWARG)
        sight_text = self._line(kwargs, CUSTOM_SIGHT_TEXT_KWARG)
        try:
            if holding is None:
                raise PerkNotHeld
            if kwargs.get(CUSTOM_NAME_KWARG) is None:
                custom_name = holding.custom_name
            if kwargs.get(CUSTOM_DESCRIPTION_KWARG) is None:
                custom_description = holding.custom_description
            # Only a text that is sent is checked: one she is not changing is already saved.
            check_custom_text(custom_name, custom_description, look_text or "", sight_text or "")
            holding = rename_thread_perk(
                holding,
                custom_name,
                custom_description,
                custom_look_text=look_text,
                custom_sight_text=sight_text,
            )
        except ThreadPerkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Saved {display_text(holding)[0]}.",
            data={
                "holding_id": holding.pk,
                "perk_id": holding.perk_id,
                "thread_id": holding.thread_id,
            },
        )


@dataclass
class ShowThreadPerkAction(ThreadPerkAction):
    """Switch a held perk on or off for one of the actor's personas (#5403).

    Kwargs: ``holding_id``, ``persona_id`` and ``shown`` (a yes/no kwarg, yes when not sent).
    A perk adds to how a persona looks only while it is switched on there.
    """

    key: str = "show_thread_perk"
    name: str = "Show Thread Perk"
    icon: str = "eye"
    required_input_names: ClassVar[frozenset[str]] = frozenset({"holding_id", "persona_id"})

    def get_prerequisites(self) -> list:
        return [HasCharacterSheetPrerequisite(), OwnsHoldingPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        from world.magic.services.perks import display_text, set_perk_shown  # noqa: PLC0415
        from world.scenes.models import Persona  # noqa: PLC0415

        holding = own_holding(actor.sheet_data, kwargs.get("holding_id"))
        persona_id = _number(kwargs.get("persona_id"))
        persona = Persona.objects.filter(pk=persona_id).first() if persona_id is not None else None
        shown = truthy_kwarg(kwargs.get("shown", True))
        try:
            if holding is None:
                raise PerkNotHeld
            set_perk_shown(holding, persona, shown)
        except ThreadPerkError as exc:
            return ActionResult(success=False, message=exc.user_message)
        return ActionResult(
            success=True,
            message=f"Saved {display_text(holding)[0]}.",
            data={
                "holding_id": holding.pk,
                "persona_id": persona_id,
                "shown": shown,
                "thread_id": holding.thread_id,
            },
        )
