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

from hypothesis import example, given, strategies as st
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
chart_levels = st.sets(st.integers(-3, 3), min_size=1)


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


class WhatAVowGuarantees(HypothesisTestCase):
    def tearDown(self) -> None:
        ResultChart.clear_cache()
        super().tearDown()

    @given(levels=chart_levels, data=st.data(), held=vows, in_a_moment=st.booleans())
    @example(levels={-2, -1, 1}, data=0, held=[Vow(None)], in_a_moment=True)
    @example(levels={-2, -1, 1}, data=0, held=[Vow(None)], in_a_moment=False)
    @example(levels={-2, -1, 1}, data=0, held=[Vow(None, secondary=True)], in_a_moment=True)
    @example(levels={-2, -1, 1}, data=0, held=[Vow(None, situation_met=False)], in_a_moment=True)
    @example(levels={-2, -1, 1}, data=1, held=[Vow(None)], in_a_moment=True)
    @example(levels={-2, -1, 1, 2}, data=1, held=[Vow(1)], in_a_moment=True)
    @example(levels={-2, -1, 1, 2}, data=3, held=[Vow(1)], in_a_moment=True)
    @example(levels={-1, 1, 2}, data=0, held=[Vow(2, secondary=True)], in_a_moment=True)
    @example(levels={-2, -1, 0, 1}, data=0, held=[Vow(0), Vow(1)], in_a_moment=True)
    @example(levels={-2, -1}, data=0, held=[Vow(1)], in_a_moment=True)
    @example(levels={-2, -1}, data=1, held=[Vow(1)], in_a_moment=True)
    def test_the_result_meets_the_highest_floor_the_chart_can_give(
        self, levels: set[int], data, held: list[Vow], in_a_moment: bool
    ) -> None:
        outcomes = _chart(levels)
        # A Success the chart does not hold exists elsewhere; it is never handed out (#4601).
        CheckOutcomeFactory(name="<not on the chart>", success_level=1)
        CheckRankFactory(rank=0, min_points=0)
        ordered = sorted(levels)
        index = data if isinstance(data, int) else data.draw(st.integers(0, len(ordered) - 1))
        rolled = ordered[index]

        sheet = CharacterSheetFactory()
        sheet.character.location = ObjectDBFactory(
            db_key="<a hall>", db_typeclass_path="typeclasses.rooms.Room"
        )
        sheet.character.save()
        perks = [self._vow_perk(sheet, vow) for vow in held]
        check_type = CheckTypeFactory()
        context = (
            SituationContext(holder=sheet, subject=sheet, target=None, resolution=None)
            if in_a_moment
            else None
        )

        # A face inside the rolled level's band, through the real roll.
        face = index * BAND + BAND // 2
        with (
            patch("world.checks.services.random.randint", return_value=face),
            patch.object(sheet.character, "msg") as told,
        ):
            result = perform_check(sheet.character, check_type, situation_ctx=context)

        floors = {
            perk.name: self._written_floor(vow, rolled)
            for vow, perk in zip(held, perks, strict=True)
        }
        binding = {
            name: floor
            for name, floor in floors.items()
            if in_a_moment and floor is not None and floor > rolled
        }
        expected = rolled
        if binding:
            at_floor = [level for level in ordered if level >= max(binding.values())]
            expected = max(rolled, at_floor[0] if at_floor else ordered[-1])
        assert result.outcome == outcomes[expected]

        lines = [call.kwargs["text"][0] for call in told.call_args_list if "text" in call.kwargs]
        announced = sorted(line.split(":")[0] for line in lines)
        assert announced == (sorted(binding) if expected != rolled else [])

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
