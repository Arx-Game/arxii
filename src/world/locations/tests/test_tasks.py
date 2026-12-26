"""Tests for the location periodic task wiring."""

from __future__ import annotations

from datetime import timedelta

from django.test import TestCase

from world.game_clock.task_registry import get_registered_tasks
from world.game_clock.tasks import register_all_tasks
from world.locations.tasks import decayed_modifier_cleanup_task


class TaskRegistrationTests(TestCase):
    def test_cleanup_task_is_registered(self) -> None:
        register_all_tasks()
        tasks = {t.task_key: t for t in get_registered_tasks()}
        cleanup = tasks.get("locations.decayed_modifier_cleanup")
        self.assertIsNotNone(cleanup, "decayed_modifier_cleanup not registered")
        self.assertEqual(cleanup.interval, timedelta(hours=24))
        self.assertIs(cleanup.callable, decayed_modifier_cleanup_task)
