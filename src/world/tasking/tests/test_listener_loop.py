"""The listener sweep is on the game clock (#2820). What a week brings is a journey:
``integration_tests/test_working_the_town_journeys.py`` (``RunningASpyNetwork``)."""

from django.test import TestCase


class ListenerSweepScheduleTests(TestCase):
    def test_cron_registered(self):
        from world.game_clock.task_registry import get_registered_tasks
        from world.game_clock.tasks import register_all_tasks

        register_all_tasks()
        keys = {t.task_key for t in get_registered_tasks()}
        self.assertIn("tasking.listener_sweep", keys)
