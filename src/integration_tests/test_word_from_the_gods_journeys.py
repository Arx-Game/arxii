"""Journeys for who hears of a prayer and a vision (#5697, #4349, #3779).

Hobb lies near death; Ysmay prays for him. A god's answer is told to the one it lands on: who
prayed, to whom, and what it did. A failed prayer tells the fallen nothing, and no player prays
for another of their own characters. A vision staff send goes to its recipient alone, on record
as sent by the staff account.
"""

from __future__ import annotations

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from integration_tests.test_keeping_the_faith_journeys import staff
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionTemplateFactory
from world.narrative.models import NarrativeMessageDelivery
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.factories import CharacterVitalsFactory
from world.worship.constants import MiracleTrigger
from world.worship.factories import DevotionConfigFactory, WorshippedBeingFactory
from world.worship.models import DevotionStanding, Miracle, MiracleAppliedCondition, Prayer, Vision


def notices_to(character) -> list[str]:
    """What was stored for ``character`` to read, now or at the next login."""
    return list(
        NarrativeMessageDelivery.objects.filter(
            recipient_character_sheet=character.sheet_data
        ).values_list("message__body", flat=True)
    )


class WordFromTheGods(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        field = self.make_room("The Field")
        RoomProfileFactory(objectdb=field)
        self.ysmay = self.make_player("Ysmay", room=field)
        self.hobb = self.make_player("Hobb", room=field)
        CharacterVitalsFactory(character_sheet=self.ysmay.sheet_data, health=100, max_health=100)
        CharacterVitalsFactory(character_sheet=self.hobb.sheet_data, health=5, max_health=100)
        shepherd = WorshippedBeingFactory(name="The Shepherd", resonance_pool=500)
        DevotionConfigFactory(invocation_check_type=CheckTypeFactory(name="Invocation"))
        ConditionTemplateFactory(name="Divine Intervention Cooldown")
        miracle = Miracle.objects.create(
            name="A Hand Closes the Wound",
            being=shepherd,
            resonance_pool_cost=100,
            intervention_trigger=MiracleTrigger.NEAR_DEATH,
            favor_threshold=0,
            narrative_text="A hand closes the wound.",
        )
        MiracleAppliedCondition.objects.create(
            miracle=miracle, condition=ConditionTemplateFactory(name="Mending")
        )
        DevotionStanding.objects.create(
            character_sheet=self.ysmay.sheet_data, being=shepherd, favor=75
        )

    def pray_for_hobb(self, result: str) -> None:
        with (
            self.captureOnCommitCallbacks(execute=True),
            force_check_outcome(ensure_canonical_check_outcome(result)),
        ):
            self.telnet(self.ysmay, "pray for Hobb to The Shepherd=Spare him.")
        self.assertEqual(Prayer.objects.count(), 1)

    def test_the_fallen_are_told_who_prayed_and_what_landed_on_them(self) -> None:
        self.pray_for_hobb("Success")

        self.assertEqual(len(notices_to(self.hobb)), 2)
        told = "\n".join(notices_to(self.hobb))
        self.assertIn("Ysmay prayed to The Shepherd for you.", told)
        self.assertIn("(condition applied, Mending)", told)
        self.assertEqual(notices_to(self.ysmay), [])

    def test_the_fallen_are_told_nothing_when_no_one_answers(self) -> None:
        self.pray_for_hobb("Failure")

        self.assertEqual(notices_to(self.hobb), [])

    def test_she_cannot_pray_for_another_character_of_her_own_player(self) -> None:
        tenure = self.hobb.sheet_data.roster_entry.tenures.get()
        tenure.player_data = self.ysmay.sheet_data.roster_entry.tenures.get().player_data
        tenure.save(update_fields=["player_data"])

        told = self.telnet(self.ysmay, "pray for Hobb to The Shepherd=Spare him.")

        self.assertIn("You cannot pray for another of your own characters.", told)
        self.assertFalse(Prayer.objects.exists())

    def test_a_vision_goes_to_its_recipient_in_the_name_of_the_staff_who_sent_it(self) -> None:
        marrow = self.make_player("Marrow", room=self.hobb.location)
        staff(self, marrow)
        # A being is named in any case.
        self.assertIn("You pray to The Shepherd.", self.telnet(self.hobb, "pray the shepherd=amen"))

        self.assertIn(
            "A vision from The Shepherd reaches Hobb.",
            self.telnet(marrow, "vision Hobb from The Shepherd=A door opens."),
        )

        message = Vision.objects.get().message
        self.assertEqual(message.sender_account, self.account_of(marrow))
        self.assertEqual(message.deliveries.get().recipient_character_sheet, self.hobb.sheet_data)
        self.assertEqual(notices_to(self.hobb), ["A door opens."])
