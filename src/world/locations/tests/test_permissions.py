from django.test import TestCase

from evennia_extensions.factories import RoomProfileFactory
from world.areas.constants import AreaLevel
from world.areas.factories import AreaFactory
from world.locations.constants import HolderType, LocationParentType, LocationRole
from world.locations.models import LocationOwnership, LocationTenancy
from world.locations.services import (
    is_owner,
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


class OwnershipForTests(TestCase):
    def setUp(self) -> None:
        self.city = AreaFactory(level=AreaLevel.BARONY)
        self.ward = AreaFactory(level=AreaLevel.WARD, parent=self.city)
        self.profile = RoomProfileFactory(area=self.ward)
        self.room = self.profile.objectdb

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


class TenanciesForTests(TestCase):
    def setUp(self) -> None:
        self.building = AreaFactory(level=AreaLevel.BUILDING)
        self.profile = RoomProfileFactory(area=self.building)
        self.room = self.profile.objectdb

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
