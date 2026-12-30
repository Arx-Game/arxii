"""Fuzz: everything a roller carries reaches her roll once, by name (#767, #4584, #4638, #4827).

The rules, from ``docs/systems/checks.md`` and the docstrings of ``collect_check_modifiers`` and
``perform_check_with_modifiers``:

- a condition, a distinction on the check or on an Aspect it weighs, the scene's surroundings and
  whatever the caller adds each count at their own value, once, under a name a player can read;
- a distinction's bonus to an Aspect counts at the check's own weight for it, a part of a point
  dropped, and a target staff switched off counts for nobody;
- a staff roll modifier moves the die, held between 1 and 100, and never the points;
- a condition good for one use is spent by a real roll it changed. A preview, a silent roll, or a
  roll it did not change leaves it;
- somebody with no sheet still rolls with whatever the caller adds.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any
from unittest.mock import patch

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory, CharacterFactory
from evennia_extensions.models import PlayerData
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.factories import CheckTypeAspectFactory, CheckTypeFactory
from world.checks.models import CheckType
from world.checks.modifier_models import ModifierTaper
from world.checks.modifier_values import load_taper_rules
from world.checks.services import (
    collect_check_modifiers,
    perform_check,
    perform_check_with_modifiers,
    preview_check_difficulty,
)
from world.checks.test_helpers import seeded_rank_share
from world.checks.types import ModifierBreakdown, ModifierContribution
from world.classes.factories import AspectFactory
from world.conditions.constants import DurationType
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
)
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.services import create_distinction_modifiers, ensure_aspect_target
from world.scenes.factories import SceneFactory
from world.scenes.models import SceneCheckModifier
from world.traits.factories import CheckSystemSetupFactory, ensure_level_ladder

#: A character with no class level acts at level 1, which adds half of 18.
LEVEL_ONE_TERM = 9

worths = st.integers(min_value=-30, max_value=30)


@dataclass(frozen=True)
class Carried:
    """What the roller, the scene and the caller bring to one roll."""

    condition: int
    distinction: int
    switched_off: bool
    aspect_bonus: int
    aspect_weight: Decimal
    surroundings: int
    in_the_scene: bool
    caller: int
    rollmod: int


carried_things = st.builds(
    Carried,
    condition=worths,
    distinction=worths,
    switched_off=st.booleans(),
    aspect_bonus=worths,
    aspect_weight=st.sampled_from([Decimal(tenths) / 10 for tenths in (0, 5, 10, 15)]),
    surroundings=worths,
    in_the_scene=st.booleans(),
    caller=worths,
    rollmod=st.integers(min_value=-5, max_value=5),
)
NOTHING = Carried(0, 0, False, 0, Decimal(1), 0, True, 0, 0)


def _count_every_pile_in_full() -> None:
    """Set the seeded tapers to a ratio of 1, so the rules here read as plain sums."""
    for taper in ModifierTaper.objects.all():
        taper.ratio = Decimal(1)
        taper.save()


class EverythingSheCarriesCountsOnce(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        CheckSystemSetupFactory.create()
        _count_every_pile_in_full()

    @staticmethod
    def _bring(carried: Carried) -> tuple[CharacterSheet, CheckType, dict[str, Any]]:
        """Her, the check, and what the caller hands the gathering seam."""
        sheet = CharacterSheetFactory(rollmod=carried.rollmod)
        check_type = CheckTypeFactory()
        aspect = AspectFactory(name="<Aspect>")
        if carried.aspect_weight:
            CheckTypeAspectFactory(
                check_type=check_type, aspect=aspect, weight=carried.aspect_weight
            )
        scene = SceneFactory(name="<The Hall>")
        SceneCheckModifier.objects.create(
            scene=scene, check_type=check_type, modifier_value=carried.surroundings
        )
        if carried.condition:
            frightened = ConditionTemplateFactory(name="<Condition>")
            ConditionCheckModifierFactory(
                condition=frightened, check_type=check_type, modifier_value=carried.condition
            )
            ConditionInstanceFactory(target=sheet.character, condition=frightened)
        targets = (
            ModifierTargetFactory(
                category=ModifierCategoryFactory(name="roll_modifier"), target_check_type=check_type
            ),
            ensure_aspect_target(aspect),
        )
        for name, target, value in (
            ("<Card>", targets[0], carried.distinction),
            ("<Aspect card>", targets[1], carried.aspect_bonus),
        ):
            if value:
                card = DistinctionFactory(name=name)
                DistinctionEffectFactory(distinction=card, target=target, value_per_rank=value)
                create_distinction_modifiers(
                    CharacterDistinctionFactory(character=sheet, distinction=card)
                )
            target.is_active = not carried.switched_off
            target.save()
        caller = ModifierContribution(
            source_kind=ModifierSourceKind.EFFORT, source_label="<Caller>", value=carried.caller
        )
        gathered = {
            "scene": scene if carried.in_the_scene else None,
            "extra_contributions": [caller] if carried.caller else None,
        }
        return sheet, check_type, gathered

    def _shown(self, carried: Carried) -> tuple[ModifierBreakdown, list[tuple[str, str, int]]]:
        """What the seam gathers, and each row as its kind, its name and its value."""
        sheet, check_type, gathered = self._bring(carried)
        breakdown = collect_check_modifiers(sheet, check_type, **gathered)
        rows = [(row.source_kind, row.source_label, row.value) for row in breakdown.contributions]
        return breakdown, rows

    @settings(max_examples=30)
    @given(carried=carried_things)
    @example(carried=NOTHING)
    # In the scene and out of it.
    @example(carried=replace(NOTHING, surroundings=8))
    @example(carried=replace(NOTHING, surroundings=8, in_the_scene=False))
    @example(carried=Carried(1, 2, False, 4, Decimal(1), 8, False, 16, 0))
    @example(carried=Carried(-3, 2, False, 4, Decimal("0.5"), 8, True, 16, 2))
    def test_each_thing_counts_once_under_its_own_name(self, carried: Carried) -> None:
        sheet, check_type, gathered = self._bring(carried)

        breakdown = collect_check_modifiers(sheet, check_type, **gathered)

        cards = 0 if carried.switched_off else 1
        named = {
            "<Condition>": seeded_rank_share(carried.condition),
            "<Card>": carried.distinction * cards,
            "<Aspect card> (<Aspect>)": int(carried.aspect_bonus * carried.aspect_weight) * cards,
            "Scene surroundings: <The Hall>": carried.surroundings * carried.in_the_scene,
            "<Caller>": carried.caller,
        }
        shown = [(row.source_label, row.value) for row in breakdown.contributions if row.value]
        listed = named | {"Roll modifier": carried.rollmod}
        self.assertCountEqual(shown, [(name, value) for name, value in listed.items() if value])

        rolled = perform_check_with_modifiers(
            sheet.character, check_type, extra_modifiers=2, **gathered
        )
        self.assertEqual(rolled.total_points, LEVEL_ONE_TERM + 2 + sum(named.values()))

    def test_a_condition_and_a_staff_roll_modifier_are_a_row_each(self) -> None:
        condition = (ModifierSourceKind.CONDITION, "<Condition>", -2)
        rollmod = (ModifierSourceKind.ROLLMOD, "Roll modifier", 2)
        for what, carried, expected, total in (
            ("both", replace(NOTHING, condition=-3, rollmod=2), [condition, rollmod], 0),
            ("no roll modifier", replace(NOTHING, condition=-3), [condition], -2),
            ("no condition", replace(NOTHING, rollmod=2), [rollmod], 2),
            ("neither", replace(NOTHING, in_the_scene=False), [], 0),
        ):
            with self.subTest(what):
                breakdown, rows = self._shown(replace(carried, in_the_scene=False))
                self.assertCountEqual(rows, expected)
                self.assertEqual(breakdown.total, total)

    def test_a_distinction_on_a_check_counts_on_that_check_while_its_target_is_on(self) -> None:
        carried = replace(NOTHING, distinction=3, in_the_scene=False)
        breakdown, rows = self._shown(carried)
        self.assertEqual(rows, [(ModifierSourceKind.CHARACTER, "<Card>", 3)])
        self.assertEqual(breakdown.total, 3)

        breakdown, rows = self._shown(replace(carried, switched_off=True))
        self.assertEqual((rows, breakdown.total), ([], 0))

        sheet, _, _ = self._bring(carried)
        # She holds the card, and this is another check.
        self.assertEqual(collect_check_modifiers(sheet, CheckTypeFactory()).contributions, [])

    def test_a_distinction_on_an_aspect_counts_at_the_checks_weight_for_it(self) -> None:
        """The spec's card: +10 Diplomacy is 10 at full weight and 5 at half (#4827)."""
        card = replace(NOTHING, aspect_bonus=10, in_the_scene=False)
        half = Decimal("0.5")
        for what, carried, points in (
            ("full weight", card, 10),
            ("half weight", replace(card, aspect_weight=half), 5),
            # -2.5 loses its half.
            ("a part of a point", replace(card, aspect_bonus=-5, aspect_weight=half), -2),
            ("a check without the Aspect", replace(card, aspect_weight=Decimal(0)), 0),
            ("without the card", replace(card, aspect_bonus=0), 0),
            ("a target switched off", replace(card, switched_off=True), 0),
        ):
            with self.subTest(what):
                breakdown, rows = self._shown(carried)
                named = (ModifierSourceKind.CHARACTER, "<Aspect card> (<Aspect>)", points)
                self.assertEqual(rows, [named] if points else [])
                self.assertEqual(breakdown.total, points)

    def test_a_pile_of_conditions_is_a_plain_sum_until_staff_write_a_taper(self) -> None:
        sheet, check_type = CharacterSheetFactory(), CheckTypeFactory()
        for _ in range(3):
            blessing = ConditionTemplateFactory()
            ConditionCheckModifierFactory(
                condition=blessing, check_type=check_type, modifier_value=10
            )
            ConditionInstanceFactory(target=sheet.character, condition=blessing)

        ModifierTaper.objects.all().delete()
        self.assertEqual(collect_check_modifiers(sheet, check_type).total, 24)

        seven_eighths = Decimal("0.8750")
        ModifierTaper.objects.create(
            lane=ModifierLane.CHECK,
            source_kind=ModifierSourceKind.CONDITION,
            ratio=seven_eighths,
            floor=Decimal("0.6667"),
        )
        rules = {kind: rule.ratio for kind, rule in load_taper_rules().items()}
        self.assertEqual(rules, {ModifierSourceKind.CONDITION: seven_eighths})
        # 8, 7 and 6.13.
        self.assertEqual(collect_check_modifiers(sheet, check_type).total, 21)

    @settings(max_examples=30)
    @given(
        on_her=st.integers(min_value=-120, max_value=120),
        on_the_player=st.integers(min_value=-120, max_value=120),
        face=st.integers(min_value=1, max_value=100),
        gathered=st.booleans(),
    )
    @example(on_her=60, on_the_player=60, face=1, gathered=True)
    @example(on_her=-60, on_the_player=0, face=50, gathered=True)
    @example(on_her=4, on_the_player=3, face=50, gathered=False)
    def test_a_staff_roll_modifier_moves_the_die_and_not_the_points(
        self, on_her: int, on_the_player: int, face: int, gathered: bool
    ) -> None:
        sheet = CharacterSheetFactory(rollmod=on_her)
        account = AccountFactory()
        PlayerData.objects.update_or_create(account=account, defaults={"rollmod": on_the_player})
        sheet.character.db_account = account
        roll = perform_check_with_modifiers if gathered else perform_check

        with patch("world.checks.services.random.randint", return_value=face) as die:
            result = roll(sheet.character, CheckTypeFactory())

        # One d100, which is the only thing chance adds to a check.
        die.assert_called_once_with(1, 100)

        self.assertEqual(result.effective_roll, max(1, min(100, face + on_her + on_the_player)))
        self.assertEqual(result.total_points, LEVEL_ONE_TERM)

    @settings(max_examples=30)
    @given(added=st.lists(worths, max_size=3), extra=worths)
    @example(added=[5, 3], extra=2)
    @example(added=[], extra=7)
    def test_somebody_with_no_sheet_rolls_with_what_the_caller_adds(
        self, added: list[int], extra: int
    ) -> None:
        result = perform_check_with_modifiers(
            CharacterFactory(),
            CheckTypeFactory(),
            extra_modifiers=extra,
            extra_contributions=[
                ModifierContribution(
                    source_kind=ModifierSourceKind.EFFORT, source_label=f"<{n}>", value=value
                )
                for n, value in enumerate(added)
            ],
        )
        self.assertEqual(result.total_points, LEVEL_ONE_TERM + extra + sum(added))


class AOnceOnlyConditionIsSpentByTheRollItHelped(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        CheckSystemSetupFactory.create()
        _count_every_pile_in_full()

    @settings(max_examples=30)
    @given(
        held=st.lists(st.tuples(st.booleans(), st.integers(-5, 5)), max_size=3),
        silent=st.booleans(),
    )
    @example(held=[(True, 3)], silent=False)
    @example(held=[(True, 3)], silent=True)
    # One that changed nothing was not used, and one that lasts is never used up.
    @example(held=[(True, 0), (False, 3)], silent=False)
    @example(held=[(True, 3), (True, 0)], silent=False)
    @example(held=[(True, 3), (False, 3)], silent=False)
    def test_only_a_real_roll_it_changed_spends_it(
        self, held: list[tuple[bool, int]], silent: bool
    ) -> None:
        sheet = CharacterSheetFactory()
        check_type = CheckTypeFactory()
        lasting, spent = set(), set()
        for once_only, value in held:
            condition = ConditionTemplateFactory(
                default_duration_type=DurationType.UNTIL_USED if once_only else DurationType.ROUNDS
            )
            ConditionCheckModifierFactory(
                condition=condition, check_type=check_type, modifier_value=value
            )
            instance = ConditionInstanceFactory(target=sheet.character, condition=condition)
            (spent if once_only and value and not silent else lasting).add(instance.pk)

        def still_held() -> set[int]:
            on_her = ConditionInstance.objects.filter(target=sheet.character)
            return set(on_her.values_list("pk", flat=True))

        breakdown = collect_check_modifiers(sheet, check_type)
        self.assertEqual(still_held(), lasting | spent, "gathering for a check spends nothing")
        # Each row names the condition it came from, which is how the roll knows what to spend.
        named = {row.condition_instance_id for row in breakdown.contributions if row.value}
        self.assertLessEqual(spent, named)
        preview_check_difficulty(sheet.character, check_type)
        self.assertEqual(still_held(), lasting | spent, "a preview spends nothing")

        first = perform_check_with_modifiers(sheet.character, check_type, silent=silent)
        added = sum(seeded_rank_share(value) for _, value in held)
        self.assertEqual(first.total_points, LEVEL_ONE_TERM + added)
        self.assertEqual(still_held(), lasting)
