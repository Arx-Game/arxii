"""A data import that rolls back leaves every owner's cached rows as stored."""

from __future__ import annotations

import json

from django.core import serializers
from django.test import TestCase, tag

from web.admin.constants import ImportAction
from web.admin.services import execute_import
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckTypeTrait
from world.classes.factories import CharacterClassLevelFactory
from world.classes.models import CharacterClassLevel
from world.conditions.factories import ConditionStageFactory, ConditionTemplateFactory
from world.conditions.models import ConditionStage
from world.traits.factories import CheckOutcomeFactory, ResultChartFactory, TraitFactory
from world.traits.models import ResultChartOutcome


@tag("regression")
class ARolledBackReplaceKeepsTheCachedRows(TestCase):
    def test_owners_read_their_stored_rows_after_the_rollback(self) -> None:
        """Regression for #5373. A rolled-back replace left owners without the rows it deleted."""
        check_type = CheckTypeFactory()
        trait_row = CheckTypeTrait.objects.create(check_type=check_type, trait=TraitFactory())
        chart = ResultChartFactory()
        band = ResultChartOutcome.objects.create(
            chart=chart, outcome=CheckOutcomeFactory(), min_roll=1, max_roll=100
        )
        template = ConditionTemplateFactory(has_progression=True)
        stage = ConditionStageFactory(condition=template, stage_order=1)
        sheet = CharacterSheetFactory()
        level = CharacterClassLevelFactory(character=sheet, level=4)
        self.assertEqual(check_type.cached_trait_rows, [trait_row])
        self.assertEqual(chart.cached_outcome_rows, [band])
        self.assertEqual(template.cached_stages, [stage])
        self.assertEqual(sheet.cached_character_class_levels, [level])
        # The file holds rows of other owners only, so no save in it touches these four.
        other_check_type = CheckTypeFactory()
        others = [
            ResultChartOutcome.objects.create(
                chart=ResultChartFactory(),
                outcome=CheckOutcomeFactory(),
                min_roll=1,
                max_roll=100,
            ),
            ConditionStageFactory(condition=ConditionTemplateFactory(), stage_order=1),
            CharacterClassLevelFactory(character=CharacterSheetFactory(), level=2),
        ]
        kept = json.loads(serializers.serialize("json", others))
        # Two rows for one check type and trait: the second save fails the whole import.
        twice = {
            "model": "arxii.checktypetrait",
            "fields": {
                "check_type": other_check_type.pk,
                "trait": TraitFactory().pk,
                "weight": "1.00",
            },
        }
        expected = {
            "traits": [trait_row.pk],
            "bands": [band.pk],
            "stages": [stage.pk],
            "levels": [level.pk],
        }

        result = execute_import(
            json.dumps([*kept, twice, twice]),
            dict.fromkeys(
                (
                    "arxii.checktypetrait",
                    "arxii.resultchartoutcome",
                    "arxii.conditionstage",
                    "arxii.characterclasslevel",
                ),
                ImportAction.REPLACE,
            ),
        )

        self.assertFalse(result.success, result.error_message)
        self.assertEqual(
            {
                "traits": [row.pk for row in check_type.cached_trait_rows],
                "bands": [row.pk for row in chart.cached_outcome_rows],
                "stages": [row.pk for row in template.cached_stages],
                "levels": [row.pk for row in sheet.cached_character_class_levels],
            },
            expected,
        )
        self.assertEqual(CheckTypeTrait.objects.filter(check_type=check_type).count(), 1)
        self.assertEqual(ConditionStage.objects.filter(condition=template).count(), 1)
        self.assertEqual(CharacterClassLevel.objects.filter(character=sheet).count(), 1)
