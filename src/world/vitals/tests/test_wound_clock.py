"""A wound that lands outside a fight is stamped with no encounter or round (#4810, #5436).

The stamp a fight leaves is covered by ``integration_tests.test_fight_wounds_journeys``, and the
healable share that reads it (75 percent, falling 5 points a round from the round after, frozen
when the fight ends) by ``integration_tests.fuzz.test_wound_share_properties``.
"""

from __future__ import annotations

from django.test import TestCase, override_settings

from world.checks.test_helpers import SeededLevelLadderMixin, force_check_outcome
from world.conditions.models import ConditionTemplate
from world.conditions.services import get_active_conditions
from world.traits.factories import CheckOutcomeFactory
from world.vitals.constants import WOUND_CRIPPLING_NAME
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.models import Wound
from world.vitals.seeds import seed_survivability_content
from world.vitals.services import process_damage_consequences


@override_settings(SEED_SAMPLE_CONTENT=True)
class WoundStampTests(SeededLevelLadderMixin, TestCase):
    """A wound that lands outside a fight records none."""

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

    def test_a_wound_out_of_combat_is_not_stamped(self) -> None:
        seed_survivability_content()
        vitals = CharacterVitalsFactory(health=40, max_health=100)

        details = self._wound(vitals)

        self.assertIsNone(details.created_encounter_id)
        self.assertIsNone(details.created_round)
