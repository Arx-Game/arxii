"""Putting rooms on one shared map by following their exits (#6002).

Plain arithmetic over ids and numbers: no database, no models. ``city_map`` loads the rooms
and exits, and saves what comes back.

Rooms numbered together (one area's squares) are a *group*: they keep their positions relative
to each other. The two groups with the most exits agreeing on how they fit come together first,
and so on until one is left, so a single exit that is really a longer street is asked last. A
part of an area that only other areas join to the rest goes where those exits say, whatever its
number. Squares are drawing only and never decide where a character can walk.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Hashable, Iterable
from typing import NamedTuple

Square = tuple[int, int]

#: How many times the straightening pass may run; one slide can free the next.
STRAIGHTEN_PASSES = 3


class MapRoom(NamedTuple):
    """One room to place. ``x``/``y`` are its number inside ``group``, or None for none yet."""

    pk: int
    group: Hashable
    x: int | None
    y: int | None
    floor: int


class MapWay(NamedTuple):
    """One exit named for a direction, as the step it takes on the map."""

    start: int
    end: int
    dx: int
    dy: int


def _sign(value: int) -> int:
    return (value > 0) - (value < 0)


def points_right(start: Square, end: Square, way: MapWay) -> bool:
    """Whether ``end`` lies the way the exit is named, at any distance."""
    return (_sign(end[0] - start[0]), _sign(end[1] - start[1])) == (way.dx, way.dy)


class _Join(NamedTuple):
    """Two pieces of the map, how far to shift the second, and how good a fit that is.

    ``agreeing`` streets come out one square long and ``pointing`` ones point the right way.
    ``stiffness`` counts the streets of the rooms the other ones end at: a room with few
    streets can slide along one of them until its last street is straight too.
    """

    agreeing: int
    pointing: int
    stiffness: int
    first: Hashable
    second: Hashable
    shift: Square


class _Layout:
    def __init__(
        self, rooms: Iterable[MapRoom], ways: Iterable[MapWay], base: Hashable | None
    ) -> None:
        self.floor: dict[int, int] = {}
        #: The map in pieces: each starts as one group and they come together in ``place``.
        self.pieces: dict[Hashable, dict[int, Square]] = defaultdict(dict)
        self.piece_of: dict[int, Hashable] = {}
        self.numbered: set[int] = set()
        self.base = base
        for room in sorted(rooms, key=lambda room: room.pk):
            self.floor[room.pk] = room.floor
            piece = room.group
            if room.x is None or room.y is None:
                piece = ("loose", room.pk)
            else:
                self.numbered.add(room.pk)
            self.pieces[piece][room.pk] = (room.x or 0, room.y or 0)
            self.piece_of[room.pk] = piece
        self.ways: dict[int, set[MapWay]] = defaultdict(set)
        for way in ways:
            if way.start in self.floor and way.end in self.floor:
                self.ways[way.start].add(way)
                self.ways[way.end].add(MapWay(way.end, way.start, -way.dx, -way.dy))
        self._split_islands()
        self.at: dict[int, Square] = {}
        self.taken: dict[tuple[int, int, int], int] = {}

    def _islands(self, piece: Hashable) -> list[set[int]]:
        """The rooms of a piece in sets that streets inside it join, the largest first."""
        waiting = set(self.pieces[piece])
        islands = []
        while waiting:
            edge = [min(waiting)]
            waiting.discard(edge[0])
            island = set(edge)
            while edge:
                near = {way.end for way in self.ways[edge.pop()]} & waiting
                waiting -= near
                island |= near
                edge.extend(near)
            islands.append(island)
        return sorted(islands, key=lambda island: (-len(island), min(island)))

    def _split_islands(self) -> None:
        """Set apart each part of a group whose only streets lead to other groups."""
        for piece in [piece for piece in self.pieces if piece != self.base]:
            for island in self._islands(piece)[1:]:
                leads_out = any(
                    self.piece_of[way.end] != piece for pk in island for way in self.ways[pk]
                )
                if leads_out:
                    apart = ("island", min(island))
                    self.pieces[apart] = {pk: self.pieces[piece].pop(pk) for pk in sorted(island)}
                    self.piece_of.update(dict.fromkeys(island, apart))

    def _fits(self, first: Hashable, second: Hashable, shift: Square) -> bool:
        standing = {(*square, self.floor[pk]) for pk, square in self.pieces[first].items()}
        return not any(
            (x + shift[0], y + shift[1], self.floor[pk]) in standing
            for pk, (x, y) in self.pieces[second].items()
        )

    def _joins(self) -> list[_Join]:
        """Every shift that some exit between two pieces asks for, the best first."""
        between: dict[tuple[Hashable, Hashable], list[MapWay]] = defaultdict(list)
        for pk in self.floor:
            for way in self.ways[pk]:
                first, second = self.piece_of[way.start], self.piece_of[way.end]
                # Each street is held from both its ends; one piece order counts it once.
                if min(self.pieces[first]) < min(self.pieces[second]):
                    between[first, second].append(way)
        joins = []
        for (first, second), ways in between.items():
            here, there = self.pieces[first], self.pieces[second]
            votes = Counter(
                (
                    here[way.start][0] + way.dx - there[way.end][0],
                    here[way.start][1] + way.dy - there[way.end][1],
                )
                for way in ways
            )
            for shift, agreeing in votes.items():
                wrong = [
                    way
                    for way in ways
                    if not points_right(
                        here[way.start],
                        (there[way.end][0] + shift[0], there[way.end][1] + shift[1]),
                        way,
                    )
                ]
                stiffness = sum(
                    min(len(self.ways[way.start]), len(self.ways[way.end])) for way in wrong
                )
                pointing = len(ways) - len(wrong)
                joins.append(_Join(agreeing, pointing, stiffness, first, second, shift))
        joins.sort(
            key=lambda join: (
                -join.agreeing,
                -join.pointing,
                join.stiffness,
                min(self.pieces[join.first]),
                min(self.pieces[join.second]),
                join.shift,
            )
        )
        return joins

    def _stays(self, piece: Hashable) -> tuple[bool, int, int]:
        """The piece that keeps its squares in a join: the base, then the larger one."""
        return (piece == self.base, len(self.pieces[piece]), -min(self.pieces[piece]))

    def _merge(self, first: Hashable, second: Hashable, shift: Square) -> None:
        if self._stays(second) > self._stays(first):
            first, second, shift = second, first, (-shift[0], -shift[1])
        for pk, (x, y) in self.pieces.pop(second).items():
            self.pieces[first][pk] = (x + shift[0], y + shift[1])
            self.piece_of[pk] = first

    def _beside(self, main: Hashable, piece: Hashable) -> Square:
        """The shift to a clear spot past the eastern edge, for a piece nothing joins."""
        inside, standing = self.pieces[piece].values(), self.pieces[main].values()
        east = max(x for x, _y in standing) + 2
        north = max(y for _x, y in standing)
        return (east - min(x for x, _y in inside), north - max(y for _x, y in inside))

    def place(self) -> None:
        while len(self.pieces) > 1:
            join = next((j for j in self._joins() if self._fits(j.first, j.second, j.shift)), None)
            if join is None:
                break
            self._merge(join.first, join.second, join.shift)
        if not self.pieces:
            return
        # A piece made only of rooms with no number has nothing to say where it goes.
        known = [p for p in self.pieces if p == self.base or self.numbered & set(self.pieces[p])]
        main = max(known or self.pieces, key=self._stays)
        for piece in sorted(known, key=lambda p: min(self.pieces[p])):
            if piece != main:
                self._merge(main, piece, self._beside(main, piece))
        self.at = self.pieces[main]
        self.taken = {(*square, self.floor[pk]): pk for pk, square in self.at.items()}

    def _street_clear(self, pk: int, start: Square, end: Square) -> bool:
        """Whether no other room stands on the straight street between two squares."""
        step = (_sign(end[0] - start[0]), _sign(end[1] - start[1]))
        spot = (start[0] + step[0], start[1] + step[1])
        while spot != end:
            if self.taken.get((*spot, self.floor[pk]), pk) != pk:
                return False
            spot = (spot[0] + step[0], spot[1] + step[1])
        return True

    def _straight_spot(self, pk: int) -> Square | None:
        """The one square from which all of a room's streets run straight, if it is free."""
        ways = [way for way in self.ways[pk] if way.end in self.at]
        columns = {self.at[way.end][0] for way in ways if way.dx == 0 and way.dy}
        rows = {self.at[way.end][1] for way in ways if way.dy == 0 and way.dx}
        if len(columns) > 1 or len(rows) > 1:
            return None
        x, y = self.at[pk]
        spot = (min(columns, default=x), min(rows, default=y))
        if self.taken.get((*spot, self.floor[pk]), pk) != pk:
            return None
        for way in ways:
            end = self.at[way.end]
            if (way.dx, way.dy) == (0, 0):
                continue
            if not points_right(spot, end, way):
                return None
            if 0 in (way.dx, way.dy) and not self._street_clear(pk, spot, end):
                return None
        return spot

    def straighten(self, fixed: frozenset[int]) -> None:
        """Slide a room along its own street where an exit still points the wrong way."""
        for _pass in range(STRAIGHTEN_PASSES):
            moved = False
            for pk in sorted(self.at):
                if pk in fixed or not any(
                    way.end in self.at
                    and (way.dx, way.dy) != (0, 0)
                    and not points_right(self.at[pk], self.at[way.end], way)
                    for way in self.ways[pk]
                ):
                    continue
                spot = self._straight_spot(pk)
                if spot is None or spot == self.at[pk]:
                    continue
                del self.taken[(*self.at[pk], self.floor[pk])]
                self.at[pk] = spot
                self.taken[(*spot, self.floor[pk])] = pk
                moved = True
            if not moved:
                return


def _agrees(rooms: list[MapRoom], ways: list[MapWay]) -> bool:
    """Whether the numbers already make one map: no shared square, every exit right."""
    at = {room.pk: (room.x, room.y) for room in rooms if None not in (room.x, room.y)}
    squares = {(*at[room.pk], room.floor) for room in rooms if room.pk in at}
    return len(squares) == len(at) and all(
        points_right(at[way.start], at[way.end], way)
        for way in ways
        if way.start in at and way.end in at
    )


def lay_out(
    rooms: Iterable[MapRoom], ways: Iterable[MapWay], *, base: Hashable | None = None
) -> dict[int, Square]:
    """Each room's square on one shared map.

    ``base`` names the group already on the map; its rooms never move. Without one the
    largest group keeps its squares, and numbers that already make one map are left as they
    are. Every numbered room comes back with a square; a room with no number comes back only
    when an exit says where it goes.
    """
    rooms, ways = list(rooms), list(ways)
    if base is None and _agrees(rooms, ways):
        base = "map"
        rooms = [room._replace(group=base) for room in rooms]
    layout = _Layout(rooms, ways, base)
    fixed = frozenset(layout.pieces[base]) if base in layout.pieces else frozenset()
    layout.place()
    layout.straighten(fixed)
    return layout.at
