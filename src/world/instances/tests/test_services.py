"""Tests for the instanced rooms system."""

from django.test import TestCase

from evennia_extensions.factories import ObjectDBFactory
from evennia_extensions.models import RoomProfile
from world.character_sheets.factories import CharacterSheetFactory
from world.instances.services import spawn_instanced_room


class SpawnInstancedRoomTests(TestCase):
    """Test the spawn_instanced_room service function."""

    @classmethod
    def setUpTestData(cls):
        cls.return_room = ObjectDBFactory(
            db_key="Tavern",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        cls.sheet = CharacterSheetFactory()

    def test_spawn_room_profile_is_never_publicly_listed(self):
        """Spawned room's RoomProfile is is_public=False, overriding the model default.

        Instanced rooms are temporary GM/mission/captivity scaffolding — they must
        never leak into RoomProfileViewSet public browsing or let
        ensure_scene_for_location derive a PUBLIC scene from a stale default.
        """
        room = spawn_instanced_room(
            name="Never Public Room",
            description="Should not be publicly listed.",
            owner=self.sheet,
            return_location=self.return_room,
        )

        profile = RoomProfile.objects.get(objectdb=room)
        assert profile.is_public is False
