"""Tests for ConditionTemplateReactiveHandler."""

from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from flows.factories import TriggerDefinitionFactory
from world.achievements.constants import ConditionEventType
from world.achievements.factories import ConditionStatRuleFactory, StatDefinitionFactory
from world.conditions.factories import ConditionTemplateFactory


class ConditionTemplateReactiveHandlerTests(TestCase):
    def test_warm_path_makes_no_queries(self):
        template = ConditionTemplateFactory()
        td = TriggerDefinitionFactory(name="T8 warm td")
        template.reactive_triggers.add(td)
        stat = StatDefinitionFactory(key="conditions.t8.warm.gained")
        ConditionStatRuleFactory(
            condition=template,
            stat=stat,
            event_type=ConditionEventType.GAINED,
        )

        # Warm the cache
        handler = template.reactive_handler
        _ = handler.reactive_trigger_definitions
        _ = handler.stat_rules_for_event(ConditionEventType.GAINED)

        # Second access should be zero queries.
        with CaptureQueriesContext(connection) as ctx:
            _ = handler.reactive_trigger_definitions
            _ = handler.stat_rules_for_event(ConditionEventType.GAINED)
        self.assertEqual(
            len(ctx),
            0,
            f"Warm path made queries: {[q['sql'] for q in ctx.captured_queries]}",
        )
