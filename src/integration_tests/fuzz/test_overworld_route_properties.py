"""Fuzz: the overworld route and what a leg of it costs, as properties (#1855).

From ``docs/systems/travel.md``: the route search "returns ordered list of route edges, or
None if unreachable within ``OVERWORLD_MAX_HOPS``", over the routes of one travel mode;
``is_bidirectional`` means "travel works both directions" and an inactive route is one staff
have closed; a hub with ``is_transit_stop`` off may begin or end a route and is never passed
through; and ``ap_cost = ceil(time * AP_PER_IC_HOUR)``, at least 1.
"""

from __future__ import annotations

from django.test import override_settings
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from world.travel.constants import TravelMode
from world.travel.factories import TravelHubFactory, TravelRouteFactory
from world.travel.models import TravelHub
from world.travel.services import compute_ap_cost, find_overworld_route

HUBS = 4
hub_numbers = st.integers(min_value=0, max_value=HUBS - 1)
#: (from, to, mode, both ways, open); one road at most from one hub to another
roads = st.lists(
    st.tuples(
        hub_numbers,
        hub_numbers,
        st.sampled_from([TravelMode.LAND, TravelMode.SEA]),
        st.booleans(),
        st.booleans(),
    ).filter(lambda road: road[0] != road[1]),
    max_size=6,
    unique_by=lambda road: road[:2],
)


def fewest_legs(
    steps: set[tuple[int, int]], start: int, goal: int, transit: list[bool]
) -> int | None:
    """How many steps join the two hubs, by widening the reached set one leg at a time.

    The route widens only from where it starts and from hubs that are transit stops.
    """
    reached = {start}
    for legs in range(HUBS):
        if goal in reached:
            return legs
        reached |= {b for a, b in steps if a in reached and (a == start or transit[a])}
    return None


class OverworldRouteProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.hub_ids = [TravelHubFactory(name=f"Hub {n}").pk for n in range(HUBS)]

    @settings(max_examples=30)
    @given(
        roads=roads,
        start=hub_numbers,
        goal=hub_numbers,
        transit=st.lists(st.booleans(), min_size=HUBS, max_size=HUBS),
    )
    @example(roads=[], start=0, goal=0, transit=[True] * HUBS)
    @example(roads=[(0, 1, TravelMode.LAND, False, True)], start=0, goal=1, transit=[True] * HUBS)
    @example(roads=[(0, 1, TravelMode.LAND, False, True)], start=1, goal=0, transit=[True] * HUBS)
    @example(roads=[(0, 1, TravelMode.LAND, True, True)], start=1, goal=0, transit=[True] * HUBS)
    @example(roads=[(0, 1, TravelMode.LAND, True, False)], start=0, goal=1, transit=[True] * HUBS)
    @example(roads=[(0, 1, TravelMode.SEA, True, True)], start=0, goal=1, transit=[True] * HUBS)
    @example(
        roads=[(0, 1, TravelMode.LAND, False, True), (1, 2, TravelMode.LAND, False, True)],
        start=0,
        goal=2,
        transit=[True] * HUBS,
    )
    @example(
        roads=[(0, 1, TravelMode.LAND, False, True), (1, 2, TravelMode.LAND, False, True)],
        start=0,
        goal=2,
        transit=[True, False, True, True],
    )
    def test_the_route_is_the_fewest_open_roads_of_its_mode(
        self, roads, start, goal, transit
    ) -> None:
        hubs = [TravelHub.objects.get(pk=pk) for pk in self.hub_ids]
        for hub, is_stop in zip(hubs, transit, strict=True):
            hub.is_transit_stop = is_stop
            hub.save(update_fields=["is_transit_stop"])
        steps = set()
        for origin, destination, mode, both_ways, is_open in roads:
            TravelRouteFactory(
                origin_hub=hubs[origin],
                destination_hub=hubs[destination],
                travel_mode=mode,
                is_bidirectional=both_ways,
                is_active=is_open,
            )
            if mode == TravelMode.LAND and is_open:
                steps.add((origin, destination))
                if both_ways:
                    steps.add((destination, origin))

        route = find_overworld_route(hubs[start], hubs[goal], TravelMode.LAND)

        legs = fewest_legs(steps, start, goal, transit)
        if legs is None:
            self.assertIsNone(route)
            return
        self.assertEqual(len(route), legs)
        here = hubs[start].pk
        for road in route:
            self.assertTrue(road.is_active)
            self.assertEqual(road.travel_mode, TravelMode.LAND)
            ends = [road.origin_hub_id, road.destination_hub_id]
            self.assertIn(here, ends if road.is_bidirectional else ends[:1])
            here = ends[1] if here == ends[0] else ends[0]
        self.assertEqual(here, hubs[goal].pk)

    @given(ic_hours=st.floats(min_value=0, max_value=10_000, allow_nan=False))
    @example(ic_hours=10.0)
    @example(ic_hours=5.1)
    @example(ic_hours=0.01)
    @example(ic_hours=0.0)
    @override_settings(AP_PER_IC_HOUR=2)
    def test_a_leg_costs_its_hours_doubled_and_rounded_up(self, ic_hours: float) -> None:
        cost = compute_ap_cost(ic_hours)
        self.assertIsInstance(cost, int)
        self.assertGreaterEqual(cost, 1)
        self.assertGreaterEqual(cost, ic_hours * 2)
        if cost > 1:
            self.assertLess(cost - 1, ic_hours * 2)
