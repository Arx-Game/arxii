"""The standoff grade preview counts social contributions the way its roll does (#4594)."""

from types import SimpleNamespace
from unittest.mock import patch

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import ModifierSourceKind
from world.checks.factories import CheckTypeFactory
from world.checks.services import collect_check_modifiers
from world.checks.types import ModifierContribution
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.standoffs.services.view import _Grader


class GradePreviewTapersTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.check_type = CheckTypeFactory(name="Standoff taper check")
        cls.sheet = CharacterSheetFactory()
        for index in range(3):
            condition = ConditionTemplateFactory(name=f"Steeled {index}")
            ConditionCheckModifierFactory(
                condition=condition, check_type=cls.check_type, modifier_value=10
            )
            ConditionInstanceFactory(target=cls.sheet.character, condition=condition)

    def test_the_preview_extra_matches_the_rolls_tapered_total(self) -> None:
        social = [
            ModifierContribution(
                source_kind=ModifierSourceKind.CONDITION, source_label="Rallied", value=10
            )
        ]
        rolled = collect_check_modifiers(
            self.sheet, self.check_type, extra_contributions=social
        ).extra_modifiers_total

        with patch(
            "world.checks.display._compute_check_breakdown",
            return_value=SimpleNamespace(standing=SimpleNamespace(chart=None)),
        ) as preview:
            _Grader(sheet=self.sheet).grade(self.check_type, 50, social)

        # The three conditions are a rank each, 8 points at level 1, and the rally is 10 points:
        # 10 + 8 x 0.875 + 8 x 0.766 + 8 x 0.670 = 28, not the plain 34.
        self.assertEqual(rolled, 28)
        self.assertEqual(preview.call_args.kwargs["extra_modifiers"], rolled)
