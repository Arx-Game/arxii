"""Journey: the dream panel names a host only while the dreamer is in that host's dream (#5710).

``docs/systems/dreams.md``: ``dreamwalk_host`` is "the anchor, if any", and waking removes the
anchor. The panel is read before, during and after the walk, as an open web page reads it.
"""

from __future__ import annotations

from django.test import override_settings, tag

from integration_tests.harness import JourneyCase
from world.dreams.models import DreamwalkPresence
from world.relationships.factories import CharacterRelationshipFactory
from world.vitals.factories import grant_dreamside_opening
from world.vitals.seeds import (
    ensure_dream_room,
    ensure_foundational_capabilities,
    ensure_sleeping_condition,
)


@override_settings(SEED_SAMPLE_CONTENT=True)
class WakingFromADreamwalk(JourneyCase):
    """Ysmay and Hobb sleep in different rooms and are bound by a soul tether."""

    def setUp(self) -> None:
        super().setUp()
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        ensure_dream_room()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Tower"))
        self.hobb = self.make_player("Hobb", room=self.make_room("The Inn"))
        CharacterRelationshipFactory(
            source=self.ysmay.sheet_data, target=self.hobb.sheet_data, is_soul_tether=True
        )
        for sleeper in (self.ysmay, self.hobb):
            grant_dreamside_opening(sleeper)
            self.telnet(sleeper, "sleep")

    def host(self) -> str | None:
        url = f"/api/dreams/{self.ysmay.sheet_data.pk}/"
        response = self.api(self.account_of(self.ysmay)).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        named = response.json()["dreamwalk_host"]
        return named and named["name"]

    @tag("regression")
    def test_the_panel_names_no_host_once_she_wakes(self) -> None:
        """Regression for #5710. The panel went on naming the host after the dreamer woke."""
        self.assertIsNone(self.host())
        walked = self.web(self.ysmay, "dreamwalk", target=self.hobb.pk).detail
        self.assertTrue(walked.success, walked.message)
        self.assertEqual(self.host(), self.hobb.sheet_data.primary_persona.name)

        self.assertIn("You wake", self.telnet(self.ysmay, "wake"))

        self.assertFalse(DreamwalkPresence.objects.exists())
        self.assertIsNone(self.host())
