"""Tests for ConditionHandler — ObjectParent.conditions cached handler.

Validates:
- First access to active() issues exactly 1 query on a non-Character ObjectDB
  (base ConditionHandler, no extra prefetch).
- Subsequent access (and filter methods) issue ZERO queries.
- Query count does NOT scale with condition or template count.
- "active" semantics match get_active_conditions for suppressed conditions.
- Works for non-Character ObjectDB targets (Room typeclass).
- Characters continue to expose CharacterConditionHandler (subclass with
  resistance_modifier) via their own cached_property override.
"""

from evennia import create_object
from evennia.utils.test_resources import EvenniaTestCase

from world.conditions.factories import (
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition, get_active_conditions


class ConditionHandlerFirstAccessQueryTest(EvenniaTestCase):
    """First call to active() on a Room issues 1 query; repeats issue 0.

    Rooms use the base ConditionHandler (installed via ObjectParent).
    Characters have their own CharacterConditionHandler override.
    """

    def test_first_active_call_issues_one_query_on_room(self) -> None:
        room = create_object("typeclasses.rooms.Room", key="Q1Room", nohome=True)
        t1 = ConditionTemplateFactory(name="BurningR")
        t2 = ConditionTemplateFactory(name="ChilledR")
        t3 = ConditionTemplateFactory(name="StunnedR")
        apply_condition(room, t1)
        apply_condition(room, t2)
        apply_condition(room, t3)
        # Invalidate so we start from a cold cache
        room.conditions.invalidate()

        with self.assertNumQueries(1):
            result = room.conditions.active()

        self.assertEqual(len(result), 3)

    def test_second_active_call_issues_zero_queries(self) -> None:
        room = create_object("typeclasses.rooms.Room", key="Q2Room", nohome=True)
        t1 = ConditionTemplateFactory(name="BurningB")
        t2 = ConditionTemplateFactory(name="ChilledB")
        apply_condition(room, t1)
        apply_condition(room, t2)
        room.conditions.invalidate()
        # Warm the cache
        room.conditions.active()

        with self.assertNumQueries(0):
            room.conditions.active()
            room.conditions.active()

    def test_query_count_constant_regardless_of_condition_count(self) -> None:
        """Loading 5 active conditions on a Room still costs exactly 1 query."""
        room = create_object("typeclasses.rooms.Room", key="Q3Room", nohome=True)
        templates = [ConditionTemplateFactory() for _ in range(5)]
        for t in templates:
            apply_condition(room, t)
        room.conditions.invalidate()

        with self.assertNumQueries(1):
            result = room.conditions.active()

        self.assertEqual(len(result), 5)

    def test_instances_for_templates_zero_queries_after_warmup(self) -> None:
        room = create_object("typeclasses.rooms.Room", key="Q4Room", nohome=True)
        t1 = ConditionTemplateFactory(name="ColdC")
        t2 = ConditionTemplateFactory(name="WetC")
        t3 = ConditionTemplateFactory(name="BurnC")
        apply_condition(room, t1)
        apply_condition(room, t2)
        apply_condition(room, t3)
        # Warm cache
        room.conditions.active()

        with self.assertNumQueries(0):
            matches = room.conditions.instances_for_templates({t1, t3})

        self.assertEqual(len(matches), 2)
        template_pks = {i.condition_id for i in matches}
        self.assertIn(t1.pk, template_pks)
        self.assertIn(t3.pk, template_pks)
        self.assertNotIn(t2.pk, template_pks)

    def test_has_template_zero_queries_after_warmup(self) -> None:
        room = create_object("typeclasses.rooms.Room", key="Q5Room", nohome=True)
        t1 = ConditionTemplateFactory(name="ColdD")
        t2 = ConditionTemplateFactory(name="WetD")
        apply_condition(room, t1)
        # Warm cache
        room.conditions.active()

        with self.assertNumQueries(0):
            self.assertTrue(room.conditions.has_template(t1))
            self.assertFalse(room.conditions.has_template(t2))

    def test_query_count_constant_regardless_of_template_count(self) -> None:
        """instances_for_templates with many templates still costs 0 queries post-warmup."""
        room = create_object("typeclasses.rooms.Room", key="Q6Room", nohome=True)
        templates = [ConditionTemplateFactory() for _ in range(8)]
        for t in templates[:4]:
            apply_condition(room, t)
        room.conditions.active()  # warm

        with self.assertNumQueries(0):
            matches = room.conditions.instances_for_templates(set(templates))

        # Only the first 4 were applied
        self.assertEqual(len(matches), 4)

    def test_character_conditions_still_zero_queries_on_repeat(self) -> None:
        """Characters also get 0 queries on repeat (CharacterConditionHandler subclass)."""
        char = create_object("typeclasses.characters.Character", key="Q7Char", nohome=True)
        t1 = ConditionTemplateFactory(name="ColdE")
        apply_condition(char, t1)
        # Warm the character's cache (may be >1 query on first access due to prefetch)
        char.conditions.active()

        with self.assertNumQueries(0):
            char.conditions.active()
            char.conditions.active()


class CharacterConditionHandlerParityTest(EvenniaTestCase):
    """character.conditions.active() must return exactly the same set as get_active_conditions().

    Parity tests covering all four cases across the canonical active filter boundary.
    Each subtest asserts `character.conditions.active()` == `get_active_conditions(character)`.
    After cache warmup, all repeated reads must be 0 queries.
    """

    def test_suppressed_until_expired_included_by_both(self) -> None:
        """suppressed_until in the past means suppression lifted — both include it.

        This is the first previously-divergent case: the old CharacterConditionHandler
        used is_suppressed=False only, missing the suppressed_until expiry branch.
        """
        from django.utils import timezone

        from world.conditions.models import ConditionInstance

        char = create_object("typeclasses.characters.Character", key="ParityChar3", nohome=True)
        t1 = ConditionTemplateFactory(name="ParityExpired")
        apply_condition(char, t1)
        instance = ConditionInstance.objects.get(target=char, condition=t1)
        instance.is_suppressed = False
        instance.suppressed_until = timezone.now() - timezone.timedelta(hours=1)
        instance.save(update_fields=["is_suppressed", "suppressed_until"])
        char.conditions.invalidate()

        handler_pks = {i.pk for i in char.conditions.active()}
        service_pks = {i.pk for i in get_active_conditions(char)}
        self.assertEqual(handler_pks, service_pks)
        self.assertEqual(len(handler_pks), 1)

    def test_resolved_at_condition_included_by_both(self) -> None:
        """resolved_at-set condition is NOT filtered out — both return it.

        This is the second previously-divergent case: the old CharacterConditionHandler
        applied resolved_at__isnull=True which excluded resolved conditions,
        diverging from get_active_conditions which has no resolved_at gate.
        """
        from django.utils import timezone

        from world.conditions.models import ConditionInstance

        char = create_object("typeclasses.characters.Character", key="ParityChar4", nohome=True)
        t1 = ConditionTemplateFactory(name="ParityResolved")
        apply_condition(char, t1)
        instance = ConditionInstance.objects.get(target=char, condition=t1)
        instance.resolved_at = timezone.now()
        instance.save(update_fields=["resolved_at"])
        char.conditions.invalidate()

        handler_pks = {i.pk for i in char.conditions.active()}
        service_pks = {i.pk for i in get_active_conditions(char)}
        self.assertEqual(handler_pks, service_pks)
        self.assertEqual(len(handler_pks), 1)

    def test_zero_queries_on_repeat_for_character(self) -> None:
        """After cache warmup, character.conditions.active() costs 0 queries."""
        char = create_object("typeclasses.characters.Character", key="ParityChar5", nohome=True)
        t1 = ConditionTemplateFactory(name="ParityCache")
        apply_condition(char, t1)
        # Warm the cache
        char.conditions.active()

        with self.assertNumQueries(0):
            char.conditions.active()
            char.conditions.active()
