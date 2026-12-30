"""Fuzz: the points a character brings to a roll (#1688, #2505, #2707, #2757, #3039, #4450, #5093).

The rules, from ``docs/systems/checks.md`` ("Resolution Pipeline"), ADR-4775 and the docstrings of
``perform_check``:

- a stat or a skill the check lists adds its rating times its weight, a part of a point dropped,
  and a skill the caller adds to one roll counts the same way;
- a specialization adds its own rating on top of its skill, whether the check lists it or the
  roller picks it for this roll, once, and one nobody trained adds nothing;
- a level adds half of its baseline and the whole of its tier jump to every roll;
- a situation can put another stat in place of the roll's one stat, at that stat's weight; a blend
  is so many tenths of strength and the rest agility; a roll with two stats keeps them both;
- the best matching Aspect of the roller's Path counts in full, plus the average of the others;
- a capability adds the points it stands above or below its innate level, only on a check staff
  linked it to, and once;
- a card before the roll and a roll whose result is forced read the same points;
- a roll made with real effort develops each trait it used once.

Ratings convert to points one for one here, and the ladder is the standard one: 18 points at level
1 and 8 more each level, plus 24 for each tier reached at levels 6, 11, 16, 21 and 26. The rows
live once in ``setUpTestData``; each example builds its own
character and check, since a character's traits are cached on the character.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierLane, ModifierSourceKind
from world.checks.factories import (
    CheckTypeAspectFactory,
    CheckTypeCapabilityModifierFactory,
    CheckTypeFactory,
    CheckTypeSpecializationFactory,
    CheckTypeTraitFactory,
)
from world.checks.models import CheckType
from world.checks.modifier_models import ModifierLevelBaseline
from world.checks.services import (
    collect_check_modifiers,
    compute_check_rating,
    level_opposition,
    perform_check,
    perform_check_with_modifiers,
    preview_check_difficulty,
)
from world.checks.test_helpers import force_check_outcome
from world.checks.types import CheckResult, ExtraTraitTerm
from world.classes.factories import (
    AspectFactory,
    CharacterClassFactory,
    CharacterClassLevelFactory,
    PathAspectFactory,
    PathFactory,
)
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionModifierEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition
from world.fatigue.constants import EffortLevel
from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory
from world.progression.factories import CharacterPathHistoryFactory
from world.progression.models import DevelopmentPoints, WeeklySkillUsage
from world.skills.factories import CharacterSpecializationValueFactory, SpecializationFactory
from world.skills.services import get_specialization_value, has_specialization
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckSystemSetupFactory,
    SkillTraitFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CheckOutcome, PointConversionRange, Trait, TraitType

#: What each effort adds at level 1, and at any level above it: -30, -10, 0, 20 and 40 percent of
#: a rank (#6099). A rank is 8 points wide, except the one below level 1, which is 18.
EFFORT_POINTS = {
    None: (0, 0),
    EffortLevel.VERY_LOW: (-5, -2),
    EffortLevel.LOW: (-2, -1),
    EffortLevel.MEDIUM: (0, 0),
    EffortLevel.HIGH: (2, 2),
    EffortLevel.EXTREME: (3, 3),
}
#: The efforts that teach a trait anything (docs/systems/progression.md).
REAL_EFFORT = (EffortLevel.MEDIUM, EffortLevel.HIGH, EffortLevel.EXTREME)
#: A character with no class level acts at level 1, which adds half of 18.
LEVEL_ONE_TERM = 9
#: The width of every level on this ladder.
WIDTH = 8

STATS = ("strength", "agility", "wits")
SKILLS = ("Melee", "Tactics")

ratings = st.integers(min_value=0, max_value=60)
weights = st.sampled_from([Decimal(tenths) / 100 for tenths in (25, 50, 75, 100, 150)])
FULL = Decimal(1)


def _half_up(value: Decimal) -> int:
    return int(value.to_integral_value(rounding=ROUND_HALF_UP))


#: What a roll teaches at path level 1, by effort. Less than Medium teaches nothing.
EFFORT_EARNS = {EffortLevel.MEDIUM: 10, EffortLevel.HIGH: 20, EffortLevel.EXTREME: 30}


def _tier_points(level: int) -> int:
    """The seeded tier jumps a level has reached: 24 at each of 6, 11, 16, 21 and 26."""
    return 24 * sum(level >= start for start in (6, 11, 16, 21, 26))


class _CheckWorld(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        ensure_level_ladder()
        CheckSystemSetupFactory.create()
        for trait_type in (TraitType.STAT, TraitType.SKILL):
            PointConversionRange.objects.get_or_create(
                trait_type=trait_type,
                min_value=1,
                defaults={"max_value": 100, "points_per_level": 1},
            )
        cls.trait_pks = {name: StatTraitFactory(name=name).pk for name in STATS}
        cls.trait_pks |= {name: SkillTraitFactory(name=name).pk for name in SKILLS}
        flush_cache()

    def trait(self, name: str) -> Trait:
        return Trait.objects.get(pk=self.trait_pks[name])

    def _roller(self, rated: dict[str, int], *, level: int | None = None) -> CharacterSheet:
        sheet = CharacterSheetFactory()
        for name, value in rated.items():
            if value:
                CharacterTraitValueFactory(character=sheet, trait=self.trait(name), value=value)
        if level is not None:
            CharacterClassLevelFactory(
                character=sheet,
                character_class=CharacterClassFactory(),
                level=level,
                is_primary=True,
            )
        return sheet

    def _check(self, listed: Sequence[tuple[str, Decimal]] = ()) -> CheckType:
        check_type = CheckTypeFactory()
        for name, weight in listed:
            CheckTypeTraitFactory(check_type=check_type, trait=self.trait(name), weight=weight)
        return check_type

    def _terms(self, added: Sequence[tuple[str, Decimal]]) -> list[ExtraTraitTerm]:
        return [ExtraTraitTerm(trait=self.trait(name), weight=weight) for name, weight in added]


ZERO = dict.fromkeys(STATS + SKILLS, 0)


@dataclass(frozen=True)
class Roll:
    """One roll as a player and a caller might make it."""

    rated: dict[str, int] = field(default_factory=dict)
    listed: list[tuple[str, Decimal]] = field(default_factory=list)
    added: list[tuple[str, Decimal]] = field(default_factory=list)
    level: int | None = None
    faced_as: int | None = None
    effort: str | None = None
    fatigue: int = 0
    extra: int = 0
    difficulty: int = 0

    @property
    def traits(self) -> int:
        return sum(
            int(self.rated.get(name, 0) * weight) for name, weight in self.listed + self.added
        )

    @property
    def level_term(self) -> int:
        """Half of 18 + 8 a level, which is a whole number at every level, and the tier jumps."""
        level = self.faced_as or self.level or 1
        return (18 + 8 * (level - 1)) // 2 + _tier_points(level)

    @property
    def effort_points(self) -> int:
        return EFFORT_POINTS[self.effort][min(self.faced_as or self.level or 1, 2) - 1]

    @property
    def total(self) -> int:
        return self.traits + self.level_term + self.extra + self.effort_points + self.fatigue


listed_traits = st.lists(
    st.tuples(st.sampled_from(STATS + SKILLS), weights), max_size=3, unique_by=lambda row: row[0]
)
rolls = st.builds(
    Roll,
    rated=st.fixed_dictionaries(dict.fromkeys(STATS + SKILLS, ratings)),
    listed=listed_traits,
    added=st.lists(st.tuples(st.sampled_from(SKILLS), weights), max_size=2),
    level=st.one_of(st.none(), st.integers(min_value=1, max_value=30)),
    faced_as=st.one_of(st.none(), st.integers(min_value=1, max_value=30)),
    effort=st.sampled_from(tuple(EFFORT_POINTS)),
    fatigue=st.integers(min_value=-10, max_value=0),
    extra=st.integers(min_value=-20, max_value=40),
    difficulty=st.integers(min_value=0, max_value=200),
)
#: Everything at once: a skill on the check and added to the roll, a level, an effort, a wound.
BUSY = Roll(
    rated={"strength": 20, "Melee": 30},
    listed=[("strength", FULL), ("Melee", FULL)],
    added=[("Melee", Decimal("0.5"))],
    level=5,
    effort=EffortLevel.EXTREME,
    fatigue=-3,
    extra=6,
    difficulty=25,
)
#: One stat of 30, which most of the worked examples roll.
STRONG = {"rated": {"strength": 30}, "listed": [("strength", FULL)]}


class ARollIsWhatTheRollerBrings(_CheckWorld):
    def _ready(self, roll: Roll) -> tuple[ObjectDB, CheckType, dict[str, Any]]:
        """The roller, the check, and the rest of what the caller hands ``perform_check``."""
        sheet = self._roller(roll.rated, level=roll.level)
        asked = {
            "target_difficulty": roll.difficulty,
            "extra_modifiers": roll.extra,
            "effort_level": roll.effort,
            "fatigue_penalty": roll.fatigue,
            "level_override": roll.faced_as,
            "extra_traits": self._terms(roll.added),
            # Silent, so that what one roll teaches her does not raise the next.
            "silent": True,
        }
        return sheet.character, self._check(roll.listed), asked

    def _made(self, roll: Roll) -> CheckResult:
        character, check_type, asked = self._ready(roll)
        return perform_check(character, check_type, **asked)

    @settings(max_examples=30)
    @given(roll=rolls)
    @example(roll=BUSY)
    # What a caller adds counts in full.
    @example(roll=Roll(**STRONG, extra=50))
    def test_the_total_is_every_part_once(self, roll: Roll) -> None:
        result = self._made(roll)

        self.assertEqual(result.total_points, roll.total)
        self.assertIsNotNone(result.outcome)

    def test_a_trait_adds_its_rating_at_its_weight_listed_or_added(self) -> None:
        stat = ("strength", FULL)
        for what, rated, listed, added, points in (
            ("the stat alone", {"strength": 20, "Melee": 30}, [stat], [], 20),
            ("and a skill added", {"strength": 20, "Melee": 30}, [stat], [("Melee", FULL)], 50),
            (
                "at half its weight",
                {"strength": 20, "Melee": 30},
                [stat],
                [("Melee", Decimal("0.5"))],
                35,
            ),
            # On the check and added to the roll: it counts twice.
            ("a skill listed twice", {"Melee": 30}, [("Melee", FULL)], [("Melee", FULL)], 60),
            # 0.25 of 7 is 1.75, and the part of a point is dropped.
            ("a part of a point", {"wits": 7}, [("wits", Decimal("0.25"))], [], 1),
            ("a trait nobody trained", {}, [stat], [("Melee", FULL)], 0),
        ):
            with self.subTest(what):
                roll = Roll(rated=rated, listed=listed, added=added)
                result = self._made(roll)
                self.assertEqual(result.trait_points, points)
                self.assertEqual(result.total_points, LEVEL_ONE_TERM + points)

    def test_a_condition_on_a_stat_raises_the_stat_and_the_roll(self) -> None:
        """A buff to a stat is part of the stat wherever it is read (#783)."""
        character, check_type, asked = self._ready(Roll(**STRONG))
        strengthened = ConditionTemplateFactory()
        ConditionModifierEffectFactory(
            condition=strengthened,
            modifier_target=ModifierTargetFactory(target_trait=self.trait("strength")),
            value=15,
        )
        self.assertEqual(perform_check(character, check_type, **asked).trait_points, 30)

        apply_condition(target=character, condition=strengthened)

        self.assertEqual(character.traits.get_trait_value("strength"), 45)
        self.assertEqual(perform_check(character, check_type, **asked).trait_points, 45)

    def test_a_caller_that_names_no_added_trait_adds_none(self) -> None:
        character, check_type, _ = self._ready(Roll(**STRONG))
        result = perform_check(character, check_type)
        self.assertEqual((result.trait_points, result.total_points), (30, 39))

    def test_a_level_adds_half_its_baseline(self) -> None:
        """Half of 18 at level 1 and of 50 at level 5; a level the caller names stands in."""
        for level, faced_as, points in ((1, None, 9), (5, None, 25), (None, None, 9), (11, 3, 17)):
            with self.subTest(level=level, faced_as=faced_as):
                roll = Roll(level=level, faced_as=faced_as)
                character, check_type, asked = self._ready(roll)
                result = perform_check(character, check_type, **asked)
                self.assertEqual(result.level_points, points)
                self.assertEqual(result.total_points, points)
                self.assertEqual(
                    compute_check_rating(character, check_type, level_override=faced_as), points
                )

    def test_effort_and_fatigue_move_the_total(self) -> None:
        """A roll worth 39 with no effort named: 9 for level 1 and 30 of strength."""
        for effort, fatigue, total in (
            (None, 0, 39),
            (EffortLevel.VERY_LOW, 0, 34),
            (EffortLevel.LOW, 0, 37),
            (EffortLevel.MEDIUM, 0, 39),
            (EffortLevel.HIGH, 0, 41),
            (EffortLevel.EXTREME, 0, 42),
            (None, -3, 36),
            (EffortLevel.EXTREME, -3, 39),
        ):
            with self.subTest(effort=effort, fatigue=fatigue):
                roll = Roll(**STRONG, effort=effort, fatigue=fatigue)
                self.assertEqual(self._made(roll).total_points, total)

    @settings(max_examples=30)
    @given(roll=rolls)
    @example(roll=BUSY)
    @example(roll=Roll(level=5, difficulty=25))
    def test_a_card_before_the_roll_reads_the_points_and_the_gap_it_will_have(
        self, roll: Roll
    ) -> None:
        character, check_type, asked = self._ready(roll)
        result = perform_check(character, check_type, **asked)
        terms = asked["extra_traits"]
        # A card takes the effort and the fatigue as points the caller already has.
        carried = roll.extra + roll.effort_points + roll.fatigue

        self.assertEqual(
            compute_check_rating(
                character, check_type, carried, level_override=roll.faced_as, extra_traits=terms
            ),
            result.total_points,
        )
        if roll.faced_as is None:
            preview = preview_check_difficulty(
                character, check_type, roll.difficulty, carried, extra_traits=terms
            )
            self.assertEqual(preview, result.rank_difference)

    def test_a_card_shows_how_many_ranks_she_stands_above_the_difficulty(self) -> None:
        """A rank starts at each level's baseline, 18, 26, 34 and so on, and the charts here run
        from two ranks below to two above."""
        melee_eight = ("Melee", FULL)
        for what, strength, difficulty, extra, added, gap in (
            ("strong", 60, 0, 0, [], 2),  # 69 points, rank 7
            ("even", 0, 0, 0, [], 0),
            ("weak", 5, 50, 0, [], -2),  # 14 points against rank 5
            ("weak and helped", 5, 50, 100, [], 2),  # 114 points, rank 13
            ("just short", 20, 34, 0, [], -1),  # 29 points, rank 2, against rank 3
            ("the skill she adds", 20, 34, 0, [melee_eight], 0),  # 37 points, rank 3
        ):
            with self.subTest(what):
                roll = Roll(
                    rated={"strength": strength, "Melee": 8},
                    listed=[("strength", FULL)],
                    added=added,
                )
                character, check_type, asked = self._ready(roll)
                self.assertEqual(
                    preview_check_difficulty(
                        character,
                        check_type,
                        difficulty,
                        extra,
                        extra_traits=asked["extra_traits"],
                    ),
                    gap,
                )

    @settings(max_examples=30)
    @given(roll=rolls)
    @example(roll=BUSY)
    @example(
        roll=Roll(
            rated={"strength": 20, "Melee": 30},
            listed=[("strength", FULL)],
            added=[("Melee", FULL)],
            effort=EffortLevel.MEDIUM,
        )
    )
    def test_a_forced_result_is_worth_the_same_points(self, roll: Roll) -> None:
        character, check_type, asked = self._ready(roll)
        rolled = perform_check(character, check_type, **asked)

        with force_check_outcome(CheckOutcome.objects.get(name="Success")) as captured:
            forced = perform_check(character, check_type, **asked)

        self.assertEqual(forced.trait_points, roll.traits)
        self.assertEqual(forced.total_points, roll.total)
        self.assertEqual(forced.rank_difference, rolled.rank_difference)
        self.assertEqual(captured.extra_traits, tuple(asked["extra_traits"]))

    @settings(max_examples=30)
    @given(roll=rolls)
    @example(roll=BUSY)
    # Each of these moves the result by itself, so none may be lost on the way through.
    @example(roll=Roll(**STRONG, faced_as=5))
    @example(roll=Roll(**STRONG, effort=EffortLevel.HIGH))
    @example(roll=Roll(**STRONG, fatigue=-1))
    @example(roll=Roll(**STRONG, difficulty=42))
    @example(roll=Roll(**STRONG, extra=3))
    def test_somebody_who_carries_nothing_rolls_the_same_through_the_gathering_seam(
        self, roll: Roll
    ) -> None:
        character, check_type, asked = self._ready(roll)
        plain = perform_check(character, check_type, **asked)

        gathered = perform_check_with_modifiers(character, check_type, **asked)

        self.assertEqual(gathered.total_points, roll.total)
        self.assertEqual(gathered.rank_difference, plain.rank_difference)

    @settings(max_examples=30)
    @given(
        skill=ratings,
        spec=st.integers(min_value=0, max_value=60),
        weight=weights,
        listed=st.booleans(),
        picked=st.booleans(),
        asked=st.integers(min_value=1, max_value=60),
    )
    @example(skill=30, spec=30, weight=FULL, listed=True, picked=True, asked=30)
    @example(skill=30, spec=9, weight=FULL, listed=False, picked=True, asked=10)
    @example(skill=30, spec=10, weight=FULL, listed=False, picked=False, asked=10)
    @example(skill=30, spec=0, weight=FULL, listed=True, picked=True, asked=1)
    @example(skill=0, spec=30, weight=FULL, listed=True, picked=False, asked=10)
    @example(skill=0, spec=30, weight=FULL, listed=False, picked=True, asked=10)
    @example(skill=0, spec=30, weight=FULL, listed=False, picked=False, asked=10)
    @example(skill=0, spec=10, weight=FULL, listed=True, picked=False, asked=20)
    @example(skill=0, spec=20, weight=FULL, listed=True, picked=False, asked=20)
    def test_a_specialization_adds_its_own_rating_once(  # noqa: PLR0913 - one per drawn fact
        self, skill: int, spec: int, weight: Decimal, listed: bool, picked: bool, asked: int
    ) -> None:
        sheet = self._roller({"Melee": skill})
        specialization = SpecializationFactory(parent_skill=self.trait("Melee"))
        if spec:
            CharacterSpecializationValueFactory(
                character=sheet, specialization=specialization, value=spec
            )
        check_type = self._check([("Melee", FULL)])
        if listed:
            CheckTypeSpecializationFactory(
                check_type=check_type, specialization=specialization, weight=weight
            )

        # A row staff weighted counts at that weight; one picked for the roll counts in full.
        points = int(spec * weight) if listed else spec if picked else 0
        for roll in (perform_check, perform_check_with_modifiers):
            result = roll(
                sheet.character, check_type, specialization=specialization if picked else None
            )
            self.assertEqual(result.specialization_points, points)
            self.assertEqual(result.total_points, LEVEL_ONE_TERM + skill + points)
        self.assertEqual(get_specialization_value(sheet.character, specialization), spec)
        # The gate on specialization-only options: 10 unless the option asks for another number.
        self.assertEqual(has_specialization(sheet.character, specialization), spec >= 10)
        self.assertEqual(
            has_specialization(sheet.character, specialization, minimum_value=asked), spec >= asked
        )


#: A stat a situation puts in place of the roll's own: by name, or as tenths of strength.
situations = st.one_of(
    st.none(),
    st.sampled_from(("strength", "agility", "<a stat she lacks>")),
    st.integers(min_value=0, max_value=10),
)


class ASituationCanChangeTheStat(_CheckWorld):
    @settings(max_examples=30)
    @given(
        rated=st.fixed_dictionaries(dict.fromkeys(STATS + SKILLS, ratings)),
        listed=listed_traits,
        added=st.lists(
            st.tuples(st.sampled_from(("wits", "Tactics")), weights),
            max_size=2,
            unique_by=lambda row: row[0],
        ),
        situation=situations,
    )
    # An even blend of strength 10 and agility 4 is 7; none of strength is agility, not "no change".
    @example(
        rated=ZERO | {"strength": 10, "agility": 4},
        listed=[("strength", FULL)],
        added=[],
        situation=5,
    )
    @example(
        rated=ZERO | {"strength": 10, "agility": 4},
        listed=[("strength", FULL)],
        added=[],
        situation=0,
    )
    @example(
        rated=ZERO | {"strength": 7, "agility": 3},
        listed=[("strength", FULL)],
        added=[],
        situation=10,
    )
    @example(
        rated=ZERO | {"strength": 7, "agility": 3},
        listed=[("strength", FULL)],
        added=[],
        situation="strength",
    )
    # The same blend with agility 8 is 9: agility is in it.
    @example(
        rated=ZERO | {"strength": 10, "agility": 8},
        listed=[("strength", FULL)],
        added=[],
        situation=5,
    )
    # No situation, and a stat she never had, which is worth nothing: the skill still counts.
    @example(
        rated=ZERO | {"strength": 30, "Melee": 20},
        listed=[("strength", FULL), ("Melee", FULL)],
        added=[],
        situation=None,
    )
    @example(
        rated=ZERO | {"strength": 30, "Melee": 20},
        listed=[("strength", FULL), ("Melee", FULL)],
        added=[],
        situation="<a stat she lacks>",
    )
    @example(
        rated=ZERO | {"strength": 50, "agility": 20, "Melee": 30},
        listed=[("strength", FULL), ("Melee", FULL)],
        added=[],
        situation="agility",
    )
    @example(
        rated=ZERO | {"strength": 50, "agility": 20, "Melee": 30},
        listed=[("strength", Decimal("0.5")), ("Melee", FULL)],
        added=[],
        situation="agility",
    )
    # The roll's one stat may be one the caller added, or it may have none at all.
    @example(
        rated=ZERO | {"wits": 30, "agility": 20, "Melee": 30},
        listed=[("Melee", FULL)],
        added=[("wits", Decimal("0.5"))],
        situation="agility",
    )
    @example(rated=ZERO | {"agility": 20}, listed=[], added=[], situation="agility")
    @example(
        rated=ZERO | {"strength": 30, "wits": 30, "agility": 5, "Melee": 20},
        listed=[("strength", FULL), ("wits", FULL), ("Melee", FULL)],
        added=[],
        situation="agility",
    )
    def test_the_situations_stat_replaces_the_one_stat_at_its_weight(
        self,
        rated: dict[str, int],
        listed: list[tuple[str, Decimal]],
        added: list[tuple[str, Decimal]],
        situation: str | int | None,
    ) -> None:
        sheet = self._roller(rated)
        rows = listed + added
        stats = [weight for name, weight in rows if name in STATS]
        expected = sum(int(rated[name] * weight) for name, weight in rows)
        ignored = situation is not None and len(stats) > 1
        if situation is not None and not ignored:
            if isinstance(situation, int):
                tenths = rated["strength"] * situation + rated["agility"] * (10 - situation)
                value = Decimal(tenths) / 10
            else:
                value = Decimal(rated.get(situation, 0))
            expected = int(value * (stats[0] if stats else FULL)) + sum(
                int(rated[name] * weight) for name, weight in rows if name in SKILLS
            )
        check_type = self._check(listed)
        terms = self._terms(added)

        def trait_points() -> int:
            return perform_check_with_modifiers(
                sheet.character, check_type, stat_override=situation, extra_traits=terms
            ).trait_points

        if ignored:
            # Two stats: replacing one would lose the other, so staff are warned in the log.
            with self.assertLogs("world.checks.services", level="WARNING") as logged:
                self.assertEqual(trait_points(), expected)
            self.assertIn("override ignored", "\n".join(logged.output))
        else:
            self.assertEqual(trait_points(), expected)
            self.assertEqual(
                compute_check_rating(
                    sheet.character, check_type, stat_override=situation, extra_traits=terms
                ),
                LEVEL_ONE_TERM + expected,
            )


matches = st.lists(
    st.tuples(
        st.integers(min_value=0, max_value=3),
        st.sampled_from([Decimal(tenths) / 100 for tenths in (0, 35, 50, 100, 150)]),
    ),
    max_size=4,
)


class APathsBestAspectCountsAndTheRestAreAveraged(_CheckWorld):
    """An Aspect is drawn as its weight on the Path and its weight on the check."""

    @staticmethod
    def _bonus(aspects: list[tuple[int, Decimal]]) -> int:
        shares = sorted(on_path * on_check * WIDTH for on_path, on_check in aspects)
        shares = [share for share in shares if share]
        best = shares.pop() if shares else Decimal(0)
        return _half_up(best + (sum(shares) / len(shares) if shares else 0))

    def _walker(
        self, aspects: list[tuple[int, Decimal]], level: int
    ) -> tuple[CharacterSheet, CheckType]:
        path, check_type = PathFactory(), CheckTypeFactory()
        # Her Path always has an Aspect the check does not list, and it never counts.
        PathAspectFactory(character_path=path, aspect=AspectFactory(), weight=3)
        for on_path, on_check in aspects:
            aspect = AspectFactory()
            CheckTypeAspectFactory(check_type=check_type, aspect=aspect, weight=on_check)
            if on_path:
                PathAspectFactory(character_path=path, aspect=aspect, weight=on_path)
        walker = self._roller({}, level=level)
        CharacterPathHistoryFactory(character=walker, path=path)
        return walker, check_type

    @settings(max_examples=30)
    @given(aspects=matches, level=st.integers(min_value=1, max_value=29))
    # 16 in full and the average of 4 and 8; the unweighted and the worthless are left out (#4775).
    @example(
        aspects=[(2, FULL), (1, Decimal("0.5")), (1, FULL), (0, FULL)],
        level=3,
    )
    @example(aspects=[(2, FULL), (1, Decimal(0))], level=3)
    # Two matches are both counted: 16 and 4.
    @example(aspects=[(2, FULL), (1, Decimal("0.5"))], level=3)
    # 0.35 of 8 is 2.8, which rounds up to 3.
    @example(aspects=[(1, Decimal("0.35"))], level=3)
    @example(aspects=[], level=3)
    @example(aspects=[(0, FULL)], level=3)
    def test_the_roller_reads_her_path(
        self, aspects: list[tuple[int, Decimal]], level: int
    ) -> None:
        walker, check_type = self._walker(aspects, level)

        result = perform_check(walker.character, check_type)

        self.assertEqual(result.aspect_bonus, self._bonus(aspects))
        self.assertEqual(
            result.total_points,
            (18 + WIDTH * (level - 1)) // 2 + _tier_points(level) + self._bonus(aspects),
        )

    def test_nobody_without_a_path_or_a_level_has_a_matching_aspect(self) -> None:
        walker, check_type = self._walker([(2, FULL)], 3)
        pathless = self._roller({}, level=3)

        self.assertEqual(perform_check(walker.character, check_type).aspect_bonus, 16)
        self.assertEqual(perform_check(pathless.character, check_type).aspect_bonus, 0)
        self.assertEqual(perform_check(CharacterFactory(), check_type).aspect_bonus, 0)
        self.assertEqual(
            perform_check(walker.character, check_type, level_override=0).aspect_bonus, 0
        )

    def test_a_match_is_as_wide_as_her_own_level(self) -> None:
        """Level 2 starts at 33 on this ladder, so level 1 is 15 points wide and level 3 is 8."""
        row = ModifierLevelBaseline.objects.get(lane=ModifierLane.CHECK, level=2)
        row.baseline = 33
        row.save()
        for level, width in ((1, 15), (3, 8)):
            with self.subTest(level=level):
                walker, check_type = self._walker([(2, Decimal("0.5"))], level)
                self.assertEqual(perform_check(walker.character, check_type).aspect_bonus, width)
                self.assertEqual(
                    level_opposition(check_type, level=level, character=walker.character)
                    - level_opposition(check_type, level=level),
                    width,
                )

    @settings(max_examples=30)
    @given(aspects=matches, level=st.integers(min_value=1, max_value=29))
    # Level 11 is 98 points and two tier jumps, 146; two weights of an Aspect are two levels'
    # width more.
    @example(aspects=[(2, FULL)], level=11)
    @example(aspects=[(1, FULL)], level=5)
    def test_the_one_she_faces_is_protected_by_his_own_path(
        self, aspects: list[tuple[int, Decimal]], level: int
    ) -> None:
        walker, check_type = self._walker(aspects, level)
        strength = 18 + WIDTH * (level - 1) + _tier_points(level)

        self.assertEqual(level_opposition(check_type, level=level), strength)
        self.assertEqual(
            level_opposition(check_type, level=level, character=walker.character),
            strength + self._bonus(aspects),
        )


def _capability_points(gained: int, innate: bool) -> int:
    """What ``gained`` points on a capability are worth to a level 1 character's check.

    The points turn into levels from 0 up (18 to the first level, 8 to each one after), a
    capability never stands below level 0, and the levels turn back into points from level 1.
    """
    if gained < 0:
        # Down from level 1 is the first step, 18 points wide, and it stops at level 0.
        return max(-18, gained) if innate else 0
    risen = Decimal(gained) / 18 if gained < 18 else 1 + Decimal(gained - 18) / 8
    return _half_up(risen * WIDTH)


linked = st.lists(
    st.tuples(
        st.one_of(st.integers(-40, 17), st.integers(18, 200)),
        st.sampled_from([Decimal(tenths) / 10 for tenths in (5, 9, 10, 20, 60)]),
        st.booleans(),
    ),
    max_size=3,
)


class ACapabilityCountsForWhatItIsAboveItsInnateLevel(_CheckWorld):
    def _linked_check(
        self,
        sheet: CharacterSheet,
        rows: list[tuple[int, Decimal, bool]],
        name: str = "capability",
    ) -> CheckType:
        check_type = CheckTypeFactory()
        for index, (gained, weight, innate) in enumerate(rows):
            capability = CapabilityTypeFactory(
                name=f"<{name} {index}>", innate_level_tenths=10 if innate else 0
            )
            if gained:
                CharacterModifierFactory(
                    character=sheet,
                    target=ModifierTargetFactory(target_capability=capability),
                    value=gained,
                )
            CheckTypeCapabilityModifierFactory(
                check_type=check_type, capability=capability, weight=weight
            )
        return check_type

    def test_a_linked_capability_adds_its_points_at_the_checks_weight(self) -> None:
        """The arithmetic is on ``_capability_points``; here are the numbers it comes to."""
        for what, row, points in (
            ("5 above her innate level is 2.2 points", (5, Decimal(2), True), 4),
            ("and the same with no innate level", (5, Decimal(2), False), 4),
            # 12 points are 5.3, and half of 5 loses its half.
            ("a part of a point is dropped", (12, Decimal("0.5"), False), 2),
            ("unimpaired", (0, Decimal(2), True), 0),
            ("impaired", (-5, Decimal(2), True), -10),
            ("a sense blocked down to level 0", (-100, Decimal(6), True), -108),
            ("far past any mortal", (195, FULL, True), 185),
        ):
            with self.subTest(what):
                sheet = self._roller({})
                result = perform_check(sheet.character, self._linked_check(sheet, [row], what))
                self.assertEqual(result.capability_points, points)
                self.assertEqual(result.total_points, LEVEL_ONE_TERM + points)

    @settings(max_examples=30)
    @given(rows=linked)
    # A sum below zero loses its part of a point too.
    @example(rows=[(3, Decimal("0.5"), True), (-2, Decimal("0.5"), True)])
    @example(rows=[(5, Decimal(2), True)])
    @example(
        rows=[(3, Decimal("0.9"), False), (3, Decimal("0.5"), False), (3, Decimal("0.5"), False)]
    )
    def test_the_breakdown_adds_up_to_what_the_roll_counted(
        self, rows: list[tuple[int, Decimal, bool]]
    ) -> None:
        sheet = self._roller({})
        check_type = self._linked_check(sheet, rows)
        shares = [weight * _capability_points(gained, innate) for gained, weight, innate in rows]
        points = int(sum(shares))  # the part of a point is dropped once, from the sum

        self.assertEqual(perform_check(sheet.character, check_type).capability_points, points)
        breakdown = collect_check_modifiers(sheet, check_type)
        named = {row.source_label: row.value for row in breakdown.contributions}
        self.assertEqual(
            {row.source_kind for row in breakdown.contributions},
            {ModifierSourceKind.CAPABILITY} if named else set(),
        )
        self.assertEqual(sum(named.values()), points)
        for index, share in enumerate(shares):
            self.assertLess(abs(named.pop(f"Capability: <capability {index}>", 0) - share), 1)
        self.assertEqual(named, {})

    def test_a_point_made_of_parts_goes_to_the_largest_part_and_the_first_by_name(self) -> None:
        """No part is lost to rounding on its own (#2505)."""
        half, most = Decimal("0.5"), Decimal("0.9")
        for what, parts, holder in (
            ("a tie", (half, half), 0),
            ("the first is the largest", (most, half, half), 0),
            ("the last is the largest", (half, most), 1),
        ):
            with self.subTest(what):
                sheet = self._roller({})
                rows = [(3, weight, False) for weight in parts]
                check_type = self._linked_check(sheet, rows, what)

                [row] = collect_check_modifiers(sheet, check_type).contributions
                self.assertEqual(
                    (row.source_label, row.value), (f"Capability: <{what} {holder}>", 1)
                )
                self.assertEqual(perform_check(sheet.character, check_type).capability_points, 1)

    @settings(max_examples=30)
    @given(rows=linked, rollmod=st.integers(min_value=-5, max_value=5))
    # Worth 4, and a loss of 10; a staff roll modifier moves the die and no points.
    @example(rows=[(5, Decimal(2), True)], rollmod=0)
    @example(rows=[(-5, Decimal(2), True)], rollmod=0)
    @example(rows=[(5, Decimal(2), True)], rollmod=3)
    def test_what_the_roll_counts_itself_is_recorded_and_never_added_again(
        self, rows: list[tuple[int, Decimal, bool]], rollmod: int
    ) -> None:
        """Counted once, whichever seam the roll is made through (#4453)."""
        sheet = self._roller({})
        sheet.rollmod = rollmod
        sheet.save(update_fields=["rollmod"])
        check_type = self._linked_check(sheet, rows)
        points = int(
            sum(weight * _capability_points(gained, innate) for gained, weight, innate in rows)
        )

        for roll in (perform_check, perform_check_with_modifiers):
            result = roll(sheet.character, check_type)
            self.assertEqual(result.total_points, LEVEL_ONE_TERM + points)
        breakdown = collect_check_modifiers(sheet, check_type)
        self.assertEqual(breakdown.total, points + rollmod)
        self.assertEqual(breakdown.extra_modifiers_total, 0)

    @settings(max_examples=30)
    @given(innate_tenths=st.integers(min_value=1, max_value=32767), gained=st.integers(0, 200))
    @example(innate_tenths=32767, gained=0)
    @example(innate_tenths=10, gained=195)
    def test_a_capability_no_staff_linked_moves_nothing(
        self, innate_tenths: int, gained: int
    ) -> None:
        sheet = self._roller({})
        capability = CapabilityTypeFactory(name="<unlinked>", innate_level_tenths=innate_tenths)
        CharacterModifierFactory(
            character=sheet,
            target=ModifierTargetFactory(target_capability=capability),
            value=gained,
        )
        check_type = CheckTypeFactory()

        result = perform_check_with_modifiers(sheet.character, check_type)

        self.assertEqual(result.capability_points, 0)
        self.assertEqual(result.total_points, LEVEL_ONE_TERM)
        self.assertEqual(collect_check_modifiers(sheet, check_type).contributions, [])

    def test_somebody_with_no_sheet_has_no_capability(self) -> None:
        bystander = CharacterFactory()
        check_type = CheckTypeFactory()
        CheckTypeCapabilityModifierFactory(
            check_type=check_type,
            capability=CapabilityTypeFactory(name="<linked>", innate_level_tenths=10),
        )
        self.assertEqual(perform_check(bystander, check_type).capability_points, 0)


class ARollDevelopsWhatItUsed(_CheckWorld):
    @settings(max_examples=30)
    @given(
        listed=listed_traits,
        added=st.lists(st.tuples(st.sampled_from(SKILLS), weights), max_size=2),
        effort=st.sampled_from(tuple(EFFORT_POINTS)),
        level=st.integers(min_value=1, max_value=12),
        times=st.integers(min_value=1, max_value=3),
        forced=st.booleans(),
        silent=st.booleans(),
    )
    # A skill on the check and added to the roll is one use.
    @example(
        listed=[("Melee", FULL)],
        added=[("Melee", FULL)],
        effort=EffortLevel.MEDIUM,
        level=1,
        times=2,
        forced=False,
        silent=False,
    )
    @example(
        listed=[("Melee", FULL)],
        added=[],
        effort=EffortLevel.HIGH,
        level=1,
        times=1,
        forced=True,
        silent=False,
    )
    # A skill the caller added learns like the stat beside it, and neither without an effort.
    @example(
        listed=[("strength", FULL)],
        added=[("Tactics", FULL)],
        effort=EffortLevel.MEDIUM,
        level=1,
        times=1,
        forced=False,
        silent=False,
    )
    @example(
        listed=[("strength", FULL)],
        added=[("Tactics", FULL)],
        effort=None,
        level=1,
        times=1,
        forced=False,
        silent=False,
    )
    @example(
        listed=[("Melee", FULL)],
        added=[],
        effort=EffortLevel.HIGH,
        level=1,
        times=1,
        forced=False,
        silent=True,
    )
    def test_each_trait_it_used_once_a_roll_when_the_effort_was_real(  # noqa: PLR0913
        self,
        listed: list[tuple[str, Decimal]],
        added: list[tuple[str, Decimal]],
        effort: str | None,
        level: int,
        times: int,
        forced: bool,
        silent: bool,
    ) -> None:
        sheet = self._roller({}, level=level)
        check_type = self._check(listed)
        success = CheckOutcome.objects.get(name="Success")

        for _ in range(times):
            if forced:
                with force_check_outcome(success):
                    perform_check(
                        sheet.character,
                        check_type,
                        effort_level=effort,
                        extra_traits=self._terms(added),
                        silent=silent,
                    )
            else:
                perform_check(
                    sheet.character,
                    check_type,
                    effort_level=effort,
                    extra_traits=self._terms(added),
                    silent=silent,
                )

        used = {name for name, _ in listed + added}
        taught = used if effort in REAL_EFFORT and not silent else set()
        # The published table: the effort's points, once more for every two path levels.
        pay = times * EFFORT_EARNS[effort] * (1 + level // 2) if taught else 0
        week = WeeklySkillUsage.objects.filter(character_sheet=sheet).values_list(
            "trait__name", "check_count", "points_earned"
        )
        self.assertEqual(set(week), {(name, times, pay) for name in taught})
        self.assertEqual(len(week), len(taught), "one row a week for a trait")
        earned = DevelopmentPoints.objects.filter(character_sheet=sheet).values_list(
            "trait__name", "total_earned"
        )
        self.assertEqual({name for name, _ in earned}, taught)
        if pay <= 60:  # past that a rating may stop at the end of its band
            self.assertEqual(set(earned), {(name, pay) for name in taught})

    def test_somebody_with_no_sheet_rolls_and_learns_nothing(self) -> None:
        check_type = self._check([("Melee", FULL)])
        result = perform_check(CharacterFactory(), check_type, effort_level=EffortLevel.MEDIUM)
        self.assertIsNotNone(result.outcome)
        self.assertFalse(WeeklySkillUsage.objects.exists())
        self.assertFalse(DevelopmentPoints.objects.exists())
