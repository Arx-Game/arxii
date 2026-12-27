"""Tests for relationship bond combat bonuses (#2021, #3957: tier ladder, not developed value)."""

from unittest.mock import MagicMock, patch

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.relationships.factories import CharacterRelationshipFactory, RelationshipTierFactory
from world.relationships.models import BondCombatConfig
from world.relationships.services import bond_bonus, bond_combat_bonus


def _make_bonded_pair(tier_number=3):
    """Create a directed relationship claimed at the given tier."""
    sheet = CharacterSheetFactory()
    ally = CharacterSheetFactory()
    rel = CharacterRelationshipFactory(source=sheet, target=ally, is_active=True, tier=tier_number)
    return sheet, ally, rel


def _make_mock_encounter(ally_sheets):
    """Build a mock encounter with the given ally sheets as ACTIVE participants.

    The mock returns a list of participant mocks from the chained queryset call
    (filter -> exclude -> select_related -> iteration). Since the service iterates
    the result, a plain list works.
    """
    encounter = MagicMock()
    participants = []
    for sheet in ally_sheets:
        p = MagicMock()
        p.character_sheet = sheet
        p.status = "active"
        participants.append(p)
    qs = encounter.participants.filter.return_value
    qs.exclude.return_value.select_related.return_value = participants
    return encounter


class BondCombatBonusTests(TestCase):
    """Tests for bond_combat_bonus service (#2021, #3957)."""

    @classmethod
    def setUpTestData(cls):
        RelationshipTierFactory(tier_number=1, combat_bonus=1)
        RelationshipTierFactory(tier_number=2, combat_bonus=2)
        RelationshipTierFactory(tier_number=3, combat_bonus=3)
        BondCombatConfig.objects.update_or_create(pk=1, defaults={"min_tier": 2})

    def test_soul_tether_doubles_the_bonus(self):
        """A soul-tethered bond's contribution is multiplied by soul_tether_multiplier."""
        sheet, ally, _ = _make_bonded_pair(tier_number=3)
        encounter = _make_mock_encounter([ally])
        with patch("world.relationships.services.soul_tether_active", return_value=True):
            contributions = bond_combat_bonus(sheet, encounter)
        self.assertEqual(contributions[0].value, 6)  # combat_bonus 3 x multiplier 2


class BondBonusTests(TestCase):
    """Tests for bond_bonus (protection-scoped) service (#2021, #3957)."""

    @classmethod
    def setUpTestData(cls):
        RelationshipTierFactory(tier_number=1, combat_bonus=1)
        RelationshipTierFactory(tier_number=3, combat_bonus=3)
        BondCombatConfig.objects.update_or_create(pk=1, defaults={"min_tier": 2})

    def test_no_sheet_data_returns_zero(self):
        """Actor/protected with no sheet -> 0."""
        actor = MagicMock()
        actor.character_sheet = None
        protected = MagicMock()
        protected.character_sheet = None
        self.assertEqual(bond_bonus(actor, protected), 0)
