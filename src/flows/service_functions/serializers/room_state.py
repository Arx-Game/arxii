"""Serializers for room state and object data."""

from __future__ import annotations

from typing import TYPE_CHECKING

from rest_framework import serializers

from core_management.permissions import is_staff_observer
from flows.object_states.base_state import BaseState
from flows.object_states.exit_state import ExitState
from flows.types import RealmInfo, SerializedObjectState
from world.scenes.persona_display import identity_revealed_to_viewer
from world.scenes.services import same_face_for

_CHARACTERS_KIND = "characters"
_EXITS_KIND = "exits"


if TYPE_CHECKING:
    from evennia.objects.models import ObjectDB

    from world.instances.models import InstancedRoom
    from world.scenes.models import Persona


def exit_hidden_from_viewer(
    exit_obj: ObjectDB,
    viewer: ObjectDB,
    instance_by_room_id: dict[int, InstancedRoom] | None = None,
) -> bool:
    """Check the existing publication and instance-entrance visibility gates.

    Args:
        exit_obj: An already scoped Exit typeclass object.
        viewer: The actual viewing character.
        instance_by_room_id: The payload's complete destination-instance map,
            or None for a single-target read. An empty map means no instances,
            not permission to perform a fallback lookup.

    Returns:
        True when the destination is hidden from this viewer. This does not
        check concealment, room membership or ordinary traversal blockers.
    """
    destination = exit_obj.destination
    if destination is None:
        return False
    if instance_by_room_id is None:
        from behaviors.instance_entrance_package import entrance_refuses  # noqa: PLC0415

        if entrance_refuses(destination, viewer):
            return True
    else:
        instance = instance_by_room_id.get(destination.pk)
        if instance is not None:
            from behaviors.instance_entrance_package import instance_refuses  # noqa: PLC0415

            if instance_refuses(instance, viewer):
                return True
    if viewer.is_story_runner:
        return False
    profile = destination.room_profile_or_none
    return profile is not None and profile.published_at is None


class ObjectStateSerializer(serializers.Serializer):
    """Serializer for BaseState instances."""

    dbref = serializers.CharField()
    name = serializers.CharField()
    thumbnail_url = serializers.URLField(allow_null=True)
    persona_id = serializers.IntegerField(allow_null=True)
    roster_entry_id = serializers.IntegerField(allow_null=True)
    is_mission_board = serializers.BooleanField()
    place_id = serializers.IntegerField(allow_null=True)
    in_scene = serializers.BooleanField(allow_null=True)

    def to_representation(self, instance):
        """Convert BaseState instance to dict representation."""
        if not isinstance(instance, BaseState):
            msg = f"Expected BaseState instance, got {type(instance)}"
            raise serializers.ValidationError(
                msg,
            )

        looker = self.context.get("looker") if self.context else None

        board_target_ids = (self.context or {}).get("board_target_ids") or frozenset()

        presented = instance.presented_persona()

        return {
            "dbref": instance.obj.dbref,
            "name": instance.get_display_name(looker=looker),
            "thumbnail_url": self._resolve_thumbnail_for_viewer(instance, looker),
            # #4030 — the presented persona (a mask's own pk when masked), so a room-list
            # row can open the persona menu. Never the primary persona behind a mask.
            "persona_id": presented.pk if presented is not None else None,
            # #5403 — the id the sheet page route takes; neither the dbref nor a sheet pk.
            "roster_entry_id": self._sheet_page_entry_id(presented, looker),
            # #3044 — lets the web room-objects panel offer a "View Board"
            # affordance without string-matching object names. A board is a
            # plain examinable Object with an active BOARD-kind MissionGiver
            # pointed at it (no dedicated typeclass — see MissionGiver's
            # docstring), so this can't be derived from typeclass alone.
            "is_mission_board": instance.obj.pk in board_target_ids,
            # #3810 — the character's current Place, if any; None for
            # non-characters and for characters with no active PlacePresence.
            # Batched by the caller (see `_serialize_contents`'s
            # `place_by_character_id`) rather than looked up per row.
            "place_id": (self.context or {}).get("place_by_character_id", {}).get(instance.obj.pk),
            # #3867 — whether this character has entered the room's live scene; None
            # with no live scene or for a non-character. Batched by the caller from
            # `participation.entered_sheet_ids`, one query per payload.
            "in_scene": self._in_scene(instance),
        }

    @staticmethod
    def _sheet_page_entry_id(persona: Persona | None, looker: BaseState | None) -> int | None:
        """The roster entry a viewer's "Character sheet" link opens (#5403).

        None unless the viewer may link the face worn to its character, so a mask's row
        never carries who is under it.
        """
        if persona is None:
            return None
        viewer = looker.obj if looker is not None else None
        viewer_sheet = viewer.character_sheet if viewer is not None else None
        sheet = persona.character_sheet
        known = identity_revealed_to_viewer(
            persona,
            viewer_sheet=viewer_sheet,
            is_staff=viewer is not None and is_staff_observer(viewer),
        ) or same_face_for(viewer_sheet, persona, sheet.primary_persona)
        if not known:
            return None
        entry = sheet.roster_entry_or_none
        return entry.pk if entry is not None else None

    def _in_scene(self, instance: BaseState) -> bool | None:
        entered = (self.context or {}).get("entered_sheet_ids")
        if entered is None or not (self.context or {}).get("is_character", False):
            return None
        return instance.obj.pk in entered

    def _resolve_thumbnail_for_viewer(
        self,
        instance: BaseState,
        looker: BaseState | None,
    ) -> str | None:
        """Re-resolve thumbnail with viewer-aware condition visibility (#2196).

        ``BaseState.__init__`` resolves the thumbnail without knowing who's
        looking. Here, when we have a looker, we re-check hidden conditions
        only if the looker owns the character (sees their own conditions).
        """
        from world.conditions.thumbnail_services import resolve_thumbnail  # noqa: PLC0415

        viewer_can_see_hidden = looker is not None and looker.obj == instance.obj
        return resolve_thumbnail(
            instance.obj,
            persona=instance.presented_persona(),
            viewer_can_see_hidden=viewer_can_see_hidden,
        )


class SceneDataSerializer(serializers.Serializer):
    """Serializer for scene data."""

    id = serializers.IntegerField()
    name = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    is_owner = serializers.BooleanField()
    has_unseen_observer = serializers.BooleanField()
    viewer_entered = serializers.BooleanField()

    def to_representation(self, instance):
        """Convert scene data to dict representation."""
        if instance is None:
            return None

        # If instance has no valid ID, treat as no scene
        try:
            scene_id = instance.id
        except AttributeError:
            scene_id = None
        if scene_id is None:
            return None

        caller = self.context.get("caller")
        if not caller:
            msg = "Caller context is required for scene data"
            raise serializers.ValidationError(
                msg,
            )

        try:
            account = caller.account
        except AttributeError:
            account = None
        if account is None:
            is_owner = False
        else:
            try:
                is_owner = instance.is_owner(account)
            except AttributeError:
                is_owner = False

        try:
            name = instance.name
        except AttributeError:
            name = ""
        try:
            description = instance.description
        except AttributeError:
            description = ""

        from world.scenes.participation import has_entered  # noqa: PLC0415
        from world.scenes.services import has_unseen_observers  # noqa: PLC0415

        return {
            "id": scene_id,
            "name": name,
            "description": description,
            "is_owner": is_owner,
            "has_unseen_observer": has_unseen_observers(instance),
            # #3867 — the viewer's own threshold: False until their first line, which
            # the composer shows as the entrance state.
            "viewer_entered": has_entered(instance, caller.obj.pk),
        }


class RoomStatePayloadSerializer(serializers.Serializer):
    """Serializer for room state payload data."""

    room = ObjectStateSerializer()
    characters = ObjectStateSerializer(many=True)
    objects = ObjectStateSerializer(many=True)
    exits = ObjectStateSerializer(many=True)
    scene = SceneDataSerializer(allow_null=True)

    def _get_context_states(self) -> tuple[BaseState, BaseState]:
        caller = self.context.get("caller")
        room = self.context.get("room")

        if not caller or not room:
            msg = "Both 'caller' and 'room' must be provided in context"
            raise serializers.ValidationError(
                msg,
            )

        if not isinstance(caller, BaseState) or not isinstance(room, BaseState):
            msg = "Caller and room must be BaseState instances"
            raise serializers.ValidationError(
                msg,
            )

        return caller, room

    def _exit_hidden_from_looker(
        self,
        exit_state: BaseState,
        caller: BaseState,
        instance_by_room_id: dict[int, InstancedRoom],
    ) -> bool:
        """Delegate to the shared policy using the payload's batched instances."""
        return exit_hidden_from_viewer(exit_state.obj, caller.obj, instance_by_room_id)

    def _batched_instances(self, content_states: list[BaseState]) -> dict[int, InstancedRoom]:
        """The InstancedRoom record behind each exit's destination, keyed by room pk.

        RoomProfile shares ObjectDB's pk, so ``room_id`` is the destination's
        pk with no profile fetch. Empty when the room has no exits into an
        instance, which is nearly every room.
        """
        from world.instances.models import InstancedRoom  # noqa: PLC0415

        destination_ids = [
            state.obj.db_destination_id
            for state in content_states
            if isinstance(state, ExitState) and state.obj.db_destination_id is not None
        ]
        if not destination_ids:
            return {}
        return {
            instance.room_id: instance
            for instance in InstancedRoom.objects.filter(room_id__in=destination_ids)
        }

    def _is_character(self, state: BaseState) -> bool:
        """Return True if the state wraps a puppeted object (has active sessions)."""
        try:
            return bool(state.obj.sessions.all())
        except AttributeError:
            return False

    def _batched_place_ids(self, room: BaseState, character_ids: list[int]) -> dict[int, int]:
        """Batch-resolve each character's current Place, if any (#3810).

        One query for the whole room rather than a PlacePresence lookup per
        character (no-queries-in-loops). Uses ``room_profile_or_none`` rather
        than the get-or-create ``get_room_profile`` helper, matching
        ``_get_decorations``'s rationale elsewhere in this file: this is a
        payload build on the room-state hot path, never a place that should
        write a RoomProfile row into existence.
        """
        import logging  # noqa: PLC0415

        from world.scenes.place_models import PlacePresence  # noqa: PLC0415

        if not character_ids:
            return {}
        try:
            profile = room.obj.room_profile_or_none
        except AttributeError:
            return {}
        if profile is None:
            return {}
        rows = PlacePresence.objects.filter(
            place__room=profile,
            persona__character_sheet_id__in=character_ids,
        ).values_list("persona__character_sheet_id", "place_id")
        result: dict[int, int] = {}
        seen: set[int] = set()
        logger = logging.getLogger(__name__)
        for character_sheet_id, place_id in rows:
            if character_sheet_id in seen:
                logger.warning(
                    "PlacePresence: character_sheet_id=%s has more than one active "
                    "place; using the first one found",
                    character_sheet_id,
                )
                continue
            seen.add(character_sheet_id)
            result[character_sheet_id] = place_id
        return result

    def _serialize_content_state(  # noqa: PLR0913
        self,
        obj: BaseState,
        caller: BaseState,
        *,
        board_target_ids: frozenset[int],
        place_by_character_id: dict[int, int],
        entered_sheet_ids: set[int] | None,
        instance_by_room_id: dict[int, InstancedRoom],
    ) -> tuple[str, SerializedObjectState] | None:
        """Serialize one visible room object and classify its collection."""
        from world.conditions.services import can_perceive  # noqa: PLC0415

        if obj is caller:
            return None
        is_character = self._is_character(obj)
        if is_character and not can_perceive(caller.obj, obj.obj):
            return None
        if isinstance(obj, ExitState) and self._exit_hidden_from_looker(
            obj, caller, instance_by_room_id
        ):
            return None
        serialized = ObjectStateSerializer(
            obj,
            context={
                "looker": caller,
                "board_target_ids": board_target_ids,
                "place_by_character_id": place_by_character_id,
                "entered_sheet_ids": entered_sheet_ids,
                "is_character": is_character,
            },
        ).data
        kind = (
            "exits" if isinstance(obj, ExitState) else "characters" if is_character else "objects"
        )
        return kind, serialized

    def _serialize_contents(
        self,
        room: BaseState,
        caller: BaseState,
    ) -> tuple[
        list[SerializedObjectState],
        list[SerializedObjectState],
        list[SerializedObjectState],
        int | None,
    ]:
        from world.missions.constants import GiverKind  # noqa: PLC0415
        from world.missions.models import MissionGiver  # noqa: PLC0415

        characters: list[SerializedObjectState] = []
        objects: list[SerializedObjectState] = []
        exits: list[SerializedObjectState] = []
        content_states = list(room.contents)
        content_ids = [state.obj.pk for state in content_states]
        board_target_ids = frozenset(
            MissionGiver.objects.filter(
                giver_kind=GiverKind.BOARD, is_active=True, target_id__in=content_ids
            ).values_list("target_id", flat=True)
        )
        character_ids_for_places = [
            state.obj.pk for state in content_states if self._is_character(state)
        ]
        if self._is_character(caller) and caller.obj.pk not in character_ids_for_places:
            character_ids_for_places.append(caller.obj.pk)
        place_by_character_id = self._batched_place_ids(room, character_ids_for_places)
        active_scene = self._get_active_scene(room)
        entered_sheet_ids: set[int] | None = None
        if active_scene is not None:
            from world.scenes.participation import entered_sheet_ids as _entered  # noqa: PLC0415

            entered_sheet_ids = _entered(active_scene)
        instance_by_room_id = self._batched_instances(content_states)
        for obj in content_states:
            result = self._serialize_content_state(
                obj,
                caller,
                board_target_ids=board_target_ids,
                place_by_character_id=place_by_character_id,
                entered_sheet_ids=entered_sheet_ids,
                instance_by_room_id=instance_by_room_id,
            )
            if result is None:
                continue
            kind, serialized = result
            if kind == _CHARACTERS_KIND:
                characters.append(serialized)
            elif kind == _EXITS_KIND:
                exits.append(serialized)
            else:
                objects.append(serialized)
        return characters, objects, exits, place_by_character_id.get(caller.obj.pk)

    def _get_active_scene(self, room: BaseState):
        try:
            active_scene = room.active_scene
        except AttributeError:
            active_scene = None
        if active_scene is None:
            return None
        try:
            active_scene_id = active_scene.id
        except AttributeError:
            active_scene_id = None
        if active_scene_id is None:
            return None
        return active_scene

    def _get_ancestry(self, room: BaseState) -> list[dict[str, object]]:
        """Get area ancestry breadcrumbs for a room."""
        try:
            from world.areas.services import get_room_profile  # noqa: PLC0415

            profile = get_room_profile(room.obj)
        except (AttributeError, TypeError):
            return []
        if not profile.area:
            return []
        from world.areas.serializers import AreaBreadcrumbSerializer  # noqa: PLC0415
        from world.areas.services import get_ancestry  # noqa: PLC0415

        ancestry = get_ancestry(profile.area)
        return AreaBreadcrumbSerializer(ancestry, many=True).data

    def _get_realm(self, room: BaseState) -> RealmInfo | None:
        """Get effective realm for a room."""
        try:
            from world.areas.services import get_room_profile  # noqa: PLC0415

            profile = get_room_profile(room.obj)
        except (AttributeError, TypeError):
            return None
        if not profile.area:
            return None
        from world.areas.services import get_effective_realm  # noqa: PLC0415

        realm = get_effective_realm(profile.area)
        if realm is None:
            return None
        return {
            "id": realm.pk,
            "name": realm.name,
            "theme": realm.theme,
        }

    def _is_room_owner(self, caller: BaseState, room: BaseState) -> bool:
        """Whether the caller's ACTIVE persona owns this room (#1470 editor gate).

        Active persona, never primary — gating on primary would leak alt ownership.
        """
        from django.core.exceptions import ObjectDoesNotExist  # noqa: PLC0415

        from world.locations.services import is_owner  # noqa: PLC0415
        from world.scenes.services import active_persona_for_sheet  # noqa: PLC0415

        try:
            sheet = caller.obj.sheet_data
        except (AttributeError, ObjectDoesNotExist):
            return False
        return is_owner(active_persona_for_sheet(sheet), room.obj)

    def _is_room_public(self, room: BaseState) -> bool:
        """Whether the room is publicly listed (the editor's privacy toggle state)."""
        from evennia_extensions.models import room_is_publicly_listed  # noqa: PLC0415

        return room_is_publicly_listed(room.obj)

    def to_representation(self, instance):
        """Convert room state data to structured payload."""
        if isinstance(instance, dict):
            # Already serialized data
            return instance

        caller, room = self._get_context_states()

        # Serialize room data
        room_serializer = ObjectStateSerializer(room, context={"looker": caller})
        room_data = room_serializer.data
        room_data["description"] = room.description
        room_data["ancestry"] = self._get_ancestry(room)
        room_data["realm"] = self._get_realm(room)
        room_data["is_owner"] = self._is_room_owner(caller, room)
        room_data["is_public"] = self._is_room_public(room)

        # Serialize characters, objects, and exits
        characters, objects, exits, viewer_place_id = self._serialize_contents(room, caller)

        # Serialize scene data
        active_scene = self._get_active_scene(room)
        scene_serializer = SceneDataSerializer(active_scene, context={"caller": caller})
        scene_data = scene_serializer.to_representation(active_scene)

        return {
            "room": room_data,
            "characters": characters,
            "objects": objects,
            "exits": exits,
            "viewer_place_id": viewer_place_id,
            "scene": scene_data,
            "heat": self._get_heat(caller, room),
            "hub": self._get_hub(room),
            "npc_givers": self._get_npc_givers(room),
            "decorations": self._get_decorations(room),
            "comfort_level": self._get_comfort_level(room),
            "has_unseen_presence": self._has_unseen_presence(room),
            "primum": self._get_primum(caller, room),
            "charge": self._get_charge(caller, room),
        }

    def _get_primum(self, caller: BaseState, room: BaseState) -> dict[str, object]:
        """#5125 - the Primum the viewer senses here and can extract (viewer-relative).

        Only substances the caller has perceived appear, so two viewers of one room get
        different blocks.
        """
        from world.magic.serializers_primum import primum_block  # noqa: PLC0415

        return primum_block(caller.obj, room.obj)

    def _get_charge(self, caller: BaseState, room: BaseState) -> dict[str, object]:
        """#3771 - the charge the viewer senses here (viewer-relative).

        Only resonances the caller holds or has sighted here appear, as bands, never numbers.
        """
        from world.magic.serializers_charge import charge_block  # noqa: PLC0415

        return charge_block(caller.obj, room.obj)

    def _has_unseen_presence(self, room: BaseState) -> bool:
        """#3288 — whether ANY occupant carries active concealment, room-derived.

        The mandatory OOC disclosure ("hidden identity, disclosed presence"):
        unconditional and scene-independent, closing the gap where a room with
        players but no formal Scene disclosed nothing. Deliberately ignores
        per-viewer detection piercing — a viewer who has pierced the concealment
        simply has strictly more information; the flag never carries identity.
        One batched EXISTS query over the room's occupants (no-queries-in-loops).
        """
        from world.conditions.models import ConditionInstance  # noqa: PLC0415

        occupant_ids = [state.obj.pk for state in room.contents if state.obj.pk is not None]
        if not occupant_ids:
            return False
        return ConditionInstance.objects.filter(
            target_id__in=occupant_ids,
            condition__category__conceals_from_perception=True,
            is_suppressed=False,
            resolved_at__isnull=True,
        ).exists()

    def _get_decorations(self, room: BaseState) -> list[str]:
        """#2991 — placed decoration names, oldest first, so decor is legible in scenes.

        Additive: doesn't touch the room's authored ``desc``, and doesn't replace
        the owner build-HUD's richer ``comfort_summary`` breakdown.

        Read-only: ``room_profile_or_none`` (not ``world.areas.services.get_room_profile``,
        which get-or-creates) — this is a payload build on the room-state hot path, not a
        place that should ever write a ``RoomProfile`` row into existence (CI query-count /
        hot-path-write audit, #2991).
        """
        from world.buildings.models import RoomDecoration  # noqa: PLC0415

        try:
            profile = room.obj.room_profile_or_none
        except AttributeError:
            return []
        if profile is None:
            return []
        return list(
            RoomDecoration.objects.filter(room_profile=profile)
            .order_by("placed_at")
            .values_list("kind__name", flat=True)
        )

    def _get_comfort_level(self, room: BaseState) -> int:
        """#2991 — the room's bare 1-10 comfort level (no per-character offset)."""
        from world.locations.services import comfort_level  # noqa: PLC0415

        return comfort_level(room.obj)

    def _get_heat(self, caller: BaseState, room: BaseState) -> dict[str, str] | None:
        """#1765 — the caller's own pursuit tier here (self-only; None when SAFE)."""
        from world.justice.display import room_heat_payload  # noqa: PLC0415

        return room_heat_payload(caller.obj, room.obj)

    def _get_hub(self, room: BaseState) -> dict[str, object] | None:
        """#1450 — the room's civic-hub tidings block (None when no board/crier here).

        Same feed for every viewer: hub tidings are what the LOCAL societies talk
        about (room → area → societies), not viewer-scoped.
        """
        from world.areas.services import get_room_profile  # noqa: PLC0415
        from world.room_features.services import active_hub_feature  # noqa: PLC0415
        from world.tidings.services import hub_feed_for_room  # noqa: PLC0415

        profile = get_room_profile(room.obj)
        feature = active_hub_feature(profile)
        if feature is None:
            return None
        # #1826 — the hub's area anchors the public wanted board; the frontend
        # fetches /api/justice/wanted/?area= itself so this broadcast stays cheap.
        area = profile.area if profile is not None else None
        return {
            "kind": feature.feature_kind.service_strategy,
            "name": feature.feature_kind.name,
            "area_id": area.pk if area is not None else None,
            "items": [
                {
                    "kind": item.kind,
                    "headline": item.headline,
                    "subject": item.subject,
                    "category": item.category,
                    "occurred_at": item.occurred_at.isoformat(),
                }
                for item in hub_feed_for_room(room.obj, limit=10)
            ],
        }

    def _get_npc_givers(self, room: BaseState) -> list[dict[str, object]]:
        """#3044 — active class-1+ NPC placements (Functionary) standing here.

        A ``Functionary`` is the "talk to this NPC" front door
        (``world.npc_services.models.Functionary``): it carries NO ObjectDB of
        its own (a class-1 NPC is a faceless room placement, not a physical
        object), so it can never appear in ``characters``/``objects`` above —
        this is a separate, room-anchored lookup, not a per-occupant flag.
        ``role_id`` is exactly the kwarg the existing
        ``NPCInteractionDialog``/``start_interaction`` seam expects.
        """
        from world.areas.services import get_room_profile  # noqa: PLC0415
        from world.npc_services.models import Functionary  # noqa: PLC0415

        try:
            profile = get_room_profile(room.obj)
        except (AttributeError, TypeError):
            return []
        return [
            {
                "role_id": functionary.role_id,
                "name": functionary.name_override or functionary.role.name,
            }
            for functionary in Functionary.objects.filter(
                room=profile, is_active=True
            ).select_related("role")
        ]


def build_room_state_payload(caller: BaseState, room: BaseState) -> dict[str, object]:
    """Build a room state payload using Django serializers.

    This replaces the manual dict building in flows.helpers.payloads.

    Args:
        caller: State of the requesting character.
        room: Room state to describe.

    Returns:
        Structured payload describing room, objects, exits, and scene.
    """
    serializer = RoomStatePayloadSerializer(
        None,  # No instance needed, we use context
        context={"caller": caller, "room": room},
    )
    return serializer.to_representation(None)  # type: ignore[no-any-return]
