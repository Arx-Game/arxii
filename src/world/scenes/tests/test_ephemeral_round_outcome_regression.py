"""A scene round's fallback outcome line stores nothing in an ephemeral scene (#5373)."""

from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from world.scenes.constants import ScenePrivacyMode
from world.scenes.factories import SceneFactory, SceneRoundFactory
from world.scenes.interaction_services import broadcast_scene_outcome
from world.scenes.models import Interaction


@tag("regression")
class EphemeralRoundOutcomeRegressionTests(TestCase):
    def _announce(self, *, round_names_the_scene: bool) -> list:
        room = RoomProfileFactory(is_public=False)
        scene = SceneFactory(location=room, privacy_mode=ScenePrivacyMode.EPHEMERAL, is_active=True)
        scene_round = SceneRoundFactory(room=room, scene=scene if round_names_the_scene else None)
        watcher = CharacterFactory(location=room.objectdb)
        with patch.object(watcher, "msg", autospec=True) as sent:
            broadcast_scene_outcome(scene_round=scene_round, narration="<Narration>")
        return sent.call_args_list

    def test_the_line_reaches_the_room_and_no_row_is_written(self) -> None:
        """Regression for #5373."""
        for round_names_the_scene in (True, False):
            with self.subTest(round_names_the_scene=round_names_the_scene):
                before = Interaction.objects.count()

                sent = self._announce(round_names_the_scene=round_names_the_scene)

                self.assertEqual(Interaction.objects.count(), before)
                self.assertIn("<Narration>", str(sent))
