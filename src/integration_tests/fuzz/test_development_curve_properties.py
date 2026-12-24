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

from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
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
    award_check_development,
    process_weekly_skill_development,
)
from world.progression.types import DevelopmentSource
from world.roster.factories import RosterEntryFactory
from world.skills.factories import SkillFactory
from world.traits.factories import StatTraitFactory, TraitFactory
from world.traits.models import (
    CharacterTraitChange,
    CharacterTraitValue,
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
PATH_LEVEL_TIMES = {1: 1, 2: 2, 3: 2, 4: 3, 5: 3, 6: 4, 7: 4}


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


class TheDevelopmentCurve(HypothesisTestCase):
    @settings(deadline=None)
    @given(value=st.integers(0, 69))
    @example(value=10)
    @example(value=11)
    @example(value=20)
    @example(value=39)
    @example(value=40)
    @example(value=60)
    def test_the_shipped_curve_is_the_written_one(self, value: int) -> None:
        """On a database nobody has tuned, every band, step and running total is the table's."""
        _flush()
        DevelopmentCostConfig.objects.all().delete()
        self.assertEqual(dp_cost_for_band(value // 10), BANDS[max(value // 10, 1)])
        self.assertEqual(dp_cost_for_step(value), STEPS[max(value, 10)])
        self.assertEqual(cumulative_dp_for_level(value), _paid_for(value))
        row = DevelopmentCostConfig.objects.get()
        self.assertEqual((row.start_level, row.base_cost, row.growth_percent), (1, 100, 150))

    @settings(deadline=None)
    @given(
        start=st.integers(1, 6),
        base=st.integers(1, 400),
        growth=st.integers(100, 250),
        value=st.integers(0, 120),
    )
    # The start's own band, the band under it and the first grown one.
    @example(start=2, base=200, growth=200, value=19)
    @example(start=2, base=200, growth=200, value=20)
    @example(start=2, base=200, growth=200, value=39)
    @example(start=1, base=100, growth=100, value=90)
    @example(start=1, base=5, growth=150, value=10)
    def test_the_curve_follows_the_row_staff_tune(
        self, start: int, base: int, growth: int, value: int
    ) -> None:
        """A band is the base grown once per level past the start, rounded half to even; a step
        is a tenth of its band and never less than 1; and the total to the next value is the
        total to this one plus this one's step, from 10 up."""
        _flush()
        DevelopmentCostConfig.objects.update_or_create(
            pk=1, defaults={"start_level": start, "base_cost": base, "growth_percent": growth}
        )
        band = value // 10
        with localcontext(prec=80):
            cost = Decimal(base)
            for _level in range(start, band):
                cost *= Decimal(growth) / 100
            expected = int(cost.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
        self.assertEqual(dp_cost_for_band(band), expected)

        step = dp_cost_for_step(value)
        self.assertEqual(step, max(int(str(expected)[:-1] or 0), 1))
        climbed = cumulative_dp_for_level(value + 1) - cumulative_dp_for_level(value)
        self.assertEqual(climbed, step if value >= 10 else 0)
        self.assertEqual(cumulative_dp_for_level(min(value, 10)), 0)

    @settings(deadline=None)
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


class DevelopmentClimbsTheOneLedger(HypothesisTestCase):
    @settings(deadline=None)
    @given(
        is_skill=st.booleans(),
        rating=st.integers(10, 45),
        progress=st.integers(0, 9),
        rust=st.integers(0, 60),
        awards=st.lists(st.integers(1, 120), min_size=1, max_size=4),
    )
    # Just short of a level, exactly a level, and two.
    @example(is_skill=False, rating=10, progress=0, rust=0, awards=[9])
    @example(is_skill=True, rating=10, progress=0, rust=0, awards=[6, 4])
    @example(is_skill=False, rating=11, progress=0, rust=0, awards=[20])
    # Rust paid in part, exactly, and with a level's points left over.
    @example(is_skill=True, rating=10, progress=0, rust=50, awards=[30])
    @example(is_skill=True, rating=10, progress=9, rust=5, awards=[5])
    @example(is_skill=True, rating=10, progress=0, rust=15, awards=[25])
    # A skill parked on 19, one that reaches it, and a stat that walks past.
    @example(is_skill=True, rating=19, progress=0, rust=8, awards=[40])
    @example(is_skill=True, rating=18, progress=0, rust=0, awards=[100, 100])
    @example(is_skill=False, rating=18, progress=0, rust=0, awards=[100])
    def test_points_pay_rust_then_levels_and_a_skill_parks(
        self, is_skill: bool, rating: int, progress: int, rust: int, awards: list[int]
    ) -> None:
        """Given a trait at any rating, part of the way to the next level and owing some rust,
        and any awards: each award pays the rust first and the rest fills the bar, a full bar
        is a level, and an award that fills it twice is two. A skill stops on its boundary
        with nothing kept; a stat does not. An award that gains levels leaves one record of
        the climb, from the old rating to the new, and one that gains none leaves none. The
        award's own record holds the whole amount."""
        _flush()
        sheet = CharacterSheetFactory()
        trait = SkillFactory() if is_skill else StatTraitFactory()
        climb = Climb(rating, progress, rust, is_skill)
        if climb.parked:
            climb.progress = 0
        CharacterTraitValue.objects.create(character=sheet, trait=trait, value=rating)
        DevelopmentPoints.objects.create(
            character_sheet=sheet, trait=trait, total_earned=climb.ledger[0], rust_debt=rust
        )
        climbs = []
        for amount in awards:
            before = climb.rating
            if climb.pay(amount):
                climbs.append((before, climb.rating))

            record = award_development_points(sheet, trait, DevelopmentSource.PRACTICE, amount)

            self.assertEqual(record.amount, amount)
            row = DevelopmentPoints.objects.get(character_sheet=sheet, trait=trait)
            row.refresh_from_db()
            self.assertEqual((row.total_earned, row.rust_debt), climb.ledger)
            held = CharacterTraitValue.objects.filter(character=sheet, trait=trait)
            self.assertEqual(list(held.values_list("value", flat=True)), [climb.rating])
        self.assertEqual(
            list(
                CharacterTraitChange.objects.filter(character_sheet=sheet, trait=trait)
                .order_by("pk")
                .values_list("old_value", "new_value", "source")
            ),
            [(old, new, TraitChangeSource.DEVELOPMENT_LEVEL_UP) for old, new in climbs],
        )

    @settings(deadline=None)
    @given(rating=st.integers(10, 58), ledger=st.integers(0, 1200), amount=st.integers(1, 9))
    # Made at 30 with an empty ledger; lowered from 30 to 25; three points into its level.
    @example(rating=30, ledger=0, amount=9)
    @example(rating=25, ledger=250, amount=9)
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

    @settings(deadline=None)
    @given(
        path_level=st.sampled_from(sorted(PATH_LEVEL_TIMES)),
        rolls=st.lists(
            st.tuples(st.sampled_from([*EFFORT_EARNS]), st.booleans()), min_size=1, max_size=5
        ),
    )
    @example(path_level=1, rolls=[(EffortLevel.MEDIUM, False)] * 3)
    @example(path_level=2, rolls=[(EffortLevel.HIGH, True), (None, True), (EffortLevel.LOW, True)])
    @example(path_level=6, rolls=[(EffortLevel.EXTREME, False)])
    def test_a_roll_with_effort_pays_every_trait_it_rolls_once(
        self, path_level: int, rolls: list[tuple[str | None, bool]]
    ) -> None:
        """Given a week of rolls of a check on two stats, some with a term that repeats the
        first and adds a third: each roll earns what its effort earns at her path level, for
        each trait in it once, and says which levels that bought. The week's tally for a trait
        counts the rolls that earned and their points, and a roll that earns nothing is not in
        it."""
        _flush()
        sheet = CharacterSheetFactory()
        rolled = [StatTraitFactory(), StatTraitFactory()]
        added = StatTraitFactory()
        check_type = CheckTypeFactory()
        for trait in rolled:
            CheckTypeTraitFactory(check_type=check_type, trait=trait, weight=Decimal(1))
        terms = [ExtraTraitTerm(trait, Decimal(1)) for trait in (rolled[0], added, added)]
        climbs = {trait: Climb(10) for trait in (*rolled, added)}
        tallies = dict.fromkeys(climbs, (0, 0))
        for effort, with_terms in rolls:
            earned = EFFORT_EARNS[effort] * PATH_LEVEL_TIMES[path_level]
            gained = []
            if earned:
                for trait in (*rolled, added) if with_terms else rolled:
                    gained += [(trait.name, *level) for level in climbs[trait].pay(earned)]
                    count, points = tallies[trait]
                    tallies[trait] = (count + 1, points + earned)

            told = award_check_development(
                sheet, check_type, effort, path_level, extra_traits=terms if with_terms else ()
            )

            self.assertCountEqual(told, gained)
        for trait, climb in climbs.items():
            count, points = tallies[trait]
            used = WeeklySkillUsage.objects.filter(character_sheet=sheet, trait=trait)
            self.assertEqual(
                list(used.values_list("check_count", "points_earned")),
                [(count, points)] if count else [],
            )
            ledger = DevelopmentPoints.objects.filter(character_sheet=sheet, trait=trait)
            self.assertEqual(
                list(ledger.values_list("total_earned", "rust_debt")),
                [climb.ledger] if count else [],
            )


@dataclass(frozen=True)
class IdleOrNot:
    """One trait at the end of the week: what it is, where it stands, and what was done."""

    kind: str
    rating: int
    owed: int
    done: str


weeks_of_traits = st.lists(
    st.builds(
        IdleOrNot,
        kind=st.sampled_from([TraitType.SKILL, TraitType.STAT, TraitType.LANGUAGE]),
        rating=st.integers(8, 60),
        owed=st.integers(0, 12),
        done=st.sampled_from(["idle", "used", "trained"]),
    ),
    min_size=1,
    max_size=3,
)


class TheWeeklyRust(HypothesisTestCase):
    @settings(deadline=None)
    @given(
        traits=weeks_of_traits,
        level=st.none() | st.integers(1, 12),
        standing=st.sampled_from(["active", "npc", "hiatus"]),
        runs=st.integers(1, 2),
    )
    # The creation floor and the first value above it; the cap at one level's 10 points.
    @example(
        traits=[
            IdleOrNot(TraitType.SKILL, 10, 0, "idle"),
            IdleOrNot(TraitType.SKILL, 11, 0, "idle"),
            IdleOrNot(TraitType.SKILL, 20, 5, "idle"),
        ],
        level=3,
        standing="active",
        runs=2,
    )
    @example(
        traits=[
            IdleOrNot(TraitType.SKILL, 12, 0, "used"),
            IdleOrNot(TraitType.LANGUAGE, 12, 0, "idle"),
            IdleOrNot(TraitType.SKILL, 12, 0, "trained"),
        ],
        level=5,
        standing="active",
        runs=1,
    )
    @example(traits=[IdleOrNot(TraitType.SKILL, 12, 0, "idle")], level=5, standing="npc", runs=1)
    @example(traits=[IdleOrNot(TraitType.SKILL, 12, 0, "idle")], level=5, standing="hiatus", runs=1)
    @example(
        traits=[IdleOrNot(TraitType.STAT, 45, 0, "idle")], level=None, standing="active", runs=1
    )
    def test_an_idle_trait_owes_its_path_level_and_five_up_to_one_level(
        self, traits: list[IdleOrNot], level: int | None, standing: str, runs: int
    ) -> None:
        """Given a character's traits at the week's end, each left idle, rolled or trained, and
        the run made once or twice (with another character's idle skill in the same week): an
        idle skill or stat above 10 owes her path level and five more, and stops at what its
        current level cost. A trait she rolled or trained, a language, a trait at 10 or under,
        and every trait of an NPC or of a character on hiatus owe no more than they did. Each
        new debt has one record of its size, and each rolled trait one record of what its rolls
        earned. The second run changes nothing."""
        _flush()
        week = get_current_game_week()
        sheet = CharacterSheetFactory(
            activity_state=ActivityState.HIATUS if standing == "hiatus" else ActivityState.ACTIVE
        )
        if standing != "npc":
            RosterEntryFactory(character_sheet=sheet)
        if level is not None:
            CharacterClassLevelFactory(character=sheet, level=level, is_primary=True)
        bystander = CharacterSheetFactory()
        RosterEntryFactory(character_sheet=bystander)
        idle = StatTraitFactory()
        CharacterTraitValue.objects.create(character=bystander, trait=idle, value=30)
        DevelopmentPoints.objects.create(character_sheet=bystander, trait=idle)

        rows = []
        for one in traits:
            trait = TraitFactory(trait_type=one.kind)
            CharacterTraitValue.objects.create(character=sheet, trait=trait, value=one.rating)
            DevelopmentPoints.objects.create(character_sheet=sheet, trait=trait, rust_debt=one.owed)
            if one.done == "used":
                WeeklySkillUsage.objects.create(
                    character_sheet=sheet,
                    trait=trait,
                    game_week=week,
                    points_earned=50,
                    check_count=5,
                )
            elif one.done == "trained":
                DevelopmentTransaction.objects.create(
                    character_sheet=sheet,
                    trait=trait,
                    source=DevelopmentSource.TRAINING,
                    amount=10,
                    game_week=week,
                )
            rows.append((one, trait))

        for _ in range(runs):
            process_weekly_skill_development(week)
            DevelopmentPoints.flush_instance_cache()

        for one, trait in rows:
            rusts = (
                standing == "active"
                and one.done == "idle"
                and one.kind != TraitType.LANGUAGE
                and one.rating > 10
            )
            most = STEPS.get(one.rating - 1, 0)
            owes = max(one.owed, min(one.owed + (level or 1) + 5, most)) if rusts else one.owed
            row = DevelopmentPoints.objects.get(character_sheet=sheet, trait=trait)
            self.assertEqual(row.rust_debt, owes, one)
            records = DevelopmentTransaction.objects.filter(character_sheet=sheet, trait=trait)
            self.assertEqual(
                list(
                    records.filter(source=DevelopmentSource.RUST).values_list("amount", flat=True)
                ),
                [owes - one.owed] if owes > one.owed else [],
                one,
            )
            earned = list(
                records.filter(source=DevelopmentSource.SCENE).values_list("amount", "description")
            )
            if one.done == "used":
                self.assertEqual(earned, [(50, "Earned 50 dp from 5 skill checks this week")])
            else:
                self.assertEqual(earned, [])
        self.assertFalse(WeeklySkillUsage.objects.filter(processed=False).exists())
