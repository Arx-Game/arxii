"""Covert-org layer integration with the task board (#2820 phase 2)."""

from django.test import TestCase
from evennia.utils.test_resources import EvenniaTestCase
from rest_framework.test import APIClient

from world.assets.factories import NPCAssetFactory
from world.assets.services import OrgTransferError, transfer_asset_to_org
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.roster.services.selection import set_selected_entry
from world.societies.constants import SPYMASTER_OFFICE
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.models import OrganizationRank
from world.societies.office_services import appoint_office
from world.tasking.factories import OrgTaskFactory


class TransferAssetToOrgTests(TestCase):
    def test_transfer_flips_holder(self):
        org = OrganizationFactory()
        asset = NPCAssetFactory()
        transfer_asset_to_org(asset, org)
        asset.refresh_from_db()
        self.assertIsNone(asset.promoter_persona)
        self.assertEqual(asset.promoter_org, org)

    def test_transfer_rejects_duplicate_holding(self):
        org = OrganizationFactory()
        asset = NPCAssetFactory()
        transfer_asset_to_org(asset, org)
        sibling_row = NPCAssetFactory(asset_persona=asset.asset_persona)
        with self.assertRaises(OrgTransferError):
            transfer_asset_to_org(sibling_row, org)


class OversightBoardTests(EvenniaTestCase):
    """Parent leadership + spymaster office read child covert boards."""

    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.entry = RosterEntryFactory(character_sheet=self.sheet)
        self.tenure = RosterTenureFactory(roster_entry=self.entry, player_number=1)
        self.account = self.tenure.player_data.account
        set_selected_entry(self.tenure.player_data, self.entry)
        self.persona = self.sheet.primary_persona
        self.parent = OrganizationFactory()
        self.child = OrganizationFactory(is_covert=True, parent_org=self.parent)
        self.child_task = OrgTaskFactory(org=self.child)
        self.client = APIClient()
        self.client.force_authenticate(user=self.account)

    def _join_parent(self, *, leader: bool):
        rank = (
            OrganizationRank.objects.filter(organization=self.parent, can_manage_ranks=leader)
            .order_by("tier")
            .first()
        )
        OrganizationMembershipFactory(organization=self.parent, persona=self.persona, rank=rank)

    def test_parent_leader_reads_child_board(self):
        self._join_parent(leader=True)
        response = self.client.get("/api/tasking/tasks/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r["id"] for r in response.data["results"]], [self.child_task.pk])

    def test_spymaster_office_holder_reads_child_board(self):
        self._join_parent(leader=False)
        appoint_office(organization=self.parent, slug=SPYMASTER_OFFICE, holder=self.persona)
        response = self.client.get("/api/tasking/tasks/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r["id"] for r in response.data["results"]], [self.child_task.pk])

    def test_plain_parent_member_sees_nothing(self):
        self._join_parent(leader=False)
        response = self.client.get("/api/tasking/tasks/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"], [])

    def test_roster_endpoint_scopes_to_oversight(self):
        org_asset = NPCAssetFactory(promoter_persona=None, promoter_org=self.child)
        NPCAssetFactory(promoter_persona=None, promoter_org=OrganizationFactory())
        self._join_parent(leader=True)
        response = self.client.get("/api/tasking/roster/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([r["id"] for r in response.data["results"]], [org_asset.pk])


class CovertSearchExclusionTests(EvenniaTestCase):
    def setUp(self) -> None:
        self.sheet = CharacterSheetFactory()
        self.entry = RosterEntryFactory(character_sheet=self.sheet)
        self.tenure = RosterTenureFactory(roster_entry=self.entry, player_number=1)
        self.client = APIClient()
        self.client.force_authenticate(user=self.tenure.player_data.account)

    def test_public_org_search_excludes_covert(self):
        overt = OrganizationFactory(name="Gilded Compass Traders")
        OrganizationFactory(name="The Unseen Compass", is_covert=True)
        response = self.client.get("/api/events/organizations/?name=Compass")
        self.assertEqual(response.status_code, 200)
        names = [r["name"] for r in response.data["results"]]
        self.assertEqual(names, [overt.name])
