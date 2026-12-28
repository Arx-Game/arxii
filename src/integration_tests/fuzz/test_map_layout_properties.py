"""Fuzz: rooms numbered neighborhood by neighborhood come together on one map (#6002).

From the owner's ruling of 2026-12-27 and ``world.areas.map_layout``: a city whose areas were
each numbered for themselves goes back together along its exits, so that every exit points the
way it is named, no two rooms share a square, and rooms already on the map do not move.
"""

from __future__ import annotations

from django.test import SimpleTestCase
from hypothesis import given, settings, strategies as st

from world.areas.map_layout import MapRoom, MapWay, lay_out, points_right

SIDE = 6
squares = st.sets(
    st.tuples(st.integers(0, SIDE - 1), st.integers(0, SIDE - 1)), min_size=2, max_size=24
)
#: Which area each square falls in, and how far off each area's own numbering is.
owners = st.lists(st.integers(0, 3), min_size=SIDE * SIDE, max_size=SIDE * SIDE)
offsets = st.lists(st.tuples(st.integers(-9, 9), st.integers(-9, 9)), min_size=4, max_size=4)


def city(cells, owner, offset):
    """The city's rooms, numbered area by area, and an exit between every two neighbors."""
    ids = {cell: n for n, cell in enumerate(sorted(cells))}
    rooms = []
    for (x, y), pk in ids.items():
        area = owner[x * SIDE + y]
        rooms.append(MapRoom(pk, area, x + offset[area][0], y + offset[area][1], 0))
    ways = [
        MapWay(ids[x, y], ids[x + dx, y + dy], dx, dy)
        for x, y in ids
        for dx, dy in ((1, 0), (0, 1))
        if (x + dx, y + dy) in ids
    ]
    return rooms, ways


class MapLayoutProperties(SimpleTestCase):
    @settings(max_examples=200, deadline=None)
    @given(cells=squares, owner=owners, offset=offsets)
    def test_a_city_goes_back_together_along_its_exits(self, cells, owner, offset) -> None:
        rooms, ways = city(cells, owner, offset)
        placed = lay_out(rooms, ways)
        self.assertEqual(set(placed), {room.pk for room in rooms})
        self.assertEqual(len(set(placed.values())), len(rooms))
        # A second time changes nothing.
        again = [MapRoom(r.pk, r.group, *placed[r.pk], 0) for r in rooms]
        self.assertEqual(self._apart(lay_out(again, ways)), self._apart(placed))

    @settings(max_examples=200, deadline=None)
    @given(owner=owners, offset=offsets)
    def test_every_exit_of_a_full_city_points_the_way_it_is_named(self, owner, offset) -> None:
        cells = {(x, y) for x in range(SIDE) for y in range(SIDE)}
        rooms, ways = city(cells, owner, offset)
        placed = lay_out(rooms, ways)
        for way in ways:
            self.assertTrue(points_right(placed[way.start], placed[way.end], way))

    @settings(max_examples=200, deadline=None)
    @given(cells=squares, owner=owners, offset=offsets)
    def test_rooms_already_on_the_map_do_not_move(self, cells, owner, offset) -> None:
        rooms, ways = city(cells, owner, offset)
        standing = {room.pk: (room.x, room.y) for room in rooms if room.group == 0}
        placed = lay_out(rooms, ways, base=0)
        self.assertEqual({pk: placed[pk] for pk in standing}, standing)

    def test_an_area_with_a_far_room_and_a_longer_street_still_lines_up(self) -> None:
        """The land outside the walls of a whole city.

        The outside runs down the town's east side as rooms 21, 22, 23, and room 24 of the
        same area stands past the town's west side. The town is a room taller than the
        outside, so the street from its south-east corner to room 23 is the longer one.
        """
        town = {(x, y): 10 * (x + 1) + y + 100 for x in range(3) for y in range(4)}
        rooms = [MapRoom(pk, "town", x, y, 0) for (x, y), pk in town.items()]
        outside = {21: (5, 9), 22: (5, 8), 23: (5, 7), 24: (4, 8), 25: (6, 8)}
        rooms += [MapRoom(pk, "outside", x, y, 0) for pk, (x, y) in outside.items()]
        ways = [
            MapWay(pk, town[x + dx, y + dy], dx, dy)
            for (x, y), pk in town.items()
            for dx, dy in ((1, 0), (0, 1))
            if (x + dx, y + dy) in town
        ]
        ways += [
            MapWay(21, 22, 0, -1),
            MapWay(22, 23, 0, -1),
            MapWay(22, 25, 1, 0),
            MapWay(town[2, 3], 22, 1, 0),
            MapWay(town[2, 0], 23, 1, 0),
            MapWay(town[0, 2], 24, -1, 0),
        ]
        placed = lay_out(rooms, ways)
        self.assertEqual(len(set(placed.values())), len(rooms))
        for way in ways:
            self.assertTrue(points_right(placed[way.start], placed[way.end], way), way)

    @staticmethod
    def _apart(placed):
        """The squares measured from the first room, since a whole map may sit anywhere."""
        x0, y0 = placed[min(placed)]
        return {pk: (x - x0, y - y0) for pk, (x, y) in placed.items()}
