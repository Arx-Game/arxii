"""An instance entrance is left out of the room payload of anyone it would refuse (#696).

Who walks through it, and what closing it does, is in
``integration_tests/test_temporary_room_journeys.py``.
"""

from django.test import TestCase
from evennia.objects.models import ObjectDB

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from flows.factories import SceneDataManagerFactory
from flows.service_functions.serializers.room_state import RoomStatePayloadSerializer
from world.character_sheets.factories import CharacterSheetFactory
from world.instances.services import spawn_instanced_room

_EXIT_TYPECLASS = "typeclasses.exits.Exit"


def _room(name: str) -> ObjectDB:
    return ObjectDBFactory(db_key=name, db_typeclass_path="typeclasses.rooms.Room")


def _pc(room: ObjectDB) -> ObjectDB:
    character = CharacterFactory()
    CharacterSheetFactory(character=character)
    character.db_location = room
    character.save(update_fields=["db_location"])
    return character


def _entrance_exit(anchor: ObjectDB) -> ObjectDB:
    return ObjectDB.objects.get(db_typeclass_path=_EXIT_TYPECLASS, db_location=anchor)


class EntranceVisibilityTests(TestCase):
    """The room payload omits the entrance for anyone the package refuses."""

    def setUp(self) -> None:
        self.anchor = _room("Inn Hallway")
        self.owner = _pc(self.anchor)
        self.bystander = _pc(self.anchor)
        self.spawned = spawn_instanced_room(
            name="Darkened Interior",
            description="",
            owner=self.owner.sheet_data,
            return_location=self.anchor,
            source_key="test:visibility",
            anchor_room=self.anchor,
        )
        self.entrance = _entrance_exit(self.anchor)
        self.context = SceneDataManagerFactory()
        for obj in (self.anchor, self.spawned, self.entrance, self.owner, self.bystander):
            self.context.initialize_state_for_object(obj)
        self.room_state = self.context.get_state_by_pk(self.anchor.pk)

    def _exit_dbrefs_for(self, character: ObjectDB) -> set[str]:
        caller_state = self.context.get_state_by_pk(character.pk)
        serializer = RoomStatePayloadSerializer(
            None, context={"caller": caller_state, "room": self.room_state}
        )
        _chars, _objs, exits, _place = serializer._serialize_contents(self.room_state, caller_state)
        return {entry["dbref"] for entry in exits}

    def test_participant_sees_entrance(self) -> None:
        assert self.entrance.dbref in self._exit_dbrefs_for(self.owner)

    def test_bystander_does_not_see_entrance(self) -> None:
        assert self.entrance.dbref not in self._exit_dbrefs_for(self.bystander)
