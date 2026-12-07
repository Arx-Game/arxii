"""Tests for fatigue periodic tasks: the regain every 8 in-character hours (#5381).

Ruling 56: "Every 8 in-character hours a character regains 30% of capacity." Ruling 55:
"The wipe of all fatigue at dawn is removed." These tests were the dawn reset's; each now
states the regain's rule for the same situation.

A character here has a stamina, a composure or a stability of 100, which is 10 points of
the stat and 100 capacity in that pool (10 capacity for each point), so 30 percent of
capacity is 30.
"""

from datetime import UTC, datetime, timedelta

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.fatigue.models import FatigueConfig, FatiguePool
from world.fatigue.services import get_or_create_fatigue_pool
from world.fatigue.tasks import fatigue_regain_task
from world.fatigue.tests import setup_stat
from world.game_clock.models import ScheduledTaskRecord
from world.game_clock.task_registry import (
    FrequencyType,
    clear_registry,
    get_registered_tasks,
    run_due_tasks,
)
from world.game_clock.tasks import register_all_tasks
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.factories import SceneFactory, SceneParticipationFactory
from world.traits.models import TraitCategory


def _create_character_with_account():
    """Create a CharacterSheet with a linked account via roster tenure.

    Returns (CharacterSheet, AccountDB).
    """
    sheet = CharacterSheetFactory()
    player_data = PlayerDataFactory()
    roster_entry = RosterEntryFactory(character_sheet__character=sheet.character)
    RosterTenureFactory(
        player_data=player_data,
        roster_entry=roster_entry,
    )
    return sheet, player_data.account


def _give_capacity_of_100(sheet) -> None:
    character = sheet.character
    setup_stat(character, "stamina", 100, TraitCategory.PHYSICAL)
    setup_stat(character, "composure", 100, TraitCategory.SOCIAL)
    setup_stat(character, "stability", 100, TraitCategory.MENTAL)


class FatigueRegainTaskTests(TestCase):
    """Tests for fatigue_regain_task."""

    def setUp(self):
        FatiguePool.flush_instance_cache()
        FatigueConfig.flush_instance_cache()
        self.addCleanup(FatigueConfig.flush_instance_cache)

    @classmethod
    def setUpTestData(cls):
        cls.sheet1, cls.account1 = _create_character_with_account()
        cls.sheet2, cls.account2 = _create_character_with_account()
        _give_capacity_of_100(cls.sheet1)
        _give_capacity_of_100(cls.sheet2)

    def test_every_character_regains_thirty_percent_of_capacity(self):
        """Each pool gets back 30 of its 100 capacity; nothing is wiped."""
        pool1 = get_or_create_fatigue_pool(self.sheet1)
        pool1.physical_current = 50
        pool1.mental_current = 90
        pool1.save()

        pool2 = get_or_create_fatigue_pool(self.sheet2)
        pool2.social_current = 45
        pool2.save()

        fatigue_regain_task()

        pool1.refresh_from_db()
        pool2.refresh_from_db()
        assert (pool1.physical_current, pool1.social_current, pool1.mental_current) == (20, 0, 60)
        assert pool2.social_current == 15

    def test_a_pool_never_goes_below_zero(self):
        """A pool holding less than the regain goes to 0 and no lower."""
        pool = get_or_create_fatigue_pool(self.sheet1)
        pool.physical_current = 12
        pool.save()

        fatigue_regain_task()

        pool.refresh_from_db()
        assert pool.physical_current == 0

    def test_a_second_regain_takes_thirty_more(self):
        """Two regains are 60 percent of capacity, not a wipe."""
        pool = get_or_create_fatigue_pool(self.sheet1)
        pool.physical_current = 100
        pool.save()

        fatigue_regain_task()
        fatigue_regain_task()

        pool.refresh_from_db()
        assert pool.physical_current == 40

    def test_a_character_in_an_active_scene_regains_too(self):
        """The dawn reset was put off for a character in a scene; the regain is not."""
        pool1 = get_or_create_fatigue_pool(self.sheet1)
        pool1.physical_current = 50
        pool1.save()

        pool2 = get_or_create_fatigue_pool(self.sheet2)
        pool2.social_current = 45
        pool2.save()

        # Put account1 in an active scene
        scene = SceneFactory(is_active=True)
        SceneParticipationFactory(scene=scene, account=self.account1)

        fatigue_regain_task()

        pool1.refresh_from_db()
        pool2.refresh_from_db()
        assert pool1.physical_current == 20
        assert pool2.social_current == 15

    def test_the_share_is_the_settings_row(self):
        """Staff retune the share of capacity in the one row."""
        FatigueConfig.objects.create(pk=1, regain_percent=50)
        pool = get_or_create_fatigue_pool(self.sheet1)
        pool.physical_current = 80
        pool.save()

        fatigue_regain_task()

        pool.refresh_from_db()
        assert pool.physical_current == 30

    def test_a_character_with_no_capacity_regains_nothing(self):
        """Thirty percent of no capacity is nothing: stats not set up, fatigue as it was."""
        sheet = CharacterSheetFactory()
        pool = get_or_create_fatigue_pool(sheet)
        pool.physical_current = 20
        pool.save()

        fatigue_regain_task()

        pool.refresh_from_db()
        assert pool.physical_current == 20

    def test_a_character_with_no_fatigue_row_gets_none(self):
        """The regain reads the rows that exist and makes none."""
        sheet = CharacterSheetFactory()

        fatigue_regain_task()

        assert not FatiguePool.objects.filter(character_sheet=sheet).exists()


class FatigueRegainScheduleTests(TestCase):
    """The regain is on the in-character clock, every 8 in-character hours.

    The old wipe ran every 8 real hours. ``run_due_tasks`` is given the in-character time
    a tick read; with none (no clock) an in-character task never runs.
    """

    START = datetime(1012, 3, 14, 6, 0, tzinfo=UTC)

    def setUp(self):
        FatiguePool.flush_instance_cache()
        clear_registry()
        self.addCleanup(clear_registry)
        register_all_tasks()
        # Every other task is switched off so a tick runs the regain alone.
        for task in get_registered_tasks():
            ScheduledTaskRecord.objects.create(
                task_key=task.task_key, enabled=task.task_key == "fatigue.regain"
            )
        self.sheet = CharacterSheetFactory()
        _give_capacity_of_100(self.sheet)
        self.pool = get_or_create_fatigue_pool(self.sheet)
        self.pool.physical_current = 100
        self.pool.save()

    def _physical(self) -> int:
        self.pool.refresh_from_db()
        return self.pool.physical_current

    def test_registered_on_the_in_character_clock_every_eight_hours(self):
        tasks = {task.task_key: task for task in get_registered_tasks()}

        assert "fatigue.dawn_reset" not in tasks
        regain = tasks["fatigue.regain"]
        assert regain.frequency_type == FrequencyType.IC
        assert regain.interval == timedelta(hours=8)
        assert regain.callable is fatigue_regain_task

    def test_regains_once_eight_in_character_hours_have_passed(self):
        assert run_due_tasks(ic_now=self.START) == ["fatigue.regain"]
        assert self._physical() == 70

        # Seven hours and fifty-nine minutes later: not yet.
        assert run_due_tasks(ic_now=self.START + timedelta(hours=7, minutes=59)) == []
        assert self._physical() == 70

        assert run_due_tasks(ic_now=self.START + timedelta(hours=8)) == ["fatigue.regain"]
        assert self._physical() == 40

    def test_no_regain_while_there_is_no_in_character_time(self):
        """A game with no clock gives a tick no in-character time."""
        assert run_due_tasks() == []
        assert self._physical() == 100

    def test_a_stopped_clock_regains_nothing_more(self):
        """A paused clock reads the same in-character time at every tick."""
        run_due_tasks(ic_now=self.START)

        assert run_due_tasks(ic_now=self.START) == []
        assert self._physical() == 70

    def test_a_long_jump_forward_is_one_regain(self):
        """A month passing between two ticks runs the task once, not once for each 8 hours."""
        run_due_tasks(ic_now=self.START)

        assert run_due_tasks(ic_now=self.START + timedelta(days=30)) == ["fatigue.regain"]
        assert self._physical() == 40
