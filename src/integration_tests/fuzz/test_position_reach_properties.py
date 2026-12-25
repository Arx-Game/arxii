"""Fuzz: where a strike reaches and where a walker may go, over the places of a room (#533).

From ``docs/systems/areas.md`` and the docstrings of ``position_reachable`` and
``edge_blocks_crossing``: a gate stops movement and not reach, a wall stops both, and a sealed
way whose challenge is done with is open to walkers. SAME reaches the place itself, ADJACENT
one step, REACH_N its count of steps, ANY the whole room, and a reach nobody knows nothing.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from evennia import create_object
from evennia.objects.models import ObjectDB
from hypothesis import example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory
from world.areas.positioning.constants import PositionKind
from world.areas.positioning.exceptions import PositionError, PositionTransitionError
from world.areas.positioning.models import Position, PositionEdge
from world.areas.positioning.services import (
    connect_positions,
    create_position,
    disconnect_positions,
    edge_between,
    force_move_to_position,
    move_to_position,
    place_in_position,
    position_of,
    position_reachable,
    reachable_positions,
    remove_position,
)
from world.magic.constants import TechniqueReach
from world.mechanics.factories import ChallengeInstanceFactory

PLACES = 5
#: The place in the other room, joined to nothing.
ELSEWHERE = PLACES

OPEN, WALL, SHUT_GATE, OPENED_GATE, CLIMBED_WALL = "open", "wall", "shut", "opened", "climbed"
#: way -> (is_passable, gate standing); None is no gate at all
WAYS = {
    OPEN: (True, None),
    WALL: (False, None),
    SHUT_GATE: (True, True),
    OPENED_GATE: (True, False),
    CLIMBED_WALL: (False, False),
}
STRIKES_PASS = {OPEN, SHUT_GATE, OPENED_GATE}
WALKERS_PASS = {OPEN, OPENED_GATE, CLIMBED_WALL}

place_numbers = st.integers(min_value=0, max_value=PLACES - 1)
pairs = st.tuples(place_numbers, place_numbers).filter(lambda pair: pair[0] != pair[1])
#: Ways between places, at most one for each pair, named from either end.
ways = st.dictionaries(pairs, st.sampled_from(sorted(WAYS)), max_size=6).filter(
    lambda drawn: len({frozenset(pair) for pair in drawn}) == len(drawn)
)
anywhere = st.integers(min_value=0, max_value=ELSEWHERE)
LINE = {(0, 1): OPEN, (1, 2): OPEN, (2, 3): OPEN}


def within(drawn: dict, passes: set[str], start: int, steps: int) -> set[int]:
    """The places at most ``steps`` steps from ``start``, widening one step at a time."""
    reached = {start}
    for _ in range(steps):
        reached |= {
            b
            for (one, other), way in drawn.items()
            if way in passes
            for a, b in ((one, other), (other, one))
            if a in reached
        }
    return reached


class PositionReachProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        room = create_object("typeclasses.rooms.Room", key="The Hall", nohome=True)
        alley = create_object("typeclasses.rooms.Room", key="The Alley", nohome=True)
        cls.room_id = room.pk
        cls.place_ids = [create_position(room, f"Place {n}").pk for n in range(PLACES)]
        cls.place_ids.append(create_position(alley, "Doorstep").pk)
        cls.walker_id = CharacterFactory(location=room).pk
        ObjectDB.flush_instance_cache()
        Position.flush_instance_cache()

    def _lay_out(self, drawn: dict) -> list[Position]:
        room = ObjectDB.objects.get(pk=self.room_id)
        places = [Position.objects.get(pk=pk) for pk in self.place_ids]
        for (one, other), way in drawn.items():
            passable, gate_stands = WAYS[way]
            edge = connect_positions(places[one], places[other], is_passable=passable)
            if gate_stands is not None:
                edge.gating_challenge = ChallengeInstanceFactory(
                    location=room, target_object=room, is_active=gate_stands
                )
                edge.save()
        return places

    @settings(max_examples=30)
    @given(drawn=ways, start=place_numbers, goal=anywhere, hops=st.integers(1, 4))
    @example(drawn=LINE, start=0, goal=2, hops=2)
    @example(drawn=LINE, start=0, goal=3, hops=2)
    @example(drawn=LINE, start=0, goal=3, hops=3)
    @example(drawn=LINE, start=0, goal=0, hops=1)
    @example(drawn=LINE, start=0, goal=2, hops=1)
    @example(drawn=LINE, start=0, goal=1, hops=2)
    @example(drawn=LINE, start=0, goal=ELSEWHERE, hops=4)
    @example(drawn={(1, 0): WALL}, start=0, goal=1, hops=3)
    @example(drawn={(0, 1): SHUT_GATE}, start=0, goal=1, hops=1)
    def test_how_far_each_reach_goes(self, drawn, start, goal, hops) -> None:
        places = self._lay_out(drawn)
        origin, target = places[start], places[goal]
        expected = {
            TechniqueReach.SAME: goal == start,
            TechniqueReach.ADJACENT: goal in within(drawn, STRIKES_PASS, start, 1),
            TechniqueReach.REACH_N: goal in within(drawn, STRIKES_PASS, start, hops),
            TechniqueReach.ANY: goal != ELSEWHERE,
            "teleport": False,
        }
        for reach, reaches in expected.items():
            self.assertIs(
                position_reachable(origin, target, reach, reach_hops=hops), reaches, reach
            )

    @settings(max_examples=30)
    @given(drawn=ways, start=place_numbers, goal=anywhere)
    @example(drawn=LINE, start=0, goal=1)
    @example(drawn=LINE, start=0, goal=2)
    @example(drawn=LINE, start=0, goal=ELSEWHERE)
    @example(drawn={(0, 1): WALL}, start=0, goal=1)
    @example(drawn={(0, 1): SHUT_GATE}, start=0, goal=1)
    @example(drawn={(1, 0): OPENED_GATE}, start=0, goal=1)
    @example(drawn={(0, 1): CLIMBED_WALL}, start=0, goal=1)
    def test_where_a_walker_may_go(self, drawn, start, goal) -> None:
        places = self._lay_out(drawn)
        walker = ObjectDB.objects.get(pk=self.walker_id)
        target = places[goal]

        # Standing nowhere: nothing is in reach and no step can be taken.
        self.assertIsNone(position_of(walker))
        self.assertEqual(reachable_positions(walker), set())
        if goal != ELSEWHERE:
            with self.assertRaises(PositionTransitionError) as refused:
                move_to_position(walker, target)
            self.assertIn("not placed", refused.exception.user_message)

        with self.assertRaises(PositionError):
            place_in_position(walker, places[ELSEWHERE])
        place_in_position(walker, places[start])
        self.assertEqual(position_of(walker), places[start])
        in_reach = within(drawn, WALKERS_PASS, start, PLACES) - {start}
        self.assertEqual(reachable_positions(walker), {places[n] for n in in_reach})

        way = drawn.get((start, goal)) or drawn.get((goal, start))
        if way in WALKERS_PASS:
            move_to_position(walker, target)
            self.assertEqual(position_of(walker), target)
        else:
            why = "no path"
            if goal == ELSEWHERE:
                why = "not in this room"
            elif way == WALL:
                why = "blocked"
            elif way == SHUT_GATE:
                why = "getting past"
            with self.assertRaises(PositionTransitionError) as refused:
                move_to_position(walker, target)
            self.assertIn(why, refused.exception.user_message)
            self.assertEqual(position_of(walker), places[start])

        # Being thrown somewhere asks for no way across, only for the same room.
        if goal == ELSEWHERE:
            with self.assertRaises(PositionError):
                force_move_to_position(walker, target)
        else:
            force_move_to_position(walker, target)
            self.assertEqual(position_of(walker), target)
        # Whoever sets the scene may put someone down again, wherever they stand.
        place_in_position(walker, places[start])
        self.assertEqual(position_of(walker), places[start])

    @settings(max_examples=30)
    @given(pair=pairs)
    @example(pair=(0, 1))
    @example(pair=(1, 0))
    def test_a_way_is_one_row_whichever_end_names_it(self, pair) -> None:
        places = self._lay_out({pair: OPEN})
        one, other = places[pair[0]], places[pair[1]]
        self.assertEqual(one.kind, PositionKind.FEATURE)  # what a place is unless it is said
        edge = PositionEdge.objects.get()
        self.assertLess(edge.position_a_id, edge.position_b_id)
        self.assertEqual({edge.position_a, edge.position_b}, {one, other})
        self.assertEqual(edge_between(one, other), edge)
        self.assertEqual(edge_between(other, one), edge)
        disconnect_positions(other, one)
        self.assertIsNone(edge_between(one, other))
        # A row that names the ends backwards, one end twice or another room is refused.
        low, high = sorted((one, other), key=lambda place: place.pk)
        for ends, words in (
            ((high, low), "lower id"),
            ((low, low), "to itself"),
            ((low, places[ELSEWHERE]), "same room"),
        ):
            with self.assertRaises(ValidationError) as refused:
                PositionEdge(position_a=ends[0], position_b=ends[1]).full_clean()
            self.assertIn(words, "; ".join(refused.exception.messages))
        # A form with an end left blank is told so; the other end has nothing to clash with.
        for ends in ((low, None), (None, high), (None, None)):
            with self.assertRaises(ValidationError) as refused:
                PositionEdge(position_a=ends[0], position_b=ends[1]).full_clean()
            blank = {
                name
                for name, end in zip(("position_a", "position_b"), ends, strict=True)
                if end is None
            }
            self.assertEqual(set(refused.exception.error_dict), blank)
        gone = one.pk
        remove_position(one)
        self.assertFalse(Position.objects.filter(pk=gone).exists())
