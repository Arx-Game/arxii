"""Rules of an outfit's acclaim that hold for any outfit (#6160)."""

from __future__ import annotations

from types import SimpleNamespace

from django.test import SimpleTestCase
from hypothesis import given, strategies as st

from world.items.services.fashion_review import acclaim_for_vote, place_awards
from world.items.services.outfit_acclaim import accent_bonus_for, is_same_outfit

PIECES = st.sets(st.integers(min_value=1, max_value=30), min_size=1, max_size=12)


def _shown_with(pieces: set[int], lost: set[int]) -> SimpleNamespace:
    """An outfit last shown with ``pieces``, of which ``lost`` have since been destroyed."""
    return SimpleNamespace(
        cached_shown_pieces=[
            SimpleNamespace(
                item_instance_id=pk,
                item_instance=SimpleNamespace(destroyed_at="gone" if pk in lost else None),
            )
            for pk in sorted(pieces)
        ]
    )


class TheSameOutfit(SimpleTestCase):
    @given(shown=PIECES, now=PIECES, lost=PIECES)
    def test_it_is_the_same_while_at_least_half_of_the_shown_pieces_remain(
        self, shown: set[int], now: set[int], lost: set[int]
    ) -> None:
        kept = sum(1 for pk in shown if pk in now and pk not in lost)
        self.assertEqual(is_same_outfit(_shown_with(shown, lost), now), kept >= len(shown) / 2)


class TheAccentBonus(SimpleTestCase):
    @given(acclaim=st.integers(min_value=0, max_value=10_000))
    def test_it_is_the_number_of_steps_reached(self, acclaim: int) -> None:
        reached = sum(1 for step in (5, 15, 45, 100, 200) if acclaim >= step)
        self.assertEqual(accent_bonus_for(acclaim), reached)


class AVoteInTheFashionReview(SimpleTestCase):
    """#6166: the acclaim of a vote and of a place at the count."""

    @given(level=st.integers(min_value=-2, max_value=4), standing=st.integers(0, 3))
    def test_standing_lifts_a_success_and_never_a_failure(self, level: int, standing: int) -> None:
        worth = acclaim_for_vote(level, standing)
        if level <= 0:
            self.assertEqual(worth, 0)
        else:
            self.assertEqual(worth, {1: 1, 2: 2, 3: 4}.get(level + standing, 10))

    @given(scores=st.lists(st.integers(min_value=0, max_value=6), max_size=25))
    def test_equals_get_the_same_award_and_ten_places_have_one(self, scores: list[int]) -> None:
        awards = place_awards(dict(enumerate(scores)))
        for outfit, score in enumerate(scores):
            better = sum(1 for other in scores if other > score)
            award = 0 if score == 0 or better >= 10 else 2 if better == 0 else 1
            self.assertEqual(awards.get(outfit, 0), award)
