"""Spy Job Kit payouts no job issued from the board can reach, and the seeds (#2833).

The rest are journeys: ``integration_tests/test_spy_jobs_journeys.py``."""

from datetime import timedelta

from django.test import TestCase, tag

from world.checks.test_helpers import force_check_outcome
from world.scenes.constants import PersonaType
from world.scenes.factories import PersonaFactory
from world.secrets.models import Secret
from world.societies.factories import OrganizationFactory, OrganizationMembershipFactory
from world.tasking.constants import TaskTargetKind
from world.tasking.factories import (
    OrgTaskFactory,
    TaskOutcomeRouteFactory,
    TaskTemplateFactory,
)
from world.tasking.services import assign_agent, resolve_task
from world.traits.factories import CheckOutcomeFactory


class SpyPayoutTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        from world.assets.factories import NPCAssetFactory

        cls.org = OrganizationFactory()
        cls.win = CheckOutcomeFactory(name="spy job win", success_level=2)
        cls.asset = NPCAssetFactory()
        cls.handler = cls.asset.promoter_persona
        OrganizationMembershipFactory(organization=cls.org, persona=cls.handler)

    def _resolve(self, template, **target_kwargs):
        task = OrgTaskFactory(
            template=template, org=self.org, issued_by=self.handler, **target_kwargs
        )
        with force_check_outcome(self.win):
            assign_agent(task, self.asset, self.handler)
        with force_check_outcome(self.win):
            fulfillment = resolve_task(task)
        task.refresh_from_db()
        return task, fulfillment


class ResiduePayoutTests(SpyPayoutTestBase):
    @tag("regression")
    def test_residue_is_about_the_face_that_ran_the_job(self):
        """Regression for #5403. A job run as the Grey Fox leaves a secret about the Grey Fox."""
        from world.assets.factories import NPCAssetFactory
        from world.scenes.services import create_persona

        sheet = self.handler.character_sheet
        # An established face: a mask may not join an organization, so cannot run its jobs.
        fox = create_persona(sheet, name="Grey Fox", persona_type=PersonaType.ESTABLISHED)
        OrganizationMembershipFactory(organization=self.org, persona=fox)
        asset = NPCAssetFactory(promoter_persona=fox)
        template = TaskTemplateFactory(
            duration=timedelta(days=1), target_kind=TaskTargetKind.PERSONA
        )
        TaskOutcomeRouteFactory(template=template, outcome_tier=self.win, incriminate_level=3)
        task = OrgTaskFactory(
            template=template, org=self.org, issued_by=fox, target_persona=PersonaFactory()
        )
        with force_check_outcome(self.win):
            assign_agent(task, asset, fox)
        with force_check_outcome(self.win):
            resolve_task(task)
        residue = Secret.objects.get(subject_sheet=sheet, level=3)
        self.assertEqual(residue.subject_persona, fox)
        self.assertEqual(residue.subject_name, "Grey Fox")


class SeedTests(TestCase):
    def test_seed_creates_templates_when_outcomes_exist(self):
        from world.checks.factories import CheckTypeFactory
        from world.seeds.spy_tasks import ensure_spy_task_templates
        from world.tasking.models import TaskTemplate

        CheckTypeFactory(name="Stealth")
        CheckOutcomeFactory(name="seed best", success_level=3)
        CheckOutcomeFactory(name="seed worst", success_level=-2)
        self.assertEqual(ensure_spy_task_templates(), 14)
        self.assertEqual(ensure_spy_task_templates(), 0)
        sabotage = TaskTemplate.objects.get(name="Sabotage the Works")
        self.assertEqual(sabotage.target_kind, TaskTargetKind.ROOM)
        self.assertIsNotNone(sabotage.consequence_pool)
        assay = TaskTemplate.objects.get(name="Assay Their Strength")
        self.assertEqual(assay.target_kind, TaskTargetKind.ORG)


class PredatorPayoutTests(SpyPayoutTestBase):
    """#3093 — scouting and sabotaging predator bands."""

    def _band(self, **kwargs):
        from world.predators.factories import PredatorBandFactory

        return PredatorBandFactory(**kwargs)

    def test_scout_reads_stage_and_strength(self):
        band = self._band(strength=80)
        template = TaskTemplateFactory(
            duration=timedelta(days=1), target_kind=TaskTargetKind.PREDATOR
        )
        TaskOutcomeRouteFactory(template=template, outcome_tier=self.win, scout_predator=True)
        _, fulfillment = self._resolve(template, target_band=band)
        self.assertIn("strength 80", fulfillment.report)
        self.assertIn("Rumors", fulfillment.report)

    def test_sabotage_burns_strength_and_knocks_down(self):
        from world.predators.constants import MenaceStage
        from world.predators.models import PredatorBand

        band = self._band(strength=100, stage=MenaceStage.RAIDS)
        template = TaskTemplateFactory(
            duration=timedelta(days=1), target_kind=TaskTargetKind.PREDATOR
        )
        TaskOutcomeRouteFactory(template=template, outcome_tier=self.win, sabotage_predator=True)
        _, fulfillment = self._resolve(template, target_band=band)
        refreshed = PredatorBand.objects.get(pk=band.pk)
        self.assertLess(refreshed.strength, 100)
        self.assertEqual(refreshed.stage, MenaceStage.ROBBERY)
        self.assertIn("reels", fulfillment.report)
