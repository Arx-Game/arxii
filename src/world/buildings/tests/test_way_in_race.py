"""Two calls at once give a house one way in from its street (#5766).

``open_way_in`` looks for an exit that leads into the house and makes one when it finds
none. Two calls that both look before either has made its exit would each make one, so the
building's row is locked first. These tests run two real calls on two real Postgres
connections and hold them between the look and the making.
"""

from __future__ import annotations

import contextlib
import threading
from unittest.mock import patch

from django.db import connection
from django.db.models import QuerySet
from django.test import TransactionTestCase, tag
from evennia.utils import create

from evennia_extensions.factories import RoomProfileFactory
from evennia_extensions.models import RoomProfile
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.buildings import handover_services
from world.buildings.factories import BuildingFactory
from world.buildings.handover_services import open_way_in, ways_in
from world.buildings.models import Building

# How long a call waits before making its exit for the other to get as far. With the lock
# in place the other is blocked on the building's row, so this wait runs out once.
_RENDEZVOUS_SECONDS = 1


@tag("postgres", "regression")
class TwoCallsAtOnceTests(TransactionTestCase):
    """Regression for #5766. A house that nothing leads into, in a ward with one street."""

    def setUp(self) -> None:
        ward = AreaFactory(name="Lantern Ward", level=AreaLevel.WARD)
        self._room("Lantern Street", ward, is_outdoor=True)
        house = AreaFactory(name="The Cottage", level=AreaLevel.BUILDING, parent=ward)
        hall = self._room("Entry Hall", house, is_outdoor=False)
        self.building_pk = BuildingFactory(area=house, entry_room=hall).pk

    @staticmethod
    def _room(name: str, area, *, is_outdoor: bool) -> RoomProfile:
        room = create.create_object("typeclasses.rooms.Room", key=name, nohome=True)
        RoomProfile.objects.filter(objectdb=room).delete()
        return RoomProfileFactory(objectdb=room, area=area, is_outdoor=is_outdoor, is_public=True)

    def _race(self) -> int:
        """Two ``open_way_in`` calls at once; how many ways in the house has afterwards."""
        rendezvous = threading.Barrier(2)
        original = handover_services._street_for
        failures: list[BaseException] = []

        def wait_then_find_street(building: Building) -> RoomProfile | None:
            # Reached only by a call that saw no way in. A broken barrier (the other call
            # is waiting for the lock) lets this one go on.
            with contextlib.suppress(threading.BrokenBarrierError):
                rendezvous.wait(timeout=_RENDEZVOUS_SECONDS)
            return original(building)

        def call() -> None:
            try:
                open_way_in(Building.objects.get(pk=self.building_pk))
            except BaseException as exc:  # noqa: BLE001 - re-raised on the test thread
                failures.append(exc)
            finally:
                connection.close()

        with patch.object(handover_services, "_street_for", wait_then_find_street):
            threads = [threading.Thread(target=call) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        if failures:
            raise failures[0]
        return ways_in(Building.objects.get(pk=self.building_pk).area_id).count()

    def test_two_calls_at_once_make_one_way_in(self) -> None:
        """Regression for #5766. The second call waits, then finds the first one's exit."""
        self.assertEqual(self._race(), 1)

    def test_the_race_is_real_without_the_lock(self) -> None:
        """Control: with the building's lock taken out, the same two calls make two exits."""

        def unlocked(*_args: object, **_kwargs: object) -> QuerySet[Building]:
            return Building.objects.get_queryset()

        with patch.object(Building.objects, "select_for_update", unlocked):
            self.assertEqual(self._race(), 2)
