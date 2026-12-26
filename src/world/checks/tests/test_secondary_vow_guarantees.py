"""A secondary vow's check bonus is scaled by its potency (#2641).

What a secondary vow guarantees is a property in
``integration_tests/fuzz/test_outcome_guarantee_properties.py``.
"""

from __future__ import annotations

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.factories import CheckTypeFactory
from world.checks.services import _situational_perk_check_bonus
from world.covenants.factories import (
    CharacterCovenantRoleFactory,
    CovenantFactory,
    CovenantRoleFactory,
    VowSituationalPerkFactory,
)
from world.covenants.perks.constants import PerkBeneficiary, PerkEffectKind
from world.covenants.perks.context import SituationContext
from world.magic.factories import ThreadFactory
from world.traits.factories import ensure_level_ladder


class SecondaryVowCheckBonusScalingTests(TestCase):
    def setUp(self) -> None:
        ensure_level_ladder()
        self.character = CharacterFactory()
        self.sheet = CharacterSheetFactory(character=self.character)
        self.check_type = CheckTypeFactory(name="Secondary Vow Check")

    def _engage(self, role, *, is_secondary):
        CharacterCovenantRoleFactory(
            character_sheet=self.sheet,
            covenant=CovenantFactory(),
            covenant_role=role,
            engaged=True,
            is_secondary=is_secondary,
        )
        ThreadFactory(owner=self.sheet, level=110, as_covenant_role_thread=role)

    def test_secondary_check_bonus_scaled_primary_unscaled(self) -> None:
        primary_role = CovenantRoleFactory()
        secondary_role = CovenantRoleFactory()
        self._engage(primary_role, is_secondary=False)
        self._engage(secondary_role, is_secondary=True)
        VowSituationalPerkFactory(
            covenant_role=primary_role,
            beneficiary=PerkBeneficiary.SELF,
            effect_kind=PerkEffectKind.CHECK_BONUS,
            magnitude_tenths=20,
            check_type=None,
        )
        VowSituationalPerkFactory(
            covenant_role=secondary_role,
            beneficiary=PerkBeneficiary.SELF,
            effect_kind=PerkEffectKind.CHECK_BONUS,
            magnitude_tenths=20,
            check_type=None,
        )
        ctx = SituationContext(holder=self.sheet, subject=self.sheet, target=None, resolution=None)

        # width(11)=8. primary: 8*20/10=16.0; secondary: 16.0 * potency 0.6 = 9.6
        # total = 25.6 -> int(25.6) = 25
        total = _situational_perk_check_bonus(self.character, self.check_type, ctx)
        self.assertEqual(total, 25)
