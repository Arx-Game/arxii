"""Fuzz: what development costs, what a roll with effort earns, and the weekly rust.

The rules come from the text beside the services, not from what they return:

- The curve (#5093, ``world/progression/services/dev_cost.py``): a value sits in the band of its
  tens. "A band costs base_cost x (growth_percent / 100) ^ (band - start_level)", a band at or
  below the start costs the base, "every one of the band's ten steps costs a tenth of that",
  never less than 1. The shipped numbers are a start of 1, a base of 100 and a growth of 150,
  so the bands cost 100, 150, 225, 338, 506 and 759 (half to even), and a step 10, 15, 22, 33,
  50 and 75. Nothing is paid for a value at or below 10, where character creation starts.
- Development from use: a medium effort earns 10, high 20, extreme 30 and anything less nothing,
  times one more for every two path levels (``world/progression/constants.py``); each trait the
  check rolls earns it once a roll, a trait added at the call included (#4450).
- One ledger (#5010, ``docs/systems/skills.md``): points "pay off rust before they count toward a
  level"; a skill parks at 19, 29, 39 and 49, and what is left over there dissipates; a skill set
  directly counts from where it is and keeps its progress, and one lowered does not climb back.
- One weekly rust pass (#5010): "path level + 5" of debt to every trait above 10 that was neither
  used nor trained in the ended week; "outstanding debt never exceeds the current level's cost";
  only characters in active play rust, and languages never do.

``STEPS`` and ``Climb`` below restate those sentences as a bar that fills and never call the
code's own curve.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from django.test import TestCase
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.character_sheets.types import ActivityState
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.types import ExtraTraitTerm
from world.classes.factories import CharacterClassLevelFactory
from world.fatigue.constants import EffortLevel
from world.game_clock.week_services import get_current_game_week
from world.magic.constants import TargetKind
from world.magic.factories import ThreadPullCostFactory
from world.magic.models import ThreadPullCost
from world.magic.services.threads import get_imbue_cost_multiplier
from world.progression.models import (
    DevelopmentCostConfig,
    DevelopmentTransaction,
    WeeklySkillUsage,
)
from world.progression.models.rewards import DevelopmentPoints
from world.progression.services import award_development_points
from world.progression.services.dev_cost import (
    cumulative_dp_for_level,
    dp_cost_for_band,
    dp_cost_for_step,
)
from world.progression.services.skill_development import (
    apply_skill_rust,
    award_check_development,
    calculate_check_dev_points,
    process_weekly_skill_development,
)
from world.progression.types import DevelopmentSource
from world.roster.factories import RosterEntryFactory
from world.skills.factories import SkillFactory
from world.traits.factories import StatTraitFactory, TraitFactory
from world.traits.models import (
    CharacterTraitChange,
    CharacterTraitValue,
    Trait,
    TraitChangeSource,
    TraitType,
)

#: What one step costs from each value, on the shipped numbers: 10 to 19 cost 10 each, and on.
STEPS = {
    value: cost
    for band, cost in enumerate((10, 15, 22, 33, 50, 75), start=1)
    for value in range(band * 10, band * 10 + 10)
}
BANDS = {1: 100, 2: 150, 3: 225, 4: 338, 5: 506, 6: 759}
PARKS_AT = (19, 29, 39, 49)

EFFORT_EARNS = {
    None: 0,
    EffortLevel.VERY_LOW: 0,
    EffortLevel.LOW: 0,
    EffortLevel.MEDIUM: 10,
    EffortLevel.HIGH: 20,
    EffortLevel.EXTREME: 30,
}
#: "dp multiplier = 1 + (path_level // 2)", written out.
PATH_LEVEL_TIMES = {1: 1, 2: 2, 3: 2, 4: 3, 5: 3, 6: 4, 7: 4, 10: 6}


def _paid_for(value: int) -> int:
    """Every step from 10 up to ``value``, added up."""
    return sum(cost for step, cost in STEPS.items() if step < value)


def _flush() -> None:
    """Drop the rows an earlier example left in memory; its database rows are gone."""
    for model in (
        CharacterTraitChange,
        CharacterTraitValue,
        DevelopmentCostConfig,
        DevelopmentPoints,
        DevelopmentTransaction,
        ThreadPullCost,
        WeeklySkillUsage,
    ):
        model.flush_instance_cache()


@dataclass
class Climb:
    """One trait as a bar: its rating, how full the bar to the next level is, and its rust."""

    rating: int
    progress: int = 0
    rust: int = 0
    is_skill: bool = False

    def pay(self, points: int) -> list[tuple[int, int]]:
        """Rust first, then the bar; each time it fills, the next level. A skill parked at a
        boundary keeps nothing."""
        settled = min(points, self.rust)
        self.rust -= settled
        self.progress += points - settled
        levels = []
        while not self.parked and self.progress >= STEPS[self.rating]:
            self.progress -= STEPS[self.rating]
            levels.append((self.rating, self.rating + 1))
            self.rating += 1
        if self.parked:
            self.progress = 0
        return levels

    @property
    def parked(self) -> bool:
        return self.is_skill and self.rating in PARKS_AT

    @property
    def ledger(self) -> tuple[int, int]:
        return _paid_for(self.rating) + self.progress, self.rust


def _tuned_band(start: int, base: int, growth: int, band: int) -> int:
    """The base grown once per level past the start, rounded half to even."""
    with localcontext(prec=80):
        cost = Decimal(base)
        for _level in range(start, band):
            cost *= Decimal(growth) / 100
        return int(cost.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))


def _tenth(band_cost: int) -> int:
    """A tenth of a band with the last digit dropped, and never less than 1."""
    return max(int(str(band_cost)[:-1] or 0), 1)


class TheShippedCurve(TestCase):
    """The curve on a database nobody has tuned, against the written table."""

    def setUp(self) -> None:
        super().setUp()
        _flush()
        DevelopmentCostConfig.objects.all().delete()

    def test_an_untuned_database_gets_the_shipped_numbers(self) -> None:
        """A start of 1, a base of 100 and a growth of 150 percent."""
        dp_cost_for_band(1)
        row = DevelopmentCostConfig.objects.get()
        self.assertEqual((row.start_level, row.base_cost, row.growth_percent), (1, 100, 150))

    def test_each_band_costs_half_as_much_again(self) -> None:
        """A band under the start costs the base."""
        for band, cost in {0: 100, **BANDS}.items():
            with self.subTest(band=band):
                self.assertEqual(dp_cost_for_band(band), cost)

    def test_each_step_costs_a_tenth_of_the_band_it_starts_in(self) -> None:
        for value, cost in STEPS.items():
            with self.subTest(value=value):
                self.assertEqual(dp_cost_for_step(value), cost)

    def test_nothing_is_paid_at_or_below_ten(self) -> None:
        for value in range(11):
            with self.subTest(value=value):
                self.assertEqual(cumulative_dp_for_level(value), 0)

    def test_the_total_is_every_step_from_ten_up(self) -> None:
        totals = {
            11: 10, 12: 20, 15: 50, 20: 100, 25: 175, 30: 250, 40: 470, 50: 800, 60: 1300
        }  # fmt: skip
        for value, total in totals.items():
            with self.subTest(value=value):
                self.assertEqual(cumulative_dp_for_level(value), total)
        for value in range(11, 71):
            with self.subTest(value=value):
                self.assertEqual(cumulative_dp_for_level(value), _paid_for(value))


class TheTunedCurve(HypothesisTestCase):
    @settings(max_examples=30, deadline=None)
    @given(
        start=st.integers(1, 6),
        base=st.integers(1, 400),
        growth=st.integers(100, 250),
        value=st.integers(0, 120),
    )
    # The start's own band, the band under it and the first two grown ones.
    @example(start=2, base=200, growth=200, value=10)
    @example(start=2, base=200, growth=200, value=20)
    @example(start=2, base=200, growth=200, value=30)
    @example(start=2, base=200, growth=200, value=40)
    # Flat growth, and a base whose tenth is less than a point.
    @example(start=1, base=100, growth=100, value=10)
    @example(start=1, base=100, growth=100, value=40)
    @example(start=1, base=100, growth=100, value=90)
    @example(start=1, base=5, growth=150, value=10)
    def test_the_curve_follows_the_row_staff_tune(
        self, start: int, base: int, growth: int, value: int
    ) -> None:
        """A band is the base grown once per level past the start; a step is a tenth of its band
        and never less than 1; and the total to a value is every step from 10 up to it."""
        _flush()
        DevelopmentCostConfig.objects.update_or_create(
            pk=1, defaults={"start_level": start, "base_cost": base, "growth_percent": growth}
        )
        tuned = {band: _tuned_band(start, base, growth, band) for band in range(value // 10 + 1)}
        self.assertEqual(dp_cost_for_band(value // 10), tuned[value // 10])
        self.assertEqual(dp_cost_for_step(value), _tenth(tuned[value // 10]))
        self.assertEqual(
            cumulative_dp_for_level(value),
            sum(_tenth(tuned[step // 10]) for step in range(10, value)),
        )

    @settings(max_examples=25, deadline=None)
    @given(every_kind=st.integers(1, 5), gift=st.none() | st.integers(1, 5))
    @example(every_kind=1, gift=2)
    def test_a_thread_kind_multiplies_a_step_by_its_own_row_or_everyones(
        self, every_kind: int, gift: int | None
    ) -> None:
        """A Gift thread's step is multiplied by the Gift row staff wrote, and by the row for
        every kind where they wrote none (ADR-0051)."""
        _flush()
        ThreadPullCost.objects.all().delete()
        ThreadPullCostFactory(
            tier=1, target_kind=None, imbue_cost_multiplier=every_kind, label="soft"
        )
        if gift is not None:
            ThreadPullCostFactory(
                tier=1, target_kind=TargetKind.GIFT, imbue_cost_multiplier=gift, label="gift-soft"
            )
        self.assertEqual(get_imbue_cost_multiplier(TargetKind.TRAIT), every_kind)
        self.assertEqual(
            get_imbue_cost_multiplier(TargetKind.GIFT), every_kind if gift is None else gift
        )


#: Awards to a stat at any rating, or to a skill that they cannot carry to its next boundary.
climbs_that_do_not_park = st.one_of(
    st.tuples(
        st.just(False),
        st.integers(10, 45),
        st.lists(st.integers(1, 120), min_size=1, max_size=4),
    ),
    st.tuples(
        st.just(True),
        st.sampled_from([10, 11, 12, 20, 21, 22, 30, 31, 40, 41]),
        st.lists(st.integers(1, 20), min_size=1, max_size=3),
    ),
)


class DevelopmentClimbsTheOneLedger(HypothesisTestCase):
    def award(
        self, climb: Climb, awards: list[int], *, rated: bool = True
    ) -> tuple[CharacterSheet, Trait]:
        """Give each award to a trait that stands where ``climb`` says, and check the ledger, the
        rust and the rating after each. ``rated`` False leaves out the rating row."""
        _flush()
        sheet = CharacterSheetFactory()
        trait = SkillFactory() if climb.is_skill else StatTraitFactory()
        if rated:
            CharacterTraitValue.objects.create(character=sheet, trait=trait, value=climb.rating)
        DevelopmentPoints.objects.create(
            character_sheet=sheet, trait=trait, total_earned=climb.ledger[0], rust_debt=climb.rust
        )
        for amount in awards:
            climb.pay(amount)
            award_development_points(sheet, trait, DevelopmentSource.PRACTICE, amount)
            ledger = DevelopmentPoints.objects.filter(character_sheet=sheet, trait=trait)
            self.assertEqual(list(ledger.values_list("total_earned", "rust_debt")), [climb.ledger])
            held = CharacterTraitValue.objects.filter(character=sheet, trait=trait)
            self.assertEqual(list(held.values_list("value", flat=True)), [climb.rating])
        return sheet, trait

    @settings(max_examples=30, deadline=None)
    @given(climb=climbs_that_do_not_park, progress=st.integers(0, 9))
    # Short of a level, exactly a level, two at once, one made up of two awards.
    @example(climb=(True, 10, [5]), progress=0)
    @example(climb=(True, 10, [10]), progress=0)
    @example(climb=(True, 10, [20]), progress=0)
    @example(climb=(True, 10, [6, 4]), progress=0)
    @example(climb=(True, 12, [7, 3]), progress=0)
    @example(climb=(False, 11, [20]), progress=0)
    # A stat walks past the value a skill stops at.
    @example(climb=(False, 18, [100]), progress=0)
    def test_a_full_bar_is_the_next_level_and_what_is_over_is_kept(
        self, climb: tuple[bool, int, list[int]], progress: int
    ) -> None:
        """With no rust and no boundary ahead, every award fills the bar to the next level, a
        full bar is a level, and an award that fills it twice is two."""
        is_skill, rating, awards = climb
        self.award(Climb(rating, progress, is_skill=is_skill), awards)

    def test_a_trait_nobody_rated_climbs_from_ten(self) -> None:
        """Five points write it down at 10 with no climb on record, and ten make it 11."""
        for is_skill in (True, False):
            for points, rating in ((5, 10), (10, 11)):
                with self.subTest(is_skill=is_skill, points=points):
                    sheet, trait = self.award(Climb(10, is_skill=is_skill), [points], rated=False)
                    value = CharacterTraitValue.objects.get(character=sheet, trait=trait).value
                    self.assertEqual(value, rating)
                    rows = CharacterTraitChange.objects.filter(character_sheet=sheet, trait=trait)
                    self.assertEqual(
                        list(rows.values_list("old_value", "new_value")),
                        [(10, 11)] if rating == 11 else [],
                    )

    def test_an_award_that_gains_levels_leaves_one_record_of_the_climb(self) -> None:
        """From the old rating to the new; an award that gains none leaves none (#3055)."""
        for awards, records in (
            ([5], []),
            ([10], [(10, 11)]),
            ([20], [(10, 12)]),
            ([6, 4], [(10, 11)]),
            ([10, 5, 5], [(10, 11), (11, 12)]),
        ):
            with self.subTest(awards=awards):
                sheet, trait = self.award(Climb(10, is_skill=True), awards)
                rows = CharacterTraitChange.objects.filter(character_sheet=sheet, trait=trait)
                self.assertEqual(
                    list(rows.order_by("pk").values_list("old_value", "new_value", "source")),
                    [(old, new, TraitChangeSource.DEVELOPMENT_LEVEL_UP) for old, new in records],
                )

    @settings(max_examples=30, deadline=None)
    @given(climb=climbs_that_do_not_park, progress=st.integers(0, 9), rust=st.integers(1, 60))
    # Rust paid with points over, in part, and exactly.
    @example(climb=(True, 10, [50]), progress=0, rust=30)
    @example(climb=(True, 10, [30]), progress=0, rust=50)
    @example(climb=(True, 10, [40]), progress=0, rust=40)
    # One point short of a level, and the rust takes the award; a level out of what is over.
    @example(climb=(True, 10, [5]), progress=9, rust=5)
    @example(climb=(True, 10, [25]), progress=0, rust=15)
    def test_points_pay_the_rust_before_they_fill_the_bar(
        self, climb: tuple[bool, int, list[int]], progress: int, rust: int
    ) -> None:
        """Points "pay off rust before they count toward a level"."""
        is_skill, rating, awards = climb
        self.award(Climb(rating, progress, rust, is_skill), awards)

    @settings(max_examples=25, deadline=None)
    @given(
        rating=st.integers(10, 49),
        rust=st.integers(0, 30),
        awards=st.lists(st.integers(1, 120), min_size=1, max_size=4),
    )
    # Parked on each boundary, owing rust there, and arriving at one with points to spare.
    @example(rating=19, rust=0, awards=[10])
    @example(rating=29, rust=0, awards=[120])
    @example(rating=39, rust=0, awards=[120])
    @example(rating=49, rust=0, awards=[120])
    @example(rating=19, rust=8, awards=[40])
    @example(rating=18, rust=0, awards=[100, 100])
    def test_a_skill_parks_on_its_boundary_and_what_is_over_dissipates(
        self, rating: int, rust: int, awards: list[int]
    ) -> None:
        """A skill stops at 19, 29, 39 and 49 with nothing kept toward the next level; the rust
        is still paid there (#5010)."""
        self.award(Climb(rating, rust=rust, is_skill=True), awards)

    def test_an_award_is_recorded_and_counted_whole(self) -> None:
        """The record names the source and the trait, and no rate changes the amount: no
        distinction raises or lowers it yet."""
        _flush()
        sheet = CharacterSheetFactory()
        for source in (DevelopmentSource.SCENE, DevelopmentSource.COMBAT):
            for trait in (SkillFactory(), StatTraitFactory()):
                with self.subTest(source=source, trait=trait.trait_type):
                    record = award_development_points(sheet, trait, source, 10)
                    self.assertEqual((record.amount, record.source), (10, source))
                    self.assertEqual((record.character_sheet, record.trait), (sheet, trait))
                    ledger = DevelopmentPoints.objects.get(character_sheet=sheet, trait=trait)
                    self.assertEqual(ledger.total_earned, 10)

    @settings(max_examples=30, deadline=None)
    @given(rating=st.integers(10, 58), ledger=st.integers(0, 1200), amount=st.integers(1, 10))
    # Made at 30 with an empty ledger; lowered from 30 to 25; three points into its level.
    @example(rating=30, ledger=0, amount=9)
    @example(rating=25, ledger=250, amount=10)
    @example(rating=25, ledger=178, amount=5)
    @example(rating=19, ledger=0, amount=9)
    def test_a_skill_set_directly_counts_from_where_it_stands(
        self, rating: int, ledger: int, amount: int
    ) -> None:
        """Given a skill whose ledger says anything, because staff or creation wrote the rating
        past it: progress into the rating's own level is kept, a ledger short of the rating or
        paying for a higher one counts as no progress, and points too few for a level never
        raise it, unless kept progress makes up the rest."""
        _flush()
        sheet = CharacterSheetFactory()
        skill = SkillFactory()
        CharacterTraitValue.objects.create(character=sheet, trait=skill, value=rating)
        DevelopmentPoints.objects.create(character_sheet=sheet, trait=skill, total_earned=ledger)
        kept = ledger - _paid_for(rating)
        climb = Climb(rating, kept if 0 <= kept < STEPS[rating] else 0, is_skill=True)
        climb.pay(amount)

        award_development_points(sheet, skill, DevelopmentSource.PRACTICE, amount)

        row = DevelopmentPoints.objects.get(character_sheet=sheet, trait=skill)
        row.refresh_from_db()
        self.assertEqual((row.total_earned, row.rust_debt), climb.ledger)
        value = CharacterTraitValue.objects.get(character=sheet, trait=skill)
        self.assertEqual(value.value, climb.rating)


#: A roll: its effort, and whether it had a term that repeats the check's first trait and two
#: that add a third trait.
rolls_of_a_week = st.lists(
    st.tuples(st.sampled_from([*EFFORT_EARNS]), st.booleans()), min_size=1, max_size=5
)
path_levels = st.sampled_from(sorted(PATH_LEVEL_TIMES))


class RollsWithEffortDevelop(HypothesisTestCase):
    """Rolls of a check on two stats, some with terms that bring in a third."""

    def set_the_check(self) -> None:
        _flush()
        self.sheet = CharacterSheetFactory()
        self.rolled = [StatTraitFactory(), StatTraitFactory()]
        self.added = StatTraitFactory()
        self.check_type = CheckTypeFactory()
        for trait in self.rolled:
            CheckTypeTraitFactory(check_type=self.check_type, trait=trait, weight=Decimal(1))

    def roll(
        self, effort: str | None, path_level: int, with_terms: bool
    ) -> list[tuple[str, int, int]]:
        terms = (self.rolled[0], self.added, self.added) if with_terms else ()
        return award_check_development(
            self.sheet,
            self.check_type,
            effort,
            path_level,
            extra_traits=[ExtraTraitTerm(trait, Decimal(1)) for trait in terms],
        )

    def traits_of(self, with_terms: bool) -> list[Trait]:
        return [*self.rolled, self.added] if with_terms else self.rolled

    def test_an_effort_earns_its_points_times_one_more_for_every_two_levels(self) -> None:
        for effort, points in EFFORT_EARNS.items():
            for level, times in PATH_LEVEL_TIMES.items():
                with self.subTest(effort=effort, level=level):
                    self.assertEqual(calculate_check_dev_points(effort, level), points * times)

    def test_a_roll_with_low_effort_or_none_develops_nothing(self) -> None:
        for effort in (None, EffortLevel.VERY_LOW, EffortLevel.LOW):
            with self.subTest(effort=effort):
                self.set_the_check()
                self.assertEqual(self.roll(effort, 1, with_terms=True), [])
                for model in (WeeklySkillUsage, DevelopmentPoints):
                    self.assertFalse(model.objects.filter(character_sheet=self.sheet).exists())
                self.assertFalse(CharacterTraitValue.objects.filter(character=self.sheet).exists())

    @settings(max_examples=30, deadline=None)
    @given(path_level=path_levels, progress=st.integers(0, 9), rolls=rolls_of_a_week)
    @example(path_level=1, progress=0, rolls=[(EffortLevel.MEDIUM, False)])
    @example(path_level=1, progress=5, rolls=[(EffortLevel.MEDIUM, False)])
    @example(path_level=1, progress=0, rolls=[(EffortLevel.HIGH, True)])
    @example(path_level=6, progress=0, rolls=[(EffortLevel.EXTREME, False)])
    def test_a_roll_pays_every_trait_it_rolls_once_and_names_the_levels(
        self, path_level: int, progress: int, rolls: list[tuple[str | None, bool]]
    ) -> None:
        """Each roll earns what its effort earns at her path level, for each trait in it once,
        and says which levels that bought (#4450)."""
        self.set_the_check()
        climbs = {trait: Climb(10, progress) for trait in self.traits_of(with_terms=True)}
        for trait in climbs:
            DevelopmentPoints.objects.create(
                character_sheet=self.sheet, trait=trait, total_earned=progress
            )
        for effort, with_terms in rolls:
            earned = EFFORT_EARNS[effort] * PATH_LEVEL_TIMES[path_level]
            gained = [
                (trait.name, *level)
                for trait in self.traits_of(with_terms)
                for level in climbs[trait].pay(earned)
            ]
            self.assertCountEqual(self.roll(effort, path_level, with_terms), gained)
        for trait, climb in climbs.items():
            ledger = DevelopmentPoints.objects.filter(character_sheet=self.sheet, trait=trait)
            self.assertEqual(list(ledger.values_list("total_earned", "rust_debt")), [climb.ledger])

    @settings(max_examples=30, deadline=None)
    @given(
        path_level=path_levels,
        before=st.none() | st.tuples(st.integers(1, 5), st.integers(1, 60)),
        rolls=rolls_of_a_week,
    )
    @example(path_level=1, before=None, rolls=[(EffortLevel.MEDIUM, False)])
    @example(path_level=1, before=None, rolls=[(EffortLevel.MEDIUM, False)] * 3)
    @example(path_level=1, before=(1, 5), rolls=[(EffortLevel.MEDIUM, False)])
    @example(path_level=2, before=None, rolls=[(EffortLevel.HIGH, True), (None, True)])
    def test_the_weeks_tally_adds_up_the_rolls_that_earned(
        self,
        path_level: int,
        before: tuple[int, int] | None,
        rolls: list[tuple[str | None, bool]],
    ) -> None:
        """A trait's one row for the week counts its rolls and their points, on top of what the
        row held, and a roll that earns nothing is not in it."""
        self.set_the_check()
        tallies = dict.fromkeys(self.traits_of(with_terms=True), (0, 0))
        if before:
            for trait in self.rolled:
                tallies[trait] = before
                WeeklySkillUsage.objects.create(
                    character_sheet=self.sheet,
                    trait=trait,
                    game_week=get_current_game_week(),
                    check_count=before[0],
                    points_earned=before[1],
                )
        for effort, with_terms in rolls:
            self.roll(effort, path_level, with_terms)
            earned = EFFORT_EARNS[effort] * PATH_LEVEL_TIMES[path_level]
            for trait in self.traits_of(with_terms) if earned else ():
                count, points = tallies[trait]
                tallies[trait] = (count + 1, points + earned)
        for trait, tally in tallies.items():
            used = WeeklySkillUsage.objects.filter(character_sheet=self.sheet, trait=trait)
            self.assertEqual(
                list(used.values_list("check_count", "points_earned")),
                [tally] if tally[0] else [],
            )


class TheWeeklyRust(HypothesisTestCase):
    def character(self, *, level: int | None = None, standing: str = "active") -> CharacterSheet:
        """A character somebody plays, one on hiatus, or an NPC, who has no roster entry."""
        sheet = CharacterSheetFactory(
            activity_state=ActivityState.HIATUS if standing == "hiatus" else ActivityState.ACTIVE
        )
        if standing != "npc":
            RosterEntryFactory(character_sheet=sheet)
        if level is not None:
            CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
        return sheet

    def trait_at(
        self, sheet: CharacterSheet, rating: int, *, kind: str = TraitType.SKILL, owed: int = 0
    ) -> Trait:
        trait = TraitFactory(trait_type=kind)
        CharacterTraitValue.objects.create(character=sheet, trait=trait, value=rating)
        DevelopmentPoints.objects.create(character_sheet=sheet, trait=trait, rust_debt=owed)
        return trait

    def rolled(self, sheet: CharacterSheet, trait: Trait, *, processed: bool = False) -> None:
        """Five rolls of ``trait`` this week, worth 50 points together."""
        WeeklySkillUsage.objects.create(
            character_sheet=sheet,
            trait=trait,
            game_week=get_current_game_week(),
            points_earned=50,
            check_count=5,
            processed=processed,
        )

    def run_the_week(self) -> None:
        process_weekly_skill_development(get_current_game_week())
        _flush()

    def owes(self, sheet: CharacterSheet, trait: Trait) -> int:
        return DevelopmentPoints.objects.get(character_sheet=sheet, trait=trait).rust_debt

    def records(self, sheet: CharacterSheet, trait: Trait, source: str) -> list[tuple[int, str]]:
        rows = DevelopmentTransaction.objects.filter(
            character_sheet=sheet, trait=trait, source=source
        )
        return list(rows.values_list("amount", "description"))

    @settings(max_examples=30, deadline=None)
    @given(
        kind=st.sampled_from([TraitType.SKILL, TraitType.STAT]),
        rating=st.integers(5, 60),
        owed=st.integers(0, 12),
        level=st.none() | st.integers(1, 12),
    )
    @example(kind=TraitType.SKILL, rating=11, owed=0, level=3)  # owes 8
    @example(kind=TraitType.SKILL, rating=12, owed=0, level=5)  # owes 10
    @example(kind=TraitType.SKILL, rating=12, owed=2, level=1)  # owes 6 more, 8
    # More than the 10 points the level cost, at once or on top of last week's.
    @example(kind=TraitType.SKILL, rating=11, owed=0, level=30)
    @example(kind=TraitType.SKILL, rating=12, owed=5, level=None)
    # The creation floor, and under it.
    @example(kind=TraitType.SKILL, rating=10, owed=0, level=5)
    @example(kind=TraitType.SKILL, rating=5, owed=0, level=10)
    @example(kind=TraitType.STAT, rating=45, owed=0, level=None)
    def test_an_idle_trait_owes_its_path_level_and_five_up_to_one_level(
        self, kind: str, rating: int, owed: int, level: int | None
    ) -> None:
        """An idle skill or stat above 10 owes her path level and five more, and the debt stops
        at what its current level cost. One at 10 or under owes no more than it did."""
        _flush()
        sheet = self.character(level=level)
        trait = self.trait_at(sheet, rating, kind=kind, owed=owed)
        self.run_the_week()
        more = owed + (level or 1) + 5
        expected = max(owed, min(more, STEPS[rating - 1])) if rating > 10 else owed
        self.assertEqual(self.owes(sheet, trait), expected)
        if rating <= 10:  # the step refuses on its own, not only the week that calls it
            row = DevelopmentPoints.objects.get(character_sheet=sheet, trait=trait)
            self.assertEqual(
                apply_skill_rust(row, character_level=level or 1, trait_level=rating), 0
            )

    def test_only_an_idle_trait_of_a_character_in_play_rusts(self) -> None:
        """A trait she rolled or trained, a language, and every trait of an NPC or of a
        character on hiatus are spared, in the same week as an idle skill that is not."""
        sheet = self.character(level=5)
        npc = self.character(level=5, standing="npc")
        away = self.character(level=5, standing="hiatus")
        held = {
            "idle": (sheet, self.trait_at(sheet, 12)),
            "rolled": (sheet, self.trait_at(sheet, 12)),
            "trained": (sheet, self.trait_at(sheet, 12)),
            "a language": (sheet, self.trait_at(sheet, 12, kind=TraitType.LANGUAGE)),
            "an NPC's": (npc, self.trait_at(npc, 12)),
            "on hiatus": (away, self.trait_at(away, 12)),
        }
        self.rolled(*held["rolled"])
        DevelopmentTransaction.objects.create(
            character_sheet=sheet,
            trait=held["trained"][1],
            source=DevelopmentSource.TRAINING,
            amount=10,
            game_week=get_current_game_week(),
        )

        self.run_the_week()

        for which, (owner, trait) in held.items():
            with self.subTest(which=which):
                self.assertEqual(self.owes(owner, trait), 10 if which == "idle" else 0)

    def test_each_new_debt_has_one_record_of_its_size(self) -> None:
        sheet = self.character(level=5)
        for owed, amounts in ((0, [10]), (5, [5]), (10, [])):
            with self.subTest(owed=owed):
                trait = self.trait_at(sheet, 12, owed=owed)
                DevelopmentTransaction.objects.all().delete()
                self.run_the_week()
                records = self.records(sheet, trait, DevelopmentSource.RUST)
                self.assertEqual([amount for amount, _text in records], amounts)
                self.assertTrue(all("rust" in text.lower() for _amount, text in records))

    def test_a_weeks_rolls_are_recorded_once_and_closed(self) -> None:
        """One record holds what the week's rolls earned; rolls an earlier run closed get none,
        and neither does a second run."""
        sheet = self.character(level=5)
        new, closed = TraitFactory(), TraitFactory()
        self.rolled(sheet, new)
        self.rolled(sheet, closed, processed=True)
        for run in ("first", "second"):
            with self.subTest(run=run):
                self.run_the_week()
                self.assertEqual(
                    self.records(sheet, new, DevelopmentSource.SCENE),
                    [(50, "Earned 50 dp from 5 skill checks this week")],
                )
                self.assertEqual(self.records(sheet, closed, DevelopmentSource.SCENE), [])
                self.assertFalse(WeeklySkillUsage.objects.filter(processed=False).exists())

    def test_a_second_run_of_the_same_week_adds_no_rust(self) -> None:
        """Six of the ten a level cost, so a second pass would have room to add more."""
        sheet = self.character(level=1)
        trait = self.trait_at(sheet, 12)
        for run in ("first", "second"):
            with self.subTest(run=run):
                self.run_the_week()
                self.assertEqual(self.owes(sheet, trait), 6)
                records = self.records(sheet, trait, DevelopmentSource.RUST)
                self.assertEqual([amount for amount, _text in records], [6])
