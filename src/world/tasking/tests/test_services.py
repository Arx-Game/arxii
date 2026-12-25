"""Service tests for tasking assign/resolve (#2820 phase 1).

Checks are forced via world.checks.test_helpers.force_check_outcome — the
official seam — so no real trait data is needed.
"""

from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from world.assets.constants import AssetStatus
from world.assets.factories import NPCAssetFactory
from world.checks.test_helpers import force_check_outcome
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.tasking.constants import DISPATCH_MARGIN_STEP, TaskStatus
from world.tasking.exceptions import TaskAssignmentError, TaskResolutionError
from world.tasking.factories import OrgTaskFactory, TaskTemplateFactory
from world.tasking.services import assign_agent, resolve_task
from world.traits.factories import CheckOutcomeFactory


class TaskingServiceTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.org = OrganizationFactory()
        cls.template = TaskTemplateFactory(duration=timedelta(days=1))
        cls.task = OrgTaskFactory(template=cls.template, org=cls.org)
        cls.handler = cls.task.issued_by
        OrganizationMembershipFactory(organization=cls.org, persona=cls.handler)
        cls.asset = NPCAssetFactory(promoter_persona=cls.handler)
        cls.success = CheckOutcomeFactory(name="task success", success_level=2)


class AssignAgentTests(TaskingServiceTestBase):
    def test_assign_rolls_dispatch_and_sets_deadline(self):
        with force_check_outcome(self.success):
            fulfillment = assign_agent(self.task, self.asset, self.handler)

        self.assertEqual(fulfillment.handler_check_outcome, self.success)
        self.assertEqual(fulfillment.handler_margin, 2 * DISPATCH_MARGIN_STEP)
        self.task.refresh_from_db()
        self.assertEqual(self.task.status, TaskStatus.ASSIGNED)
        self.assertIsNotNone(self.task.deadline)
        self.assertGreater(self.task.deadline, timezone.now())

    def test_assign_rejects_non_member_handler(self):
        outsider_asset = NPCAssetFactory()
        outsider = outsider_asset.promoter_persona
        with self.assertRaises(TaskAssignmentError):
            assign_agent(self.task, outsider_asset, outsider)

    def test_assign_rejects_inactive_asset(self):
        """The board and the telnet line only find active agents, so neither reaches this."""
        self.asset.status = AssetStatus.COMPROMISED
        self.asset.save()
        with self.assertRaises(TaskAssignmentError):
            assign_agent(self.task, self.asset, self.handler)


class ResolveTaskTests(TaskingServiceTestBase):
    def test_second_resolve_is_rejected(self):
        """The game clock skips a settled job, so it never asks for it twice."""
        with force_check_outcome(self.success):
            assign_agent(self.task, self.asset, self.handler)
        with force_check_outcome(self.success):
            resolve_task(self.task)
        with self.assertRaises(TaskResolutionError):
            resolve_task(self.task)

    def test_resolve_requires_assigned_status(self):
        with self.assertRaises(TaskResolutionError):
            resolve_task(self.task)


class ResolveDueTasksTests(TaskingServiceTestBase):
    def test_cron_registered(self):
        from world.game_clock.task_registry import get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        register_all_tasks()
        keys = {t.task_key for t in get_registered_tasks()}
        self.assertIn("tasking.resolve_due_tasks", keys)
