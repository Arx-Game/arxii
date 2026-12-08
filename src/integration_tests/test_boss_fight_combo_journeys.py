"""Combos across rounds, finishers and bosses, varied from the shared boss scenario (#5424).

Every test is one variation of ``BossFightScenarioCase``. The party plays through the same
seams a player does: a technique declared through the action dispatch endpoint, a chain into
a combo through ``combat_combo``, then the round resolves with the rolls the test forces.
"""

from __future__ import annotations

from unittest import mock

from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory, ConsequencePoolFactory
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks import services as check_services
from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX, ModifierSize
from world.checks.factories import CheckTypeFactory
from world.checks.levels import level_share
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import BreakContributionKind
from world.combat.models import BreakBarContribution, CombatOpponent, CombatOpponentAction
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.services.npc.offense_climb import offense_climb_levels
from world.conditions.constants import Allegiance
from world.conditions.factories import ConditionCategoryFactory, ConditionTemplateFactory
from world.conditions.services import get_condition_instance
from world.fatigue.constants import EffortLevel
from world.magic.factories import (
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueFactory,
)
from world.magic.models import CharacterTechnique, Technique
from world.magic.models.techniques import TechniqueAppliedCondition
from world.mechanics.models import ModifierTarget
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.models import CheckOutcome


class ComboBossVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_modifier_value_tables()
        flush_cache()

    # -- what a player does, through the seams a player reaches -----------------

    def setUp(self) -> None:
        super().setUp()
        ModifierTarget.clear_trait_cache()
        self.addCleanup(ModifierTarget.clear_trait_cache)

    def known_technique(self, character, *, effect_type_id: int) -> Technique:
        """The technique of that effect type the character knows."""
        return CharacterTechnique.objects.get(
            character=character.sheet_data, technique__effect_type_id=effect_type_id
        ).technique

    def declare_technique(self, character, technique: Technique, opponent: CombatOpponent):
        """Declare ``technique`` at ``opponent`` the way the web client does."""
        response = self.api(self.account_of(character)).post(
            f"/api/actions/characters/{character.pk}/dispatch/",
            {
                "ref": {
                    "backend": "combat",
                    "technique_id": technique.pk,
                    "action_slot": "focused",
                },
                "kwargs": {
                    "effort_level": EffortLevel.MEDIUM,
                    "focused_opponent_target_id": opponent.pk,
                },
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def combo_character(self, slot_number: int):
        """The character who fills a slot of the scenario's combos: the caster first, the
        evasion tank second."""
        return self.caster() if slot_number == 1 else self.tank("evasion")

    def declare_slot(self, slot_number: int, combo=None) -> None:
        """The character of one combo slot declares that slot's technique at the boss."""
        combo = combo or self.combo()
        slot = combo.slots.get(slot_number=slot_number)
        character = self.combo_character(slot_number)
        technique = self.known_technique(character, effect_type_id=slot.required_action_type_id)
        self.declare_technique(character, technique, self.boss())

    def next_round(self) -> None:
        """Open the next round, as the game does between rounds."""
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            begin_declaration_phase(encounter)

    def resolve_with(self, outcome_name: str) -> None:
        """Resolve the open round with every roll landing as ``outcome_name``."""
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome_name)):
            resolve_round(self.encounter())

    def finisher_round(self, outcome_name: str, *, slots: tuple[int, ...] = (1, 2)) -> list:
        """Open the next round, have the slots' characters declare their techniques at the
        boss and chain them into the finisher, and resolve it with every roll landing as
        ``outcome_name``.

        Returns what each roll came to for the party's two combo characters, as
        ``(character pk, raw success level, success level after the guarantees)``.
        """
        real = check_services._apply_outcome_guarantees
        rolls: list[tuple[int, int, int]] = []

        def spy(character, outcome, chart, situation_ctx, check_type, **flags):
            result = real(character, outcome, chart, situation_ctx, check_type, **flags)
            if outcome is not None and result is not None:
                rolls.append((character.pk, outcome.success_level, result.success_level))
            return result

        finisher = self.finisher()
        self.next_round()
        for slot_number in slots:
            self.declare_slot(slot_number, finisher)
        for slot_number in slots:
            result = self.web(
                self.combo_character(slot_number), "combat_combo", combo_id=finisher.pk
            )
            self.assertTrue(result.detail.success, result.detail.message)
        with mock.patch.object(check_services, "_apply_outcome_guarantees", side_effect=spy):
            self.resolve_with(outcome_name)
        party = {self.caster_pk, self.tank_pks["evasion"]}
        return [roll for roll in rolls if roll[0] in party]

    def build_up(self, character) -> tuple[int, int] | None:
        """The severity and stage of a character's finisher build-up, or None."""
        instance = get_condition_instance(character, self.finisher().required_progress_condition)
        if instance is None:
            return None
        return instance.severity, instance.current_stage.stage_order

    # -- a combo set up over rounds ---------------------------------------------

    def test_combo_set_up_carries_across_rounds(self) -> None:
        """A set-up that lands builds the finisher up and keeps what it built into the next
        round; a botched set-up adds nothing and takes nothing away.

        Round 1 both characters land a set-up: stage 1. Round 2 every roll botches: stage 1
        still. Round 3 lands again: stage 2, the stage the finisher needs.
        """
        caster, tank = self.caster(), self.tank("evasion")
        self.assertIsNone(self.build_up(caster))

        self.finisher_round("Success")
        self.assertEqual(self.build_up(caster), (1, 1))
        self.assertEqual(self.build_up(tank), (1, 1))

        self.finisher_round("Critical Failure")
        self.assertEqual(self.build_up(caster), (1, 1), "A botched set-up cost a step.")
        self.assertEqual(self.build_up(tank), (1, 1))

        self.finisher_round("Success")
        self.assertEqual(self.build_up(caster), (2, 2))
        self.assertEqual(self.build_up(tank), (2, 2))

    # -- a crit ----------------------------------------------------------------

    def test_crit_feeds_break_bar(self) -> None:
        """A critical hit on the boss adds a crit contribution to its break bar, and a
        plain hit does not."""
        boss_pk = self.boss_pk
        self.next_round()
        self.declare_slot(1)
        self.resolve_with("Success")
        self.assertFalse(
            BreakBarContribution.objects.filter(
                opponent_id=boss_pk, kind=BreakContributionKind.CRIT
            ).exists()
        )
        bar_before = self.boss().break_bar_current

        self.next_round()
        self.declare_slot(1)
        self.resolve_with("Critical Success")

        crit_rows = BreakBarContribution.objects.filter(
            opponent_id=boss_pk, kind=BreakContributionKind.CRIT
        )
        self.assertEqual(crit_rows.count(), 1)
        self.assertEqual(crit_rows.get().participant.character_sheet_id, self.caster_pk)
        self.assertLess(self.boss().break_bar_current, bar_before)

    # -- the boss's offense ----------------------------------------------------

    def test_offense_climbs_each_round(self) -> None:
        """The boss's offense climbs by a slight share of a level every round past the
        first, and its defense is not part of the climb.

        The fight plays out round by round through the real round change. The level the
        boss's attack has climbed by is read in each, and it grows by the same step.
        """
        step = level_share(ModifierSize.SLIGHT, modifier_level=1, holder_level=1)
        self.assertGreater(step, 0)

        climbed = []
        for _round in range(3):
            self.next_round()
            encounter = self.encounter()
            climbed.append(offense_climb_levels(self.boss(), encounter.round_number))
            self.resolve_with("Failure")

        self.assertEqual(climbed, [0, step, step * 2])

    # -- a hold on a boss ------------------------------------------------------

    def lock_technique(self, character) -> Technique:
        """A technique the character knows that puts a clash lock on its target."""
        technique = TechniqueFactory(
            gift=GiftFactory(),
            effect_type=EffectTypeFactory(name="Scenario Lock Effect", base_power=10),
            action_template=ActionTemplateFactory(check_type=CheckTypeFactory()),
            clash_resolution_pool=ConsequencePoolFactory(),
        )
        lock = ConditionTemplateFactory(
            name="<placeholder> Scenario Lock", is_clash_lock=True, clash_lock_strength=10
        )
        TechniqueAppliedCondition.objects.create(technique=technique, condition=lock)
        CharacterTechniqueFactory(character=character.sheet_data, technique=technique)
        return technique

    def test_hold_keeps_window_open_and_stops_attack(self) -> None:
        """A hold on the boss in its window keeps the window open and the boss plans no
        attack that round.

        The boss stands in an open window of three rounds and attacks with one big blow. In
        round 1 the caster holds it with a lock technique: the boss still attacks, because
        nothing held it when it planned, and the window counts down. In round 2 the hold is
        up: the window does not count down and the boss plans nothing.
        """
        ConditionTemplateFactory(
            name="<placeholder> Scenario Calm",
            sets_allegiance=Allegiance.NEUTRAL,
            category=ConditionCategoryFactory(
                name="<placeholder> Scenario Calm Category", alters_behavior=True
            ),
        )
        boss = self.boss()
        boss.vulnerability_rounds_remaining = 3
        boss.threat_pool = self.threat("blow").pool
        boss.save(update_fields=["vulnerability_rounds_remaining", "threat_pool"])
        caster = self.caster()
        technique = self.lock_technique(caster)

        self.next_round()
        self.declare_technique(caster, technique, boss)
        self.resolve_with("Success")

        self.assertTrue(
            CombatOpponentAction.objects.filter(opponent_id=self.boss_pk, round_number=1).exists(),
            "The boss, not yet held, attacked in round 1.",
        )
        self.assertEqual(self.boss().vulnerability_rounds_remaining, 2)

        self.next_round()
        self.resolve_with("Success")

        self.assertEqual(self.boss().vulnerability_rounds_remaining, 2, "The held window ran down.")
        self.assertFalse(
            CombatOpponentAction.objects.filter(opponent_id=self.boss_pk, round_number=2).exists(),
            "The held boss attacked.",
        )

    # -- a finisher ------------------------------------------------------------

    def test_finisher_cannot_botch(self) -> None:
        """A locked-in finisher cannot botch, and stays ready until it is used.

        A set-up botches like any attack roll: round 1's rolls are all botches. Two landed
        set-ups lock the finisher in. Then every roll of the finisher round is forced to a
        botch and none of the party's rolls stays one. The finisher missed, so it is not
        used: it stays ready, and the next round it fires and is used up.
        """
        caster, tank = self.caster(), self.tank("evasion")
        botched = self.finisher_round("Critical Failure")
        self.assertTrue(botched)
        self.assertTrue(all(final <= BOTCH_SUCCESS_LEVEL_MAX for _pk, _raw, final in botched))

        self.finisher_round("Success")
        self.finisher_round("Success")
        self.assertEqual(self.build_up(caster), (2, 2))

        rolls = self.finisher_round("Critical Failure")
        self.assertEqual({pk for pk, _raw, _final in rolls}, {caster.pk, tank.pk})
        for _pk, raw, final in rolls:
            self.assertLessEqual(raw, BOTCH_SUCCESS_LEVEL_MAX)
            self.assertGreater(final, BOTCH_SUCCESS_LEVEL_MAX, "A locked-in finisher botched.")
        self.assertEqual(self.build_up(caster), (2, 2), "The finisher was used up by a miss.")

        before_finisher = self.boss().health
        self.finisher_round("Success")
        self.assertLessEqual(
            self.boss().health,
            before_finisher - self.finisher().bonus_damage,
            "The finisher did not land its bonus damage.",
        )
        self.assertIsNone(self.build_up(caster), "The finisher stayed after it fired.")
        self.assertIsNone(self.build_up(tank))
