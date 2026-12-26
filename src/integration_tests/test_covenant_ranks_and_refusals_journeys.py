"""Journeys: a covenant's ranks, its minor members, and what it refuses in words (#5794).

One covenant, founded by Ysmay and Corvin and led by both from the same rank. Hobb is a
member, Wren a minor member, and Dunmore held a rank and has left. Each test changes one
thing in it, through the covenant page's requests or the typed command.
"""

from __future__ import annotations

from http import HTTPStatus
from typing import Any

from django.test import override_settings, tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import AccountFactory, ObjectDBFactory, RoomProfileFactory
from evennia_extensions.models import RoomProfile
from integration_tests.harness import JourneyCase
from world.action_points.models import ActionPointPool
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_check_outcome
from world.combat.factories import CombatEncounterFactory
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCategoryFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionTemplate
from world.conditions.services import apply_condition
from world.consent.services import body_handling_category
from world.covenants.constants import (
    BattleBinding,
    CommandTier,
    CovenantType,
    MembershipStanding,
)
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRankFactory,
    CovenantRiteFactory,
    CovenantRoleFactory,
)
from world.covenants.models import (
    CharacterCovenantRole,
    Covenant,
    CovenantRank,
    CovenantRiteInstance,
    CovenantRiteParticipant,
    CovenantRole,
    CovenantRoleGiftGrant,
)
from world.covenants.services import create_covenant, end_covenant_role
from world.covenants.types import CovenantFounder
from world.dreams.models import DreamReflection
from world.gm.constants import GMTableStatus
from world.gm.factories import GMProfileFactory, GMTableFactory
from world.gm.models import GMTableMembership
from world.magic.constants import TargetKind
from world.magic.factories import GiftFactory, TechniqueFactory, ThreadFactory
from world.magic.models import CharacterTechnique, Technique
from world.narrative.models import NarrativeMessageDelivery
from world.npc_services.factories import NpcRegardFactory
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory, SceneFactory
from world.scenes.interaction_services import get_active_scene, invalidate_active_scene_cache
from world.scenes.scene_admin_services import finish_scene_full
from world.scenes.services import set_active_persona
from world.stealth.services import is_sneaking, start_sneaking
from world.stories.factories import StoryFactory
from world.stories.models import GroupStoryRequest
from world.traits.factories import CheckOutcomeFactory
from world.travel.constants import TravelMode
from world.travel.factories import TravelHubFactory, TravelMethodFactory, TravelRouteFactory
from world.vitals.constants import SLEEPING_CONDITION_NAME
from world.vitals.factories import grant_dreamside_opening
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_foundational_capabilities, ensure_sleeping_condition

ROLES_URL = "/api/covenants/character-roles/"
RANKS_URL = "/api/covenants/ranks/"
# The sentences are the game's own, as the issue quotes them.
SECONDARY_ONLY = "A minor member's vow only ever burns in the secondary lane."
KEEP_A_MANAGER = "The covenant must keep at least one member who can manage ranks."
ONE_CHAMPION = "Only one Champion can be engaged at a time. Ask the other one to disengage first."
ONE_COMMANDER = (
    "Only one Supreme Commander can be engaged at a time. Ask the other one to disengage first."
)
ONE_REQUEST = "A covenant can have one open request for a GM. Withdraw it before you post another."
MEMBERS_ONLY = (
    "Only a member can engage this vow. You can return if the covenant inducts you again."
)
DORMANT = "This battle covenant is dormant. It must be raised again before you can engage."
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

        # A second one while the first is open, typed and from the page.
        self.assertIn(ONE_REQUEST, self.telnet(self.who("Ysmay"), "covenant request-gm Again."))
        again = self.web(self.who("Ysmay"), "request_gm_for_covenant", covenant_id=self.covenant_pk)
        self.assertEqual((again.detail.success, again.detail.message), (False, ONE_REQUEST))
        self.assertEqual(GroupStoryRequest.objects.count(), 1)

    @tag("regression")
    def test_a_gm_seats_each_member_under_the_face_they_swore_under(self) -> None:
        """Regression for #5794. What a member wears that evening does not come to the table."""
        grey = PersonaFactory(
            character_sheet_id=self.pks["Hobb"],
            name="The Grey Rider",
            persona_type=PersonaType.ESTABLISHED,
        )
        vow = self.vow("Hobb")
        vow.sworn_as = grey
        vow.save()
        mask = PersonaFactory(
            character_sheet_id=self.pks["Corvin"],
            name="A Hooded Man",
            persona_type=PersonaType.TEMPORARY,
        )
        set_active_persona(self.who("Corvin").sheet_data, mask)
        self.telnet(self.who("Ysmay"), "covenant request-gm We need a road.")
        ravenna = self.make_player("Ravenna", room=self.who("Ysmay").location)
        table = GMTableFactory(
            gm=GMProfileFactory(account=self.account_of(ravenna)), status=GMTableStatus.ACTIVE
        )

        told = self.telnet(ravenna, f"gm claim {GroupStoryRequest.objects.get().pk}")

        self.assertIn("You claim The Lantern Oath's request", told)
        seated = GMTableMembership.objects.filter(table=table, left_at__isnull=True)
        self.assertEqual(
            sorted(seated.values_list("persona__name", flat=True)),
            ["Corvin", "The Grey Rider", "Wren", "Ysmay"],
        )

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
    def test_walking_out_dims_a_vow_and_walking_back_lights_it(self) -> None:
        """Regression for walking through an exit, which neither dimmed nor lit a vow."""
        hall = self.who("Ysmay").location
        road = ObjectDB.objects.get(pk=self.road_pk)
        for name, room, destination in (("road", hall, road), ("hall", road, hall)):
            ObjectDBFactory(
                db_key=name,
                db_typeclass_path="typeclasses.exits.Exit",
                location=room,
                destination=destination,
            )
        others = [self.who(name) for name in ("Corvin", "Wren", "Dunmore")]
        for who in others:
            who.move_to(road, quiet=True, move_hooks=False)
        hobb, ysmay = self.who("Hobb"), self.who("Ysmay")
        self.telnet(hobb, "road")
        self.telnet(hobb, "hall")
        self.assertTrue(self.vow("Hobb").engaged, "walking in lights the vow")
        self.telnet(ysmay, "road")
        self.telnet(ysmay, "hall")
        self.assertTrue(self.vow("Ysmay").engaged)

        self.watch(ysmay)
        self.telnet(hobb, "road")
        self.assertEqual(hobb.location, road)
        self.assertFalse(self.vow("Ysmay").engaged, "her covenant walked out")
        self.assertTold(ysmay, "Your vow dims")

    def gathered(self) -> tuple[Any, Any, Any, Any]:
        """Ysmay and Hobb of the covenant in the hall, and the road, with exits both ways.

        Dunmore, who has left the covenant, stays: an emptied room ends its scene.
        """
        hall = self.who("Ysmay").location
        road = ObjectDB.objects.get(pk=self.road_pk)
        for name, room, destination in (("road", hall, road), ("hall", road, hall)):
            ObjectDBFactory(
                db_key=name,
                db_typeclass_path="typeclasses.exits.Exit",
                location=room,
                destination=destination,
            )
        for name in ("Corvin", "Wren"):
            self.who(name).move_to(road, quiet=True, move_hooks=False)
        return self.who("Ysmay"), self.who("Hobb"), hall, road

    def assert_both_lit(self) -> None:
        for name in ("Ysmay", "Hobb"):
            self.assertTrue(self.vow(name).engaged, name)

    @tag("regression")
    def test_the_first_to_walk_in_is_lit_when_the_next_arrives(self) -> None:
        """Regression for a vow left dark for whoever walked into a room first."""
        ysmay, hobb, _hall, _road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
        self.telnet(ysmay, "hall")
        self.telnet(hobb, "hall")
        self.assert_both_lit()

    @tag("regression")
    def test_a_hidden_leaver_dims_a_vow_without_a_word(self) -> None:
        """Regression for a dim notice that told the room a hidden character had left."""
        ysmay, hobb, _hall, road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        apply_condition(
            target=hobb, condition=ConditionTemplateFactory(name="Veiled", category=category)
        )

        heard = len(self.said(ysmay))
        self.telnet(hobb, "road")
        self.assertEqual(hobb.location, road)
        self.assertFalse(self.vow("Ysmay").engaged)
        self.assertNotIn("Your vow dims", self.said(ysmay)[heard:])

    @tag("regression")
    def test_one_who_noticed_the_hidden_leaver_is_told_the_vow_dims(self) -> None:
        """Regression for a dim notice sent without asking who could see the one who left."""
        ysmay, hobb, _hall, road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        hidden = apply_condition(
            target=hobb, condition=ConditionTemplateFactory(name="Veiled", category=category)
        ).instance
        hidden.detected_by.add(ysmay.sheet_data)

        heard = len(self.said(ysmay))
        self.telnet(hobb, "road")
        self.assertEqual(hobb.location, road)
        self.assertFalse(self.vow("Ysmay").engaged)
        self.assertIn("Your vow dims", self.said(ysmay)[heard:])

    def veil(self, who: Any, *noticed_by: Any) -> None:
        """Hide ``who`` from everybody but ``noticed_by``."""
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        hidden = apply_condition(
            target=who, condition=ConditionTemplateFactory(name="Veiled", category=category)
        ).instance
        for one in noticed_by:
            hidden.detected_by.add(one.sheet_data)

    def heard_as(self, listener: Any, walker: Any, exit_name: str) -> list[str]:
        """The messages ``listener`` gets while ``walker`` walks through an exit."""
        had = set(self.messages(listener).values_list("pk", flat=True))
        with self.captureOnCommitCallbacks(execute=True):
            self.telnet(walker, exit_name)
        new = self.messages(listener).exclude(pk__in=had)
        return list(new.values_list("message__body", flat=True))

    def messages(self, who: Any) -> Any:
        return NarrativeMessageDelivery.objects.filter(recipient_character_sheet_id=who.pk)

    def lamplight(self, who: Any, role: CovenantRole | None = None) -> None:
        """Let the vow of ``who`` give a capability."""
        role = role or self.vow(who.key).covenant_role
        ThreadFactory(
            owner=who.sheet_data,
            target_kind=TargetKind.COVENANT_ROLE,
            target_trait=None,
            target_covenant_role=role,
            level=0,
        )
        role.granted_capabilities.add(CapabilityTypeFactory(name="Lamplight"))
        who.threads.invalidate()

    @tag("regression")
    def test_one_who_walks_is_told_nothing_of_a_vow_that_a_hidden_mate_keeps(self) -> None:
        """Regression for a vow that lit as its holder walked in, and dimmed as they walked out,
        with lines that told them somebody of their covenant was hidden there."""
        ysmay, hobb, _hall, _road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        self.lamplight(ysmay)
        gone = ["You can no longer use: Lamplight."]

        for hidden, told in ((False, True), (True, False)):
            with self.subTest(hidden=hidden):
                if hidden:
                    self.veil(hobb)
                heard = len(self.said(ysmay))
                self.assertEqual(self.heard_as(ysmay, ysmay, "road"), gone if told else [])
                self.assertFalse(self.vow("Ysmay").engaged)
                self.assertEqual("Your vow dims" in self.said(ysmay)[heard:], told)
                back = self.heard_as(ysmay, ysmay, "hall")
                self.assertTrue(self.vow("Ysmay").engaged)
                self.assertEqual(any("Lamplight" in line for line in back), told)

        heard = len(self.said(ysmay))
        scene = get_active_scene(ysmay.location)
        # The flush in ``setUpTestData`` leaves two copies of the hall, and the game has one.
        invalidate_active_scene_cache(ysmay.location)
        finish_scene_full(scene)
        self.assertFalse(self.vow("Ysmay").engaged, "the scene is over")
        self.assertNotIn("Your vow dims", self.said(ysmay)[heard:])

    @tag("regression")
    def test_what_a_vow_gives_comes_and_goes_unsaid_with_a_hidden_mate(self) -> None:
        """Regression for a line about a capability that told a covenant mate when a hidden
        character left, and when one arrived."""
        ysmay, hobb, _hall, _road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        self.lamplight(ysmay)

        self.assertEqual(self.heard_as(ysmay, hobb, "road"), ["You can no longer use: Lamplight."])
        (back,) = self.heard_as(ysmay, hobb, "hall")
        self.assertIn("you can now use: Lamplight.", back)

        self.veil(hobb)
        for name, lit in (("road", False), ("hall", True)):
            self.assertEqual(self.heard_as(ysmay, hobb, name), [])
            self.assertEqual(self.vow("Ysmay").engaged, lit)

    @tag("regression")
    def test_a_rite_names_a_hidden_newcomer_only_to_one_who_noticed(self) -> None:
        """Regression for a rite that named a hidden character to everybody in it."""
        ysmay, hobb, hall, _road = self.gathered()
        corvin = self.who("Corvin")
        corvin.move_to(hall, quiet=True, move_hooks=False)
        for who in (ysmay, corvin, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        self.telnet(hobb, "road")
        rite = CovenantRiteInstance.objects.create(
            rite=CovenantRiteFactory(),
            covenant_id=self.covenant_pk,
            combat_encounter=CombatEncounterFactory(room=hall),
            scene=SceneFactory(room=hall),
        )
        for who in (ysmay, corvin):
            CovenantRiteParticipant.objects.create(
                instance=rite,
                character_sheet=who.sheet_data,
                granted_condition=rite.rite.granted_condition,
            )
        self.veil(hobb, corvin)

        self.assertEqual(self.heard_as(ysmay, hobb, "hall"), [])

        self.assertTrue(rite.participants.filter(pk=hobb.pk).exists(), "he joins the rite")
        (told,) = self.messages(corvin).values_list("message__body", flat=True)
        self.assertTrue(told.startswith("Hobb arrives"), told)

    @tag("regression")
    def test_a_court_vow_follows_the_person_the_court_has_an_opinion_of(self) -> None:
        """Regression for a Court vow that stayed dark when that person came back, and that told
        its holder of them when they were hidden there."""
        ysmay, hobb, _hall, _road = self.gathered()
        self.telnet(hobb, "road")
        dunmore = self.who("Dunmore")
        vesper = self.make_player("Vesper", room=self.make_room("The Quiet Court"))
        role = CovenantRoleFactory(name="Whisperer", covenant_type=CovenantType.COURT)
        court = create_covenant(
            name="The Quiet Court",
            covenant_type=CovenantType.COURT,
            sworn_objective="Hear everything.",
            leader=vesper.sheet_data,
            founders=[
                CovenantFounder(vesper.sheet_data, role, is_leader=True),
                CovenantFounder(ysmay.sheet_data, role),
            ],
        )
        NpcRegardFactory(
            holder_persona=vesper.sheet_data.primary_persona,
            target_persona=dunmore.sheet_data.primary_persona,
            value=300,
        )
        self.lamplight(ysmay, role)
        self.telnet(dunmore, "road")

        for hidden in (False, True):
            if hidden:
                self.veil(dunmore)
            for walker, exit_name, lit in (
                (dunmore, "hall", True),
                (ysmay, "road", False),
                (ysmay, "hall", True),
                (dunmore, "road", False),
            ):
                with self.subTest(hidden=hidden, walker=walker.key, exit_name=exit_name):
                    before = len(self.said(ysmay))
                    heard = self.heard_as(ysmay, walker, exit_name)
                    self.assertEqual(
                        court.memberships.get(character_sheet=ysmay.sheet_data).engaged, lit
                    )
                    told = not hidden
                    self.assertEqual(any("Lamplight" in line for line in heard), told)
                    self.assertEqual("Your vow dims" in self.said(ysmay)[before:], told and not lit)

    @tag("regression")
    def test_a_rite_does_not_name_one_who_was_hidden_there_before(self) -> None:
        """Regression for a rite that named a hidden member when a mate they lit it with came."""
        ysmay, hobb, hall, _road = self.gathered()
        corvin = self.who("Corvin")
        self.telnet(ysmay, "road")
        rite = CovenantRiteInstance.objects.create(
            rite=CovenantRiteFactory(),
            covenant_id=self.covenant_pk,
            combat_encounter=CombatEncounterFactory(room=hall),
            scene=SceneFactory(room=hall),
        )
        CovenantRiteParticipant.objects.create(
            instance=rite,
            character_sheet=corvin.sheet_data,
            granted_condition=rite.rite.granted_condition,
        )
        self.veil(hobb)
        self.assertFalse(self.vow("Hobb").engaged)

        told = self.heard_as(corvin, ysmay, "hall")

        self.assertTrue(rite.participants.filter(pk=hobb.pk).exists(), "he joins the rite")
        self.assertEqual([line.split(" arrives")[0] for line in told], ["Ysmay"])

    @tag("regression")
    def test_a_sneak_spotted_on_arrival_is_still_silent_to_those_left_behind(self) -> None:
        """Regression for a dim notice after the arrival roll stripped the leaver's hiding."""
        ysmay, hobb, _hall, road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        CheckTypeFactory(name="Stealth")
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        ConditionTemplateFactory(name="Concealed", category=category)
        self.assertTrue(start_sneaking(hobb))
        spotted = CheckOutcomeFactory(name="<Spotted>", success_level=-1)

        heard = len(self.said(ysmay))
        with self.captureOnCommitCallbacks(execute=True), force_check_outcome(spotted):
            self.telnet(hobb, "road")
        self.assertEqual(hobb.location, road)
        self.assertFalse(is_sneaking(hobb), "spotted where he arrived")
        self.assertFalse(self.vow("Ysmay").engaged)
        self.assertNotIn("Your vow dims", self.said(ysmay)[heard:])

    @tag("regression")
    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_a_hidden_carrier_and_the_body_leave_without_a_vow_notice(self) -> None:
        """Regression for the carried body's own move telling those a hidden carrier left."""
        ysmay, hobb, hall, road = self.gathered()
        self.who("Wren").move_to(self.make_room("The Far Field"), quiet=True, move_hooks=False)
        self.who("Corvin").move_to(hall, quiet=True, move_hooks=False)
        corvin = self.who("Corvin")
        for who in (ysmay, hobb, corvin):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        self.assertTrue(self.vow("Corvin").engaged)
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        body_handling_category()
        self.telnet(hobb, "consent whitelist add Ysmay to body-handling")
        apply_condition(
            target=hobb, condition=ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)
        )
        self.telnet(ysmay, "carry Hobb")
        category = ConditionCategoryFactory(name="Concealed", conceals_from_perception=True)
        apply_condition(
            target=ysmay, condition=ConditionTemplateFactory(name="Veiled", category=category)
        )

        heard = len(self.said(corvin))
        self.telnet(ysmay, "road")
        self.assertEqual((ysmay.location, hobb.location), (road, road))
        self.assertFalse(self.vow("Corvin").engaged)
        self.assertNotIn("Your vow dims", self.said(corvin)[heard:])

    @tag("regression")
    def test_walking_from_one_covenant_to_another_lights_the_second_vow(self) -> None:
        """Regression for a walk that lit vows before dimming them and left both dark."""
        ysmay, hobb, hall, road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        self.assert_both_lit()
        role = CovenantRole.objects.get(name="Lanternbearer")
        other = CovenantFactory(name="The Ember Oath", covenant_type=CovenantType.DURANCE)
        odo = self.make_player("Odo", room=road)
        mine, _theirs = (
            CharacterCovenantRoleFactory(
                character_sheet=who.sheet_data, covenant=other, covenant_role=role
            )
            for who in (ysmay, odo)
        )
        SceneFactory(room=road, is_active=True)
        for name in ("Corvin", "Wren"):
            self.who(name).move_to(hall, quiet=True, move_hooks=False)

        heard = len(self.said(ysmay))
        self.telnet(ysmay, "road")
        self.assertFalse(self.vow("Ysmay").engaged)
        self.assertIn("Your vow dims", self.said(ysmay)[heard:])
        self.assertTrue(CharacterCovenantRole.objects.get(pk=mine.pk).engaged)

    @tag("regression")
    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_carrying_a_sworn_companion_along_never_dims_the_carriers_vow(self) -> None:
        """Regression for vows settled before the carried body had arrived."""
        ysmay, hobb, _hall, road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        self.assert_both_lit()
        SceneFactory(room=road, is_active=True)
        for name in ("Corvin", "Wren"):
            self.who(name).move_to(self.make_room("The Far Field"), quiet=True, move_hooks=False)
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        body_handling_category()
        self.telnet(hobb, "consent whitelist add Ysmay to body-handling")
        apply_condition(
            target=hobb, condition=ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)
        )
        self.telnet(ysmay, "carry Hobb")

        heard = len(self.said(ysmay))
        self.telnet(ysmay, "road")
        self.assertEqual((ysmay.location, hobb.location), (road, road))
        self.assertNotIn("Your vow dims", self.said(ysmay)[heard:])
        self.assertTrue(self.vow("Ysmay").engaged)

    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_going_down_into_a_dream_and_back_dims_and_lights(self) -> None:
        ysmay, hobb, hall, _road = self.gathered()
        deep = RoomProfileFactory(objectdb=self.make_room("The Deep"))
        DreamReflection.objects.create(
            waking_room=RoomProfile.objects.get_or_create(objectdb=hall)[0],
            dream_room=RoomProfile.objects.get_or_create(objectdb=hall)[0],
            descent_target=deep,
        )
        ensure_foundational_capabilities()
        ensure_sleeping_condition()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        self.assert_both_lit()
        apply_condition(
            target=hobb, condition=ConditionTemplate.objects.get(name=SLEEPING_CONDITION_NAME)
        )
        grant_dreamside_opening(hobb)

        self.watch(ysmay)
        down = self.web(hobb, "descend")
        self.assertTrue(down.detail.success, down.detail.message)
        self.assertFalse(self.vow("Ysmay").engaged, "Hobb sank out of the hall")
        self.assertTold(ysmay, "Your vow dims")
        up = self.web(hobb, "ascend")
        self.assertTrue(up.detail.success, up.detail.message)
        self.assert_both_lit()

    def test_setting_out_on_a_voyage_and_coming_back_dims_and_lights(self) -> None:
        ysmay, hobb, hall, road = self.gathered()
        for who in (ysmay, hobb):
            self.telnet(who, "road")
            self.telnet(who, "hall")
        hubs = [
            TravelHubFactory(
                name=name,
                travel_modes=[TravelMode.LAND.value],
                room_profile=RoomProfile.objects.get_or_create(objectdb=room)[0],
            )
            for name, room in (("Hallgate", hall), ("Roadend", road))
        ]
        TravelMethodFactory(name="Walking", is_default=True, travel_mode=TravelMode.LAND)
        TravelRouteFactory(
            origin_hub=hubs[0],
            destination_hub=hubs[1],
            travel_mode=TravelMode.LAND,
            is_bidirectional=True,
            distance=1,
        )
        pool = ActionPointPool.get_or_create_for_character(hobb)
        pool.current = 40
        pool.save()

        for destination in ("Roadend", "Hallgate"):
            self.telnet(hobb, f"voyage {destination}")
            self.telnet(hobb, "voyage depart")
            self.telnet(hobb, "voyage arrive")
            if destination == "Roadend":
                self.assertEqual(hobb.location, road)
                self.assertFalse(self.vow("Ysmay").engaged, "Hobb rode off")
        self.assertEqual(hobb.location, hall)
        self.assert_both_lit()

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
    def test_a_guest_is_lit_by_the_next_vow_when_the_first_is_refused(self) -> None:
        """Regression for #5794. The refused vow has more mates here, and the other one lights."""
        hobb = self.who("Hobb")
        role = self.vow("Hobb").covenant_role
        other_role = CovenantRoleFactory(name="Roadwarden", covenant_type=CovenantType.DURANCE)
        guest_vows = {}
        for title, held, mates in (
            ("The Second Oath", role, ("Corvin", "Ysmay")),
            ("The Third Oath", other_role, ("Corvin",)),
        ):
            covenant = CovenantFactory(name=title, covenant_type=CovenantType.DURANCE)
            rank = CovenantRankFactory(covenant=covenant, tier=1)
            guest_vows[title] = CharacterCovenantRoleFactory(
                character_sheet=hobb.sheet_data,
                covenant=covenant,
                covenant_role=held,
                rank=rank,
                standing=MembershipStanding.MINOR,
            )
            for name in mates:
                CharacterCovenantRoleFactory(
                    character_sheet=self.who(name).sheet_data,
                    covenant=covenant,
                    covenant_role=held,
                    rank=rank,
                )

        self.telnet(hobb, "say Good evening.")

        self.assertEqual(
            {title: (vow.engaged, vow.is_secondary) for title, vow in guest_vows.items()},
            {"The Second Oath": (False, False), "The Third Oath": (True, True)},
        )

    @tag("regression")
    def test_one_who_has_left_cannot_engage(self) -> None:
        """Regression for #5794. The vow ended with the membership, though mates stand here."""
        ended = self.vow("Dunmore")

        self.refused(self.page("Dunmore").post(f"{ROLES_URL}{ended.pk}/engage/"), MEMBERS_ONLY)

        self.assertFalse(self.vow("Dunmore").engaged)
        row = self.page("Dunmore").get(f"{ROLES_URL}{ended.pk}/").json()
        self.assertEqual((row["can_engage"], row["engage_blocked_reason"]), (False, MEMBERS_ONLY))

    def banner(self, role: CovenantRole, *names: str, **fields: Any) -> dict[str, Any]:
        """A battle covenant whose members all hold ``role``; the vow of each by name."""
        battle = {"battle_binding": BattleBinding.STANDING, "is_dormant": False, **fields}
        covenant = CovenantFactory(
            name="The Iron Banner", covenant_type=CovenantType.BATTLE, **battle
        )
        rank = CovenantRankFactory(covenant=covenant, tier=1)
        return {
            name: CharacterCovenantRoleFactory(
                character_sheet=self.who(name).sheet_data,
                covenant=covenant,
                covenant_role=role,
                rank=rank,
            )
            for name in names
        }

    @tag("regression")
    def test_a_dormant_banner_gives_one_reason(self) -> None:
        """Regression for #5794. The row, the request and the command say the same."""
        role = CovenantRoleFactory(name="Footman", covenant_type=CovenantType.BATTLE)
        vow = self.banner(role, "Hobb", is_dormant=True)["Hobb"]

        row = self.page("Hobb").get(f"{ROLES_URL}{vow.pk}/").json()
        self.assertEqual((row["can_engage"], row["engage_blocked_reason"]), (False, DORMANT))
        self.refused(self.page("Hobb").post(f"{ROLES_URL}{vow.pk}/engage/"), DORMANT)
        told = self.telnet(self.who("Hobb"), "covenant engage The Iron Banner")
        self.assertIn(DORMANT, told)

    @tag("regression")
    def test_a_second_supreme_commander_is_told_what_to_do(self) -> None:
        """Regression for #5794. The rule, and then what the player can do."""
        role = CovenantRoleFactory(
            name="Marshal", covenant_type=CovenantType.BATTLE, command_tier=CommandTier.SUPREME
        )
        self.banner(role, "Hobb", "Corvin")
        self.telnet(self.who("Hobb"), "covenant engage The Iron Banner")

        told = self.telnet(self.who("Corvin"), "covenant engage The Iron Banner")

        self.assertIn(ONE_COMMANDER, told)

    # -- what a vow gives, and when it goes --------------------------------------------

    def engaged_with_a_technique(self, vow: CharacterCovenantRole, name: str) -> Technique:
        """Give the vow's role a gift, and engage it from the page of ``name``."""
        gift = GiftFactory(name="Lamplight")
        technique = TechniqueFactory(name="Kindle", gift=gift)
        CovenantRoleGiftGrant.objects.create(covenant_role=vow.covenant_role, gift=gift)
        lit = self.page(name).post(f"{ROLES_URL}{vow.pk}/engage/")
        self.assertEqual(lit.status_code, HTTPStatus.OK, lit.content)
        self.assertTrue(self.knows(name, technique))
        return technique

    def knows(self, name: str, technique: Technique) -> bool:
        return CharacterTechnique.objects.filter(
            character_id=self.pks[name], technique=technique
        ).exists()

    @tag("regression")
    def test_leaving_takes_back_what_the_vow_gave(self) -> None:
        """Regression for #5794. A technique of the vow goes with the membership."""
        kindle = self.engaged_with_a_technique(self.vow("Hobb"), "Hobb")

        # Another vow of the same type puts this one out, and its technique goes with it.
        ferry = CovenantFactory(name="The Ferry Oath", covenant_type=CovenantType.DURANCE)
        role = CovenantRoleFactory(name="Ferryman", covenant_type=CovenantType.DURANCE)
        rank = CovenantRankFactory(covenant=ferry, tier=1)
        for name in ("Hobb", "Corvin"):
            CharacterCovenantRoleFactory(
                character_sheet=self.who(name).sheet_data,
                covenant=ferry,
                covenant_role=role,
                rank=rank,
            )
        other = ferry.memberships.get(character_sheet_id=self.pks["Hobb"])
        lit = self.page("Hobb").post(f"{ROLES_URL}{other.pk}/engage/")
        self.assertEqual(lit.status_code, HTTPStatus.OK, lit.content)
        self.assertFalse(self.vow("Hobb").engaged)
        self.assertFalse(self.knows("Hobb", kindle))
        self.page("Hobb").post(f"{ROLES_URL}{self.vow('Hobb').pk}/engage/")
        self.assertTrue(self.knows("Hobb", kindle))

        self.page("Hobb").post(f"{ROLES_URL}{self.vow('Hobb').pk}/leave/")

        self.assertIsNotNone(self.vow("Hobb").left_at)
        self.assertFalse(self.vow("Hobb").engaged)
        self.assertFalse(self.knows("Hobb", kindle))

    @tag("regression")
    def test_a_new_role_takes_back_what_the_old_one_gave(self) -> None:
        """Regression for #5794. Staff change the role, and the old role's technique goes."""
        kindle = self.engaged_with_a_technique(self.vow("Hobb"), "Hobb")
        role = CovenantRoleFactory(name="Wickkeeper", covenant_type=CovenantType.DURANCE)

        changed = self.staff_change("Hobb", covenant_role=role.pk)

        self.assertEqual(changed.status_code, HTTPStatus.OK, changed.content)
        self.assertEqual(self.vow("Hobb").covenant_role.name, "Wickkeeper")
        self.assertFalse(self.knows("Hobb", kindle))

    @tag("regression")
    def test_lowering_the_banners_takes_back_what_the_vow_gave(self) -> None:
        """Regression for #5794. Standing down ends the vow's technique for each member."""
        role = CovenantRoleFactory(name="Footman", covenant_type=CovenantType.BATTLE)
        vow = self.banner(role, "Hobb")["Hobb"]
        kindle = self.engaged_with_a_technique(vow, "Hobb")

        told = self.telnet(self.who("Hobb"), "covenant standdown The Iron Banner")

        self.assertIn("the covenant stands down", told)
        self.assertFalse(CharacterCovenantRole.objects.get(pk=vow.pk).engaged)
        self.assertFalse(self.knows("Hobb", kindle))

    @tag("regression")
    def test_the_end_of_a_campaign_takes_back_what_the_vow_gave(self) -> None:
        """Regression for #5794. The story ends, its covenant dissolves, and the technique goes."""
        story = StoryFactory()
        role = CovenantRoleFactory(name="Footman", covenant_type=CovenantType.BATTLE)
        campaign = {"battle_binding": BattleBinding.CAMPAIGN, "campaign_story": story}
        vow = self.banner(role, "Hobb", **campaign)["Hobb"]
        kindle = self.engaged_with_a_technique(vow, "Hobb")
        ravenna = self.make_player("Ravenna", room=self.who("Hobb").location)
        staff = self.account_of(ravenna)
        staff.is_staff = True
        staff.save(update_fields=["is_staff"])

        ended = self.web(ravenna, "complete_story", story_id=story.pk)

        self.assertTrue(ended.detail.success, ended.detail.message)
        self.assertIsNotNone(CharacterCovenantRole.objects.get(pk=vow.pk).left_at)
        self.assertFalse(self.knows("Hobb", kindle))

    @tag("regression")
    def test_a_second_champion_is_told_that_the_seat_is_taken(self) -> None:
        """Regression for #5794. The one other refusal that Engage meets is in words too."""
        champion = CovenantRoleFactory(
            name="Champion", covenant_type=CovenantType.BATTLE, is_champion_role=True
        )
        vows = self.banner(champion, "Hobb", "Corvin")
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
    def test_a_rank_name_that_is_taken_is_refused_in_words(self) -> None:
        """Regression for #5794. The page read "The fields covenant, name must make a unique
        set.", for a new rank and for a rename."""
        taken = {"name": ["A rank with this name already exists for this covenant."]}

        made = self.page("Ysmay").post(
            RANKS_URL, {"covenant": self.covenant_pk, "name": "Member", "tier": 4}, format="json"
        )
        renamed = self.page("Ysmay").patch(
            f"{RANKS_URL}{self.rank('Warden').pk}/", {"name": "Member"}, format="json"
        )

        for refused in (made, renamed):
            self.assertEqual((refused.status_code, refused.json()), (HTTPStatus.BAD_REQUEST, taken))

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
