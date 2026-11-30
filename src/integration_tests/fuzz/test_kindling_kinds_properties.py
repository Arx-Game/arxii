"""Fuzz: kinds of kindling source add, and sources of one kind do not (#3771).

Rule 13 of #3771, in the maintainer's words: "Let's have kindling stack from different sources
of another type. kindling from people, kindling from room, kindling from mantle, whatever. If
you scare 30 dudes and another is being tortured and another is in despair or whatever and the
room is abyssal, that's 2 (ppl + room) not 35 or whatever"

``_result`` is the one place the sources of a resonance are combined. It reads only what it is
handed, so the rows here are built unsaved and no database is touched. The kinds are the ones a
kindling row can carry (``KindlingKind``) and the two a live kindling carries, encouragement (a
Rally) and the game master (``KindlingSource``). The expected strength is worked out here from
the rule and from the spec's technical design: "``_result`` takes the strongest contribution of
each kind (a live Rally is encouragement, a GM's is game master), and adds them. The total
across kinds is capped at the highest strength staff have written." Where staff have not written
the summed rank, the plan's seventh applied decision reads the highest written rank below it.
"""

from __future__ import annotations

import unittest

from hypothesis import example, given, strategies as st

from world.magic.constants import KindlingKind, KindlingSource
from world.magic.models import KindledStrengthTier, Resonance
from world.magic.services.kindling import _Contribution, _result

KINDS: tuple[str, ...] = (*KindlingKind.values, *KindlingSource.values)


@st.composite
def written_ranks_and_sources(draw: st.DrawFn) -> tuple[list[int], list[tuple[str, int, bool]]]:
    """The ranks staff have written, and the sources feeding a resonance.

    Each source is ``(kind, rank, from a situation row)``. A source's rank is always a written
    one: a rank with no strength row gives nothing, so it never becomes a source.
    """
    ranks = sorted(draw(st.sets(st.integers(1, 12), min_size=1, max_size=6)))
    source = st.tuples(st.sampled_from(KINDS), st.sampled_from(ranks), st.booleans())
    return ranks, draw(st.lists(source, max_size=40))


def _expected_rank(sources: list[tuple[str, int]], ranks: list[int]) -> int | None:
    """The strongest of each kind, added, read as the highest written rank at or below it."""
    kinds = {kind for kind, _rank in sources}
    if not kinds:
        return None
    total = sum(max(rank for kind, rank in sources if kind == wanted) for wanted in kinds)
    return max(rank for rank in ranks if rank <= total)


def _rank_of(tier: KindledStrengthTier | None) -> int | None:
    return None if tier is None else tier.rank


class KindsOfSourceAdd(unittest.TestCase):
    @given(written_ranks_and_sources())
    # The maintainer's own case: thirty frightened people, one tortured and one in despair are
    # one kind of source, and the room is a second: "that's 2 (ppl + room) not 35".
    @example(([1, 2, 3], [(KindlingKind.PEOPLE, 1, True)] * 32 + [(KindlingKind.PLACE, 1, True)]))
    # Three kinds that pass the highest written strength stop at it.
    @example(
        (
            [1, 2, 3],
            [
                (KindlingKind.PEOPLE, 3, True),
                (KindlingKind.PLACE, 3, True),
                (KindlingSource.RALLY, 3, False),
            ],
        )
    )
    # A sum staff have not written reads the highest written rank below it.
    @example(([1, 4], [(KindlingKind.YOURSELF, 1, True), (KindlingSource.GM, 1, False)]))
    def test_the_strongest_of_each_kind_is_added_up_to_the_highest_written_rank(
        self, drawn: tuple[list[int], list[tuple[str, int, bool]]]
    ) -> None:
        """Rule 13: "that's 2 (ppl + room) not 35 or whatever".

        The strength is the sum of each kind's strongest source, capped at the highest written
        rank. The same rule gives the strength without the place (what the place adds is scaled
        by the character's share, so it is read apart) and the strength of the situation rows
        alone.
        """
        ranks, sources = drawn
        by_rank = {rank: KindledStrengthTier(rank=rank, name=f"Rank {rank}") for rank in ranks}
        # ``_result`` only asks whether a source came from a situation row, and keeps the row.
        row = object()
        contributions = [
            _Contribution(
                rank=rank,
                reasons=(f"source {index}",),
                situation=row if from_row else None,
                kind=kind,
            )
            for index, (kind, rank, from_row) in enumerate(sources)
        ]

        result = _result(Resonance(name="Dread"), contributions, by_rank)

        every = [(kind, rank) for kind, rank, _from_row in sources]
        unplaced = [(kind, rank) for kind, rank in every if kind != KindlingKind.PLACE]
        fed = [(kind, rank) for kind, rank, from_row in sources if from_row]
        self.assertEqual(_rank_of(result.tier), _expected_rank(every, ranks))
        self.assertEqual(_rank_of(result.unplaced_tier), _expected_rank(unplaced, ranks))
        self.assertEqual(_rank_of(result.fed_tier), _expected_rank(fed, ranks))
