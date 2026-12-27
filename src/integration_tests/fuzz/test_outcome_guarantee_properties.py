"""Fuzz: results a character is guaranteed (#2536, #2641, #4386, #4601), as properties (#5697).

The written rules, from the ADRs and docstrings of the guarantee step:

- A vow's floor perk guarantees a result of at least its authored level; a vow's botch
  immunity binds only against a botch and raises it to the least bad result that is not one.
- Both are absolute: no thread is needed. The highest floor wins.
- From a secondary vow a floor is one tier weaker. Botch immunity is not weakened.
- "A guarantee never produces an outcome the chart lacks" (#4601): with nothing on the chart at
  the floor, the result is the chart's best.
- A vow is announced to the room only when it changed the result.
- A niche (#4386) is a ``botch_immunity`` modifier on the check or its category. It holds when
  the sum of what the character has on it is above zero, needs no vow, and is told to the
  roller alone as a "Cannot botch: <source>" line worth nothing.
"""

from __future__ import annotations

from dataclasses import dataclass
from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckCategoryFactory, CheckTypeFactory
from world.checks.services import collect_check_modifiers, perform_check
from world.checks.test_helpers import force_check_outcome
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionModifierEffectFactory,
    ConditionTemplateFactory,
)
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    VowSituationalPerkFactory,
    VowSituationalPerkSituationFactory,
)
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind, Situation
from world.covenants.perks.context import SituationContext
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
)
from world.mechanics.constants import BOTCH_IMMUNITY_CATEGORY_NAME
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import ModifierTarget
from world.mechanics.services import create_distinction_modifiers
from world.traits.factories import (
    CheckOutcomeFactory,
    CheckRankFactory,
    ResultChartFactory,
    ResultChartOutcomeFactory,
)
from world.traits.models import CheckOutcome, ResultChart

BOTCH = -2
LEAST_BAD = -1
BAND = 10


@dataclass(frozen=True)
class Vow:
    """One guarantee perk: ``floor`` for a tier floor, None for botch immunity."""

    floor: int | None
    secondary: bool = False
    situation_met: bool = True


vows = st.lists(
    st.builds(
        Vow,
        floor=st.one_of(st.none(), st.integers(-1, 2)),
        secondary=st.booleans(),
        situation_met=st.sampled_from([True, True, False]),
    ),
    max_size=3,
)
#: The level a roll lands at, and the levels its chart holds.
rolled_on_a_chart = st.sets(st.integers(-3, 3), min_size=1).flatmap(
    lambda levels: st.tuples(st.sampled_from(sorted(levels)), st.just(levels))
)


def _chart(levels: set[int]) -> dict[int, CheckOutcome]:
    """One even-match chart holding ``levels``, worst first: ten faces each, the best the rest."""
    chart = ResultChartFactory(rank_difference=0)
    outcomes = {}
    for index, level in enumerate(sorted(levels)):
        outcomes[level] = CheckOutcomeFactory(name=f"<level {level}>", success_level=level)
        ResultChartOutcomeFactory(
            chart=chart,
            outcome=outcomes[level],
            min_roll=index * BAND + 1,
            max_roll=100 if index == len(levels) - 1 else (index + 1) * BAND,
        )
    ResultChart.clear_cache()
    return outcomes


@dataclass(frozen=True)
class Landed:
    """What one roll came to: its result, the chart's results by level, and who was named."""

    outcome: CheckOutcome
    chart: dict[int, CheckOutcome]
    vows: list[str]
    announced: list[str]

    def is_level(self, level: int) -> bool:
        """The chart's own row at ``level``, never another row that sits at the same level."""
        return self.outcome == self.chart[level]


class WhatAVowGuarantees(HypothesisTestCase):
    def tearDown(self) -> None:
        ResultChart.clear_cache()
        super().tearDown()

    def _roll(
        self, levels: set[int], rolled: int, held: list[Vow], *, in_a_moment: bool = True
    ) -> Landed:
        """One real roll whose face lands in the ``rolled`` level's band of the chart."""
        outcomes = _chart(levels)
        CheckRankFactory(rank=0, min_points=0)
        sheet = CharacterSheetFactory()
        sheet.character.location = ObjectDBFactory(
            db_key="<a hall>", db_typeclass_path="typeclasses.rooms.Room"
        )
        sheet.character.save()
        perks = [self._vow_perk(sheet, vow) for vow in held]
        context = (
            SituationContext(holder=sheet, subject=sheet, target=None, resolution=None)
            if in_a_moment
            else None
        )

        face = sorted(levels).index(rolled) * BAND + BAND // 2
        with (
            patch("world.checks.services.random.randint", return_value=face),
            patch.object(sheet.character, "msg") as told,
        ):
            result = perform_check(sheet.character, CheckTypeFactory(), situation_ctx=context)

        lines = [call.kwargs["text"][0] for call in told.call_args_list if "text" in call.kwargs]
        return Landed(
            outcome=result.outcome,
            chart=outcomes,
            vows=[perk.name for perk in perks],
            announced=sorted(line.split(":")[0] for line in lines),
        )

    @settings(max_examples=30)
    @given(rolled=rolled_on_a_chart, held=vows, in_a_moment=st.booleans())
    @example(rolled=(-2, {-2, -1, 0, 1}), held=[Vow(0), Vow(1)], in_a_moment=True)
    @example(rolled=(-2, {-2, -1}), held=[Vow(1)], in_a_moment=True)
    @example(rolled=(-1, {-2, -1}), held=[Vow(1)], in_a_moment=True)
    def test_the_result_meets_the_highest_floor_the_chart_can_give(
        self, rolled: tuple[int, set[int]], held: list[Vow], in_a_moment: bool
    ) -> None:
        level, levels = rolled
        # A Success the chart does not hold exists elsewhere; it is never handed out (#4601).
        CheckOutcomeFactory(name="<not on the chart>", success_level=1)

        landed = self._roll(levels, level, held, in_a_moment=in_a_moment)

        floors = {
            name: self._written_floor(vow, level)
            for vow, name in zip(held, landed.vows, strict=True)
        }
        binding = {
            name: floor
            for name, floor in floors.items()
            if in_a_moment and floor is not None and floor > level
        }
        expected = level
        if binding:
            at_floor = [held_at for held_at in sorted(levels) if held_at >= max(binding.values())]
            expected = max(level, at_floor[0] if at_floor else max(levels))
        assert landed.is_level(expected)
        assert landed.announced == (sorted(binding) if expected != level else [])

    @settings(max_examples=25)
    @given(rolled=rolled_on_a_chart, secondary=st.booleans())
    @example(rolled=(-2, {-2, -1, 1}), secondary=False)
    @example(rolled=(-2, {-2, -1, 1}), secondary=True)
    @example(rolled=(-1, {-2, -1, 1}), secondary=False)
    def test_botch_immunity_raises_a_botch_and_leaves_every_other_result(
        self, rolled: tuple[int, set[int]], secondary: bool
    ) -> None:
        level, levels = rolled

        # She has no thread at all: the guarantee is absolute.
        landed = self._roll(levels, level, [Vow(None, secondary=secondary)])

        not_a_botch = [held for held in sorted(levels) if held > BOTCH]
        if level > BOTCH:
            assert landed.is_level(level)
            assert landed.announced == []
        else:
            # The least bad result that is not a botch, or the best a chart of botches holds.
            assert landed.is_level(not_a_botch[0] if not_a_botch else max(levels))

    @settings(max_examples=25)
    @given(rolled=rolled_on_a_chart, floor=st.integers(-1, 2), secondary=st.booleans())
    @example(rolled=(-1, {-2, -1, 1, 2}), floor=1, secondary=False)
    @example(rolled=(2, {-2, -1, 1, 2}), floor=1, secondary=False)
    @example(rolled=(1, {-2, -1, 1, 2}), floor=1, secondary=False)
    @example(rolled=(-1, {-2, -1, 1, 2}), floor=2, secondary=True)
    def test_a_floor_lifts_what_falls_below_it_one_tier_weaker_from_a_secondary_vow(
        self, rolled: tuple[int, set[int]], floor: int, secondary: bool
    ) -> None:
        level, levels = rolled

        landed = self._roll(levels, level, [Vow(floor, secondary=secondary)])

        guaranteed = floor - 1 if secondary else floor
        reached = [held for held in sorted(levels) if held >= guaranteed]
        if level >= guaranteed:
            assert landed.is_level(level)
        else:
            assert landed.is_level(reached[0] if reached else max(levels))

    @given(in_a_moment=st.booleans(), situation_met=st.booleans())
    @example(in_a_moment=True, situation_met=True)
    @example(in_a_moment=False, situation_met=True)
    @example(in_a_moment=True, situation_met=False)
    def test_a_vow_answers_only_in_its_moment(self, in_a_moment: bool, situation_met: bool) -> None:
        vow = Vow(None, situation_met=situation_met)

        landed = self._roll({-2, -1, 1}, BOTCH, [vow], in_a_moment=in_a_moment)

        answers = in_a_moment and situation_met
        assert landed.is_level(LEAST_BAD if answers else BOTCH)
        assert landed.announced == (landed.vows if answers else [])

    @given(level=st.sampled_from([-2, -1, 1]))
    @example(level=-2)
    @example(level=-1)
    @example(level=1)
    def test_a_vow_is_named_once_and_only_when_it_changed_the_result(self, level: int) -> None:
        landed = self._roll({-2, -1, 1}, level, [Vow(None)])

        assert len(landed.vows) == 1
        assert landed.announced == (landed.vows if level == BOTCH else [])

    @staticmethod
    def _written_floor(vow: Vow, rolled: int) -> int | None:
        if not vow.situation_met:
            return None
        if vow.floor is None:
            return LEAST_BAD if rolled <= BOTCH else None
        return vow.floor - 1 if vow.secondary else vow.floor

    @staticmethod
    def _vow_perk(sheet, vow: Vow):
        role = CovenantRoleFactory()
        CharacterCovenantRoleFactory(
            character_sheet=sheet,
            covenant=CovenantFactory(),
            covenant_role=role,
            engaged=True,
            is_secondary=vow.secondary,
        )
        perk = VowSituationalPerkFactory(
            covenant_role=role,
            effect_kind=(
                PerkEffectKind.BOTCH_IMMUNITY if vow.floor is None else PerkEffectKind.TIER_FLOOR
            ),
            floor_success_level=vow.floor,
            beneficiary=PerkBeneficiary.SELF,
        )
        if not vow.situation_met:
            # Nobody is targeted, so no target can be distracted.
            VowSituationalPerkSituationFactory(perk=perk, situation=Situation.TARGET_DISTRACTED)
        return perk


class WhatANicheGuarantees(HypothesisTestCase):
    def setUp(self) -> None:
        super().setUp()
        ModifierTarget.clear_trait_cache()

    def tearDown(self) -> None:
        ModifierTarget.clear_trait_cache()
        ResultChart.clear_cache()
        super().tearDown()

    @settings(max_examples=30)
    @given(
        scope=st.sampled_from(["check", "category", "another category", "switched off"]),
        gift=st.integers(0, 3),
        hindrance=st.integers(-3, 0),
        rolled=st.sampled_from([-2, -1, 1]),
    )
    @example(scope="check", gift=1, hindrance=0, rolled=-2)
    @example(scope="category", gift=1, hindrance=0, rolled=-2)
    @example(scope="another category", gift=1, hindrance=0, rolled=-2)
    @example(scope="switched off", gift=1, hindrance=0, rolled=-2)
    @example(scope="category", gift=1, hindrance=-1, rolled=-2)
    @example(scope="category", gift=2, hindrance=-1, rolled=-2)
    @example(scope="category", gift=1, hindrance=0, rolled=-1)
    @example(scope="category", gift=1, hindrance=0, rolled=1)
    def test_a_botch_in_her_niche_is_a_failure_and_the_line_says_why(
        self, scope: str, gift: int, hindrance: int, rolled: int
    ) -> None:
        outcomes = _chart({-2, -1, 1})
        ModifierTarget.clear_trait_cache()
        sheet = CharacterSheetFactory()
        check_type = CheckTypeFactory(category=CheckCategoryFactory(name="<Wilderness>"))
        before = collect_check_modifiers(sheet, check_type)
        reach = {
            "check": {"target_scope_check_type": check_type},
            "category": {"target_check_category": check_type.category},
            "another category": {"target_check_category": CheckCategoryFactory(name="<Court>")},
            "switched off": {"target_check_category": check_type.category, "is_active": False},
        }[scope]
        target = ModifierTargetFactory(
            category=ModifierCategoryFactory(name=BOTCH_IMMUNITY_CATEGORY_NAME),
            name="<her niche>",
            **reach,
        )
        ModifierTarget.clear_trait_cache()
        if gift:
            distinction = DistinctionFactory(name="<Born in the Saddle>")
            DistinctionEffectFactory(distinction=distinction, target=target, value_per_rank=gift)
            create_distinction_modifiers(
                CharacterDistinctionFactory(character=sheet, distinction=distinction)
            )
        if hindrance:
            shaken = ConditionTemplateFactory(name="<Shaken>")
            ConditionModifierEffectFactory(
                condition=shaken, modifier_target=target, value=hindrance
            )
            ConditionInstanceFactory(target=sheet.character, condition=shaken)

        with force_check_outcome(outcomes[rolled]):
            result = perform_check(sheet.character, check_type)
        breakdown = collect_check_modifiers(sheet, check_type)

        immune = scope in ("check", "category") and gift + hindrance > 0
        assert result.outcome == outcomes[-1 if immune and rolled == BOTCH else rolled]
        notes = [
            (row.source_label, row.value)
            for row in breakdown.contributions
            if row.source_kind == ModifierSourceKind.BOTCH_IMMUNITY
        ]
        assert notes == ([("Cannot botch: <Born in the Saddle>", 0)] if immune else [])
        # The line is a note: it changes no number the roll adds up.
        assert breakdown.total == before.total
        assert breakdown.extra_modifiers_total == before.extra_modifiers_total
