"""A loss told to a room is not told to the owner a second time (#3652). No journey reaches
this: no caller gives both a room and somebody to tell directly."""

from __future__ import annotations

from unittest import mock

from django.test import TestCase

from evennia_extensions.factories import ObjectDBFactory
from world.companions.factories import CompanionFactory
from world.companions.services import narrate_companion_loss
from world.scenes.factories import SceneFactory


class ApplyCompanionBattleOutcomeTests(TestCase):
    def test_encounter_death_still_broadcasts_to_room_only(self):
        """Encounter scale (has a room) must not change and must not also
        deliver to the owner directly - that would double-deliver.
        """
        room = ObjectDBFactory(
            db_key="ApplyCompanionBattleOutcomeRoom",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        scene = SceneFactory(room=room)
        companion = CompanionFactory()
        owner_character = companion.owner.character

        with (
            mock.patch("world.scenes.interaction_services._broadcast_to_location") as broadcast,
            mock.patch("world.scenes.interaction_services._send_to_objects") as send_to_objects,
        ):
            narrate_companion_loss(companion.name, scene, fallback_recipients=[owner_character])

        self.assertTrue(broadcast.called)
        self.assertFalse(send_to_objects.called)
