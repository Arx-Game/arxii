"""Speaker queue Actions — thin wrappers over speaker_queue_services (#2356).

All REGISTRY backend, ``target_type=SELF``, ``category="scenes"``.
Shared by telnet ``CmdLine`` and the web ``SpeakerQueueViewSet``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar

from actions.base import Action
from actions.definitions.state_refusals import cannot_now
from actions.errors import (
    NOT_ABLE_MESSAGE,
    NOT_IN_ROOM_MESSAGE,
    TARGET_INVALID_MESSAGE,
    RefusalReason,
)
from actions.inputs.kinds import InputKind, Target
from actions.inputs.shapes import PersonSeen
from actions.prerequisites import HasCharacterSheetPrerequisite, Prerequisite
from actions.types import ActionResult, TargetType
from world.scenes.services import active_persona_for_sheet
from world.scenes.speaker_queue_services import (
    SpeakerQueueError,
    advance_queue,
    close_queue,
    get_active_queue,
    join_queue,
    leave_queue,
    open_queue,
    queue_entries,
    skip_speaker,
)

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from actions.types import ActionContext


def _broadcast_room_state(actor: ObjectDB) -> None:
    """Broadcast room state update to telnet clients in the room."""
    room = actor.location
    if room is not None:
        room._broadcast_room_state()  # noqa: SLF001


def _resolve_queue(actor: ObjectDB) -> tuple[Any, Any, Any] | ActionResult:
    """Resolve the actor's room, persona, and active queue.

    Returns ``(room, persona, queue)`` on success, or a failure ``ActionResult``
    when the room is missing or no active queue exists.
    """
    room = actor.location
    if room is None:
        return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
    persona = active_persona_for_sheet(actor.sheet_data)
    queue = get_active_queue(room)
    if queue is None:
        return cannot_now(RefusalReason.NO_QUEUE)
    return room, persona, queue


@dataclass
class OpenSpeakerQueueAction(Action):
    """Open a speaker queue in the actor's current room."""

    key: str = "open_speaker_queue"
    name: str = "Open Speaker Queue"
    icon: str = "list-plus"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        persona = active_persona_for_sheet(actor.sheet_data)
        try:
            open_queue(room, persona)
        except SpeakerQueueError as exc:
            return ActionResult(success=False, message=exc.user_message)
        _broadcast_room_state(actor)
        return ActionResult(success=True, message="A speaker queue is now open.")


@dataclass
class CloseSpeakerQueueAction(Action):
    """Close the active speaker queue in the actor's room.

    Authority: the queue opener or a scene GM/staff.
    """

    key: str = "close_speaker_queue"
    name: str = "Close Speaker Queue"
    icon: str = "list-x"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        resolved = _resolve_queue(actor)
        if isinstance(resolved, ActionResult):
            return resolved
        _, persona, queue = resolved
        is_staff = bool(actor.account and actor.account.is_staff)
        if not (queue.opened_by_id == persona.pk or is_staff):
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
        close_queue(queue)
        _broadcast_room_state(actor)
        return ActionResult(success=True, message="The speaker queue is now closed.")


@dataclass
class JoinSpeakerQueueAction(Action):
    """Join the active speaker queue in the actor's room."""

    key: str = "join_speaker_queue"
    name: str = "Join Speaker Queue"
    icon: str = "list-end"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        resolved = _resolve_queue(actor)
        if isinstance(resolved, ActionResult):
            return resolved
        _, persona, queue = resolved
        try:
            entry = join_queue(queue, persona)
        except SpeakerQueueError as exc:
            return ActionResult(success=False, message=exc.user_message)
        _broadcast_room_state(actor)
        return ActionResult(
            success=True,
            message=f"You are now in line at position {entry.position}.",
        )


@dataclass
class LeaveSpeakerQueueAction(Action):
    """Leave the active speaker queue in the actor's room."""

    key: str = "leave_speaker_queue"
    name: str = "Leave Speaker Queue"
    icon: str = "list-minus"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        resolved = _resolve_queue(actor)
        if isinstance(resolved, ActionResult):
            return resolved
        _, persona, queue = resolved
        left = leave_queue(queue, persona)
        if not left:
            return cannot_now(RefusalReason.NOT_IN_QUEUE)
        _broadcast_room_state(actor)
        return ActionResult(success=True, message="You leave the speaker queue.")


@dataclass
class AdvanceSpeakerQueueAction(Action):
    """Advance the speaker queue — remove current speaker, promote next.

    Authority: the current speaker (position 1), the queue opener, or a
    scene GM/staff. The opener's advance authority is independent of the
    current speaker's consent — it's the "keep things moving" escape valve.
    The web names the entry it shows as speaking (``speaker_entry_id``), so two
    presses for one speaker never cost the next one their turn.
    """

    key: str = "advance_speaker_queue"
    name: str = "Advance Speaker Queue"
    icon: str = "list-start"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        resolved = _resolve_queue(actor)
        if isinstance(resolved, ActionResult):
            return resolved
        _, persona, queue = resolved
        is_staff = bool(actor.account and actor.account.is_staff)
        current = queue.entries.filter(position=1).first()
        is_current = current is not None and current.persona_id == persona.pk
        is_opener = queue.opened_by_id == persona.pk
        if not (is_current or is_opener or is_staff):
            return ActionResult(success=False, message=NOT_ABLE_MESSAGE)
        try:
            next_entry = advance_queue(queue, kwargs.get("speaker_entry_id"))
        except SpeakerQueueError as exc:
            return ActionResult(success=False, message=exc.user_message)
        _broadcast_room_state(actor)
        if next_entry is None:
            return ActionResult(success=True, message="The queue is now empty.")
        return ActionResult(
            success=True,
            message=f"The queue advances. {next_entry.persona.name} is now up.",
        )


@dataclass
class SkipSpeakerAction(Action):
    """Skip a specific persona from the speaker queue.

    Open to anyone — the AFK escape valve. Takes the ``speaker`` input: the person in the
    room, found by the face they wear.
    """

    key: str = "skip_speaker"
    name: str = "Skip Speaker"
    icon: str = "list-skip-forward"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    inputs: ClassVar[dict[str, InputKind]] = {"speaker": Target(PersonSeen())}

    def get_prerequisites(self) -> list[Prerequisite]:
        return [HasCharacterSheetPrerequisite()]

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        resolved = _resolve_queue(actor)
        if isinstance(resolved, ActionResult):
            return resolved
        _, _persona, queue = resolved
        person = kwargs["speaker"]
        target_name = person.character.get_display_name(actor)
        from world.scenes.name_search import worn_persona  # noqa: PLC0415

        # The queue holds the face each speaker joined with, the one they wear (#5403).
        target_persona = worn_persona(person.character)
        if target_persona is None or not queue.entries.filter(persona=target_persona).exists():
            return ActionResult(success=False, message=TARGET_INVALID_MESSAGE)
        return _skip_result(actor, queue, target_name, skip_speaker(queue, target_persona))


@dataclass
class ShowSpeakerQueueAction(Action):
    """List the speaker queue of the actor's room, in order."""

    key: str = "show_speaker_queue"
    name: str = "Show Speaker Queue"
    icon: str = "list"
    category: str = "scenes"
    target_type: TargetType = TargetType.SELF

    def execute(
        self, actor: ObjectDB, context: ActionContext | None = None, **kwargs: Any
    ) -> ActionResult:
        room = actor.location
        if room is None:
            return ActionResult(success=False, message=NOT_IN_ROOM_MESSAGE)
        queue = get_active_queue(room)
        if queue is None:
            return ActionResult(
                success=True,
                message="There is no active speaker queue here.",
            )
        entries = list(queue_entries(queue))
        if not entries:
            return ActionResult(
                success=True,
                message="The speaker queue is open but empty.",
            )
        lines = ["Speaker queue:"]
        for entry in entries:
            marker = " >" if entry.position == 1 else f"  {entry.position}."
            lines.append(f"{marker} {entry.persona.name}")
        lines.append("")
        lines.append("Use 'queue join' to get in line, 'queue next' to advance.")
        return ActionResult(success=True, message="\n".join(lines))


def _skip_result(actor: ObjectDB, queue: Any, target_name: str, next_entry: Any) -> ActionResult:
    """Build the skip result message and broadcast."""
    _broadcast_room_state(actor)
    if next_entry is not None:
        return ActionResult(
            success=True,
            message=f"{target_name} is skipped. {next_entry.persona.name} is now up.",
        )
    if queue.entries.exists():
        return ActionResult(success=True, message=f"{target_name} is skipped.")
    return ActionResult(
        success=True,
        message=f"{target_name} is skipped. The queue is now empty.",
    )
