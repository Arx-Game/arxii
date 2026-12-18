from django.test import TestCase
from django.utils import timezone

from evennia_extensions.factories import RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.locations.constants import HolderType, LocationParentType, LocationRole
from world.locations.models import LocationOwnership, LocationTenancy
from world.locations.services import (
    _persona_organization_ids,
    is_owner,
    ownership_for,
    tenancies_for,
)
from world.scenes.factories import PersonaFactory
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
)


def _holds_a_grant(persona, room) -> bool:
    """What ``is_tenant`` used to mean: holds any active grant here, of any rung.

    #3902 removed ``is_tenant`` rather than redefining it, because after the ladder
    landed the name would have answered a question nobody was asking -- "holds
    something, we are not saying what". Call sites now name their rung through
    ``has_standing``. These tests are about the CASCADE and the org-membership bridge,
    not about rungs, so they keep the old any-grant predicate spelled out locally.
    """
    return bool(tenancies_for(persona, room))


class PersonaOrganizationIdsTests(TestCase):
    def test_returns_empty_set_for_persona_with_no_memberships(self) -> None:
        persona = PersonaFactory()
        self.assertEqual(_persona_organization_ids(persona), set())

    def test_returns_all_org_ids_for_member(self) -> None:
        persona = PersonaFactory()
        org_a = OrganizationFactory()
        org_b = OrganizationFactory()
        OrganizationMembershipFactory(persona=persona, organization=org_a)
        OrganizationMembershipFactory(persona=persona, organization=org_b)
        self.assertEqual(_persona_organization_ids(persona), {org_a.pk, org_b.pk})

    def test_excludes_orgs_persona_is_not_a_member_of(self) -> None:
        persona = PersonaFactory()
        joined_org = OrganizationFactory()
        OrganizationFactory()  # unjoined org — must not appear in result
        OrganizationMembershipFactory(persona=persona, organization=joined_org)
        self.assertEqual(_persona_organization_ids(persona), {joined_org.pk})

    def test_excludes_an_org_the_persona_has_left(self) -> None:
        """Leaving gives up the organization's keys (#3901).

        This helper gates org-inherited tenancy and vault access. It used to assert
        that ``OrganizationMembership`` had no lifecycle fields and that departures
        were deletes, which stopped being true when ``left_at`` landed — so a former
        member kept every door the organization had opened for them.
        """
        persona = PersonaFactory()
        org = OrganizationFactory()
        OrganizationMembershipFactory(persona=persona, organization=org, left_at=timezone.now())
        self.assertEqual(_persona_organization_ids(persona), set())

    def test_excludes_an_org_the_persona_was_exiled_from(self) -> None:
        """Being thrown out is not a way to keep the key."""
        persona = PersonaFactory()
        org = OrganizationFactory()
        now = timezone.now()
        OrganizationMembershipFactory(persona=persona, organization=org, left_at=now, exiled_at=now)
        self.assertEqual(_persona_organization_ids(persona), set())


class OwnershipForTests(TestCase):
    def setUp(self) -> None:
        self.city = AreaFactory(level=AreaLevel.BARONY)
        self.ward = AreaFactory(level=AreaLevel.WARD, parent=self.city)
        self.profile = RoomProfileFactory(area=self.ward)
        self.room = self.profile.objectdb

    def test_direct_persona_owner_matches(self) -> None:
        persona = PersonaFactory()
        row = LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=self.ward,
            holder_type=HolderType.PERSONA,
            holder_persona=persona,
        )
        self.assertEqual(ownership_for(persona, self.room), row)
        self.assertTrue(is_owner(persona, self.room))

    def test_unrelated_persona_does_not_match(self) -> None:
        owner = PersonaFactory()
        stranger = PersonaFactory()
        LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=self.ward,
            holder_type=HolderType.PERSONA,
            holder_persona=owner,
        )
        self.assertIsNone(ownership_for(stranger, self.room))
        self.assertFalse(is_owner(stranger, self.room))

    def test_org_member_has_standing(self) -> None:
        org = OrganizationFactory()
        member = PersonaFactory()
        OrganizationMembershipFactory(persona=member, organization=org)
        row = LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=self.ward,
            holder_type=HolderType.ORGANIZATION,
            holder_organization=org,
        )
        self.assertEqual(ownership_for(member, self.room), row)
        self.assertTrue(is_owner(member, self.room))

    def test_org_non_member_does_not_match(self) -> None:
        org = OrganizationFactory()
        non_member = PersonaFactory()
        LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=self.ward,
            holder_type=HolderType.ORGANIZATION,
            holder_organization=org,
        )
        self.assertIsNone(ownership_for(non_member, self.room))
        self.assertFalse(is_owner(non_member, self.room))

    def test_no_ownership_in_chain(self) -> None:
        persona = PersonaFactory()
        self.assertIsNone(ownership_for(persona, self.room))
        self.assertFalse(is_owner(persona, self.room))

    def test_org_ownership_cascades_to_room(self) -> None:
        """Building (city in this case) owns; query the room within."""
        org = OrganizationFactory()
        member = PersonaFactory()
        OrganizationMembershipFactory(persona=member, organization=org)
        row = LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=self.city,
            holder_type=HolderType.ORGANIZATION,
            holder_organization=org,
        )
        self.assertEqual(ownership_for(member, self.room), row)

    def test_alt_persona_of_owner_not_recognized_as_owner(self) -> None:
        """An alt_persona (secondary persona of the same character) does
        not automatically get owner standing.

        OOC the character owns the room, but the WHOLE POINT of a
        secondary persona is that it's secret — the household knows the
        outward-facing persona as the owner, and would treat the
        character's other personas as intruders unless those personas
        have been discovered/revealed. Substrate is therefore strictly
        per-persona; downstream PersonaDiscovery-aware code can compose
        a discovery-respecting check on top.

        Distinct from the alt_characters case (different CharacterSheet,
        same Account) — those never share standing under any
        circumstance.
        """
        from world.character_sheets.factories import CharacterSheetFactory
        from world.scenes.models import PersonaType

        sheet = CharacterSheetFactory()
        primary = sheet.primary_persona
        alt_persona = PersonaFactory(character_sheet=sheet, persona_type=PersonaType.ESTABLISHED)
        LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=self.ward,
            holder_type=HolderType.PERSONA,
            holder_persona=primary,
        )
        self.assertTrue(is_owner(primary, self.room))
        self.assertFalse(is_owner(alt_persona, self.room))

    def test_alt_persona_with_own_org_membership_gets_standing(self) -> None:
        """An alt_persona with its OWN independent OrganizationMembership
        gets standing via that membership — the substrate is per-persona,
        not per-character. Locks in that having a sibling persona who
        is a member is NOT the same as having the membership.
        """
        from world.character_sheets.factories import CharacterSheetFactory
        from world.scenes.models import PersonaType

        sheet = CharacterSheetFactory()
        primary = sheet.primary_persona
        alt_persona = PersonaFactory(character_sheet=sheet, persona_type=PersonaType.ESTABLISHED)
        org = OrganizationFactory()
        # Only the alt_persona joins the org — primary has no membership.
        OrganizationMembershipFactory(persona=alt_persona, organization=org)
        LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=self.ward,
            holder_type=HolderType.ORGANIZATION,
            holder_organization=org,
        )
        self.assertTrue(is_owner(alt_persona, self.room))
        self.assertFalse(is_owner(primary, self.room))


class OwnershipForQueryBudgetTests(TestCase):
    """Lock the query budget so it doesn't silently regress."""

    def test_persona_holder_short_circuits_org_lookup(self) -> None:
        ward = AreaFactory(level=AreaLevel.WARD)
        profile = RoomProfileFactory(area=ward)
        persona = PersonaFactory()
        LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=ward,
            holder_type=HolderType.PERSONA,
            holder_persona=persona,
        )
        from evennia.objects.models import ObjectDB

        room = ObjectDB.objects.get(pk=profile.objectdb.pk)
        # PERSONA-holder match, first read: the room's deeds (1) and the ward's
        # deeds (1). The persona compare reads nothing.
        with self.assertNumQueries(2):
            ownership_for(persona, room)

    def test_org_holder_costs_three_queries(self) -> None:
        ward = AreaFactory(level=AreaLevel.WARD)
        profile = RoomProfileFactory(area=ward)
        org = OrganizationFactory()
        member = PersonaFactory()
        OrganizationMembershipFactory(persona=member, organization=org)
        LocationOwnership.objects.create(
            parent_type=LocationParentType.AREA,
            area=ward,
            holder_type=HolderType.ORGANIZATION,
            holder_organization=org,
        )
        from evennia.objects.models import ObjectDB

        room = ObjectDB.objects.get(pk=profile.objectdb.pk)
        # ORGANIZATION-holder match, first read: the room's deeds (1), the ward's
        # deeds (1) and the member's organization memberships (1).
        with self.assertNumQueries(3):
            ownership_for(member, room)


class TenanciesForTests(TestCase):
    def setUp(self) -> None:
        self.building = AreaFactory(level=AreaLevel.BUILDING)
        self.profile = RoomProfileFactory(area=self.building)
        self.room = self.profile.objectdb

    def test_direct_persona_tenant_matches(self) -> None:
        tenant = PersonaFactory()
        row = LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.ROOM,
            room_profile=self.profile,
            tenant_type=HolderType.PERSONA,
            tenant_persona=tenant,
        )
        self.assertEqual(list(tenancies_for(tenant, self.room)), [row])
        self.assertTrue(_holds_a_grant(tenant, self.room))

    def test_unrelated_persona_returns_empty(self) -> None:
        tenant = PersonaFactory()
        stranger = PersonaFactory()
        LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.ROOM,
            room_profile=self.profile,
            tenant_type=HolderType.PERSONA,
            tenant_persona=tenant,
        )
        self.assertEqual(list(tenancies_for(stranger, self.room)), [])
        self.assertFalse(_holds_a_grant(stranger, self.room))

    def test_org_member_has_tenant_standing(self) -> None:
        org = OrganizationFactory()
        member = PersonaFactory()
        OrganizationMembershipFactory(persona=member, organization=org)
        row = LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.AREA,
            area=self.building,
            tenant_type=HolderType.ORGANIZATION,
            tenant_organization=org,
        )
        self.assertEqual(list(tenancies_for(member, self.room)), [row])
        self.assertTrue(_holds_a_grant(member, self.room))

    def test_org_non_member_returns_empty(self) -> None:
        org = OrganizationFactory()
        non_member = PersonaFactory()
        LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.AREA,
            area=self.building,
            tenant_type=HolderType.ORGANIZATION,
            tenant_organization=org,
        )
        self.assertEqual(list(tenancies_for(non_member, self.room)), [])
        self.assertFalse(_holds_a_grant(non_member, self.room))

    def test_multiple_tenancies_partial_match(self) -> None:
        """Room has 1 building-org tenancy + 2 room-level persona tenancies.
        Query as the building-org member — only the org row applies.
        """
        org = OrganizationFactory()
        org_member = PersonaFactory()
        OrganizationMembershipFactory(persona=org_member, organization=org)
        room_tenant_a = PersonaFactory()
        room_tenant_b = PersonaFactory()

        org_row = LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.AREA,
            area=self.building,
            tenant_type=HolderType.ORGANIZATION,
            tenant_organization=org,
        )
        LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.ROOM,
            room_profile=self.profile,
            tenant_type=HolderType.PERSONA,
            tenant_persona=room_tenant_a,
        )
        LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.ROOM,
            room_profile=self.profile,
            tenant_type=HolderType.PERSONA,
            tenant_persona=room_tenant_b,
        )

        # Org member sees only their org row
        self.assertEqual(list(tenancies_for(org_member, self.room)), [org_row])
        # room_tenant_a sees only their own row
        result_a = list(tenancies_for(room_tenant_a, self.room))
        self.assertEqual(len(result_a), 1)
        self.assertEqual(result_a[0].tenant_persona, room_tenant_a)

    def test_alt_persona_of_tenant_not_recognized_as_tenant(self) -> None:
        """An alt_persona (secondary persona of the same character) does
        not automatically get tenant standing for the same reason as the
        ownership case: the secondary persona is secret IC and would not
        be recognized as the legitimate tenant until discovered.

        Substrate is per-persona. Discovery-aware tenant checks are a
        downstream concern.
        """
        from world.character_sheets.factories import CharacterSheetFactory
        from world.scenes.models import PersonaType

        sheet = CharacterSheetFactory()
        primary = sheet.primary_persona
        alt_persona = PersonaFactory(character_sheet=sheet, persona_type=PersonaType.ESTABLISHED)
        LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.ROOM,
            room_profile=self.profile,
            tenant_type=HolderType.PERSONA,
            tenant_persona=primary,
        )
        self.assertTrue(_holds_a_grant(primary, self.room))
        self.assertFalse(_holds_a_grant(alt_persona, self.room))


class TenanciesForQueryBudgetTests(TestCase):
    def test_a_second_read_asks_the_database_nothing(self) -> None:
        building = AreaFactory(level=AreaLevel.BUILDING)
        profile = RoomProfileFactory(area=building)
        persona = PersonaFactory()
        LocationTenancy.objects.create(
            kind=LocationRole.TENANT,
            parent_type=LocationParentType.ROOM,
            room_profile=profile,
            tenant_type=HolderType.PERSONA,
            tenant_persona=persona,
        )
        from evennia.objects.models import ObjectDB

        room = ObjectDB.objects.get(pk=profile.objectdb.pk)
        # First read: the persona's memberships (1), the room's grants (1) and the
        # building's grants (1). A second read finds all three in memory (#5557).
        with self.assertNumQueries(3):
            tenancies_for(persona, room)
        with self.assertNumQueries(0):
            tenancies_for(persona, room)
