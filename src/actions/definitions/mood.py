"""Feeling actions (#2994, #5614): what a character feels, said by her player.

``SetMoodAction`` (telnet ``feel <mood>``) declares a feeling through ``declare_mood``. It is
silent: it returns only a self-facing ``ActionResult.message``, never calls
``message_location``/``record_interaction``, so there is no room echo and no scene Interaction
row. ``ListFeelingsAction`` (``feel`` alone) shows what she feels and changes nothing;
``ClearMoodAction`` (``feel clear``) drops her free feelings. Her mood is never stored: it is
every feeling she carries (``world.magic.services.moods``).

Another character learns a mood by studying for it (#5423, ``study <name> for mood``): see
``world.forms.services.study``, which reads the Empathy specialization this module once
gated ``sense_mood`` on.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from evennia.utils.utils import iter_to_str

from actions.base import Action
from actions.errors import InputRefused
from actions.inputs.kinds import InputKind, Number, Record, Text
from actions.inputs.shapes import NamedRow
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType
from world.character_sheets.models import MoodOption
from world.magic.services.moods import clear_free_feelings, declare_mood, feelings_felt

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _active_moods(_actor: ObjectDB) -> Any:  # noqa: OBJECTDB_PARAM - the acting character
    return MoodOption.objects.filter(is_active=True)


# A mood anyone may declare: an active option, by its name (any case, else the start of one) or
# its number.
DECLARABLE_MOOD = NamedRow(MoodOption, _active_moods, lists_choices=True)


@dataclass
class SetMoodAction(Action):
    """Declare that the actor feels a mood, and with a reason give the feeling depth.

    inputs:
        mood: the active ``MoodOption`` to declare (the web sends ``mood_id``). INTERNAL and
            SILENT -- message only to self, no room echo, no recorded Interaction.
        reason: why she feels it (#5614). With a reason, a mood that names a condition lays its
            condition on her and costs fatigue; without one the feeling is free and has no
            depth.
        depth: how many levels of the feeling to lay, 1 by default (needs a reason).

    A feeling needs a scene: where none runs the shared no-scene refusal answers.

    Declaring is ``declare_mood``, the one function the pose's mood fields call too.
    """

    key: str = "set_mood"
    name: str = "Set Mood"
    icon: str = "heart"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {
        "mood": Record(DECLARABLE_MOOD),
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
        mood: MoodOption,
        reason: str = "",
        depth: int = 1,
        **kwargs: Any,
    ) -> ActionResult:
        try:
            declared = declare_mood(actor.sheet_data, mood, reason=reason or "", depth=depth)
        except InputRefused as refusal:
            return ActionResult(success=False, message=refusal.user_message)
        line = f"You feel {mood.name.lower()}."
        if declared.added > 0:
            line += (
                f" Depth {declared.carried}/{declared.cap}."
                # What it cost her, worded as Dig Deep's cost line is.
                f" Cost: {declared.fatigue_charged} {declared.fatigue_kind.lower()} fatigue."
            )
        return ActionResult(success=True, message=line)


@dataclass
class ListFeelingsAction(Action):
    """List what the actor feels now: ``feel`` alone (owner ruling 2026-12-21).

    Her mood in one sentence (every feeling, deepest first), then each feeling that has depth
    with its depth and her reason (``feelings_felt``). It changes nothing. Message only to
    self.
    """

    key: str = "list_feelings"
    name: str = "Feelings"
    icon: str = "heart"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        felt = feelings_felt(actor.sheet_data)
        if not felt:
            return ActionResult(success=True, message="No feeling declared.")
        # Her mood first: every feeling in one sentence, as a study of her reads it.
        words = iter_to_str([feeling.name.lower() for feeling in felt], endsep=", and")
        lines = [f"You feel {words}."]
        for feeling in felt:
            if feeling.instance_id is None:
                continue
            line = f"{feeling.name}: depth {feeling.depth}/{feeling.cap}."
            lines.append(f"{line} {feeling.reason}" if feeling.reason else line)
        return ActionResult(success=True, message="\n".join(lines))


@dataclass
class ClearMoodAction(Action):
    """Drop the actor's free feelings: ``feel clear``.

    A feeling with depth stays: it comes down by calming (``calm``, or another character's
    Calm). Message only to self.
    """

    key: str = "clear_mood"
    name: str = "Clear Mood"
    icon: str = "heart"
    category: str = "social"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        clear_free_feelings(actor.sheet_data)
        return ActionResult(success=True, message="Feelings with no depth have been removed.")
