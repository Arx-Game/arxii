"""E2E journey test: 3-PC party vs a factory-composed boss (#2095).

Walks the DoD beat sequence via ``resolve_round`` against a ``BossFightScenarioFactory``
encounter: solo hits -> combo break-bar break -> vulnerability window -> phase 2 transition
(reinforcement adds) -> phase 3 transition (enrage) -> a break-bar re-break -> the party
finishing the boss off while still inside the reopened vulnerability window.

A hit's damage is read from the per-level range and mitigated by the boss's toughness
(#5424), so this journey states no damage numbers. The boss starts with 1000 health and the
test sets its health just above a phase trigger before the round that should cross it, so each
transition is deterministic: any landed hit deals at least 1.

Break-bar depletion uses the #2642 diversity-weighted formula (``assess_break_bar``): 1 unit
per distinct (actor, kind) pair this round, doubled to 2 for a (kind, effect_type) pair's
first-ever occurrence in the encounter, plus a landed combo's flat ``bonus_damage``. A combo
rider needs the attack to land (#5424), so every offense roll here is a Success.

Enemy-NPC condition application: a boss attack with ``conditions_applied`` lands that
condition on the targeted PC, never on the boss itself.
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock

from django.test import TestCase

from world.checks.test_helpers import make_check_result
from world.combat.constants import OpponentStatus, OpponentTier
from world.combat.factories import BossFightScenarioFactory
from world.combat.models import CombatOpponentAction, CombatRoundAction
from world.combat.services import _resolve_npc_action, resolve_round, upgrade_action_to_combo
from world.combat.test_helpers import seed_damage_levels
from world.conditions.models import ConditionInstance
from world.scenes.constants import RoundStatus
from world.vitals.models import CharacterVitals


def _offense_check_fn(*args: object, **kwargs: object) -> MagicMock:
    """Fixed success_level=1 -> DamageSuccessLevelMultiplier's 1.00 row."""
    return make_check_result(1)


def _defense_check_fn(*args: object, **kwargs: object) -> MagicMock:
    """Fixed success_level=0 on every roll: a Partial Success defense misses by one step, so the
    blow lands as an NPC Success, and the Partial toughness roll answers it. Isolates enrage."""
    return make_check_result(0)


class BossFightJourneyTest(TestCase):
    """3-PC party vs a factory-composed boss: the full break-bar/phase/enrage journey."""

    BOSS_HEALTH = 1000

    @classmethod
    def setUpTestData(cls) -> None:
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.scenario = BossFightScenarioFactory.create(num_pcs=3)
        self.encounter = self.scenario.encounter
        self.opponent = self.scenario.opponent
        self.opponent.health = self.opponent.max_health = self.BOSS_HEALTH
        self.opponent.save(update_fields=["health", "max_health"])
        self.participants = self.scenario.participants
        self.techniques = self.scenario.techniques
        self.combo = self.scenario.combo

    def _declare_round(
        self, round_number: int, *, combo_pcs: tuple[int, ...] = ()
    ) -> list[CombatRoundAction]:
        """Declare one solo/combo focused action per PC for the given round.

        ``resolve_round`` always transitions the encounter to BETWEEN_ROUNDS
        (or COMPLETED) on return, so every round after the first must reopen
        DECLARING before actions can be resolved again.
        """
        if round_number > 1:
            self.encounter.refresh_from_db()
            self.encounter.round_number = round_number
            self.encounter.status = RoundStatus.DECLARING
            self.encounter.save(update_fields=["round_number", "status"])
        actions = []
        for participant, technique in zip(self.participants, self.techniques, strict=True):
            actions.append(
                CombatRoundAction.objects.create(
                    participant=participant,
                    round_number=round_number,
                    focused_category=technique.action_category,
                    focused_action=technique,
                    focused_opponent_target=self.opponent,
                )
            )
        # Declare the complete composition before validating upgrade-time combo
        # eligibility. Partial declarations cannot legitimately save a combo FK.
        for i in combo_pcs:
            upgrade_action_to_combo(actions[i], self.combo)
        return actions

    def _set_boss_health(self, health: int) -> None:
        self.opponent.refresh_from_db()
        self.opponent.health = health
        self.opponent.save(update_fields=["health"])

    def _damage_taken_from(self, entry: object, *, round_number: int) -> int:
        """Health PC3 loses to one direct NPC hit with ``entry``, fixed defense roll.

        Reads PC3's health immediately before and after the call, so damage the
        boss's auto-selected round attacks dealt to PC3 earlier is not counted.
        """
        participant = self.participants[2]
        vitals = CharacterVitals.objects.get(character_sheet=participant.character_sheet)
        health_before = vitals.health
        action = CombatOpponentAction.objects.create(
            opponent=self.opponent,
            round_number=round_number,
            threat_entry=entry,
        )
        action.targets.add(participant)
        _resolve_npc_action(
            self.opponent,
            action,
            defense_check_type=None,
            defense_check_fn=_defense_check_fn,
        )
        vitals.refresh_from_db()
        return health_before - vitals.health

    def _assert_enrage_scales_a_blow(self, *, round_number: int) -> None:
        """The same blow at the same moment, once enraged and once with the multiplier lifted.

        Armor wear from the earlier rounds can move the mitigation, so the round-1 baseline is
        not the figure to compare with.
        """
        enraged_damage = self._damage_taken_from(
            self.scenario.flat_entry, round_number=round_number
        )
        self.opponent.refresh_from_db()
        self.opponent.damage_multiplier = Decimal("1.00")
        self.opponent.save(update_fields=["damage_multiplier"])
        plain_damage = self._damage_taken_from(self.scenario.flat_entry, round_number=round_number)
        self.assertGreater(plain_damage, 0)
        self.assertEqual(
            enraged_damage,
            int(plain_damage * Decimal("2.50")),
            "an enraged hit is the same blow at 2.50x",
        )

    def _resolve(self) -> object:
        return resolve_round(
            self.encounter,
            offense_check_fn=_offense_check_fn,
        )

    def test_boss_fight_journey(self) -> None:
        """Walk every DoD beat in order: hit -> break -> vuln -> phase 2 ->
        phase 3 (enrage) -> re-break -> win inside the reopened vulnerability window.
        """
        # --- Round 1: solo hits land and the boss is still in phase 1. ---
        self._declare_round(1)
        self._resolve()

        self.opponent.refresh_from_db()
        self.assertLess(self.opponent.health, self.BOSS_HEALTH, "solo hits land (no soak wall)")
        self.assertEqual(self.opponent.current_phase, 1)

        # Baseline enrage measurement (opponent.damage_multiplier is still 1.0):
        # a direct NPC attack via the flat threat entry, forced to a fixed
        # success_level=0 defense roll so only the enrage multiplier varies.
        baseline_damage = self._damage_taken_from(self.scenario.flat_entry, round_number=1)
        self.assertGreater(baseline_damage, 0, "a pre-enrage NPC hit deals damage")

        # Enemy-NPC condition application: the boss's Venom Bite entry
        # (conditions_applied=[condition_template]) landing on a PC target.
        condition_action = CombatOpponentAction.objects.create(
            opponent=self.opponent,
            round_number=1,
            threat_entry=self.scenario.condition_entry,
        )
        condition_action.targets.add(self.participants[0])
        _resolve_npc_action(
            self.opponent,
            condition_action,
            defense_check_type=None,
            defense_check_fn=_defense_check_fn,
        )

        # --- Round 2: combo lands. Break bar hits 0; vulnerability window opens. ---
        health_before_combo = self.opponent.health
        self._declare_round(2, combo_pcs=(0, 1))
        self._resolve()

        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.break_bar_current, 0)
        self.assertGreater(self.opponent.vulnerability_rounds_remaining, 0)
        self.assertLess(self.opponent.health, health_before_combo)
        self.assertEqual(self.opponent.current_phase, 1, "phase-2 trigger not yet crossed")

        # --- Round 3: the boss sits just above phase 2's 70% trigger, so any landed hit
        # crosses it. Phase 2 transition: adds spawn. ---
        self._set_boss_health(int(self.BOSS_HEALTH * 0.7) + 1)
        self._declare_round(3)
        self._resolve()

        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.current_phase, 2)
        reinforcement_count = self.opponent.encounter.opponents.filter(
            tier=OpponentTier.MOOK,
            name=self.scenario.reinforcement_template.name,
        ).count()
        self.assertEqual(reinforcement_count, 2, "phase-2 transition should spawn its adds")

        # --- Round 4: just above phase 3's 30% trigger, a combo crosses it. Enrage stamped. ---
        self._set_boss_health(int(self.BOSS_HEALTH * 0.3) + 1)
        self._declare_round(4, combo_pcs=(0, 1))
        self._resolve()

        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.current_phase, 3)
        self.assertEqual(self.opponent.damage_multiplier, Decimal("2.50"))

        self._assert_enrage_scales_a_blow(round_number=4)

        # Enemy-NPC condition application (round 1's Venom Bite hit PC1): conditions_applied
        # flows NPC-attack -> PC target, never PC/boss-ward.
        pc1_character = self.participants[0].character_sheet.character
        self.assertTrue(
            ConditionInstance.objects.filter(
                target=pc1_character,
                condition=self.scenario.condition_template,
            ).exists(),
            "the boss's conditions_applied threat entry should land its condition on the PC target",
        )

        # --- Round 5: re-break phase 3's bar via the distinct-chip path (no combo
        # needed) -> a second, final vulnerability window opens. ---
        self._declare_round(5)
        self._resolve()

        self.opponent.refresh_from_db()
        self.assertEqual(self.opponent.break_bar_current, 0)
        self.assertEqual(self.opponent.vulnerability_rounds_remaining, 2)
        self.assertEqual(self.opponent.current_phase, 3, "no further phase to transition into")

        # --- Round 6: vulnerable again — the party finishes the boss off. ---
        self._set_boss_health(1)
        self._declare_round(6)
        self._resolve()

        self.opponent.refresh_from_db()
        self.assertLessEqual(self.opponent.health, 0)
        self.assertEqual(self.opponent.status, OpponentStatus.DEFEATED)
        self.assertGreater(
            self.opponent.vulnerability_rounds_remaining,
            0,
            "the killing blow should have landed while still inside the vulnerability window",
        )
