"""Regression variations of the shared boss scenario for the ten bugs of #5424.

Each test is one variation of ``BossFightScenarioCase``: it changes one piece of the fight
inside its own savepoint and asserts what the spec says should happen. A test is written
against the unfixed code first, and its failing run is the evidence the bug was real.
"""

from __future__ import annotations

from django.test import override_settings, tag

from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import CheckCall, force_every_check_outcome, make_check_result
from world.combat.clash import (
    _meter_band_to_check_outcome,
    _resolution_to_check_outcome,
    outcome_to_delta,
)
from world.combat.constants import ClashResolution, OpponentTier, ParticipantStatus
from world.combat.factories import (
    ClashConfigFactory,
    ClashFactory,
    CombatPullFactory,
    CombatPullResolvedEffectFactory,
    CreatureTemplateFactory,
    wire_flee_config,
)
from world.combat.interpose_content import ensure_interpose_content
from world.combat.models import (
    CombatOpponent,
    CombatOpponentAction,
    CombatParticipant,
    PendingSelection,
)
from world.combat.services import _resolve_npc_action, begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import FORCE_FIELD_CONDITION_NAME, DurationType
from world.conditions.factories import (
    ConditionCheckModifierFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import _install_reactive_side_effects, apply_condition
from world.covenants.constants import InsightTargetKind
from world.covenants.factories import InsightTableEntryFactory, WeaknessPoolEntryFactory
from world.covenants.models import CharacterCovenantRole
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.magic.constants import EffectKind, TargetKind, TechniqueFunction, VitalBonusTarget
from world.magic.effect_palette_content import (
    REFLECT_TECHNIQUE_NAME,
    ensure_force_field_content,
    ensure_reflect_content,
)
from world.magic.factories import TechniqueFunctionTagFactory, ThreadPullEffectFactory
from world.magic.models import CharacterAnima, CharacterTechnique, Technique
from world.magic.services import survivability_save_baselines
from world.magic.services.magic_skills import resolve_cast_check
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.traits.models import CheckOutcome

PASSIVE_DEATH = 5
PASSIVE_KNOCKOUT = 3
PULLED_DEATH = 7
PULLED_KNOCKOUT = 2
WARD_BUFFER = 10


class BossFightBugRegressions(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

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

    # -- the barrier tank's ward, and a blow of the boss on it -------------------

    def ward_the_barrier_tank(self, *, once_only: bool = False) -> ConditionInstance:
        """The barrier tank under a 10-point force field that costs 1 anima each time a
        blow reaches it; ``once_only`` ends it the first time it answers one."""
        ensure_force_field_content()
        template = ConditionTemplate.objects.get(name=FORCE_FIELD_CONDITION_NAME)
        if once_only:
            template.default_duration_type = DurationType.UNTIL_USED
            template.save(update_fields=["default_duration_type"])
        tank = self.tank("barrier")
        ward = ConditionInstanceFactory(condition=template, target=tank)
        ward.absorb_remaining = WARD_BUFFER
        ward.save(update_fields=["absorb_remaining"])
        _install_reactive_side_effects(tank, template, ward)
        tank.trigger_handler.refresh()
        return ward

    def blow_on_barrier_tank(self, *defence_rolls: int) -> None:
        """The boss's big blow lands on the barrier tank, one blow for each success level in
        ``defence_rolls``. The tank's defence roll lands at that level and sets what leaks past
        her ward; her toughness roll after it is a plain Partial Success."""
        encounter = self.encounter()
        tank = self.tank("barrier")
        participant = CombatParticipant.objects.get(
            character_sheet=tank.sheet_data, encounter=encounter
        )
        for defence_roll in defence_rolls:
            rolls = iter([defence_roll, 0])

            def defence_then_toughness(*_args: object, _rolls=rolls, **_kwargs: object):
                return make_check_result(next(_rolls))

            action = CombatOpponentAction.objects.create(
                opponent=self.boss(),
                round_number=encounter.round_number,
                threat_entry=self.threat("blow"),
            )
            action.targets.add(participant)
            _resolve_npc_action(
                self.boss(),
                action,
                None,
                defence_then_toughness,
            )

    def barrier_anima(self) -> int:
        return CharacterAnima.objects.get(character_id=self.tank_pks["barrier"]).current

    @tag("regression")
    def test_regression_barrier_pays_only_when_it_absorbs(self) -> None:
        """Regression for #5424. A barrier pays anima only for a blow it takes.

        The barrier tank's ward costs 1 anima a blow. A blow her defence roll deflects with a
        critical is taken by no one: the ward absorbs none of it and the tank pays nothing. A
        blow whose roll is a Partial Success reaches the ward, which takes the buffer's 10 less
        the 30 percent that leaks past it (3), so 7, and costs the 1.
        """
        self.open_fight()
        ward = self.ward_the_barrier_tank()
        anima = self.barrier_anima()

        self.blow_on_barrier_tank(2)

        self.assertEqual(self.barrier_anima(), anima, "A barrier that absorbed nothing was paid.")
        self.assertEqual(ConditionInstance.objects.get(pk=ward.pk).absorb_remaining, WARD_BUFFER)

        self.blow_on_barrier_tank(0)

        # The blow is bigger than the buffer, so the ward would take its 10; 3 of that leaks
        # and it wears 7.
        self.assertEqual(self.barrier_anima(), anima - 1)
        self.assertEqual(
            ConditionInstance.objects.get(pk=ward.pk).absorb_remaining, WARD_BUFFER - 7
        )

    @tag("regression")
    def test_regression_once_only_barrier_is_spent_by_absorbing(self) -> None:
        """Regression for #5424. A once-only barrier ends when it takes a blow, not when it
        is rolled against and takes nothing.

        A blow her defence roll deflects with a critical leaves the barrier standing with its
        whole buffer. The next blow, at Partial Success, is absorbed and ends it.
        """
        self.open_fight()
        ward = self.ward_the_barrier_tank(once_only=True)

        self.blow_on_barrier_tank(2)

        self.assertTrue(ConditionInstance.objects.filter(pk=ward.pk).exists())
        self.assertEqual(ConditionInstance.objects.get(pk=ward.pk).absorb_remaining, WARD_BUFFER)

        self.blow_on_barrier_tank(0)

        self.assertFalse(ConditionInstance.objects.filter(pk=ward.pk).exists())

    @tag("regression")
    def test_regression_clash_crit_is_reachable(self) -> None:
        """Regression for #5424. A clash reads the canonical Critical Success as its crit.

        The clash's banding wanted a success level of 3, which the canonical outcomes
        (Critical Success is 2) never reach, so a crit was paid as the lesser "great" tier.
        On the scenario's seeded outcomes: a committed Critical Success earns the crit
        multiplier of the clash's config; the meter at its threshold and a decisive player
        win draw the Critical Success consequences; a marginal win and a meter over half way
        draw the Success ones.
        """
        config = ClashConfigFactory()
        outcome = {row.name: row for row in CheckOutcome.objects.all()}

        crit_delta = outcome_to_delta(
            check_outcome=outcome["Critical Success"], power=40, config=config
        )
        self.assertEqual(
            crit_delta, round(40 * config.quality_multiplier_critical * config.power_scale)
        )

        self.assertEqual(
            _resolution_to_check_outcome(ClashResolution.PC_DECISIVE), outcome["Critical Success"]
        )
        self.assertEqual(
            _resolution_to_check_outcome(ClashResolution.PC_MARGINAL), outcome["Success"]
        )

        clash = ClashFactory(encounter=self.encounter(), pc_win_threshold=10)
        for progress, expected in ((10, "Critical Success"), (6, "Success")):
            clash.progress = progress
            self.assertEqual(
                _meter_band_to_check_outcome(clash=clash), outcome[expected], f"progress {progress}"
            )

    @tag("regression")
    def test_regression_reads_fire_only_on_a_success(self) -> None:
        """Regression for #5424. An insight and a weakness reading come from a cast that
        succeeded, not from a cast that failed.

        The caster's technique reads the fight and her vow grants insight and reveals
        weakness. Round 1: every roll is a Failure; nothing is read and both once-per-fight
        reads stay unspent. Round 2: the same cast at Success reads the fight and the
        boss's weakness.
        """
        caster = self.caster()
        boss = self.boss()
        combo = self.combo()
        technique = self.known_technique(
            caster, effect_type_id=combo.slots.get(slot_number=1).required_action_type_id
        )
        TechniqueFunctionTagFactory(technique=technique, function=TechniqueFunction.PERCEPTION)
        technique.__dict__.pop("cached_function_tags", None)
        role = CharacterCovenantRole.objects.get(
            character_sheet=caster.sheet_data, engaged=True
        ).covenant_role
        role.grants_insight = True
        role.reveals_weakness = True
        role.save(update_fields=["grants_insight", "reveals_weakness"])
        InsightTableEntryFactory(target_kind=InsightTargetKind.SELF)
        template = CreatureTemplateFactory()
        WeaknessPoolEntryFactory(creature_template=template)
        boss.creature_template = template
        boss.tier = OpponentTier.BOSS
        boss.save(update_fields=["creature_template", "tier"])
        participant = CombatParticipant.objects.get(
            character_sheet=caster.sheet_data, encounter=self.encounter()
        )

        self.open_fight()
        self.declare_technique(caster, technique, boss)
        self.resolve_with("Failure")

        participant.refresh_from_db()
        self.assertFalse(participant.insight_used, "A failed cast read the fight.")
        self.assertFalse(participant.weakness_reading_used, "A failed cast read the weakness.")
        self.assertFalse(PendingSelection.objects.filter(participant=participant).exists())

        begin_declaration_phase(self.encounter())
        self.declare_technique(caster, technique, boss)
        self.resolve_with("Success")

        participant.refresh_from_db()
        self.assertTrue(participant.insight_used)
        self.assertTrue(participant.weakness_reading_used)
        self.assertTrue(PendingSelection.objects.filter(participant=participant).exists())

    def technique_interpose_roll(self, guardian, ward: CombatParticipant) -> CheckCall:
        """Open the next round, have ``guardian`` stand ready to protect ``ward`` with her
        protective technique, and have the boss's blow land on ``ward``; the guardian's
        cast roll, as it was made, with every roll a Failure so the blow reaches her."""
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            begin_declaration_phase(encounter)
        technique = Technique.objects.get(name=REFLECT_TECHNIQUE_NAME)
        result = self.web(
            guardian,
            "combat_interpose",
            ally_participant_id=ward.pk,
            technique_id=technique.pk,
        )
        self.assertTrue(result.detail.success, result.detail.message)
        action = CombatOpponentAction.objects.create(
            opponent=self.boss(),
            round_number=self.encounter().round_number,
            threat_entry=self.threat("blow"),
        )
        action.targets.add(ward)
        cast_check = resolve_cast_check(guardian, technique)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Failure")) as rolled:
            resolve_round(self.encounter())
        # The blow's defense roll fails and the blow reaches the ward, who rolls her toughness
        # against it; her guardian's answer is the first cast roll after that. Her own turn's
        # cast is rolled apart from it.
        rolls = rolled.calls
        defense = next(i for i, c in enumerate(rolls) if c.check_type.name == "Boss Attack Defense")
        answers = [c for c in rolls[defense + 1 :] if c.check_type == cast_check.check_type]
        self.assertTrue(answers, "The guardian did not answer.")
        return answers[0]

    @tag("regression")
    @override_settings(SEED_SAMPLE_CONTENT=True)
    def test_regression_technique_interpose_gathers_what_a_plain_roll_does(self) -> None:
        """Regression for #5424. A guardian's protective technique rolls with her conditions
        and her fatigue counted, as every other roll does.

        The barrier tank protects the caster with a Mirror Ward, two rounds running. Round 1
        she is fresh and unaffected. Round 2 a condition that helps the roll is on her and
        her physical fatigue is spent: the roll is handed the condition's points and the
        fatigue zone's penalty.
        """
        ensure_interpose_content()
        ensure_reflect_content()
        guardian = self.tank("barrier")
        CharacterTechnique.objects.get_or_create(
            character=guardian.sheet_data,
            technique=Technique.objects.get(name=REFLECT_TECHNIQUE_NAME),
        )
        ward = CombatParticipant.objects.get(
            character_sheet=self.caster().sheet_data, encounter=self.encounter()
        )
        fresh = self.technique_interpose_roll(guardian, ward)

        cast_check = resolve_cast_check(
            guardian, Technique.objects.get(name=REFLECT_TECHNIQUE_NAME)
        )
        helping = ConditionTemplateFactory(name="Scenario Steady Hands")
        ConditionCheckModifierFactory(
            condition=helping, check_type=cast_check.check_type, modifier_value=6
        )
        apply_condition(guardian, helping)
        pool = FatiguePool.objects.get(character_sheet=guardian.sheet_data)
        pool.physical_current = 10_000
        pool.save(update_fields=["physical_current"])
        spent = self.technique_interpose_roll(guardian, ward)

        self.assertGreater(spent.extra_modifiers, fresh.extra_modifiers)
        self.assertLess(spent.fatigue_penalty, fresh.fatigue_penalty)
