"""Tests for the training allocation system."""

from django.db import IntegrityError
from django.test import TestCase

from world.action_points.models import ActionPointPool
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.factories import RosterEntryFactory
from world.scenes.factories import PersonaFactory
from world.skills.factories import (
    SkillFactory,
    SpecializationFactory,
)
from world.skills.models import (
    TrainingAllocation,
)
from world.skills.services import (
    process_weekly_training,
    run_weekly_skill_cron,
)


class ProcessWeeklyTrainingTests(TestCase):
    """Tests for process_weekly_training cron function."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.student_identity = CharacterSheetFactory()
        cls.student = cls.student_identity.character
        RosterEntryFactory(character_sheet__character=cls.student)
        cls.skill = SkillFactory()

    def test_logs_warning_on_missing_ap_pool(self) -> None:
        """Logs a warning when character has no AP pool."""
        TrainingAllocation.objects.create(
            character=self.student_identity,
            skill=self.skill,
            ap_amount=10,
        )
        with self.assertLogs("world.skills.services", level="WARNING") as cm:
            process_weekly_training()
        self.assertTrue(any("No AP pool" in msg for msg in cm.output))

    def test_logs_warning_on_insufficient_ap(self) -> None:
        """Logs a warning when AP pool has insufficient points."""
        pool, _ = ActionPointPool.objects.get_or_create(
            character=self.student.sheet_data,
            defaults={"current": 0, "maximum": 200},
        )
        pool.current = 0
        pool.save()
        TrainingAllocation.objects.create(
            character=self.student_identity,
            skill=self.skill,
            ap_amount=10,
        )
        with self.assertLogs("world.skills.services", level="WARNING") as cm:
            process_weekly_training()
        self.assertTrue(any("Insufficient AP" in msg for msg in cm.output))


class SkillCronRegistrationTests(TestCase):
    """Registration test for the weekly skill-training cron task."""

    def test_run_weekly_skill_cron_is_registered(self) -> None:
        """run_weekly_skill_cron is registered with the game-clock scheduler."""
        from world.game_clock.task_registry import clear_registry, get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        clear_registry()
        register_all_tasks()
        tasks = get_registered_tasks()
        task_map = {task.task_key: task for task in tasks}

        self.assertIn("skills.weekly_training", task_map)
        self.assertIs(task_map["skills.weekly_training"].callable, run_weekly_skill_cron)


class TrainingAllocationModelTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.identity = CharacterSheetFactory()
        cls.character = cls.identity.character
        cls.skill = SkillFactory()
        cls.specialization = SpecializationFactory(parent_skill=cls.skill)
        cls.mentor = PersonaFactory()

    def test_unique_skill_per_character(self) -> None:
        """Cannot create two allocations for same skill+character."""
        TrainingAllocation.objects.create(
            character=self.identity,
            skill=self.skill,
            ap_amount=10,
        )
        with self.assertRaises(IntegrityError):
            TrainingAllocation.objects.create(
                character=self.identity,
                skill=self.skill,
                ap_amount=5,
            )

    def test_unique_specialization_per_character(self) -> None:
        """Cannot create two allocations for same specialization+character."""
        TrainingAllocation.objects.create(
            character=self.identity,
            specialization=self.specialization,
            ap_amount=10,
        )
        with self.assertRaises(IntegrityError):
            TrainingAllocation.objects.create(
                character=self.identity,
                specialization=self.specialization,
                ap_amount=5,
            )

    def test_rejects_both_skill_and_specialization(self) -> None:
        """Cannot set both skill and specialization."""
        with self.assertRaises(IntegrityError):
            TrainingAllocation.objects.create(
                character=self.identity,
                skill=self.skill,
                specialization=self.specialization,
                ap_amount=10,
            )

    def test_rejects_neither_skill_nor_specialization(self) -> None:
        """Must set either skill or specialization."""
        with self.assertRaises(IntegrityError):
            TrainingAllocation.objects.create(
                character=self.identity,
                ap_amount=10,
            )
