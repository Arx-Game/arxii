"""Pages that act for the character of the tab, not another one the player has (#5593).

One account plays Kestrel and Marlow, and Kestrel is its saved selection. Each browser tab
sends its own character in the ``X-Character-ID`` header. Both tabs share one sign-in, so
the tests send both through one client.

Expected values come from ADR-0302 and ADR-5593 (a request acts as the character its tab
names), and from #4418: a lent NPC is played by its borrower, and not by its owner while it
is lent.
"""

from __future__ import annotations

from django.test import tag
from django.urls import reverse
from evennia.accounts.models import AccountDB
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache
from rest_framework import status
from rest_framework.response import Response
from rest_framework.test import APIClient

from actions.factories import ConsequencePoolFactory
from evennia_extensions.factories import AccountFactory, CharacterFactory
from integration_tests.harness import ComesAndGoes
from web.api.mixins import ACTING_CHARACTER_HEADER
from world.action_points.models import ActionPointPool
from world.areas.factories import AreaFactory
from world.buildings.factories import BuildingKindFactory
from world.buildings.seeds import ensure_building_permit_template
from world.channels.constants import ChannelKind
from world.channels.factories import ChannelFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.character_sheets.models import CharacterSheet
from world.currency.services import get_or_create_purse
from world.items.factories import ItemInstanceFactory, ItemTemplateFactory, OutfitFactory
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.npc_services.constants import OfferKind
from world.npc_services.factories import (
    FunctionaryFactory,
    MissionOfferDetailsFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
    PermitOfferDetailsFactory,
)
from world.npc_services.models import NPCStanding
from world.npc_services.services import adjust_npc_affection
from world.roster.constants import NPCLoanStatus
from world.roster.factories import NPCLoanFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import InteractionFactory
from world.scenes.models import InteractionFavorite
from world.societies.factories import (
    OrganizationFactory,
    OrganizationMembershipFactory,
    OrganizationMembershipOfferFactory,
    OrganizationRankFactory,
)
from world.societies.houses.constants import (
    CrisisOrigin,
    CrisisResolutionKind,
    DomainCrisisSeverity,
)
from world.societies.houses.crisis_services import open_crisis
from world.societies.houses.models import DomainCrisisType, DomainCrisisTypeOption
from world.societies.houses.services import create_domain
from world.societies.models import OrganizationMembershipOffer

START = "/api/npc-services/interactions/start/"
RESOLVE = "/api/npc-services/interactions/resolve/"
END = "/api/npc-services/interactions/end/"


class TwoTabs(ComesAndGoes):
    """Kestrel and Marlow, one account, in two different rooms."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        hall = cls.make_room("The Lantern")
        quay = cls.make_room("The Quay")
        kestrel = cls.make_player("Kestrel", room=hall)
        account = cls.account_of(kestrel)
        marlow = CharacterFactory(db_key="Marlow", location=quay)
        marlow_sheet = CharacterSheetFactory(character=marlow)
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=marlow_sheet),
            player_data=account.player_data,
            player_number=2,
            end_date=None,
        )
        oren = cls.make_player("Oren", room=hall)
        tamsin = cls.make_player("Tamsin", room=quay)
        cls.pks = {
            "account": account.pk,
            "hall": hall.pk,
            "quay": quay.pk,
            "kestrel": kestrel.pk,
            "marlow": marlow.pk,
            "oren": oren.pk,
            "tamsin": tamsin.pk,
        }
        flush_cache()

    def setUp(self) -> None:
        super().setUp()
        self.browser = self.api(self.account())

    def account(self) -> AccountDB:
        return AccountDB.objects.get(pk=self.pks["account"])

    def who(self, name: str) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.pks[name])

    def sheet(self, name: str) -> CharacterSheet:
        return CharacterSheet.objects.get(pk=self.pks[name])

    def tab(self, name: str) -> dict[str, str]:
        return {ACTING_CHARACTER_HEADER: str(self.pks[name])}

    def get(self, name: str, url: str, client: APIClient | None = None) -> Response:
        return (client or self.browser).get(url, headers=self.tab(name))

    def post(self, name: str, url: str, body: dict | None = None) -> Response:
        return self.browser.post(url, body or {}, format="json", headers=self.tab(name))


class TalkingToAnNpcFromTwoTabs(TwoTabs):
    def setUp(self) -> None:
        super().setUp()
        ensure_building_permit_template()
        self.role = NPCRoleFactory(name="Harbor Clerk", default_rapport_starting_value=0)
        for room in ("hall", "quay"):
            FunctionaryFactory(role=self.role, room=self.who(room).room_profile)
        self.chat = NPCServiceOfferFactory(
            role=self.role,
            label="Pass the time",
            is_final=False,
            rapport_delta_success=3,
            ap_cost=2,
        )
        PermitOfferDetailsFactory(offer=self.chat, building_kind=BuildingKindFactory())

    def start(self, name: str) -> Response:
        return self.post(name, START, {"role_id": self.role.pk})

    def chat_as(self, name: str) -> Response:
        return self.post(name, RESOLVE, {"offer_id": self.chat.pk})

    def points(self, name: str) -> int:
        return ActionPointPool.get_or_create_for_character(self.who(name)).current

    @tag("regression")
    def test_each_character_has_a_conversation_of_its_own(self) -> None:
        """Regression for #5593. A second tab on another character was refused."""
        before = self.points("kestrel"), self.points("marlow")
        self.assertEqual(self.start("kestrel").status_code, status.HTTP_201_CREATED)
        opened = self.start("marlow")
        self.assertEqual(opened.status_code, status.HTTP_201_CREATED, opened.data)

        self.assertEqual(self.chat_as("kestrel").data["current_rapport"], 3)
        self.assertEqual(self.chat_as("kestrel").data["current_rapport"], 6)
        self.assertEqual(self.chat_as("marlow").data["current_rapport"], 3)

        self.assertEqual(self.points("kestrel"), before[0] - 4)
        self.assertEqual(self.points("marlow"), before[1] - 2)

    @tag("regression")
    def test_a_tab_does_not_answer_another_characters_conversation(self) -> None:
        """Regression for #5593. Marlow's tab answered and paid in Kestrel's conversation."""
        before = self.points("kestrel")
        self.start("kestrel")

        answered = self.chat_as("marlow")
        ended = self.post("marlow", END)

        self.assertEqual(answered.status_code, status.HTTP_404_NOT_FOUND, answered.data)
        self.assertEqual(ended.status_code, status.HTTP_404_NOT_FOUND, ended.data)
        self.assertEqual(self.points("kestrel"), before)

    @tag("regression")
    def test_a_conversation_left_by_a_reload_gives_way_and_keeps_its_regard(self) -> None:
        """Regression for #5593. After a reload every NPC said one was already in flight.

        The regard paid for in the conversation that was left is kept.
        """
        self.start("kestrel")
        self.chat_as("kestrel")

        again = self.start("kestrel")

        self.assertEqual(again.status_code, status.HTTP_201_CREATED, again.data)
        self.assertEqual(again.data["current_rapport"], 3)
        standing = NPCStanding.objects.get(persona=self.sheet("kestrel").primary_persona)
        self.assertEqual(standing.affection, 3)

    @tag("regression")
    def test_a_typed_conversation_keeps_its_regard_at_each_choice(self) -> None:
        """Regression for #5593. A typed choice's regard was written down only by ``hire end``,
        so a restart of the server lost it."""
        kestrel = self.who("kestrel")
        self.telnet(kestrel, "hire Harbor Clerk")
        self.telnet(kestrel, f"hire offer {self.chat.pk}")

        standing = NPCStanding.objects.get(persona=self.sheet("kestrel").primary_persona)
        self.assertEqual(standing.affection, 3)
        self.telnet(kestrel, "hire end")
        standing.refresh_from_db()
        self.assertEqual(standing.affection, 3, "ending adds nothing twice")

    @tag("regression")
    def test_regard_lost_after_a_conversation_was_left_stays_lost(self) -> None:
        """Regression for #5593. Replacing the conversation wrote back its own total, and what
        the clerk had come to feel since was undone."""
        for _ in range(2):
            self.start("kestrel")
            self.chat_as("kestrel")
        standing = NPCStanding.objects.get(persona=self.sheet("kestrel").primary_persona)
        adjust_npc_affection(standing.persona, standing.npc_persona, delta=-5)

        again = self.start("kestrel")

        self.assertEqual(again.data["current_rapport"], 1)

    @tag("regression")
    def test_two_requests_that_overlap_add_the_regard_once(self) -> None:
        """Regression for #5593. Each of two ``start`` requests sent together added the
        rapport of the conversation they replaced.

        The second request is stood in for by giving the browser back the sign-in state it
        held before the first one.
        """
        self.start("kestrel")
        self.chat_as("kestrel")
        held = dict(self.browser.session.items())

        self.start("kestrel")
        session = self.browser.session
        session.update(held)
        session.save()
        self.start("kestrel")

        standing = NPCStanding.objects.get(persona=self.sheet("kestrel").primary_persona)
        self.assertEqual(standing.affection, 3)

    def regard(self) -> int:
        persona = self.sheet("kestrel").primary_persona
        return NPCStanding.objects.get(persona=persona).affection

    def lose_regard(self) -> None:
        standing = NPCStanding.objects.get(persona=self.sheet("kestrel").primary_persona)
        adjust_npc_affection(standing.persona, standing.npc_persona, delta=-5)

    @tag("regression")
    def test_regard_lost_while_a_conversation_is_open_stays_lost(self) -> None:
        """Regression for #5593. Ending a conversation wrote its own total over what the clerk
        had come to feel while it was open."""
        self.start("kestrel")
        self.chat_as("kestrel")
        self.lose_regard()

        ended = self.post("kestrel", END)

        self.assertEqual(ended.status_code, status.HTTP_200_OK, ended.data)
        self.assertEqual(self.regard(), -2)

    @tag("regression")
    def test_a_final_choice_moves_the_regard_once(self) -> None:
        """Regression for #5593. A final choice wrote the conversation's total over what the
        clerk had come to feel while it was open."""
        permit = NPCServiceOfferFactory(role=self.role, label="Take the permit", is_final=True)
        PermitOfferDetailsFactory(offer=permit, building_kind=BuildingKindFactory())
        self.start("kestrel")
        self.chat_as("kestrel")
        self.lose_regard()

        taken = self.post("kestrel", RESOLVE, {"offer_id": permit.pk})

        self.assertEqual(taken.status_code, status.HTTP_200_OK, taken.data)
        self.assertTrue(taken.data["closed"], taken.data)
        self.assertEqual(self.regard(), -2)

    @tag("regression")
    def test_a_refused_choice_moves_nothing(self) -> None:
        """Regression for #5593. A choice the clerk did not grant kept its rapport in the
        standing the server holds, and the next conversation wrote it down."""
        errand = NPCServiceOfferFactory(
            role=self.role,
            kind=OfferKind.MISSION,
            label="Cross the marsh",
            is_final=False,
            rapport_delta_success=3,
        )
        details = MissionOfferDetailsFactory(
            offer=errand,
            mission_template=MissionTemplateFactory(name="Cross the marsh", risk_tier=3),
        )
        MissionNodeFactory(template=details.mission_template, is_entry=True)
        self.start("kestrel")
        self.chat_as("kestrel")

        # The clerk asks first whether she takes the risk, so nothing is granted yet.
        asked = self.post("kestrel", RESOLVE, {"offer_id": errand.pk})

        self.assertEqual(asked.status_code, status.HTTP_200_OK, asked.data)
        self.assertIn("This job is dangerous", asked.data["risk_warning"])
        self.assertEqual(self.regard(), 3)
        self.assertEqual(self.start("kestrel").data["current_rapport"], 3)
        self.post("kestrel", END)
        self.assertEqual(self.regard(), 3)


class PagesOfTwoTabs(TwoTabs):
    @tag("regression")
    def test_the_invite_picker_lists_the_room_of_the_tabs_character(self) -> None:
        """Regression for #5593. It listed the room of the first character in play."""
        kestrel = self.who("kestrel")
        window = self.arrive(kestrel)
        window.puppet = kestrel

        listed = self.get("marlow", reverse("api-room-characters"))

        self.assertEqual(listed.status_code, status.HTTP_200_OK)
        self.assertEqual([row["name"] for row in listed.data], ["Marlow", "Tamsin"])

    @tag("regression")
    def test_a_favorite_belongs_to_the_character_of_the_tab(self) -> None:
        """Regression for #5593. It was saved to the account's first character."""
        pose = InteractionFactory(persona=self.sheet("oren").primary_persona)

        kept = self.post("marlow", reverse("interactionfavorite-list"), {"interaction": pose.pk})

        self.assertEqual(kept.status_code, status.HTTP_201_CREATED, kept.data)
        self.assertEqual(
            InteractionFavorite.objects.get().roster_entry.character_sheet_id, self.pks["marlow"]
        )
        url = reverse("interaction-detail", args=[pose.pk])
        self.assertTrue(self.get("marlow", url).data["is_favorited"])
        self.assertFalse(self.get("kestrel", url).data["is_favorited"])

    @tag("regression")
    def test_an_application_is_answered_only_by_an_officers_own_tab(self) -> None:
        """Regression for #5593. Kestrel's rank answered from Marlow's tab."""
        org = OrganizationFactory()
        OrganizationMembershipFactory(
            organization=org,
            persona=self.sheet("kestrel").primary_persona,
            rank=org.ranks.get(tier=1),
        )
        offer = OrganizationMembershipOfferFactory(
            organization=org,
            kind=OrganizationMembershipOffer.Kind.APPLICATION,
            from_persona=self.sheet("oren").primary_persona,
            to_persona=None,
        )
        url = reverse("societies:organization-membership-offer-respond", args=[offer.pk])

        refused = self.post("marlow", url, {"response": "accept"})
        self.assertEqual(refused.status_code, status.HTTP_403_FORBIDDEN, refused.data)
        offer.refresh_from_db()
        self.assertEqual(offer.status, OrganizationMembershipOffer.Status.PENDING)

        accepted = self.post("kestrel", url, {"response": "accept"})
        self.assertEqual(accepted.status_code, status.HTTP_200_OK, accepted.data)

    @tag("regression")
    def test_a_crisis_is_judged_only_by_a_leaders_own_tab(self) -> None:
        """Regression for #5593. Kestrel's authority judged from Marlow's tab."""
        org = OrganizationFactory()
        rank = org.ranks.filter(tier=1).first() or OrganizationRankFactory(organization=org, tier=1)
        rank.can_manage_ranks = True
        rank.save(update_fields=["can_manage_ranks"])
        OrganizationMembershipFactory(
            organization=org, persona=self.sheet("kestrel").primary_persona, rank=rank
        )
        domain = create_domain(area=AreaFactory(), name="Saltmarsh", owner_org=org)
        kind = DomainCrisisType.objects.create(
            name="Protests", default_severity=DomainCrisisSeverity.TROUBLE
        )
        option = DomainCrisisTypeOption.objects.create(
            crisis_type=kind, kind=CrisisResolutionKind.WAIT
        )
        crisis = open_crisis(domain, origin=CrisisOrigin.UNREST)
        url = reverse("societies:organization-crisis-option", args=[org.pk])
        body = {"crisis": crisis.pk, "option": option.pk}

        refused = self.post("marlow", url, body)
        self.assertEqual(refused.status_code, status.HTTP_400_BAD_REQUEST, refused.data)
        crisis.refresh_from_db()
        self.assertIsNone(crisis.chosen_option)

        judged = self.post("kestrel", url, body)
        self.assertEqual(judged.status_code, status.HTTP_200_OK, judged.data)

    @tag("regression")
    def test_a_channel_joined_from_a_tab_is_spoken_in_as_its_character(self) -> None:
        """Regression for #5593. The name offered was the saved selection's."""
        channel = ChannelFactory()

        joined = self.post(
            "marlow", reverse("channels:channel-subscription-list"), {"channel": channel.pk}
        )

        self.assertEqual(joined.status_code, status.HTTP_201_CREATED, joined.data)
        self.assertTrue(
            joined.data["display_label"].endswith("player of Marlow"), joined.data["display_label"]
        )

    @tag("regression")
    def test_a_channel_the_tabs_character_may_not_speak_in_offers_nobody(self) -> None:
        """Regression for #5593. Kestrel belongs to the organization, and Marlow does not."""
        org = OrganizationFactory()
        OrganizationMembershipFactory(
            organization=org, persona=self.sheet("kestrel").primary_persona
        )
        channel = ChannelFactory(kind=ChannelKind.ORG, organization=org)

        joined = self.post(
            "marlow", reverse("channels:channel-subscription-list"), {"channel": channel.pk}
        )

        self.assertEqual(joined.status_code, status.HTTP_201_CREATED, joined.data)
        self.assertIsNone(joined.data["display_tenure"], joined.data)


class ALentNpcsThings(TwoTabs):
    """Marlow is lent. The borrower sees and uses its things, and the owner does not."""

    def setUp(self) -> None:
        super().setUp()
        self.borrower = AccountFactory()
        NPCLoanFactory(
            roster_entry=self.sheet("marlow").roster_entry,
            borrower=self.borrower,
            offered_by=self.account(),
            status=NPCLoanStatus.ACTIVE,
        )
        self.coat = ItemInstanceFactory(holder_character_sheet=self.sheet("marlow"))
        self.coat.game_object = CharacterFactory(db_key="coat", nohome=True)
        self.coat.game_object.location = self.who("marlow")
        self.coat.save()
        get_or_create_purse(self.sheet("marlow"))
        OutfitFactory(character_sheet=self.sheet("marlow"), wardrobe=self.coat, name="Road gear")

    def urls(self) -> list[str]:
        marlow = self.pks["marlow"]
        return [
            f"/api/items/inventory/?character={marlow}",
            f"/api/items/inventory/{self.coat.pk}/",
            f"/api/items/equipped-items/?character={marlow}",
            f"/api/items/outfits/?character_sheet={marlow}",
            f"/api/currency/purse/{marlow}/",
        ]

    @tag("regression")
    def test_the_borrower_sees_them(self) -> None:
        """Regression for #4418. The borrower was told there was nothing there."""
        borrower = self.api(self.borrower)
        for url in self.urls():
            with self.subTest(url=url):
                self.assertEqual(self.get("marlow", url, borrower).status_code, status.HTTP_200_OK)

    @tag("regression")
    def test_the_owner_does_not_see_them_while_it_is_lent(self) -> None:
        """Regression for #4418. The owner still read and used them."""
        owner = self.api(self.account())
        for url in self.urls():
            with self.subTest(url=url):
                response = owner.get(url)
                self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @tag("regression")
    def test_only_the_borrower_uses_them(self) -> None:
        """Regression for #4418. The owner used what the borrower was told is not there."""
        self.coat.template = ItemTemplateFactory(
            name="Flask", is_consumable=True, max_charges=2, on_use_pool=ConsequencePoolFactory()
        )
        self.coat.charges = 2
        self.coat.save()
        url = f"/api/items/inventory/{self.coat.pk}/use/"

        refused = self.api(self.account()).post(url, {}, format="json")
        self.assertEqual(refused.status_code, status.HTTP_404_NOT_FOUND)
        used = self.api(self.borrower).post(url, {}, format="json")
        self.assertEqual(used.status_code, status.HTTP_200_OK, used.data)
        self.assertEqual(used.data["charges_remaining"], 1)
