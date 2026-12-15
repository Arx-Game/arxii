"""ImbueAction — thread imbuing finisher (ceremony/finisher pattern).

Requires a PendingRitualEffect for 'Rite of Imbuing' (created by
PerformRitualAction when the player performs that CEREMONY-kind ritual).
On success, calls spend_resonance_for_imbuing and consumes the pending effect.
A climb says where the thread now stands ("Quicksilver is now level 23."): the level
players read is the stored one (#5091). The message names the perk points the climb earned, and
the result carries ``new_perks_open`` and the message says so when the new level opens a perk the
old level did not (#4458).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.magic_shapes import HeldResonance, OwnThread
from actions.inputs.kinds import InputKind, Number, Record
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _imbued_opening(thread_name: str, bonus_line: str) -> str:
    """The rite's opening sentence, with what the bonus check added when it added anything."""
    opening = f"You complete the rite, imbuing {thread_name}."
    return f"{opening} {bonus_line}" if bonus_line else opening


@dataclass
class ImbueAction(Action):
    """Advance a thread's level by spending resonance (finisher for Rite of Imbuing)."""

    key: str = "imbue_thread"
    name: str = "Imbue Thread"
    icon: str = "flame"
    category: str = "magic"
    target_type: TargetType = TargetType.SELF

    # ``thread`` is one of her live threads, by its own name, its anchor's name or its number
    # (the web sends ``thread_id``). ``resonance`` is the resonance that pays, one she holds;
    # left out, the thread's leading resonance pays (#5123). The web sends ``resonance_id``.
    inputs: ClassVar[dict[str, InputKind]] = {
        "thread": Record(OwnThread()),
        "amount": Number(minimum=1),
        "resonance": Record(HeldResonance(), optional=True, kwarg_for_web="resonance_id"),
    }

    def get_prerequisites(self) -> list:
        from actions.prerequisites import PendingRitualEffectPrerequisite  # noqa: PLC0415

        return [PendingRitualEffectPrerequisite("Rite of Imbuing")]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        """Validate eligibility (in the service) and advance the thread."""
        from django.db import transaction  # noqa: PLC0415

        from world.magic.crossing.handlers import thread_display_name  # noqa: PLC0415
        from world.magic.exceptions import (  # noqa: PLC0415
            AnchorCapExceeded,
            LevelCapExceeded,
            MagicError,
            ProtagonismLockedError,
        )
        from world.magic.models import PendingRitualEffect  # noqa: PLC0415
        from world.magic.services.perks import perk_lines_after_imbue  # noqa: PLC0415
        from world.magic.services.resonance import spend_resonance_for_imbuing  # noqa: PLC0415

        sheet = actor.sheet_data
        thread = kwargs["thread"]
        amount = kwargs["amount"]
        # The resonance that pays; the thread's leading one when none is named (#5123).
        resonance = kwargs.get("resonance") or thread.resonance

        try:
            with transaction.atomic():
                result = spend_resonance_for_imbuing(
                    character_sheet=sheet,
                    thread=thread,
                    resonance=resonance,
                    amount=amount,
                )
                PendingRitualEffect.objects.filter(
                    character=sheet, ritual__name__iexact="Rite of Imbuing"
                ).delete()
        except ProtagonismLockedError as exc:
            return ActionResult(success=False, message=exc.user_message)
        except MagicError as exc:
            return ActionResult(success=False, message=exc.user_message)

        thread_name = thread_display_name(thread)
        shown = result.new_level
        rose = result.levels_gained > 0
        perks_open, perk_text = perk_lines_after_imbue(thread, shown - result.levels_gained)
        data = {"result": result, "new_perks_open": perks_open}
        if result.blocked_by == "CROSSING_REQUIREMENT" and result.blocked_requirement_messages:  # noqa: STRING_LITERAL
            req_list = "; ".join(result.blocked_requirement_messages)
            message = (
                f"You complete the rite, advancing {thread_name} to level "
                f"{shown}. The thread's resonance cannot cross further "
                f"until you meet the crossing requirements: {req_list}"
            )
            message = " ".join(part for part in (message, result.bonus_line, perk_text) if part)
            return ActionResult(success=True, message=message, data=data)

        message = _imbued_opening(thread_name, result.bonus_line)
        if rose:
            message += f" {thread_name} is now level {shown}."
        cap_refusal = {"LEVEL_CAP": LevelCapExceeded, "ANCHOR_CAP": AnchorCapExceeded}.get(
            result.blocked_by
        )
        if cap_refusal is not None:
            # The cap stopped the climb partway (#4585); the rest stays in the thread.
            message += f" {cap_refusal.user_message} The rest stays banked in the thread."
        if perk_text:
            message += f" {perk_text}"
        return ActionResult(success=True, message=message, data=data)
