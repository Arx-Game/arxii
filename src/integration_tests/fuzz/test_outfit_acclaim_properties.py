"""Rules of an outfit's acclaim that hold for any outfit (#6160)."""

from __future__ import annotations

from types import SimpleNamespace

from django.test import SimpleTestCase
from hypothesis import given, strategies as st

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

    @given(shown=PIECES, now=PIECES, added=PIECES)
    def test_adding_pieces_never_makes_it_another_outfit(
        self, shown: set[int], now: set[int], added: set[int]
    ) -> None:
        outfit = _shown_with(shown, set())
        if is_same_outfit(outfit, now):
            self.assertTrue(is_same_outfit(outfit, now | added))


class TheAccentBonus(SimpleTestCase):
    @given(acclaim=st.integers(min_value=0, max_value=10_000))
    def test_it_is_the_number_of_steps_reached(self, acclaim: int) -> None:
        reached = sum(1 for step in (5, 15, 45, 100, 200) if acclaim >= step)
        self.assertEqual(accent_bonus_for(acclaim), reached)
