"""Journeys for the rule staff put on an organization's task.

``TaskTemplate.eligibility_rule`` says who may issue a task and who may take one. Ysmay leads
the Ledger. Merrin belongs to it and runs an agent of their own. The rule here asks for the
distinction the Ledger's sworn carry. The dispatch and the errand are the two ways to take a
task.
"""

from __future__ import annotations

from typing import Any

from django.test import tag
from django.urls import reverse

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import AdminJourneyCase, JourneyCase
from world.assets.factories import NPCAssetFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
from world.distinctions.models import CharacterDistinction
from world.missions.factories import MissionNodeFactory, MissionTemplateFactory
from world.scenes.factories import PersonaFactory
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.tasking.factories import TaskTemplateFactory
from world.tasking.models import OrgTask, TaskFulfillment, TaskTemplate
from world.traits.factories import CheckOutcomeFactory

NOT_ELIGIBLE = "You do not meet the requirements for this task."
SWORN = {"leaf": "has_distinction", "params": {"slug": "sworn"}}
BOARD = "/api/tasking/tasks/"
ISSUE = "network issue Errand org=The Ledger"


@tag("regression")
class ATaskHasARule(JourneyCase):
    """Regression for #5990. The rule on a task is applied to who issues it and who takes it."""

    def setUp(self) -> None:
        super().setUp()
        office = self.make_room("The Counting House")
        self.ysmay = self.make_player("Ysmay", room=office)
        self.merrin = self.make_player("Merrin", room=office)
        self.ledger = OrganizationFactory(name="The Ledger")
        for who, rank in ((self.ysmay, 1), (self.merrin, 3)):
            OrganizationMembershipFactory(
                organization=self.ledger, persona=self.persona(who), rank=rank
            )
        self.wren = NPCAssetFactory(
            promoter_persona=self.persona(self.merrin), asset_persona=PersonaFactory(name="Wren")
        )
        errand = MissionTemplateFactory()
        MissionNodeFactory(template=errand, is_entry=True)
        self.errand = TaskTemplateFactory(
            name="Errand", eligibility_rule=SWORN, mission_template=errand
        )
        self.open_errand = TaskTemplateFactory(name="Open Errand", mission_template=errand)
        self.sworn = DistinctionFactory(slug="sworn")
        CheckOutcomeFactory(name="Success", success_level=1)

    @staticmethod
    def persona(character: Any) -> Any:
        return character.sheet_data.primary_persona

    def swear(self, character: Any) -> None:
        CharacterDistinctionFactory(character=character.sheet_data, distinction=self.sworn)

    def issued_task(self) -> int:
        self.swear(self.ysmay)
        self.telnet(self.ysmay, ISSUE)
        return OrgTask.objects.get().pk

    def test_who_may_not_issue_it_is_told_so_and_nothing_is_issued(self) -> None:
        self.assertIn(NOT_ELIGIBLE, self.telnet(self.ysmay, ISSUE))
        answer = self.api_as(self.ysmay).post(
            BOARD, {"template": self.errand.pk, "org": self.ledger.pk}, format="json"
        )
        self.assertEqual((answer.status_code, answer.data), (400, {"detail": NOT_ELIGIBLE}))
        self.assertFalse(OrgTask.objects.exists())

        self.swear(self.ysmay)
        self.assertIn("issued: Errand.", self.telnet(self.ysmay, ISSUE))

    def test_who_may_not_take_it_can_neither_run_it_nor_send_an_agent(self) -> None:
        task = self.issued_task()

        self.assertIn(NOT_ELIGIBLE, self.telnet(self.merrin, f"network accept {task}"))
        self.assertIn(NOT_ELIGIBLE, self.telnet(self.merrin, f"network assign {task}=Wren"))
        client = self.api_as(self.merrin)
        for path, body in (("accept", {}), ("assign", {"npc_asset": self.wren.pk})):
            answer = client.post(f"{BOARD}{task}/{path}/", body, format="json")
            self.assertEqual((answer.status_code, answer.data), (400, {"detail": NOT_ELIGIBLE}))
        self.assertFalse(TaskFulfillment.objects.exists())

        self.swear(self.merrin)
        self.assertIn("slips away", self.telnet(self.merrin, f"network assign {task}=Wren"))

    def test_who_meets_it_runs_the_task_and_an_empty_rule_stops_nobody(self) -> None:
        task = self.issued_task()
        self.swear(self.merrin)
        self.assertIn("yourself", self.telnet(self.merrin, f"network accept {task}"))

        self.assertIn(
            "issued: Open Errand.",
            self.telnet(self.ysmay, "network issue Open Errand org=The Ledger"),
        )

    def board(self, character: Any) -> list[int]:
        return [row["id"] for row in self.api_as(character).get(BOARD).data["results"]]

    def test_an_open_task_is_left_off_the_board_of_who_may_not_take_it(self) -> None:
        task = self.issued_task()

        self.assertNotIn("Errand", self.telnet(self.merrin, "network"))
        self.assertEqual(self.board(self.merrin), [])
        self.assertEqual(self.api_as(self.merrin).get(f"{BOARD}{task}/").status_code, 404)
        # The one who issued it follows it, though no longer able to take it.
        CharacterDistinction.objects.get(character=self.ysmay.sheet_data).delete()
        self.assertIn("Errand", self.telnet(self.ysmay, "network"))
        self.assertEqual(self.board(self.ysmay), [task])

        # So does whoever leads the organization above, and nobody there issued it.
        crown = OrganizationFactory(name="The Crown")
        vell = self.make_player("Vell", room=self.ysmay.location)
        OrganizationMembershipFactory(organization=crown, persona=self.persona(vell), rank=1)
        self.ledger.parent_org = crown
        self.ledger.save(update_fields=["parent_org"])
        self.assertEqual(self.board(vell), [task])

        self.swear(self.merrin)
        self.assertEqual(self.board(self.merrin), [task])
        self.telnet(self.merrin, f"network accept {task}")
        CharacterDistinction.objects.get(character=self.merrin.sheet_data).delete()
        self.assertIn("Errand", self.telnet(self.merrin, "network"))

    def test_a_saved_rule_nobody_can_read_lets_nobody_through(self) -> None:
        task = self.issued_task()
        self.swear(self.merrin)
        self.errand.eligibility_rule = {"leaf": "is_sworn"}
        self.errand.save(update_fields=["eligibility_rule"])

        self.assertIn(NOT_ELIGIBLE, self.telnet(self.ysmay, ISSUE))
        self.assertIn(NOT_ELIGIBLE, self.telnet(self.merrin, f"network accept {task}"))
        self.assertIn("Your networks report nothing.", self.telnet(self.merrin, "network"))

    def test_a_task_staff_switched_off_is_not_issued(self) -> None:
        self.open_errand.is_active = False
        self.open_errand.save(update_fields=["is_active"])

        self.assertNotIn(
            "issued", self.telnet(self.ysmay, "network issue Open Errand org=The Ledger")
        )
        answer = self.api_as(self.ysmay).post(
            BOARD, {"template": self.open_errand.pk, "org": self.ledger.pk}, format="json"
        )
        self.assertEqual(answer.status_code, 400, answer.data)
        self.assertFalse(OrgTask.objects.exists())

    def test_staff_cannot_save_a_rule_nobody_can_read(self) -> None:
        staff = self.api(AccountFactory(is_staff=True))
        answer = staff.patch(
            f"/api/tasking/templates/{self.errand.pk}/",
            {"eligibility_rule": {"leaf": "is_sworn"}},
            format="json",
        )

        self.assertEqual(answer.status_code, 400, answer.data)
        self.assertIn("unknown leaf", str(answer.data["eligibility_rule"]))
        self.assertEqual(TaskTemplate.objects.get(pk=self.errand.pk).eligibility_rule, SWORN)


@tag("regression")
class StaffEditATaskInTheAdmin(AdminJourneyCase):
    """Regression for #5990. The admin refuses a rule the game cannot read."""

    def test_the_change_form_refuses_an_unknown_test(self) -> None:
        template = TaskTemplateFactory(name="Errand", eligibility_rule=SWORN)
        url = reverse("admin:arxii_tasktemplate_change", args=[template.pk])
        post = self.change_post(url)
        post["eligibility_rule"] = '{"leaf": "is_sworn"}'

        answer = self.client.post(url, post)

        self.assertContains(answer, "unknown leaf")
        self.assertEqual(TaskTemplate.objects.get(pk=template.pk).eligibility_rule, SWORN)
