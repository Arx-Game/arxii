"""Defense variations of the shared boss scenario (#5424, spec Verification 4 and 6).

A player defends against an NPC blow with a defense roll. A Success or better avoids the hit.
A defense that misses by one step makes the NPC's blow a Success, and one that misses by two or
more makes it a crit; that grade caps the toughness roll the hit is then met with. A barrier
mage's pool absorbs instead of letting the roll avoid the hit. Every test is a variation of
``BossFightScenarioCase``: one piece of the fight changes (a forced defense roll, a held pool, a
dodge cost) and what the tank lost is read back.

The ladder the evasion cost climbs (Minor, Moderate, Large) and the barrier pool (40 at level 3)
come from the placeholder tables the test seeds, never from the code's output.
"""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

from django.test import override_settings
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.areas.positioning.constants import CreatureTraversal
from world.checks.constants import BOTCH_SUCCESS_LEVEL_MAX, ModifierSize
from world.checks.factories import CheckTypeFactory
from world.checks.models import CheckType
from world.checks.services import perform_check
from world.checks.test_helpers import force_check_outcome, make_check_result
from world.classes.factories import CharacterClassLevelFactory
from world.combat.models import CombatOpponentAction, CombatParticipant
from world.combat.services import _resolve_npc_action, begin_declaration_phase
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionDamageOverTimeFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.covenants.models import CharacterCovenantRole, CovenantRoleBonus
from world.magic.factories import (
    CharacterTechniqueFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueFactory,
    wire_audere_power_multipliers,
)
from world.magic.models import CharacterAnima
from world.mechanics.factories import (
    ModifierCategoryFactory,
    ModifierTargetFactory,
    MovementApplicationFactory,
    PropertyFactory,
)
from world.scenes.constants import RoundStatus
from world.seeds.modifier_values import seed_modifier_value_tables
from world.traits.factories import (
    CharacterTraitValueFactory,
    SkillTraitFactory,
    StatTraitFactory,
)
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_foundational_capabilities
from world.vitals.services import tick_round_for_targets

CHARACTER_LEVEL = 3
STRENGTH = 30
#: Health that no blow of these tests can take: only what a blow took is read.
HEALTH = 1000
#: The level of the foe whose blow it is.
FOE_LEVEL = 4
#: The barrier pool at level 3, from the seeded barrier-pool lane.
BARRIER_POOL = 40
#: What one cast of the dodging technique costs, large enough that a share of it is whole points.
DODGE_COST = 20
#: The leak a barrier lets through on a Success, as a percent of what it would absorb.
SUCCESS_LEAK_PERCENT = 15
SUCCESS, PARTIAL, FAILURE, CRIT = 1, 0, -1, 2


def ladder_extra(base: int, steps: int) -> int:
    """The anima a dodge costs on top of ``base`` after ``steps`` earlier dodges this round:
    the sizes climb Minor, Moderate, Large, each a percent of the base, rounded up."""
    sizes = (ModifierSize.MINOR, ModifierSize.MODERATE, ModifierSize.LARGE)
    return -(-base * sizes[steps - 1] // 100) if steps else 0


class DefenseVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_modifier_value_tables()
        strength = StatTraitFactory(name="strength")
        for pk in (cls.caster_pk, cls.unthreaded_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=CHARACTER_LEVEL)
            sheet.invalidate_class_level_cache()
            CharacterTraitValueFactory(character=sheet, trait=strength, value=STRENGTH)
            vitals = CharacterVitals.objects.get(character_sheet=sheet)
            vitals.health = vitals.max_health = vitals.base_max_health = HEALTH
            vitals.save()
        cls.blink_check_pk = cls._give_the_evasion_tank_a_dodge()
        flush_cache()

    @classmethod
    def _give_the_evasion_tank_a_dodge(cls) -> int:
        """Blink Step, a technique marked ``teleport`` that grants the ``traversal`` capability
        at 4 and costs ``DODGE_COST`` anima, and the staff-authored application that dodges by
        it. Returns the primary key of the check its cast rolls."""
        with override_settings(SEED_SAMPLE_CONTENT=True):
            ensure_foundational_capabilities()
        traversal = CapabilityTypeFactory(name="traversal", innate_level_tenths=0)
        teleport = PropertyFactory(name="teleport")
        MovementApplicationFactory(
            name="Evade",
            capability=traversal,
            required_effect_property=teleport,
            dodges=True,
            way_of_moving=CreatureTraversal.BLINKS,
        )
        check_type = CheckTypeFactory(name="Blink Cast")
        blink_step = TechniqueFactory(
            name="Blink Step",
            anima_cost=DODGE_COST,
            intensity=1,
            control=1,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        blink_step.properties.add(teleport)
        TechniqueCapabilityGrantFactory(
            technique=blink_step, capability=traversal, base_value=4, intensity_multiplier=0
        )
        evasion = ObjectDB.objects.get(pk=cls.tank_pks["evasion"])
        CharacterTechniqueFactory(character=evasion.sheet_data, technique=blink_step)
        return check_type.pk

    # -- what the boss does ----------------------------------------------------------

    def start(self, *, foe_level: int = FOE_LEVEL) -> None:
        boss = self.boss()
        boss.level = foe_level
        boss.save()
        if self.encounter().round_number == 0:
            self.open_fight()
        else:
            self.next_round()

    def next_round(self) -> None:
        """End the round and open the next, as the game does between rounds."""
        encounter = self.encounter()
        encounter.status = RoundStatus.BETWEEN_ROUNDS
        encounter.save(update_fields=["status"])
        begin_declaration_phase(encounter)

    def participant(self, character) -> CombatParticipant:
        return CombatParticipant.objects.get(
            character_sheet=character.sheet_data, encounter=self.encounter()
        )

    def health(self, character) -> int:
        return CharacterVitals.objects.get(character_sheet=character.sheet_data).health

    def anima(self, character) -> int:
        return CharacterAnima.objects.get(character=character.sheet_data).current

    def fill_anima(self, character, amount: int = 200) -> None:
        anima = CharacterAnima.objects.get(character=character.sheet_data)
        anima.current = anima.maximum = amount
        anima.save()

    def attack(self, character, kind: str, defense: Callable[..., Any]) -> None:
        """The boss's attack of ``kind`` at ``character``, defended by the roll ``defense``."""
        encounter = self.encounter()
        action = CombatOpponentAction.objects.create(
            opponent=self.boss(),
            round_number=encounter.round_number,
            threat_entry=self.threat(kind),
        )
        action.targets.add(self.participant(character))
        _resolve_npc_action(self.boss(), action, None, defense)

    @staticmethod
    def at_level(level: int, calls: list[dict[str, Any]] | None = None):
        """A defense roll that lands at ``level`` and keeps the arguments of every roll it is
        asked for (the defense roll first, then the toughness roll a hit is met with)."""

        def roll(*_args: object, **kwargs: Any):
            if calls is not None:
                calls.append(kwargs)
            return make_check_result(level)

        return roll

    @contextmanager
    def blinking(self, level: int = SUCCESS):
        """The dodging technique's own roll lands at ``level``: Success gives strength 4."""
        roll = make_check_result(level, check_type=CheckType.objects.get(pk=self.blink_check_pk))
        with patch("world.combat.services.movement_use.roll_technique", return_value=roll):
            yield

    # -- Verification 6: evasion ----------------------------------------------------

    def test_evasion_cost_ramps_against_swarm(self) -> None:
        """An evasion tank dodges every attack of a swarm, and each dodge after the first in a
        round costs a rising extra step of anima: the cast's own price, then that and a Minor
        share of it, then that and a Moderate share. Every dodge's roll avoids its hit."""
        tank = self.tank("evasion")
        self.start()
        self.fill_anima(tank)
        spent = []
        with self.blinking():
            for _ in range(3):
                before = self.anima(tank)
                self.attack(tank, "blow", self.at_level(SUCCESS))
                spent.append(before - self.anima(tank))

        self.assertEqual(
            spent,
            [
                DODGE_COST,
                DODGE_COST + ladder_extra(DODGE_COST, 1),
                DODGE_COST + ladder_extra(DODGE_COST, 2),
            ],
        )
        self.assertLess(spent[0], spent[1])
        self.assertLess(spent[1], spent[2])
        self.assertEqual(self.health(tank), HEALTH, "a Success on the defense roll avoids the hit")

    def test_mitigation_tank_takes_more_conditions(self) -> None:
        """Against the same dice, the evasion tank's dodge lifts some defense rolls to a Success
        that leave the mitigation tank's a Partial Success. The avoided hit applies no
        condition, so across the whole spread of dice the mitigation tank is left with more."""
        evasion, mitigation = self.tank("evasion"), self.tank("mitigation")
        self.start()
        template = self.threat("condition").conditions_applied.get()

        def conditioned(tank, roll: int) -> bool:
            ConditionInstance.objects.filter(target=tank, condition=template).delete()
            self.fill_anima(tank)
            participant = self.participant(tank)
            participant.reactions_used = 0
            participant.save(update_fields=["reactions_used"])
            with (
                patch("world.checks.services.random.randint", return_value=roll),
                self.blinking(),
            ):
                self.attack(tank, "condition", None)
            return ConditionInstance.objects.filter(target=tank, condition=template).exists()

        rolls = range(1, 101)
        evasion_hit = [roll for roll in rolls if conditioned(evasion, roll)]
        mitigation_hit = [roll for roll in rolls if conditioned(mitigation, roll)]

        self.assertTrue(set(evasion_hit) <= set(mitigation_hit))
        self.assertGreater(len(mitigation_hit), len(evasion_hit))

    # -- Verification 6: barrier ----------------------------------------------------

    def give_barrier(self, character, *, refill_percent: int = 100) -> ConditionInstance:
        """A barrier on ``character``: a pool full at the barrier-pool lane's value for her
        level, refilling ``refill_percent`` of it each round, 2 anima for each blow it takes."""
        template = ConditionTemplateFactory(
            name=f"<placeholder> Barrier {character.pk}",
            barrier_refill_percent=refill_percent,
            reactive_anima_cost=2,
        )
        return ConditionInstanceFactory(
            condition=template, target=character, absorb_remaining=BARRIER_POOL
        )

    def test_barrier_holds_scattered_breaks_focused(self) -> None:
        """The same three blows on a barrier mage: one in each of three rounds meets a pool
        that refilled in between, so it wears each down; all three in one round empty it by the
        second and the third meets an empty pool, which her defense roll then answers as it
        would a blow with no barrier. Anima is paid only for a blow that reaches the pool, and a
        critical defense deflects a blow with no loss and no anima."""
        tank = self.tank("barrier")
        self.start()
        self.fill_anima(tank)
        pool = self.give_barrier(tank)

        scattered_start = self.health(tank)
        for number in range(3):
            if number:
                self.next_round()
                refilled = ConditionInstance.objects.get(pk=pool.pk).absorb_remaining
                self.assertEqual(refilled, BARRIER_POOL)
            self.attack(tank, "blow", self.at_level(SUCCESS))
        scattered = scattered_start - self.health(tank)
        scattered_anima = 200 - self.anima(tank)

        self.next_round()
        self.fill_anima(tank)
        focused_start = self.health(tank)
        for _ in range(3):
            self.attack(tank, "blow", self.at_level(SUCCESS))
        focused = focused_start - self.health(tank)
        focused_anima = 200 - self.anima(tank)

        # The level 4 foe's blow climbs by a Slight share (0.06 of a level) each round past the
        # first, and the Success on her toughness roll takes 0.3 off it. A level 3.7 blow reads
        # 38 of the 30 to 46 range, so a 40 point pool would absorb 38, but 15 percent of that
        # leaks (5): the pool takes 33 and 5 gets through. Her toughness is half her level's
        # points, 17 of 34, which is 0.94 of a level, and the blows stand about 3 levels above
        # it: the seeded gap table mitigates 5 percent there, and a few points never lose one
        # to it. Rounds 2 and 3 are levels 3.76 and 3.82, blows of 39 and 40, and let 5
        # and 6 through. Round 4 is level 3.88, a blow of 41: the full pool takes 34 (40 less a
        # leak of 6) and 7 gets through; the pool is left 6, which takes 6 of the second blow
        # and lets 35 through, 33 once 5 percent of it is mitigated; the third finds the pool
        # empty, so her Success avoids it.
        self.assertEqual(scattered, 5 + 5 + 6)
        self.assertEqual(focused, 7 + 33)
        self.assertEqual(scattered_anima, 3 * 2, "each scattered blow reaches the pool")
        self.assertEqual(
            focused_anima, 2 * 2, "the third blow finds the pool empty and pays nothing"
        )
        self.assertEqual(ConditionInstance.objects.get(pk=pool.pk).absorb_remaining, 0)

        self.next_round()
        self.fill_anima(tank)
        refilled = ConditionInstance.objects.get(pk=pool.pk).absorb_remaining
        before = self.health(tank)
        self.attack(tank, "blow", self.at_level(CRIT))
        self.assertEqual(self.health(tank), before, "a critical defense deflects the blow")
        self.assertEqual(ConditionInstance.objects.get(pk=pool.pk).absorb_remaining, refilled)
        self.assertEqual(self.anima(tank), 200, "a deflected blow never reaches the pool")

    # -- the stance -------------------------------------------------------------------

    def test_stance_held_across_rounds(self) -> None:
        """Dropping the dodge stance keeps it dropped in every later round; setting a dodge
        again turns it back on. The planned landing is each round's own."""
        tank = self.tank("evasion")
        self.start()

        told = self.web(tank, "combat_dodge", dodge=False)
        self.assertTrue(told.detail.success)
        for _ in range(2):
            self.next_round()
            self.assertFalse(self.participant(tank).dodge_enabled)
        self.assertTrue(self.web(tank, "combat_dodge").detail.success)
        self.next_round()

        self.assertTrue(self.participant(tank).dodge_enabled)

    # -- the style skill ----------------------------------------------------------------

    def test_style_skill_reaches_toughness(self) -> None:
        """The combat style's skill counts on the defense roll and on the toughness roll a hit
        is met with, as it does on every other combat roll."""
        tank = self.tank("mitigation")
        style = tank.sheet_data.combat_style
        style.skill = SkillTraitFactory(name="Scenario Guard Skill")
        style.save()
        skill_id = style.skill_id
        self.start()
        calls: list[dict[str, Any]] = []

        self.attack(tank, "blow", self.at_level(PARTIAL, calls))

        self.assertEqual(len(calls), 2, "a defense roll, then the toughness roll of the hit")
        for call in calls:
            self.assertIn(skill_id, [term.trait.pk for term in call["extra_traits"]])

    # -- flat damage ------------------------------------------------------------------

    def test_dot_tick_is_mitigated_by_toughness(self) -> None:
        """A poison's tick is a flat amount with no damage level of its own. It is read back
        into the level whose range holds it and meets the target's toughness, so a character
        whose vow toughens her loses less to the same tick than the unthreaded one, and both
        lose less than the amount."""
        amount = 20
        template = ConditionTemplateFactory(name="<placeholder> Bleeding")
        ConditionDamageOverTimeFactory(
            condition=template, damage_type=DamageTypeFactory(name="Bleed"), base_damage=amount
        )
        tank = self.tank("mitigation")
        role = CharacterCovenantRole.objects.get(
            character_sheet=tank.sheet_data, engaged=True
        ).covenant_role
        CovenantRoleBonus.objects.create(
            covenant_role=role,
            modifier_target=ModifierTargetFactory(
                name="toughness", category=ModifierCategoryFactory(name="combat")
            ),
            bonus_per_level=1,
            size=ModifierSize.MASSIVE,
        )
        flush_cache()
        lost = {}
        for name, character in (("bare", self.unthreaded()), ("sworn", self.tank("mitigation"))):
            apply_condition(character, template)
            before = self.health(character)
            tick_round_for_targets([character])
            lost[name] = before - self.health(character)

        self.assertLess(lost["bare"], amount)
        self.assertLess(lost["sworn"], lost["bare"])

    # -- covenant terms ------------------------------------------------------------------

    def test_covenant_defense_terms_reach_the_defense_roll(self) -> None:
        """A sized vow bonus on defense is a level term, which adds no points through the modifier
        seam; the defense roll counts it as points at her level's width, and the toughness roll
        does not."""
        tank = self.tank("mitigation")
        self.start()
        plain: list[dict[str, Any]] = []
        self.attack(tank, "blow", self.at_level(PARTIAL, plain))

        role = CharacterCovenantRole.objects.get(
            character_sheet=tank.sheet_data, engaged=True
        ).covenant_role
        CovenantRoleBonus.objects.create(
            covenant_role=role,
            modifier_target=ModifierTargetFactory(
                name="defense", category=ModifierCategoryFactory(name="combat")
            ),
            bonus_per_level=1,
            size=ModifierSize.MASSIVE,
        )
        flush_cache()
        sworn: list[dict[str, Any]] = []
        self.attack(tank, "blow", self.at_level(PARTIAL, sworn))

        self.assertGreater(sworn[0]["extra_modifiers"], plain[0]["extra_modifiers"])
        self.assertEqual(sworn[1]["extra_modifiers"], plain[1]["extra_modifiers"])

    # -- Audere ----------------------------------------------------------------------------

    def test_audere_never_botches(self) -> None:
        """While in Audere no check botches: a roll forced to a botch comes out a plain failure.
        Out of Audere the same roll is a botch."""
        audere, _majora = wire_audere_power_multipliers()
        character = self.unthreaded()
        check_type = CheckTypeFactory(name="Scenario Audere Check")
        botch = CheckOutcome.objects.filter(success_level__lte=BOTCH_SUCCESS_LEVEL_MAX).first()

        with force_check_outcome(botch):
            outside = perform_check(character, check_type, target_difficulty=0)
        apply_condition(character, audere)
        with force_check_outcome(botch):
            inside = perform_check(character, check_type, target_difficulty=0)

        self.assertLessEqual(outside.success_level, BOTCH_SUCCESS_LEVEL_MAX)
        self.assertGreater(inside.success_level, BOTCH_SUCCESS_LEVEL_MAX)
