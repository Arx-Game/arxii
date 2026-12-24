"""Tests for CharacterConditionHandler — caches active condition instances."""

from evennia import create_object
from evennia.utils.test_resources import EvenniaTestCase


class CharacterConditionHandlerTests(EvenniaTestCase):
    def test_resolved_instances_are_still_active(self):
        # T7a: aligned to get_active_conditions; resolved/suppressed-expired now active.
        # resolved_at is NOT a gate in the canonical filter — resolved conditions remain
        # visible to the handler (and contribute resistance modifiers) just like
        # get_active_conditions. The previous resolved_at__isnull=True clause was wrong.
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
        # resolved_at does not exclude the condition — parity with get_active_conditions
        self.assertEqual(char.conditions.resistance_modifier(fire), 10)

    def test_handler_caches_active_list_on_first_read(self):
        from world.conditions.factories import (
            ConditionResistanceModifierFactory,
            ConditionTemplateFactory,
            DamageTypeFactory,
        )
        from world.conditions.services import apply_condition

        char = create_object("typeclasses.characters.Character", key="A", nohome=True)
        fire = DamageTypeFactory(name="Fire")
        wet = ConditionTemplateFactory(name="Wet")
        ConditionResistanceModifierFactory(condition=wet, damage_type=fire, modifier_value=10)
        apply_condition(char, wet)
        # Force first read so the cache is primed
        _ = char.conditions.resistance_modifier(fire)
        # Subsequent reads must not query
        with self.assertNumQueries(0):
            char.conditions.resistance_modifier(fire)
            char.conditions.resistance_modifier(fire)
