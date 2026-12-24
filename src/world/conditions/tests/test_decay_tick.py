"""The daily fade's queries do not grow with the number of conditions held (Scope 6 §5.4).

What fades, and by how much, is in
``integration_tests/fuzz/test_condition_rate_properties.py``.
"""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionStageFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import decay_all_conditions_tick
from world.mechanics.constants import CONDITION_FADE_PERCENT_CATEGORY_NAME
from world.mechanics.models import ModifierTarget


class DecayAllConditionsTickTests(TestCase):
    def setUp(self) -> None:
        # The tick asks the cached lever map whether a condition has a fade target
        # (#5579). The map is built once per process with one query, so whether a tick
        # pays for it depends on what ran before. Build it here, so that the query
        # counts below are the tick's own.
        ModifierTarget.clear_trait_cache()
        self.addCleanup(ModifierTarget.clear_trait_cache)
        ModifierTarget.get_for_condition(CONDITION_FADE_PERCENT_CATEGORY_NAME, 0)

    def _tick_queries(self, *, add: int, expect_ticked: int) -> int:
        """Add ``add`` decaying instances, run the tick, return queries executed.

        Instances persist across calls within a test, so ``expect_ticked`` is the
        running total — that is what lets two successive calls measure the
        per-instance slope.
        """
        template = ConditionTemplateFactory(passive_decay_per_day=1)
        stage = ConditionStageFactory(condition=template, severity_threshold=1)
        for _ in range(add):
            ConditionInstanceFactory(
                condition=template,
                current_stage=stage,
                severity=3,
            )
        with CaptureQueriesContext(connection) as ctx:
            summary = decay_all_conditions_tick()
        self.assertEqual(summary.ticked, expect_ticked)
        self.assertEqual(summary.examined, expect_ticked)
        return len(ctx)

    def test_n_instances_bounded_query_count(self):
        """Per-instance cost: stage lookup, the severity meter move, update.

        Every decay is one move on the instance's severity meter (#5495): it reads the
        meter's state, creates the instance's state row, a receipt and the receipt's rule
        rows on first use, and each write sits in a savepoint. The published rule rows are
        read once per revision. The first tick in a database also publishes the starting
        severity preset once (no preset rows exist in this test): the draft, revision, rule
        and effect rows account for the fixed part.

        The engagement gate used to add a fifth (one ``CharacterEngagement``
        ``.exists()`` per instance); it is now hoisted into a single batched
        lookup, mirroring ``_apply_ap_regen``'s locked_character_ids set.

        The break-free NPC tick (#2706) adds one constant query (it filters
        for behavior-altering conditions and finds none here).
        """
        self.assertEqual(self._tick_queries(add=10, expect_ticked=10), 251)

    def test_engagement_gate_does_not_scale_with_instance_count(self):
        """The slope is what matters: a reintroduced per-instance lookup would add to it.

        Asserting the *difference* between two sizes rather than a single total
        pins the invariant without re-pinning whatever fixed overhead the tick
        happens to carry, so unrelated setup changes don't churn this test.
        """
        ten = self._tick_queries(add=10, expect_ticked=10)
        twenty = self._tick_queries(add=10, expect_ticked=20)
        # The second tick runs ten meters that already have state beside ten new ones.
        self.assertEqual(twenty - ten, 113)
