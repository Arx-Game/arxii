"""A skill added to one roll counts as in scope when a linked capability is read (#4450, #2708).

What an added skill is worth is a property in
``integration_tests/fuzz/test_check_points_properties.py``.
"""

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import (
    CheckCategoryFactory,
    CheckTypeCapabilityModifierFactory,
    CheckTypeFactory,
    CheckTypeTraitFactory,
)
from world.checks.services import collect_check_modifiers, perform_check
from world.checks.types import ExtraTraitTerm
from world.conditions.factories import CapabilityTypeFactory
from world.conditions.services import get_effective_capability_level
from world.traits.factories import SkillTraitFactory, StatTraitFactory


class ExtraTraitTermTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.sheet = CharacterSheetFactory()
        cls.character = cls.sheet.character
        cls.stat = StatTraitFactory(name="extra_traits_stat")
        cls.skill = SkillTraitFactory(name="extra_traits_skill")

    def _term(self, trait):
        return ExtraTraitTerm(trait=trait, weight=Decimal("1.00"))

    def test_involved_traits_include_term(self):
        capability = CapabilityTypeFactory(name="extra_traits_capability")
        check_type = CheckTypeFactory(
            name="extra_traits_cap_check",
            category=CheckCategoryFactory(name="extra_traits_cap_category"),
        )
        CheckTypeTraitFactory(check_type=check_type, trait=self.stat, weight=Decimal("1.0"))
        CheckTypeCapabilityModifierFactory(check_type=check_type, capability=capability)
        term = self._term(self.skill)

        with patch(
            "world.conditions.services.get_effective_capability_level",
            wraps=get_effective_capability_level,
        ) as oracle:
            perform_check(self.character, check_type, extra_traits=[term])
            roll_ctx = oracle.call_args.kwargs["action_ctx"]
            oracle.reset_mock()
            collect_check_modifiers(self.sheet, check_type, extra_traits=[term])
            provenance_ctx = oracle.call_args.kwargs["action_ctx"]
            oracle.reset_mock()
            perform_check(self.character, check_type)
            plain_ctx = oracle.call_args.kwargs["action_ctx"]

        self.assertEqual(set(roll_ctx.involved_traits), {self.stat.pk, self.skill.pk})
        self.assertEqual(set(provenance_ctx.involved_traits), {self.stat.pk, self.skill.pk})
        self.assertEqual(plain_ctx.involved_traits, (self.stat.pk,))
