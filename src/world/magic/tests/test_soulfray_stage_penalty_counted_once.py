"""A Soulfray stage's resilience penalty reaches the stage draw's roll exactly once."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionStageFactory,
    SoulfrayTemplateFactory,
)
from world.magic.factories import SoulfrayConfigFactory
from world.magic.services.soulfray import _stage_resilience_check


@tag("postgres")
class SoulfrayStagePenaltyCountedOnceTests(TestCase):
    @tag("regression")
    def test_the_stage_penalty_is_counted_once_on_a_draw_without_surplus(self) -> None:
        """Regression for #5347. A character at a Soulfray stage that carries a -10 resilience
        penalty, a whole rank, rolls her stage draw at -8 and not -16: the penalty is read
        from her active Soulfray condition and is not added a second time by the draw itself."""
        resilience = CheckTypeFactory(name="Magical Endurance")
        config = SoulfrayConfigFactory(resilience_check_type=resilience)
        template = SoulfrayTemplateFactory()
        stage = ConditionStageFactory(
            condition=template, stage_order=1, name="Fraying", severity_multiplier=1.0
        )
        ConditionCheckModifierFactory(
            condition=None, stage=stage, check_type=resilience, modifier_value=-10
        )
        sheet = CharacterSheetFactory()
        ConditionInstanceFactory(
            target=sheet.character, condition=template, current_stage=stage, severity=1
        )

        with patch(
            "world.checks.services.perform_check", return_value=make_check_result(1)
        ) as roll:
            _stage_resilience_check(
                character=sheet.character,
                soulfray_config=config,
                technique_check_result=None,
            )

        self.assertEqual(roll.call_args.kwargs["extra_modifiers"], -8)
