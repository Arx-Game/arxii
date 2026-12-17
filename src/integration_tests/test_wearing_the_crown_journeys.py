"""Journeys for ``crown`` (#4061, #5350): see who wears the city's crown, call the vote for a
family, and cast a vote. Bob leads Dread Buns, which holds a ward of Luxen; the Gutter Kings
are sworn to it. Each types what the person types through the real command handler and asserts
what they were told and what the rows now hold."""

from __future__ import annotations

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.societies.constants import CrownBidStatus
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.houses.services import swear_fealty
from world.societies.membership_services import ensure_default_rank_ladder
from world.societies.models import CrownBid, CrownVote
from world.societies.seeds import seed_crime_vote_weights
from world.societies.turf_services import apply_turf_push


def _org(name: str):
    org = OrganizationFactory(name=name)
    ensure_default_rank_ladder(org)
    return org


class WearingTheCrown(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        seed_crime_vote_weights()
        self.city = AreaFactory(level=AreaLevel.BARONY, name="Luxen")
        self.wards = [AreaFactory(level=AreaLevel.WARD, parent=self.city) for _ in range(3)]
        self.buns = _org("Dread Buns")
        self.lesser = _org("Gutter Kings")
        self.hands = _org("Sable Hands")
        apply_turf_push(self.buns, self.wards[0], 60)
        apply_turf_push(self.lesser, self.wards[1], 60)
        swear_fealty(vassal=self.lesser, liege=self.buns, tithe_pct=0)
        apply_turf_push(self.hands, self.wards[2], 60)
        self.market = self.make_room("The Luxen Market")
        RoomProfileFactory(objectdb=self.market, area=self.wards[0])
        self.bob = self.make_player("Bob", room=self.market)
        OrganizationMembershipFactory(
            organization=self.buns, persona=self.bob.sheet_data.primary_persona, rank=1
        )

    def test_the_hub_reads_the_city_the_room_stands_in(self) -> None:
        told = self.telnet(self.bob, "crown")
        self.assertIn("Nobody wears the crown of |wLuxen|n.", told)
        self.assertIn("No vote is open.", told)
        self.bob.move_to(self.make_room("The Wilds"), quiet=True)
        self.assertIn(
            "That cannot be done now. No city claims this ground.", self.telnet(self.bob, "crown")
        )

    def test_a_family_calls_the_vote_and_a_seat_casts_it(self) -> None:
        self.assertIn("'Nowhere' not found.", self.telnet(self.bob, "crown bid Nowhere"))
        self.assertIn(
            "That cannot be done now. No vote is open.", self.telnet(self.bob, "crown vote for")
        )
        self.assertIn(
            "Dread Buns bids for the crown of Luxen.", self.telnet(self.bob, "crown bid Dread Buns")
        )
        bid = CrownBid.objects.get(city=self.city)
        self.assertEqual((bid.bidder, bid.status), (self.buns, CrownBidStatus.OPEN))
        self.assertIn("|cDread Buns|n bids for the crown", self.telnet(self.bob, "crown"))
        self.assertIn(
            "A vote is already open in this city.", self.telnet(self.bob, "crown bid Dread Buns")
        )

        self.assertIn(
            "You vote for Dread Buns, and your word carries 20.",
            self.telnet(self.bob, "crown vote for"),
        )
        self.assertIn("You have voted for (20).", self.telnet(self.bob, "crown"))
        self.assertIn("You vote against Dread Buns", self.telnet(self.bob, "crown vote against"))
        vote = CrownVote.objects.get(bid=bid)
        self.assertFalse(vote.in_favor)
        self.assertEqual(CrownVote.objects.filter(bid=bid).count(), 1)

    def test_only_a_leader_calls_for_the_family_and_a_side_is_for_or_against(self) -> None:
        associate = self.make_player("Cole", room=self.market)
        OrganizationMembershipFactory(
            organization=self.buns, persona=associate.sheet_data.primary_persona, rank=5
        )
        self.assertIn(
            "You do not speak for Dread Buns.", self.telnet(associate, "crown bid Dread Buns")
        )
        self.assertFalse(CrownBid.objects.exists())
        self.telnet(self.bob, "crown bid Dread Buns")
        told = self.telnet(self.bob, "crown vote maybe")
        self.assertIn("'side'", told)
        self.assertIn("for", told)
        self.assertIn("against", told)
        self.assertFalse(CrownVote.objects.exists())
        usage = self.telnet(self.bob, "crown bid")
        self.assertIn("crown bid <organization>", usage)
