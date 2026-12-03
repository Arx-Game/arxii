"""The Break Free card counts the rally bonus the Break Free roll adds (#5373)."""

from unittest.mock import patch

from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.services import perform_check_with_modifiers
from world.conditions.constants import BreakFreeMode
from world.conditions.control_loss import compulsion_summary_for
from world.conditions.factories import (
    CompulsionFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import attempt_break_free
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import ensure_level_ladder

# Far more than one rank of points, so a card without it reads a different chart.
_BONUS = 120


@tag("regression")
class BreakFreeCardRallyRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        seed_check_resolution_tables()
        cls.sheet = CharacterSheetFactory()
        check_type = CheckTypeFactory(name="<Break free check>")
        template = ConditionTemplateFactory(
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=check_type,
            break_free_difficulty_tenths=20,
        )
        cls.compulsion = CompulsionFactory(condition=template, check_type=check_type)
        cls.instance = ConditionInstanceFactory(
            target=cls.sheet.character,
            condition=template,
            severity=1,
            is_aware=True,
        )

    def test_the_card_reads_the_chart_the_rallied_roll_is_read_on(self) -> None:
        """Regression for #5373."""
        self.instance.pending_rally_bonus = _BONUS
        self.instance.save(update_fields=["pending_rally_bonus"])
        summary = compulsion_summary_for(
            self.sheet.character, [], found=(self.compulsion, self.instance)
        )
        card = summary.break_free_card
        rolled = []

        def roll(*args, **kwargs):
            rolled.append(perform_check_with_modifiers(*args, **kwargs))
            return rolled[-1]

        with patch("world.conditions.services.perform_check_with_modifiers", side_effect=roll):
            attempt_break_free(self.instance)

        self.assertEqual(card.rank_gap, rolled[0].rank_difference)
        self.assertIn("Rally bonus", [line.label for line in card.modifiers])
