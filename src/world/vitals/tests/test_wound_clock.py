"""A wound that lands in a fight is stamped with its encounter and round (#4810, #5436).

The healable share that reads the stamp (75 percent, falling 5 points a round from the round
after, frozen when the fight ends) is covered by the journeys in
``integration_tests.test_fight_wounds_journeys`` and the properties in
``integration_tests.fuzz.test_wound_share_properties``.
"""

from __future__ import annotations

from django.test import TestCase, override_settings

from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.conditions.models import ConditionTemplate
from world.conditions.services import get_active_conditions
from world.scenes.constants import RoundStatus
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import WOUND_CRIPPLING_NAME
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import Wound
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import process_damage_consequences


@override_settings(SEED_SAMPLE_CONTENT=True)
class WoundStampTests(SeededLevelLadderMixin, TestCase):
    """A wound that lands in a fight records the fight and its round."""

    def _wound(self, vitals) -> Wound:
        failure = CheckOutcomeFactory(name="Failure", success_level=-1)
        with force_check_outcome(failure):
            process_damage_consequences(
                character_sheet=vitals.character_sheet, damage_dealt=60, damage_type=None
            )
        crippling = ConditionTemplate.objects.get(name=WOUND_CRIPPLING_NAME)
        instance = get_active_conditions(
            vitals.character_sheet.character, condition=crippling
        ).first()
        return Wound.objects.get(condition_instance=instance)

    def test_a_wound_in_a_fight_is_stamped_with_its_round(self) -> None:
        seed_survivability_content()
        encounter = CombatEncounterFactory(status=RoundStatus.RESOLVING, round_number=3)
        vitals = CharacterVitalsFactory(health=40, max_health=100)
        CombatParticipantFactory(encounter=encounter, character_sheet=vitals.character_sheet)

        details = self._wound(vitals)

        self.assertEqual(details.created_encounter_id, encounter.pk)
        self.assertEqual(details.created_round, 3)

    def test_a_wound_out_of_combat_is_not_stamped(self) -> None:
        seed_survivability_content()
        vitals = CharacterVitalsFactory(health=40, max_health=100)

        details = self._wound(vitals)

        self.assertIsNone(details.created_encounter_id)
        self.assertIsNone(details.created_round)
