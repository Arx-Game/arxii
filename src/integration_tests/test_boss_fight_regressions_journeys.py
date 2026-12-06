"""Regression variations of the shared boss scenario for the ten bugs of #5424.

Each test is one variation of ``BossFightScenarioCase``: it changes one piece of the fight
inside its own savepoint and asserts what the spec says should happen. A test is written
against the unfixed code first, and its failing run is the evidence the bug was real.
"""

from __future__ import annotations

from django.test import tag

from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.factories import CombatPullFactory, CombatPullResolvedEffectFactory
from world.combat.models import CombatParticipant
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.magic.constants import EffectKind, TargetKind, VitalBonusTarget
from world.magic.factories import ThreadPullEffectFactory
from world.magic.services import survivability_save_baselines
from world.traits.models import CheckOutcome

PASSIVE_DEATH = 5
PASSIVE_KNOCKOUT = 3
PULLED_DEATH = 7
PULLED_KNOCKOUT = 2


class BossFightBugRegressions(BossFightScenarioCase):
    @tag("regression")
    def test_regression_thread_saves(self) -> None:
        """Regression for #5424. A thread's passive and pulled vital bonuses reach the
        death and knockout saves, not only max health.

        The caster's vow thread is level 10, whose multiplier is 1, so a passive row of 5
        is worth 5 and a pull's snapshot of 7 is worth 7. The saves a damage event adds to
        its death and knockout rolls are read before and after the rows exist.
        """
        caster = self.caster()
        sheet = caster.sheet_data
        self.open_fight()
        (thread,) = caster.threads.threads_of_kind(TargetKind.COVENANT_ROLE)
        before = survivability_save_baselines(caster)

        # A passive row is unique per (kind, resonance, tier, minimum level), so the two
        # targets sit at minimums the level 10 thread meets.
        for min_level, target, amount in (
            (0, VitalBonusTarget.DEATH_SAVE, PASSIVE_DEATH),
            (1, VitalBonusTarget.KNOCKOUT_RESIST, PASSIVE_KNOCKOUT),
        ):
            ThreadPullEffectFactory(
                min_thread_level=min_level,
                as_vital_bonus=True,
                target_kind=TargetKind.COVENANT_ROLE,
                resonance=thread.resonance,
                tier=0,
                vital_target=target,
                vital_bonus_amount=amount,
            )
        pull = CombatPullFactory(
            participant=CombatParticipant.objects.get(
                character_sheet=sheet, encounter=self.encounter()
            ),
            tier=1,
        )
        for target, amount in (
            (VitalBonusTarget.DEATH_SAVE, PULLED_DEATH),
            (VitalBonusTarget.KNOCKOUT_RESIST, PULLED_KNOCKOUT),
        ):
            CombatPullResolvedEffectFactory(
                pull=pull,
                source_thread=thread,
                kind=EffectKind.VITAL_BONUS,
                vital_target=target,
                authored_value=amount,
                level_multiplier=1,
                scaled_value=amount,
                source_thread_level=thread.level,
            )

        # The pull service drops the handler's cached pulls when it commits one.
        caster.combat_pulls.invalidate()

        after = survivability_save_baselines(caster)

        self.assertEqual(after.death - before.death, PASSIVE_DEATH + PULLED_DEATH)
        self.assertEqual(after.knockout - before.knockout, PASSIVE_KNOCKOUT + PULLED_KNOCKOUT)

    @tag("regression")
    def test_regression_npc_makes_no_resist_roll(self) -> None:
        """Regression for #5424. A condition laid on an opponent lands without a resist roll.

        Only players roll; an NPC is a target. The unfixed code rolled the boss's resist as
        a level 1 character with no stats. Every roll is forced to Success, so a roll made
        would resist the condition; the player's own resist, in the same call, still rolls
        and still holds it off.
        """
        boss = self.boss()
        template = ConditionTemplateFactory(
            name="Scenario Resisted Condition",
            resist_check_type=CheckTypeFactory(name="Scenario Resist Check"),
            resist_difficulty_level=1,
        )
        success = CheckOutcome.objects.get(name="Success")

        with force_every_check_outcome(success) as rolled:
            on_boss = apply_condition(boss.objectdb, template, source_character=self.caster())
            boss_rolls = len(rolled.calls)
            on_player = apply_condition(self.unthreaded(), template, source_character=self.caster())

        self.assertEqual(boss_rolls, 0, "The boss rolled a resist check.")
        self.assertTrue(on_boss.success)
        self.assertTrue(
            ConditionInstance.objects.filter(target=boss.objectdb, condition=template).exists()
        )
        self.assertFalse(on_player.success, "A player's own resist roll no longer rolls.")
