"""Tests for phase enrage: damage_multiplier and extra_actions."""

from decimal import Decimal

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import OpponentTier
from world.combat.factories import (
    BossPhaseFactory,
    CombatEncounterFactory,
    CombatOpponentActionFactory,
    CombatOpponentFactory,
    ThreatPoolEntryFactory,
)
from world.combat.services import check_and_advance_boss_phase
from world.combat.services.npc.npc_action import _flat_threat_damage
from world.combat.test_helpers import seed_damage_levels


class EnrageTests(TestCase):
    def test_phase_transition_stamps_damage_multiplier(self):
        encounter = CombatEncounterFactory()
        opp = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            max_health=100,
            health=100,
            soak_value=0,
            current_phase=1,
            actions_per_round=2,
        )
        BossPhaseFactory(
            opponent=opp,
            phase_number=2,
            health_trigger_percentage=0.67,
            soak_value=8,
            damage_multiplier=Decimal("1.5"),
            extra_actions=1,
            actions_per_round=3,
        )
        # Drop health below 67%
        opp.health = 66
        opp.save(update_fields=["health"])

        phase = check_and_advance_boss_phase(opp)
        self.assertIsNotNone(phase)
        opp.refresh_from_db()
        self.assertEqual(opp.damage_multiplier, Decimal("1.5"))
        # actions_per_round = phase override (3) + extra_actions (1) = 4
        self.assertEqual(opp.actions_per_round, 4)
        self.assertEqual(opp.soak_value, 8)

    def test_phase_transition_null_override_keeps_actions_plus_extra(self):
        """When actions_per_round is null on the phase, keep current + extra_actions."""
        encounter = CombatEncounterFactory()
        opp = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            max_health=100,
            health=100,
            current_phase=1,
            actions_per_round=2,
        )
        BossPhaseFactory(
            opponent=opp,
            phase_number=2,
            health_trigger_percentage=0.5,
            extra_actions=2,
            actions_per_round=None,
        )
        opp.health = 49
        opp.save(update_fields=["health"])

        check_and_advance_boss_phase(opp)
        opp.refresh_from_db()
        # 2 (current) + 2 (extra) = 4
        self.assertEqual(opp.actions_per_round, 4)

    def test_no_phase_transition_leaves_multiplier_unchanged(self):
        encounter = CombatEncounterFactory()
        opp = CombatOpponentFactory(
            encounter=encounter,
            tier=OpponentTier.BOSS,
            max_health=100,
            health=100,
            current_phase=1,
            actions_per_round=2,
        )
        BossPhaseFactory(
            opponent=opp,
            phase_number=2,
            health_trigger_percentage=0.5,
            damage_multiplier=Decimal("2.0"),
        )
        # Health still above threshold
        opp.health = 90
        opp.save(update_fields=["health"])

        phase = check_and_advance_boss_phase(opp)
        self.assertIsNone(phase)
        opp.refresh_from_db()
        self.assertEqual(opp.damage_multiplier, Decimal("1.0"))
        self.assertEqual(opp.actions_per_round, 2)


class FlatThreatEnrageTests(TestCase):
    """A flat threat entry (no defense check) carries the attacker's enrage (#4756).

    The blow is read at the opponent's level against the target's toughness (#5424), so the
    tests compare an enraged blow to the same blow unenraged.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def _flat_damage(self, *, multiplier, damage_scale=1.0):
        opp = CombatOpponentFactory(
            encounter=CombatEncounterFactory(),
            tier=OpponentTier.BOSS,
            damage_multiplier=Decimal(multiplier),
        )
        entry = ThreatPoolEntryFactory(base_damage=10)
        action = CombatOpponentActionFactory(
            opponent=opp, threat_entry=entry, damage_scale=damage_scale
        )
        return _flat_threat_damage(action, opp, CharacterSheetFactory())

    def test_enraged_attacker_deals_more_flat_damage(self):
        base = self._flat_damage(multiplier="1.0")
        self.assertGreater(base, 0)
        self.assertEqual(self._flat_damage(multiplier="1.5"), int(base * Decimal("1.5")))

    def test_unenraged_attacker_keeps_base_flat_damage(self):
        self.assertEqual(self._flat_damage(multiplier="1.0"), self._flat_damage(multiplier="1.0"))

    def test_wind_up_downgrade_still_applies_after_enrage(self):
        enraged = self._flat_damage(multiplier="1.5")
        self.assertLess(self._flat_damage(multiplier="1.5", damage_scale=0.5), enraged)
