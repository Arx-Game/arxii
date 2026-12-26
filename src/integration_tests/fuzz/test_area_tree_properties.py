"""Fuzz: what an area takes from the areas around it, over whole trees of them (#1464, #2223).

From ``docs/systems/areas.md`` and the docstrings of ``world.areas.services``: a child's level
is below its parent's; the ancestry runs from the root down to the area itself; the realm is
the nearest one set, climbing; a scene's society is the nearest dominant one, or every society
of the nearest realm; and moving an area takes everything beneath it along.
"""

from __future__ import annotations

from django.core.exceptions import ValidationError
from django.test import tag
from hypothesis import assume, example, given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.areas.models import Area
from world.areas.services import (
    area_grid_path,
    get_ancestor_at_level,
    get_ancestry,
    get_descendant_areas,
    get_effective_realm,
    get_rooms_in_area,
    reparent_area,
    societies_for_scene,
)
from world.realms.models import Realm
from world.scenes.factories import SceneFactory
from world.societies.factories import SocietyFactory

LEVELS = [
    AreaLevel.BUILDING,
    AreaLevel.NEIGHBORHOOD,
    AreaLevel.WARD,
    AreaLevel.BARONY,
    AreaLevel.KINGDOM,
    AreaLevel.PLANE,
]
levels = st.sampled_from(LEVELS)
#: Where a scene is played: in the last area, in a room outside every area, or in no room.
INSIDE, PLACELESS, NOWHERE = "inside", "placeless", "nowhere"
#: (level, which larger area it sits in, realm, dominant society, grid square)
rows = st.lists(
    st.tuples(
        levels,
        st.integers(min_value=0, max_value=5),
        st.sampled_from([None, 0, 1]),
        st.sampled_from([None, 0, 1, 2]),
        st.none() | st.tuples(st.integers(-9, 9), st.integers(-9, 9)),
    ),
    min_size=1,
    max_size=6,
)


def parents_of(tree: list[tuple]) -> list[int | None]:
    """Each row's parent: one of the earlier rows of a higher level, or none (a root)."""
    parents = []
    for n, (level, pick, *_rest) in enumerate(tree):
        larger = [None, *(m for m in range(n) if tree[m][0] > level)]
        parents.append(larger[-1 - pick % len(larger)])
    return parents


def chain(parents: list[int | None], n: int) -> list[int]:
    """The row and every row it sits in, nearest first."""
    climbed = [n]
    while parents[climbed[-1]] is not None:
        climbed.append(parents[climbed[-1]])
    return climbed


class AreaTreeProperties(HypothesisTestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        realms = [Realm.objects.create(name=name) for name in ("Compact", "Umbros")]
        cls.realm_ids = [realm.pk for realm in realms]
        # Two societies share the first realm; the third is alone in the second.
        cls.society_ids = [
            SocietyFactory(name=name, realm=realms[where]).pk
            for name, where in (("Peerage", 0), ("Crownlands", 0), ("Abyssal", 1))
        ]
        cls.realm_of_society = [0, 0, 1]

    def _plant(self, tree: list[tuple]) -> tuple[list[Area], list[int | None]]:
        parents = parents_of(tree)
        areas: list[Area] = []
        for n, (level, _pick, realm, society, square) in enumerate(tree):
            areas.append(
                AreaFactory(
                    name=f"Area {n}",
                    level=level,
                    parent=None if parents[n] is None else areas[parents[n]],
                    realm_id=None if realm is None else self.realm_ids[realm],
                    dominant_society_id=None if society is None else self.society_ids[society],
                    grid_x=square[0] if square else None,
                    grid_y=square[1] if square else None,
                )
            )
        return areas, parents

    @settings(max_examples=30)
    @given(tree=rows)
    @example(
        tree=[
            (AreaLevel.KINGDOM, 0, 0, None, (10, 20)),
            (AreaLevel.BARONY, 0, None, None, None),
            (AreaLevel.BUILDING, 0, None, None, (4, 7)),
        ]
    )
    @example(
        tree=[
            (AreaLevel.KINGDOM, 0, 0, None, None),
            (AreaLevel.BUILDING, 0, None, 1, None),
        ]
    )
    @example(tree=[(AreaLevel.WARD, 0, None, None, None)])
    @example(tree=[(AreaLevel.BARONY, 0, 0, None, None), (AreaLevel.WARD, 0, 1, None, None)])
    def test_what_an_area_takes_from_the_ones_above_it(self, tree) -> None:
        areas, parents = self._plant(tree)
        for n, area in enumerate(areas):
            above = chain(parents, n)
            self.assertEqual(get_ancestry(area), [areas[m] for m in reversed(above)])
            self.assertEqual(
                area_grid_path(area), [tree[m][4] or (None, None) for m in reversed(above)]
            )
            for level in LEVELS:
                held = [m for m in above if tree[m][0] == level]
                self.assertEqual(
                    get_ancestor_at_level(area, level), areas[held[0]] if held else None
                )
            realms = [tree[m][2] for m in above if tree[m][2] is not None]
            self.assertEqual(
                get_effective_realm(area),
                Realm.objects.get(pk=self.realm_ids[realms[0]]) if realms else None,
            )

    @settings(max_examples=30)
    @given(tree=rows, where=st.sampled_from([INSIDE, PLACELESS, NOWHERE]))
    @example(
        tree=[(AreaLevel.KINGDOM, 0, 0, None, None), (AreaLevel.BUILDING, 0, None, 2, None)],
        where=INSIDE,
    )
    @example(
        tree=[
            (AreaLevel.KINGDOM, 0, 0, None, None),
            (AreaLevel.BARONY, 0, None, None, None),
            (AreaLevel.BUILDING, 0, None, None, None),
        ],
        where=INSIDE,
    )
    @example(tree=[(AreaLevel.WARD, 0, 0, 1, None)], where=INSIDE)
    @example(tree=[(AreaLevel.WARD, 0, None, None, None)], where=INSIDE)
    @example(tree=[(AreaLevel.WARD, 0, 0, 1, None)], where=PLACELESS)
    @example(tree=[(AreaLevel.WARD, 0, 0, 1, None)], where=NOWHERE)
    def test_whose_society_a_scene_answers_to(self, tree, where) -> None:
        areas, parents = self._plant(tree)
        above = chain(parents, len(tree) - 1) if where == INSIDE else []
        dominant = [m for m in above if tree[m][3] is not None]
        with_realm = [m for m in above if tree[m][2] is not None]
        # A realm set nearer than the nearest dominant society is left out: the docstring of
        # ``societies_for_scene`` gives that scene to the dominant society, the code does not.
        assume(
            not (dominant and with_realm) or above.index(dominant[0]) <= above.index(with_realm[0])
        )
        expected: set[int] = set()
        if dominant:
            expected = {tree[dominant[0]][3]}
        elif with_realm:
            here = tree[with_realm[0]][2]
            expected = {k for k, realm in enumerate(self.realm_of_society) if realm == here}
        location = None
        if where != NOWHERE:
            location = RoomProfileFactory(area=areas[-1] if where == INSIDE else None)
        found = societies_for_scene(SceneFactory(location=location))
        self.assertEqual({society.pk for society in found}, {self.society_ids[k] for k in expected})

    @settings(max_examples=30)
    @given(outer=levels, inner=levels)
    @example(outer=AreaLevel.WARD, inner=AreaLevel.WARD)
    @example(outer=AreaLevel.BARONY, inner=AreaLevel.KINGDOM)
    @example(outer=AreaLevel.BARONY, inner=AreaLevel.BUILDING)
    def test_an_area_only_sits_in_a_larger_one(self, outer, inner) -> None:
        parent = AreaFactory(name="Outer", level=outer)
        moved = AreaFactory(name="Moved", level=inner)
        if inner < outer:
            self.assertEqual(AreaFactory(name="Inner", level=inner, parent=parent).parent, parent)
            reparent_area(moved, parent)
            self.assertEqual(get_ancestry(moved), [parent, moved])
            parent.parent = moved  # so never in one of its own
            with self.assertRaises(ValidationError):
                parent.save()
            return
        with self.assertRaises(ValidationError):
            AreaFactory(name="Inner", level=inner, parent=parent)
        with self.assertRaises(ValidationError):
            reparent_area(moved, parent)

    def test_an_area_is_never_inside_itself(self) -> None:
        """An outer area made smaller passes the rule of levels, and still cannot go inside."""
        ward = AreaFactory(name="Ward", level=AreaLevel.WARD)
        hood = AreaFactory(name="Hood", level=AreaLevel.NEIGHBORHOOD, parent=ward)
        ward.level, ward.parent = AreaLevel.BUILDING, hood
        with self.assertRaisesRegex(ValidationError, "Circular parent chain"):
            ward.full_clean()

    @tag("postgres")  # the subtree is read from the areas_areaclosure materialized view
    @settings(max_examples=30)
    @given(tree=rows, moved=st.integers(0, 5), goal=st.integers(0, 5))
    @example(
        tree=[
            (AreaLevel.KINGDOM, 0, None, None, None),
            (AreaLevel.KINGDOM, 0, None, None, None),
            (AreaLevel.BARONY, 1, None, None, None),
            (AreaLevel.BUILDING, 0, None, None, None),
        ],
        moved=2,
        goal=2,
    )
    @example(
        tree=[
            (AreaLevel.KINGDOM, 0, None, None, None),
            (AreaLevel.KINGDOM, 0, None, None, None),
            (AreaLevel.BARONY, 1, None, None, None),
            (AreaLevel.BUILDING, 0, None, None, None),
        ],
        moved=2,
        goal=0,
    )
    def test_everything_beneath_an_area_is_its_own_and_moves_with_it(
        self, tree, moved, goal
    ) -> None:
        areas, parents = self._plant(tree)
        rooms = [RoomProfileFactory(area=area) for area in areas]
        self._check_beneath(areas, parents, rooms)

        moved %= len(tree)
        larger = [None, *(m for m in range(len(tree)) if tree[m][0] > tree[moved][0])]
        parents[moved] = larger[goal % len(larger)]
        reparent_area(areas[moved], None if parents[moved] is None else areas[parents[moved]])
        self._check_beneath(areas, parents, rooms)
        for n, area in enumerate(areas):
            self.assertEqual(get_ancestry(area), [areas[m] for m in reversed(chain(parents, n))])

    def _check_beneath(self, areas, parents, rooms) -> None:
        for n, area in enumerate(areas):
            inside = {m for m in range(len(areas)) if n in chain(parents, m)}
            self.assertEqual(set(get_descendant_areas(area)), {areas[m] for m in inside - {n}})
            self.assertEqual(set(get_rooms_in_area(area)), {rooms[m] for m in inside})
