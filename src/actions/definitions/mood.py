"""Mood actions (#2994): declared internal state + earned detection.

``SetMoodAction`` (telnet verb ``feel``) flips the actor's sticky ``current_mood`` --
mirrors ``SetLanguageAction`` (``language.py``) exactly, including its silence: it
returns only a self-facing ``ActionResult.message``, never calls
``message_location``/``record_interaction``, so there is no room echo and no scene
Interaction row. Per the ratified spec amendments, mood is INTERNAL by design -- the
draft's outward "Demeanor"/look-composition rendering was dropped entirely.

Another character learns a mood by studying for it (#5423, ``study <name> for mood``): see
``world.forms.services.study``, which reads the Empathy specialization this module once
gated ``sense_mood`` on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from actions.base import Action
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


@dataclass
class SetMoodAction(Action):
    """Set (or clear) the actor's sticky declared mood.

    kwargs:
        mood_id: pk of the ``MoodOption`` to declare, or ``None``/omitted to clear
            the declaration. Requires the option be ``is_active``. INTERNAL and
            SILENT -- message only to self, no room echo, no recorded Interaction.
    """

    key: str = "set_mood"
    name: str = "Set Mood"
    icon: str = "heart"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        mood_id: int | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        sheet = actor.sheet_data

        if mood_id is None:
            sheet.current_mood = None
            sheet.save(update_fields=["current_mood"])
            return ActionResult(success=True, message="Your feelings settle.")

        from world.character_sheets.models import MoodOption  # noqa: PLC0415

        mood = MoodOption.objects.filter(pk=mood_id, is_active=True).first()
        if mood is None:
            return ActionResult(success=False, message="There is no such mood.")

        sheet.current_mood = mood
        sheet.save(update_fields=["current_mood"])
        return ActionResult(success=True, message=f"You feel {mood.name.lower()}.")
