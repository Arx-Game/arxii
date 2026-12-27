"""Journeys: a party travels the overworld together, on foot and by ship (#1855, #2352).

Ysmay leads from the Harbor by way of Midway to Stonebridge. The walk costs action points
by the rule in ``docs/systems/travel.md``: the hours of a leg are its distance over the
method's speed, times the road's difficulty, and each hour costs two points, rounded up.
Walking covers 5 a hour here, so the first road (25 long) is 5 hours and 10 points, and
the second (10 long, half again as hard) is 3 hours and 6 points.
"""

from __future__ import annotations

from django.test import override_settings, tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.agriculture.models import FoodStockpile
from world.agriculture.services.production import get_food_config
from world.areas.factories import AreaFactory
from world.ships.factories import ShipDetailsFactory
from world.ships.models import ShipDetails
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.models import Domain
from world.travel.constants import TravelMode, VoyageStatus
from world.travel.factories import TravelHubFactory, TravelMethodFactory, TravelRouteFactory
from world.travel.models import TravelHub, TravelRoute, Voyage, VoyageInvite

FIRST_LEG_AP = 10
SECOND_LEG_AP = 6
LEADER_ONLY = "Only the voyage leader can do that."
STARVING = "you can't sail without provisions."


class OnTheRoadTogether(JourneyCase):
    """The roads are built once; the class holds keys and each test reads its own rows."""

    mode = TravelMode.LAND

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        harbor, midway, bridge = (
            TravelHubFactory(name=name, travel_modes=[cls.mode.value])
            for name in ("Harbor", "Midway", "Stonebridge")
        )
        TravelMethodFactory(name="Walking", is_default=True, base_speed=5.0, travel_mode=cls.mode)
        first_road = TravelRouteFactory(
            origin_hub=harbor, destination_hub=midway, distance=25, travel_mode=cls.mode
        )
        TravelRouteFactory(
            origin_hub=midway,
            destination_hub=bridge,
            distance=10,
            difficulty_modifier=1.5,
            travel_mode=cls.mode,
        )
        ysmay = cls.make_player("Ysmay", room=harbor.room_profile.objectdb)
        cls.give_points(ysmay, 40)
        cls.hub_ids = [harbor.pk, midway.pk, bridge.pk]
        cls.first_road_id = first_road.pk
        cls.ysmay_id = ysmay.pk
        cls.build_more(ysmay)
        flush_cache()

    @classmethod
    def build_more(cls, ysmay) -> None:
        """What a subclass adds to the world before the identity map is emptied."""

    def setUp(self) -> None:
        super().setUp()
        self.harbor, self.midway, self.bridge = (
            TravelHub.objects.get(pk=pk) for pk in self.hub_ids
        )
        self.quay = self.room_of(self.harbor)
        self.ysmay = ObjectDB.objects.get(pk=self.ysmay_id)

    @staticmethod
    def room_of(hub):
        return hub.room_profile.objectdb

    def traveler(self, name: str, *, points: int = 40):
        character = self.make_player(name, room=self.quay)
        self.give_points(character, points)
        return character

    @staticmethod
    def give_points(character, points: int) -> None:
        pool = ActionPointPool.get_or_create_for_character(character)
        pool.current = points
        pool.save()

    @staticmethod
    def points(character) -> int:
        pool = ActionPointPool.get_or_create_for_character(character)
        pool.refresh_from_db()
        return pool.current

    def invited(self, character) -> VoyageInvite:
        self.telnet(self.ysmay, f"voyage invite {character.key}")
        return VoyageInvite.objects.get(target_persona=character.sheet_data.primary_persona)

    def accepted(self, character) -> VoyageInvite:
        invite = self.invited(character)
        self.telnet(character, f"voyage accept {invite.pk}")
        return invite


class WalkingToStonebridge(OnTheRoadTogether):
    def test_the_party_that_accepted_and_stayed_walks_leg_by_leg(self) -> None:
        hobb, wren, dara = (self.traveler(name) for name in ("Hobb", "Wren", "Dara"))
        self.telnet(self.ysmay, "voyage Stonebridge")
        for line in ("voyage advance", "voyage arrive"):
            self.assertIn("You must depart first.", self.telnet(self.ysmay, line))
        self.accepted(hobb)
        self.invited(wren)  # she never answers
        self.accepted(dara)
        dara.location = self.make_room("The Lantern")
        dara.save()

        self.assertIn("You set out on your voyage.", self.telnet(self.ysmay, "voyage depart"))
        self.assertIn(
            "Voyage to Stonebridge (hub 1/3) via Walking.",
            self.telnet(self.ysmay, "voyage status"),
        )
        told = self.telnet(self.ysmay, "voyage advance")
        self.assertIn("You continue on your journey.", told)
        for walker in (self.ysmay, hobb):
            self.assertEqual(walker.location, self.room_of(self.midway), walker.key)
            self.assertEqual(self.points(walker), 40 - FIRST_LEG_AP)
        for stayed in (wren, dara):
            self.assertNotEqual(stayed.location, self.room_of(self.midway), stayed.key)
            self.assertEqual(self.points(stayed), 40)
            self.assertNotIn("Voyage to Stonebridge (hub", self.telnet(stayed, "voyage status"))

        told = self.telnet(self.ysmay, "voyage advance")
        self.assertIn("You have arrived at your destination.", told)
        self.assertEqual(hobb.location, self.room_of(self.bridge))
        self.assertEqual(self.points(hobb), 40 - FIRST_LEG_AP - SECOND_LEG_AP)
        self.assertIn(
            "You are not currently on a voyage.", self.telnet(self.ysmay, "voyage status")
        )

    def test_arriving_at_once_costs_every_leg_that_is_left(self) -> None:
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.telnet(self.ysmay, "voyage depart")
        self.assertIn("You arrive at your destination.", self.telnet(self.ysmay, "voyage arrive"))
        self.assertEqual(self.ysmay.location, self.room_of(self.bridge))
        self.assertEqual(self.points(self.ysmay), 40 - FIRST_LEG_AP - SECOND_LEG_AP)

    def test_who_cannot_pay_stays_behind_and_a_leader_who_cannot_pay_stops_everyone(self) -> None:
        hobb = self.traveler("Hobb", points=FIRST_LEG_AP - 1)
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.accepted(hobb)
        self.telnet(self.ysmay, "voyage depart")
        self.give_points(self.ysmay, FIRST_LEG_AP - 1)
        told = self.telnet(self.ysmay, "voyage advance")
        self.assertIn("You can't afford the AP for this leg.", told)
        self.assertEqual(self.ysmay.location, self.quay)

        self.give_points(self.ysmay, FIRST_LEG_AP)
        self.telnet(self.ysmay, "voyage advance")
        self.assertEqual(self.ysmay.location, self.room_of(self.midway))
        self.assertEqual(self.points(self.ysmay), 0)
        self.assertEqual(hobb.location, self.quay)
        self.assertEqual(self.points(hobb), FIRST_LEG_AP - 1)

    def test_the_leader_leads(self) -> None:
        hobb = self.traveler("Hobb")
        wren = self.traveler("Wren")
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.accepted(hobb)
        self.telnet(self.ysmay, "voyage depart")
        for line in ("voyage advance", "voyage arrive"):
            self.assertIn(LEADER_ONLY, self.telnet(hobb, line))
        self.assertIn(
            "You can only invite people before departing.",
            self.telnet(self.ysmay, "voyage invite Wren"),
        )
        self.assertIn("That voyage has already departed.", self.telnet(self.ysmay, "voyage depart"))
        self.assertFalse(
            VoyageInvite.objects.filter(target_persona=wren.sheet_data.primary_persona).exists()
        )

    def test_an_invitation_is_given_once_and_answered_once(self) -> None:
        hobb, wren = self.traveler("Hobb"), self.traveler("Wren")
        self.telnet(self.ysmay, "voyage Stonebridge")
        invite = self.accepted(hobb)
        self.assertIn("You've already invited them.", self.telnet(self.ysmay, "voyage invite Hobb"))
        self.assertIn(
            "You've already responded to that invite.",
            self.telnet(hobb, f"voyage decline {invite.pk}"),
        )
        self.assertIn("Accepted: Hobb", self.telnet(self.ysmay, "voyage status"))
        invite.refresh_from_db()
        self.assertIsNotNone(invite.responded_at)
        late = self.invited(wren)
        self.telnet(self.ysmay, "voyage depart")
        self.assertIn(
            "That voyage has already departed.", self.telnet(wren, f"voyage accept {late.pk}")
        )

    def test_someone_in_another_room_cannot_be_invited(self) -> None:
        self.make_player("Hobb", room=self.make_room("The Lantern"))
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.assertIn("'Hobb' not found.", self.telnet(self.ysmay, "voyage invite Hobb"))
        self.assertFalse(VoyageInvite.objects.exists())

    def test_the_way_must_be_open_and_the_leader_at_its_start(self) -> None:
        self.telnet(self.ysmay, "voyage Stonebridge")
        self.ysmay.location = self.make_room("The Lantern")
        self.ysmay.save()
        self.assertIn("You must be at Harbor to depart.", self.telnet(self.ysmay, "voyage depart"))
        self.ysmay.location = self.quay
        self.ysmay.save()
        no_route = "There's no route from here to that destination."
        # Stonebridge is two legs away.
        with override_settings(OVERWORLD_MAX_HOPS=1):
            self.assertIn(no_route, self.telnet(self.ysmay, "voyage depart"))
        first_road = TravelRoute.objects.get(pk=self.first_road_id)
        first_road.is_active = False
        first_road.save()
        self.assertIn(no_route, self.telnet(self.ysmay, "voyage depart"))
        first_road.is_active = True
        first_road.save()
        with override_settings(OVERWORLD_MAX_HOPS=2):
            self.assertIn("You set out on your voyage.", self.telnet(self.ysmay, "voyage depart"))

    def test_with_no_voyage_there_is_nothing_to_do(self) -> None:
        self.traveler("Hobb")
        for line in ("advance", "arrive", "stop", "depart", "invite Hobb"):
            self.assertIn("You are not on a voyage.", self.telnet(self.ysmay, f"voyage {line}"))

    def test_the_web_page_lists_where_and_how_she_can_go(self) -> None:
        TravelHubFactory(name="Drowned Pier", is_active=False)
        TravelMethodFactory(name="Riding")
        page = self.api(AccountFactory())
        hubs = page.get("/api/travel/hubs/")
        self.assertEqual(hubs.status_code, 200, hubs.content)
        self.assertEqual({row["name"] for row in hubs.json()}, {"Harbor", "Midway", "Stonebridge"})
        methods = page.get("/api/travel/methods/").json()
        self.assertEqual({row["name"] for row in methods}, {"Walking", "Riding"})
        for listing in ("voyages", "invites"):
            self.assertEqual(page.get(f"/api/travel/{listing}/").json(), [], listing)

    def test_a_visitor_who_is_not_signed_in_sees_none_of_it(self) -> None:
        for listing in ("hubs", "methods", "voyages", "invites"):
            refused = self.api().get(f"/api/travel/{listing}/")
            self.assertEqual(refused.status_code, 403, listing)


class TheRoadsAsStaffLaidThem(OnTheRoadTogether):
    """The same two roads, walked home again or with more laid beside them."""

    def hub_beside(self, hub, name: str, **kwargs) -> TravelHub:
        """A new hub with a two-way road of its own from ``hub``."""
        other = TravelHubFactory(name=name, travel_modes=[self.mode.value], **kwargs)
        self.road(hub, other)
        return other

    def road(self, start, end) -> None:
        TravelRouteFactory(
            origin_hub=start,
            destination_hub=end,
            distance=10,
            travel_mode=self.mode,
            is_bidirectional=True,
        )

    def depart_for(self, hub) -> str:
        self.telnet(self.ysmay, f"voyage {hub.name}")
        return self.telnet(self.ysmay, "voyage depart")

    @tag("regression")
    def test_the_way_back_along_the_same_roads(self) -> None:
        """Regression for a voyage against a two-way road that wrote down the wrong stops."""
        for road in TravelRoute.objects.all():
            road.is_bidirectional = True
            road.save()
        self.ysmay.location = self.room_of(self.bridge)
        self.ysmay.save()
        self.assertIn("You set out on your voyage.", self.depart_for(self.harbor))
        self.assertIn("You continue on your journey.", self.telnet(self.ysmay, "voyage advance"))
        self.assertEqual(self.ysmay.location, self.room_of(self.midway))
        self.assertIn("You arrive at your destination.", self.telnet(self.ysmay, "voyage arrive"))
        self.assertEqual(self.ysmay.location, self.quay)
        self.assertEqual(self.points(self.ysmay), 40 - FIRST_LEG_AP - SECOND_LEG_AP)

    @tag("regression")
    def test_a_hub_for_getting_on_and_off_is_never_passed_through(self) -> None:
        """Regression for a route that went through a hub marked as no transit stop."""
        jetty = self.hub_beside(self.harbor, "Jetty", is_transit_stop=False)
        island = self.hub_beside(jetty, "Island")
        no_route = "There's no route from here to that destination."
        self.assertIn(no_route, self.depart_for(island))
        self.telnet(self.ysmay, "voyage stop")
        # It may still be where a voyage ends, and where one begins.
        self.assertIn("You set out on your voyage.", self.depart_for(jetty))
        self.telnet(self.ysmay, "voyage arrive")
        self.assertIn("You set out on your voyage.", self.depart_for(island))
        self.telnet(self.ysmay, "voyage arrive")
        self.assertEqual(self.ysmay.location, self.room_of(island))

    @tag("regression")
    def test_dead_ends_do_not_make_a_short_trip_too_long(self) -> None:
        """Regression for a two leg trip refused because many roads led elsewhere."""
        for number in range(3):
            self.hub_beside(self.harbor, f"Dead End {number}")
        self.telnet(self.ysmay, "voyage Stonebridge")
        with override_settings(OVERWORLD_MAX_HOPS=2):
            self.assertIn("You set out on your voyage.", self.telnet(self.ysmay, "voyage depart"))


class SailingWithACrewToFeed(OnTheRoadTogether):
    """A ship's crew eats from its owner's stores each leg (#2217).

    The crew of 10 needs 5 food each, 50 a leg. Short food raises the leg's cost by the
    share that is missing times the 50 percent surcharge set here.
    """

    mode = TravelMode.SEA

    @classmethod
    def build_more(cls, ysmay) -> None:
        persona = ysmay.sheet_data.primary_persona
        house = OrganizationFactory()
        OrganizationMembershipFactory(organization=house, persona=persona, rank=1)
        domain = Domain.objects.create(
            area=AreaFactory(), name="Saltmarsh", owner_org=house, population=100
        )
        cls.stores_id = FoodStockpile.objects.create(domain=domain, stored=500).pk
        cls.ship_id = ShipDetailsFactory(building__owner_persona=persona, crew_capacity=10).pk
        config = get_food_config()
        config.crew_food_per_leg = 5
        config.ship_provisioning_ap_surcharge = 50
        config.save()

    def setUp(self) -> None:
        super().setUp()
        self.stores = FoodStockpile.objects.get(pk=self.stores_id)
        self.ship = ShipDetails.objects.get(pk=self.ship_id)

    def set_sail(self) -> None:
        started = self.web(
            self.ysmay, "start_voyage", destination_id=self.bridge.pk, ship_id=self.ship.pk
        )
        self.assertTrue(started.detail.success, started.detail.message)
        self.telnet(self.ysmay, "voyage depart")

    def test_a_fed_crew_sails_at_the_plain_cost_and_eats(self) -> None:
        self.set_sail()
        told = self.telnet(self.ysmay, "voyage advance")
        self.assertIn("You continue on your journey.", told)
        self.assertEqual(self.points(self.ysmay), 40 - FIRST_LEG_AP)
        self.stores.refresh_from_db()
        self.assertEqual(self.stores.stored, 500 - 50)

    def test_half_rations_make_the_leg_a_quarter_dearer(self) -> None:
        self.stores.stored = 25
        self.stores.save()
        self.set_sail()
        self.telnet(self.ysmay, "voyage advance")
        self.assertEqual(self.ysmay.location, self.room_of(self.midway))
        # 10 points and a quarter more is 12.5, rounded up.
        self.assertEqual(self.points(self.ysmay), 40 - 13)

    def test_no_food_or_no_owner_and_the_ship_stays_in_port(self) -> None:
        self.stores.stored = 0
        self.stores.save()
        self.set_sail()
        self.assertIn(STARVING, self.telnet(self.ysmay, "voyage advance"))
        self.stores.stored = 500
        self.stores.save()
        self.ship.building.owner_persona = None
        self.ship.building.save()
        self.assertIn(STARVING, self.telnet(self.ysmay, "voyage advance"))
        self.assertEqual(self.ysmay.location, self.quay)
        self.assertEqual(self.points(self.ysmay), 40)
        self.assertEqual(Voyage.objects.get().status, VoyageStatus.IN_TRANSIT)
