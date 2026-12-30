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

The ladder is 18 points at level 1 and 8 more each level. Each of the five tiers jumps 24, and a
database with no tier rows has no jump, so a drawn ``tiered`` says which of the two it is.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from evennia.objects.models import ObjectDB
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.table_cache import forget_all_table_reads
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
from world.progression.models import DevelopmentPoints, WeeklySkillUsage
from world.skills.factories import CharacterSpecializationValueFactory, SpecializationFactory
from world.traits.factories import CharacterTraitValueFactory, ensure_level_ladder
from world.traits.models import PointConversionRange, Trait, TraitType

#: What each effort adds at level 1, and at any level above it: -30, -10, 0, 20 and 40 percent of
#: a rank (#6099). A rank is 8 points wide, except the one below level 1, which is 18.
EFFORT_POINTS = {
    EffortLevel.VERY_LOW: (-5, -2),
    EffortLevel.LOW: (-2, -1),
    EffortLevel.MEDIUM: (0, 0),
    EffortLevel.HIGH: (2, 2),
    EffortLevel.EXTREME: (3, 3),
}


def effort_points(effort: str, level: int) -> int:
    return EFFORT_POINTS[effort][min(level, 2) - 1]


#: What a check at each effort teaches a character of level 1 (``calculate_check_dev_points``).
EFFORT_TEACHES = {EffortLevel.MEDIUM: 10, EffortLevel.HIGH: 20, EffortLevel.EXTREME: 30}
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


def _obstacles(*who: str) -> st.SearchStrategy[Obstacle]:
    return st.builds(
        Obstacle,
        who=st.sampled_from(who),
        level=st.integers(min_value=1, max_value=30),
        willpower=st.integers(min_value=0, max_value=60),
        conditions=st.lists(st.integers(min_value=-60, max_value=40), max_size=2).map(tuple),
        poise=st.integers(min_value=-10, max_value=20),
    )


obstacles = _obstacles(*ANYBODY)
levels = st.integers(min_value=1, max_value=30)


def _half_up(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


def _jumps(level: int, *, tiered: bool) -> int:
    return 24 * sum(start <= level for start in TIER_STARTS) if tiered else 0


def _npc_strength(level: int, *, tiered: bool = True) -> int:
    return 18 + 8 * (level - 1) + _jumps(level, tiered=tiered)


def _player_level_term(level: int, *, tiered: bool = True) -> int:
    return (18 + 8 * (level - 1)) // 2 + _jumps(level, tiered=tiered)


class SomebodyInTheWay(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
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
        # A ratio of 1 counts every condition in full: these rules read a pile as a plain sum.
        for taper in ModifierTaper.objects.all():
            taper.ratio = Decimal(1)
            taper.save()

    def _tiers(self, *, tiered: bool = True) -> None:
        # The table's reads outlive an example that rolled its rows back.
        forget_all_table_reads()
        self.addCleanup(forget_all_table_reads)
        # The seeded tiers are worth 24 each; without the jumps they are worth nothing.
        for tier in LevelTier.objects.filter(start_level__in=TIER_STARTS):
            tier.bonus_points = 24 if tiered else 0
            tier.save()

    @staticmethod
    def _composure() -> CheckType:
        return CheckType.objects.get(name="Composure")

    @staticmethod
    def _level(sheet: CharacterSheet, level: int) -> None:
        CharacterClassLevelFactory(
            character=sheet, character_class=CharacterClassFactory(), level=level, is_primary=True
        )

    def _stand(self, obstacle: Obstacle, *, tiered: bool = True) -> ObjectDB:
        """Somebody made as ``obstacle`` says, on a ladder with its tier jumps or without."""
        self._tiers(tiered=tiered)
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
    def _worth(obstacle: Obstacle, *, level: int | None = None, tiered: bool = True) -> int:
        """What the obstacle is worth on Composure, before any effort and the floor at 0."""
        own = 1 if obstacle.who == SHEETLESS else obstacle.level
        level = own if level is None else level
        carried = sum(obstacle.conditions)
        if obstacle.who == PLAYER:
            brought = obstacle.willpower + obstacle.poise + carried
            return _player_level_term(level, tiered=tiered) + brought
        return _npc_strength(level, tiered=tiered) + carried

    @settings(max_examples=30)
    @given(obstacle=_obstacles(PLAYER), tiered=st.booleans())
    # Half of level 11's 98 is 49, and what she carries is counted once: 55.
    @example(obstacle=Obstacle(PLAYER, 11, 0, (), 0), tiered=False)
    @example(obstacle=Obstacle(PLAYER, 11, 0, (6,), 0), tiered=False)
    # Level 5 is 25. Level 6 is 29 and the whole of its tier's 24.
    @example(obstacle=Obstacle(PLAYER, 5, 0, (), 0), tiered=True)
    @example(obstacle=Obstacle(PLAYER, 6, 0, (), 0), tiered=True)
    def test_a_player_in_the_way_is_everything_she_brings(
        self, obstacle: Obstacle, tiered: bool
    ) -> None:
        character = self._stand(obstacle, tiered=tiered)
        self.assertEqual(
            compute_obstacle_rating(character, self._composure()),
            max(0, self._worth(obstacle, tiered=tiered)),
        )

    @settings(max_examples=25)
    @given(obstacle=_obstacles(NAMED_NPC, SHEETLESS), tiered=st.booleans())
    @example(obstacle=Obstacle(NAMED_NPC, 11, 0, (), 0), tiered=False)  # 98, never her 49
    @example(obstacle=Obstacle(NAMED_NPC, 11, 30, (), 7), tiered=True)
    @example(obstacle=Obstacle(SHEETLESS, 11, 0, (), 0), tiered=False)
    def test_an_npc_in_the_way_is_its_level_and_no_points(
        self, obstacle: Obstacle, tiered: bool
    ) -> None:
        character = self._stand(obstacle, tiered=tiered)
        composure, level = self._composure(), obstacle.level
        # With no sheet and no level named, it is level 1, like anybody with no class level.
        self.assertEqual(
            compute_obstacle_rating(character, composure),
            max(0, self._worth(obstacle, tiered=tiered)),
        )
        self.assertEqual(
            compute_obstacle_rating(character, composure, level_override=level),
            max(0, self._worth(obstacle, level=level, tiered=tiered)),
        )

    @settings(max_examples=30)
    @given(obstacle=obstacles, named_level=levels, tiered=st.booleans())
    @example(
        obstacle=Obstacle(PLAYER, 11, 0, (), 0), named_level=3, tiered=False
    )  # half of 34 is 17
    @example(obstacle=Obstacle(PLAYER, 3, 10, (), 0), named_level=10, tiered=False)  # 45 and her 10
    def test_a_level_the_caller_names_stands_in_for_her_own(
        self, obstacle: Obstacle, named_level: int, tiered: bool
    ) -> None:
        character = self._stand(obstacle, tiered=tiered)
        composure = self._composure()
        named = max(0, self._worth(obstacle, level=named_level, tiered=tiered))
        own = max(0, self._worth(obstacle, tiered=tiered))

        self.assertEqual(
            compute_obstacle_rating(character, composure, level_override=named_level), named
        )
        self.assertEqual(
            compute_resist_increment(character, EffortLevel.MEDIUM, level_override=named_level),
            named,
        )
        self.assertEqual(
            compute_resist_increment(character, EffortLevel.MEDIUM, level_override=None), own
        )
        self.assertEqual(compute_resist_increment(character, EffortLevel.MEDIUM), own)

    @settings(max_examples=30)
    @given(obstacle=obstacles, effort=st.sampled_from(tuple(EFFORT_POINTS)))
    @example(Obstacle(PLAYER, 1, 10, (), 0), EffortLevel.MEDIUM)  # 9 for her level and her 10
    @example(Obstacle(PLAYER, 1, 20, (), 0), EffortLevel.HIGH)  # two over her rating
    @example(Obstacle(PLAYER, 1, 20, (), 0), EffortLevel.LOW)  # and two under it
    @example(Obstacle(PLAYER, 5, 0, (), 0), EffortLevel.MEDIUM)  # 25, and 53 a level later
    @example(Obstacle(PLAYER, 6, 0, (), 0), EffortLevel.MEDIUM)
    @example(Obstacle(PLAYER, 1, 10, (), 7), EffortLevel.MEDIUM)
    @example(Obstacle(PLAYER, 1, 10, (-10,), 0), EffortLevel.MEDIUM)
    @example(Obstacle(SHEETLESS, 1, 0, (), 0), EffortLevel.MEDIUM)
    def test_resisting_is_what_she_is_worth_and_her_effort(
        self, obstacle: Obstacle, effort: str
    ) -> None:
        character = self._stand(obstacle)
        level = 1 if obstacle.who == SHEETLESS else obstacle.level
        self.assertEqual(
            compute_resist_increment(character, effort),
            max(0, self._worth(obstacle) + effort_points(effort, level)),
        )

    def test_a_crushing_penalty_leaves_nothing_and_never_less(self) -> None:
        for who in ANYBODY:
            character = self._stand(Obstacle(who, 1, 0, (-500,), 0), tiered=False)
            with self.subTest(who=who):
                self.assertEqual(compute_obstacle_rating(character, self._composure()), 0)
                self.assertEqual(compute_resist_increment(character, EffortLevel.VERY_LOW), 0)

    @settings(max_examples=30)
    @given(
        level=st.integers(min_value=1, max_value=29),
        obstacle=obstacles,
        path_weight=st.integers(min_value=0, max_value=3),
    )
    @example(level=5, obstacle=Obstacle(SHEETLESS, 1, 0, (-15,), 0), path_weight=0)
    @example(level=5, obstacle=Obstacle(NAMED_NPC, 1, 0, (-15,), 0), path_weight=2)  # 50 + 16 - 15
    def test_a_condition_on_whoever_is_faced_counts_as_staff_wrote_it(
        self, level: int, obstacle: Obstacle, path_weight: int
    ) -> None:
        """Faced at a level, anybody is that level, their Path's match and the conditions on
        them, all added (#3384)."""
        character = self._stand(obstacle)
        matched = 0
        if obstacle.who != SHEETLESS:
            self._walk_a_path(character.sheet_data, path_weight)
            matched = 8 * path_weight

        self.assertEqual(
            level_opposition(self._composure(), level=level, character=character),
            _npc_strength(level) + matched + sum(obstacle.conditions),
        )

    def _walk_a_path(self, sheet: CharacterSheet, weight: int) -> None:
        """Give her a Path whose Aspect Composure asks for: 8 points for each step of weight."""
        aspect, path = AspectFactory(), PathFactory()
        CheckTypeAspectFactory(check_type=self._composure(), aspect=aspect)
        PathAspectFactory(character_path=path, aspect=aspect, weight=weight)
        CharacterPathHistoryFactory(character=sheet, path=path)

    @settings(max_examples=30)
    @given(
        trained=st.integers(min_value=0, max_value=60),
        path_weight=st.integers(min_value=0, max_value=3),
        capability=st.integers(min_value=-18, max_value=17),
        relied_on=st.integers(min_value=1, max_value=2),
    )
    @example(trained=10, path_weight=2, capability=5, relied_on=1)
    @example(trained=0, path_weight=0, capability=5, relied_on=2)  # 2 points, twice: 4 more
    @example(trained=0, path_weight=0, capability=-5, relied_on=1)
    def test_her_training_her_path_and_a_linked_capability_harden_her_once(
        self, trained: int, path_weight: int, capability: int, relied_on: int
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
        self._walk_a_path(sheet, path_weight)
        linked = CapabilityTypeFactory(innate_level_tenths=10)
        CheckTypeCapabilityModifierFactory(
            check_type=composure, capability=linked, weight=Decimal(relied_on)
        )
        CharacterModifierFactory(
            character=sheet,
            target=ModifierTargetFactory(target_capability=linked),
            value=capability,
        )

        # Level 1 is 18 points and the step above it 8, so a gain is worth 8 of every 18 and a
        # loss its own points; a level of a matching Aspect is 8.
        gained = _half_up(Decimal(capability) * 8 / 18) if capability > 0 else capability
        worth = max(0, 9 + 10 + trained + 8 * path_weight + relied_on * gained)
        self.assertEqual(compute_resist_increment(character, EffortLevel.MEDIUM), worth)
        self.assertEqual(compute_obstacle_rating(character, composure), worth)

    @settings(max_examples=25)
    @given(blessings=st.integers(min_value=1, max_value=8), who=st.sampled_from(ANYBODY))
    @example(blessings=3, who=SHEETLESS)
    @example(blessings=3, who=NAMED_NPC)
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

    @settings(max_examples=25)
    @given(obstacle=obstacles, steeled=st.integers(min_value=1, max_value=20))
    @example(obstacle=Obstacle(PLAYER, 1, 10, (), 0), steeled=6)
    def test_resisting_uses_up_no_once_only_condition(
        self, obstacle: Obstacle, steeled: int
    ) -> None:
        character = self._stand(obstacle)
        held = self._condition(character, steeled, default_duration_type=DurationType.UNTIL_USED)
        resist = max(0, self._worth(obstacle) + steeled)

        for _ in range(2):
            self.assertEqual(compute_resist_increment(character, EffortLevel.MEDIUM), resist)
        self.assertTrue(ConditionInstance.objects.filter(pk=held.pk).exists())

    @settings(max_examples=25)
    @given(effort=st.sampled_from(tuple(EFFORT_POINTS)), told=st.booleans())
    @example(effort=EffortLevel.HIGH, told=True)
    @example(effort=EffortLevel.HIGH, told=False)
    def test_a_chosen_effort_to_resist_teaches_her_composure(self, effort: str, told: bool) -> None:
        """She earns for the effort like the roller does, when she declared it (#3066)."""
        character = self._stand(Obstacle(PLAYER, 1, 20, (), 0))

        compute_resist_increment(character, effort, award_development=told)

        points = EFFORT_TEACHES.get(effort, 0) if told else 0
        week = WeeklySkillUsage.objects.filter(character_sheet=character.sheet_data)
        self.assertEqual(
            list(week.values_list("trait__name", "check_count", "points_earned")),
            [("willpower", 1, points)] if points else [],
        )
        learned = DevelopmentPoints.objects.filter(character_sheet=character.sheet_data)
        self.assertEqual(
            list(learned.values_list("trait__name", "total_earned")),
            [("willpower", points)] if points else [],
        )

    def test_with_no_composure_check_nobody_resists(self) -> None:
        character = self._stand(Obstacle(PLAYER, 5, 20, (), 0))
        CheckType.objects.filter(name="Composure").delete()
        self.assertEqual(compute_resist_increment(character, EffortLevel.HIGH), 0)

    @settings(max_examples=25)
    @given(caster=obstacles, on_herself=st.booleans(), tiered=st.booleans())
    @example(caster=Obstacle(PLAYER, 11, 0, (), 0), on_herself=False, tiered=False)  # 49
    @example(caster=Obstacle(PLAYER, 11, 0, (), 0), on_herself=True, tiered=False)  # 98
    @example(caster=Obstacle(PLAYER, 11, 20, (), 0), on_herself=False, tiered=True)
    @example(caster=Obstacle(PLAYER, 11, 20, (), 0), on_herself=True, tiered=True)
    def test_a_hold_is_opposed_by_whoever_cast_it(
        self, caster: Obstacle, on_herself: bool, tiered: bool
    ) -> None:
        character = self._stand(caster, tiered=tiered)
        victim = character if on_herself else CharacterSheetFactory().character
        hold = ConditionInstanceFactory(source_character=character, target=victim)

        own_level = 1 if caster.who == SHEETLESS else caster.level
        expected = (
            _npc_strength(own_level, tiered=tiered) + sum(caster.conditions)
            if on_herself
            else max(0, self._worth(caster, tiered=tiered))
        )
        self.assertEqual(caster_opposition(hold, self._composure()), expected)

    def test_a_hold_whose_caster_is_gone_adds_nothing(self) -> None:
        hold = ConditionInstanceFactory(target=CharacterSheetFactory().character)
        self.assertEqual(caster_opposition(hold, self._composure()), 0)
