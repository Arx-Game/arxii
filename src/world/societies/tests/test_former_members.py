"""Every place that asks "is this character a member" asks about today (#5692).

One situation: an organization in a society, a face who belongs to it, one who left and
one who was expelled. Each test asks one reader the same question of all three.
"""

from __future__ import annotations

from collections.abc import Callable
from unittest import mock

from django.test import TestCase, tag
from evennia.utils.idmapper.models import flush_cache
from rest_framework.test import APIClient

from commands.account.sheet_sections import _render_standing_section
from evennia_extensions.factories import AccountFactory
from typeclasses.accounts import Account
from web.api.mixins import ActingPersonaMixin
from world.character_sheets.factories import CharacterSheetFactory
from world.events.constants import InvitationTargetType
from world.events.factories import EventFactory, EventInvitationFactory
from world.events.services import get_visible_events
from world.narrative.constants import GemitReach
from world.narrative.services import _eligible_persona_ids, broadcast_gemit
from world.npc_services.effects import _resolve_authority_org
from world.predicates.predicates import CharacterPredicateContext, evaluate
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.models import Persona
from world.societies.factories import (
    LegendEntryFactory,
    OrganizationFactory,
    OrganizationMembershipFactory,
    SocietyFactory,
)
from world.societies.knowledge_services import known_deed_ids
from world.societies.membership_services import expel_member, leave_organization
from world.societies.models import Organization, OrganizationMembership, Society
from world.societies.ranking_services import (
    get_society_fashion_top_n,
    get_society_prestige_top_n,
    viewer_is_member_of_society,
)
from world.societies.renown import (
    apply_org_inflow_for_persona_deed,
    recompute_persona_prestige_from_orgs,
)
from world.societies.renown_serializers import build_renown_card_payload
from world.tidings.services import public_feed_for


def _played_persona() -> tuple[Persona, object]:
    """A primary face and the account that plays it."""
    entry = RosterEntryFactory(character_sheet=CharacterSheetFactory())
    account = AccountFactory()
    RosterTenureFactory(roster_entry=entry, player_data=PlayerDataFactory(account=account))
    return entry.character_sheet.primary_persona, account


@tag("regression")
class FormerMembersAreNotMembersTests(TestCase):
    """Regression for #5692. A face who left or was expelled still read as a member."""

    @classmethod
    def setUpTestData(cls) -> None:
        society = SocietyFactory(name="PLACEHOLDER Harbor Folk")
        org = OrganizationFactory(name="PLACEHOLDER Harbor Guild", society=society)
        cls.society_id, cls.org_id = society.pk, org.pk
        cls.persona_ids, cls.account_ids = {}, {}
        rows = {}
        for who, rank in (("member", 1), ("left", 1), ("expelled", 2)):
            persona, account = _played_persona()
            cls.persona_ids[who], cls.account_ids[who] = persona.pk, account.pk
            rows[who] = OrganizationMembershipFactory(organization=org, persona=persona, rank=rank)
        leave_organization(rows["left"])
        expel_member(rows["expelled"], rows["member"])
        flush_cache()

    @property
    def org(self) -> Organization:
        return Organization.objects.get(pk=self.org_id)

    @property
    def society(self) -> Society:
        return Society.objects.get(pk=self.society_id)

    def persona(self, who: str) -> Persona:
        return Persona.objects.get(pk=self.persona_ids[who])

    def client_for(self, who: str) -> APIClient:
        client = APIClient()
        client.force_authenticate(user=Account.objects.get(pk=self.account_ids[who]))
        return client

    def assert_only_the_member(self, reader: str, ask: Callable[[str], object]) -> None:
        """``ask`` puts one reader's question for one face; ``reader`` names it if it fails."""
        with self.subTest(reader=reader):
            self.assertEqual(
                {who: bool(ask(who)) for who in self.persona_ids},
                {"member": True, "left": False, "expelled": False},
            )

    def test_the_shared_rule(self) -> None:
        """Regression for #5692."""
        self.assertEqual(
            set(OrganizationMembership.objects.active().values_list("persona_id", flat=True)),
            {self.persona_ids["member"]},
        )

    def test_the_books_shelf_and_the_books(self) -> None:
        """Regression for #5692. The organization's money pages."""

        def shelf(who: str) -> object:
            with self._acting(who):
                return self.client_for(who).get("/api/currency/org-books/").data

        def books(who: str) -> bool:
            with self._acting(who):
                response = self.client_for(who).get(f"/api/currency/org-books/{self.org_id}/")
            return response.status_code == 200

        self.assert_only_the_member("the books shelf", shelf)
        self.assert_only_the_member("the books", books)

    def _acting(self, who: str):
        return mock.patch.object(
            ActingPersonaMixin,
            "acting_persona",
            new_callable=mock.PropertyMock,
            return_value=self.persona(who),
        )

    def test_group_gemits_live_and_in_the_history(self) -> None:
        """Regression for #5692. A gemit sent to an organization or to its society."""
        by_society = _eligible_persona_ids(GemitReach.SPECIFIED, [self.society], [])
        by_org = _eligible_persona_ids(GemitReach.SPECIFIED, [], [self.org])
        for reader, reached in (("live, by society", by_society), ("live, by group", by_org)):
            with self.subTest(reader=reader):
                self.assertEqual(reached, {self.persona_ids["member"]})

        for body, scope in (
            ("PLACEHOLDER guild news", {"organizations": [self.org]}),
            ("PLACEHOLDER society news", {"societies": [self.society]}),
        ):
            broadcast_gemit(body=body, sender_account=None, reach=GemitReach.SPECIFIED, **scope)

            def history(who: str, wanted: str = body) -> bool:
                rows = self.client_for(who).get("/api/narrative/gemits/").data["results"]
                return wanted in {row["body"] for row in rows}

            self.assert_only_the_member(f"gemit history, {body}", history)

    def test_events_that_invite_a_group(self) -> None:
        """Regression for #5692. A private event that invites an organization or a society."""
        for target in (
            {"target_type": InvitationTargetType.ORGANIZATION, "target_organization": self.org},
            {"target_type": InvitationTargetType.SOCIETY, "target_society": self.society},
        ):
            event = EventFactory(is_public=False)
            EventInvitationFactory(event=event, target_persona=None, **target)

            def listed(who: str, event_id: int = event.pk) -> bool:
                return self.client_for(who).get(f"/api/events/{event_id}/").status_code == 200

            def visible(who: str, event_id: int = event.pk) -> bool:
                return get_visible_events(self.persona(who)).filter(pk=event_id).exists()

            kind = target["target_type"]
            self.assert_only_the_member(f"event page, {kind} invited", listed)
            self.assert_only_the_member(f"visible events, {kind} invited", visible)

    def test_deeds_the_society_knows_of(self) -> None:
        """Regression for #5692. Deed knowledge, the renown card and the tidings feed."""
        deed = LegendEntryFactory(title="PLACEHOLDER harbor deed", base_value=10)
        deed.societies_aware.add(self.society)

        self.assert_only_the_member(
            "deed knowledge",
            lambda who: deed.pk in {row["pk"] for row in known_deed_ids(self.persona(who))},
        )
        self.assert_only_the_member(
            "the renown card",
            lambda who: build_renown_card_payload(deed.persona, viewer_persona=self.persona(who))[
                "visible_deeds"
            ],
        )
        self.assert_only_the_member(
            "the tidings feed", lambda who: public_feed_for(self.persona(who))
        )

    def test_the_society_rankings(self) -> None:
        """Regression for #5692. Who may read a society's ranking, and who is on it."""
        self.assert_only_the_member(
            "who may read a ranking",
            lambda who: viewer_is_member_of_society(self.persona(who), self.society),
        )
        member_name = self.persona("member").name
        for top_n in (get_society_prestige_top_n, get_society_fashion_top_n):
            with self.subTest(reader=top_n.__name__):
                self.assertEqual([row.persona_name for row in top_n(self.society)], [member_name])

    def test_authored_membership_conditions(self) -> None:
        """Regression for #5692. The two leaves content uses to ask about membership."""
        for leaf, params in (
            ("is_member_of_org", {"org": self.org.name}),
            ("is_member_of_society", {"society": self.society.name}),
        ):
            rule = {"leaf": leaf, "params": params}

            def holds(who: str, asked: dict = rule) -> bool:
                persona = self.persona(who)
                context = CharacterPredicateContext(
                    persona.character_sheet.character, presented_persona=persona
                )
                return evaluate(asked, context)

            self.assert_only_the_member(leaf, holds)

    def test_the_organization_and_a_former_member_share_no_prestige(self) -> None:
        """Regression for #5692. Renown passes both ways between a house and its members."""
        self.org.base_prestige = 1_000
        self.org.save(update_fields=["base_prestige"])
        self.assert_only_the_member(
            "prestige from the organization",
            lambda who: recompute_persona_prestige_from_orgs(self.persona(who)),
        )
        self.assert_only_the_member(
            "prestige to the organization",
            lambda who: apply_org_inflow_for_persona_deed(
                self.persona(who), prestige_delta=100, fame_delta=0, legend_delta=0
            ),
        )

    def test_the_sheets_standing_section(self) -> None:
        """Regression for #5692. The telnet sheet lists the organizations a face belongs to."""

        def lists_the_org(who: str) -> bool:
            sheet = self.persona(who).character_sheet
            with mock.patch("commands.account.sheet_sections._viewer_sheet", return_value=sheet):
                return self.org.name in "\n".join(_render_standing_section(mock.sentinel.request))

        self.assert_only_the_member("the sheet", lists_the_org)

    def test_one_who_left_and_came_back_has_one_house_to_act_for(self) -> None:
        """Regression for #5692. The ended membership counted as a second house."""
        returned = self.persona("left")
        OrganizationMembershipFactory(organization=self.org, persona=returned, rank=1)
        self.assertEqual(_resolve_authority_org(returned), self.org)
