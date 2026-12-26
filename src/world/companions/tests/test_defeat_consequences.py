"""The defeat pool and the Savaged condition are staff's rows, never made at a defeat (#3652)."""

from django.test import TestCase

from world.combat.constants import RiskLevel
from world.companions.defeat_content import (
    SAVAGED_CONDITION_NAME,
    ensure_companion_defeat_conditions,
)
from world.companions.factories import CompanionFactory
from world.companions.services import resolve_companion_defeat


class CompanionDefeatPoolIsAuthoredContentTests(TestCase):
    def test_resolve_does_not_create_the_pool(self):
        """An unseeded database gets no pool minted at draw time."""
        from actions.models import ConsequencePool
        from world.companions.factories_combat import COMPANION_DEFEAT_POOL_NAME

        companion = CompanionFactory()
        died = resolve_companion_defeat(companion, RiskLevel.LETHAL)

        self.assertFalse(died)
        self.assertFalse(ConsequencePool.objects.filter(name=COMPANION_DEFEAT_POOL_NAME).exists())


class EnsureCompanionDefeatConditionsAuthoredContentTests(TestCase):
    """The production branch: the authored row already exists, sampling is off.

    ensure_companion_defeat_conditions() must find the staff-authored row via
    authored_or_sample() and leave it untouched - neither duplicating it nor
    overwriting its text. No @override_settings here: SEED_SAMPLE_CONTENT
    defaults False, and that default-off state is exactly the branch this
    test exists to cover, since it is the one that runs in production.
    """

    def test_finds_the_authored_row_and_leaves_it_untouched(self):
        from world.conditions.models import ConditionCategory, ConditionTemplate

        authored_description = "Torn open by something with claws it never saw coming."
        category = ConditionCategory.objects.create(
            name="Companion Injury",
            description="Staff-authored category text that must survive.",
        )
        ConditionTemplate.objects.create(
            name=SAVAGED_CONDITION_NAME,
            category=category,
            description=authored_description,
        )

        ensure_companion_defeat_conditions()

        self.assertEqual(ConditionTemplate.objects.filter(name=SAVAGED_CONDITION_NAME).count(), 1)
        template = ConditionTemplate.objects.get(name=SAVAGED_CONDITION_NAME)
        self.assertEqual(template.description, authored_description)
