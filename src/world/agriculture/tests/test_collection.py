"""Tests for the food collection dispatch."""

from unittest.mock import MagicMock

from django.test import TestCase


class CollectFieldFoodTests(TestCase):
    def test_no_field_details_raises(self):
        from world.agriculture.services import collect_field_food
        from world.room_features.constants import (
            RoomFeatureInstallMechanism,
            RoomFeatureServiceStrategy,
        )
        from world.room_features.factories import RoomFeatureInstanceFactory
        from world.room_features.models import RoomFeatureKind

        kind = RoomFeatureKind.objects.create(
            name="Field2",
            max_level=5,
            service_strategy=RoomFeatureServiceStrategy.FIELD,
            install_mechanism=RoomFeatureInstallMechanism.PROJECT,
        )
        instance = RoomFeatureInstanceFactory(feature_kind=kind)
        with self.assertRaises(ValueError):
            collect_field_food(MagicMock(), instance)
