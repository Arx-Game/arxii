"""Tests for the CollectFoodAction."""

from unittest.mock import MagicMock

from django.test import TestCase


def _make_field(*, pool: int, name: str = "Field"):
    """A Field RoomFeatureInstance with a crop and an uncollected pool."""
    from world.agriculture.models import CropType, FieldDetails
    from world.room_features.constants import (
        RoomFeatureInstallMechanism,
        RoomFeatureServiceStrategy,
    )
    from world.room_features.factories import RoomFeatureInstanceFactory
    from world.room_features.models import RoomFeatureKind

    kind = RoomFeatureKind.objects.create(
        name=name,
        max_level=5,
        service_strategy=RoomFeatureServiceStrategy.FIELD,
        install_mechanism=RoomFeatureInstallMechanism.PROJECT,
    )
    crop = CropType.objects.create(name=f"{name}Crop", base_production=10)
    instance = RoomFeatureInstanceFactory(feature_kind=kind)
    FieldDetails.objects.create(feature_instance=instance, crop_type=crop, uncollected_pool=pool)
    return instance


def _collect(field, **kwargs):
    """Collect as somebody standing in ``field``'s room."""
    from actions.definitions.collect_food import CollectFoodAction

    return CollectFoodAction().execute(MagicMock(location=field.room_profile.objectdb), **kwargs)


class CollectFoodActionTests(TestCase):
    """The Field is the one in the collector's room (#2237, #5692)."""

    def test_collects_from_the_field_in_the_room(self):
        result = _collect(_make_field(pool=50, name="RoomField"))
        self.assertTrue(result.success)
        self.assertIn("landed", result.data)

    def test_collects_from_the_field_in_the_room_when_the_web_names_it(self):
        field = _make_field(pool=50, name="RestField")
        result = _collect(field, field_instance_id=field.pk)
        self.assertTrue(result.success)
        self.assertIn("landed", result.data)

    def test_empty_pool_returns_failure(self):
        self.assertFalse(_collect(_make_field(pool=0, name="EmptyField")).success)

    def test_unknown_field_id_returns_failure(self):
        result = _collect(_make_field(pool=50, name="NamedField"), field_instance_id=999999)
        self.assertFalse(result.success)
        self.assertIn("field", result.message.lower())

    def test_nobody_collects_from_nowhere(self):
        from actions.definitions.collect_food import CollectFoodAction

        self.assertFalse(CollectFoodAction().execute(MagicMock(location=None)).success)
