"""Fuzz: the points that raise a stat, from a level, from age and from a GM.

A level past the first gives one point (#3001). Maturing gives one at each milestone year: 24,
27, 30, 34, 38, 42, 47, 52, 58, 64 and 75 (#3635, docs/systems/progression.md "Maturation points").
Neither point is banked anywhere: it stands while the level or the year that gave it stands. A GM
reward needs no point (#3055, docs/systems/progression.md). All three raise a stat by one shown
dot, 10 stored, and stop at the stage's cap: 50 for a Prospect and 60 for a Potential (#3001).
"""

from __future__ import annotations

from evennia.utils.idmapper.models import flush_cache
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.classes.factories import CharacterClassFactory
from world.classes.models import CharacterClass, PathStage
from world.classes.services import set_primary_class_level
from world.progression.exceptions import (
    MaturationCapReachedError,
    MaturationNoPointsError,
    MaturationNotAStatError,
    StatPointCapReachedError,
    StatPointNoPointsError,
    StatPointNotAStatError,
)
from world.progression.models import MaturationStatCap
from world.progression.services.awards import award_stat_raise
from world.progression.services.maturation import (
    available_points,
    milestone_count,
    next_milestone_year,
    spend_maturation_point,
    sync_maturation_spends,
)
from world.progression.services.stat_points import (
    available_stat_points,
    spend_level_stat_point,
    stat_points_earned,
    sync_level_stat_point_spends,
)
from world.roster.factories import RosterTenureFactory
from world.roster.models import RosterTenure
from world.species.factories import SpeciesFactory
from world.species.models import Species
from world.traits.factories import TraitFactory
from world.traits.models import (
    CharacterTraitChange,
    CharacterTraitValue,
    Trait,
    TraitChangeSource,
    TraitType,
)

few = settings(max_examples=25)

DOT = 10
CAPS = {PathStage.PROSPECT: 50, PathStage.POTENTIAL: 60}
MILESTONES = [24, 27, 30, 34, 38, 42, 47, 52, 58, 64, 75]

levels = st.integers(1, 5)  # Prospect is 1 and 2; Potential is 3 to 5
starting_dots = st.integers(0, 6)
tries = st.integers(0, 6)


def cap_at(level: int) -> int:
    return CAPS[PathStage.PROSPECT if level < 3 else PathStage.POTENTIAL]


class _Ysmay(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.mortal = SpeciesFactory(name="Mortal").pk
        cls.ageless = SpeciesFactory(name="Ageless", eternal_youth=True, decline_start_age=None).pk
        cls.sheet_pk = CharacterSheetFactory(species_id=cls.mortal, withered_years=0).pk
        cls.class_pk = CharacterClassFactory().pk
        cls.stat_pk = TraitFactory(name="vigor", trait_type=TraitType.STAT).pk
        cls.skill_pk = TraitFactory(name="oratory", trait_type=TraitType.SKILL).pk
        cls.tenure_pk = RosterTenureFactory(end_date=None).pk
        for stage, cap in CAPS.items():
            MaturationStatCap.objects.update_or_create(path_stage=stage, defaults={"stat_cap": cap})
        flush_cache()

    def setup_example(self) -> None:
        super().setup_example()
        flush_cache()  # the last example's rows are rolled back; forget them

    @property
    def sheet(self) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.sheet_pk)

    @property
    def stat(self) -> Trait:
        return Trait.objects.get(pk=self.stat_pk)

    @property
    def skill(self) -> Trait:
        return Trait.objects.get(pk=self.skill_pk)

    def at_level(self, level: int) -> None:
        set_primary_class_level(
            self.sheet.character, CharacterClass.objects.get(pk=self.class_pk), level
        )

    def at_age(self, matured_years: int, *, floor: int = 0, species: int | None = None) -> None:
        sheet = self.sheet
        sheet.matured_years = matured_years
        sheet.maturation_floor = floor
        sheet.species = Species.objects.get(pk=species or self.mortal)
        sheet.save()

    def start_at(self, dots: int) -> None:
        if dots:
            CharacterTraitValue.objects.create(
                character=self.sheet, trait=self.stat, value=dots * DOT
            )

    def rating(self) -> int:
        row = CharacterTraitValue.objects.filter(character=self.sheet, trait=self.stat).first()
        return row.value if row else 0

    def history(self, source: str) -> list[tuple[int, int]]:
        rows = CharacterTraitChange.objects.filter(
            character_sheet=self.sheet, trait=self.stat, source=source
        ).order_by("pk")
        return [(row.old_value, row.new_value) for row in rows]


class PointsFromLevels(_Ysmay):
    def test_every_level_past_the_first_gives_one(self) -> None:
        written = {0: 0, 1: 0, 2: 1, 5: 4, 21: 20}
        for level in range(31):
            with self.subTest(level=level):
                points = written.get(level, len(range(2, level + 1)))
                self.assertEqual(stat_points_earned(level), points)

    @few
    @given(level=levels, dots=starting_dots, spends=tries, falls_to=levels)
    @example(level=1, dots=0, spends=1, falls_to=1)
    @example(level=4, dots=0, spends=1, falls_to=4)
    @example(level=2, dots=5, spends=1, falls_to=2)  # at a Prospect's cap
    @example(level=2, dots=4, spends=1, falls_to=2)
    @example(level=5, dots=5, spends=4, falls_to=5)  # reaches a Potential's cap with points left
    @example(level=3, dots=0, spends=2, falls_to=2)
    @example(level=5, dots=1, spends=1, falls_to=1)
    def test_points_are_spent_in_order_and_follow_the_level(
        self, level: int, dots: int, spends: int, falls_to: int
    ) -> None:
        self.at_level(level)
        self.start_at(dots)
        rating, spent = dots * DOT, 0
        for _ in range(spends):
            if spent == level - 1:
                with self.assertRaises(StatPointNoPointsError):
                    spend_level_stat_point(self.sheet, self.stat)
            elif rating >= cap_at(level):
                with self.assertRaises(StatPointCapReachedError):
                    spend_level_stat_point(self.sheet, self.stat)
            else:
                spend = spend_level_stat_point(self.sheet, self.stat)
                spent += 1
                rating += DOT
                self.assertEqual(spend.level_granted, spent + 1)
            self.assertEqual(self.rating(), rating)
            self.assertEqual(available_stat_points(self.sheet), level - 1 - spent)
        self.assertEqual(
            self.history(TraitChangeSource.LEVEL_STAT_POINT),
            [((dots + n) * DOT, (dots + n + 1) * DOT) for n in range(spent)],
        )

        # Losing levels takes back the points those levels gave; regaining them returns the same.
        falls_to = min(falls_to, level)
        kept = min(spent, falls_to - 1)
        self.at_level(falls_to)
        self.assertEqual(sync_level_stat_point_spends(self.sheet), spent - kept)
        self.assertEqual(self.rating(), rating - (spent - kept) * DOT)
        self.assertEqual(available_stat_points(self.sheet), falls_to - 1 - kept)
        self.at_level(level)
        self.assertEqual(sync_level_stat_point_spends(self.sheet), spent - kept)
        self.assertEqual(self.rating(), rating)
        self.assertEqual(available_stat_points(self.sheet), level - 1 - spent)

    def test_only_a_stat_is_raised(self) -> None:
        self.at_level(3)
        self.at_age(24)
        with self.assertRaises(StatPointNotAStatError):
            spend_level_stat_point(self.sheet, self.skill)
        with self.assertRaises(MaturationNotAStatError):
            spend_maturation_point(self.sheet, self.skill)
        with self.assertRaises(ValueError):
            award_stat_raise(self.sheet, self.skill, granting_tenure=None)
        self.assertFalse(CharacterTraitValue.objects.filter(trait=self.skill).exists())


class PointsFromAge(_Ysmay):
    def test_the_milestones_reached_are_the_written_years(self) -> None:
        """24, 27, 30, 34, 38, 42, 47, 52, 58, 64 and 75, and 21 is not one (#3635)."""
        written = {18: 0, 21: 0, 23: 0, 24: 1, 30: 3, 33: 3, 42: 6, 64: 10, 75: 11, 90: 11}
        for matured in range(18, 101):
            with self.subTest(matured=matured):
                reached = written.get(matured, len([y for y in MILESTONES if y <= matured]))
                self.assertEqual(milestone_count(matured), reached)

    def test_the_next_milestone_is_the_first_year_ahead_or_none(self) -> None:
        for matured in range(18, 101):
            with self.subTest(matured=matured):
                ahead = [year for year in MILESTONES if year > matured]
                self.assertEqual(next_milestone_year(matured), ahead[0] if ahead else None)

    @given(matured=st.integers(18, 100), floor=st.integers(0, 80))
    @example(matured=24, floor=24)
    @example(matured=30, floor=24)
    def test_milestones_she_arrived_past_never_count(self, matured: int, floor: int) -> None:
        """Those at or below the age she came at (#4124)."""
        reached = [year for year in MILESTONES if floor < year <= matured]
        self.assertEqual(milestone_count(matured, floor), len(reached))

    @few
    @given(
        matured=st.integers(18, 45),
        floor=st.sampled_from([0, 24, 30]),
        dots=starting_dots,
        spends=tries,
        falls_to=st.integers(18, 45),
    )
    @example(matured=30, floor=0, dots=0, spends=0, falls_to=30)
    @example(matured=23, floor=0, dots=0, spends=1, falls_to=23)
    @example(matured=24, floor=0, dots=3, spends=2, falls_to=24)
    @example(matured=24, floor=0, dots=5, spends=1, falls_to=24)  # at a Prospect's cap
    @example(matured=27, floor=0, dots=1, spends=2, falls_to=25)
    @example(matured=30, floor=24, dots=0, spends=3, falls_to=30)
    def test_points_are_spent_in_order_and_follow_the_years(
        self, matured: int, floor: int, dots: int, spends: int, falls_to: int
    ) -> None:
        self.at_level(1)
        self.at_age(matured, floor=floor)
        self.start_at(dots)
        earned = [year for year in MILESTONES if floor < year <= matured]
        rating, spent = dots * DOT, 0
        self.assertEqual(available_points(self.sheet), len(earned))
        for _ in range(spends):
            if spent == len(earned):
                with self.assertRaises(MaturationNoPointsError):
                    spend_maturation_point(self.sheet, self.stat)
            elif rating >= CAPS[PathStage.PROSPECT]:
                with self.assertRaises(MaturationCapReachedError):
                    spend_maturation_point(self.sheet, self.stat)
            else:
                spend = spend_maturation_point(self.sheet, self.stat)
                self.assertEqual(spend.milestone_year, earned[spent])
                spent += 1
                rating += DOT
            self.assertEqual(self.rating(), rating)
            self.assertEqual(available_points(self.sheet), len(earned) - spent)
        self.assertEqual(
            self.history(TraitChangeSource.MATURATION),
            [((dots + n) * DOT, (dots + n + 1) * DOT) for n in range(spent)],
        )

        # Growing younger lifts the points of the years undone; living them again returns them.
        falls_to = min(falls_to, matured)
        kept = len([year for year in earned[:spent] if year <= falls_to])
        self.at_age(falls_to, floor=floor)
        self.assertEqual(sync_maturation_spends(self.sheet), spent - kept)
        self.assertEqual(self.rating(), rating - (spent - kept) * DOT)
        still_earned = len([year for year in earned if year <= falls_to])
        self.assertEqual(available_points(self.sheet), still_earned - kept)
        self.at_age(matured, floor=floor)
        sync_maturation_spends(self.sheet)
        self.assertEqual(self.rating(), rating)
        self.assertEqual(available_points(self.sheet), len(earned) - spent)

    @few
    @given(matured=st.integers(18, 100))
    @example(matured=29)
    def test_a_species_that_never_ages_earns_none(self, matured: int) -> None:
        self.at_age(matured, species=self.ageless)
        self.assertEqual(available_points(self.sheet), 0)
        with self.assertRaises(MaturationNoPointsError):
            spend_maturation_point(self.sheet, self.stat)


class RaisesFromAGM(_Ysmay):
    @few
    @given(level=levels, dots=starting_dots, rewards=st.lists(st.booleans(), max_size=4))
    @example(level=1, dots=0, rewards=[True])
    @example(level=1, dots=0, rewards=[False])
    @example(level=1, dots=0, rewards=[False, False])
    @example(level=1, dots=3, rewards=[True])
    @example(level=1, dots=5, rewards=[False])  # at a Prospect's cap
    def test_a_reward_costs_no_point_and_names_the_gm_who_gave_it(
        self, level: int, dots: int, rewards: list[bool]
    ) -> None:
        """``award_stat_raise``: a staff GM with no tenure may give one too."""
        self.at_level(level)
        self.start_at(dots)
        rating, given_by = dots * DOT, []
        for by_a_player_gm in rewards:
            tenure = RosterTenure.objects.get(pk=self.tenure_pk) if by_a_player_gm else None
            if rating >= cap_at(level):
                with self.assertRaises(ValueError):
                    award_stat_raise(self.sheet, self.stat, granting_tenure=tenure)
            else:
                award_stat_raise(self.sheet, self.stat, granting_tenure=tenure)
                given_by.append(tenure.pk if tenure else None)
                rating += DOT
            self.assertEqual(self.rating(), rating)
        self.assertEqual(
            self.history(TraitChangeSource.GM_GRANT),
            [((dots + n) * DOT, (dots + n + 1) * DOT) for n in range(len(given_by))],
        )
        rows = CharacterTraitChange.objects.filter(character_sheet=self.sheet).order_by("pk")
        self.assertEqual([row.granting_tenure_id for row in rows], given_by)
        self.assertEqual(available_stat_points(self.sheet), level - 1)
