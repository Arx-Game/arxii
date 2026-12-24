"""Journeys: a covenant's ranks, its minor members, and what it refuses in words (#5794).

One covenant, founded by Ysmay and Corvin and led by both from the same rank. Hobb is a
member, Wren a minor member, and Dunmore held a rank and has left. Each test changes one
thing in it, through the covenant page's requests or the typed command.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.covenants.constants import BattleBinding, CovenantType, MembershipStanding
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRankFactory,
    CovenantRoleFactory,
)
from world.covenants.models import CharacterCovenantRole, Covenant, CovenantRank
from world.covenants.services import create_covenant, end_covenant_role
from world.covenants.types import CovenantFounder
from world.scenes.factories import SceneFactory
from world.stories.models import GroupStoryRequest
from world.vitals.models import CharacterVitals

ROLES_URL = "/api/covenants/character-roles/"
RANKS_URL = "/api/covenants/ranks/"
# The sentences are the game's own, as the issue quotes them.
SECONDARY_ONLY = "A minor member's vow only ever burns in the secondary lane."
KEEP_A_MANAGER = "The covenant must keep at least one member who can manage ranks."
ONE_CHAMPION = (
    "Another member is already engaged as Champion, and only one can be engaged at a time."
)
LADDER_AFTER = [("Warden", 1), ("Founder", 2), ("Herald", 3)]
NO_GM_AUTHORITY = "You lack the authority to request a GM for this covenant."


class LeadingTheLanternOath(JourneyCase):
    """Two leaders, a member, a minor member and one who left."""

    pks: dict[str, int]
    covenant_pk: int
    road_pk: int

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        room = cls.make_room("The Lantern Hall")
        road = cls.make_room("The Road")
        SceneFactory(room=room, is_active=True)
        people = {
            name: cls.make_player(name, room=room)
            for name in ("Ysmay", "Corvin", "Hobb", "Wren", "Dunmore")
        }
        for who in people.values():
            CharacterVitals.objects.create(
                character_sheet=who.sheet_data, health=50, max_health=50, base_max_health=50
            )
        role = CovenantRoleFactory(name="Lanternbearer", covenant_type=CovenantType.DURANCE)
        covenant = create_covenant(
            name="The Lantern Oath",
            covenant_type=CovenantType.DURANCE,
            sworn_objective="Keep the road lit.",
            founders=[
                CovenantFounder(people["Ysmay"].sheet_data, role, is_leader=True),
                CovenantFounder(people["Corvin"].sheet_data, role),
            ],
        )
        founder, member = covenant.ranks.order_by("tier")
        warden = CovenantRankFactory(covenant=covenant, name="Warden", tier=3)
        corvin = covenant.memberships.get(character_sheet=people["Corvin"].sheet_data)
        corvin.rank = founder
        corvin.save()
        for name, rank, standing in (
            ("Hobb", warden, MembershipStanding.CORE),
            ("Wren", member, MembershipStanding.MINOR),
            ("Dunmore", warden, MembershipStanding.CORE),
        ):
            CharacterCovenantRoleFactory(
                character_sheet=people[name].sheet_data,
                covenant=covenant,
                covenant_role=role,
                rank=rank,
                standing=standing,
            )
        end_covenant_role(
            assignment=covenant.memberships.get(character_sheet=people["Dunmore"].sheet_data)
        )
        cls.pks = {name: who.pk for name, who in people.items()}
        cls.covenant_pk, cls.road_pk = covenant.pk, road.pk
        # The class holds keys only; each test reads its rows again.
        flush_cache()

    # -- the scenario's pieces, found again by key ---------------------------------------

    def who(self, name: str) -> Any:
        return ObjectDB.objects.get(pk=self.pks[name])

    def vow(self, name: str) -> CharacterCovenantRole:
        """The newest membership of ``name`` in the covenant."""
        return (
            CharacterCovenantRole.objects.filter(
                covenant_id=self.covenant_pk, character_sheet_id=self.pks[name]
            )
            .order_by("-pk")
            .first()
        )

    def rank(self, name: str) -> CovenantRank:
        return CovenantRank.objects.get(covenant_id=self.covenant_pk, name=name)

    def page(self, name: str) -> Any:
        """The covenant page's requests, sent as ``name``."""
        client = self.api(self.account_of(self.who(name)))
        client.credentials(HTTP_X_CHARACTER_ID=str(self.pks[name]))
        # A crash answers 500, as it does on the server, in place of failing the test here.
        client.raise_request_exception = False
        return client

    def row(self, name: str) -> dict[str, Any]:
        """The member row of ``name`` as the page reads it when ``name`` opens it."""
        listed = self.page(name).get(ROLES_URL, {"covenant": self.covenant_pk})
        self.assertEqual(listed.status_code, HTTPStatus.OK, listed.content)
        return next(r for r in listed.json()["results"] if r["id"] == self.vow(name).pk)

    def change_rank(self, name: str, rank: str, **changes: Any) -> Any:
        return self.page(name).patch(
            f"{RANKS_URL}{self.rank(rank).pk}/", {"name": rank, **changes}, format="json"
        )

    def give_rank(self, giver: str, name: str, rank: str) -> Any:
        return self.page(giver).post(
            f"{RANKS_URL}{self.rank(rank).pk}/assign-member/",
            {"membership": self.vow(name).pk},
            format="json",
        )

    def staff(self) -> Any:
        client = self.api(AccountFactory(is_staff=True))
        client.raise_request_exception = False
        return client

    def staff_change(self, name: str, **change: Any) -> Any:
        """One change to the membership of ``name``, made by staff on the character's sheet."""
        return self.staff().patch(
            f"/api/character-sheets/{self.pks[name]}/staff-covenant-role/",
            {"membership": self.vow(name).pk, **change},
            format="json",
        )

    def refused(self, response: Any, reason: str) -> None:
        self.assertEqual(
            (response.status_code, response.json()), (HTTPStatus.BAD_REQUEST, {"detail": reason})
        )

    def corvin_leaves(self) -> None:
        """Ysmay is the only one left who can manage ranks."""
        left = self.page("Corvin").post(f"{ROLES_URL}{self.vow('Corvin').pk}/leave/")
        self.assertEqual(left.status_code, HTTPStatus.OK, left.content)

    # -- asking for a GM ----------------------------------------------------------------

    @tag("regression")
    def test_the_founder_asks_for_a_gm(self) -> None:
        """Regression for #5794. The founder's rank may ask for a GM from the start."""
        self.assertTrue(self.row("Ysmay")["viewer_capabilities"]["can_request_gm"])

        told = self.telnet(self.who("Ysmay"), "covenant request-gm We need a road.")
        self.assertIn("request for a GM has been posted", told)
        self.assertEqual(GroupStoryRequest.objects.get().covenant_id, self.covenant_pk)

    @tag("regression")
    def test_a_leader_gives_the_right_to_ask_to_another_rank(self) -> None:
        """Regression for #5794. The right is given on a rank, on a new one and on an old one."""
        self.assertFalse(self.row("Hobb")["viewer_capabilities"]["can_request_gm"])
        told = self.telnet(self.who("Hobb"), "covenant request-gm We need a road.")
        self.assertIn(NO_GM_AUTHORITY, told)

        made = self.page("Ysmay").post(
            RANKS_URL,
            {"covenant": self.covenant_pk, "name": "Herald", "tier": 4, "can_request_gm": True},
            format="json",
        )
        self.assertEqual(made.status_code, HTTPStatus.CREATED, made.content)
        self.assertTrue(made.json()["can_request_gm"])
        self.assertTrue(CovenantRank.objects.get(pk=made.json()["id"]).can_request_gm)

        given = self.change_rank("Ysmay", "Warden", can_request_gm=True)
        self.assertEqual(given.status_code, HTTPStatus.OK, given.content)
        self.assertTrue(given.json()["can_request_gm"])

        self.assertTrue(self.row("Hobb")["viewer_capabilities"]["can_request_gm"])
        asked = self.web(
            self.who("Hobb"),
            "request_gm_for_covenant",
            covenant_id=self.covenant_pk,
            message="We need a road.",
        )
        self.assertTrue(asked.detail.success, asked.detail.message)

    @tag("regression")
    def test_a_covenant_from_before_takes_the_right_from_its_leader(self) -> None:
        """Regression for #5794. A founder's rank that lacks the right is given it by its leader."""
        founder = self.rank("Founder")
        founder.can_request_gm = False
        founder.save()
        self.assertFalse(self.row("Ysmay")["viewer_capabilities"]["can_request_gm"])

        given = self.change_rank("Ysmay", "Founder", can_request_gm=True)

        self.assertEqual(given.status_code, HTTPStatus.OK, given.content)
        self.assertTrue(self.row("Ysmay")["viewer_capabilities"]["can_request_gm"])

    # -- engaging -----------------------------------------------------------------------

    @tag("regression")
    def test_a_minor_member_is_told_why_the_vow_cannot_be_engaged(self) -> None:
        """Regression for #5794. The button is off, and the request and the command say why."""
        row = self.row("Wren")
        self.assertEqual((row["can_engage"], row["engage_blocked_reason"]), (False, SECONDARY_ONLY))

        pressed = self.page("Wren").post(f"{ROLES_URL}{self.vow('Wren').pk}/engage/")
        self.refused(pressed, SECONDARY_ONLY)
        self.assertIn(SECONDARY_ONLY, self.telnet(self.who("Wren"), "covenant engage"))
        self.assertFalse(self.vow("Wren").engaged)

    def test_a_minor_members_vow_still_burns_in_the_secondary_lane(self) -> None:
        """Speaking beside a covenant mate lights it, and it goes dark when the last one leaves."""
        self.telnet(self.who("Wren"), "say Good evening.")
        self.assertEqual((self.vow("Wren").engaged, self.vow("Wren").is_secondary), (True, True))
        self.assertTrue(self.row("Wren")["engaged"])

        road = ObjectDB.objects.get(pk=self.road_pk)
        for name in ("Ysmay", "Corvin", "Hobb"):
            self.assertTrue(self.vow("Wren").engaged, f"{name} is still here")
            leaver = self.who(name)
            leaver.home = road
            self.telnet(leaver, "home")
            self.assertEqual(leaver.location, road)
        self.assertFalse(self.vow("Wren").engaged)

    @tag("regression")
    def test_a_guest_who_holds_the_same_role_twice_still_speaks(self) -> None:
        """Regression for #5794. The second vow stays dark, and the line reaches the room."""
        hobb = self.who("Hobb")
        role = self.vow("Hobb").covenant_role
        guesting = CovenantFactory(name="The Second Oath", covenant_type=CovenantType.DURANCE)
        rank = CovenantRankFactory(covenant=guesting, tier=1)
        for name, standing in (
            ("Hobb", MembershipStanding.MINOR),
            ("Corvin", MembershipStanding.CORE),
        ):
            CharacterCovenantRoleFactory(
                character_sheet=self.who(name).sheet_data,
                covenant=guesting,
                covenant_role=role,
                rank=rank,
                standing=standing,
            )

        told = self.telnet(hobb, "say Good evening.")

        self.assertIn('You say "Good evening."', told)
        self.assertTrue(self.vow("Hobb").engaged)
        guest = guesting.memberships.get(character_sheet=hobb.sheet_data)
        self.assertEqual((guest.engaged, guest.is_secondary), (False, False))

    @tag("regression")
    def test_a_second_champion_is_told_that_the_seat_is_taken(self) -> None:
        """Regression for #5794. The one other refusal that Engage meets is in words too."""
        banner = CovenantFactory(
            name="The Iron Banner",
            covenant_type=CovenantType.BATTLE,
            battle_binding=BattleBinding.STANDING,
            is_dormant=False,
        )
        champion = CovenantRoleFactory(
            name="Champion", covenant_type=CovenantType.BATTLE, is_champion_role=True
        )
        rank = CovenantRankFactory(covenant=banner, tier=1)
        vows = {
            name: CharacterCovenantRoleFactory(
                character_sheet=self.who(name).sheet_data,
                covenant=banner,
                covenant_role=champion,
                rank=rank,
            )
            for name in ("Hobb", "Corvin")
        }
        first = self.page("Hobb").post(f"{ROLES_URL}{vows['Hobb'].pk}/engage/")
        self.assertEqual(first.status_code, HTTPStatus.OK, first.content)

        second = self.page("Corvin").post(f"{ROLES_URL}{vows['Corvin'].pk}/engage/")

        self.refused(second, ONE_CHAMPION)
        told = self.telnet(self.who("Corvin"), "covenant engage The Iron Banner")
        self.assertIn(ONE_CHAMPION, told)
        self.assertFalse(CharacterCovenantRole.objects.get(pk=vows["Corvin"].pk).engaged)

    @tag("regression")
    def test_a_refused_secondary_vow_stays_a_primary_one(self) -> None:
        """Regression for #5794. A refused engage leaves the vow in memory as it was."""
        hobb = self.vow("Hobb")

        refused = self.staff_change("Hobb", engaged=True, as_secondary=True)

        self.assertEqual(refused.status_code, HTTPStatus.BAD_REQUEST, refused.content)
        self.assertEqual((hobb.engaged, hobb.is_secondary), (False, False))

    # -- the ladder ---------------------------------------------------------------------

    @tag("regression")
    def test_a_refused_change_leaves_the_rank_as_it_was(self) -> None:
        """Regression for #5794. The only leader keeps the power the refusal kept for them."""
        self.corvin_leaves()
        founder = self.rank("Founder")

        refused = self.page("Ysmay").patch(
            f"{RANKS_URL}{founder.pk}/",
            {"name": "Elder", "can_manage_ranks": False, "can_kick": False},
            format="json",
        )

        self.refused(refused, KEEP_A_MANAGER)
        read = self.page("Ysmay").get(f"{RANKS_URL}{founder.pk}/").json()
        self.assertEqual(
            (read["name"], read["can_manage_ranks"], read["can_kick"]), ("Founder", True, True)
        )
        renamed = self.page("Ysmay").patch(
            f"{RANKS_URL}{self.rank('Warden').pk}/", {"name": "Lampwright"}, format="json"
        )
        self.assertEqual(renamed.status_code, HTTPStatus.OK, renamed.content)
        told = self.telnet(self.who("Ysmay"), "covenant rank Hobb=Member")
        self.assertIn("Rank assigned.", told)

    @tag("regression")
    def test_the_only_leader_cannot_hand_the_top_rank_to_themselves(self) -> None:
        """Regression for #5794. The refusal leaves the leader on the top rank."""
        self.corvin_leaves()

        told = self.telnet(self.who("Ysmay"), "covenant transfer Ysmay")

        self.assertIn(KEEP_A_MANAGER, told)
        self.assertEqual(self.vow("Ysmay").rank.name, "Founder")
        told = self.telnet(self.who("Ysmay"), "covenant rank Hobb=Member")
        self.assertIn("Rank assigned.", told)

    @tag("regression")
    def test_the_page_answers_the_same_about_the_top_rank(self) -> None:
        """Regression for #5794. The request to pass the top rank to oneself is refused in words."""
        self.corvin_leaves()

        refused = self.page("Ysmay").post(
            f"{RANKS_URL}{self.rank('Founder').pk}/transfer-top/",
            {"new_top_membership": self.vow("Ysmay").pk},
            format="json",
        )

        self.refused(refused, KEEP_A_MANAGER)

    @tag("regression")
    def test_ranks_change_places_after_one_between_them_is_deleted(self) -> None:
        """Regression for #5794. A gap in the ladder does not stop the ranks from moving."""
        CovenantRankFactory(covenant_id=self.covenant_pk, name="Herald", tier=4)
        gone = self.page("Ysmay").delete(
            f"{RANKS_URL}{self.rank('Member').pk}/",
            {"reassign_to": self.rank("Herald").pk},
            format="json",
        )
        self.assertEqual(gone.status_code, HTTPStatus.NO_CONTENT, gone.content)
        order = [self.rank(name).pk for name in ("Warden", "Founder", "Herald")]

        moved = self.page("Ysmay").post(
            f"{RANKS_URL}reorder/",
            {"covenant": self.covenant_pk, "ordered_rank_ids": order},
            format="json",
        )

        self.assertEqual(moved.status_code, HTTPStatus.OK, moved.content)
        self.assertEqual([(r["name"], r["tier"]) for r in moved.json()], LADDER_AFTER)

    @tag("regression")
    def test_staff_delete_a_rank_where_nobody_can_manage_ranks(self) -> None:
        """Regression for #5794. Its past and present holders move there too."""
        founder = self.rank("Founder")
        founder.can_manage_ranks = False
        founder.save()

        gone = self.staff().delete(
            f"{RANKS_URL}{self.rank('Warden').pk}/",
            {"reassign_to": self.rank("Member").pk},
            format="json",
        )

        self.assertEqual(gone.status_code, HTTPStatus.NO_CONTENT, gone.content)
        self.assertEqual(
            (self.vow("Hobb").rank.name, self.vow("Dunmore").rank.name), ("Member", "Member")
        )

    @tag("regression")
    def test_a_rank_goes_with_everybody_who_ever_held_it(self) -> None:
        """Regression for #5794. Past holders move too, and a mover reads the new rank at once."""
        warden, member = self.rank("Warden"), self.rank("Member")
        # Held from before the change, as the server holds them.
        hobb, dunmore = self.vow("Hobb"), self.vow("Dunmore")
        self.assertIn("[Rank: Warden]", self.telnet(self.who("Hobb"), "covenant"))
        self.assertEqual(self.row("Hobb")["rank"]["name"], "Warden")

        gone = self.page("Ysmay").delete(
            f"{RANKS_URL}{warden.pk}/", {"reassign_to": member.pk}, format="json"
        )

        self.assertEqual(gone.status_code, HTTPStatus.NO_CONTENT, gone.content)
        self.assertEqual((hobb.rank.name, dunmore.rank.name), ("Member", "Member"))
        self.assertIn("[Rank: Member]", self.telnet(self.who("Hobb"), "covenant"))
        self.assertEqual(self.row("Hobb")["rank"]["name"], "Member")
        roster = Covenant.objects.get(pk=self.covenant_pk).member_roster.active_memberships
        self.assertNotIn(warden.pk, [each.rank_id for each in roster])
        self.assertIsNotNone(self.vow("Dunmore").left_at)

    @tag("regression")
    def test_one_leader_moves_the_other_down_and_no_further(self) -> None:
        """Regression for #5794. One leader is enough, and the last one stays."""
        moved = self.give_rank("Ysmay", "Corvin", "Member")

        self.assertEqual(moved.status_code, HTTPStatus.OK, moved.content)
        self.assertEqual(moved.json()["rank"]["name"], "Member")
        self.refused(self.give_rank("Ysmay", "Ysmay", "Member"), KEEP_A_MANAGER)
        self.assertEqual(self.vow("Ysmay").rank.name, "Founder")

    @tag("regression")
    def test_one_leader_moves_the_other_down_by_command(self) -> None:
        """Regression for #5794. The typed command follows the same rule."""
        self.assertIn(
            "Rank assigned.", self.telnet(self.who("Ysmay"), "covenant rank Corvin=Member")
        )
        self.assertIn("[Rank: Member]", self.telnet(self.who("Corvin"), "covenant"))

    # -- a change of role ---------------------------------------------------------------

    @tag("regression")
    def test_staff_change_a_minor_members_role_and_nothing_else(self) -> None:
        """Regression for #5794. The new row is still a minor member's."""
        vow = self.vow("Wren")
        role = CovenantRoleFactory(name="Wickkeeper", covenant_type=CovenantType.DURANCE)

        changed = self.staff_change("Wren", covenant_role=role.pk)

        self.assertEqual(changed.status_code, HTTPStatus.OK, changed.content)
        now = self.vow("Wren")
        self.assertEqual((now.covenant_role.name, now.rank_id), ("Wickkeeper", vow.rank_id))
        self.assertNotEqual(now.pk, vow.pk)
        self.assertEqual(self.row("Wren")["standing"], MembershipStanding.MINOR)
