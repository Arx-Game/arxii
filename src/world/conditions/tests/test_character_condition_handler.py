"""Tests for CharacterConditionHandler: a faded condition is over."""

from evennia import create_object
from evennia.utils.test_resources import EvenniaTestCase


class CharacterConditionHandlerTests(EvenniaTestCase):
    def test_faded_instances_are_not_active(self):
        # A condition that faded to nothing is over everywhere: it gives no resistance.
        from django.utils import timezone

        from world.conditions.factories import (
            ConditionResistanceModifierFactory,
            ConditionTemplateFactory,
            DamageTypeFactory,
        )
        from world.conditions.models import ConditionInstance
        from world.conditions.services import apply_condition

        char = create_object("typeclasses.characters.Character", key="A", nohome=True)
        fire = DamageTypeFactory(name="Fire")
        wet = ConditionTemplateFactory(name="Wet")
        ConditionResistanceModifierFactory(condition=wet, damage_type=fire, modifier_value=10)
        apply_condition(char, wet)
        instance = ConditionInstance.objects.get(target=char, condition=wet)
        instance.resolved_at = timezone.now()
        instance.save(update_fields=["resolved_at"])
        char.conditions.invalidate()
        self.assertEqual(char.conditions.resistance_modifier(fire), 0)
