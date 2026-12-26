"""A companion lost where no scene is running (#3652)."""

from __future__ import annotations

from unittest import mock

from django.test import TestCase

from world.companions.services import narrate_companion_loss
from world.scenes.constants import InteractionMode
from world.scenes.models import Interaction


class NarrateCompanionLossTests(TestCase):
    """narrate_companion_loss (#3652): persists and broadcasts a public death line."""

    def test_none_scene_is_a_no_op(self) -> None:
        with mock.patch("world.scenes.interaction_services._broadcast_to_location") as broadcast:
            narrate_companion_loss("Ash", None)

        self.assertFalse(broadcast.called)
        self.assertFalse(
            Interaction.objects.filter(
                mode=InteractionMode.OUTCOME, content__icontains="Ash"
            ).exists()
        )
