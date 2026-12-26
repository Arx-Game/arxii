"""Journeys for goods and guilds, found by playing before the first players: the work a guild
has for its members, two officers of one rank, what a piece of crafting costs and the work a
crafter can offer. Each types what a player types or sends what the web client sends, and
asserts what the player was told."""

from __future__ import annotations

from django.test import tag

from integration_tests.harness import JourneyCase
from world.items.crafting.models import CraftingRecipe
from world.items.factories import (
    CraftingMaterialRequirementFactory,
    ItemInstanceFactory,
    ItemTemplateFactory,
    install_full_lab_station,
    wire_enchanting_crafting,
)
from world.items.market.models import CraftingServiceOffer
from world.items.services.materialize import create_item_for_character
from world.magic.factories import FacetFactory
from world.npc_services.constants import OfferKind
from world.npc_services.factories import NPCRoleFactory, NPCServiceOfferFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory


class MembersOfTheLanternGuild(JourneyCase):
    """Ysmay and Hobb are both of the guild's first rank."""

    def setUp(self) -> None:
        super().setUp()
        hall = self.make_room("The Guild Hall")
        self.ysmay = self.make_player("Ysmay", room=hall)
        self.hobb = self.make_player("Hobb", room=hall)
        self.guild = OrganizationFactory(name="The Lantern Guild")
        for member in (self.ysmay, self.hobb):
            OrganizationMembershipFactory(
                organization=self.guild, persona=member.sheet_data.primary_persona, rank=1
            )

    @tag("regression")
    def test_a_member_reads_the_work_that_waits(self) -> None:
        """Regression for the journal and ``mission opportunities``, which failed for every
        member of an organization."""
        factor = NPCRoleFactory(name="Guild Factor", faction_affiliation=self.guild)
        NPCServiceOfferFactory(role=factor, kind=OfferKind.MISSION, label="Escort the barge")

        told = self.telnet(self.ysmay, "mission opportunities")
        self.assertIn("Escort the barge", told)
        self.assertIn("Seek out Guild Factor (The Lantern Guild)", told)

        page = self.api_as(self.ysmay).get("/api/missions/journal/opportunities/")
        self.assertEqual(page.status_code, 200)
        self.assertIn("Escort the barge", page.content.decode())

    @tag("regression")
    def test_an_officer_is_told_why_an_equal_cannot_be_moved(self) -> None:
        """Regression for an unhandled error on a member of one's own rank."""
        for verb in ("promote", "demote", "expel"):
            told = self.telnet(self.ysmay, f"org {verb} Hobb in The Lantern Guild")
            self.assertIn("You do not outrank that member.", told, verb)


class AtTheCraftersBench(JourneyCase):
    """Ysmay keeps a workshop and has a plain sword to work on."""

    def setUp(self) -> None:
        super().setUp()
        workshop = self.make_room("The Workshop")
        install_full_lab_station(workshop.room_profile)
        wire_enchanting_crafting()
        self.ysmay = self.make_player("Ysmay", room=workshop)
        self.sword = create_item_for_character(
            ItemTemplateFactory(name="plain sword", facet_capacity=1), self.ysmay.sheet_data
        )
        FacetFactory(name="Glow")

    def quote(self) -> str:
        return self.telnet(self.ysmay, f"craft quote facet=Glow item=#{self.sword.pk}")

    @tag("regression")
    def test_a_quote_reads_as_a_price(self) -> None:
        """Regression for ``craft quote`` printing the program's own record of the cost."""
        self.assertIn("Cost: nothing. Affordable: True.", self.quote())

        recipe = CraftingRecipe.objects.get(kind="facet_attach")
        recipe.action_point_cost = 3
        recipe.anima_cost = 2
        recipe.save()
        thread = ItemTemplateFactory(name="Silver Thread")
        CraftingMaterialRequirementFactory(recipe=recipe, item_template=thread, quantity=2)
        ItemInstanceFactory(template=thread, holder_character_sheet=self.ysmay.sheet_data)

        told = self.quote()
        self.assertIn("Cost: 3 action points (you have ", told)
        self.assertIn(", 2 anima (you have ", told)
        self.assertIn(", 2 Silver Thread (you have 1). Affordable: False.", told)

    @tag("regression")
    def test_only_work_that_can_be_ordered_is_offered(self) -> None:
        """Regression for a shop sign that promised work no buyer could order."""
        for kind in ("item_create", "gem_cut"):
            told = self.telnet(self.ysmay, f"market offer {kind}=40")
            self.assertIn("'service' must be one of: facet_attach, style_attach.", told, kind)
        self.assertFalse(CraftingServiceOffer.objects.exists())

        told = self.telnet(self.ysmay, "market offer facet_attach=40")
        self.assertIn("Your facet_attach service here is open at 40 coppers.", told)
        self.assertEqual(CraftingServiceOffer.objects.get().recipe_kind, "facet_attach")
