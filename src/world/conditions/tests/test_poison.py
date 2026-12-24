from django.test import TestCase, tag

from world.character_sheets.factories import CharacterSheetFactory
from world.conditions.constants import (
    POISON_DAMAGE_TYPE_NAME,
    POISONED_CONDITION_NAME,
    SLOW_POISON_CONDITION_NAME,
)
from world.conditions.models import (
    ConditionDamageOverTime,
    ConditionTemplate,
    DamageType,
)
from world.conditions.services import (
    apply_condition,
    batch_chronic_effect_tick,
    ensure_poison_content,
)
from world.vitals.factories import CharacterVitalsFactory


class EnsurePoisonContentTests(TestCase):
    def test_seeds_idempotently(self):
        from world.conditions.constants import (
            SLOW_POISON_CONDITION_NAME,
        )
        from world.conditions.models import (
            ConditionDamageOverTime,
            ConditionTemplate,
        )
        from world.conditions.services import ensure_poison_content

        ensure_poison_content()
        ensure_poison_content()  # must not duplicate

        self.assertEqual(DamageType.objects.filter(name=POISON_DAMAGE_TYPE_NAME).count(), 1)
        acute = ConditionTemplate.objects.get(name=POISONED_CONDITION_NAME)
        slow = ConditionTemplate.objects.get(name=SLOW_POISON_CONDITION_NAME)
        self.assertEqual(acute.stages.count(), 2)
        self.assertTrue(
            ConditionDamageOverTime.objects.filter(condition=acute, is_long_term=False).exists()
        )
        self.assertTrue(
            ConditionDamageOverTime.objects.filter(condition=slow, is_long_term=True).exists()
        )


@tag("postgres")
class ChronicPoisonTickTests(TestCase):
    """Capped long-term chronic-effect tier (#520 §5.3 + §6).

    @tag("postgres") — applying the long-term Slow Poison condition exercises the
    PG-only DISTINCT ON query in the conditions apply/active path.
    """

    def _slow_poisoned(self, *, health: int, max_health: int = 100):
        ensure_poison_content()
        sheet = CharacterSheetFactory()
        character = sheet.character
        vitals = CharacterVitalsFactory(character_sheet=sheet, health=health, max_health=max_health)
        slow = ConditionTemplate.get_by_name(SLOW_POISON_CONDITION_NAME)
        apply_condition(target=character, condition=slow)
        return sheet, character, vitals

    def test_dot_rows_are_fetched_once_not_per_sufferer(self) -> None:
        """DoT rows hang off the shared template, so cost must not scale per victim.

        Everyone poisoned by the same condition reads the same handful of
        ConditionDamageOverTime rows; fetching them per instance re-reads them
        once per afflicted character. Asserting the slope between one and four
        sufferers pins that, without pinning the tick's fixed overhead.
        """
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def dot_queries(ctx: CaptureQueriesContext) -> int:
            table = ConditionDamageOverTime._meta.db_table
            return sum(1 for q in ctx.captured_queries if table in q["sql"])

        self._slow_poisoned(health=100)
        with CaptureQueriesContext(connection) as one:
            batch_chronic_effect_tick()

        for _ in range(3):
            self._slow_poisoned(health=100)
        with CaptureQueriesContext(connection) as four:
            summary = batch_chronic_effect_tick()
        self.assertEqual(summary.ticked, 4)

        # Two statements mention the table either way: the instance queryset
        # joins it to find long-term conditions, plus the single batched fetch.
        # What matters is that the number is CONSTANT — per-instance fetching
        # would add one more for every additional sufferer.
        self.assertEqual(dot_queries(four), dot_queries(one))
