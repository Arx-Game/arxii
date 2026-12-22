"""A condition's stacks make its effects stronger, not only its damage each round."""

from __future__ import annotations

from django.test import TestCase, tag
from evennia.utils.idmapper.models import flush_cache

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType
from world.conditions.constants import StackBehavior
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionCheckModifierFactory,
    ConditionModifierEffectFactory,
    ConditionResistanceModifierFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import (
    CapabilityType,
    ConditionDamageDealtModifier,
    ConditionInstance,
    ConditionTemplate,
    DamageType,
)
from world.conditions.services import (
    BulkConditionApplication,
    apply_condition,
    bulk_apply_conditions,
    get_capability_status,
    get_check_modifier,
    get_condition_modifier_total,
    get_resistance_modifier,
    remove_condition,
)
from world.conditions.views import _aggregate_check_modifiers, _build_effect_lookups
from world.magic.services.de_valuation import modifier_effect_shift
from world.mechanics.factories import ModifierTargetFactory
from world.mechanics.models import ModifierTarget

ONE_STACK = {"check": -2, "resistance": -10, "capability": 4, "modifier": -3, "damage dealt": -5}
THREE_STACKS = {name: value * 3 for name, value in ONE_STACK.items()}


@tag("regression")
class StacksMakeAConditionStronger(TestCase):
    """Ysmay carries Sapped, which has one row of every kind of effect and stacks to 3."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet_pk = CharacterSheetFactory().pk
        check = CheckTypeFactory()
        frost = DamageTypeFactory()
        grip = CapabilityTypeFactory()
        target = ModifierTargetFactory()
        sapped = ConditionTemplateFactory(name="Sapped", max_stacks=3)
        ConditionCheckModifierFactory(
            condition=sapped, check_type=check, modifier_value=ONE_STACK["check"]
        )
        ConditionResistanceModifierFactory(
            condition=sapped, damage_type=frost, modifier_value=ONE_STACK["resistance"]
        )
        ConditionCapabilityEffectFactory(
            condition=sapped, capability=grip, level_tenths=ONE_STACK["capability"]
        )
        ConditionModifierEffectFactory(
            condition=sapped, modifier_target=target, value=ONE_STACK["modifier"]
        )
        ConditionDamageDealtModifier.objects.create(
            condition=sapped, damage_type=frost, modifier_percent=ONE_STACK["damage dealt"]
        )
        cls.check_pk, cls.frost_pk = check.pk, frost.pk
        cls.grip_pk, cls.target_pk, cls.sapped_pk = grip.pk, target.pk, sapped.pk
        flush_cache()

    @property
    def sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.sheet_pk)

    @property
    def sapped(self) -> ConditionTemplate:
        return ConditionTemplate.objects.get(pk=self.sapped_pk)

    def _land(self, times: int) -> None:
        for _ in range(times):
            apply_condition(self.sheet.character, self.sapped)

    def _worth(self) -> dict[str, int]:
        """What every kind of effect is worth on Ysmay now."""
        sheet = self.sheet
        frost = DamageType.objects.get(pk=self.frost_pk)
        return {
            "check": get_check_modifier(
                sheet, CheckType.objects.get(pk=self.check_pk)
            ).total_modifier,
            "resistance": get_resistance_modifier(sheet, frost).total_modifier,
            "capability": get_capability_status(
                sheet, CapabilityType.objects.get(pk=self.grip_pk)
            ).level_tenths,
            "modifier": get_condition_modifier_total(
                sheet, ModifierTarget.objects.get(pk=self.target_pk)
            ),
            "damage dealt": sheet.character.conditions.damage_dealt_percent(frost),
        }

    def test_three_stacks_are_three_times_as_strong_and_losing_one_weakens_it(self) -> None:
        """Regression for #5647. Three stacks gave the same numbers as one stack."""
        self._land(1)
        self.assertEqual(self._worth(), ONE_STACK)

        self._land(2)
        self.assertEqual(self._worth(), THREE_STACKS)

        remove_condition(self.sheet.character, self.sapped, remove_all_stacks=False)
        self.assertEqual(self._worth(), {name: value * 2 for name, value in ONE_STACK.items()})

    def test_stacks_that_only_add_rounds_add_no_strength(self) -> None:
        """Regression for #5647. "Stacks increase duration" keeps the strength of one stack."""
        sapped = self.sapped
        sapped.stack_behavior = StackBehavior.DURATION
        sapped.save()

        self._land(3)

        self.assertEqual(self._worth(), ONE_STACK)

    def test_the_conditions_summary_gives_what_the_roll_uses(self) -> None:
        """Regression for #5647. The summary worked out a check penalty without its stacks."""
        self._land(3)

        rows = list(ConditionInstance.objects.filter(target_id=self.sheet_pk))
        shown = _aggregate_check_modifiers(_build_effect_lookups(rows))

        self.assertEqual(list(shown.values()), [THREE_STACKS["check"]])

    def test_a_technique_gives_all_its_stacks_and_stops_at_the_maximum(self) -> None:
        """Regression for #5647. The first application gave 1 stack and a later one passed 3."""
        two = BulkConditionApplication(
            target=self.sheet.character, template=self.sapped, stack_count=2
        )

        (first,) = bulk_apply_conditions([two])
        self.assertEqual((first.stacks_added, first.instance.stacks), (2, 2))

        (second,) = bulk_apply_conditions([two])
        self.assertEqual((second.stacks_added, second.instance.stacks), (1, 3))

    def test_a_technique_price_counts_the_stacks_it_gives(self) -> None:
        """Regression for #5647. The price of a modifier ignored the stacks a technique gives."""
        one = modifier_effect_shift(self.sapped, severity=1, stack_count=1)
        three = modifier_effect_shift(self.sapped, severity=1, stack_count=3)

        self.assertEqual((one, three), (ONE_STACK["modifier"], THREE_STACKS["modifier"]))
