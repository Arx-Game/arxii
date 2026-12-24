"""Tests for break_free and rally actions (#2706). Revealing a condition became a study
(#5423): ``integration_tests/test_studying_journeys.py``."""

from unittest.mock import patch

from django.test import TestCase, tag

from evennia_extensions.factories import CharacterFactory, ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.conditions.constants import BreakFreeMode
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.traits.factories import CheckOutcomeFactory


class BreakFreeActionTest(TestCase):
    def setUp(self):
        self.actor = ObjectDBFactory()
        CharacterSheetFactory(character=self.actor)
        self.check_type = CheckTypeFactory()
        self.category = ConditionCategoryFactory(alters_behavior=True)
        self.template = ConditionTemplateFactory(
            category=self.category,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=self.check_type,
        )
        self.instance = ConditionInstanceFactory(
            target=self.actor,
            condition=self.template,
            is_aware=True,
        )

    @patch("world.checks.services.perform_check")
    def test_break_free_action_success(self, mock_check):
        from actions.definitions.conditions import break_free

        mock_check.return_value = make_check_result(2)
        result = break_free.run(self.actor)
        self.assertTrue(result.success)

    def test_break_free_blocked_when_no_eligible_condition(self):
        from actions.definitions.conditions import break_free

        self.template.break_free_mode = BreakFreeMode.NONE
        self.template.save(update_fields=["break_free_mode"])
        result = break_free.run(self.actor)
        self.assertFalse(result.success)

    def test_break_free_blocked_when_unaware(self):
        from actions.definitions.conditions import break_free

        self.instance.is_aware = False
        self.instance.save(update_fields=["is_aware"])
        result = break_free.run(self.actor)
        self.assertFalse(result.success)


class RallyActionTest(TestCase):
    def setUp(self):
        # Rallying finds the ally among the people in the room, so both stand in one.
        room = ObjectDBFactory(db_key="Hall", db_typeclass_path="typeclasses.rooms.Room")
        self.target = CharacterFactory(location=room)
        CharacterSheetFactory(character=self.target)
        self.rallier = CharacterFactory(location=room)
        CharacterSheetFactory(character=self.rallier)
        self.check_type = CheckTypeFactory()
        self.category = ConditionCategoryFactory(alters_behavior=True)
        self.template = ConditionTemplateFactory(
            category=self.category,
            break_free_mode=BreakFreeMode.SELF_INITIATED,
            break_free_check_type=self.check_type,
        )
        self.instance = ConditionInstanceFactory(
            target=self.target,
            condition=self.template,
            is_aware=True,
        )

    @patch("world.checks.services.perform_check")
    def test_rally_stores_bonus(self, mock_check):
        from actions.definitions.conditions import rally

        mock_check.return_value = make_check_result(1)
        result = rally.run(self.rallier, person=self.target)
        self.assertTrue(result.success)
        self.instance.refresh_from_db()
        self.assertGreater(self.instance.pending_rally_bonus, 0)

    @patch("world.checks.services.perform_check")
    def test_rally_critical_triggers_immediate_break(self, mock_check):
        from actions.definitions.conditions import rally

        mock_check.return_value = make_check_result(2)
        result = rally.run(self.rallier, person=self.target)
        self.assertTrue(result.success)

    @tag("regression")
    @patch("world.checks.services.perform_check")
    def test_the_break_result_goes_to_the_rallied_character(self, mock_check):
        """Regression for #3771. A great Rally told the helper what only the ally should read."""
        from actions.definitions.conditions import rally

        mock_check.return_value = make_check_result(
            2, outcome=CheckOutcomeFactory(name="Critical Success", success_level=2)
        )
        with patch.object(self.target, "msg") as target_msg:
            result = rally.run(self.rallier, person=self.target)

        self.assertEqual(result.message, "Your Rally is a Critical Success!")
        target_msg.assert_called_once()
        self.assertTrue(target_msg.call_args.args[0])
        self.assertNotIn(target_msg.call_args.args[0], result.message)

    @patch("world.checks.services.perform_check")
    def test_rally_failure_no_bonus(self, mock_check):
        from actions.definitions.conditions import rally

        mock_check.return_value = make_check_result(0)
        result = rally.run(self.rallier, person=self.target)
        self.assertFalse(result.success)
        self.instance.refresh_from_db()
        self.assertEqual(self.instance.pending_rally_bonus, 0)
