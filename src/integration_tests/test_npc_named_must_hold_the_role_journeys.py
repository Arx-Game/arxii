"""An NPC named when an interaction starts has to be one who holds the role (#5034)."""

from __future__ import annotations

from django.test import tag

from evennia_extensions.factories import RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.assets.constants import AssetAcquisitionSource
from world.assets.factories import DistinctionAssetGrantFactory, NPCAssetFactory
from world.covenants.constants import CovenantType
from world.covenants.factories import CovenantFactory
from world.npc_services.factories import (
    FunctionaryFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
    NPCStandingFactory,
)
from world.npc_services.models import NPCStanding
from world.scenes.factories import PersonaFactory

GUARDED = "Open the vault"


class NamedNpcHoldsTheRole(JourneyCase):
    """Ysmay is well liked by Gerald the barkeep. The banker's vault opens to a friend."""

    def setUp(self) -> None:
        super().setUp()
        self.lantern = self.make_room("The Lantern")
        self.ysmay = self.make_player("Ysmay", room=self.lantern)
        self.face = self.ysmay.sheet_data.primary_persona
        self.gerald = PersonaFactory(name="Gerald")
        NPCStandingFactory(persona=self.face, npc_persona=self.gerald, affection=50)
        self.barkeep = NPCRoleFactory(name="Barkeep")
        self.banker = NPCRoleFactory(name="Banker")
        FunctionaryFactory(
            role=self.barkeep,
            room=RoomProfileFactory(objectdb=self.make_room("The Cellar")),
            persona=self.gerald,
        )
        NPCServiceOfferFactory(
            role=self.banker, label=GUARDED, rapport_requirement=50, eligibility_rule={}
        )

    @tag("regression")
    def test_another_npcs_regard_opens_nothing_on_telnet(self) -> None:
        """Regression for #5034. The banker's guarded offer opened on Gerald's regard."""
        told = self.telnet(self.ysmay, "hire Banker as Gerald")
        self.assertNotIn(GUARDED, told)
        self.assertNotIn("You begin speaking with", told)

    @tag("regression")
    def test_another_npcs_regard_opens_nothing_on_the_web(self) -> None:
        """Regression for #5034. The same through the endpoint, by the persona's number."""
        self.client.force_login(self.account_of(self.ysmay))
        response = self.client.post(
            "/api/npc-services/interactions/start/",
            {"role_id": self.banker.pk, "npc_persona_id": self.gerald.pk},
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 404, response.content)
        self.assertNotIn(GUARDED, response.content.decode())

    def test_the_npc_placed_in_the_role_is_greeted(self) -> None:
        told = self.telnet(self.ysmay, "hire Barkeep as Gerald")
        self.assertIn("You begin speaking with Gerald.", told)
        self.telnet(self.ysmay, "hire end")
        standing = NPCStanding.objects.get(persona=self.face, npc_persona=self.gerald)
        self.assertEqual(standing.affection, 50)

    def test_a_courts_master_answers_for_its_steward_role(self) -> None:
        master = PersonaFactory(name="Orsolya")
        CovenantFactory(
            covenant_type=CovenantType.COURT,
            leader=master.character_sheet,
            court_grant_role=self.banker,
        )
        own = master.character_sheet.primary_persona
        told = self.telnet(self.ysmay, f"hire Banker as {own.name}")
        self.assertIn(f"You begin speaking with {own.name}.", told)

    def test_an_asset_keeps_the_role_it_came_from(self) -> None:
        rook = PersonaFactory(name="Rook")
        NPCAssetFactory(
            promoter_persona=self.face,
            asset_persona=rook,
            source_functionary=None,
            acquisition_source=AssetAcquisitionSource.DISTINCTION_GRANT,
            source_distinction_grant=DistinctionAssetGrantFactory(npc_role=self.banker),
        )
        told = self.telnet(self.ysmay, "hire Banker as Rook")
        self.assertIn("You begin speaking with Rook.", told)
