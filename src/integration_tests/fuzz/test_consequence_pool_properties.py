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

from types import SimpleNamespace

from hypothesis import example, given, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.types import WeightedConsequence
from world.character_sheets.factories import CharacterSheetFactory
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
from world.distinctions.models import CharacterDistinction
from world.distinctions.types import DistinctionOrigin
from world.traits.factories import CheckOutcomeFactory

LEVELS = (-1, 1, 6)
DRAWS = 1500

#: A pool: the level each row sits at. A child also says which parent rows it leaves out.
pool_rows = st.lists(st.sampled_from(LEVELS), max_size=4)


class WhichRowsAPoolFires(HypothesisTestCase):
    @given(
        parent=st.one_of(st.none(), pool_rows),
        own=pool_rows,
        left_out=st.sets(st.integers(0, 3)),
        tier=st.one_of(st.none(), st.sampled_from(LEVELS)),
    )
    @example(parent=None, own=[1, -1], left_out=set(), tier=None)
    @example(parent=[1, -1], own=[1], left_out=set(), tier=None)
    @example(parent=[1, -1], own=[1], left_out={0}, tier=None)
    @example(parent=[1, 6], own=[6, -1], left_out=set(), tier=6)
    @example(parent=None, own=[1], left_out=set(), tier=6)
    def test_every_row_that_applies_grants_what_it_names_and_no_other_does(
        self, parent: list[int] | None, own: list[int], left_out: set[int], tier: int | None
    ) -> None:
        sheet = CharacterSheetFactory()
        tiers = {
            level: CheckOutcomeFactory(name=f"<tier {level}>", success_level=level)
            for level in LEVELS
        }
        parent_pool = None if parent is None else ConsequencePoolFactory(name="<parent>")
        pool = ConsequencePoolFactory(name="<pool>", parent=parent_pool)
        written: list[tuple[int, Consequence, object]] = []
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

        assert resolve_pool_consequences(pool) == [consequence for _, consequence, _ in written]

        context = ResolutionContext(character=sheet.character)
        if tier is None:
            applied = apply_pool_deterministically(pool=pool, context=context)
        else:
            applied = apply_pool_for_tier(pool=pool, outcome_tier=tiers[tier], context=context)

        fired = [granted for level, _, granted in written if tier in (None, level)]
        assert [effect.applied for effect in applied] == [True] * len(fired)
        held = CharacterDistinction.objects.filter(character=sheet)
        assert {row.distinction for row in held} == set(fired)
        assert {(row.rank, row.origin) for row in held} <= {(1, DistinctionOrigin.CONSEQUENCE_POOL)}

    @given(rows=pool_rows, landed=st.sampled_from(LEVELS))
    @example(rows=[1, -1], landed=1)
    @example(rows=[1], landed=-1)
    @example(rows=[], landed=1)
    def test_a_draw_applies_the_one_row_it_landed_on(self, rows: list[int], landed: int) -> None:
        character = CharacterSheetFactory().character
        tiers = {
            level: CheckOutcomeFactory(name=f"<tier {level}>", success_level=level)
            for level in LEVELS
        }
        granting = [
            self._granting_row(tiers[level], f"<row {index}>") for index, level in enumerate(rows)
        ]
        pending = select_consequence_from_result(
            character,
            make_check_result(landed, outcome=tiers[landed]),
            [consequence for consequence, _ in granting],
        )

        applied = apply_resolution(pending, ResolutionContext(character=character))

        held = {row.distinction for row in CharacterDistinction.objects.all()}
        # #5381: a level above Critical Success with no row reads a lower success's.
        reads = {landed, 1} if landed > 2 and landed not in rows else {landed}
        landed_on = [
            granted for (_, granted), level in zip(granting, rows, strict=True) if level in reads
        ]
        assert len(applied) == len(held) == min(1, len(landed_on))
        assert held <= set(landed_on)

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

    @given(
        drawn=st.lists(st.tuples(st.integers(1, 9), st.booleans()), min_size=1, max_size=5),
        landed=st.integers(0, 4),
        rollmod=st.integers(-3, 3),
    )
    @example(drawn=[(9, True), (5, False), (1, False)], landed=0, rollmod=1)
    @example(drawn=[(9, True), (5, False)], landed=0, rollmod=0)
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
    @example(weights=[1, 9])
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
