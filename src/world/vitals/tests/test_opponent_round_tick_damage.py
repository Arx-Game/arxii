"""Round-tick DoT damage reaches an NPC opponent, which has no vitals (#4572)."""

from __future__ import annotations

from django.test import TestCase
from evennia import create_object

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import OpponentStatus
from world.combat.factories import CombatEncounterFactory, CombatOpponentFactory
from world.combat.services.damage.interception import apply_damage_to_opponent
from world.conditions.factories import (
    ConditionDamageInteractionFactory,
    ConditionDamageOverTimeFactory,
    ConditionResistanceModifierFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.conditions.types import RoundTickResult
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.services import _apply_round_tick_damage, tick_round_for_targets

#: What a tick of 6 does to a level 1 opponent: any amount below 12.5 reads as damage level 1, and
#: level 1 against its level 1 toughness loses 40 percent, so 6 x 0.6 is 3.6 (#5424).
BURN_LANDS = 4


class OpponentRoundTickDamageTests(TestCase):
    """A bleed/burn/poison on an opponent debits the CombatOpponent's health."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.fire = DamageTypeFactory(name="Opponent Tick Fire")
        cls.burning = ConditionTemplateFactory(name="Opponent Tick Burning")
        ConditionDamageOverTimeFactory(
            condition=cls.burning,
            damage_type=cls.fire,
            base_damage=6,
            scales_with_severity=False,
            scales_with_stacks=False,
        )
        cls.brittle = ConditionTemplateFactory(name="Opponent Tick Brittle")
        ConditionDamageInteractionFactory(
            condition=cls.brittle,
            damage_type=cls.fire,
            damage_modifier_percent=50,
            removes_condition=True,
        )
        cls.ward = ConditionTemplateFactory(name="Opponent Tick Fire Ward")
        ConditionResistanceModifierFactory(
            condition=cls.ward, damage_type=cls.fire, modifier_value=4
        )

    def setUp(self) -> None:
        # Built per test: the opponent's body caches its condition handler, so a
        # shared one would carry applied conditions across tests.
        self.encounter = CombatEncounterFactory()
        self.opponent = CombatOpponentFactory(encounter=self.encounter, health=50, max_health=50)
        self.body = self.opponent.objectdb

    def test_dot_condition_hurts_opponent_at_round_end(self) -> None:
        """A burning opponent loses what the DoT's base damage comes to through the round tick."""
        apply_condition(self.body, self.burning)
        tick_round_for_targets([self.body])
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.health, 50 - BURN_LANDS)

    def test_soak_does_not_stop_a_fire_tick(self) -> None:
        """An ordinary opponent's soak stops Physical damage only (#5026), so 100 of it takes
        nothing off a fire tick."""
        self.opponent.soak_value = 100
        self.opponent.save(update_fields=["soak_value"])
        _apply_round_tick_damage(self.body, RoundTickResult(damage_dealt=[(self.fire, 6)]))
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.health, 50 - BURN_LANDS)

    def test_dot_tick_does_not_probe(self) -> None:
        """A bleed is not a probing blow; it adds no probing progress."""
        _apply_round_tick_damage(self.body, RoundTickResult(damage_dealt=[(self.fire, 6)]))
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.probing_current, 0)

    def test_a_resistance_condition_lowers_the_tick(self) -> None:
        """A fire-resistance condition is part of the opponent's toughness, and a tick meets
        toughness like any flat amount (#5424). The ward's 4 points are half of level 1's 8, so
        the toughness is 1.5: a gap of -0.5 takes 50 percent off, and 6 becomes 3."""
        apply_condition(self.body, self.ward)
        _apply_round_tick_damage(self.body, RoundTickResult(damage_dealt=[(self.fire, 6)]))
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.health, 50 - 3)

    def test_multiple_damage_types_each_apply(self) -> None:
        """Every (damage_type, amount) pair in the tick lands: the acid's 3 x 0.6 is 1.8, so 2."""
        acid = DamageTypeFactory(name="Opponent Tick Acid")
        result = RoundTickResult(damage_dealt=[(self.fire, 6), (acid, 3), (None, 0)])
        _apply_round_tick_damage(self.body, result)
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.health, 50 - BURN_LANDS - 2)

    def test_dot_that_reaches_zero_defeats_opponent(self) -> None:
        """Lethal DoT follows the hit path: the opponent is defeated."""
        self.opponent.health = BURN_LANDS
        self.opponent.save(update_fields=["health"])
        _apply_round_tick_damage(self.body, RoundTickResult(damage_dealt=[(self.fire, 6)]))
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.status, OpponentStatus.DEFEATED)
        self.assertLessEqual(self.opponent.health, 0)

    def test_defeated_opponent_takes_no_further_damage(self) -> None:
        """Only an ACTIVE opponent is hurt by the tick."""
        self.opponent.status = OpponentStatus.DEFEATED
        self.opponent.save(update_fields=["status"])
        _apply_round_tick_damage(self.body, RoundTickResult(damage_dealt=[(self.fire, 6)]))
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.health, 50)

    def test_object_that_is_not_an_opponent_is_a_noop(self) -> None:
        """A vase with a DoT and no CombatOpponent row is untouched and does not raise."""
        vase = create_object("typeclasses.objects.Object", key="vase", nohome=True)
        _apply_round_tick_damage(vase, RoundTickResult(damage_dealt=[(self.fire, 6)]))
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.health, 50)

    def test_opponent_body_with_a_sheet_still_loses_opponent_health(self) -> None:
        """An opponent whose body also has a sheet with vitals is hurt on the opponent row.

        Its hits and defeat read CombatOpponent.health, so the tick must too.
        """
        vitals = CharacterVitalsFactory(
            character_sheet=CharacterSheetFactory(character=self.body), health=100, max_health=100
        )
        _apply_round_tick_damage(self.body, RoundTickResult(damage_dealt=[(self.fire, 6)]))
        self.opponent.refresh_from_db()
        vitals.refresh_from_db()
        self.assertEqual(self.opponent.health, 50 - BURN_LANDS)
        self.assertEqual(vitals.health, 100)

    def test_a_blow_runs_condition_damage_interactions_on_the_opponent(self) -> None:
        """Control: the same condition raises an ordinary hit by half and is consumed by it."""
        apply_condition(self.body, self.brittle)
        apply_damage_to_opponent(
            self.opponent, 6, probes=False, bypass_pre_apply=True, damage_type=self.fire
        )
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.health, 41)
        self.assertFalse(ConditionInstance.objects.filter(target=self.body).exists())

    def test_tick_does_not_run_condition_damage_interactions(self) -> None:
        """The PC tick runs no interaction, so the opponent tick neither: no multiplier,
        and the interacting condition is not consumed."""
        apply_condition(self.body, self.brittle)
        _apply_round_tick_damage(self.body, RoundTickResult(damage_dealt=[(self.fire, 6)]))
        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.health, 50 - BURN_LANDS)
        self.assertTrue(
            ConditionInstance.objects.filter(target=self.body, condition=self.brittle).exists()
        )
