"""Tests for the ActionEnhancement system."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from unittest.mock import MagicMock, patch

from django.test import TestCase

from actions.base import Action
from actions.constants import EnhancementSourceType
from actions.definitions.communication import SayAction, WhisperAction
from actions.enhancements import get_involuntary_enhancements
from actions.models import (
    ActionEnhancement,
    AddModifierConfig,
    ConditionOnCheckConfig,
    ModifyKwargsConfig,
)
from actions.types import ActionContext, ActionResult, TargetType
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.conditions.factories import ConditionTemplateFactory
from world.distinctions.factories import DistinctionFactory
from world.magic.factories import TechniqueFactory


@dataclass
class EnhanceableTestAction(Action):
    """Test action that reads modifiers from context."""

    key: str = "test_enhanceable"
    name: str = "Test Enhanceable"
    icon: str = "test"
    category: str = "test"
    target_type: TargetType = TargetType.SELF

    def execute(
        self,
        actor: object,
        context: ActionContext | None = None,
        **kwargs: Any,
    ) -> ActionResult:
        bonus = 0
        if context:
            bonus = context.modifiers.get("check_bonus", 0)
        return ActionResult(success=True, message=f"bonus={bonus}")


class ActionContextTests(TestCase):
    """Test that ActionContext is built and passed correctly during run()."""

    def test_run_builds_context_and_passes_to_execute(self) -> None:
        action = EnhanceableTestAction()
        actor = ObjectDBFactory(db_key="Alice")
        result = action.run(actor)
        assert result.success is True
        assert result.message == "bonus=0"

    def test_run_passes_kwargs_through_context(self) -> None:
        @dataclass
        class KwargsReaderAction(Action):
            key: str = "kwargs_reader"
            name: str = "KR"
            icon: str = "test"
            category: str = "test"
            target_type: TargetType = TargetType.SELF

            def execute(
                self,
                actor: object,
                context: ActionContext | None = None,
                **kwargs: Any,
            ) -> ActionResult:
                return ActionResult(success=True, message=kwargs.get("text", ""))

        action = KwargsReaderAction()
        actor = ObjectDBFactory(db_key="Alice")
        result = action.run(actor, text="hello")
        assert result.message == "hello"


class VoluntaryEnhancementTests(TestCase):
    """Test that voluntary enhancements (passed explicitly) modify context."""

    def test_voluntary_enhancement_modifies_context(self) -> None:
        action = EnhanceableTestAction()
        actor = ObjectDBFactory(db_key="Alice")

        # Mock enhancement whose apply() adds a check bonus via modifiers
        mock_enh = MagicMock(spec=ActionEnhancement)
        mock_enh.apply = lambda ctx: ctx.modifiers.update({"check_bonus": 5})

        result = action.run(actor, enhancements=[mock_enh])
        assert result.success is True
        assert result.message == "bonus=5"

    def test_voluntary_enhancement_modifies_kwargs(self) -> None:
        @dataclass
        class TextAction(Action):
            key: str = "text_action"
            name: str = "Text"
            icon: str = "test"
            category: str = "test"
            target_type: TargetType = TargetType.AREA

            def execute(
                self,
                actor: object,
                context: ActionContext | None = None,
                **kwargs: Any,
            ) -> ActionResult:
                return ActionResult(success=True, message=kwargs.get("text", ""))

        action = TextAction()
        actor = ObjectDBFactory(
            db_key="Alice",
            db_typeclass_path="typeclasses.characters.Character",
        )
        room = ObjectDBFactory(
            db_key="Room",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        actor.location = room
        actor.save()

        # Mock enhancement whose apply() uppercases kwargs["text"]
        mock_enh = MagicMock(spec=ActionEnhancement)
        mock_enh.apply = lambda ctx: ctx.kwargs.update({"text": ctx.kwargs.get("text", "").upper()})

        result = action.run(actor, enhancements=[mock_enh], text="hello")
        assert result.message == "HELLO"


class PostEffectsTests(TestCase):
    """Test that post-effects are executed after the action."""

    def test_post_effects_run_after_execution(self) -> None:
        action = EnhanceableTestAction()
        actor = ObjectDBFactory(db_key="Alice")

        effects_log: list[str] = []

        def mock_apply(ctx: ActionContext) -> None:
            def post_effect(ctx: ActionContext) -> None:
                effects_log.append(f"result_was={ctx.result.success}")

            ctx.post_effects.append(post_effect)

        mock_enh = MagicMock(spec=ActionEnhancement)
        mock_enh.apply = mock_apply

        action.run(actor, enhancements=[mock_enh])
        assert effects_log == ["result_was=True"]

    def test_multiple_post_effects_run_in_order(self) -> None:
        action = EnhanceableTestAction()
        actor = ObjectDBFactory(db_key="Alice")

        order: list[int] = []

        def mock_apply(ctx: ActionContext) -> None:
            ctx.post_effects.append(lambda ctx: order.append(1))  # noqa: ARG005
            ctx.post_effects.append(lambda ctx: order.append(2))  # noqa: ARG005

        mock_enh = MagicMock(spec=ActionEnhancement)
        mock_enh.apply = mock_apply

        action.run(actor, enhancements=[mock_enh])
        assert order == [1, 2]


class InvoluntaryEnhancementQueryTests(TestCase):
    """Test get_involuntary_enhancements filtering logic."""

    def test_no_enhancements_returns_empty(self) -> None:
        actor = ObjectDBFactory(db_key="Alice")
        result = get_involuntary_enhancements("say", actor)
        assert result == []

    def test_filters_by_action_key_and_involuntary(self) -> None:
        actor = ObjectDBFactory(db_key="Alice")
        distinction = DistinctionFactory(name="Fire Tongue", slug="fire-tongue")

        # Involuntary enhancement for "say"
        enh = ActionEnhancement.objects.create(
            base_action_key="say",
            variant_name="Fiery Speech",
            is_involuntary=True,
            source_type=EnhancementSourceType.DISTINCTION,
            distinction=distinction,
        )

        # Voluntary enhancement for "say" (should not be returned)
        ActionEnhancement.objects.create(
            base_action_key="say",
            variant_name="Whispered Speech",
            is_involuntary=False,
            source_type=EnhancementSourceType.DISTINCTION,
            distinction=distinction,
        )

        # Involuntary enhancement for different action (should not be returned)
        ActionEnhancement.objects.create(
            base_action_key="look",
            variant_name="Dark Vision",
            is_involuntary=True,
            source_type=EnhancementSourceType.DISTINCTION,
            distinction=distinction,
        )

        # Mock should_apply_enhancement on the Distinction model
        with patch.object(
            type(distinction),
            "should_apply_enhancement",
            create=True,
            return_value=True,
        ):
            results = get_involuntary_enhancements("say", actor)

        assert len(results) == 1
        assert results[0].pk == enh.pk

    def test_source_rejects_enhancement(self) -> None:
        actor = ObjectDBFactory(db_key="Alice")
        distinction = DistinctionFactory(name="Frost Voice", slug="frost-voice")

        ActionEnhancement.objects.create(
            base_action_key="say",
            variant_name="Icy Speech",
            is_involuntary=True,
            source_type=EnhancementSourceType.DISTINCTION,
            distinction=distinction,
        )

        with patch.object(
            type(distinction),
            "should_apply_enhancement",
            create=True,
            return_value=False,
        ):
            results = get_involuntary_enhancements("say", actor)

        assert results == []

    def test_source_property_returns_distinction(self) -> None:
        distinction = DistinctionFactory(name="Eagle Eye", slug="eagle-eye")
        enh = ActionEnhancement.objects.create(
            base_action_key="look",
            variant_name="Enhanced Sight",
            is_involuntary=False,
            source_type=EnhancementSourceType.DISTINCTION,
            distinction=distinction,
        )
        assert enh.source == distinction


class InvoluntaryEnhancementIntegrationTests(TestCase):
    """Test that involuntary enhancements are applied during run()."""

    def test_involuntary_enhancement_applied_during_run(self) -> None:
        action = EnhanceableTestAction()
        actor = ObjectDBFactory(db_key="Alice")
        distinction = DistinctionFactory(name="Fire Curse", slug="fire-curse")

        enh = ActionEnhancement.objects.create(
            base_action_key="test_enhanceable",
            variant_name="Fire Bonus",
            is_involuntary=True,
            source_type=EnhancementSourceType.DISTINCTION,
            distinction=distinction,
        )

        # Create an AddModifierConfig to add check_bonus=10
        AddModifierConfig.objects.create(
            enhancement=enh,
            modifier_key="check_bonus",
            modifier_value=10,
            execution_order=0,
        )

        # Only need should_apply_enhancement — apply() is on the ActionEnhancement
        with patch.object(
            type(distinction),
            "should_apply_enhancement",
            create=True,
            return_value=True,
        ):
            result = action.run(actor)

        assert result.success is True
        assert result.message == "bonus=10"


class LoudDistinctionScenarioTests(TestCase):
    """Scenario: A character with the 'Loud' distinction automatically shouts.

    The 'Loud' distinction is involuntary — the character doesn't choose it.
    When they say something, the enhancement fires automatically and uppercases
    their speech text. This tests the full database-driven involuntary workflow:

    1. Distinction exists in DB
    2. ActionEnhancement record links it to "say" as involuntary
    3. Character performs say action
    4. System queries involuntary enhancements, finds "Loud"
    5. Distinction confirms it applies to this actor
    6. Enhancement modifies kwargs["text"] to uppercase
    7. SayAction.execute() sees the modified text
    """

    def test_loud_distinction_uppercases_say_text(self) -> None:
        room = ObjectDBFactory(
            db_key="Tavern",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        actor = ObjectDBFactory(
            db_key="Grog",
            db_typeclass_path="typeclasses.characters.Character",
            location=room,
        )
        loud = DistinctionFactory(name="Loud", slug="loud")

        enh = ActionEnhancement.objects.create(
            base_action_key="say",
            variant_name="Booming Voice",
            is_involuntary=True,
            source_type=EnhancementSourceType.DISTINCTION,
            distinction=loud,
        )

        # ModifyKwargsConfig uppercases the "text" kwarg
        ModifyKwargsConfig.objects.create(
            enhancement=enh,
            kwarg_name="text",
            transform="uppercase",
            execution_order=0,
        )

        with (
            patch.object(
                type(loud),
                "should_apply_enhancement",
                create=True,
                return_value=True,
            ),
            patch.object(room, "msg_contents") as mock_msg,
        ):
            result = SayAction().run(actor, text="hello friends")

        assert result.success is True
        # The enhancement should have uppercased the text before execute() saw it.
        # msg_contents receives the formatted string — verify it contains "HELLO FRIENDS"
        mock_msg.assert_called_once()
        # The say echoes an Interaction, so the text arrives as Evennia's
        # (text, {options}) form (#3933).
        broadcast_text, _broadcast_options = mock_msg.call_args[0][0]
        assert "HELLO FRIENDS" in broadcast_text


class AlluringVoiceTechniqueScenarioTests(TestCase):
    """Scenario: A character activates 'Alluring Voice' before whispering.

    The player has the 'Alluring Voice' technique. Before whispering to someone,
    they select this technique as a voluntary enhancement. The workflow:

    1. Technique exists in DB
    2. ActionEnhancement record links it to "whisper" as voluntary
    3. Player selects the enhancement (UI passes it to action.run())
    4. Enhancement's apply() dispatches ConditionOnCheckConfig
    5. WhisperAction.execute() sends the whisper normally
    6. The condition check fired during enhancement application

    This tests the full voluntary enhancement → config → handler pipeline.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        cls.check_category = CheckCategoryFactory(name="Social")
        cls.charm_attack = CheckTypeFactory(name="charm_attack", category=cls.check_category)
        cls.charm_defense = CheckTypeFactory(name="charm_defense", category=cls.check_category)
        cls.charmed_template = ConditionTemplateFactory(name="Charmed")

    def test_alluring_voice_applies_condition_on_check(self) -> None:
        room = ObjectDBFactory(
            db_key="Garden",
            db_typeclass_path="typeclasses.rooms.Room",
        )
        actor = ObjectDBFactory(
            db_key="Siren",
            db_typeclass_path="typeclasses.characters.Character",
            location=room,
        )
        target = ObjectDBFactory(
            db_key="Mark",
            db_typeclass_path="typeclasses.characters.Character",
            location=room,
        )
        CharacterSheetFactory(character=actor)
        CharacterSheetFactory(character=target)
        technique = TechniqueFactory(name="Alluring Voice")

        enh = ActionEnhancement.objects.create(
            base_action_key="whisper",
            variant_name="Alluring Whisper",
            is_involuntary=False,
            source_type=EnhancementSourceType.TECHNIQUE,
            technique=technique,
        )

        ConditionOnCheckConfig.objects.create(
            enhancement=enh,
            check_type=self.charm_attack,
            resistance_check_type=self.charm_defense,
            condition=self.charmed_template,
            severity=2,
            duration_rounds=5,
            source_description="Alluring Whisper",
            execution_order=0,
        )

        # Mock the check to succeed, and the condition services
        mock_check_result = make_check_result(1)

        with (
            patch.object(target, "msg"),
            patch("actions.effects.conditions.has_condition", return_value=False),
            patch(
                "actions.effects.conditions.resolve_target_difficulty",
                return_value=30,
            ),
            patch(
                "actions.effects.conditions.perform_check",
                return_value=mock_check_result,
            ),
            patch("actions.effects.conditions.apply_condition") as mock_apply_condition,
        ):
            result = WhisperAction().run(
                actor,
                enhancements=[enh],
                target=target,
                text="you look lovely tonight",
            )

        assert result.success is True
        # The ConditionOnCheckConfig handler should have attempted to apply the condition
        mock_apply_condition.assert_called_once_with(
            target,
            self.charmed_template,
            severity=2,
            duration_rounds=5,
            source_character=actor,
            source_description="Alluring Whisper",
            modifier_level=None,
        )
