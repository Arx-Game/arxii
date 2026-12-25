"""Fuzz: what a character's trait reads, and the points and rank a number is worth (#5697).

The rules come from ``docs/systems/traits.md`` and the docstrings of
``world.traits.handlers`` and ``world.traits.models``:

    ``get_base_trait_value``: "the base value of a trait without modifiers
        (case-insensitive)", "0 if not set". "A save after the cache loaded reaches it; a miss
        leaves nothing behind (#5010)."
    ``get_trait_value``: "For stats and skills, this includes modifiers from distinctions, in
        the trait's stored units: a +10 on a skill is +10 shown" (#4820). A language or other
        trait "reads its stored value alone".
    ``PointConversionRange``: each level of a trait is worth the points of the range it falls
        in, and two ranges of one type never overlap.
    ``CheckRank``: "The highest rung the points reach; the lowest rung for points below the
        ladder", and points past the top stay on its rung. ``world.checks.slide.load_ranks``:
        each rank N has a "mirror, rank -N, starting at -baseline(N)" (#5350).
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from core.table_cache import forget_all_table_reads
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierLane
from world.checks.modifier_models import ModifierLevelBaseline
from world.distinctions.factories import DistinctionEffectFactory, DistinctionFactory
from world.distinctions.services import grant_distinction
from world.distinctions.types import DistinctionOrigin
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.models import CharacterModifier
from world.traits.factories import TraitFactory, ensure_check_rank
from world.traits.handlers import DefaultTraitValue
from world.traits.models import (
    CharacterTraitValue,
    CheckRank,
    PointConversionRange,
    Trait,
    TraitType,
)

SET, SAVE, DELETE, READ = "set", "save", "delete", "read"
WHICH = tuple(TraitType.values)
#: Only a stat and a skill can be modified (#4820).
MODIFIED = {TraitType.STAT, TraitType.SKILL}


def any_case(name: str, uppers: list[bool]) -> str:
    return "".join(
        letter.upper() if uppers[index % len(uppers)] else letter
        for index, letter in enumerate(name)
    )


class WhatATraitReads(HypothesisTestCase):
    """One trait of every type, each with a modifier target a card can land on."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        category = ModifierCategoryFactory(name="stat")
        cls.traits = {}
        for trait_type in WHICH:
            trait = TraitFactory(name=f"probe {trait_type}", trait_type=trait_type)
            target = ModifierTargetFactory(
                category=category, name=f"probe_{trait_type}", target_trait=trait
            )
            cls.traits[trait_type] = (trait.pk, trait.name, target.pk)
        cls.height_id = ModifierTargetFactory(
            category=ModifierCategoryFactory(name="height_band"), name="max_height_band_bonus"
        ).pk

    @settings(max_examples=30)
    @given(
        steps=st.lists(
            st.tuples(
                st.sampled_from([SET, SAVE, DELETE, READ]),
                st.sampled_from(WHICH),
                st.integers(1, 60),
            ),
            max_size=8,
        ),
        bonuses=st.dictionaries(st.sampled_from(WHICH), st.integers(-30, 30), max_size=3),
        uppers=st.lists(st.booleans(), min_size=1, max_size=4),
    )
    # Read before it is held, then held, then changed: the miss leaves nothing behind.
    @example(
        steps=[(READ, "skill", 1), (SAVE, "skill", 25), (SAVE, "skill", 15)],
        bonuses={"skill": 10},
        uppers=[True, False],
    )
    # Giant's Blood on a strength of 30, and on a strength never set.
    @example(steps=[(SET, "stat", 30)], bonuses={"stat": 10}, uppers=[True])
    @example(steps=[], bonuses={"stat": 10}, uppers=[False])
    @example(steps=[(SAVE, "language", 7)], bonuses={"language": 5, "other": 5}, uppers=[False])
    # A value of every type is read back (#4373), and a trait already held is set again.
    @example(
        steps=[*((SET, each, 7) for each in WHICH), (SET, "skill", 35)], bonuses={}, uppers=[False]
    )
    def test_every_read_is_the_stored_value_and_a_card_moves_only_stats_and_skills(
        self,
        steps: list[tuple[str, str, int]],
        bonuses: dict[str, int],
        uppers: list[bool],
    ) -> None:
        CharacterTraitValue.flush_instance_cache(force=True)
        sheet = CharacterSheetFactory()
        handler = sheet.character.traits
        for trait_type, bonus in bonuses.items():
            if bonus:
                card = DistinctionFactory()
                DistinctionEffectFactory(
                    distinction=card, target_id=self.traits[trait_type][2], value_per_rank=bonus
                )
                # The card also opens a height band, as Giant's Blood does.
                DistinctionEffectFactory(
                    distinction=card, target_id=self.height_id, value_per_rank=1
                )
                grant_distinction(sheet, card, origin=DistinctionOrigin.CHARACTER_CREATION)
                # Holding it writes one modifier for each of its effects.
                written = CharacterModifier.objects.filter(
                    character=sheet, source__character_distinction__distinction=card
                )
                assert dict(written.values_list("target_id", "value")) == {
                    self.traits[trait_type][2]: bonus,
                    self.height_id: 1,
                }

        stored = dict.fromkeys(WHICH, 0)
        for kind, trait_type, value in [*steps, (READ, WHICH[0], 1)]:
            trait_id, name, _target = self.traits[trait_type]
            row = CharacterTraitValue.objects.filter(character=sheet, trait_id=trait_id).first()
            if kind == SET:
                assert handler.set_trait_value(any_case(name, uppers), value)
                stored[trait_type] = value
            elif kind == SAVE:
                row = row or CharacterTraitValue(character=sheet, trait_id=trait_id)
                row.value = value
                row.save()
                stored[trait_type] = value
            elif kind == DELETE and row is not None:
                row.delete()
                stored[trait_type] = 0

            for each in WHICH:
                asked = any_case(self.traits[each][1], uppers)
                bonus = bonuses.get(each, 0) if each in MODIFIED else 0
                assert handler.get_base_trait_value(asked) == stored[each], (kind, each)
                assert handler.get_trait_value(asked) == stored[each] + bonus, (kind, each)
                assert handler.get_trait_modifier(Trait.get_by_name(asked)) == bonus, (kind, each)
                held = handler.get_trait_object(asked)
                assert isinstance(held, DefaultTraitValue) == (not stored[each])
                assert held.value == stored[each]
                assert bool(held) == bool(stored[each])

        assert not handler.set_trait_value("no such trait", 5)
        assert handler.get_trait_value("no such trait") == 0


class WhatALevelIsWorth(HypothesisTestCase):
    @settings(max_examples=25)
    @given(
        widths=st.lists(st.tuples(st.integers(1, 25), st.integers(0, 5)), min_size=1, max_size=4)
    )
    @example(widths=[(20, 1), (20, 2), (20, 3)])
    def test_each_level_pays_the_points_of_the_range_it_falls_in(
        self, widths: list[tuple[int, int]]
    ) -> None:
        PointConversionRange.objects.all().delete()
        PointConversionRange.flush_instance_cache(force=True)
        pays: list[int] = []
        for width, points in widths:
            PointConversionRange.objects.create(
                trait_type=TraitType.STAT,
                min_value=len(pays) + 1,
                max_value=len(pays) + width,
                points_per_level=points,
            )
            pays.extend([points] * width)
        # Another type's ranges are not read.
        PointConversionRange.objects.create(
            trait_type=TraitType.SKILL, min_value=1, max_value=200, points_per_level=9
        )
        for value in range(len(pays) + 1):
            assert PointConversionRange.calculate_points(TraitType.STAT, value) == sum(pays[:value])

    @settings(max_examples=30)
    @given(
        first=st.tuples(st.integers(1, 40), st.integers(1, 40)),
        second=st.tuples(st.integers(1, 40), st.integers(1, 40)),
        same_type=st.booleans(),
    )
    @example(first=(21, 40), second=(15, 25), same_type=True)
    # Touching ends share a value; the next value along does not.
    @example(first=(1, 20), second=(20, 30), same_type=True)
    @example(first=(1, 20), second=(21, 30), same_type=True)
    @example(first=(1, 20), second=(15, 25), same_type=False)
    def test_two_ranges_of_one_type_never_share_a_value(
        self, first: tuple[int, int], second: tuple[int, int], same_type: bool
    ) -> None:
        PointConversionRange.objects.all().delete()
        low, high = sorted(first)
        PointConversionRange.objects.create(
            trait_type=TraitType.STAT, min_value=low, max_value=high, points_per_level=1
        )
        added = PointConversionRange(
            trait_type=TraitType.STAT if same_type else TraitType.SKILL,
            min_value=second[0],
            max_value=second[1],
            points_per_level=1,
        )
        shared = set(range(low, high + 1)) & set(range(second[0], second[1] + 1))

        refused = second[0] > second[1] or (same_type and bool(shared))
        try:
            added.clean()
        except ValidationError:
            assert refused
        else:
            assert not refused


class TheRankANumberReaches(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        gaps=st.lists(st.integers(1, 40), min_size=1, max_size=5),
        roller=st.integers(-10, 230),
        target=st.integers(-10, 230),
    )
    @example(gaps=[10, 15, 25], roller=30, target=15)
    @example(gaps=[10, 15, 25], roller=5, target=30)
    @example(gaps=[10, 15, 25], roller=25, target=24)
    @example(gaps=[10, 15, 25], roller=230, target=-10)
    def test_it_is_the_highest_rung_reached_and_the_difference_is_rungs(
        self, gaps: list[int], roller: int, target: int
    ) -> None:
        ModifierLevelBaseline.objects.all().delete()
        CheckRank.objects.all().delete()
        for model in (ModifierLevelBaseline, CheckRank):
            model.flush_instance_cache(force=True)
        forget_all_table_reads()
        starts = [0]
        ensure_check_rank(0, "Rung 0")
        for rung, gap in enumerate(gaps, start=1):
            starts.append(starts[-1] + gap)
            ModifierLevelBaseline.objects.create(
                lane=ModifierLane.CHECK, level=rung, baseline=starts[-1]
            )
            ensure_check_rank(rung, f"Rung {rung}")

        # Every rung and its mirror below zero, lowest first.
        ladder = sorted(
            {(start, rung) for rung, start in enumerate(starts)}
            | {(-start, -rung) for rung, start in enumerate(starts)}
        )

        def rung_of(points: int) -> int:
            return max((rung for start, rung in ladder if start <= points), default=ladder[0][1])

        reached = CheckRank.get_rank_for_points(roller)
        assert reached.rank == rung_of(roller)
        if reached.rank >= 0:
            assert reached.name == f"Rung {reached.rank}"
        assert CheckRank.get_rank_difference(roller, target) == rung_of(roller) - rung_of(target)
