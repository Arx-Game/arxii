"""Regression variations of the shared boss scenario for the ten bugs of #5424.

Each test is one variation of ``BossFightScenarioCase``: it changes one piece of the fight
inside its own savepoint and asserts what the spec says should happen. A test is written
against the unfixed code first, and its failing run is the evidence the bug was real.
"""

from __future__ import annotations

from django.test import override_settings, tag

from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatPullFactory,
    CombatPullResolvedEffectFactory,
    wire_flee_config,
)
from world.combat.models import CombatOpponent, CombatParticipant
from world.combat.services import begin_declaration_phase, resolve_round
from world.conditions.factories import ConditionTemplateFactory
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.magic.constants import EffectKind, TargetKind, VitalBonusTarget
from world.magic.factories import ThreadPullEffectFactory
from world.magic.models import CharacterTechnique, Technique
from world.magic.services import survivability_save_baselines
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.traits.models import CheckOutcome

PASSIVE_DEATH = 5
PASSIVE_KNOCKOUT = 3
PULLED_DEATH = 7
PULLED_KNOCKOUT = 2


class BossFightBugRegressions(BossFightScenarioCase):
    # -- what a player does, through the seams a player reaches -----------------

    def known_technique(self, character, *, effect_type_id: int) -> Technique:
        """The technique of that effect type the character knows."""
        return CharacterTechnique.objects.get(
            character=character.sheet_data, technique__effect_type_id=effect_type_id
        ).technique

    def declare_technique(self, character, technique: Technique, opponent: CombatOpponent):
        """Declare ``technique`` at ``opponent`` the way the web client does: through the
        action dispatch endpoint of the player's own account."""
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

    def declare_combo_round(self) -> None:
        """The caster and the evasion tank each declare their combo slot's technique at the
        boss, then chain it into the combo."""
        boss = self.boss()
        combo = self.combo()
        pairs = []
        for slot in combo.slots.order_by("slot_number"):
            character = self.caster() if slot.slot_number == 1 else self.tank("evasion")
            technique = self.known_technique(character, effect_type_id=slot.required_action_type_id)
            self.declare_technique(character, technique, boss)
            pairs.append(character)
        for character in pairs:
            result = self.web(character, "combat_combo", combo_id=combo.pk)
            self.assertTrue(result.detail.success, result.detail.message)

    def resolve_with(self, outcome_name: str) -> None:
        """Resolve the open round with every roll landing as ``outcome_name``."""
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome_name)):
            resolve_round(self.encounter())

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

    @tag("regression")
    def test_regression_combo_bonus_needs_a_hit(self) -> None:
        """Regression for #5424. A combo's bonus damage lands only when the attack lands.

        Round 1: the caster and the evasion tank chain their techniques into the combo and
        every roll is a Failure, so both attacks miss; the boss loses nothing. Round 2: the
        same chain with every roll a Success; the bonus lands on each attack and bypasses
        the boss's soak.
        """
        self.open_fight()
        self.declare_combo_round()
        self.resolve_with("Failure")
        self.assertEqual(self.boss().health, 100, "The combo's bonus damage landed on a miss.")

        begin_declaration_phase(self.encounter())
        self.declare_combo_round()
        self.resolve_with("Success")
        bonus = self.combo().bonus_damage
        self.assertLessEqual(self.boss().health, 100 - 2 * bonus)

    @tag("regression")
    def test_regression_flee_needs_more_than_a_plain_failure(self) -> None:
        """Regression for #5424. A flee that fails does not get the fleer out.

        Escape needs a Partial Success or better, and a Partial Success is an escape at a
        cost. Round 1: the evasion tank flees and every roll is a Failure; the tank stays
        in the fight. Round 2: the same flee at Partial Success gets the tank out. The
        seeded flee pool is keyed to the canonical outcome tiers the roll actually lands on.
        """
        with override_settings(SEED_SAMPLE_CONTENT=True):
            config = wire_flee_config()
        tank = self.tank("evasion")
        participant = CombatParticipant.objects.get(
            character_sheet=tank.sheet_data, encounter=self.encounter()
        )

        self.open_fight()
        self.assertTrue(self.web(tank, "combat_flee").detail.success)
        self.resolve_with("Failure")
        participant.refresh_from_db()
        self.assertEqual(participant.status, ParticipantStatus.ACTIVE)

        begin_declaration_phase(self.encounter())
        self.assertTrue(self.web(tank, "combat_flee").detail.success)
        self.resolve_with("Partial Success")
        participant.refresh_from_db()
        self.assertEqual(participant.status, ParticipantStatus.FLED)

        tiers = set(
            config.consequence_pool.entries.values_list(
                "consequence__outcome_tier__name", flat=True
            )
        )
        self.assertEqual(tiers, {"Partial Success", "Failure", "Critical Failure"})

    def strike_hit_modifiers(self, character, *, pulled: int) -> list[tuple[int, int | None]]:
        """Open the next round, strike the boss bare-handed and resolve it with every roll a
        Success; each roll made as ``(check type, modifiers it was handed)``, in order.

        ``pulled`` is the flat bonus of a pull the character committed this round, through
        their vow's thread; 0 commits none. Fatigue starts at nothing every round, so the
        rolls of two rounds differ only by what the pull adds.
        """
        sheet = character.sheet_data
        pool = FatiguePool.objects.get(character_sheet=sheet)
        pool.physical_current = 0
        pool.mental_current = 0
        pool.save(update_fields=["physical_current", "mental_current"])
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            begin_declaration_phase(encounter)
        encounter = self.encounter()
        result = self.web(character, "combat_strike", opponent_id=self.boss_pk)
        self.assertTrue(result.detail.success, result.detail.message)
        if pulled:
            (thread,) = character.threads.threads_of_kind(TargetKind.COVENANT_ROLE)
            pull = CombatPullFactory(
                participant=CombatParticipant.objects.get(
                    character_sheet=sheet, encounter=encounter
                ),
                tier=1,
                round_number=encounter.round_number,
            )
            CombatPullResolvedEffectFactory(
                pull=pull,
                source_thread=thread,
                kind=EffectKind.FLAT_BONUS,
                authored_value=pulled,
                level_multiplier=1,
                scaled_value=pulled,
                source_thread_level=thread.level,
            )
            character.combat_pulls.invalidate()
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")) as rolled:
            resolve_round(encounter)
        return [(call.check_type.pk, call.extra_modifiers) for call in rolled.calls]

    @tag("regression")
    def test_regression_strike_hit_roll_takes_the_pull(self) -> None:
        """Regression for #5424. A Strike's hit roll counts the flat bonus of a pull.

        The evasion tank strikes the boss bare-handed twice. Round 2 commits a pull worth
        a flat 6 through the tank's vow thread, which is always in the action while the vow
        is engaged. Exactly one roll of the round, the hit roll, is handed 6 more
        modifier points than the round before, and no other roll changes.
        """
        # The check a bare-handed Strike rolls and the maneuver catalog are staff-authored.
        ensure_maneuver_effects()
        CheckTypeFactory(name="Unarmed Attack")
        tank = self.tank("evasion")
        before = self.strike_hit_modifiers(tank, pulled=0)
        after = self.strike_hit_modifiers(tank, pulled=6)

        self.assertEqual([kind for kind, _ in before], [kind for kind, _ in after])
        added = [(b, a) for (_, b), (_, a) in zip(before, after, strict=True) if b != a]
        self.assertEqual([(a or 0) - (b or 0) for b, a in added], [6])
