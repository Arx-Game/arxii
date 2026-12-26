"""Fuzz: which rows of a consequence pool fire and which row a draw keeps (#5697).

The rules, from the docstrings of ``world.checks.consequence_resolution`` and
``world.checks.outcome_utils`` and from #2037 (a consequence may grant a distinction):

- A pool fired without a roll applies every row it holds. A child pool "walks parent pool
  first (in declaration order, skipping is_excluded rows from the child), then child pool
  entries".
- A pool fired at a known tier applies the rows at that tier and no other.
- A draw that lands on a result the character is protected from gives "the worst non-loss
  alternative": the lowest weight among the rows that do not kill. The protection is a
  positive roll modifier, and with nothing milder the result stands.
- A draw picks by weight, and a row of weight 0 counts as weight 1.
"""

from __future__ import annotations

from collections.abc import Collection
from types import SimpleNamespace

from django.test import tag
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.models import ConsequencePool
from actions.services import get_effective_consequences
from actions.types import WeightedConsequence
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.checks.consequence_resolution import (
    apply_pool_deterministically,
    apply_pool_for_tier,
    apply_resolution,
    resolve_pool_consequences,
    select_consequence_from_result,
)
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import ConsequenceEffectFactory, ConsequenceFactory
from world.checks.models import Consequence
from world.checks.outcome_utils import (
    build_outcome_display,
    filter_character_loss,
    select_weighted,
)
from world.checks.test_helpers import make_check_result
from world.checks.types import ResolutionContext
from world.distinctions.factories import DistinctionFactory
from world.distinctions.models import CharacterDistinction, Distinction
from world.distinctions.types import DistinctionOrigin
from world.mechanics.types import AppliedEffect
from world.traits.factories import CheckOutcomeFactory
from world.traits.models import CheckOutcome

LEVELS = (-1, 1, 6)
DRAWS = 1500

#: A pool: the level each row sits at. A child also says which parent rows it leaves out.
pool_rows = st.lists(st.sampled_from(LEVELS), max_size=4)


class WhichRowsAPoolFires(HypothesisTestCase):
    @settings(max_examples=30)
    @given(
        parent=st.one_of(st.none(), pool_rows),
        own=pool_rows,
        left_out=st.sets(st.integers(0, 3)),
    )
    @example(parent=None, own=[], left_out=set())
    @example(parent=None, own=[1, -1, 6], left_out=set())
    @example(parent=[1], own=[1], left_out=set())
    @example(parent=[1, -1], own=[1], left_out={0})
    def test_a_pool_fires_every_row_it_holds_its_parents_first(
        self, parent: list[int] | None, own: list[int], left_out: set[int]
    ) -> None:
        sheet = CharacterSheetFactory()
        tiers = self._tiers()
        pool, written = self._pool(tiers, own, parent, left_out)

        assert resolve_pool_consequences(pool) == [consequence for _, consequence, _ in written]

        applied = apply_pool_deterministically(
            pool=pool, context=ResolutionContext(character=sheet.character)
        )

        self._assert_granted(sheet, applied, [granted for _, _, granted in written])

    @settings(max_examples=30)
    @given(
        parent=st.one_of(st.none(), pool_rows),
        own=pool_rows,
        left_out=st.sets(st.integers(0, 3)),
        tier=st.sampled_from(LEVELS),
    )
    @example(parent=[1, 6], own=[6, -1], left_out=set(), tier=6)
    @example(parent=None, own=[6, 1], left_out=set(), tier=6)
    @example(parent=None, own=[1], left_out=set(), tier=6)
    def test_a_pool_fired_at_a_known_tier_fires_the_rows_at_that_tier_alone(
        self, parent: list[int] | None, own: list[int], left_out: set[int], tier: int
    ) -> None:
        sheet = CharacterSheetFactory()
        tiers = self._tiers()
        pool, written = self._pool(tiers, own, parent, left_out)

        applied = apply_pool_for_tier(
            pool=pool,
            outcome_tier=tiers[tier],
            context=ResolutionContext(character=sheet.character),
        )

        self._assert_granted(
            sheet, applied, [granted for level, _, granted in written if level == tier]
        )

    @settings(max_examples=30)
    @given(rows=pool_rows, landed=st.sampled_from(LEVELS))
    @example(rows=[1, -1], landed=1)
    @example(rows=[1], landed=-1)
    @example(rows=[], landed=1)
    def test_a_draw_applies_the_one_row_it_landed_on(self, rows: list[int], landed: int) -> None:
        sheet = CharacterSheetFactory()
        tiers = self._tiers()
        pool, written = self._pool(tiers, rows)

        pending = select_consequence_from_result(
            sheet.character,
            make_check_result(landed, outcome=tiers[landed]),
            get_effective_consequences(pool),
        )
        applied = apply_resolution(pending, ResolutionContext(character=sheet.character))

        # #5381: a level above Critical Success with no row reads a lower success's.
        reads = {landed, 1} if landed > 2 and landed not in rows else {landed}
        landed_on = [granted for level, _, granted in written if level in reads]
        held = [row.distinction for row in CharacterDistinction.objects.all()]
        assert set(held) <= set(landed_on)
        assert len(held) == min(1, len(landed_on))
        self._assert_granted(sheet, applied, held)

    @tag("regression")
    def test_a_row_that_staff_edit_keeps_its_place(self) -> None:
        """Regression for #5680. Postgres answers an unordered read with an edited row last."""
        tiers = self._tiers()
        pool, written = self._pool(tiers, [1, -1], parent=[6, 1])
        expected = [consequence for _, consequence, _ in written]
        for place, edited_pool in ((0, pool.parent), (2, pool)):
            expected[place] = self._granting_row(tiers[1], f"<new row {place}>")[0]
            row = edited_pool.entries.earliest("pk")
            row.consequence = expected[place]
            row.save()

        assert resolve_pool_consequences(pool) == expected

    @staticmethod
    def _tiers() -> dict[int, CheckOutcome]:
        return {
            level: CheckOutcomeFactory(name=f"<tier {level}>", success_level=level)
            for level in LEVELS
        }

    def _pool(
        self,
        tiers: dict[int, CheckOutcome],
        own: list[int],
        parent: list[int] | None = None,
        left_out: Collection[int] = (),
    ) -> tuple[ConsequencePool, list[tuple[int, Consequence, Distinction]]]:
        """A pool, and the rows it should fire in order, each with its level and its grant."""
        parent_pool = None if parent is None else ConsequencePoolFactory(name="<parent>")
        pool = ConsequencePoolFactory(name="<pool>", parent=parent_pool)
        written = []
        for index, level in enumerate(parent or ()):
            row = self._granting_row(tiers[level], f"<parent row {index}>")
            ConsequencePoolEntryFactory(pool=parent_pool, consequence=row[0])
            if index in left_out:
                ConsequencePoolEntryFactory(pool=pool, consequence=row[0], is_excluded=True)
            else:
                written.append((level, *row))
        for index, level in enumerate(own):
            row = self._granting_row(tiers[level], f"<own row {index}>")
            ConsequencePoolEntryFactory(pool=pool, consequence=row[0])
            written.append((level, *row))
        return pool, written

    @staticmethod
    def _assert_granted(
        sheet: CharacterSheet, applied: list[AppliedEffect], fired: list[Distinction]
    ) -> None:
        """Each row that fired granted its own distinction, at rank 1, and nothing else did."""
        assert isinstance(applied, list), "a lazy answer would fire nothing for some callers"
        assert [effect.applied for effect in applied] == [True] * len(fired)
        held = CharacterDistinction.objects.filter(character=sheet)
        assert sorted((row.distinction_id, row.rank, row.origin) for row in held) == sorted(
            (granted.pk, 1, DistinctionOrigin.CONSEQUENCE_POOL) for granted in fired
        )

    @staticmethod
    def _granting_row(tier, name: str):
        """A row at ``tier`` whose one effect grants a distinction of its own."""
        distinction = DistinctionFactory(name=name)
        consequence = ConsequenceFactory(outcome_tier=tier, label=name)
        ConsequenceEffectFactory(
            consequence=consequence,
            effect_type=EffectType.GRANT_DISTINCTION,
            target=EffectTarget.SELF,
            distinction=distinction,
        )
        return consequence, distinction


class WhichRowADrawKeeps(HypothesisTestCase):
    @staticmethod
    def _rows(drawn: list[tuple[int, bool]]) -> list[WeightedConsequence]:
        return [
            WeightedConsequence(
                consequence=Consequence(label=f"<row {index}>"), weight=weight, character_loss=loss
            )
            for index, (weight, loss) in enumerate(drawn)
        ]

    @settings(max_examples=30)
    @given(
        drawn=st.lists(st.tuples(st.integers(1, 9), st.booleans()), min_size=1, max_size=5),
        landed=st.integers(0, 4),
        rollmod=st.integers(-3, 3),
    )
    @example(drawn=[(9, True), (5, False), (1, False)], landed=0, rollmod=1)
    @example(drawn=[(10, True), (3, False)], landed=0, rollmod=5)
    @example(drawn=[(9, True), (5, False)], landed=0, rollmod=0)
    @example(drawn=[(9, True), (5, False)], landed=0, rollmod=-2)
    @example(drawn=[(5, False), (3, False)], landed=0, rollmod=0)
    @example(drawn=[(9, True), (5, True)], landed=0, rollmod=5)
    @example(drawn=[(9, False), (1, False)], landed=0, rollmod=5)
    def test_protection_swaps_a_death_for_the_worst_result_that_is_not_one(
        self, drawn: list[tuple[int, bool]], landed: int, rollmod: int
    ) -> None:
        sheet = CharacterSheetFactory(rollmod=rollmod)
        rows = self._rows(drawn)
        selected = rows[landed % len(rows)]

        kept = filter_character_loss(sheet.character, selected, rows)

        survivable = [row for row in rows if not row.character_loss]
        if selected.character_loss and rollmod > 0 and survivable:
            assert kept in survivable
            assert kept.weight == min(row.weight for row in survivable)
        else:
            assert kept is selected

    @given(weights=st.lists(st.integers(0, 9), min_size=1, max_size=4))
    @example(weights=[0])
    @example(weights=[0, 1])
    @example(weights=[1])
    @example(weights=[1, 99])
    def test_a_draw_follows_the_weights(self, weights: list[int]) -> None:
        rows = self._rows([(weight, False) for weight in weights])
        counted = [weight or 1 for weight in weights]

        # Hypothesis seeds the random module for each example, so the counts repeat.
        landed = [select_weighted(rows).consequence.label for _ in range(DRAWS)]

        for row, weight in zip(rows, counted, strict=True):
            share = landed.count(row.consequence.label) / DRAWS
            # Six standard deviations of the widest share a row can have.
            assert abs(share - weight / sum(counted)) < 0.08

    @given(
        labels=st.lists(st.sampled_from("abc"), min_size=1, max_size=5),
        landed=st.integers(0, 4),
        saved=st.booleans(),
        tier=st.sampled_from([None, "<Success>"]),
    )
    @example(labels=["a", "a"], landed=1, saved=True, tier="<Success>")
    @example(labels=["a", "b"], landed=1, saved=True, tier="<Success>")
    @example(labels=["a"], landed=0, saved=True, tier="<Success>")
    @example(labels=["a"], landed=0, saved=True, tier=None)
    @example(labels=["a", "b"], landed=1, saved=False, tier=None)
    def test_a_displayed_draw_lists_every_row_and_marks_the_one_that_landed(
        self, labels: list[str], landed: int, saved: bool, tier: str | None
    ) -> None:
        # Two saved rows may share their words; rows never saved are told apart by them.
        words = labels if saved else sorted(set(labels))
        rows = [
            SimpleNamespace(
                pk=index if saved else None,
                label=label,
                weight=2,
                outcome_tier=None if tier is None else SimpleNamespace(name=tier),
            )
            for index, label in enumerate(words, start=1)
        ]
        selected = rows[landed % len(rows)]

        shown = build_outcome_display(rows, selected, default_tier_name="<no tier>")

        assert [(row.label, row.tier_name, row.is_selected) for row in shown] == [
            (row.label, tier or "<no tier>", row is selected) for row in rows
        ]
        # A draw from no rows still shows what it landed on.
        (alone,) = build_outcome_display([], selected)
        assert (alone.label, alone.is_selected) == (selected.label, True)
