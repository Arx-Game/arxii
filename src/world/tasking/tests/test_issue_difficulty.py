"""The steward's check sets a PC run's difficulty at issue (#696 gap 8)."""

from unittest.mock import patch

from django.test import TestCase

from world.areas.factories import AreaFactory
from world.checks.services import difficulty_points, difficulty_step_points
from world.checks.test_helpers import force_check_outcome
from world.scenes.factories import PersonaFactory
from world.societies.factories import OrganizationFactory
from world.societies.houses.services import create_domain
from world.tasking.constants import TaskTargetKind
from world.tasking.factories import TaskTemplateFactory
from world.tasking.models import OrgTask
from world.tasking.services import assign_agent, create_task, task_difficulty
from world.traits.factories import CheckOutcomeFactory, ensure_level_ladder


def _briefed(base: int, level: int) -> int:
    """``base`` eased by a two-level success: six tenths of a level each, no floor (#5405)."""
    return base - difficulty_step_points(12, level)


class IssueDifficultyTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.org = OrganizationFactory()
        ensure_level_ladder()
        cls.template = TaskTemplateFactory(check_difficulty_level=2)
        cls.steward = PersonaFactory()
        cls.good = CheckOutcomeFactory(name="issue good", success_level=2)
        cls.botch = CheckOutcomeFactory(name="issue botch", success_level=-20)

    def test_difficulty_is_local_order_shifted_by_the_stewards_check(self) -> None:
        with force_check_outcome(self.good) as capture:
            task = create_task(self.template, self.org, self.steward)

        base = difficulty_points(2)  # the template's level, no word on top
        self.assertEqual(capture.check_type, self.template.check_type)
        self.assertEqual(capture.target_difficulty, base)  # no target: a quiet area
        self.assertEqual(task.derived_difficulty, _briefed(base, 2))

    def test_no_difficulty_word_bounds_a_botched_briefing(self) -> None:
        with force_check_outcome(self.botch):
            task = create_task(self.template, self.org, self.steward)

        # Twenty levels of botch, six tenths each, all of it kept.
        self.assertEqual(
            task.derived_difficulty, difficulty_points(2) - difficulty_step_points(-120, 2)
        )

    def test_domain_target_reads_the_domains_area(self) -> None:
        area = AreaFactory(name="taxed-march")
        domain = create_domain(area=area, name="Taxed March", owner_org=self.org)
        template = TaskTemplateFactory(target_kind=TaskTargetKind.DOMAIN)

        with (
            patch("world.locations.services.area_order_pressure", return_value=5) as derive,
            force_check_outcome(self.good),
        ):
            task = create_task(template, self.org, self.steward, target_domain=domain)

        # A template at level 0 reads as level 1, and each point of crime is a tenth of a level.
        derive.assert_called_once_with(area)
        base = difficulty_points(1) + difficulty_step_points(5, 1)
        self.assertEqual(task.derived_difficulty, _briefed(base, 1))

    def test_npc_dispatch_rolls_at_the_derived_difficulty(self) -> None:
        from world.assets.factories import NPCAssetFactory
        from world.societies.factories import OrganizationMembershipFactory

        OrganizationMembershipFactory(organization=self.org, persona=self.steward)
        with force_check_outcome(self.good):
            task = create_task(self.template, self.org, self.steward)
        self.assertEqual(task_difficulty(task), task.derived_difficulty)

        asset = NPCAssetFactory(promoter_persona=self.steward)
        with force_check_outcome(self.good) as capture:
            assign_agent(task, asset, self.steward)

        self.assertEqual(capture.target_difficulty, task.derived_difficulty)

    def test_task_difficulty_falls_back_to_the_template(self) -> None:
        task = OrgTask(template=self.template, org=self.org, issued_by=self.steward)
        self.assertEqual(task_difficulty(task), 26)  # level 2's baseline

    def test_the_roll_itself_is_not_stored(self) -> None:
        with force_check_outcome(self.good):
            task = create_task(self.template, self.org, self.steward)

        stored = {f.name for f in OrgTask._meta.get_fields()}
        self.assertIn("derived_difficulty", stored)
        self.assertFalse({"issue_check_outcome", "issue_margin"} & stored)
        task.refresh_from_db()
        self.assertEqual(task.derived_difficulty, _briefed(difficulty_points(2), 2))
