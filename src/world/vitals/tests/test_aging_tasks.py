"""What old age costs with the settings the game ships (#2756).

The rules over every setting are in ``integration_tests.fuzz.test_growing_old_properties``.
"""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance, ConditionModifierEffect
from world.mechanics.factories import max_health_modifier_target
from world.species.factories import SpeciesFactory
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder
from world.vitals.aging import (
    run_decline_checks,
)
from world.vitals.constants import (
    AGING_CHECK_TYPE_NAME,
    FRAILTY_CONDITION_NAME,
)
from world.vitals.factories import CharacterVitalsFactory


def _aware(year, month, day):
    return timezone.make_aware(timezone.datetime(year, month, day))


class DeclineCheckTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.mortal = SpeciesFactory(name="Human (decline test)")
        cls.check_type = CheckTypeFactory(name=AGING_CHECK_TYPE_NAME)
        cls.frailty = ConditionTemplateFactory(name=FRAILTY_CONDITION_NAME)
        ConditionModifierEffect.objects.create(
            condition=cls.frailty,
            modifier_target=max_health_modifier_target(),
            value=-1,
            scales_with_severity=True,
        )
        cls.fail_outcome = CheckOutcomeFactory(name="Failure (aging)", success_level=-1)
        cls.partial_outcome = CheckOutcomeFactory(name="Partial Success (aging)", success_level=0)

    def _elder(self, biological=70, base_health=100):
        character = CharacterFactory()
        sheet = CharacterSheetFactory(
            character=character, matured_years=biological, withered_years=0
        )
        sheet.species = self.mortal
        sheet.save()
        CharacterVitalsFactory(
            character_sheet=sheet,
            base_max_health=base_health,
            max_health=base_health,
            health=base_health,
        )
        return sheet

    def _frailty_severity(self, sheet):
        instance = ConditionInstance.objects.filter(
            target=sheet.character, condition=self.frailty
        ).first()
        return instance.severity if instance else 0

    def test_failure_deepens_frailty_and_difficulty_scales_with_age(self):
        ensure_level_ladder()
        sheet = self._elder(biological=70)
        with force_check_outcome(self.fail_outcome) as capture:
            checked = run_decline_checks(ic_now=_aware(1020, 1, 1))
        self.assertEqual(checked, 1)
        self.assertEqual(self._frailty_severity(sheet), 2)
        # PLACEHOLDER: (70 - 60) years past threshold x 1.4 of a level's width (8 points).
        self.assertEqual(capture.target_difficulty, 112)
        sheet.vitals.refresh_from_db()
        self.assertEqual(sheet.vitals.max_health, 98)

    def test_partial_success_costs_one(self):
        sheet = self._elder()
        with force_check_outcome(self.partial_outcome):
            run_decline_checks(ic_now=_aware(1020, 1, 1))
        self.assertEqual(self._frailty_severity(sheet), 1)

    def test_crossing_the_floor_opens_the_dying_window(self):
        sheet = self._elder(base_health=10)  # floor at 20% = 2
        ConditionInstance.objects.create(target=sheet.character, condition=self.frailty, severity=7)
        with force_check_outcome(self.fail_outcome):
            run_decline_checks(ic_now=_aware(1020, 1, 1))
        sheet.vitals.refresh_from_db()
        # severity 9 -> max health 1 <= floor 2: deadline stamped 30 IC days out.
        self.assertIsNotNone(sheet.vitals.aging_death_ic_deadline)
        self.assertEqual(
            sheet.vitals.aging_death_ic_deadline, _aware(1020, 1, 1) + timedelta(days=30)
        )
