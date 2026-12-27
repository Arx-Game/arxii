"""Journeys for the rule staff put on an organization's task.

``TaskTemplate.eligibility_rule`` says who may issue a task and who may take one. Ysmay leads
the Ledger. Merrin belongs to it and runs an agent of their own. The rule here asks for the
distinction the Ledger's sworn carry. The dispatch and the errand are the two ways to take a
task.
"""

from __future__ import annotations

from typing import Any

from django.test import tag

from evennia_extensions.factories import AccountFactory
from integration_tests.harness import JourneyCase
from world.assets.factories import NPCAssetFactory
from world.distinctions.factories import CharacterDistinctionFactory, DistinctionFactory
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
