"""Tests for RestoreSenseAction — talk a berserk ally down (#567 Task 9).

Covers:
1. A target WITH the Berserk condition, after a successful Restore-to-Sense
   check, no longer has Berserk (remove_condition is called).
2. A non-Berserk target is a graceful no-op (remove_condition not called,
   no exception raised).
3. RestoreSenseAction is registered in the social-action registry.
4. RestoreToSenseActionTemplateFactory seeds the ActionTemplate + wires
   RemoveConditionOnCheckConfig via an ActionEnhancement.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from django.test import TestCase

from actions.definitions.social import RestoreSenseAction
from actions.effects.registry import apply_effects
from actions.models import ActionEnhancement, RemoveConditionOnCheckConfig
from actions.registry import get_action
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.conditions.factories import ConditionInstanceFactory
from world.conditions.services import has_condition
from world.magic.factories import (
    BerserkConditionTemplateFactory,
    RestoreToSenseActionTemplateFactory,
)


class RestoreSenseActionRegistryTest(TestCase):
    """RestoreSenseAction is present in the registry with the expected interface."""

    def test_registered_with_correct_key(self) -> None:
        action = get_action("restore_sense")
        self.assertIsNotNone(action, "restore_sense not in registry")

    def test_target_kind_is_persona(self) -> None:
        from actions.constants import TargetKind

        action = get_action("restore_sense")
        assert action is not None
        self.assertEqual(action.target_kind, TargetKind.PERSONA)

    def test_template_name(self) -> None:
        action = get_action("restore_sense")
        assert action is not None
        self.assertIsInstance(action, RestoreSenseAction)
        # Players read "Calm" (owner ruling 2026-12-06); the registry key is unchanged.
        self.assertEqual(action.name, "Calm")
        self.assertEqual(action.template_name, "Calm")


class RestoreToSenseFactoryTest(TestCase):
    """RestoreToSenseActionTemplateFactory seeds the wiring correctly."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.berserk = BerserkConditionTemplateFactory()
        cls.check_cat = CheckCategoryFactory(name="Social")
        cls.check_type = CheckTypeFactory(name="Willpower", category=cls.check_cat)
        cls.restore_content = RestoreToSenseActionTemplateFactory(check_type=cls.check_type)

    def test_action_template_created(self) -> None:
        from actions.models import ActionTemplate

        template = ActionTemplate.objects.get(key="restore_sense")
        self.assertEqual(template.name, "Calm")
        self.assertEqual(template.category, "social")

    def test_action_enhancement_wired(self) -> None:
        enhs = ActionEnhancement.objects.filter(base_action_key="restore_sense")
        self.assertTrue(enhs.exists(), "No ActionEnhancement for restore_sense")

    def test_remove_condition_config_points_at_berserk(self) -> None:
        enh = ActionEnhancement.objects.filter(base_action_key="restore_sense").first()
        self.assertIsNotNone(enh)
        config = RemoveConditionOnCheckConfig.objects.filter(enhancement=enh).first()
        self.assertIsNotNone(config, "No RemoveConditionOnCheckConfig on enhancement")
        self.assertEqual(config.condition, self.berserk)


class RestoreSenseActionEffectTest(TestCase):
    """End-to-end: effect dispatch removes Berserk on check success, no-op otherwise."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.berserk = BerserkConditionTemplateFactory()
        cls.check_cat = CheckCategoryFactory(name="Social")
        cls.check_type = CheckTypeFactory(name="Willpower", category=cls.check_cat)
        cls.restore_content = RestoreToSenseActionTemplateFactory(check_type=cls.check_type)

    def _make_context(self, *, target: object = None) -> object:
        """Build a minimal ActionContext for effect dispatch."""
        from actions.types import ActionContext, ActionResult

        return ActionContext(
            action=MagicMock(),
            # The factory's enhancement is technique-sourced, so the handler resolves the
            # actor's technique skill (#4477): a real character, not a mock.
            actor=CharacterSheetFactory().character,
            target=target,
            kwargs={},
            scene_data=MagicMock(),
            result=ActionResult(success=True),
        )

    def _berserk_target(self) -> object:
        """A real character carrying Berserk: the handler reads her condition row (#5614)."""
        target = CharacterSheetFactory().character
        ConditionInstanceFactory(target=target, condition=self.berserk)
        return target

    def _rolled(self, success_level: int) -> MagicMock:
        """A roll's result. Berserk owns no struggle band, so the outcome row is never read."""
        rolled = MagicMock()
        rolled.success_level = success_level
        rolled.outcome = None
        return rolled

    def test_successful_check_removes_berserk_from_target(self) -> None:
        """Berserk target + successful check: the whole condition is removed."""
        target = self._berserk_target()
        context = self._make_context(target=target)

        with (
            patch("actions.effects.conditions.resolve_target_difficulty", return_value=15),
            patch("actions.effects.conditions.perform_check", return_value=self._rolled(1)),
        ):
            enh = ActionEnhancement.objects.filter(base_action_key="restore_sense").first()
            self.assertIsNotNone(enh)
            apply_effects(enh, context)

        self.assertFalse(has_condition(target, self.berserk))

    def test_failed_check_does_not_remove_berserk(self) -> None:
        """Berserk target + failed check: the condition stays."""
        target = self._berserk_target()
        context = self._make_context(target=target)

        with (
            patch("actions.effects.conditions.resolve_target_difficulty", return_value=15),
            patch("actions.effects.conditions.perform_check", return_value=self._rolled(-1)),
        ):
            enh = ActionEnhancement.objects.filter(base_action_key="restore_sense").first()
            self.assertIsNotNone(enh)
            apply_effects(enh, context)

        self.assertTrue(has_condition(target, self.berserk))

    def test_non_berserk_target_is_graceful_noop(self) -> None:
        """Non-Berserk target: no roll is spent and nothing is removed; no exception."""
        target = CharacterSheetFactory().character
        context = self._make_context(target=target)

        with (
            patch("actions.effects.conditions.perform_check") as mock_roll,
            patch("actions.effects.conditions.remove_condition") as mock_remove,
        ):
            enh = ActionEnhancement.objects.filter(base_action_key="restore_sense").first()
            self.assertIsNotNone(enh)
            apply_effects(enh, context)

        mock_roll.assert_not_called()
        mock_remove.assert_not_called()

    def test_no_target_skips_entirely(self) -> None:
        """When context.target is None, handler exits without calling remove_condition."""
        context = self._make_context(target=None)

        with patch("actions.effects.conditions.remove_condition") as mock_remove:
            enh = ActionEnhancement.objects.filter(base_action_key="restore_sense").first()
            self.assertIsNotNone(enh)
            apply_effects(enh, context)

        mock_remove.assert_not_called()
