"""What the History panel calls a conversation (#5482).

A conversation reads as a real title, the people who spoke in it and a short excerpt, never
as ``Scene 12`` or "General conversation". Every name is read the way the viewer would read
it in the feed: a scene is named only when the viewer may view it, and a person is named by
the same per-viewer display map the feed uses, so a mask the viewer has not seen through
stays a mask here too (the three person services in this app's CLAUDE.md).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rest_framework.request import Request

from evennia_extensions.models import RoomProfile
from world.scenes.constants import KIND_PLACE, KIND_ROOM, KIND_WHISPER, WHISPER_MODE
from world.scenes.interaction_permissions import get_account_personas
from world.scenes.models import Persona, Scene
from world.scenes.persona_display import build_persona_display_map
from world.scenes.place_models import Place

if TYPE_CHECKING:
    from world.character_sheets.models import CharacterSheet

EXCERPT_LENGTH = 140
PARTICIPANT_LIMIT = 4
EARLIER_TALK_TITLE = "Earlier talk outside a scene (room not recorded)"
PRIVATE_SCENE_TITLE = "Private scene"
UNNAMED_SCENE_TITLE = "Untitled scene"


def excerpt_of(content: object) -> str:
    """The first line of a rendered pose, shortened to fit a history row."""
    text = " ".join(str(content or "").split())
    if len(text) <= EXCERPT_LENGTH:
        return text
    return text[: EXCERPT_LENGTH - 1].rstrip() + "…"


def _whisper_ids(rows: list[dict[str, Any]]) -> set[int]:
    """Every persona that wrote or received a whisper in ``rows``."""
    ids: set[int] = set()
    for row in rows:
        receivers = row.get("receiver_persona_ids") or []
        if str(row.get("mode") or "").lower() == WHISPER_MODE and receivers:
            ids.add(int(row["persona"]["id"]))
            ids.update(int(persona_id) for persona_id in receivers)
    return ids


class ConversationNames:
    """Titles and participants for the conversations of one page of serialized rows.

    Everything is read once for the whole page: one query each for scene names, places,
    rooms and whisper participants, never one per conversation.
    """

    def __init__(
        self, request: Request, rows: list[dict[str, Any]], *, viewer_sheet: CharacterSheet | None
    ) -> None:
        scene_ids = {row["scene"] for row in rows if row.get("scene") is not None}
        place_ids = {row["place"] for row in rows if row.get("place") is not None}
        room_ids = {row["room"] for row in rows if row.get("room") is not None}
        self._scenes: dict[int, str] = {}
        if scene_ids:
            visible = Scene.objects.viewable_by(request.user).filter(pk__in=scene_ids)
            self._scenes = dict(visible.values_list("pk", "name"))
        self._places: dict[int, tuple[str, int | None]] = {}
        if place_ids:
            self._places = {
                pk: (name, room_id)
                for pk, name, room_id in Place.objects.filter(pk__in=place_ids).values_list(
                    "pk", "name", "room_id"
                )
            }
        room_ids |= {room_id for _name, room_id in self._places.values() if room_id is not None}
        self._rooms: dict[int, str] = {}
        if room_ids:
            self._rooms = dict(
                RoomProfile.objects.filter(pk__in=room_ids).values_list("pk", "objectdb__db_key")
            )
        self._own_personas = set(get_account_personas(request))
        whisper_ids = _whisper_ids(rows)
        self._persona_names: dict[int, str] = {}
        if whisper_ids:
            display = build_persona_display_map(
                Persona.objects.filter(pk__in=whisper_ids),
                viewer_sheet=viewer_sheet,
                is_staff=bool(request.user.is_staff),
            )
            self._persona_names = {pk: name for pk, (name, _found, _reveal) in display.items()}

    def title(self, ref: dict[str, str]) -> str:
        """The title of the conversation ``ref``, as ``_conversation`` named it."""
        kind, key = ref["kind"], ref["key"]
        if kind == KIND_WHISPER:
            return self._whisper_title(key)
        if kind == KIND_PLACE:
            return self._place_title(key)
        if kind == KIND_ROOM and key.startswith("scene:"):
            scene_id = int(key.removeprefix("scene:"))
            if scene_id not in self._scenes:
                return PRIVATE_SCENE_TITLE
            return self._scenes[scene_id] or UNNAMED_SCENE_TITLE
        if kind == KIND_ROOM and key.startswith("room:"):
            room = self._rooms.get(int(key.removeprefix("room:")))
            return f"{room} (no scene)" if room else EARLIER_TALK_TITLE
        return EARLIER_TALK_TITLE

    def _place_title(self, key: str) -> str:
        name, room_id = self._places.get(int(key.removeprefix("place:")), ("", None))
        room = self._rooms.get(room_id) if room_id is not None else None
        if name and room:
            return f"{name} in {room}"
        return name or EARLIER_TALK_TITLE

    def _whisper_title(self, key: str) -> str:
        ids = [int(value) for value in key.removeprefix("whisper:").split(",")]
        others = [pk for pk in ids if pk not in self._own_personas] or ids
        names = [self._persona_names[pk] for pk in others if pk in self._persona_names]
        return f"Whisper with {', '.join(names)}" if names else "Whisper"


def participants_of(group: list[dict[str, Any]]) -> list[str]:
    """The names that spoke in ``group``, latest speaker first, as the viewer reads them."""
    names: list[str] = []
    for row in reversed(group):
        name = str(row["persona"]["name"])
        if name not in names:
            names.append(name)
        if len(names) == PARTICIPANT_LIMIT:
            break
    return names
