"""Bug-fix evidence: a large-battle cast roll counts the caster's conditions (#3771)."""

from django.test import TestCase, tag

from actions.factories import ActionTemplateFactory
from world.battles.constants import BattleActionKind, BattleSideRole
from world.battles.resolution import resolve_battle_technique
from world.battles.services import (
    add_side,
    begin_battle_round,
    create_battle,
    declare_battle_action,
    enlist_participant,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.test_helpers import force_check_outcome
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.magic.factories import CharacterAnimaFactory, CharacterTechniqueFactory, TechniqueFactory
from world.traits.factories import CheckOutcomeFactory


@tag("regression")
class BattleCastConditionPenaltyTests(TestCase):
    def test_battle_cast_roll_takes_a_condition_penalty_and_spends_it(self) -> None:
        """Regression for #3771.

        A condition's check modifier reaches the large-battle cast roll, and a once-only
        condition that helped that roll is spent by it.
        """
        sheet = CharacterSheetFactory()
        technique = TechniqueFactory(action_template=ActionTemplateFactory(), damage_profile=False)
        CharacterTechniqueFactory(character=sheet, technique=technique)
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        cast_check_type = technique.action_template.check_type
        template = ConditionTemplateFactory(default_duration_type=DurationType.UNTIL_USED)
        ConditionCheckModifierFactory(
            condition=template, check_type=cast_check_type, modifier_value=-5
        )
        instance = ConditionInstanceFactory(target=sheet.character, condition=template)
        instance_id = instance.pk

        battle = create_battle(name="Condition Penalty Battle")
        side = add_side(battle=battle, role=BattleSideRole.ATTACKER)
        participant = enlist_participant(battle=battle, character_sheet=sheet, side=side)
        begin_battle_round(battle=battle)
        declaration = declare_battle_action(
            participant=participant,
            action_kind=BattleActionKind.SUPPORT,
            technique=technique,
        )

        with force_check_outcome(CheckOutcomeFactory(success_level=1)) as capture:
            resolve_battle_technique(declaration=declaration)

        cast_roll = capture.calls[0]
        self.assertEqual(cast_roll.check_type, cast_check_type)
        # A balanced side with no target unit or commander adds nothing else to the roll.
        # Half a rank, which costs 8 points on the seeded ladder.
        self.assertEqual(cast_roll.extra_modifiers, -4)
        self.assertFalse(ConditionInstance.objects.filter(pk=instance_id).exists())
