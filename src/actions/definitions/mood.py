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
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.errors import InputRefused
from actions.inputs.kinds import InputKind, Number, Record, Text
from actions.inputs.shapes import NamedRow
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType
from world.character_sheets.models import MoodOption
from world.magic.services.moods import clear_moods, declare_mood

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _active_moods(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return MoodOption.objects.filter(is_active=True)


# A mood anyone may declare: an active option, by its name (any case, else the start of one) or
# its number.
DECLARABLE_MOOD = NamedRow(MoodOption, _active_moods)


@dataclass
class SetMoodAction(Action):
    """Set (or clear) the actor's sticky declared mood.

    inputs:
        mood: the active ``MoodOption`` to declare, or left out to clear the declaration (the
            web sends ``mood_id``). INTERNAL and SILENT -- message only to self, no room echo,
            no recorded Interaction.
        reason: why she feels it (#5614). With a reason, a word that names a condition lays its
            feeling on her and costs fatigue; without one the word is set and nothing else.
        depth: how many levels of the feeling to lay, 1 by default (needs a reason).

    Clearing lets every feeling go (``clear_moods``); declaring is ``declare_mood``, the one
    function the pose's mood fields call too.
    """

    key: str = "set_mood"
    name: str = "Set Mood"
    icon: str = "heart"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "mood": Record(DECLARABLE_MOOD, optional=True),
        "depth": Number(minimum=1, optional=True),
        "reason": Text(optional=True),
    }

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self,
        actor: ObjectDB,
        context: ActionContext | None = None,
        *,
        mood: MoodOption | None = None,
        reason: str = "",
        depth: int = 1,
        **kwargs: Any,
    ) -> ActionResult:
        sheet = actor.sheet_data

        if mood is None:
            clear_moods(sheet)
            return ActionResult(success=True, message="Your feelings settle.")

        try:
            declared = declare_mood(sheet, mood, reason=reason or "", depth=depth)
        except InputRefused as refusal:
            return ActionResult(success=False, message=refusal.user_message)
        line = f"You feel {mood.name.lower()}."
        if declared.added > 0:
            line += (
                f" Depth {declared.carried} of {declared.cap}."
                f" {declared.fatigue_charged} {declared.fatigue_kind.lower()} fatigue."
            )
        return ActionResult(success=True, message=line)
