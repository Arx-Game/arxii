"""A card's percent on one condition: how fast it builds and how hard it penalises (#5381).

The owner's rules, from the issue:

    97. "Shameless is immune through a build rate of minus 100% on Embarrassed, Humiliated
    and Shamed. The condition never gains a point on the character, so it never lands. The
    condition code's rule of 'no binary immunity' stays as written."

    "Vainglorious ... embarrassment advances twice as fast."

    Ledger: "A card's build rate for a condition", "A card's smaller penalty for a
    condition", and "The link from a lever to its condition: staff say which condition a
    rate applies to ... a rename would silently switch the card off."

Percentages add. Every expected number below is worked out from those sentences.
"""

from django.test import TestCase, tag

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.intoxication_service import imbibe
from world.conditions.models import ConditionInstance
from world.conditions.services import (
    _check_modifier_for_target,
    advance_condition_severity,
    apply_condition,
    bulk_apply_conditions,
    decay_condition_severity,
    get_check_modifier,
    get_condition_build_rate_percent_modifier,
    get_condition_control_percent_modifier,
    get_condition_penalty_percent_modifier,
)
from world.conditions.types import BulkConditionApplication
from world.magic.constants import PLACE_SECOND_STAGE_SEVERITY, PlaceStage
from world.magic.services.place_conditions import _move_to_stage
from world.mechanics.constants import (
    CONDITION_CONTROL_PERCENT_CATEGORY_NAME,
    CONDITION_INTENSITY_PERCENT_CATEGORY_NAME,
    CONDITION_PENALTY_PERCENT_CATEGORY_NAME,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.mechanics.test_helpers import condition_percent_target, grant_condition_percent
from world.species.services import _sync_condition_severity

BUILD = CONDITION_INTENSITY_PERCENT_CATEGORY_NAME
PENALTY = CONDITION_PENALTY_PERCENT_CATEGORY_NAME
CONTROL = CONDITION_CONTROL_PERCENT_CATEGORY_NAME


class ConditionPercentCase(TestCase):
    """A character, and one condition that lasts until cured and has no stages."""

    def setUp(self) -> None:
        # The lever map is a class-level cache; a row from a rolled-back test must not
        # answer for this one.
        ModifierTarget.clear_trait_cache()
        self.addCleanup(ModifierTarget.clear_trait_cache)
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.embarrassed = ConditionTemplateFactory(
            name="Embarrassed",
            default_duration_type=DurationType.UNTIL_CURED,
            default_duration_value=0,
        )

    def held(self) -> ConditionInstance | None:
        return ConditionInstance.objects.filter(
            target=self.character, condition=self.embarrassed
        ).first()


class ReadersFindTheLeverByItsLinkTests(ConditionPercentCase):
    def test_each_reader_totals_its_own_category(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)
        grant_condition_percent(self.sheet, PENALTY, self.embarrassed, -50)
        grant_condition_percent(self.sheet, CONTROL, self.embarrassed, 25)

        self.assertEqual(
            get_condition_build_rate_percent_modifier(self.sheet, self.embarrassed), 100
        )
        self.assertEqual(get_condition_penalty_percent_modifier(self.sheet, self.embarrassed), -50)
        self.assertEqual(get_condition_control_percent_modifier(self.sheet, self.embarrassed), 25)

    def test_percentages_from_two_cards_add(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 25)

        self.assertEqual(
            get_condition_build_rate_percent_modifier(self.sheet, self.embarrassed), 125
        )

    def test_a_character_without_the_card_reads_zero(self) -> None:
        condition_percent_target(BUILD, self.embarrassed)

        self.assertEqual(get_condition_build_rate_percent_modifier(self.sheet, self.embarrassed), 0)

    def test_a_renamed_condition_keeps_its_lever(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)
        self.embarrassed.name = "Mortified"
        self.embarrassed.save()

        self.assertEqual(
            get_condition_build_rate_percent_modifier(self.sheet, self.embarrassed), 100
        )

    def test_a_target_that_only_shares_the_conditions_name_is_not_read(self) -> None:
        """The match by name is gone: a target with no link reaches no condition."""
        named_alike = ModifierTargetFactory(
            category=ModifierCategoryFactory(name=BUILD), name="embarrassed"
        )
        self.assertIsNone(named_alike.target_condition_id)

        self.assertIsNone(ModifierTarget.get_for_condition(BUILD, self.embarrassed.pk))
        apply_condition(self.character, self.embarrassed, severity=3)
        self.assertEqual(self.held().severity, 3)

    def test_a_card_on_another_condition_does_not_reach_this_one(self) -> None:
        angry = ConditionTemplateFactory(name="Angry")
        grant_condition_percent(self.sheet, BUILD, angry, 100)

        apply_condition(self.character, self.embarrassed, severity=3)

        self.assertEqual(self.held().severity, 3)


class BuildRateTests(ConditionPercentCase):
    def test_a_card_at_plus_100_doubles_what_lands(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)

        result = apply_condition(self.character, self.embarrassed, severity=3)

        self.assertTrue(result.success)
        self.assertEqual(result.instance.severity, 6)

    def test_a_card_at_plus_100_doubles_a_later_gain(self) -> None:
        instance = ConditionInstanceFactory(
            target=self.character, condition=self.embarrassed, severity=2
        )
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)

        advance_condition_severity(instance, 3)

        self.assertEqual(self.held().severity, 8)

    def test_at_minus_100_nothing_lands_and_no_instance_is_created(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -100)

        result = apply_condition(self.character, self.embarrassed, severity=5)

        self.assertFalse(result.success)
        self.assertIsNone(result.instance)
        self.assertIsNone(self.held())

    def test_below_minus_100_is_still_nothing(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -100)
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -100)

        result = apply_condition(self.character, self.embarrassed, severity=5)

        self.assertIsNone(result.instance)
        self.assertIsNone(self.held())

    def test_at_minus_100_a_condition_already_held_gains_nothing(self) -> None:
        instance = ConditionInstanceFactory(
            target=self.character, condition=self.embarrassed, severity=2
        )
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -100)

        advance_condition_severity(instance, 5)

        self.assertEqual(self.held().severity, 2)

    def test_two_cards_add_before_they_scale(self) -> None:
        """-100 and +50 are -50 together, so 4 points land as 2: it is math, not a switch."""
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -100)
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 50)

        apply_condition(self.character, self.embarrassed, severity=4)

        self.assertEqual(self.held().severity, 2)

    def test_a_single_point_still_lands_at_any_rate_above_minus_100(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -50)

        apply_condition(self.character, self.embarrassed)

        self.assertEqual(self.held().severity, 1)

    def test_without_a_card_the_amount_is_untouched(self) -> None:
        condition_percent_target(BUILD, self.embarrassed)

        apply_condition(self.character, self.embarrassed, severity=3)
        advance_condition_severity(self.held(), 2)

        self.assertEqual(self.held().severity, 5)

    def test_a_bearer_with_no_sheet_takes_the_full_amount(self) -> None:
        condition_percent_target(BUILD, self.embarrassed)
        thing = ObjectDBFactory(db_key="a thing with no sheet")

        result = apply_condition(thing, self.embarrassed, severity=3)

        self.assertEqual(result.instance.severity, 3)

    def test_a_bulk_application_is_scaled_once(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)

        results = bulk_apply_conditions(
            [BulkConditionApplication(self.character, self.embarrassed, severity=2)]
        )

        self.assertEqual(results[0].instance.severity, 4)

    def test_a_bulk_application_at_minus_100_creates_nothing(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -100)

        results = bulk_apply_conditions(
            [BulkConditionApplication(self.character, self.embarrassed, severity=2)]
        )

        self.assertFalse(results[0].success)
        self.assertIsNone(self.held())

    def test_decay_is_never_scaled(self) -> None:
        instance = ConditionInstanceFactory(
            target=self.character, condition=self.embarrassed, severity=6
        )
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)

        decay_condition_severity(instance, 2)

        self.assertEqual(self.held().severity, 4)

    def test_an_exact_set_can_leave_the_rate_out(self) -> None:
        """A caller that moves the severity to a value worked out elsewhere opts out."""
        instance = ConditionInstanceFactory(
            target=self.character, condition=self.embarrassed, severity=2
        )
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)

        advance_condition_severity(instance, 3, apply_build_rate=False)
        self.assertEqual(self.held().severity, 5)

        other = CharacterSheetFactory()
        grant_condition_percent(other, BUILD, self.embarrassed, -100)
        result = apply_condition(
            other.character, self.embarrassed, severity=3, apply_build_rate=False
        )
        self.assertEqual(result.instance.severity, 3)

    @tag("regression")
    def test_a_condition_that_mirrors_a_counter_reaches_it_at_a_slower_build_rate(self) -> None:
        """Regression for #5381. A condition whose severity mirrors another counter (the
        sunlight a character stands in, the stage of a place) lands on the counter's value
        whatever the bearer's build rate: only a gain that is not a mirror is scaled."""
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -50)

        carried = _sync_condition_severity(self.character, self.embarrassed, None, 6)
        self.assertEqual(carried.severity, 6)

        other = CharacterSheetFactory()
        grant_condition_percent(other, BUILD, self.embarrassed, -100)
        placed = ConditionInstanceFactory(
            target=other.character, condition=self.embarrassed, severity=1
        )
        _move_to_stage(placed, PlaceStage.SECOND)
        self.assertEqual(placed.severity, PLACE_SECOND_STAGE_SEVERITY)

    def test_each_dose_of_a_drink_is_scaled_exactly_once(self) -> None:
        """``imbibe`` applies the first dose and advances every later one."""
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, 100)

        first = imbibe(self.character, potency=2, condition_template=self.embarrassed)
        second = imbibe(self.character, potency=2, condition_template=self.embarrassed)

        self.assertEqual(first.severity, 4)
        self.assertEqual(second.severity, 8)
        self.assertEqual(self.held().severity, 8)

    def test_a_drink_does_nothing_to_someone_the_condition_never_builds_on(self) -> None:
        grant_condition_percent(self.sheet, BUILD, self.embarrassed, -100)

        result = imbibe(self.character, potency=2, condition_template=self.embarrassed)

        self.assertFalse(result.applied)
        self.assertFalse(result.passed_out)
        self.assertIsNone(self.held())


class PenaltyPercentTests(ConditionPercentCase):
    def setUp(self) -> None:
        super().setUp()
        self.check_type = CheckTypeFactory()
        ConditionCheckModifierFactory(
            condition=self.embarrassed, check_type=self.check_type, modifier_value=-10
        )
        ConditionInstanceFactory(target=self.character, condition=self.embarrassed)

    def penalty(self) -> int:
        return get_check_modifier(self.sheet, self.check_type).total_modifier

    def test_without_a_card_the_penalty_is_as_authored(self) -> None:
        condition_percent_target(PENALTY, self.embarrassed)

        self.assertEqual(self.penalty(), -10)

    def test_a_card_at_minus_50_halves_the_penalty(self) -> None:
        grant_condition_percent(self.sheet, PENALTY, self.embarrassed, -50)

        result = get_check_modifier(self.sheet, self.check_type)

        self.assertEqual(result.total_modifier, -5)
        self.assertEqual([value for _instance, value, _vow in result.breakdown], [-5])

    def test_a_card_at_plus_100_doubles_the_penalty(self) -> None:
        grant_condition_percent(self.sheet, PENALTY, self.embarrassed, 100)

        self.assertEqual(self.penalty(), -20)

    def test_at_minus_100_or_lower_there_is_no_penalty_and_never_a_bonus(self) -> None:
        grant_condition_percent(self.sheet, PENALTY, self.embarrassed, -100)
        self.assertEqual(self.penalty(), 0)

        grant_condition_percent(self.sheet, PENALTY, self.embarrassed, -50)
        self.assertEqual(self.penalty(), 0)

    def test_a_bonus_the_condition_gives_is_not_a_penalty(self) -> None:
        other_check = CheckTypeFactory()
        ConditionCheckModifierFactory(
            condition=self.embarrassed, check_type=other_check, modifier_value=10
        )
        grant_condition_percent(self.sheet, PENALTY, self.embarrassed, -50)

        self.assertEqual(get_check_modifier(self.sheet, other_check).total_modifier, 10)

    def test_a_card_on_another_condition_leaves_this_penalty_alone(self) -> None:
        angry = ConditionTemplateFactory(name="Angry")
        grant_condition_percent(self.sheet, PENALTY, angry, -50)

        self.assertEqual(self.penalty(), -10)

    def test_a_bearer_with_no_sheet_takes_the_penalty_as_authored(self) -> None:
        condition_percent_target(PENALTY, self.embarrassed)
        opponent = ObjectDBFactory(db_key="an opponent with no sheet")
        ConditionInstanceFactory(target=opponent, condition=self.embarrassed)

        result = _check_modifier_for_target(opponent, self.check_type)

        self.assertEqual(result.total_modifier, -10)
