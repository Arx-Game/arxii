"""The Soulfray warning names the stage a cast's anima shortfall would leave her in (#5397)."""

from __future__ import annotations

from django.test import TestCase, tag

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from world.checks.factories import ConsequenceFactory
from world.conditions.factories import ConditionStageFactory, SoulfrayTemplateFactory
from world.magic.factories import CharacterAnimaFactory, SoulfrayConfigFactory
from world.magic.services.soulfray import get_soulfray_warning


@tag("regression")
class SoulfrayWarningProjectionTests(TestCase):
    """Regression for #5397. A cast that costs more anima than she has starts Soulfray, so
    the warning she is asked to accept names the stage that shortfall would leave her in."""

    @classmethod
    def setUpTestData(cls) -> None:
        template = SoulfrayTemplateFactory()
        SoulfrayConfigFactory(deficit_scale=5)
        death_pool = ConsequencePoolFactory(name="Soulfray Death-Risk (projection test)")
        ConsequencePoolEntryFactory(
            pool=death_pool,
            consequence=ConsequenceFactory(
                label="Soul Burnout (projection test)", character_loss=True
            ),
        )
        cls.first_stage = ConditionStageFactory(
            condition=template,
            stage_order=1,
            name="Smoldering (projection test)",
            consequence_pool=None,
            severity_threshold=1,
        )
        cls.death_stage = ConditionStageFactory(
            condition=template,
            stage_order=2,
            name="Soul Rupture (projection test)",
            consequence_pool=death_pool,
            severity_threshold=4,
        )

    def setUp(self) -> None:
        self.anima = CharacterAnimaFactory(current=3, maximum=10)
        self.character = self.anima.character.character

    def test_a_cast_inside_her_anima_names_nothing(self) -> None:
        warning = get_soulfray_warning(self.character, requested_cost=3, anima=self.anima)
        self.assertIsNone(warning)

    def test_glut_counts_as_anima_she_has(self) -> None:
        self.anima.glut = 2
        warning = get_soulfray_warning(self.character, requested_cost=5, anima=self.anima)
        self.assertIsNone(warning)

    def test_a_cast_past_her_anima_names_the_stage_its_shortfall_reaches(self) -> None:
        warning = get_soulfray_warning(self.character, requested_cost=4, anima=self.anima)
        self.assertIsNotNone(warning)
        self.assertEqual(warning.stage_name, self.death_stage.name)
        self.assertTrue(warning.has_death_risk)
        self.assertEqual(warning.anima_shortfall, 1)
        self.assertEqual(
            warning.shortfall_line,
            "This costs 1 more anima than you have, so it will leave you in "
            f"{self.death_stage.name}.",
        )

    def test_a_non_lethal_cast_stops_below_the_death_risk_stage(self) -> None:
        warning = get_soulfray_warning(
            self.character, requested_cost=4, anima=self.anima, lethal=False
        )
        self.assertIsNotNone(warning)
        self.assertEqual(warning.stage_name, self.first_stage.name)
        self.assertFalse(warning.has_death_risk)
        self.assertEqual(warning.anima_shortfall, 1)

    def test_without_a_cost_it_reads_as_it_always_did(self) -> None:
        self.assertIsNone(get_soulfray_warning(self.character))
