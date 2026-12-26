"""Which GM may change a summons, and who writes NPC reaction lines (#5034)."""

from __future__ import annotations

from django.test import TestCase, tag
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory
from world.gm.factories import GMProfileFactory
from world.missions.factories import MissionNodeFactory
from world.npc_services.constants import OfferKind, ReactionMetric
from world.npc_services.factories import (
    MissionOfferDetailsFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
)
from world.npc_services.models import NPCReactionLine, OfferSummons
from world.npc_services.summons import create_summons
from world.scenes.factories import PersonaFactory

LINES_URL = "/api/npc-services/reaction-lines/"


def _client(account) -> APIClient:
    client = APIClient()
    client.force_authenticate(account)
    return client


class SummonsWriteScopeTests(TestCase):
    def setUp(self) -> None:
        self.owner = GMProfileFactory()
        self.other = GMProfileFactory()
        offer = NPCServiceOfferFactory(kind=OfferKind.MISSION)
        details = MissionOfferDetailsFactory(offer=offer)
        MissionNodeFactory(template=details.mission_template, is_entry=True)
        self.summons = create_summons(
            offer, PersonaFactory(), message="Come at once.", created_by=self.owner
        )
        self.url = f"/api/npc-services/summons/{self.summons.pk}/"

    def _message(self) -> str:
        return OfferSummons.objects.values_list("message", flat=True).get(pk=self.summons.pk)

    @tag("regression")
    def test_another_gm_cannot_edit_or_delete_a_summons(self) -> None:
        """Regression for #5034. Any GM could rewrite or remove another GM's summons."""
        client = _client(self.other.account)
        edited = client.patch(self.url, {"message": "Stay away."}, format="json")
        self.assertEqual(edited.status_code, 403, edited.content)
        self.assertEqual(self._message(), "Come at once.")
        deleted = client.delete(self.url)
        self.assertEqual(deleted.status_code, 403, deleted.content)
        self.assertTrue(OfferSummons.objects.filter(pk=self.summons.pk).exists())

    @tag("regression")
    def test_a_summons_keeps_its_creator(self) -> None:
        """Regression for #5034. ``created_by`` was writable, so a summons could be handed
        to a GM who never sent it."""
        client = _client(self.owner.account)
        response = client.patch(
            self.url, {"message": "Come tonight.", "created_by": self.other.pk}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["created_by"], self.owner.pk)
        self.assertEqual(self._message(), "Come tonight.")

    def test_every_gm_still_reads_it_and_staff_may_remove_it(self) -> None:
        self.assertEqual(_client(self.other.account).get(self.url).status_code, 200)
        staff = AccountFactory(username="summons_staff", is_staff=True)
        self.assertEqual(_client(staff).delete(self.url).status_code, 204)


class ReactionLineWriteScopeTests(TestCase):
    def setUp(self) -> None:
        self.role = NPCRoleFactory()
        self.line = NPCReactionLine.objects.create(
            role=self.role, metric=ReactionMetric.ALLURE, band_floor=0, template="<name> nods."
        )
        self.url = f"{LINES_URL}{self.line.pk}/"

    @tag("regression")
    def test_a_gm_cannot_write_reaction_lines(self) -> None:
        """Regression for #5034. The lines are every NPC's voice, authored by staff."""
        client = _client(GMProfileFactory().account)
        edited = client.patch(self.url, {"template": "Mine."}, format="json")
        self.assertEqual(edited.status_code, 403, edited.content)
        self.assertEqual(client.delete(self.url).status_code, 403)
        body = {
            "role": self.role.pk,
            "metric": ReactionMetric.ALLURE,
            "band_floor": 5,
            "template": "Hm.",
        }
        self.assertEqual(client.post(LINES_URL, body, format="json").status_code, 403)
        self.assertEqual(NPCReactionLine.objects.get().template, "<name> nods.")

    def test_staff_write_them(self) -> None:
        staff = AccountFactory(username="lines_staff", is_staff=True)
        edited = _client(staff).patch(self.url, {"template": "Hail."}, format="json")
        self.assertEqual(edited.status_code, 200, edited.content)
