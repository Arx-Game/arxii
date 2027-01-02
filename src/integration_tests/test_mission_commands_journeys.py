"""Journeys for the ``mission`` command's forms (#1349, #5350).

``mission resolve``, ``pick``, ``vote``, ``invite`` and the rest are typed in their own
journeys (``test_granting_and_staging_journeys``, ``test_mission_option_results_journeys``,
``test_trials_journeys``). This one types the lines they do not: the journal under both its
spellings, a mission or invite number that is not the player's, the notice board, the
opportunities listing, abandoning a run, and the usage lines a line that fits no form gets.
"""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import MagicMock, patch

from django.db import connection
from django.test import tag
from django.test.utils import CaptureQueriesContext
from evennia.utils.ansi import strip_ansi

from evennia_extensions.factories import ObjectDBFactory, RoomProfileFactory
from integration_tests.harness import JourneyCase
from world.areas.factories import AreaFactory
from world.missions.constants import (
    DeedRewardKind,
    DeedRewardSink,
    GiverKind,
    MissionStatus,
    MissionVisibility,
)
from world.missions.factories import (
    MissionDeedRecordFactory,
    MissionDeedRewardLineFactory,
    MissionGiverFactory,
    MissionNodeFactory,
    MissionTemplateFactory,
)
from world.missions.models import MissionInstance, MissionTemplate
from world.missions.services.run import staff_assign_mission
from world.npc_services.constants import OfferKind
from world.npc_services.factories import (
    FunctionaryFactory,
    MissionOfferDetailsFactory,
    NPCRoleFactory,
    NPCServiceOfferFactory,
)
from world.npc_services.models import NPCRole
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory


class ThePlayersMissions(JourneyCase):
    def setUp(self) -> None:
        super().setUp()
        square = self.make_room("The Square")
        self.ysmay = self.make_player("Ysmay", room=square)
        self.hobb = self.make_player("Hobb", room=square)
        template = MissionTemplateFactory(name="Carry a letter")
        MissionNodeFactory(template=template, key="entry", is_entry=True)
        self.run = staff_assign_mission(template, self.ysmay)

    @staticmethod
    def offer_work(role: NPCRole, label: str, visibility: str = MissionVisibility.OPEN) -> None:
        template = MissionTemplateFactory(name=label, visibility=visibility)
        MissionNodeFactory(template=template, key="entry", is_entry=True)
        offer = NPCServiceOfferFactory(role=role, kind=OfferKind.MISSION, label=label)
        MissionOfferDetailsFactory(offer=offer, mission_template=template)

    def test_the_journal_lists_the_run_bare_and_as_list(self) -> None:
        for line in ("mission", "mission list"):
            told = self.telnet(self.ysmay, line)
            self.assertIn(f"[#{self.run.pk}] Carry a letter", told)
        self.assertIn("(none)", self.telnet(self.hobb, "mission"))

    def test_a_mission_that_is_not_hers_reads_as_one_nobody_runs(self) -> None:
        mine = self.telnet(self.ysmay, f"mission beat {self.run.pk}")
        self.assertIn("Carry a letter", mine)
        unknown = self.telnet(self.hobb, f"mission beat {self.run.pk}")
        self.assertEqual(unknown, f"'{self.run.pk}' not found.")
        self.assertEqual(self.telnet(self.hobb, "mission beat 999999"), "'999999' not found.")

    def test_a_run_is_abandoned_by_its_holder(self) -> None:
        self.assertIn("not found", self.telnet(self.hobb, f"mission abandon {self.run.pk}"))
        told = self.telnet(self.ysmay, f"mission abandon {self.run.pk}")
        self.assertIn(f"You abandon Carry a letter (#{self.run.pk}).", told)
        self.assertEqual(
            MissionInstance.objects.get(pk=self.run.pk).status, MissionStatus.ABANDONED
        )

    def test_there_is_no_notice_board_in_a_plain_room(self) -> None:
        self.assertIn("There is no notice board here.", self.telnet(self.ysmay, "mission take 1"))

    def test_the_opportunities_listing_answers_when_nothing_is_on_offer(self) -> None:
        told = self.telnet(self.hobb, "mission opportunities")
        self.assertIn("Opportunities", told)

    @tag("regression")
    def test_a_member_reads_the_work_her_house_offers_and_no_other(self) -> None:
        """Regression for the listing that failed for every member of an organization."""
        house = OrganizationFactory(name="House Tarn")
        OrganizationMembershipFactory(
            persona=self.hobb.character_sheet.primary_persona, organization=house
        )
        steward = NPCRoleFactory(name="The Steward", faction_affiliation=house)
        self.offer_work(steward, "Count the silver")
        self.offer_work(steward, "Bury the ledger", MissionVisibility.RESTRICTED)

        told = self.telnet(self.hobb, "mission opportunities")
        self.assertIn("Count the silver - Seek out The Steward (House Tarn)", told)
        self.assertNotIn("Bury the ledger", told)

        page = self.api_as(self.hobb).get("/api/missions/journal/opportunities/")
        self.assertEqual(page.status_code, 200, page.content)
        work = [row["name"] for row in page.json()["your_organizations"]]
        self.assertEqual(work, ["Count the silver"])

    @tag("regression")
    def test_more_stewards_cost_the_listing_no_more_reads(self) -> None:
        """Regression for the listing asking the database again for every NPC of the house."""
        house = OrganizationFactory(name="House Tarn")
        OrganizationMembershipFactory(
            persona=self.hobb.character_sheet.primary_persona, organization=house
        )
        client = self.api_as(self.hobb)

        def reads(names: tuple[str, ...]) -> int:
            for name in names:
                role = NPCRoleFactory(name=name, faction_affiliation=house)
                self.offer_work(role, f"Work for {name}")
            client.get("/api/missions/journal/opportunities/")
            with CaptureQueriesContext(connection) as asked:
                page = client.get("/api/missions/journal/opportunities/")
            self.assertIn(f"Work for {names[-1]}", str(page.json()["your_organizations"]))
            return len(asked)

        one = reads(("Ada",))
        self.assertEqual(reads(("Bram", "Cole", "Dane")), one)

    @tag("regression")
    def test_a_run_that_is_over_names_who_pays_and_the_report_says_how_much(self) -> None:
        """Regression for #6119: nothing said who takes the report or what it paid."""
        clerk = FunctionaryFactory(
            role=NPCRoleFactory(name="Clerk"),
            name_override="Old Marta",
            room=self.ysmay.location.room_profile,
        )
        FunctionaryFactory(
            role=clerk.role,
            name_override="Old Ned",
            room=RoomProfileFactory(objectdb__db_key="The Unfinished Hall", published_at=None),
        )
        self.run.template.report_to_role = clerk.role
        self.run.template.save()
        MissionDeedRewardLineFactory(
            deed=MissionDeedRecordFactory(instance=self.run, actor=self.ysmay.sheet_data),
            recipient=self.ysmay.sheet_data,
            kind=DeedRewardKind.IMMEDIATE,
            sink=DeedRewardSink.MONEY,
            amount=25,
        )
        client = self.api_as(self.ysmay)

        def report_to() -> list[str]:
            return client.get("/api/missions/journal/").json()["results"][0]["report_to"]

        self.assertEqual(report_to(), [])
        self.run.status = MissionStatus.RESOLVED
        self.run.save()
        self.assertEqual(report_to(), ["Old Marta in The Square"])

        paid = client.post(
            f"/api/missions/journal/{self.run.pk}/report/", {"style": "accurate"}, format="json"
        )
        self.assertEqual(paid.status_code, 200, paid.content)
        self.assertEqual(paid.json()["money"], 25)

    @tag("regression")
    def test_the_command_line_names_who_pays_and_how_much(self) -> None:
        """Regression for #6284. Only the browser said who pays a run that is over."""
        clerk = FunctionaryFactory(
            role=NPCRoleFactory(name="Clerk"),
            name_override="Old Marta",
            room=self.ysmay.location.room_profile,
        )
        self.run.template.report_to_role = clerk.role
        self.run.template.save()
        MissionDeedRewardLineFactory(
            deed=MissionDeedRecordFactory(instance=self.run, actor=self.ysmay.sheet_data),
            recipient=self.ysmay.sheet_data,
            kind=DeedRewardKind.IMMEDIATE,
            sink=DeedRewardSink.MONEY,
            amount=25,
        )
        self.assertNotIn("report to", self.telnet(self.ysmay, "mission"))
        self.run.status = MissionStatus.RESOLVED
        self.run.save()
        listed = strip_ansi(self.telnet(self.ysmay, "mission"))
        self.assertIn(
            f"report to Old Marta in The Square and type 'mission report {self.run.pk} "
            "style=<humble|accurate|mostly_accurate|embellished>'",
            listed,
        )
        told = self.telnet(self.ysmay, f"mission report {self.run.pk} style=accurate")
        self.assertIn("You are paid 2s 5c.", told)

    @tag("regression")
    def test_a_mission_that_waits_for_its_report_is_not_offered_again(self) -> None:
        """Regression for #6245: work that pays once could be taken again before its report."""
        clerk = NPCRoleFactory(name="Clerk")
        FunctionaryFactory(role=clerk, room=self.hobb.location.room_profile)
        self.offer_work(clerk, "Sweep the square")
        self.offer_work(clerk, "Once only", MissionVisibility.RESTRICTED)
        once = MissionTemplate.objects.get(name="Once only")
        done = {"leaf": "has_completed_mission", "params": {"template_id": once.pk}}
        once.availability_rule = {"op": "NOT", "of": [done]}
        once.cooldown = timedelta(0)
        once.save()
        client = self.api_as(self.hobb)
        talk = "/api/npc-services/interactions/"
        baker = NPCRoleFactory(name="Baker")
        FunctionaryFactory(role=baker, room=self.hobb.location.room_profile)
        MissionOfferDetailsFactory(
            offer=NPCServiceOfferFactory(role=baker, kind=OfferKind.MISSION, label="Once only"),
            mission_template=once,
        )

        def offered(role: NPCRole = clerk) -> dict[str, int]:
            """What the NPC offers when Hobb comes to talk."""
            met = client.post(f"{talk}start/", {"role_id": role.pk}, format="json")
            self.assertEqual(met.status_code, 201, met.content)
            return {offer["label"]: offer["id"] for offer in met.json()["available_offers"]}

        first = offered()
        self.assertCountEqual(first, ["Sweep the square", "Once only"])
        taken = client.post(f"{talk}resolve/", {"offer_id": first["Once only"]}, format="json")
        self.assertEqual(taken.status_code, 200, taken.content)
        self.assertEqual(list(offered(baker)), [])
        run = MissionInstance.objects.get(template=once)
        run.status = MissionStatus.RESOLVED
        run.save()

        self.assertEqual(list(offered()), ["Sweep the square"])
        paid = client.post(
            f"/api/missions/journal/{run.pk}/report/", {"style": "accurate"}, format="json"
        )
        self.assertEqual(paid.status_code, 200, paid.content)
        self.assertEqual(list(offered()), ["Sweep the square"])

    @tag("regression")
    def test_a_place_that_gave_her_its_mission_is_no_opportunity(self) -> None:
        """Regression for #6119: the page listed a place with nothing left to give, under the
        name staff gave its row."""
        square, alley = self.ysmay.location, self.make_room("The Alley")
        area = AreaFactory()
        for room in (square, alley):
            room.room_profile.area = area
            room.room_profile.save()
        template = MissionTemplateFactory(name="A Cry", cooldown=timedelta(days=1))
        MissionNodeFactory(template=template, key="entry", is_entry=True)
        mill = self.make_room("The Mill")
        mill.room_profile.area = area
        mill.room_profile.save()
        other = MissionTemplateFactory(name="A Creak")
        MissionNodeFactory(template=other, key="entry", is_entry=True)
        MissionGiverFactory(
            name="Mill Row", giver_kind=GiverKind.ROOM_TRIGGER, target=mill
        ).templates.add(other)
        MissionGiverFactory(
            name="Staff Row", giver_kind=GiverKind.ROOM_TRIGGER, target=alley
        ).templates.add(template)

        def nearby() -> list[dict]:
            page = self.api_as(self.hobb).get("/api/missions/journal/opportunities/")
            return page.json()["nearby"]

        rows = nearby()
        self.assertCountEqual([row["pointer"] for row in rows], ["At: The Alley", "At: The Mill"])
        self.assertNotIn("Staff Row", str(rows))

        # While she holds the alley's mission, no other place gives her one either.
        self.hobb.move_to(alley, quiet=True)
        self.assertEqual(nearby(), [])

    @tag("regression")
    def test_the_board_in_this_room_is_listed_once(self) -> None:
        """Regression for #6119: its postings were listed under Here and again under Nearby."""
        square = self.hobb.location
        square.room_profile.area = AreaFactory()
        square.room_profile.save()
        template = MissionTemplateFactory(name="Find the cat", visibility=MissionVisibility.OPEN)
        MissionNodeFactory(template=template, key="entry", is_entry=True)
        board = ObjectDBFactory(db_key="a chalk board", location=square)
        MissionGiverFactory(giver_kind=GiverKind.BOARD, target=board).templates.add(template)

        page = self.api_as(self.hobb).get("/api/missions/journal/opportunities/").json()
        self.assertEqual([row["pointer"] for row in page["here"]], ["At: a chalk board"])
        self.assertEqual(page["nearby"], [])
        told = self.telnet(self.hobb, "mission opportunities")
        self.assertEqual(told.count("At: a chalk board"), 1, told)

    def test_a_line_that_fits_no_form_shows_the_usage(self) -> None:
        for line, expected in (
            ("mission frobnicate", "mission resolve <mission>"),
            ("mission resolve", "mission resolve <mission>"),
            (f"mission resolve {self.run.pk}", "'option' must be a whole number of 1 or more."),
        ):
            self.assertIn(expected, self.telnet(self.ysmay, line))

    def test_a_report_style_off_the_list_is_refused_with_the_list(self) -> None:
        told = self.telnet(self.ysmay, f"mission report {self.run.pk} style=boastful")
        self.assertIn("'style' must be one of: ", told)
        self.assertIn("embellished", told)

    def test_help_prints_the_generated_usage(self) -> None:
        session = MagicMock(protocol_key="telnet")
        session.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 100}}
        with patch.object(self.ysmay.sessions, "get", return_value=[session]):
            told = self.telnet(self.ysmay, "help mission")
        self.assertIn("mission invite <target> to <mission>", told)
        self.assertIn("mission tale <mission>=<tale>", told)
