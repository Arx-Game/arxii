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
from itertools import product

from evennia.objects.models import ObjectDB
from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.models import CheckType
from world.checks.modifier_models import ModifierTaper
from world.checks.test_helpers import (
    DOUBLING_LADDER,
    force_check_outcome,
    seed_doubling_ladder,
    set_size_worths,
)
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
from world.conditions.models import (
    BreathHoldDurationAward,
    CapabilityType,
    ConditionInstance,
    ConditionTemplate,
    DamageType,
)
from world.conditions.services import (
    apply_condition,
    condition_contributions,
    condition_modifier_totals_by_sheet,
    get_active_conditions,
    get_aggro_priority,
    get_all_capability_values,
    get_breath_hold_config,
    get_capability_status,
    get_capability_value,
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
from world.mechanics.models import ModifierTarget
from world.traits.factories import CheckOutcomeFactory
from world.vitals.services import tick_round_for_targets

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
            condition=template, stage_order=2, name="Numbness", severity_multiplier=held.stage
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
    """The rows to write: the live one, and for a stage's own row one on the stage before it
    and one on the stage after, which must never count."""
    rows = [(owner, value)]
    if "stage" in owner:
        for order in (1, 3):
            other = ConditionStageFactory(condition=owner["stage"].condition, stage_order=order)
            rows.append(({"condition": None, "stage": other}, 900))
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


class WhatTheyAddToACheck(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        # A rank costs 10 points at every level, so a tenth of a rank reads as one point.
        set_size_worths()
        # A ratio of 1 counts every condition in full, so a pile reads as a plain sum.
        for taper in ModifierTaper.objects.all():
            taper.ratio = Decimal(1)
            taper.save()

    def _check(self) -> CheckType:
        forget_rolled_back_rows()
        return CheckTypeFactory(category=CheckCategoryFactory())

    def _burden(
        self, target: ObjectDB, check: CheckType, run: list[Held], *, whole_category: bool = False
    ) -> dict[str, int]:
        """Put each condition on ``target`` with one row for ``check``: what each line tells."""
        reach = {"check_type": check}
        if whole_category:
            reach = {"check_type": None, "check_category": check.category}
        lines: dict[str, int] = {}
        for held in run:
            instance, owner = _hold(target, held)
            for row_owner, value in _rows(owner, held.value):
                ConditionCheckModifierFactory(
                    **row_owner,
                    **reach,
                    modifier_value=value,
                    scales_with_severity=held.by_severity,
                )
            if not held.suppressed:
                name = instance.condition.name
                lines[name if held.stage is None else f"{name} (Numbness)"] = held.counts()
        return lines

    @FEWER
    @given(run=holdings)
    @example(run=[Held(-20)])
    @example(run=[Held(-20), Held(15)])
    @example(run=[Held(-5, by_severity=True, severity=3)])
    # #782: the stage's multiplier counts once, through the severity it already scales.
    @example(run=[Held(-6, by_severity=True, severity=4, stage=Decimal("2.00"))])
    @example(run=[Held(-6, stacks=3), Held(-6, stacks=3, behavior="duration")])
    def test_a_check_on_her_sheet(self, run: list[Held]) -> None:
        check, sheet = self._check(), CharacterSheetFactory()
        lines = self._burden(sheet.character, check, run)

        read = get_check_modifier(sheet, check)

        self.assertEqual(read.total_modifier, sum(lines.values()))
        self.assertEqual(len(read.breakdown), len(lines))

    @FEWER
    @given(run=holdings)
    @example(run=[])
    @example(run=[Held(-15)])
    @example(run=[Held(-5, by_severity=True, severity=3)])
    @example(run=[Held(-5, stage=Decimal("2.00"))])
    @example(run=[Held(-15), Held(-8)])
    def test_a_check_against_a_body_with_a_sheet_or_without_one(self, run: list[Held]) -> None:
        """#3384: a penalty stays a penalty, "no sign flip"."""
        check, sheet = self._check(), CharacterSheetFactory()
        body = ObjectDBFactory(db_key="an opponent with no sheet")
        for target in (body, sheet.character):
            self._burden(target, check, run)
            expected = sum(held.counts() for held in run)
            self.assertEqual(opponent_condition_opposition(target, check, level=1), expected)

    def test_a_row_reaches_the_check_it_names_or_every_check_of_its_category(self) -> None:
        """#2697: -15 to a whole category and 10 to one check of it."""
        named = self._check()
        sibling = CheckTypeFactory(category=named.category)
        elsewhere = CheckTypeFactory(category=CheckCategoryFactory())
        for by_name, by_category, on_named, on_sibling in (
            ([Held(10)], [], 10, 0),
            ([], [Held(-15)], -15, -15),
            ([], [Held(-8)], -8, -8),
            ([Held(10)], [Held(-15)], -5, -15),
        ):
            sheet = CharacterSheetFactory()
            body = ObjectDBFactory(db_key="an opponent with no sheet")
            for target in (sheet.character, body):
                self._burden(target, named, by_name)
                self._burden(target, named, by_category, whole_category=True)
            for check, expected in ((named, on_named), (sibling, on_sibling), (elsewhere, 0)):
                with self.subTest(expected=expected, by_name=by_name, by_category=by_category):
                    self.assertEqual(get_check_modifier(sheet, check).total_modifier, expected)
                    self.assertEqual(opponent_condition_opposition(body, check, level=1), expected)

    @FEWER
    @given(run=holdings)
    @example(run=[])
    @example(run=[Held(-20)])
    @example(run=[Held(-20), Held(15)])
    @example(run=[Held(-10, stage=Decimal("1.00"))])
    def test_each_condition_is_one_line_named_for_it_and_its_stage(self, run: list[Held]) -> None:
        check, sheet = self._check(), CharacterSheetFactory()
        lines = self._burden(sheet.character, check, run)

        told = condition_contributions(sheet, check)

        self.assertEqual(
            sorted((row.source_label, row.value) for row in told), sorted(lines.items())
        )
        self.assertEqual(
            [row.source_kind for row in told], [ModifierSourceKind.CONDITION] * len(lines)
        )


class WhatTheyAddToANumber(HypothesisTestCase):
    """The rows that change one number on a sheet (a modifier target)."""

    def _burden(
        self, sheet: CharacterSheet, target: ModifierTarget, run: list[Held]
    ) -> list[tuple[str, int]]:
        """Give ``sheet`` each condition: the lines that explain the number."""
        lines = []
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
                lines.append((instance.condition.name, held.counts()))
        return lines

    @FEWER
    @given(run=holdings)
    @example(run=[])
    @example(run=[Held(35), Held(50)])
    @example(run=[Held(10, by_severity=True, severity=3)])
    @example(run=[Held(10, severity=3)])
    @example(run=[Held(20, suppressed=True)])
    def test_the_number_is_everything_she_holds_together(self, run: list[Held]) -> None:
        forget_rolled_back_rows()
        target, sheet = ModifierTargetFactory(), CharacterSheetFactory()
        lines = self._burden(sheet, target, run)

        total = sum(value for _name, value in lines)
        self.assertEqual(get_condition_modifier_total(sheet, target), total)
        self.assertEqual(get_condition_modifier_total(sheet, ModifierTargetFactory()), 0)

    @FEWER
    @given(run=holdings)
    @example(run=[])
    @example(run=[Held(35), Held(50)])
    @example(run=[Held(40, stage=Decimal("1.50"))])
    @example(run=[Held(25, stage=Decimal("2.00"))])
    @example(
        run=[
            Held(20, by_severity=True, severity=3),
            Held(10, stage=Decimal("2.50"), on_stage=True),
        ]
    )
    def test_each_condition_is_one_line_and_the_lines_make_the_number(
        self, run: list[Held]
    ) -> None:
        forget_rolled_back_rows()
        target, sheet = ModifierTargetFactory(), CharacterSheetFactory()
        lines = self._burden(sheet, target, run)

        told = get_condition_modifier_breakdown(sheet, target)

        self.assertEqual(sorted(told), sorted(lines))
        self.assertEqual(
            sum(value for _name, value in told), get_condition_modifier_total(sheet, target)
        )

    @FEWER
    @given(run=holdings)
    @example(run=[Held(20, by_severity=True, severity=2)])
    @example(run=[Held(20, by_severity=True), Held(15)])
    # The row of a stage she is not at never counts (``_rows`` writes one of 900).
    @example(run=[Held(70, stage=Decimal("1.00"), on_stage=True)])
    def test_many_sheets_read_at_once_agree_with_one(self, run: list[Held]) -> None:
        forget_rolled_back_rows()
        target = ModifierTargetFactory()
        sheet, bystander = CharacterSheetFactory(), CharacterSheetFactory()
        lines = self._burden(sheet, target, run)
        ids = [sheet.pk, bystander.pk]

        by_sheet = condition_modifier_totals_by_sheet(ids, target)

        total = sum(value for _name, value in lines)
        self.assertEqual(by_sheet, {sheet.pk: total} if lines else {})
        self.assertEqual(get_condition_modifier_total(sheet, target), total)
        self.assertEqual(condition_modifier_totals_by_sheet(ids, ModifierTargetFactory()), {})


class WhatABlowMeets(HypothesisTestCase):
    """Resistance rows: a stage's own multiplier never scales them."""

    def _burden(
        self, sheet: CharacterSheet, run: list[Held], damage_type: DamageType | None
    ) -> int:
        """Give ``sheet`` each condition with a row against this kind, or against every kind."""
        for held in run:
            _instance, owner = _hold(sheet.character, held)
            for row_owner, value in _rows(owner, held.value):
                ConditionResistanceModifierFactory(
                    **row_owner,
                    damage_type=damage_type,
                    modifier_value=value,
                    scales_with_severity=held.by_severity,
                )
        return sum(held.counts(stage_scales=False) for held in run)

    @FEWER
    @given(run=holdings, every_kind=st.booleans())
    @example(run=[Held(50)], every_kind=False)
    @example(run=[Held(-50)], every_kind=False)
    @example(run=[Held(25)], every_kind=True)
    @example(run=[Held(10, by_severity=True, severity=3)], every_kind=False)
    def test_a_resistance_and_a_vulnerability(self, run: list[Held], every_kind: bool) -> None:
        forget_rolled_back_rows()
        fire, cold, sheet = DamageTypeFactory(), DamageTypeFactory(), CharacterSheetFactory()
        total = self._burden(sheet, run, None if every_kind else fire)

        self.assertEqual(get_resistance_modifier(sheet, fire).total_modifier, total)
        self.assertEqual(
            get_resistance_modifier(sheet, cold).total_modifier, total if every_kind else 0
        )

    @FEWER
    @given(run=holdings, every_kind=st.booleans())
    @example(run=[], every_kind=False)
    @example(run=[Held(10)], every_kind=False)
    @example(run=[Held(5)], every_kind=True)
    @example(run=[Held(-15)], every_kind=False)
    @example(run=[Held(10), Held(5)], every_kind=False)
    @example(run=[Held(10, suppressed=True)], every_kind=False)
    @example(run=[Held(8, stage=Decimal("1.00"), on_stage=True)], every_kind=False)
    @example(run=[Held(-30, stage=Decimal("2.00"), on_stage=True)], every_kind=False)
    def test_the_blow_itself_reads_the_same_number_off_her(
        self, run: list[Held], every_kind: bool
    ) -> None:
        """The number a blow is reduced by, read off the character's cached rows."""
        forget_rolled_back_rows()
        fire, cold, sheet = DamageTypeFactory(), DamageTypeFactory(), CharacterSheetFactory()
        total = self._burden(sheet, run, None if every_kind else fire)

        self.assertEqual(sheet.character.conditions.resistance_modifier(fire), total)
        self.assertEqual(
            sheet.character.conditions.resistance_modifier(cold), total if every_kind else 0
        )

    def test_a_blow_of_no_kind_meets_no_resistance(self) -> None:
        bare, warded = CharacterSheetFactory(), CharacterSheetFactory()
        self._burden(warded, [Held(10)], DamageTypeFactory())
        for sheet in (bare, warded):
            self.assertEqual(sheet.character.conditions.resistance_modifier(None), 0)


class WhatTheyAddToACapability(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        seed_doubling_ladder()

    def _capability(self) -> CapabilityType:
        return CapabilityTypeFactory(innate_level_tenths=0)

    def _burden(
        self, sheet: CharacterSheet, run: list[Held], capability: CapabilityType
    ) -> dict[str, int]:
        """Give ``sheet`` each condition: the tenths of a level each one adds."""
        tenths: dict[str, int] = {}
        for held in run:
            instance, owner = _hold(sheet.character, held)
            for row_owner, value in _rows(owner, held.value):
                ConditionCapabilityEffectFactory(
                    **row_owner,
                    capability=capability,
                    level_tenths=value,
                    scales_with_severity=held.by_severity,
                )
            if not held.suppressed:
                tenths[instance.condition.name] = held.counts()
        return tenths

    def assert_tenths(
        self, sheet: CharacterSheet, capability: CapabilityType, tenths: dict[str, int]
    ) -> None:
        status = get_capability_status(sheet, capability)
        read = [(row.condition.name, added) for row, added in status.condition_contributions]
        self.assertEqual(sorted(read), sorted(tenths.items()))
        self.assertEqual(status.level_tenths, max(0, sum(tenths.values())))

    @FEWER
    @given(run=holdings)
    @example(run=[])
    @example(run=[Held(-200)])
    @example(run=[Held(-5)])
    @example(run=[Held(20)])
    @example(run=[Held(20), Held(-5)])
    @example(run=[Held(-200), Held(-5)])
    def test_conditions_add_tenths_of_a_level_and_stop_at_nothing(self, run: list[Held]) -> None:
        forget_rolled_back_rows()
        movement, speech, sheet = self._capability(), self._capability(), CharacterSheetFactory()
        tenths = self._burden(sheet, run, movement)

        self.assert_tenths(sheet, movement, tenths)
        self.assert_tenths(sheet, speech, {})

    def test_severity_and_the_stage_scale_a_row_as_it_is_written(self) -> None:
        """Worked by hand: tenths written, what scales them, tenths added (#2708)."""
        for held, added in (
            (Held(5, severity=3), 5),
            (Held(5, severity=3, by_severity=True), 15),
            # The severity already carries the stage's multiplier: 60, never 120.
            (Held(10, severity=3, by_severity=True, stage=Decimal("2.00")), 60),
            (Held(-25, stage=Decimal("1.00"), on_stage=True), -25),
            (Held(-50, stage=Decimal("1.50"), on_stage=True), -75),
            (Held(-200, stage=Decimal("2.00"), on_stage=True), -400),
        ):
            with self.subTest(held=held):
                capability, sheet = self._capability(), CharacterSheetFactory()
                (name,) = self._burden(sheet, [held], capability)
                self.assert_tenths(sheet, capability, {name: added})

    @FEWER
    @given(run=holdings)
    @example(run=[])
    @example(run=[Held(20)])
    @example(run=[Held(5, by_severity=True, severity=4)])
    def test_one_capability_reads_as_points_on_the_check_ladder(self, run: list[Held]) -> None:
        """What an obstacle asks and what her own powers read are one number."""
        points = _points(self._tenths_on_the_ladder(run))
        forget_rolled_back_rows()
        capability, sheet = self._capability(), CharacterSheetFactory()
        self._burden(sheet, run, capability)

        self.assertEqual(get_capability_value(sheet, capability), points)
        self.assertEqual(get_all_capability_values(sheet).get(capability.pk, 0), points)

    @FEWER
    @given(moving=holdings, flying=holdings)
    @example(moving=[], flying=[])
    @example(moving=[], flying=[Held(20)])
    @example(moving=[Held(10)], flying=[Held(20)])
    @example(moving=[Held(10), Held(-3)], flying=[])
    @example(moving=[Held(-3)], flying=[])
    def test_every_capability_her_conditions_touch(
        self, moving: list[Held], flying: list[Held]
    ) -> None:
        """One nothing touches is not listed; one pushed under nothing is listed at 0."""
        runs = (moving, flying)
        points = [_points(self._tenths_on_the_ladder(run)) for run in runs]
        forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        expected: dict[int, int] = {}
        for run, value in zip(runs, points, strict=True):
            capability = self._capability()
            if self._burden(sheet, run, capability):
                expected[capability.pk] = value

        self.assertEqual(get_all_capability_values(sheet), expected)

    @staticmethod
    def _tenths_on_the_ladder(run: list[Held]) -> int:
        """Their total; the ladder ends at level 10 and a bonus past it is an error by design."""
        total = max(0, sum(held.counts() for held in run))
        assume(total <= 10 * len(DOUBLING_LADDER))
        return total


class WhoActsAndWhoIsActedOn(HypothesisTestCase):
    @FEWER
    @given(
        run=st.lists(
            st.tuples(st.integers(-9, 9), st.integers(0, 60), st.booleans(), st.booleans()),
            max_size=4,
        )
    )
    @example(run=[(5, 0, False, False), (-3, 10, True, False)])
    # A priority on a condition that draws nobody is not read.
    @example(run=[(0, 10, False, False)])
    def test_turn_order_and_the_pull_on_an_enemy(
        self, run: list[tuple[int, int, bool, bool]]
    ) -> None:
        """Each condition: turn order, aggro priority, whether it draws aggro, suppressed."""
        forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        for turn_order, aggro, draws, suppressed in run:
            ConditionInstanceFactory(
                target=sheet.character,
                condition=ConditionTemplateFactory(
                    turn_order_modifier=turn_order, draws_aggro=draws, aggro_priority=aggro
                ),
                is_suppressed=suppressed,
            )

        active = [row[:3] for row in run if not row[3]]
        self.assertEqual(get_turn_order_modifier(sheet), sum(order for order, _, _ in active))
        self.assertEqual(
            get_aggro_priority(sheet), sum(aggro for _, aggro, draws in active if draws)
        )


class WhatARoundDoes(HypothesisTestCase):
    @FEWER
    @given(run=holdings, by_stacks=st.booleans(), at_start=st.booleans())
    @example(run=[Held(5, by_severity=True, severity=2)], by_stacks=True, at_start=True)
    @example(run=[Held(5)], by_stacks=False, at_start=False)
    # #1117: a staged poison takes its stage's multiplier once, whichever box is ticked.
    @example(run=[Held(4, by_severity=True, stage=Decimal("1.00"))], by_stacks=True, at_start=False)
    @example(run=[Held(4, by_severity=True, stage=Decimal("2.00"))], by_stacks=True, at_start=False)
    @example(run=[Held(4, stage=Decimal("2.00"))], by_stacks=False, at_start=False)
    def test_harm_over_time_lands_at_its_own_moment_by_its_own_boxes(
        self, run: list[Held], by_stacks: bool, at_start: bool
    ) -> None:
        """Beside each row stands a long-term one of 99, which waits for the daily tick."""
        forget_rolled_back_rows()
        poison, slow_poison = DamageTypeFactory(), DamageTypeFactory()
        sheet = CharacterSheetFactory()
        timing = DamageTickTiming.START_OF_ROUND if at_start else DamageTickTiming.END_OF_ROUND
        for held in run:
            _instance, owner = _hold(sheet.character, held)
            ConditionDamageOverTimeFactory(
                **owner,
                damage_type=poison,
                base_damage=abs(held.value),
                scales_with_severity=held.by_severity,
                scales_with_stacks=by_stacks,
                tick_timing=timing,
            )
            ConditionDamageOverTimeFactory(
                **owner,
                damage_type=slow_poison,
                base_damage=99,
                is_long_term=True,
                tick_timing=timing,
            )

        begun = process_round_start(sheet.character).damage_dealt
        ended = process_round_end(sheet.character).damage_dealt

        # Nobody heals by it: a row's harm is its size.
        harm = sorted(
            abs(held.counts(stacks_scale=by_stacks)) for held in run if not held.suppressed
        )
        self.assertEqual(sorted(amount for _type, amount in begun), harm if at_start else [])
        self.assertEqual(sorted(amount for _type, amount in ended), [] if at_start else harm)
        self.assertTrue(all(kind == poison for kind, _amount in begun + ended))

    @FEWER
    @given(own=st.integers(1, 9), breath=st.integers(1, 9))
    @example(own=4, breath=5)
    def test_an_ordinary_condition_keeps_its_own_rounds(self, own: int, breath: int) -> None:
        """Only a held breath rolls the breath check for its rounds (#4741)."""
        forget_rolled_back_rows()
        outcome = CheckOutcomeFactory(name="Held long", success_level=1)
        BreathHoldDurationAward.objects.create(outcome_tier=outcome, rounds=breath)
        config = get_breath_hold_config()
        config.check_type = CheckTypeFactory()
        config.save()
        ordinary = ConditionTemplateFactory(
            default_duration_type=DurationType.ROUNDS, default_duration_value=own
        )

        with force_check_outcome(outcome) as roll:
            begun = apply_condition(CharacterSheetFactory().character, ordinary).instance

        self.assertEqual(roll.calls, [])
        self.assertEqual(begun.rounds_remaining, own)

    @FEWER
    @given(rounds=st.integers(1, 4), passed=st.integers(1, 4))
    @example(rounds=3, passed=1)
    @example(rounds=1, passed=1)
    def test_rounds_count_down_and_it_ends_when_they_run_out(
        self, rounds: int, passed: int
    ) -> None:
        forget_rolled_back_rows()
        character = CharacterSheetFactory().character
        held = ConditionInstanceFactory(
            target=character,
            condition=ConditionTemplateFactory(default_duration_type=DurationType.ROUNDS),
            rounds_remaining=rounds,
        )

        for gone in range(1, min(rounds, passed) + 1):
            expired = process_round_end(character).expired_conditions

            left = get_active_conditions(character).values_list("rounds_remaining", flat=True)
            self.assertEqual(list(left), [rounds - gone] if gone < rounds else [])
            self.assertEqual(expired, [held] if gone == rounds else [])

    def test_a_round_ends_once_for_everyone_in_it(self) -> None:
        """The one call a fight and a scene round both make."""
        everyone = [CharacterSheetFactory().character for _ in range(2)]
        lasting = ConditionTemplateFactory(default_duration_type=DurationType.ROUNDS)
        for character in everyone:
            ConditionInstanceFactory(target=character, condition=lasting, rounds_remaining=3)

        tick_round_for_targets(everyone, timing="end")

        left = ConditionInstance.objects.filter(condition=lasting)
        self.assertEqual(list(left.values_list("rounds_remaining", flat=True)), [2, 2])

    @FEWER
    @given(first=st.integers(1, 4), second=st.integers(1, 4), passed=st.integers(0, 9))
    @example(first=2, second=2, passed=0)
    @example(first=1, second=2, passed=1)
    def test_a_timed_stage_gives_way_to_the_next(
        self, first: int, second: int, passed: int
    ) -> None:
        """ "Slow poison": each stage lasts its own rounds and the last one stays."""
        forget_rolled_back_rows()
        character = CharacterSheetFactory().character
        poison = ConditionTemplateFactory(default_duration_type=DurationType.ROUNDS)
        stages = [
            ConditionStageFactory(condition=poison, stage_order=order, rounds_to_next=lasts)
            for order, lasts in enumerate((first, second, None), start=1)
        ]
        begun = apply_condition(character, poison, duration_rounds=10).instance
        self.assertEqual((begun.current_stage, begun.stage_rounds_remaining), (stages[0], first))

        for gone in range(1, passed + 1):
            progressed = process_round_end(character).progressed_conditions

            held = get_active_conditions(character).get()
            reached = (gone >= first) + (gone >= first + second)
            self.assertEqual(held.current_stage, stages[reached])
            self.assertEqual(progressed, [held] if gone in {first, first + second} else [])


class WhatABlowSetsOff(HypothesisTestCase):
    def _reacting(self, target: ObjectDB, **row: object) -> ConditionTemplate:
        """A condition ``target`` holds, with one row for what a blow does to it."""
        template = ConditionTemplateFactory()
        ConditionDamageInteractionFactory(condition=template, **row)
        ConditionInstanceFactory(target=target, condition=template)
        return template

    @FEWER
    @given(
        run=st.lists(st.tuples(st.sampled_from((-30, 0, 50, 100)), st.booleans()), max_size=4),
    )
    @example(run=[(50, True)])
    @example(run=[(-30, True)])
    @example(run=[(-30, True), (100, True)])
    @example(run=[(50, True), (100, False)])
    def test_the_percents_of_its_own_kind_add(self, run: list[tuple[int, bool]]) -> None:
        """Each condition's row: its percent, and whether it is for this kind of blow."""
        forget_rolled_back_rows()
        force, other = DamageTypeFactory(), DamageTypeFactory()
        target = CharacterSheetFactory().character
        for percent, this_kind in run:
            self._reacting(
                target,
                damage_type=force if this_kind else other,
                damage_modifier_percent=percent,
                removes_condition=False,
            )

        result = process_damage_interactions(target, force)

        self.assertEqual(
            result.damage_modifier_percent, sum(percent for percent, this_kind in run if this_kind)
        )

    @FEWER
    @given(run=st.lists(st.tuples(st.booleans(), st.booleans()), max_size=4))
    @example(run=[(True, True)])
    @example(run=[(True, True), (True, False), (False, True)])
    def test_what_a_blow_breaks_is_gone(self, run: list[tuple[bool, bool]]) -> None:
        """Each condition's row: whether the blow ends it, and whether it is this kind's."""
        forget_rolled_back_rows()
        force, other = DamageTypeFactory(), DamageTypeFactory()
        target = CharacterSheetFactory().character
        broken, kept = set(), set()
        for ends_it, this_kind in run:
            template = self._reacting(
                target,
                damage_type=force if this_kind else other,
                damage_modifier_percent=50,
                removes_condition=ends_it,
            )
            (broken if ends_it and this_kind else kept).add(template)

        result = process_damage_interactions(target, force)

        self.assertEqual({row.condition for row in result.removed_conditions}, broken)
        self.assertEqual({row.condition for row in get_active_conditions(target)}, kept)

    def test_only_a_row_that_did_something_is_told(self) -> None:
        for percent, ends_it, lays_more in product((0, 50), (False, True), (False, True)):
            force, target = DamageTypeFactory(), CharacterSheetFactory().character
            template = self._reacting(
                target,
                damage_type=force,
                damage_modifier_percent=percent,
                removes_condition=ends_it,
                applies_condition=ConditionTemplateFactory() if lays_more else None,
            )
            with self.subTest(percent=percent, ends_it=ends_it, lays_more=lays_more):
                result = process_damage_interactions(target, force)

                told = [
                    (row.condition, row.damage_modifier_percent)
                    for row in result.fired_interactions
                ]
                silent = percent == 0 and not ends_it and not lays_more
                self.assertEqual(told, [] if silent else [(template, percent)])


#: The level an opponent's tier stands for (``combat.constants.OPPONENT_TIER_LEVEL``, #2643).
TIER_LEVELS = {
    OpponentTier.SWARM: 1,
    OpponentTier.MOOK: 2,
    OpponentTier.ELITE: 4,
    OpponentTier.BOSS: 6,
    OpponentTier.HERO_KILLER: 8,
}
MOST_PERCENT = 50


def _price(power: int, level: int) -> int:
    exact = Decimal(power) / max(1, level)
    return min(MOST_PERCENT, max(1, int(exact.quantize(Decimal(1), ROUND_HALF_EVEN))))


class WhatATeamPercentCosts(HypothesisTestCase):
    """ "clamp(round(effective_power * 10 / 10 / max(1, target_level)), 1, 50)" (#2643)."""

    @FEWER
    @given(power=st.integers(0, 400), level=st.integers(0, 50))
    @example(power=40, level=2)
    @example(power=40, level=10)
    @example(power=1, level=50)
    @example(power=1000, level=1)
    # Someone with no class yet is priced as level 1.
    @example(power=20, level=0)
    def test_the_same_power_buys_less_on_a_higher_level(self, power: int, level: int) -> None:
        forget_rolled_back_rows()
        sheet = CharacterSheetFactory()
        if level:
            CharacterClassLevelFactory(character=sheet, level=level)
            sheet.invalidate_class_level_cache()

        read = priced_percent_severity(effective_power=power, target=sheet.character)

        self.assertEqual(read, _price(power, level))

    def test_an_opponent_is_priced_by_its_tier_and_a_stranger_as_level_one(self) -> None:
        priced = [(CombatOpponentFactory(tier=t).objectdb, n) for t, n in TIER_LEVELS.items()]
        priced.append((ObjectDBFactory(db_key="Unlinked"), 1))
        for power, (target, level) in product((1, 20, 40, 1000), priced):
            with self.subTest(power=power, level=level):
                read = priced_percent_severity(effective_power=power, target=target)
                self.assertEqual(read, _price(power, level))
