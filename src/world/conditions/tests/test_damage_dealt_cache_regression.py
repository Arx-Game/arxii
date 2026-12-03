"""A condition's cached outgoing-damage rows follow queryset writes."""

from __future__ import annotations

from django.test import TestCase, tag

from world.conditions.factories import ConditionTemplateFactory, DamageTypeFactory
from world.conditions.models import ConditionDamageDealtModifier


@tag("regression")
class CachedDamageDealtRowsFollowQuerysetDeletes(TestCase):
    def test_a_row_a_queryset_deletes_after_a_read_is_gone(self) -> None:
        """Regression for #5373. A queryset delete left the deleted row in the cached list."""
        template = ConditionTemplateFactory()
        ConditionDamageDealtModifier.objects.create(
            condition=template, damage_type=DamageTypeFactory(), modifier_percent=-50
        )
        self.assertEqual(len(template.cached_damage_dealt_modifiers), 1)

        ConditionDamageDealtModifier.objects.filter(condition=template).delete()

        self.assertEqual(template.cached_damage_dealt_modifiers, [])
