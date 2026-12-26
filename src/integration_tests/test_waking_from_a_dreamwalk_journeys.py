"""Journey: the dream panel names a host only while the dreamer is in that host's dream (#5710).

``docs/systems/dreams.md``: ``dreamwalk_host`` is "the anchor, if any", and waking removes the
anchor. The panel is read before, during and after the walk, as an open web page reads it.
"""

from __future__ import annotations

from typing import Any

from django.test import override_settings, tag
from django.utils import timezone

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.conditions.services import apply_condition
from world.dreams.models import DreamReflection, DreamwalkPresence
from world.relationships.factories import CharacterRelationshipFactory
from world.vitals.factories import grant_dreamside_opening
from world.vitals.seeds import (
    ensure_dream_room,
    ensure_foundational_capabilities,
    ensure_sleeping_condition,
    ensure_unconscious_condition,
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

    def panel(self) -> dict[str, Any]:
        url = f"/api/dreams/{self.ysmay.sheet_data.pk}/"
        response = self.api(self.account_of(self.ysmay)).get(url)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def host(self) -> str | None:
        named = self.panel()["dreamwalk_host"]
        return named and named["name"]

    def company(self) -> set[str]:
        return {each["name"] for each in self.panel()["co_dreamers"]}

    def walk_to_hobb(self) -> None:
        self.assertIsNone(self.host())
        walked = self.web(self.ysmay, "dreamwalk", target=self.hobb.pk).detail
        self.assertTrue(walked.success, walked.message)
        self.assertEqual(self.host(), self.hobb.sheet_data.primary_persona.name)

    @tag("regression")
    def test_the_panel_names_no_host_once_she_wakes(self) -> None:
        """Regression for #5710. The panel went on naming the host after the dreamer woke."""
        self.walk_to_hobb()

        self.assertIn("You wake", self.telnet(self.ysmay, "wake"))

        self.assertFalse(DreamwalkPresence.objects.exists())
        self.assertIsNone(self.host())

    @tag("regression")
    def test_the_panel_names_no_host_once_she_comes_round(self) -> None:
        """Regression for #5710. The same happened to a dreamer who had been unconscious."""
        self.telnet(self.ysmay, "wake")
        fainted = apply_condition(self.ysmay, ensure_unconscious_condition()).instance
        self.walk_to_hobb()
        fainted.expires_at = timezone.now()
        fainted.save(update_fields=["expires_at"])

        self.assertIn("back to consciousness", self.telnet(self.ysmay, "wake"))

        self.assertIsNone(self.host())
        # She is awake: no dream room and nobody dreaming beside her.
        self.assertIsNone(self.panel()["dream_room"])
        self.assertEqual(self.company(), set())

    @tag("regression")
    def test_the_panel_names_no_host_once_he_wakes(self) -> None:
        """Regression for #5710. She is back in her own dream, and the panel named him still."""
        self.walk_to_hobb()

        self.assertIn("You wake", self.telnet(self.hobb, "wake"))

        self.assertIsNone(self.host())

    @tag("regression")
    def test_the_company_is_her_own_dreams_once_he_wakes(self) -> None:
        """Regression for #5710. With Hobb awake, the panel listed the other walkers he had left
        behind, each now in a dream of their own, and not the sleeper beside her."""
        tower = self.ysmay.location
        DreamReflection.objects.create(
            waking_room=RoomProfileFactory(objectdb=tower),
            dream_room=RoomProfileFactory(objectdb=self.make_room("The Tower in Mist")),
        )
        beside = self.make_player("Marrow", room=tower)
        walker = self.make_player("Galen", room=self.make_room("The Mill"))
        CharacterRelationshipFactory(
            source=walker.sheet_data, target=self.hobb.sheet_data, is_soul_tether=True
        )
        for sleeper in (beside, walker):
            grant_dreamside_opening(sleeper)
            self.telnet(sleeper, "sleep")
        self.walk_to_hobb()
        walked = self.web(walker, "dreamwalk", target=self.hobb.pk).detail
        self.assertTrue(walked.success, walked.message)
        self.assertEqual(self.company(), {"Hobb", "Galen"})

        self.assertIn("You wake", self.telnet(self.hobb, "wake"))

        self.assertEqual(self.company(), {"Marrow"})
