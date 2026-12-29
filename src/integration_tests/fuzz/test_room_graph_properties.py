"""Fuzz: walking the exits between rooms, as properties (#2163, #2223, #2449).

From the docstrings of ``find_route`` and ``stranded_rooms``: a route is the exits to walk, in
order, through rooms on the public list only, whatever areas they are in, and none longer than
``TRAVEL_MAX_HOPS``; the rooms a builder would cut off are the ones no exit joins to the
building's own way in, in either direction, once a room or some exits are gone.

From #6062: a route takes no locked exit and enters no room staff have not opened. Whoever
keeps taking the exit their directions mark arrives, whatever wrong turns they took before.
"""

from __future__ import annotations

from django.test import override_settings
from evennia.objects.models import ObjectDB
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from evennia_extensions.models import ExitProfile
from world.areas.directions import current_directions, follow_directions, start_directions
from world.areas.factories import AreaFactory
from world.areas.grid_services import create_exit, stranded_rooms
from world.areas.positioning.travel import find_route

ROOMS = 5
MAX_HOPS = 3
room_numbers = st.integers(min_value=0, max_value=ROOMS - 1)
#: One-way exits, as (from, to).
exits = st.lists(
    st.tuples(room_numbers, room_numbers).filter(lambda way: way[0] != way[1]),
    max_size=8,
    unique=True,
)
LINE = [(0, 1), (1, 2), (2, 3), (3, 4)]


def steps_to(ways: set[tuple[int, int]], start: int, goal: int) -> int | None:
    """The fewest exits from one room to the other, widening one exit at a time."""
    reached = {start}
    for steps in range(ROOMS):
        if goal in reached:
            return steps
        reached |= {b for a, b in ways if a in reached}
    return None


class RoomGraphProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.area_ids = [AreaFactory(name=name).pk for name in ("Upper Ward", "Lower Ward")]

    def _dig(
        self,
        ways: list[tuple[int, int]],
        private: set[int],
        drafts: frozenset[int] = frozenset(),
        locked: frozenset[int] = frozenset(),
    ) -> tuple[list, dict]:
        rooms = [
            RoomProfileFactory(
                area_id=self.area_ids[n % 2],
                is_public=n not in private,
            ).objectdb
            for n in range(ROOMS)
        ]
        dug = {
            way: create_exit(
                name=f"way {n}", aliases=(), source=rooms[way[0]], destination=rooms[way[1]]
            )
            for n, way in enumerate(ways)
        }
        for n in drafts:
            rooms[n].room_profile.published_at = None
            rooms[n].room_profile.save()
        for n in locked:
            if n < len(ways):
                ExitProfile.objects.create(objectdb=dug[ways[n]], is_locked=True)
        return rooms, dug

    @settings(max_examples=30)
    @given(
        ways=exits,
        drafts=st.frozensets(room_numbers, max_size=1),
        locked=st.frozensets(st.integers(0, 7), max_size=2),
        trip=st.tuples(room_numbers, room_numbers),
        turns=st.lists(room_numbers, max_size=3),
    )
    @example(ways=LINE, drafts=frozenset(), locked=frozenset(), trip=(0, 4), turns=[])
    @example(ways=LINE, drafts=frozenset(), locked=frozenset(), trip=(0, 4), turns=[2, 0])
    @example(ways=LINE, drafts=frozenset({2}), locked=frozenset(), trip=(0, 4), turns=[])
    @example(ways=LINE, drafts=frozenset(), locked=frozenset({1}), trip=(0, 4), turns=[3])
    def test_the_marked_exits_lead_there_whatever_the_wrong_turns(
        self, ways, drafts, locked, trip, turns
    ) -> None:
        start, goal = trip
        rooms, dug = self._dig(ways, set(), drafts, locked)
        way_of = {exit_obj.pk: way for way, exit_obj in dug.items()}
        open_ways = {way for n, way in enumerate(ways) if n not in locked and way[1] not in drafts}
        walker = CharacterFactory(location=rooms[start])
        directions = start_directions(walker, rooms[goal])
        if start == goal or steps_to(open_ways, start, goal) is None:
            self.assertIsNone(directions)
            return
        here = start
        for turn in turns:
            if here == goal:
                break
            here = turn
            walker.location = rooms[here]
            follow_directions(walker)
        for _step in range(ROOMS):
            left = steps_to(open_ways, here, goal)
            directions = current_directions(walker)
            if here == goal:
                self.assertIsNone(directions)
                return
            self.assertEqual(len(directions.steps), left or 0)
            if left is None:
                return
            source, onward = way_of[directions.steps[0].exit_id]
            self.assertEqual(source, here)
            self.assertIn((source, onward), open_ways)
            here = onward
            walker.location = rooms[here]
            follow_directions(walker)
        self.fail("The marked exits went in a circle.")

    @settings(max_examples=30)
    @given(
        ways=exits, private=st.sets(room_numbers, max_size=2), start=room_numbers, goal=room_numbers
    )
    @example(ways=LINE, private=set(), start=0, goal=1)
    @example(ways=LINE, private=set(), start=0, goal=3)
    @example(ways=LINE, private=set(), start=0, goal=4)
    @example(ways=LINE, private={1}, start=0, goal=2)
    @example(ways=LINE, private={1}, start=0, goal=1)
    @example(ways=[], private=set(), start=0, goal=1)
    @override_settings(TRAVEL_MAX_HOPS=MAX_HOPS)
    def test_a_route_is_the_fewest_exits_through_public_rooms(
        self, ways, private, start, goal
    ) -> None:
        rooms, dug = self._dig(ways, private)

        route = find_route(rooms[start], rooms[goal])

        steps = steps_to({way for way in ways if way[1] not in private}, start, goal)
        if steps is None or steps > MAX_HOPS:
            self.assertIsNone(route)
            return
        self.assertEqual(len(route), steps)
        way_of = {exit_obj.pk: way for way, exit_obj in dug.items()}
        here = start
        for exit_obj in route:
            source, here_next = way_of[exit_obj.pk]
            self.assertEqual(source, here)
            self.assertNotIn(here_next, private)
            here = here_next
        self.assertEqual(here, goal)

    @settings(max_examples=30)
    @given(
        ways=exits,
        anchor=room_numbers,
        dropped=st.none() | room_numbers,
        cut=st.sets(st.integers(0, 7), max_size=3),
    )
    @example(ways=LINE, anchor=0, dropped=None, cut=set())
    @example(ways=LINE, anchor=0, dropped=2, cut=set())
    @example(ways=LINE, anchor=0, dropped=0, cut=set())
    @example(ways=LINE, anchor=0, dropped=None, cut={2})
    def test_the_rooms_cut_off_are_the_ones_no_exit_joins(self, ways, anchor, dropped, cut) -> None:
        rooms, dug = self._dig(ways, set())
        outside = RoomProfileFactory(area_id=self.area_ids[0]).objectdb
        for room in rooms:  # a way round through another building does not count
            create_exit(name="out", aliases=(), source=room, destination=outside)
        gone = {way for n, way in enumerate(ways) if n in cut}

        found = stranded_rooms(
            anchor_room_id=rooms[anchor].pk,
            room_ids={room.pk for room in rooms},
            drop_room_id=None if dropped is None else rooms[dropped].pk,
            drop_exit_ids=frozenset(dug[way].pk for way in gone),
        )

        if dropped == anchor:
            self.assertEqual(found, set())
            return
        left = {(a, b) for a, b in ways if (a, b) not in gone and dropped not in (a, b)}
        joined = left | {(b, a) for a, b in left}
        expected = {n for n in range(ROOMS) if n != dropped and steps_to(joined, anchor, n) is None}
        self.assertEqual(found, {rooms[n].pk for n in expected})
        self.assertEqual(ObjectDB.objects.filter(pk__in=found).count(), len(expected))
