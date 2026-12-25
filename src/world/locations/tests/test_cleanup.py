from datetime import timedelta

from django.test import TestCase
from django.utils import timezone

from world.areas.factories import AreaFactory
from world.locations.constants import StatKey
from world.locations.factories import LocationValueModifierFactory
from world.locations.models import LocationValueModifier
from world.locations.services import cleanup_decayed_modifiers


class CleanupDecayedModifiersTests(TestCase):
    def test_zero_rate_modifier_not_deleted(self) -> None:
        area = AreaFactory()
        LocationValueModifierFactory(
            area=area,
            stat_key=StatKey.CRIME,
            value=10,
            change_per_day=0,
            applied_at=timezone.now() - timedelta(days=365),
        )
        deleted = cleanup_decayed_modifiers()
        self.assertEqual(deleted, 0)
        self.assertEqual(LocationValueModifier.objects.count(), 1)

    def test_non_decayed_modifier_not_deleted(self) -> None:
        area = AreaFactory()
        # value=20, decays at -1/day, applied 5 days ago → current_value=15
        LocationValueModifierFactory(
            area=area,
            stat_key=StatKey.CRIME,
            value=20,
            change_per_day=-1,
            applied_at=timezone.now() - timedelta(days=5),
        )
        deleted = cleanup_decayed_modifiers()
        self.assertEqual(deleted, 0)
        self.assertEqual(LocationValueModifier.objects.count(), 1)

    def test_mixed_batch_only_decayed_deleted(self) -> None:
        area = AreaFactory()
        # Decayed
        LocationValueModifierFactory(
            area=area,
            stat_key=StatKey.CRIME,
            value=5,
            change_per_day=-1,
            applied_at=timezone.now() - timedelta(days=20),
        )
        # Not decayed
        active = LocationValueModifierFactory(
            area=area,
            stat_key=StatKey.NOISE,
            value=20,
            change_per_day=-1,
            applied_at=timezone.now() - timedelta(days=3),
        )
        # Static (no decay)
        static = LocationValueModifierFactory(
            area=area,
            stat_key=StatKey.ORDER,
            value=50,
            change_per_day=0,
        )

        deleted = cleanup_decayed_modifiers()
        self.assertEqual(deleted, 1)
        surviving = set(LocationValueModifier.objects.values_list("pk", flat=True))
        self.assertEqual(surviving, {active.pk, static.pk})
