"""A ward outlives the damage type or condition its strike-back names (#4584)."""

from django.test import TestCase

from world.conditions.factories import ConditionTemplateFactory, DamageTypeFactory
from world.conditions.models import ConditionTemplate


class ReactionFieldDefaultsTests(TestCase):
    def test_deleting_the_damage_type_or_condition_keeps_the_ward(self) -> None:
        dt = DamageTypeFactory(name="Thorn 4584")
        provoked = ConditionTemplateFactory(name="Called Out 4584")
        ward = ConditionTemplateFactory(
            name="Briar Ward 4584",
            retaliation_damage=5,
            retaliation_damage_type=dt,
            retaliation_condition=provoked,
        )
        dt.delete()
        provoked.delete()
        # SET_NULL writes in SQL; read the row itself, not the idmapper-cached instance.
        row = (
            ConditionTemplate.objects.filter(pk=ward.pk)
            .values("retaliation_damage_type_id", "retaliation_condition_id", "retaliation_damage")
            .get()
        )
        self.assertIsNone(row["retaliation_damage_type_id"])
        self.assertIsNone(row["retaliation_condition_id"])
        self.assertEqual(row["retaliation_damage"], 5)
