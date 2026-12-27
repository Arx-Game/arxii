"""Tests for the CachedAllMixin managers added to CapabilityType/ConditionStage (#1871)."""

from django.test import TestCase

from world.conditions.factories import CapabilityTypeFactory, ConditionStageFactory
from world.conditions.models import CapabilityType, ConditionStage


class CapabilityTypeCachedAllTests(TestCase):
    def setUp(self) -> None:
        CapabilityType.objects.flush_all_cache()
        CapabilityType.flush_instance_cache()

    def test_returns_every_row(self) -> None:
        first = CapabilityTypeFactory(name="movement")
        second = CapabilityTypeFactory(name="speed")
        result = CapabilityType.objects.cached_all()
        self.assertCountEqual([r.pk for r in result], [first.pk, second.pk])


class ConditionStageCachedAllTests(TestCase):
    def setUp(self) -> None:
        ConditionStage.objects.flush_all_cache()
        ConditionStage.flush_instance_cache()

    def test_returns_every_row(self) -> None:
        first = ConditionStageFactory()
        second = ConditionStageFactory()
        result = ConditionStage.objects.cached_all()
        self.assertCountEqual([r.pk for r in result], [first.pk, second.pk])
