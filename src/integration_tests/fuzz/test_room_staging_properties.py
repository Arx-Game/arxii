"""Fuzz: laying a layout out in a room, and what its shelter is worth, as properties.

From ``docs/systems/areas.md`` and the docstrings of ``instantiate_blueprint``,
``position_shelter_value`` and ``PositionShelter.current_value``: the room gets the layout's
places, ways and shelter; a gated way gets a challenge of its own that stands; a staged room is
only staged again when asked to, and never while someone stands in it, and its old gates stop
standing. Shelters on one place add up, only the ones that turn blows count against a blow, and
one that wanes or grows by the day stops at nothing.
"""

from __future__ import annotations

from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone
from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from world.areas.positioning.constants import PositionKind
from world.areas.positioning.exceptions import PositionError
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.models import (
    BlueprintEdge,
    BlueprintPositionShelter,
    ObjectPosition,
    Position,
    PositionBlueprint,
    PositionEdge,
    PositionShelter,
)
from world.areas.positioning.services import (
    add_blueprint_position,
    cleanup_position_shelters,
    connect_blueprint_positions,
    create_blueprint,
    instantiate_blueprint,
    place_in_position,
    position_shelter_value,
    remove_blueprint,
)
from world.conditions.factories import DamageTypeFactory
from world.mechanics.factories import ChallengeTemplateFactory
from world.mechanics.models import ChallengeInstance

#: (kind, map square, shelter from two kinds of harm)
places = st.lists(
    st.tuples(
        st.sampled_from([PositionKind.PRIMARY, PositionKind.FEATURE, PositionKind.ELEVATED]),
        st.none() | st.tuples(st.integers(-9, 9), st.integers(-9, 9)),
        st.dictionaries(st.sampled_from([0, 1]), st.integers(1, 100)),
    ),
    min_size=1,
    max_size=4,
)
#: (one place, another, passable, gated)
ways = st.lists(
    st.tuples(st.integers(0, 3), st.integers(0, 3), st.booleans(), st.booleans()),
    max_size=4,
    unique_by=lambda way: frozenset(way[:2]),
)
#: (which of two layouts, which of its two places)
ends = st.tuples(st.integers(0, 1), st.integers(0, 1))
HALL = (PositionKind.PRIMARY, (5, -3), {0: 100, 1: 50})
LEDGE = (PositionKind.ELEVATED, None, {})


class RoomStagingProperties(HypothesisTestCase):
    def _draw(self, places, ways) -> PositionBlueprint:
        """The layout on paper, with places, ways, gates and shelter."""
        layout = create_blueprint("The Tavern")
        drawn = []
        for n, (kind, square, shelter) in enumerate(places):
            place = add_blueprint_position(layout, f"Place {n}", kind=kind, description=f"{n}.")
            place.layout_x, place.layout_y = square or (None, None)
            place.save()
            for harm, value in shelter.items():
                BlueprintPositionShelter.objects.create(
                    blueprint_position=place, damage_type=self.harms[harm], value=value
                )
            drawn.append(place)
        for one, other, passable, gated in ways:
            connect_blueprint_positions(
                drawn[one],
                drawn[other],
                is_passable=passable,
                gating_challenge_template=self.gate if gated else None,
            )
        return layout

    def _check(self, room, places, ways) -> None:
        """The room holds the layout, no more and no less."""
        live = {place.name: place for place in Position.objects.filter(room=room)}
        self.assertEqual(
            {
                name: (place.kind, place.description, place.layout_x, place.layout_y)
                for name, place in live.items()
            },
            {
                f"Place {n}": (kind, f"{n}.", *(square or (None, None)))
                for n, (kind, square, _shelter) in enumerate(places)
            },
        )
        for n, (_kind, _square, shelter) in enumerate(places):
            for harm, damage_type in enumerate(self.harms):
                self.assertEqual(
                    position_shelter_value(live[f"Place {n}"], damage_type), shelter.get(harm, 0)
                )
            # What the layout gives is there for good, and no spell put it there.
            self.assertCountEqual(
                PositionShelter.objects.filter(position=live[f"Place {n}"]).values_list(
                    "damage_type_id", "value", "change_per_day", "source"
                ),
                [(self.harms[harm].pk, value, 0, "") for harm, value in shelter.items()],
            )
        edges = PositionEdge.objects.filter(position_a__room=room)
        self.assertCountEqual(
            [
                (
                    {edge.position_a.name, edge.position_b.name},
                    edge.is_passable,
                    edge.gating_challenge_id is not None,
                )
                for edge in edges
            ],
            [
                ({f"Place {one}", f"Place {other}"}, passable, gated)
                for one, other, passable, gated in ways
            ],
        )
        for edge in edges:
            if edge.gating_challenge is not None:
                self.assertTrue(edge.gating_challenge.is_active)
                self.assertEqual(edge.gating_challenge.template, self.gate)
                self.assertEqual(edge.gating_challenge.location_id, room.pk)

    @staticmethod
    def _gates_standing(room) -> set[int]:
        rows = ChallengeInstance.objects.filter(location=room, is_active=True)
        return set(rows.values_list("pk", flat=True))

    def _refused(self, words: str, act, *args, **kwargs) -> None:
        with self.assertRaises(PositionError) as refused:
            act(*args, **kwargs)
        self.assertIn(words, str(refused.exception))

    @settings(max_examples=30)
    @given(places=places, ways=ways)
    @example(places=[HALL, LEDGE, LEDGE], ways=[(0, 1, True, True), (2, 1, True, False)])
    @example(places=[HALL, HALL], ways=[(1, 0, False, False)])
    def test_the_room_gets_the_layout_and_keeps_it_while_someone_stands_there(
        self, places, ways
    ) -> None:
        self.harms = [DamageTypeFactory(name=name) for name in ("Radiant", "Fire")]
        self.gate = ChallengeTemplateFactory()
        ways = [way for way in ways if way[0] != way[1] and max(way[:2]) < len(places)]
        gated_ways = sum(1 for way in ways if way[3])
        layout = self._draw(places, ways)
        room, twin = (RoomProfileFactory().objectdb for _ in range(2))
        for staged in (room, twin):
            instantiate_blueprint(layout, staged)
            self._check(staged, places, ways)
        before = self._gates_standing(room)
        self.assertEqual(len(before), gated_ways)
        self.assertEqual(len(self._gates_standing(twin) - before), gated_ways)

        self._refused("already staged", instantiate_blueprint, layout, room)
        guest = CharacterFactory(location=room)
        place_in_position(guest, Position.objects.filter(room=room).first())
        self._refused("occupied", instantiate_blueprint, layout, room, replace=True)
        self._check(room, places, ways)

        ObjectPosition.objects.get(objectdb=guest).delete()
        instantiate_blueprint(layout, room, replace=True)
        self._check(room, places, ways)
        after = self._gates_standing(room)
        self.assertEqual(len(after), gated_ways)
        self.assertFalse(after & before)
        for pk in before:  # code that already held the old gate reads it as down too
            self.assertFalse(ChallengeInstance.objects.get(pk=pk).is_active)

        # Tearing the layout up leaves the room as it was staged.
        remove_blueprint(layout)
        self.assertFalse(PositionBlueprint.objects.exists())
        self._check(room, places, ways)

    @settings(max_examples=30)
    @given(one=ends, other=ends)
    @example(one=(0, 0), other=(1, 0))
    @example(one=(1, 0), other=(0, 0))
    @example(one=(0, 1), other=(0, 0))
    def test_a_way_joins_two_places_of_one_layout(self, one, other) -> None:
        assume(one != other)
        layouts = [
            create_blueprint(name, description=f"{name}.") for name in ("The Keep", "The Tavern")
        ]
        self.assertEqual([layout.description for layout in layouts], ["The Keep.", "The Tavern."])
        drawn = {
            (n, place): add_blueprint_position(layout, f"Place {place}")
            for n, layout in enumerate(layouts)
            for place in (0, 1)
        }
        first, second = drawn[one], drawn[other]
        self.assertEqual(first.kind, PositionKind.FEATURE)
        if one[0] != other[0]:
            self._refused("same blueprint", connect_blueprint_positions, first, second)
            by_hand = sorted((first, second), key=lambda place: place.pk)
        else:
            # Whichever end is named first, the service writes the same row.
            edge = connect_blueprint_positions(first, second)
            in_order = (drawn[one[0], 0], drawn[one[0], 1])
            self.assertEqual((edge.position_a, edge.position_b), in_order)
            self.assertEqual(edge.blueprint, layouts[one[0]])
            self.assertTrue(edge.is_passable)
            edge.delete()
            by_hand = sorted((first, second), key=lambda place: -place.pk)
        # A row that names another layout's place, or the ends backwards, is refused.
        with self.assertRaises(ValidationError):
            BlueprintEdge(
                blueprint=by_hand[0].blueprint, position_a=by_hand[0], position_b=by_hand[1]
            ).full_clean()

    @settings(max_examples=30)
    @given(
        shelters=st.lists(
            st.tuples(
                st.integers(-100, 100),  # worth
                st.integers(-20, 20),  # change a day
                st.integers(0, 9),  # days stood
                st.booleans(),  # turns blows
            ),
            max_size=4,
        )
    )
    @example(shelters=[(100, -10, 3, False), (20, -10, 5, True)])
    @example(shelters=[(30, 0, 9, False), (70, 0, 9, True)])
    def test_shelters_add_up_and_wane_to_nothing(self, shelters) -> None:
        now = timezone.now()
        harm = DamageTypeFactory(name="Radiant")
        place = PositionFactory()

        def worth(value: int, change: int, days: int) -> int:
            """The value moved by its daily change, stopping where it would change sign."""
            if not value:
                return 0
            moved = value + change * days
            return max(0, moved) if value > 0 else min(0, moved)

        rows = [
            PositionShelter.objects.create(
                position=place,
                damage_type=harm,
                value=value,
                change_per_day=change if value else 0,
                applied_at=now - timedelta(days=days),
                applies_to_attacks=blows,
                source=f"ward {n}",
            )
            for n, (value, change, days, blows) in enumerate(shelters)
        ]
        now_worth = [worth(value, change, days) for value, change, days, _ in shelters]
        self.assertEqual([row.current_value(now=now) for row in rows], now_worth)
        self.assertEqual(position_shelter_value(place, harm), sum(now_worth))
        self.assertEqual(
            position_shelter_value(place, harm, attacks_only=True),
            sum(w for w, (*_, blows) in zip(now_worth, shelters, strict=True) if blows),
        )
        self.assertEqual(position_shelter_value(PositionFactory(room=place.room), harm), 0)

        everything = {row.pk for row in rows}
        spent = {
            row.pk
            for row, left in zip(rows, now_worth, strict=True)
            if row.change_per_day and left == 0
        }
        self.assertEqual(cleanup_position_shelters(now=now), len(spent))
        self.assertEqual(
            set(PositionShelter.objects.values_list("pk", flat=True)),
            everything - spent,
        )
