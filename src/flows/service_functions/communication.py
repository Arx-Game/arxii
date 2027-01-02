"""Communication-related service functions."""

from typing import TYPE_CHECKING

from core.message_text import fill_template
from core.wire_options import TextFrameOption
from flows.object_states.base_state import BaseState
from flows.scene_data_manager import SceneDataManager
from flows.service_functions.perception_registry import (
    register_broadcast_exclusion,
    resolve_broadcast_exclusions,
)
from flows.service_functions.serializers.room_state import build_room_state_payload
from world.scenes.constants import InteractionMode
from world.scenes.mute_services import ic_muter_account_ids
from world.scenes.name_search import worn_persona

if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB


def _echo_text(text: str, echo_of: InteractionMode | None) -> str | tuple[str, dict[str, object]]:
    """Return ``text`` as Evennia's ``(text, {options})`` form when it echoes an Interaction.

    The options mark a compatibility line whose submission is also recorded and
    pushed as a structured Interaction (#3933). Telnet prints the text; the web
    client drops the note because the Interaction is the render.
    """
    if echo_of is None:
        return text
    return (text, {"type": echo_of.value, TextFrameOption.INTERACTION_ECHO.value: True})


def send_message(  # noqa: PLR0913 - all keyword, optional, and each independently meaningful
    recipient: BaseState,
    text: str,
    caller: BaseState | None = None,
    target: BaseState | None = None,
    mapping: dict[str, object] | None = None,
    echo_of: InteractionMode | None = None,
) -> None:
    """Send text to ``recipient``.

    Args:
        recipient: The target state to receive the message.
        text: Message template. Words a player wrote go through
            ``core.message_text.as_written`` first, or in ``mapping`` (#5759).
        caller: Optional caller state for pronoun resolution.
        target: Optional target state for pronoun resolution.
        mapping: Optional mapping of additional variables to include in the
            payload. Values should be BaseState instances or plain values.
        echo_of: Set when the caller also records this line as an Interaction; the
            frame carries ``type`` and ``interaction_echo`` so a structured client
            can drop the duplicate.
    """
    resolved_mapping: dict[str, object] = {}
    if mapping:
        resolved_mapping.update(mapping)

    if caller is not None:
        resolved_mapping.setdefault("caller", caller)
    if target is not None:
        resolved_mapping.setdefault("target", target)

    parsed = fill_template(text, caller=caller, receiver=recipient, mapping=resolved_mapping)
    recipient.msg(_echo_text(parsed, echo_of))


def message_location(  # noqa: PLR0913 - all keyword, optional, and each independently meaningful
    caller: BaseState,
    text: str,
    target: BaseState | None = None,
    mapping: dict[str, object] | None = None,
    location_state: BaseState | None = None,
    echo_of: InteractionMode | None = None,
    echo_to: frozenset[int] | None = None,
) -> None:
    """Broadcast text in the caller's location. Pure real-time delivery.

    Does NOT persist anything to the database. Call record_interaction()
    separately for persistence.

    Args:
        caller: The message sender state.
        text: Message template with optional ``{key}`` markers. Words a player
            wrote go through ``core.message_text.as_written`` first, or in
            ``mapping`` (#5759).
        target: Optional secondary actor state for pronoun resolution.
        mapping: Additional mapping keys for formatting. Values should be
            BaseState instances or plain values.
        location_state: Optional pre-resolved location state. If not provided,
            the caller's location is looked up via SceneDataManager.
        echo_of: Set when the caller also records this line as an Interaction; the
            frame carries ``type`` and ``interaction_echo`` so a structured client
            can drop the duplicate.
        echo_to: The pks of the characters who also get that Interaction, when not the
            whole room does (a line at a place). Everyone else gets the line untagged, so
            their web page still shows it.
    """
    if caller.obj.location is None:
        return

    location = caller.obj.location

    if location_state is None:
        sdm = SceneDataManager()
        location_state = sdm.initialize_state_for_object(location)

    resolved_mapping: dict[str, object] = {
        "caller": caller,
        "location": location_state,
    }
    if target:
        resolved_mapping["target"] = target

    if mapping:
        resolved_mapping.update(mapping)

    excluded = resolve_broadcast_exclusions(location)
    if echo_of is not None:
        # The caller wrote this line, so they read it even while unconscious.
        excluded.discard(caller.obj)
        # Both sends below are roleplay, so a listener who muted this face misses them.
        face = worn_persona(caller.obj)
        muters = ic_muter_account_ids(persona=face) if face is not None else set()
        excluded |= {obj for obj in location.contents if obj.db_account_id in muters}
    if echo_of is None or echo_to is None:
        lines = [(echo_of, excluded)]
    else:
        lines = [
            (tag, [*excluded, *(obj for obj in location.contents if (obj.pk in echo_to) != tagged)])
            for tag, tagged in ((echo_of, True), (None, False))
        ]
    for tag, left_out in lines:
        location.msg_contents(
            _echo_text(text, tag),
            from_obj=caller.obj,
            mapping=resolved_mapping,
            exclude=left_out or None,
        )


def _dreamside_occupants(location: "ObjectDB") -> list["ObjectDB"]:
    """Occupants whose perception is dreamside (#2287) — they miss room chatter.

    Dead characters are NOT excluded: a ghost still watches and hears the
    waking room. Direct ``character.msg`` (system/vitals messages) is
    unaffected — only room broadcasts are gated.

    Registered onto the broadcast-exclusion registry (#2997, Axis 1 — see
    ``perception_registry.py``) at the bottom of this module. Self-registers
    here rather than through an owning app's ``ready()`` hook because this
    resolver's home always was ``communication.py`` itself (it only reaches
    into ``world.vitals.services`` lazily to avoid an import cycle) — routing
    its own registration through Django app-loading machinery for a function
    that already lives beside its one caller would be the more-magic option,
    not the less-magic one. A future mechanism (haunting/vision/glamour) that
    lives in its own app SHOULD register via that app's ``ready()``, mirroring
    ``commands.offer_registry.register_offer_handler``'s callers.
    """
    from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

    from world.vitals.services import perceives_dreamside  # noqa: PLC0415

    excluded = []
    for obj in location.contents:
        try:
            sheet = obj.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            continue
        if perceives_dreamside(sheet):
            excluded.append(obj)
    return excluded


register_broadcast_exclusion(_dreamside_occupants)


def send_room_state(
    caller: BaseState,
    room_state: BaseState | None = None,
) -> None:
    """Send serialized room state to ``caller``.

    Args:
        caller: The recipient state.
        room_state: Optional pre-resolved room state. If not provided,
            the caller's location is looked up via SceneDataManager.
    """
    if caller.obj.location is None:
        return

    # Character.send_room_state is the single revision-aware seam. It also
    # preserves dreamside and multi-session behavior. Keep the generic path
    # only for non-Character flow objects that cannot expose that method.
    try:
        send_state = caller.obj.send_room_state
        authenticated = caller.obj.has_account
    except AttributeError:
        send_state = None
        authenticated = False
    if send_state is not None and authenticated:
        send_state(room_state=room_state)
        return

    if room_state is None:
        room = caller.obj.location
        sdm = SceneDataManager()
        room_state = sdm.initialize_state_for_object(room)

    if room_state is None:
        return

    payload = build_room_state_payload(caller, room_state)
    caller.obj.msg(room_state=((), payload))


hooks = {
    "send_message": send_message,
    "message_location": message_location,
    "send_room_state": send_room_state,
}
