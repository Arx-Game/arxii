"""Fuzz: what the conditions someone holds add up to.

One scaling rule covers every effect row (``docs/systems/conditions.md``, "What a stack does",
and the docstrings of the ``scaled_*`` functions): a row ticked "scales with severity"
counts once per point of effective severity, which already carries the stage's multiplier;
any other row counts once, times the stage's multiplier; then once for each stack, unless a
stack only adds rounds. Resistance rows never take the stage's multiplier on its own.
Conditions add together, a suppressed one adds nothing, and a capability stops at 0.

Damage each round reads its own "scales with stacks" box, and a long-term row waits for the
daily tick. A damage interaction's percents add up, and one that changes nothing is not
told. The price of a team percent is ``priced_percent_severity``'s formula.

Every total is summed here from the numbers the example wrote on the rows. Row values and
multipliers are whole or half numbers chosen so that no product needs rounding.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.test_helpers import DOUBLING_LADDER, seed_doubling_ladder
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import OpponentTier
from world.combat.factories import CombatOpponentFactory
from world.conditions.constants import DamageTickTiming, DurationType, StackBehavior
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionCheckModifierFactory,
    ConditionDamageInteractionFactory,
    ConditionDamageOverTimeFactory,
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionResistanceModifierFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import (
    apply_condition,
    condition_contributions,
    condition_modifier_totals_by_sheet,
    get_active_conditions,
    get_aggro_priority,
    get_all_capability_values,
    get_capability_status,
    get_check_modifier,
    get_condition_modifier_breakdown,
    get_condition_modifier_total,
    get_resistance_modifier,
    get_turn_order_modifier,
    opponent_condition_opposition,
    priced_percent_severity,
    process_damage_interactions,
    process_round_end,
    process_round_start,
)
from world.conditions.test_helpers import forget_rolled_back_rows
from world.mechanics.factories import ModifierTargetFactory

#: Each example builds its own people and rows, so half the usual number are drawn; the
#: written examples pin the boundaries.
FEWER = settings(max_examples=25)


@dataclass(frozen=True)
class Held:
    """One condition someone holds, with the one number its effect row carries."""

    value: int
    by_severity: bool = False
    severity: int = 1
    #: The current stage's multiplier, or None for a condition with no stages.
    stage: Decimal | None = None
    #: Whether the row is the stage's own instead of the whole condition's.
    on_stage: bool = False
    stacks: int = 1
    behavior: str = StackBehavior.INTENSITY
    suppressed: bool = False

    def counts(self, *, stage_scales: bool = True, stacks_scale: bool | None = None) -> int:
        """What the row is worth by the written rule."""
        if self.suppressed:
            return 0
        times = Decimal(self.severity) if self.by_severity else Decimal(1)
        if self.stage is not None and (self.by_severity or stage_scales):
            times *= self.stage
        if stacks_scale is None:
            stacks_scale = self.behavior != StackBehavior.DURATION
        return int(self.value * times) * (self.stacks if stacks_scale else 1)


#: Even numbers, so a multiplier of a half never leaves a fraction.
even_values = st.integers(-10, 10).filter(bool).map(lambda half: 2 * half)
holdings = st.lists(
    st.builds(
        Held,
        value=even_values,
        by_severity=st.booleans(),
        severity=st.sampled_from((1, 2, 4, 6)),
        stage=st.none() | st.sampled_from((Decimal("1.00"), Decimal("1.50"), Decimal("2.00"))),
        on_stage=st.booleans(),
        stacks=st.integers(1, 3),
        behavior=st.sampled_from(StackBehavior.values),
        suppressed=st.booleans(),
    ).filter(
        lambda held: held.severity > 1 or not held.by_severity or held.stage != Decimal("1.50")
    ),
    max_size=4,
)


def _hold(target: object, held: Held) -> tuple[ConditionInstance, dict[str, object]]:
    """The live condition, and the owner keyword its effect row is written with."""
    template = ConditionTemplateFactory(max_stacks=3, stack_behavior=held.behavior)
    stage = None
    if held.stage is not None:
        stage = ConditionStageFactory(
            condition=template, stage_order=1, name="Numbness", severity_multiplier=held.stage
        )
    instance = ConditionInstanceFactory(
        target=target,
        condition=template,
        severity=held.severity,
        stacks=held.stacks,
        current_stage=stage,
        is_suppressed=held.suppressed,
    )
    owner: dict[str, object] = {"condition": template}
    if held.on_stage and stage is not None:
        owner = {"condition": None, "stage": stage}
    return instance, owner


def _rows(owner: dict[str, object], value: int) -> list[tuple[dict[str, object], int]]:
    """The rows to write: the live one, and for a stage's own row one on a stage she is not
    at, which must never count."""
    rows = [(owner, value)]
    if "stage" in owner:
        later = ConditionStageFactory(condition=owner["stage"].condition, stage_order=2)
        rows.append(({"condition": None, "stage": later}, 900))
    return rows


def _points(tenths: int) -> int:
    """What ``tenths`` of a level read on the doubling ladder: 10 points at level 1, 30 at
    level 2, and between two levels the same share of the step, a half rounded up."""
    steps = (0, *DOUBLING_LADDER)
    whole, part = divmod(tenths, 10)
    points = Decimal(steps[whole])
    if part:
        points += Decimal(steps[whole + 1] - steps[whole]) * part / 10
    return int(points.quantize(Decimal(1), ROUND_HALF_UP))


class WhatTheyAddUpTo(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()

    @FEWER
    @given(run=holdings, by_category=st.lists(st.booleans(), min_size=4, max_size=4))
    @example(run=[Held(-20), Held(16)], by_category=[False] * 4)
    # One row names the check and the other its whole category: both count.
    @example(run=[Held(-16), Held(10)], by_category=[True, False, False, False])
    @example(run=[Held(-6, by_severity=True, severity=4)], by_category=[False] * 4)
    # #782: the stage's multiplier counts once, through the severity it already scales.
    @example(
        run=[Held(-6, by_severity=True, severity=4, stage=Decimal("2.00"))], by_category=[True] * 4
    )
    @example(
        run=[Held(-6, stacks=3), Held(-6, stacks=3, behavior="duration")], by_category=[True] * 4
    )
    def test_a_check_on_a_sheet_and_on_a_body_without_one(
        self, run: list[Held], by_category: list[bool]
    ) -> None:
        forget_rolled_back_rows()
        check = CheckTypeFactory(category=CheckCategoryFactory())
        elsewhere = CheckTypeFactory(category=CheckCategoryFactory())
        sheet = CharacterSheetFactory()
        body = ObjectDBFactory(db_key="an opponent with no sheet")
        labels: dict[str, int] = {}
        for held, whole_category in zip(run, by_category, strict=False):
            reach = (
                {"check_type": None, "check_category": check.category}
                if whole_category
                else {"check_type": check}
            )
            for target in (sheet.character, body):
                instance, owner = _hold(target, held)
                ConditionCheckModifierFactory(
                    **owner,
                    **reach,
                    modifier_value=held.value,
                    scales_with_severity=held.by_severity,
                )
                if target is sheet.character and not held.suppressed:
                    name = instance.condition.name
                    label = name if held.stage is None else f"{name} (Numbness)"
                    labels[label] = held.counts()

        total = sum(held.counts() for held in run)
        self.assertEqual(get_check_modifier(sheet, check).total_modifier, total)
        self.assertEqual(opponent_condition_opposition(body, check), total)
        self.assertEqual(get_check_modifier(sheet, elsewhere).total_modifier, 0)
        told = condition_contributions(sheet, check)
        self.assertEqual({row.source_label: row.value for row in told}, labels)
        self.assertTrue(all(row.source_kind == ModifierSourceKind.CONDITION for row in told))

    @FEWER
    @given(run=holdings)
    @example(run=[Held(20, by_severity=True, severity=2), Held(16)])
    @example(run=[Held(20, stage=Decimal("1.50"), on_stage=True)])
    @example(run=[Held(20, suppressed=True)])
    def test_a_number_on_her_sheet_and_the_lines_that_explain_it(self, run: list[Held]) -> None:
        forget_rolled_back_rows()
        target, other = ModifierTargetFactory(), ModifierTargetFactory()
        sheet, bystander = CharacterSheetFactory(), CharacterSheetFactory()
        lines: dict[str, int] = {}
        for held in run:
            instance, owner = _hold(sheet.character, held)
            for row_owner, value in _rows(owner, held.value):
                ConditionModifierEffectFactory(
                    **row_owner,
                    modifier_target=target,
                    value=value,
                    scales_with_severity=held.by_severity,
                )
            if not held.suppressed:
                lines[instance.condition.name] = held.counts()

        total = sum(lines.values())
        self.assertEqual(get_condition_modifier_total(sheet, target), total)
        self.assertEqual(dict(get_condition_modifier_breakdown(sheet, target)), lines)
        by_sheet = condition_modifier_totals_by_sheet([sheet.pk, bystander.pk], target)
        self.assertEqual(by_sheet.get(sheet.pk, 0), total)
        self.assertNotIn(bystander.pk, by_sheet)
        self.assertEqual(get_condition_modifier_total(sheet, other), 0)

    @FEWER
    @given(run=holdings, every_kind=st.booleans())
    @example(run=[Held(50), Held(-20)], every_kind=False)
    @example(run=[Held(26)], every_kind=True)
    @example(run=[Held(10, by_severity=True, severity=4)], every_kind=False)
    @example(run=[Held(-30, stage=Decimal("2.00"), on_stage=True)], every_kind=False)
    def test_a_resistance_and_a_vulnerability(self, run: list[Held], every_kind: bool) -> None:
        forget_rolled_back_rows()
        fire, cold = DamageTypeFactory(), DamageTypeFactory()
        sheet = CharacterSheetFactory()
        for held in run:
            _instance, owner = _hold(sheet.character, held)
            for row_owner, value in _rows(owner, held.value):
                ConditionResistanceModifierFactory(
                    **row_owner,
                    damage_type=None if every_kind else fire,
                    modifier_value=value,
                    scales_with_severity=held.by_severity,
                )

        total = sum(held.counts(stage_scales=False) for held in run)
        for damage_type, expected in ((fire, total), (cold, total if every_kind else 0)):
            read = get_resistance_modifier(sheet, damage_type).total_modifier
            self.assertEqual(read, expected)
            # The number a blow is reduced by, read off the character's cached rows.
            self.assertEqual(sheet.character.conditions.resistance_modifier(damage_type), expected)

    @FEWER
    @given(run=holdings)
    @example(run=[Held(20), Held(-6)])
    @example(run=[Held(-200), Held(-6)])
    @example(run=[Held(20, stage=Decimal("1.50"), on_stage=True)])
    @example(run=[Held(4, by_severity=True, severity=6, stage=Decimal("2.00"))])
    def test_a_capability_adds_tenths_of_a_level_and_stops_at_nothing(
        self, run: list[Held]
    ) -> None:
        total = sum(held.counts() for held in run)
        # The ladder is authored to level 10; a bonus past its top row is an error by design.
        assume(total <= 10 * len(DOUBLING_LADDER))
        forget_rolled_back_rows()
        movement = CapabilityTypeFactory(innate_level_tenths=0)
        speech = CapabilityTypeFactory(innate_level_tenths=0)
        sheet = CharacterSheetFactory()
        for held in run:
            _instance, owner = _hold(sheet.character, held)
            for row_owner, value in _rows(owner, held.value):
                ConditionCapabilityEffectFactory(
                    **row_owner,
                    capability=movement,
                    level_tenths=value,
                    scales_with_severity=held.by_severity,
                )

        status = get_capability_status(sheet, movement)
        self.assertEqual(status.level_tenths, max(0, total))
        self.assertEqual(sum(tenths for _row, tenths in status.condition_contributions), total)
        self.assertEqual(get_capability_status(sheet, speech).level_tenths, 0)
        # What an obstacle asks and what her own powers read are one number.
        everything = get_all_capability_values(sheet)
        self.assertEqual(everything.get(movement.pk, 0), _points(max(0, total)))
        self.assertNotIn(speech.pk, everything)

    @FEWER
    @given(
        run=st.lists(st.tuples(st.integers(-9, 9), st.integers(0, 60), st.booleans()), max_size=4)
    )
    @example(run=[(5, 0, False), (-3, 10, False)])
    def test_turn_order_and_the_pull_on_an_enemy(self, run: list[tuple[int, int, bool]]) -> None:
        forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        for turn_order, aggro, suppressed in run:
            ConditionInstanceFactory(
                target=sheet.character,
                condition=ConditionTemplateFactory(
                    turn_order_modifier=turn_order, draws_aggro=aggro > 0, aggro_priority=aggro
                ),
                is_suppressed=suppressed,
            )

        active = [(turn_order, aggro) for turn_order, aggro, suppressed in run if not suppressed]
        self.assertEqual(get_turn_order_modifier(sheet), sum(order for order, _aggro in active))
        self.assertEqual(get_aggro_priority(sheet), sum(aggro for _order, aggro in active))


class WhatARoundDoes(HypothesisTestCase):
    @FEWER
    @given(
        run=holdings,
        by_stacks=st.booleans(),
        at_start=st.booleans(),
        long_term=st.booleans(),
    )
    @example(
        run=[Held(4, by_severity=True, severity=2)], by_stacks=True, at_start=True, long_term=False
    )
    # #1117: a staged poison takes its stage's multiplier once, whichever box is ticked.
    @example(
        run=[
            Held(4, by_severity=True, stage=Decimal("2.00")),
            Held(4, stage=Decimal("2.00")),
        ],
        by_stacks=False,
        at_start=False,
        long_term=False,
    )
    def test_harm_over_time_lands_at_its_own_moment_by_its_own_boxes(
        self, run: list[Held], by_stacks: bool, at_start: bool, long_term: bool
    ) -> None:
        forget_rolled_back_rows()
        poison = DamageTypeFactory()
        sheet = CharacterSheetFactory()
        for held in run:
            _instance, owner = _hold(sheet.character, held)
            ConditionDamageOverTimeFactory(
                **owner,
                damage_type=poison,
                base_damage=abs(held.value),
                scales_with_severity=held.by_severity,
                scales_with_stacks=by_stacks,
                is_long_term=long_term,
                tick_timing=(
                    DamageTickTiming.START_OF_ROUND if at_start else DamageTickTiming.END_OF_ROUND
                ),
            )

        begun = process_round_start(sheet.character).damage_dealt
        ended = process_round_end(sheet.character).damage_dealt

        # Nobody heals by it: a row's harm is its size.
        harm = sum(abs(held.counts(stacks_scale=by_stacks)) for held in run)
        lands = 0 if long_term else harm
        self.assertEqual(sum(amount for _type, amount in begun), lands if at_start else 0)
        self.assertEqual(sum(amount for _type, amount in ended), 0 if at_start else lands)
        self.assertTrue(all(kind == poison for kind, _amount in begun + ended))

    @FEWER
    @given(
        rounds=st.integers(1, 4),
        first=st.integers(1, 4),
        second=st.integers(1, 4),
        passed=st.integers(1, 5),
    )
    @example(rounds=1, first=1, second=2, passed=1)
    @example(rounds=4, first=1, second=2, passed=1)
    def test_rounds_count_down_and_a_timed_stage_gives_way_to_the_next(
        self, rounds: int, first: int, second: int, passed: int
    ) -> None:
        """ "Slow poison": each stage lasts its own rounds and the last one stays."""
        forget_rolled_back_rows()
        character = CharacterSheetFactory().character
        poison = ConditionTemplateFactory(default_duration_type=DurationType.ROUNDS)
        stages = [
            ConditionStageFactory(condition=poison, stage_order=order, rounds_to_next=lasts)
            for order, lasts in enumerate((first, second, None), start=1)
        ]
        begun = apply_condition(character, poison, duration_rounds=rounds).instance
        self.assertEqual((begun.current_stage, begun.stage_rounds_remaining), (stages[0], first))

        for _round in range(passed):
            result = process_round_end(character)

        held = get_active_conditions(character).first()
        if passed >= rounds:
            self.assertIsNone(held)
            self.assertEqual(len(result.expired_conditions), 1 if passed == rounds else 0)
            return
        self.assertEqual(held.rounds_remaining, rounds - passed)
        reached = (passed >= first) + (passed >= first + second)
        self.assertEqual(held.current_stage, stages[reached])


class WhatABlowSetsOff(HypothesisTestCase):
    @FEWER
    @given(
        run=st.lists(
            st.tuples(st.sampled_from((-30, 0, 50, 100)), st.booleans(), st.booleans()), max_size=4
        )
    )
    @example(run=[(-30, False, True), (100, False, True)])
    @example(run=[(50, True, True), (0, False, True), (0, True, True), (50, True, False)])
    def test_percents_add_and_what_it_breaks_is_gone(
        self, run: list[tuple[int, bool, bool]]
    ) -> None:
        """Each condition's row: its percent, whether the blow ends it, whether it is this kind."""
        forget_rolled_back_rows()
        force, other = DamageTypeFactory(), DamageTypeFactory()
        target = CharacterSheetFactory().character
        templates: list[ConditionTemplate] = []
        for percent, ends_it, this_kind in run:
            template = ConditionTemplateFactory()
            ConditionDamageInteractionFactory(
                condition=template,
                damage_type=force if this_kind else other,
                damage_modifier_percent=percent,
                removes_condition=ends_it,
            )
            ConditionInstanceFactory(target=target, condition=template)
            templates.append(template)

        result = process_damage_interactions(target, force)

        fired = [(percent, ends_it) for percent, ends_it, this_kind in run if this_kind]
        self.assertEqual(result.damage_modifier_percent, sum(percent for percent, _ in fired))
        broken = {
            template
            for template, (_percent, ends_it, this_kind) in zip(templates, run, strict=True)
            if ends_it and this_kind
        }
        self.assertEqual({row.condition for row in result.removed_conditions}, broken)
        self.assertEqual(
            {row.condition for row in get_active_conditions(target)}, set(templates) - broken
        )
        # A row that changes nothing is silent: it is not among the ones to tell.
        self.assertEqual(
            len(result.fired_interactions),
            sum(1 for percent, ends_it in fired if percent or ends_it),
        )


#: The level an opponent's tier stands for (``combat.constants.OPPONENT_TIER_LEVEL``, #2643).
TIER_LEVELS = {
    OpponentTier.SWARM: 1,
    OpponentTier.MOOK: 2,
    OpponentTier.ELITE: 4,
    OpponentTier.BOSS: 6,
}
MOST_PERCENT = 50


class WhatATeamPercentCosts(HypothesisTestCase):
    """ "clamp(round(effective_power * 10 / 10 / max(1, target_level)), 1, 50)" (#2643)."""

    @FEWER
    @given(
        power=st.integers(0, 400),
        level=st.integers(0, 20),
        tier=st.sampled_from(sorted(TIER_LEVELS)),
    )
    @example(power=40, level=2, tier=OpponentTier.ELITE)
    @example(power=40, level=10, tier=OpponentTier.BOSS)
    @example(power=1000, level=1, tier=OpponentTier.MOOK)
    @example(power=1, level=20, tier=OpponentTier.MOOK)
    def test_the_same_power_buys_less_on_a_higher_level(
        self, power: int, level: int, tier: str
    ) -> None:
        forget_rolled_back_rows()

        def price(at_level: int) -> int:
            exact = Decimal(power) / max(1, at_level)
            return min(MOST_PERCENT, max(1, int(exact.quantize(Decimal(1), ROUND_HALF_EVEN))))

        sheet = CharacterSheetFactory()
        if level:
            CharacterClassLevelFactory(character=sheet, level=level)
            sheet.invalidate_class_level_cache()
        opponent = CombatOpponentFactory(tier=tier)
        nobody = ObjectDBFactory(db_key="Unlinked")
        for target, at_level in (
            (sheet.character, level),
            (opponent.objectdb, TIER_LEVELS[tier]),
            (nobody, 1),
        ):
            read = priced_percent_severity(effective_power=power, target=target)
            self.assertEqual(read, price(at_level))
