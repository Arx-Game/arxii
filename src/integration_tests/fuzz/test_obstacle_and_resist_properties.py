"""Fuzz: what somebody who stands in the way of a check is worth (#5093, #4720, #2707, #3384).

The rules, from ADR-5093, ADR-4720, ADR-0166 and ``docs/systems/checks.md``:

- an NPC is a level and no points: it opposes with its level's baseline and tier jumps, whether or
  not it has a sheet;
- a player character counts as everything she would bring to the check: half her level's baseline,
  the whole tier jump, her stats, and every modifier she carries on it, each counted once;
- a condition on either of them counts as staff wrote it, so a penalty makes them easier to face;
- a level named by the caller stands in for her own and is never added to it;
- resisting a social action is that same number on Composure, plus the effort she puts in. It is
  never below 0, it uses up no once-only condition, and it teaches her only when the caller says
  she chose the effort;
- a hold's caster opposes whoever fights it. A hold somebody put on herself counts her level alone,
  and a hold whose caster is gone adds nothing.

The ladder is 18 points at level 1 and 8 more each level, with a jump of 24 at the five tiers.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from evennia.objects.models import ObjectDB
from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.factories import (
    CheckTypeAspectFactory,
    CheckTypeCapabilityModifierFactory,
    CheckTypeSpecializationFactory,
    create_resistance_check_types,
)
from world.checks.models import CheckType
from world.checks.modifier_models import LevelTier, ModifierTaper
from world.checks.services import (
    compute_obstacle_rating,
    compute_resist_increment,
    level_opposition,
)
from world.checks.test_helpers import make_player_character
from world.classes.factories import (
    AspectFactory,
    CharacterClassFactory,
    CharacterClassLevelFactory,
    PathAspectFactory,
    PathFactory,
)
from world.conditions.constants import DurationType
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import caster_opposition
from world.distinctions.factories import (
    CharacterDistinctionFactory,
    DistinctionEffectFactory,
    DistinctionFactory,
)
from world.fatigue.constants import EffortLevel
from world.mechanics.factories import (
    CharacterModifierFactory,
    ModifierCategoryFactory,
    ModifierTargetFactory,
)
from world.mechanics.services import create_distinction_modifiers
from world.progression.factories import CharacterPathHistoryFactory
from world.progression.models import WeeklySkillUsage
from world.skills.factories import CharacterSpecializationValueFactory, SpecializationFactory
from world.traits.factories import CharacterTraitValueFactory, ensure_level_ladder
from world.traits.models import PointConversionRange, Trait, TraitType

EFFORT_POINTS = {
    EffortLevel.VERY_LOW: -3,
    EffortLevel.LOW: -1,
    EffortLevel.MEDIUM: 0,
    EffortLevel.HIGH: 2,
    EffortLevel.EXTREME: 4,
}
TIER_STARTS = (6, 11, 16, 21, 26)

PLAYER, NAMED_NPC, SHEETLESS = "a player character", "a named NPC", "an NPC with no sheet"
ANYBODY = (PLAYER, NAMED_NPC, SHEETLESS)


@dataclass(frozen=True)
class Obstacle:
    """Somebody in the way of a check, and what they carry on Composure."""

    who: str
    level: int
    willpower: int
    conditions: tuple[int, ...]
    poise: int


obstacles = st.builds(
    Obstacle,
    who=st.sampled_from(ANYBODY),
    level=st.integers(min_value=1, max_value=30),
    willpower=st.integers(min_value=0, max_value=60),
    conditions=st.lists(st.integers(min_value=-60, max_value=40), max_size=2).map(tuple),
    poise=st.integers(min_value=-10, max_value=20),
)
asked_levels = st.one_of(st.none(), st.integers(min_value=1, max_value=30))


def _half_up(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def _jumps(level: int) -> int:
    return 24 * sum(start <= level for start in TIER_STARTS)


def _npc_strength(level: int) -> int:
    return 18 + 8 * (level - 1) + _jumps(level)


def _player_level_term(level: int) -> int:
    return (18 + 8 * (level - 1)) // 2 + _jumps(level)


class SomebodyInTheWay(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        for start in TIER_STARTS:
            LevelTier.objects.create(start_level=start, bonus_points=24)
        for trait_type in (TraitType.STAT, TraitType.SKILL):
            PointConversionRange.objects.get_or_create(
                trait_type=trait_type,
                min_value=1,
                defaults={"max_value": 100, "points_per_level": 1},
            )
        composure = create_resistance_check_types()["Composure"]
        cls.poise_pk = ModifierTargetFactory(
            name="poise",
            category=ModifierCategoryFactory(name="roll_modifier"),
            target_check_type=composure,
        ).pk

    @staticmethod
    def _composure() -> CheckType:
        return CheckType.objects.get(name="Composure")

    @staticmethod
    def _level(sheet: CharacterSheet, level: int) -> None:
        CharacterClassLevelFactory(
            character=sheet, character_class=CharacterClassFactory(), level=level, is_primary=True
        )

    def _stand(self, obstacle: Obstacle) -> ObjectDB:
        if obstacle.who == SHEETLESS:
            character = CharacterFactory()
        else:
            sheet = CharacterSheetFactory()
            if obstacle.who == PLAYER:
                make_player_character(sheet)
            self._level(sheet, obstacle.level)
            if obstacle.willpower:
                CharacterTraitValueFactory(
                    character=sheet,
                    trait=Trait.objects.get(name="willpower"),
                    value=obstacle.willpower,
                )
            if obstacle.poise:
                card = DistinctionFactory()
                DistinctionEffectFactory(
                    distinction=card,
                    target_id=self.poise_pk,
                    target=None,
                    value_per_rank=obstacle.poise,
                )
                create_distinction_modifiers(
                    CharacterDistinctionFactory(character=sheet, distinction=card)
                )
            character = sheet.character
        for value in obstacle.conditions:
            self._condition(character, value)
        return character

    def _condition(self, character: ObjectDB, value: int, **template: object) -> ConditionInstance:
        condition = ConditionTemplateFactory(**template)
        ConditionCheckModifierFactory(
            condition=condition, check_type=self._composure(), modifier_value=value
        )
        return ConditionInstanceFactory(target=character, condition=condition)

    @staticmethod
    def _worth(obstacle: Obstacle, *, level: int | None = None) -> int:
        """What the obstacle is worth on Composure, before any effort and the floor at 0."""
        own = 1 if obstacle.who == SHEETLESS else obstacle.level
        level = own if level is None else level
        carried = sum(obstacle.conditions)
        if obstacle.who == PLAYER:
            return _player_level_term(level) + obstacle.willpower + obstacle.poise + carried
        return _npc_strength(level) + carried

    @given(
        obstacle=obstacles,
        effort=st.sampled_from(tuple(EFFORT_POINTS)),
        named_level=asked_levels,
    )
    # The same level 11: her level is half of what she is, and all of what an NPC is.
    @example(Obstacle(PLAYER, 11, 0, (), 0), EffortLevel.MEDIUM, None)
    @example(Obstacle(NAMED_NPC, 11, 30, (), 7), EffortLevel.MEDIUM, None)
    @example(Obstacle(SHEETLESS, 1, 0, (), 0), EffortLevel.MEDIUM, 11)
    # Poise and a condition both count for her; a crushing penalty stops at nothing.
    @example(Obstacle(PLAYER, 6, 10, (-10,), 7), EffortLevel.EXTREME, None)
    @example(Obstacle(PLAYER, 1, 0, (-60, -60), 0), EffortLevel.VERY_LOW, None)
    @example(Obstacle(PLAYER, 11, 10, (), 0), EffortLevel.MEDIUM, 3)
    def test_a_player_is_all_she_brings_and_an_npc_is_its_level(
        self, obstacle: Obstacle, effort: str, named_level: int | None
    ) -> None:
        character = self._stand(obstacle)
        composure = self._composure()
        worth = self._worth(obstacle, level=named_level)

        self.assertEqual(
            compute_obstacle_rating(character, composure, level_override=named_level),
            max(0, worth),
        )
        self.assertEqual(
            compute_resist_increment(character, effort, level_override=named_level),
            max(0, worth + EFFORT_POINTS[effort]),
        )
        self.assertFalse(WeeklySkillUsage.objects.exists(), "nobody was told she chose to resist")

    @given(level=st.integers(min_value=1, max_value=30), obstacle=obstacles)
    @example(level=5, obstacle=Obstacle(SHEETLESS, 1, 0, (-15,), 0))
    def test_a_condition_on_whoever_is_faced_counts_as_staff_wrote_it(
        self, level: int, obstacle: Obstacle
    ) -> None:
        """Faced at a level, anybody is that level and the conditions on them (#3384)."""
        self.assertEqual(
            level_opposition(self._composure(), level=level, character=self._stand(obstacle)),
            _npc_strength(level) + sum(obstacle.conditions),
        )

    @given(
        trained=st.integers(min_value=0, max_value=60),
        path_weight=st.integers(min_value=0, max_value=3),
        capability=st.integers(min_value=-18, max_value=17),
    )
    @example(trained=10, path_weight=2, capability=5)
    @example(trained=0, path_weight=0, capability=-5)
    def test_her_training_her_path_and_a_linked_capability_harden_her_once(
        self, trained: int, path_weight: int, capability: int
    ) -> None:
        """A resist is her whole rating, and never her stat alone (#2707)."""
        composure = self._composure()
        character = self._stand(Obstacle(PLAYER, 1, 10, (), 0))
        sheet = character.sheet_data
        specialization = SpecializationFactory()
        CheckTypeSpecializationFactory(check_type=composure, specialization=specialization)
        CharacterSpecializationValueFactory(
            character=sheet, specialization=specialization, value=trained
        )
        aspect, path = AspectFactory(), PathFactory()
        CheckTypeAspectFactory(check_type=composure, aspect=aspect)
        PathAspectFactory(character_path=path, aspect=aspect, weight=path_weight)
        CharacterPathHistoryFactory(character=sheet, path=path)
        linked = CapabilityTypeFactory(innate_level_tenths=10)
        CheckTypeCapabilityModifierFactory(check_type=composure, capability=linked)
        CharacterModifierFactory(
            character=sheet,
            target=ModifierTargetFactory(target_capability=linked),
            value=capability,
        )

        # Level 1 is 18 points and the step above it 8, so a gain is worth 8 of every 18 and a
        # loss its own points; a level of a matching Aspect is 8.
        gained = _half_up(Decimal(capability) * 8 / 18) if capability > 0 else capability
        worth = max(0, 9 + 10 + trained + 8 * path_weight + gained)
        self.assertEqual(compute_resist_increment(character, EffortLevel.MEDIUM), worth)
        self.assertEqual(compute_obstacle_rating(character, composure), worth)

    @given(blessings=st.integers(min_value=1, max_value=8), who=st.sampled_from(ANYBODY))
    @example(blessings=3, who=SHEETLESS)
    @example(blessings=3, who=PLAYER)
    def test_a_pile_of_conditions_on_whoever_is_faced_tapers_like_a_rollers(
        self, blessings: int, who: str
    ) -> None:
        """Each one after the first counts 7/8 of the one before, never under 2/3 (#4594)."""
        ModifierTaper.objects.update_or_create(
            lane=ModifierLane.CHECK,
            source_kind=ModifierSourceKind.CONDITION,
            defaults={"ratio": Decimal("0.8750"), "floor": Decimal("0.6667")},
        )
        character = self._stand(Obstacle(who, 1, 0, (10,) * blessings, 0))
        # Tens of +10: 10, 8.75, 7.66 and 6.70, then 6.67 for each one more.
        pile = (10, 19, 26, 33, 40, 46, 53, 60)[blessings - 1]

        self.assertEqual(
            level_opposition(self._composure(), level=1, character=character), 18 + pile
        )
        own = 9 if who == PLAYER else 18
        self.assertEqual(compute_obstacle_rating(character, self._composure()), own + pile)

    @given(obstacle=obstacles, steeled=st.integers(min_value=1, max_value=20))
    def test_resisting_uses_up_no_once_only_condition(
        self, obstacle: Obstacle, steeled: int
    ) -> None:
        character = self._stand(obstacle)
        held = self._condition(character, steeled, default_duration_type=DurationType.UNTIL_USED)
        resist = max(0, self._worth(obstacle) + steeled)

        for _ in range(2):
            self.assertEqual(compute_resist_increment(character, EffortLevel.MEDIUM), resist)
        self.assertTrue(ConditionInstance.objects.filter(pk=held.pk).exists())

    @given(effort=st.sampled_from(tuple(EFFORT_POINTS)), told=st.booleans())
    @example(effort=EffortLevel.HIGH, told=True)
    @example(effort=EffortLevel.HIGH, told=False)
    def test_a_chosen_effort_to_resist_teaches_her_composure(self, effort: str, told: bool) -> None:
        """She earns for the effort like the roller does, when she declared it (#3066)."""
        character = self._stand(Obstacle(PLAYER, 1, 20, (), 0))

        compute_resist_increment(character, effort, award_development=told)

        learned = WeeklySkillUsage.objects.filter(character_sheet=character.sheet_data)
        taught = told and EFFORT_POINTS[effort] >= 0
        self.assertEqual(
            list(learned.values_list("trait__name", "check_count")),
            [("willpower", 1)] if taught else [],
        )

    def test_with_no_composure_check_nobody_resists(self) -> None:
        character = self._stand(Obstacle(PLAYER, 5, 20, (), 0))
        CheckType.objects.filter(name="Composure").delete()
        self.assertEqual(compute_resist_increment(character, EffortLevel.HIGH), 0)

    @given(caster=obstacles, on_herself=st.booleans())
    @example(caster=Obstacle(PLAYER, 11, 20, (), 0), on_herself=False)
    @example(caster=Obstacle(PLAYER, 11, 20, (), 0), on_herself=True)
    def test_a_hold_is_opposed_by_whoever_cast_it(self, caster: Obstacle, on_herself: bool) -> None:
        character = self._stand(caster)
        victim = character if on_herself else CharacterSheetFactory().character
        hold = ConditionInstanceFactory(source_character=character, target=victim)

        own_level = 1 if caster.who == SHEETLESS else caster.level
        expected = (
            _npc_strength(own_level) + sum(caster.conditions)
            if on_herself
            else max(0, self._worth(caster))
        )
        self.assertEqual(caster_opposition(hold, self._composure()), expected)

    def test_a_hold_whose_caster_is_gone_adds_nothing(self) -> None:
        hold = ConditionInstanceFactory(target=CharacterSheetFactory().character)
        self.assertEqual(caster_opposition(hold, self._composure()), 0)
