"""Property: the order apartment halls fill in (#5819, the owner's layout rules).

20 bedrooms a hall; central, then the eight directions clockwise from north; then the next
floor; 20 floors; then the next building.
"""

from __future__ import annotations

from django.test import SimpleTestCase
from hypothesis import example, given, strategies as st

from world.apartments.constants import Wing
from world.apartments.services import HallPlace, hall_index, hall_place

_BEDROOMS = 20
_HALLS_A_FLOOR = 9
_FLOORS = 20


class HallOrderFuzz(SimpleTestCase):
    @given(st.integers(min_value=0, max_value=100_000))
    @example(0)
    @example(20)
    @example(180)
    @example(3600)
    def test_the_nth_resident_lands_where_the_rules_say(self, before: int) -> None:
        """``before`` residents came first; halls of 20 fill in order."""
        halls_full = before // _BEDROOMS
        place = hall_place(halls_full)
        floors_full = halls_full // _HALLS_A_FLOOR
        self.assertEqual(place.building, floors_full // _FLOORS + 1)
        self.assertEqual(place.floor, floors_full % _FLOORS + 1)
        self.assertEqual(place.wing, halls_full % _HALLS_A_FLOOR)
        self.assertEqual(hall_index(place), halls_full)

    def test_the_named_thresholds(self) -> None:
        self.assertEqual(
            [wing.label for wing in Wing],
            [
                "Central",
                "North",
                "Northeast",
                "East",
                "Southeast",
                "South",
                "Southwest",
                "West",
                "Northwest",
            ],
        )
        self.assertEqual(hall_place(20 // _BEDROOMS), HallPlace(1, 1, Wing.NORTH))
        self.assertEqual(hall_place(180 // _BEDROOMS), HallPlace(1, 2, Wing.CENTRAL))
        self.assertEqual(hall_place(3600 // _BEDROOMS), HallPlace(2, 1, Wing.CENTRAL))
