"""Journeys for what a guild, its almanach page and a room tell a player (#5692).

Mara leads the Lantern Guild. Hobb and Isolde are in it. Mara expels Hobb and Isolde walks
out, and the places that ask about membership then answer both as strangers. A story NPC whom
no list shows Mara is no answer to her consent lists or her friends list either.
"""

from __future__ import annotations

from django.test import tag
from django.utils import timezone
from evennia.objects.models import ObjectDB
from rest_framework.response import Response

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.consent.factories import SocialConsentCategoryFactory
from world.mechanics.factories import ChallengeInstanceFactory
from world.npc_services.factories import (
    NPCRoleFactory,
    NPCServiceOfferFactory,
    PermitOfferDetailsFactory,
)
from world.roster.factories import (
    FamilyFactory,
    KinspersonFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import RosterType
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.societies.models import OrganizationMembership

GUILD = "The Lantern Guild"
LEAF_BY_OFFER = {
    "for the guild": "is_member_of_org",
    "for the society": "is_member_of_society",
    "for the guild's officers": "min_org_rank",
}


@tag("regression")
class AFormerMemberReadsAsAStranger(JourneyCase):
    """What Hobb and Isolde are shown while they belong, and after they do not."""

    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Guildhall")
        self.mara = self.make_player("Mara", room=self.room)
        self.hobb = self.make_player("Hobb", room=self.room)
        self.isolde = self.make_player("Isolde", room=self.room)
        warden = AccountFactory.create(username="warden", is_staff=True)
        self.staff = self.api(warden)
        self.family = FamilyFactory(name="Lantern")
        self.guild = OrganizationFactory(name=GUILD, family=self.family)
        for character, rank in ((self.mara, 1), (self.hobb, 2), (self.isolde, 2)):
            OrganizationMembershipFactory(
                organization=self.guild,
                persona=character.sheet_data.primary_persona,
                rank=rank,
            )

    def as_player(self, character: ObjectDB):
        """The REST client of ``character``'s player, in a tab that plays them."""
        client = self.api(self.account_of(character))
        client.credentials(HTTP_X_CHARACTER_ID=str(character.pk))
        return client

    def part_ways(self) -> None:
        """Mara expels Hobb and Isolde leaves, each by the line a player types."""
        self.telnet(self.mara, f"org expel Hobb in {GUILD}")
        self.telnet(self.isolde, f"org leave {GUILD}")
        ended = {
            row.persona.character_sheet.character.key: (bool(row.left_at), bool(row.exiled_at))
            for row in OrganizationMembership.objects.filter(organization=self.guild)
        }
        self.assertEqual(ended["Mara"], (False, False))
        self.assertTrue(any(ended["Hobb"]), ended)
        self.assertTrue(any(ended["Isolde"]), ended)

    # -- authored membership conditions ---------------------------------------------

    def test_a_clerk_offers_guild_business_to_current_members_only(self) -> None:
        """Regression for #5692. Each offer carries one of the authored conditions."""
        clerk = NPCRoleFactory(name="lantern-clerk")
        params = {
            "is_member_of_org": {"org": GUILD},
            "is_member_of_society": {"society": self.guild.society.name},
            "min_org_rank": {"org": GUILD, "rank": 2},
        }
        for label, leaf in LEAF_BY_OFFER.items():
            offer = NPCServiceOfferFactory(
                role=clerk, label=label, eligibility_rule={"leaf": leaf, "params": params[leaf]}
            )
            PermitOfferDetailsFactory(offer=offer)

        def offered(character: ObjectDB) -> set[str]:
            client = self.as_player(character)
            met = client.post(
                "/api/npc-services/interactions/start/", {"role_id": clerk.pk}, format="json"
            )
            self.assertEqual(met.status_code, 201, met.content)
            return {row["label"] for row in met.json()["available_offers"]}

        everyone = (self.mara, self.hobb, self.isolde)
        before = {character.key: offered(character) for character in everyone}
        self.assertEqual(before, {name: set(LEAF_BY_OFFER) for name in ("Mara", "Hobb", "Isolde")})

        self.part_ways()

        after = {character.key: offered(character) for character in everyone}
        self.assertEqual(after, {"Mara": set(LEAF_BY_OFFER), "Hobb": set(), "Isolde": set()})

    # -- the almanach -----------------------------------------------------------------

    def test_a_persons_almanach_page_gives_only_a_rank_they_hold(self) -> None:
        """Regression for #5692. Staff read the page, and its house block names the rank."""
        pages = {
            character.key: KinspersonFactory(
                name=character.key, family=self.family, sheet=character.sheet_data
            ).pk
            for character in (self.mara, self.hobb, self.isolde)
        }

        def house_block(name: str) -> dict:
            page = self.staff.get(f"/api/almanach/people/{pages[name]}/document/")
            self.assertEqual(page.status_code, 200, page.content)
            return page.json()["house"]

        before = {name: house_block(name) for name in pages}
        self.assertEqual(
            {name: row["rank"] for name, row in before.items()}, {"Mara": 1, "Hobb": 2, "Isolde": 2}
        )
        self.assertTrue(all(row["role"] for row in before.values()), before)

        self.part_ways()

        self.assertEqual(house_block("Mara"), before["Mara"])
        for name in ("Hobb", "Isolde"):
            with self.subTest(name=name):
                self.assertEqual(house_block(name), {**before[name], "role": "", "rank": None})

        # Staff can record an exile in the admin and leave the date of leaving blank.
        OrganizationMembership.objects.get(
            organization=self.guild, persona=self.mara.sheet_data.primary_persona
        ).delete()
        OrganizationMembershipFactory(
            organization=self.guild,
            persona=self.mara.sheet_data.primary_persona,
            rank=1,
            exiled_at=timezone.now(),
        )
        self.assertEqual(house_block("Mara"), {**before["Mara"], "role": "", "rank": None})

    # -- a challenge set on a person ----------------------------------------------------

    def test_a_revealed_challenge_set_on_a_person_is_not_listed(self) -> None:
        """Regression for #5692. Staff see both rows revealed. Mara is shown the plain one."""
        on_hobb = ChallengeInstanceFactory(location=self.room, target_object=self.hobb)
        plain = ChallengeInstanceFactory(location=self.room)
        url = "/api/mechanics/challenge-instances/"

        def rows(answer: Response) -> dict[int, bool]:
            self.assertEqual(answer.status_code, 200, answer.content)
            return {row["id"]: row["is_revealed"] for row in answer.json()["results"]}

        self.assertEqual(rows(self.staff.get(url)), {on_hobb.pk: True, plain.pk: True})
        mara = self.as_player(self.mara)
        self.assertEqual(rows(mara.get(url)), {plain.pk: True})
        self.assertEqual(mara.get(f"{url}{on_hobb.pk}/").status_code, 404)

    # -- lists a player names a character in ---------------------------------------------

    def test_a_story_npc_cannot_be_named_in_a_players_lists(self) -> None:
        """Regression for #5692. A character no list shows Mara reads as one who does not exist."""
        shelf = RosterFactory(roster_type=RosterType.NPC, name="NPCs")
        npc = RosterTenureFactory(roster_entry=RosterEntryFactory(roster=shelf))
        mine = self.mara.sheet_data.roster_entry.current_tenure
        hobb = self.hobb.sheet_data.roster_entry.current_tenure
        category = SocialConsentCategoryFactory()
        mara = self.as_player(self.mara)
        named = {"owner_tenure": mine.pk, "category": category.pk}
        for url, field, npc_id, hobb_id, rest in (
            ("/api/consent/whitelist/", "allowed_tenure", npc.pk, hobb.pk, named),
            ("/api/consent/blacklist/", "blocked_tenure", npc.pk, hobb.pk, named),
            ("/api/friends/", "friend", npc.roster_entry_id, hobb.roster_entry_id, {}),
        ):
            with self.subTest(field=field):
                missing = npc_id + 100_000
                refused, unknown = (
                    mara.post(url, {**rest, field: named_id}, format="json")
                    for named_id in (npc_id, missing)
                )
                self.assertEqual((refused.status_code, unknown.status_code), (400, 400))
                self.assertEqual(
                    str(refused.data).replace(str(npc_id), "N"),
                    str(unknown.data).replace(str(missing), "N"),
                )
                self.assertIn("object does not exist", str(refused.data))
                added = mara.post(url, {**rest, field: hobb_id}, format="json")
                self.assertEqual(added.status_code, 201, added.data)
