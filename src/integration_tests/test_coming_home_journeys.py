"""Journeys through ``home`` (#3657, tranche 9).

Ysmay makes a room her home and recalls to it. Each journey types what a player
types through the command handler and asserts what she was told and what the rows
hold.
"""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.factories import AreaFactory
from world.locations.constants import HolderType, LocationParentType, LocationRole
from world.locations.models import LocationTenancy
from world.locations.services import end_tenancy, has_standing, transfer_ownership
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory


class ComingHome(JourneyCase):
    """Ysmay has nowhere to recall to until a house she belongs to lets her settle in."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.hobb = self.make_player("Hobb", room=self.lantern)
        self.ysmay.home = None
        self.ysmay.save()
        self.watch(self.hobb)

    def test_she_has_no_home_until_she_has_standing_somewhere(self) -> None:
        self.assertIn("You have no home set.", self.telnet(self.ysmay, "home"))
        self.assertIn("You have no standing in this room.", self.telnet(self.ysmay, "home/set"))
        self.assertIsNone(self.ysmay.home)

        # Her house rents the lodging; a member of the house may call it home.
        profile = RoomProfileFactory()
        lodging = profile.objectdb
        house = OrganizationFactory(name="House Vane")
        LocationTenancy.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=profile,
            tenant_type=HolderType.ORGANIZATION,
            tenant_organization=house,
            kind=LocationRole.TENANT,
        )
        OrganizationMembershipFactory(
            organization=house, persona=self.ysmay.sheet_data.primary_persona
        )
        self.ysmay.location = lodging
        self.ysmay.save()
        self.assertIn("This is home now.", self.telnet(self.ysmay, "home/set"))
        self.assertEqual(self.ysmay.home, lodging)
        self.assertEqual(self.ysmay.sheet_data.current_residence_id, profile.pk)
        self.assertTrue(
            LocationTenancy.objects.filter(
                tenant_persona=self.ysmay.sheet_data.primary_persona, room_profile=profile
            ).exists()
        )

        # Hobb is of the same house: the lodging is his home too, without taking hers, and the
        # house's own row is nobody's home (#2036).
        OrganizationMembershipFactory(
            organization=house, persona=self.hobb.sheet_data.primary_persona
        )
        self.hobb.location = lodging
        self.hobb.save()
        self.assertIn("This is home now.", self.telnet(self.hobb, "home/set"))
        homes = LocationTenancy.objects.filter(room_profile=profile, is_primary_home=True)
        self.assertCountEqual(
            [row.tenant_persona for row in homes],
            [player.sheet_data.primary_persona for player in (self.ysmay, self.hobb)],
        )
        self.assertEqual(self.ysmay.sheet_data.current_residence_id, profile.pk)
        self.hobb.location = self.lantern
        self.hobb.save()

        # From the Lantern, `home` (and its alias) carries her back; the Lantern sees her go.
        self.ysmay.location = self.lantern
        self.ysmay.save()
        self.telnet(self.ysmay, "home")
        self.assertEqual(self.ysmay.location, lodging)
        self.ysmay.location = self.lantern
        self.ysmay.save()
        self.telnet(self.ysmay, "recall")
        self.assertEqual(self.ysmay.location, lodging)
        self.assertTold(self.hobb, "Ysmay")


class AHomeLastsAsLongAsTheStanding(JourneyCase):
    """Ysmay calls a room her home only because House Vane rents it."""

    def setUp(self) -> None:
        super().setUp()
        profile = RoomProfileFactory(area=AreaFactory())
        self.profile = profile
        self.lodging = profile.objectdb
        self.ysmay = self.make_player("Ysmay", room=self.lodging)
        self.ysmay.home = None
        self.ysmay.save()
        self.persona = self.ysmay.sheet_data.primary_persona
        self.house = OrganizationFactory(name="House Vane")
        self.lease = LocationTenancy.objects.create(
            parent_type=LocationParentType.ROOM,
            room_profile=profile,
            tenant_type=HolderType.ORGANIZATION,
            tenant_organization=self.house,
            kind=LocationRole.TENANT,
        )
        self.head = self.make_player("Corvin", room=self.lodging)
        OrganizationMembershipFactory(
            organization=self.house, persona=self.head.sheet_data.primary_persona, rank=1
        )
        OrganizationMembershipFactory(organization=self.house, persona=self.persona, rank=5)
        self.assertIn("This is home now.", self.telnet(self.ysmay, "home/set"))

    def assert_no_longer_hers(self) -> None:
        self.assertFalse(has_standing(self.persona, self.lodging))
        self.assertIsNone(self.ysmay.sheet_data.current_residence_id)
        self.assertIn("You have no standing in this room.", self.telnet(self.ysmay, "home/set"))

    @tag("regression")
    def test_leaving_the_house_ends_the_home(self) -> None:
        """Regression for a home that stayed hers after she left the house that rented it."""
        self.telnet(self.ysmay, "org leave House Vane")
        self.assert_no_longer_hers()

    @tag("regression")
    def test_being_expelled_ends_the_home(self) -> None:
        """Regression for a home that stayed hers after the house put her out."""
        self.telnet(self.head, "org expel Ysmay in House Vane")
        self.assert_no_longer_hers()

    @tag("regression")
    def test_the_end_of_the_houses_lease_ends_the_home(self) -> None:
        """Regression for a home that stayed hers after the house's lease had ended."""
        end_tenancy(self.lease)
        self.assert_no_longer_hers()

    @tag("regression")
    def test_a_deed_nearer_the_room_ends_the_home(self) -> None:
        """Regression for a home that outlived a new deed that took the room from the house."""
        end_tenancy(self.lease)
        transfer_ownership(area=self.profile.area, to_organization=self.house)
        self.assertIn("This is home now.", self.telnet(self.ysmay, "home/set"))
        transfer_ownership(room_profile=self.profile, to_persona=self.head_persona())
        self.assert_no_longer_hers()

    @tag("regression")
    def test_selling_a_deed_she_came_to_hold_later_ends_the_claim(self) -> None:
        """Regression for a claimed home that stayed after her later deed was sold."""
        transfer_ownership(room_profile=self.profile, to_persona=self.persona)
        end_tenancy(self.lease)
        transfer_ownership(room_profile=self.profile, to_persona=self.head_persona())
        self.assert_no_longer_hers()

    def head_persona(self):
        return self.head.sheet_data.primary_persona

    def test_a_tenancy_of_her_own_with_no_claim_mark_stays(self) -> None:
        """A tenancy written before home claims were marked outlives the house's lease."""
        own = LocationTenancy.objects.get(tenant_persona=self.persona)
        own.notes = ""
        own.save(update_fields=["notes"])
        end_tenancy(self.lease)
        self.assertTrue(has_standing(self.persona, self.lodging))
        self.assertIn("This is home now.", self.telnet(self.ysmay, "home/set"))
