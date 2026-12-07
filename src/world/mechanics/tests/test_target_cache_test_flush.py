"""The ModifierTarget lookup maps are emptied between tests."""

from django.test import TestCase, tag

from core.testing import flush_test_caches
from world.classes.factories import AspectFactory
from world.mechanics.models import ModifierTarget
from world.mechanics.services import ensure_aspect_target


class TargetMapsAreFlushedBetweenTests(TestCase):
    @tag("regression")
    def test_the_flush_after_each_test_forgets_the_aspect_targets(self) -> None:
        """Regression for #5473.

        The maps live on the class, so a test database's rollback never empties them.
        A test that made an aspect target handed it to every later test in the process,
        and a query-count journey counted three extra reads per Aspect in some shards.
        """
        ModifierTarget.clear_trait_cache()
        ensure_aspect_target(AspectFactory(name="Warfare"))
        self.assertTrue(ModifierTarget.aspect_targets_exist())

        flush_test_caches()

        self.assertFalse(ModifierTarget._trait_cache_built)
        self.assertEqual(ModifierTarget._aspect_to_target_map, {})
