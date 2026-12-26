"""Journeys for "Add distinctions from a table": staff paste cards, check them, and create them."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from django.test import tag
from django.urls import reverse

from integration_tests.harness import JourneyCase
from world.character_creation.constants import LifeStage
from world.character_creation.factories import LifeBeatFactory
from world.distinctions.factories import DistinctionCategoryFactory
from world.distinctions.models import Distinction
from world.mechanics.factories import ModifierTargetFactory


class PastingDistinctions(JourneyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        DistinctionCategoryFactory(name="Personality")
        ModifierTargetFactory(name="menace")
        LifeBeatFactory(name="Defining Moments", life_stage=LifeStage.YOUTH)

    @tag("regression")
    def test_a_table_edited_since_the_check_refuses_the_create(self) -> None:
        """Regression for #5675. The page says the confirm refuses when the table changed since
        the preview; an edit to the player line, the description, a heading or the figure mark
        went through unchecked."""
        self.client.force_login(
            get_user_model().objects.create_superuser("paster", "paster@example.test", "pw")
        )
        url = reverse("admin_distinction_paste")
        beat = (
            "Lap | Personality | 5 | 1 | A line. | Prose. | +Menace | beat:youth/Defining Moments"
        )
        edits = {
            "player line": beat.replace("A line.", "Another line."),
            "description": beat.replace("Prose.", "Other prose."),
            "heading": f"{beat}/Rivals",
            "figure": beat.replace("+Menace", "+Menace; figure"),
            "cost": beat.replace("| 5 |", "| 6 |"),
        }
        for changed, edited in edits.items():
            with self.subTest(changed=changed):
                as_checked, as_sent = (row.replace("Lap", changed) for row in (beat, edited))
                digest = self.client.post(url, {"text": as_checked, "action": "check"}).context[
                    "digest"
                ]

                response = self.client.post(
                    url, {"text": as_sent, "action": "create", "digest": digest}, follow=True
                )

                self.assertContains(response, "changed since the preview; check it again.")
                self.assertFalse(Distinction.objects.filter(name=changed).exists())

        # A browser drops the text box's leading blank line; the table is still the same one.
        digest = self.client.post(url, {"text": f"\n{beat}", "action": "check"}).context["digest"]
        self.client.post(url, {"text": beat, "action": "create", "digest": digest})
        self.assertTrue(Distinction.objects.filter(name="Lap").exists())
