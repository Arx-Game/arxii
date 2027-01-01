"""A data import that rolls back leaves every owner's cached rows as stored."""

from __future__ import annotations

import json
from unittest.mock import patch

from django.core import serializers
from django.test import TestCase, tag

from web.admin import services
from web.admin.constants import ImportAction
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckTypeTrait
from world.classes.factories import CharacterClassLevelFactory
from world.conditions.factories import ConditionStageFactory, ConditionTemplateFactory
from world.traits.factories import CheckOutcomeFactory, ResultChartFactory, TraitFactory
from world.traits.models import ResultChartOutcome


@tag("regression")
class ARolledBackImportKeepsTheCachedRows(TestCase):
    def test_owners_read_their_stored_rows_after_the_rollback(self) -> None:
        """Regression for #5373. A rolled-back import left owners with rows it never kept."""
        check_type = CheckTypeFactory()
        chart = ResultChartFactory()
        template = ConditionTemplateFactory()
        sheet = CharacterSheetFactory()

        def trait_row() -> CheckTypeTrait:
            return CheckTypeTrait.objects.create(check_type=check_type, trait=TraitFactory())

        def band(low: int) -> ResultChartOutcome:
            return ResultChartOutcome.objects.create(
                chart=chart, outcome=CheckOutcomeFactory(), min_roll=low, max_roll=low + 9
            )

        # Each owner, its list, a row it keeps, and a row the file tries to add.
        cases = [
            (check_type, "cached_trait_rows", trait_row(), trait_row()),
            (chart, "cached_outcome_rows", band(1), band(11)),
            (
                template,
                "cached_stages",
                ConditionStageFactory(condition=template, stage_order=1),
                ConditionStageFactory(condition=template, stage_order=2),
            ),
            (
                sheet,
                "cached_character_class_levels",
                CharacterClassLevelFactory(character=sheet, level=4),
                CharacterClassLevelFactory(character=sheet, level=2),
            ),
        ]
        save = services.save_deserialized
        for stored_owner, name, kept, extra in cases:
            with self.subTest(name):
                # The rollback of the case before emptied the identity map.
                owner = type(stored_owner).objects.get(pk=stored_owner.pk)
                [record] = json.loads(
                    serializers.serialize("json", [extra], use_natural_foreign_keys=True)
                )
                extra.delete()
                self.assertEqual([row.pk for row in getattr(owner, name)], [kept.pk])
                # The second record has no fields, so the import fails after the first is saved.
                broken = {"model": record["model"], "fields": {}}

                seen = []

                def save_and_read(obj, *, owner=owner, name=name, seen=seen, save=save) -> None:
                    save(obj)
                    seen.append(len(getattr(owner, name)))

                with patch.object(services, "save_deserialized", save_and_read):
                    result = services.execute_import(
                        json.dumps([record, broken]), {record["model"]: ImportAction.ADD}
                    )

                # A reader during the import saw both rows, so its list holds the unkept one.
                self.assertEqual(seen, [2])
                self.assertFalse(result.success)
                self.assertIn("record 2", result.error_message)
                self.assertEqual([row.pk for row in getattr(owner, name)], [kept.pk])
                stored = type(kept).objects.filter(pk__gte=kept.pk).values_list("pk", flat=True)
                self.assertEqual(list(stored), [kept.pk])
