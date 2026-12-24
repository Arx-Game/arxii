"""Fuzz: the points a character brings to a roll (#1688, #2505, #2707, #2757, #3039, #4450, #5093).

The rules, from ``docs/systems/checks.md`` ("Resolution Pipeline"), ADR-4775 and the docstrings of
``perform_check``:

- a stat or a skill the check lists adds its rating times its weight, a part of a point dropped,
  and a skill the caller adds to one roll counts the same way;
- a specialization adds its own rating on top of its skill, whether the check lists it or the
  roller picks it for this roll, once, and one nobody trained adds nothing;
- a level adds half of its baseline to every roll;
- a situation can put another stat in place of the roll's one stat, at that stat's weight; a blend
  is so many tenths of strength and the rest agility; a roll with two stats keeps them both;
- the best matching Aspect of the roller's Path counts in full, plus the average of the others;
- a capability adds the points it stands above or below its innate level, only on a check staff
  linked it to, and once;
- a card before the roll and a roll whose result is forced read the same points;
- a roll made with real effort develops each trait it used once.

Ratings convert to points one for one here, and the ladder is the standard one: 18 points at level
1 and 8 more each level. The seeded rows live once in ``setUpTestData``; each example builds its own
character and check, since a character's traits are cached on the character.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.constants import ModifierSourceKind
from world.checks.factories import (
    CheckTypeAspectFactory,
    CheckTypeCapabilityModifierFactory,
    CheckTypeFactory,
    CheckTypeSpecializationFactory,
    CheckTypeTraitFactory,
)
from world.checks.models import CheckType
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
from world.conditions.factories import CapabilityTypeFactory
from world.fatigue.constants import EffortLevel
from world.fatigue.models import EffortCheckModifier
from world.mechanics.factories import CharacterModifierFactory, ModifierTargetFactory
from world.progression.factories import CharacterPathHistoryFactory
from world.progression.models import DevelopmentPoints, WeeklySkillUsage
from world.skills.factories import CharacterSpecializationValueFactory, SpecializationFactory
from world.skills.services import has_specialization
from world.traits.factories import (
    CharacterTraitValueFactory,
    CheckSystemSetupFactory,
    SkillTraitFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CheckOutcome, PointConversionRange, Trait, TraitType

#: What the effort rows add to a roll here.
EFFORT_POINTS = {
    None: 0,
    EffortLevel.VERY_LOW: -3,
    EffortLevel.LOW: -1,
    EffortLevel.MEDIUM: 0,
    EffortLevel.HIGH: 2,
    EffortLevel.EXTREME: 4,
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
        for effort, points in EFFORT_POINTS.items():
            if effort is not None:
                EffortCheckModifier.objects.update_or_create(
                    effort_level=effort, defaults={"modifier_value": points}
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


@dataclass(frozen=True)
class Roll:
    """One roll as a player and a caller might make it."""

    rated: dict[str, int]
    listed: list[tuple[str, Decimal]]
    added: list[tuple[str, Decimal]]
    level: int | None
    faced_as: int | None
    effort: str | None
    fatigue: int
    extra: int
    difficulty: int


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
ZERO = dict.fromkeys(STATS + SKILLS, 0)


class ARollIsWhatTheRollerBrings(_CheckWorld):
    @given(roll=rolls)
    # A skill both on the check and added to the roll counts twice.
    @example(
        roll=Roll(
            ZERO | {"strength": 20, "Melee": 30},
            [("strength", FULL), ("Melee", FULL)],
            [("Melee", Decimal("0.5"))],
            5,
            None,
            EffortLevel.EXTREME,
            -3,
            0,
            25,
        )
    )
    # A weight that leaves part of a point: 0.25 of 7 is 1.75, and 1 counts.
    @example(
        roll=Roll(ZERO | {"wits": 7}, [("wits", Decimal("0.25"))], [], None, None, None, 0, 0, 0)
    )
    # A level the caller names stands in for her own.
    @example(roll=Roll(ZERO, [], [], 11, 3, None, 0, 0, 0))
    def test_the_total_is_its_parts_and_the_card_the_rating_and_a_forced_roll_agree(
        self, roll: Roll
    ) -> None:
        sheet = self._roller(roll.rated, level=roll.level)
        character = sheet.character
        check_type = self._check(roll.listed)
        terms = self._terms(roll.added)
        traits = sum(int(roll.rated[name] * weight) for name, weight in roll.listed + roll.added)
        # Half of 18 + 8 a level is a whole number at every level.
        level_term = (18 + 8 * ((roll.faced_as or roll.level or 1) - 1)) // 2
        fixed = EFFORT_POINTS[roll.effort] + roll.fatigue

        def rolled() -> CheckResult:
            # Silent, so that what one roll teaches her does not raise the next.
            return perform_check(
                character,
                check_type,
                roll.difficulty,
                roll.extra,
                effort_level=roll.effort,
                fatigue_penalty=roll.fatigue,
                level_override=roll.faced_as,
                extra_traits=terms,
                silent=True,
            )

        result = rolled()

        self.assertEqual(result.trait_points, traits)
        self.assertEqual(result.level_points, level_term)
        self.assertEqual(result.total_points, traits + level_term + roll.extra + fixed)
        self.assertIsNotNone(result.outcome)
        # A result forced for a test, or a roll made through the gathering seam by somebody who
        # carries nothing, is worth the same.
        with force_check_outcome(CheckOutcome.objects.get(name="Success")):
            forced = rolled()
        self.assertEqual(forced.total_points, result.total_points)
        self.assertEqual(forced.rank_difference, result.rank_difference)
        gathered = perform_check_with_modifiers(
            character,
            check_type,
            target_difficulty=roll.difficulty,
            extra_modifiers=roll.extra,
            effort_level=roll.effort,
            fatigue_penalty=roll.fatigue,
            level_override=roll.faced_as,
            extra_traits=terms,
            silent=True,
        )
        self.assertEqual(gathered.total_points, result.total_points)
        self.assertEqual(gathered.rank_difference, result.rank_difference)
        # Before the roll: the same points, with the same gap to the same difficulty.
        self.assertEqual(
            compute_check_rating(
                character,
                check_type,
                roll.extra + fixed,
                level_override=roll.faced_as,
                extra_traits=terms,
            ),
            result.total_points,
        )
        if roll.faced_as is None:
            preview = preview_check_difficulty(
                character, check_type, roll.difficulty, roll.extra + fixed, extra_traits=terms
            )
            self.assertEqual(preview, result.rank_difference)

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
        rated=ZERO | {"strength": 30, "wits": 30, "agility": 5},
        listed=[("strength", FULL), ("wits", FULL)],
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


class APathsBestAspectCountsAndTheRestAreAveraged(_CheckWorld):
    @given(
        aspects=st.lists(
            st.tuples(
                st.integers(min_value=0, max_value=3),
                st.sampled_from([Decimal(tenths) / 100 for tenths in (0, 35, 50, 100, 150)]),
            ),
            max_size=4,
        ),
        level=st.integers(min_value=1, max_value=29),
    )
    # 16 in full and the average of 4 and 8; the unweighted and the worthless are left out (#4775).
    @example(
        aspects=[(2, FULL), (1, Decimal("0.5")), (1, FULL), (0, FULL)],
        level=3,
    )
    @example(aspects=[(2, FULL), (1, Decimal(0))], level=3)
    # 0.35 of 8 is 2.8, which rounds up to 3.
    @example(aspects=[(1, Decimal("0.35"))], level=3)
    @example(aspects=[], level=3)
    def test_the_roller_and_the_one_she_faces_read_it_alike(
        self, aspects: list[tuple[int, Decimal]], level: int
    ) -> None:
        path = PathFactory()
        check_type = CheckTypeFactory()
        for on_path, on_check in aspects:
            aspect = AspectFactory()
            CheckTypeAspectFactory(check_type=check_type, aspect=aspect, weight=on_check)
            if on_path:
                PathAspectFactory(character_path=path, aspect=aspect, weight=on_path)
        shares = sorted(on_path * on_check * WIDTH for on_path, on_check in aspects)
        shares = [share for share in shares if share]
        best = shares.pop() if shares else Decimal(0)
        bonus = _half_up(best + (sum(shares) / len(shares) if shares else 0))
        walker = self._roller({}, level=level)
        CharacterPathHistoryFactory(character=walker, path=path)

        self.assertEqual(perform_check(walker.character, check_type).aspect_bonus, bonus)
        # Her wheelhouse protects her as well, sized at the level she is faced at.
        strength = 18 + 8 * (level - 1)
        self.assertEqual(level_opposition(check_type, level=level), strength)
        self.assertEqual(
            level_opposition(check_type, level=level, character=walker.character),
            strength + bonus,
        )
        # No Path, and no level, no Aspect.
        pathless = self._roller({}, level=level)
        self.assertEqual(perform_check(pathless.character, check_type).aspect_bonus, 0)
        self.assertEqual(
            perform_check(walker.character, check_type, level_override=0).aspect_bonus, 0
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
        self, sheet: CharacterSheet, rows: list[tuple[int, Decimal, bool]]
    ) -> CheckType:
        check_type = CheckTypeFactory()
        for index, (gained, weight, innate) in enumerate(rows):
            capability = CapabilityTypeFactory(
                name=f"<capability {index}>", innate_level_tenths=10 if innate else 0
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

    @given(rows=linked)
    # Unimpaired adds nothing; a blocked sense costs its whole level at the check's weight.
    @example(rows=[(0, Decimal(2), True)])
    @example(rows=[(-100, Decimal(6), True)])
    @example(rows=[(5, Decimal(2), True)])
    @example(rows=[(-5, Decimal(2), True)])
    @example(rows=[(195, Decimal(1), True)])
    # 2.5 loses its half, and so does a sum below zero.
    @example(rows=[(12, Decimal("0.5"), False)])
    @example(rows=[(3, Decimal("0.5"), True), (-2, Decimal("0.5"), True)])
    @example(
        rows=[(3, Decimal("0.9"), False), (3, Decimal("0.5"), False), (3, Decimal("0.5"), False)]
    )
    def test_it_is_counted_once_and_the_breakdown_adds_up_to_it(
        self, rows: list[tuple[int, Decimal, bool]]
    ) -> None:
        sheet = self._roller({})
        check_type = self._linked_check(sheet, rows)
        shares = [weight * _capability_points(gained, innate) for gained, weight, innate in rows]
        points = int(sum(shares))  # the part of a point is dropped once, from the sum

        plain = perform_check(sheet.character, check_type)
        gathered = perform_check_with_modifiers(sheet.character, check_type)

        self.assertEqual(plain.capability_points, points)
        self.assertEqual(plain.total_points, LEVEL_ONE_TERM + points)
        self.assertEqual(gathered.total_points, LEVEL_ONE_TERM + points, "counted once (#4453)")

        breakdown = collect_check_modifiers(sheet, check_type)
        named = {row.source_label: row.value for row in breakdown.contributions}
        self.assertEqual(
            {row.source_kind for row in breakdown.contributions},
            {ModifierSourceKind.CAPABILITY} if named else set(),
        )
        self.assertEqual(sum(named.values()), points)
        self.assertEqual(breakdown.extra_modifiers_total, 0)
        for index, share in enumerate(shares):
            self.assertLess(abs(named.pop(f"Capability: <capability {index}>", 0) - share), 1)
        self.assertEqual(named, {})

    def test_two_halves_make_one_point_and_the_first_by_name_holds_it(self) -> None:
        """Neither half is lost to rounding on its own (#2505)."""
        sheet = self._roller({})
        check_type = self._linked_check(sheet, [(3, Decimal("0.5"), False)] * 2)

        [row] = collect_check_modifiers(sheet, check_type).contributions
        self.assertEqual((row.source_label, row.value), ("Capability: <capability 0>", 1))
        self.assertEqual(perform_check(sheet.character, check_type).capability_points, 1)

    @given(innate_tenths=st.integers(min_value=1, max_value=32767), gained=st.integers(0, 200))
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
        self.assertEqual(
            perform_check_with_modifiers(sheet.character, CheckTypeFactory()).total_points,
            LEVEL_ONE_TERM,
        )

    def test_somebody_with_no_sheet_has_no_capability(self) -> None:
        bystander = CharacterFactory()
        check_type = CheckTypeFactory()
        CheckTypeCapabilityModifierFactory(
            check_type=check_type,
            capability=CapabilityTypeFactory(name="<linked>", innate_level_tenths=10),
        )
        self.assertEqual(perform_check(bystander, check_type).capability_points, 0)


class ARollDevelopsWhatItUsed(_CheckWorld):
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
