"""The two cases where a character's cached handler once disagreed with the query.

Every other case, for a character and for a room, is in
``integration_tests/fuzz/test_holding_conditions_properties.py`` (``WhatIsHeldNow``).
"""

from evennia import create_object
from evennia.utils.test_resources import EvenniaTestCase

from world.conditions.factories import (
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition, get_active_conditions


class CharacterConditionHandlerParityTest(EvenniaTestCase):
    """character.conditions.active() must return exactly the same set as get_active_conditions().

    Each test asserts `character.conditions.active()` == `get_active_conditions(character)`.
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
