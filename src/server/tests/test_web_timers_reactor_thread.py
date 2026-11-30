"""Regression for timers a web request armed and cancelled off the reactor thread."""

from contextlib import contextmanager
from unittest.mock import patch

from django.test import TestCase, tag
from django.utils import timezone
from evennia.scripts.taskhandler import TASK_HANDLER
from rest_framework.test import APIClient
from twisted.internet import reactor
from twisted.internet.task import Clock
from twisted.python import threadable

from actions.definitions.movement import StopTravelAction, TravelAction
from evennia_extensions.factories import AccountFactory, ObjectDBFactory
from evennia_extensions.models import RoomProfile
from world.areas.factories import AreaFactory
from world.items.factories import ItemInstanceFactory
from world.npc_services.servant_ambience import prepare_meal
from world.npc_services.servant_fetch import cancel_servant_fetch, servant_fetch_item
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory


class WebTimerThreadTests(TestCase):
    """The reactor's timer list is not thread safe, and a web request runs on a pool thread.

    ``_on_a_web_thread`` makes Twisted answer that the running thread is not the reactor's,
    with a running reactor whose handed-off calls are only queued. Timers land on a Clock.
    """

    def setUp(self) -> None:
        self.account = AccountFactory()
        entry = RosterEntryFactory()
        RosterTenureFactory(
            player_data=PlayerDataFactory(account=self.account),
            roster_entry=entry,
            start_date=timezone.now(),
            end_date=None,
        )
        area = AreaFactory()
        self.rooms = []
        for index in range(2):
            room = ObjectDBFactory(
                db_key=f"TimerRoom{index}", db_typeclass_path="typeclasses.rooms.Room"
            )
            RoomProfile.objects.update_or_create(
                objectdb=room, defaults={"area": area, "is_public": True}
            )
            self.rooms.append(room)
        ObjectDBFactory(
            db_key="onward",
            db_typeclass_path="typeclasses.exits.Exit",
            location=self.rooms[0],
            destination=self.rooms[1],
        )
        self.character = entry.character_sheet.character
        self.character.location = self.rooms[0]
        self.clock = Clock()
        clock_patch = patch.object(TASK_HANDLER, "clock", self.clock)
        clock_patch.start()
        self.addCleanup(clock_patch.stop)
        self.queued: list = []

    @contextmanager
    def _on_a_web_thread(self):
        with (
            patch.object(threadable, "ioThread", -1),
            patch.object(reactor, "running", True),
            patch.object(
                reactor,
                "callFromThread",
                side_effect=lambda call, *args: self.queued.append((call, args)),
            ),
        ):
            yield

    def _run_the_reactor_queue(self) -> None:
        for call, args in self.queued:
            call(*args)
        self.queued.clear()

    def _armed(self) -> int:
        return len(self.clock.getDelayedCalls())

    def _assert_armed_by_the_reactor(self) -> None:
        self.assertEqual(self._armed(), 0, "the web thread armed a timer")
        self._run_the_reactor_queue()
        self.assertEqual(self._armed(), 1)

    @tag("regression")
    def test_travel_from_the_web_arms_its_hop_on_the_reactor(self) -> None:
        """Regression for #3771. The web's travel button armed the hop on a pool thread."""
        client = APIClient()
        client.force_authenticate(user=self.account)

        with self._on_a_web_thread():
            response = client.post(
                f"/api/actions/characters/{self.character.pk}/dispatch/",
                {
                    "ref": {"backend": "registry", "registry_key": "travel_to"},
                    "kwargs": {"target": self.rooms[1].pk},
                },
                format="json",
            )

        self.assertEqual(response.data.get("success"), True, response.data)
        self._assert_armed_by_the_reactor()

    @tag("regression")
    def test_a_fetch_from_the_web_arms_its_delivery_on_the_reactor(self) -> None:
        """Regression for #3771. A fetch asked for on the web armed on a pool thread."""
        item = ItemInstanceFactory()

        with self._on_a_web_thread():
            servant_fetch_item(actor=self.character, item_instance=item)

        self._assert_armed_by_the_reactor()

    @tag("regression")
    def test_a_meal_ordered_from_the_web_arms_its_arrival_on_the_reactor(self) -> None:
        """Regression for #3771. Ordering a meal on the web armed on a pool thread."""
        with self._on_a_web_thread():
            prepare_meal(self.character)

        self._assert_armed_by_the_reactor()

    @tag("regression")
    def test_stopping_travel_from_the_web_cancels_on_the_reactor(self) -> None:
        """Regression for #3771. Stopping a walk on the web cancelled from a pool thread."""
        TravelAction().run(self.character, target=self.rooms[1])

        with self._on_a_web_thread():
            StopTravelAction().run(self.character)

        self.assertEqual(self._armed(), 1, "the web thread cancelled the timer")
        self._run_the_reactor_queue()
        self.assertEqual(self._armed(), 0)

    @tag("regression")
    def test_a_move_on_the_web_cancels_a_fetch_on_the_reactor(self) -> None:
        """Regression for #3771. Moving during a web request cancelled from a pool thread."""
        servant_fetch_item(actor=self.character, item_instance=ItemInstanceFactory())

        with self._on_a_web_thread():
            cancel_servant_fetch(self.character)

        self.assertEqual(self._armed(), 1, "the web thread cancelled the timer")
        self._run_the_reactor_queue()
        self.assertEqual(self._armed(), 0)
