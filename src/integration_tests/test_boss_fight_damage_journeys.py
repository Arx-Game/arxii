"""Damage variations of the shared boss scenario (#5424, spec Verification 1 to 5).

A cast and a strike each roll an attack and then an impact roll. The damage of a hit is read
from the range of its damage level, less a flat share that toughness mitigates. Every test is a
variation of ``BossFightScenarioCase``: one piece of the fight changes (a forced roll, a hard
pull, a window on the boss, a swarm of targets) and the boss's lost health is read back.

Expected numbers come from the placeholder tables every test database has, never from the code's
output. The check lane is 18 points at level 1 and 8 more at each level after. A level 3 character
with strength 30 rates 17 + 30 = 47 points, so its attack is level 4 and 5/8, and its technique's
Large damage size adds half a level. The caster's vow makes her casts stronger by its thread's
rung, which is one level, so a hit of hers starts at level 6 and 1/8. The damage range at level 1
is 10 to 15 and grows 1.5 times per level. An impact roll adds 0, 0.3 or a whole level for a
Partial Success, a Success or a Critical Success. Mitigation is 25 percent when the damage level
is one above toughness and 15 percent at two above, between them in proportion. A boss is two
levels tougher than its own level.
"""

from __future__ import annotations

from decimal import Decimal
from itertools import pairwise
from unittest.mock import patch

from django.contrib.contenttypes.models import ContentType
from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionTargetType
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.constants import ModifierSize
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import (
    force_check_outcome,
    force_every_check_outcome,
    make_check_result,
)
from world.classes.factories import CharacterClassLevelFactory
from world.combat.factories import CombatOpponentFactory, wire_armor_soak_modifier_target
from world.combat.models import (
    BreakBarContribution,
    CombatEncounter,
    CombatOpponent,
    CombatOpponentAction,
    CombatParticipant,
    StrainBurnReach,
)
from world.combat.services import _resolve_npc_action, begin_declaration_phase, resolve_round
from world.combat.services.encounter.config import get_strain_config
from world.conditions.constants import CompulsionWant
from world.conditions.factories import (
    CompulsionFactory,
    ConditionInstanceFactory,
    ConditionResistanceModifierFactory,
    ConditionStageFactory,
    ConditionStruggleBandFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.services import apply_condition
from world.covenants.factories import VowSituationalPerkFactory
from world.covenants.models import CharacterCovenantRole, CovenantRoleBonus
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.magic.constants import PULL_TIER_SIZES, EffectKind, TargetKind
from world.magic.factories import (
    PriceFactory,
    TechniqueDamageProfileFactory,
    ThreadPullCostFactory,
    ThreadPullEffectFactory,
)
from world.magic.models import (
    CharacterAnima,
    CharacterResonance,
    CharacterTechnique,
    Technique,
    ThreadPullEffect,
)
from world.mechanics.constants import EngagementType
from world.mechanics.engagement import CharacterEngagement
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.traits.factories import CharacterTraitValueFactory, SkillTraitFactory, StatTraitFactory
from world.traits.models import CharacterTraitValue, CheckOutcome, Trait
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.models import CharacterVitals

CHARACTER_LEVEL = 3
STRENGTH = 30
#: A level 3 character's own level term on a roll: half the level 3 baseline of 34.
LEVEL_TERM_POINTS = 17
RATING = LEVEL_TERM_POINTS + STRENGTH
LEVEL_WIDTH = 8
FIRST_LEVEL_POINTS = 18
ATTACK_LEVEL = Decimal(4) + Decimal(RATING - (FIRST_LEVEL_POINTS + 3 * LEVEL_WIDTH)) / LEVEL_WIDTH
#: The cast's technique adds a Large damage size (the factory default), half a level on every lane.
TECHNIQUE_LEVELS = Decimal("0.5")
#: Her vow's blend: the width of its thread's rung, the 8 points between levels 1 and 2.
VOW_LEVELS = Decimal(1)
#: The damage level of the caster's hit before its impact roll adds a share.
HIT_LEVEL = ATTACK_LEVEL + TECHNIQUE_LEVELS + VOW_LEVELS
BOSS_TOUGHNESS = Decimal(3)
MOOK_TOUGHNESS = Decimal(3)
IMPACT_SHARE = {"Partial Success": Decimal(0), "Success": Decimal("0.3"), "Critical Success": 1}
HEALTH = 100_000
#: A placeholder health for the two characters the blow lands on (the scenario's 100 would
#: let anything survive); a level 4 blow reads 34 to 51 and at its middle is 42 or 43.
TEST_HEALTH = 50
#: The level of the foe whose blow it is.
FOE_LEVEL = 4
#: The resonance the all-in cast burns: a placeholder amount the caster's balance covers.
BURN = 6
#: A burn's reach is half the technique's intensity of 20, so 60 percent of it is BURN points.
FORCED_PERCENT = 60
STRAIN_REACH = {
    "Critical Failure": 0,
    "Failure": 25,
    "Partial Success": 50,
    "Success": 75,
    "Critical Success": 100,
}


#: The spec's damage range table, minimum and maximum, for levels 1 to 9.
DAMAGE_RANGES = (
    (10, 15),
    (15, 22),
    (22, 34),
    (34, 51),
    (51, 76),
    (76, 114),
    (114, 171),
    (171, 256),
    (257, 384),
)


def half_up(value: Decimal) -> int:
    return int(value.to_integral_value(rounding="ROUND_HALF_UP"))


def damage_bounds(level: Decimal) -> tuple[int, int]:
    """The least and greatest damage at a fractional ``level``: each end sits between the ends
    of the two whole levels either side in proportion, rounded half up."""
    whole = int(level)
    share = level - whole
    (low, high), (next_low, next_high) = DAMAGE_RANGES[whole - 1], DAMAGE_RANGES[whole]
    return (
        half_up(Decimal(low) + (next_low - low) * share),
        half_up(Decimal(high) + (next_high - high) * share),
    )


def range_midpoint(level: Decimal) -> int:
    """The damage a roll at the middle of the range reads (a forced roll reads the middle)."""
    low, high = damage_bounds(level)
    return half_up(Decimal(low) + Decimal(high - low) / 2)


def mitigated_percent(gap: Decimal) -> Decimal:
    """The seeded mitigation for a damage level ``gap`` above toughness, between its rows."""
    rows = [(-2, 80), (-1, 60), (0, 40), (1, 25), (2, 15), (3, 5), (4, 0)]
    gap = max(Decimal(-2), min(Decimal(4), gap))
    for (low, low_percent), (high, high_percent) in pairwise(rows):
        if low <= gap <= high:
            return Decimal(low_percent) + (Decimal(high_percent) - low_percent) * (gap - low)
    raise AssertionError(gap)


def expected_damage(
    impact: str, *, toughness: Decimal = BOSS_TOUGHNESS, hit_level: Decimal = HIT_LEVEL
) -> int:
    """The damage of a hit at ``hit_level`` (a cast's by default) and the impact grade named,
    rolled at the middle of the range (a forced roll has no dice, so it reads the middle)."""
    level = hit_level + Decimal(IMPACT_SHARE[impact])
    percent = mitigated_percent(level - toughness)
    return half_up(range_midpoint(level) * (100 - percent) / 100)


class DamageVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        strength = StatTraitFactory(name="strength")
        for pk in (cls.caster_pk, cls.unthreaded_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=CHARACTER_LEVEL)
            sheet.invalidate_class_level_cache()
            CharacterTraitValueFactory(character=sheet, trait=strength, value=STRENGTH)
        for technique in Technique.objects.filter(action_template__isnull=False):
            # Burning is capped by the cast's intensity, so it has some to reach with.
            technique.intensity = 20
            technique.control = 5
            technique.save()
            CheckTypeTraitFactory(
                check_type=technique.action_template.check_type, trait=strength, weight=1
            )
        flush_cache()

    # -- what a player does ----------------------------------------------------

    def declare_cast(self, character, opponent, **kwargs) -> None:
        """Declare the character's technique at ``opponent`` the way the web client does."""
        technique = CharacterTechnique.objects.filter(character=character.sheet_data).first()
        response = self.api(self.account_of(character)).post(
            f"/api/actions/characters/{character.pk}/dispatch/",
            {
                "ref": {
                    "backend": "combat",
                    "technique_id": technique.technique_id,
                    "action_slot": "focused",
                },
                "kwargs": {
                    "effort_level": EffortLevel.MEDIUM,
                    "focused_opponent_target_id": opponent.pk,
                }
                | kwargs,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def fresh_round(self) -> CombatOpponent:
        """Open the next round with the boss at full health, so a damage reads clean, and the
        caster rested. The caster's lines are recorded from here on."""
        self.watch(self.caster())
        boss = self.boss()
        boss.health = boss.max_health = HEALTH
        boss.save()
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            begin_declaration_phase(encounter)
        for pk in (self.caster_pk, self.unthreaded_pk):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            pool = FatiguePool.objects.get(character_sheet=sheet)
            pool.physical_current = pool.mental_current = 0
            pool.save()
            anima = CharacterAnima.objects.get(character=sheet)
            anima.current = anima.maximum = 50
            anima.save()
        return self.boss()

    def lost(self, boss: CombatOpponent) -> int:
        return HEALTH - CombatOpponent.objects.get(pk=boss.pk).health

    def assert_told_damage(self, *, target: str, damage: int) -> None:
        """The caster was shown the line that names the damage her cast did to ``target``."""
        self.assertShownRow(self.caster(), f"{target} for {damage} damage")

    def cast_at_boss(self, *outcomes: str, **kwargs):
        """Round of one cast of the caster's at the boss; each roll in order lands as the
        outcomes name, and any roll after the last named one is a real roll. Returns (health
        lost, the rolls made)."""
        boss = self.fresh_round()
        self.declare_cast(self.caster(), boss, **kwargs)
        names = [CheckOutcome.objects.get(name=name) for name in outcomes]
        with force_check_outcome(*names) as rolled:
            resolve_round(self.encounter())
        return self.lost(boss), rolled

    def cast_with_every_roll(self, outcome: str, **kwargs):
        boss = self.fresh_round()
        # A burn's strain roll is made when the cast is declared, so the force covers both.
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome)) as rolled:
            self.declare_cast(self.caster(), boss, **kwargs)
            resolve_round(self.encounter())
        return self.lost(boss), rolled

    # -- Verification 1: two rolls, and the crit floor -------------------------------

    def test_two_rolls_and_crit_floor(self) -> None:
        """A cast rolls its attack and then an impact roll against the target's toughness. A
        critical attack never shows an impact below Success, and a plain Success attack never
        one below Partial Success. A missed attack makes no impact roll."""
        # The first roll of the round is the boss's own defense roll; the cast's are next.
        lost, rolled = self.cast_at_boss("Success", "Success", "Failure")
        cast_check = rolled.calls[1].check_type
        self.assertEqual([call.check_type for call in rolled.calls[1:]], [cast_check] * 2)
        self.assertEqual(rolled.calls[2].target_difficulty, 34, "toughness 3, 18 + 2 x 8 points")
        self.assertEqual(lost, expected_damage("Partial Success"))
        self.assert_told_damage(target=self.boss().name, damage=lost)

        lost, _ = self.cast_at_boss("Success", "Critical Success", "Failure")
        self.assertEqual(lost, expected_damage("Success"))
        self.assert_told_damage(target=self.boss().name, damage=lost)

        lost, rolled = self.cast_at_boss("Success", "Failure")
        self.assertEqual(lost, 0)
        self.assertEqual(len([c for c in rolled.calls if c.check_type == cast_check]), 1)

    def test_a_partial_success_attack_is_a_miss(self) -> None:
        """Only an attack that is at least a Success lands (#5424): a Partial Success one
        deals nothing, where it used to deal half, and it makes no impact roll."""
        lost, rolled = self.cast_at_boss("Success", "Partial Success")

        self.assertEqual(lost, 0)
        cast_check = rolled.calls[1].check_type
        self.assertEqual(len([c for c in rolled.calls if c.check_type == cast_check]), 1)

    # -- Verification 2: damage reads from a level ------------------------------------

    def test_damage_in_level_range(self) -> None:
        """A hit's damage falls in the range of its damage level, partway when the level is
        fractional: the hit is level 6 and 1/8, and each impact grade adds its share."""
        self.assertNotEqual(HIT_LEVEL, int(HIT_LEVEL))
        for impact, share in IMPACT_SHARE.items():
            lost, _ = self.cast_at_boss("Success", "Success", impact)
            level = HIT_LEVEL + Decimal(share)
            low, high = damage_bounds(level)
            percent = mitigated_percent(level - BOSS_TOUGHNESS)
            self.assertEqual(lost, expected_damage(impact), impact)
            self.assert_told_damage(target=self.boss().name, damage=lost)
            self.assertGreaterEqual(lost, half_up(low * (100 - percent) / 100), impact)
            self.assertLessEqual(lost, half_up(high * (100 - percent) / 100), impact)

    # -- Verification 3: resonance is the swing ---------------------------------------

    def author_pulls(self, thread) -> None:
        """The pull effects of the caster's vow thread, one per tier, sized as the game sizes
        them (Moderate, Large, Full), at a flat 1 point each."""
        for tier, size in PULL_TIER_SIZES.items():
            ThreadPullCostFactory(tier=tier, resonance_cost=1, anima_per_thread=0)
            ThreadPullEffectFactory(
                target_kind=TargetKind.COVENANT_ROLE,
                resonance=thread.resonance,
                tier=tier,
                min_thread_level=0,
                effect_kind=EffectKind.FLAT_BONUS,
                flat_bonus_amount=1,
                size=size,
            )

    def author_strain(self) -> None:
        """The check that pushing hard rolls, and how much of a burn each outcome reaches."""
        strain_check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=strain_check, trait=StatTraitFactory(), weight=1)
        config = get_strain_config()
        config.strain_check_type = strain_check
        config.save()
        for name, reach in STRAIN_REACH.items():
            StrainBurnReach.objects.create(
                outcome_tier=ensure_canonical_check_outcome(name), reach_percent=reach
            )

    def test_resonance_is_the_swing(self) -> None:
        """The same caster casting calmly, and then pulling her hardest thread with the
        resonance she can burn, does at least four times the damage."""
        caster = self.caster()
        (thread,) = caster.threads.threads_of_kind(TargetKind.COVENANT_ROLE)
        self.author_pulls(thread)
        self.author_strain()

        calm, _ = self.cast_with_every_roll("Success")
        all_in, _ = self.cast_with_every_roll(
            "Success",
            pull_resonance_id=thread.resonance.pk,
            pull_tier=3,
            pull_thread_ids=[thread.pk],
            pull_burn=[{"resonance_id": thread.resonance.pk, "points": BURN}],
        )

        self.assertGreaterEqual(all_in, 4 * calm, f"calm {calm}, all in {all_in}")

    def test_a_thread_contributes_one_boost_however_many_effects_it_carries(self) -> None:
        """A thread with a Moderate, a Large and a Full effect (one per tier, 0.25, 0.5 and a
        whole level) pulled at its top tier is one boost of the Full effect (#5424, ruling 25):
        a thread is read once, never as the sum of its tiers. The cast does as much damage as
        when the thread carries the Full effect alone."""
        caster = self.caster()
        (thread,) = caster.threads.threads_of_kind(TargetKind.COVENANT_ROLE)
        self.author_pulls(thread)
        self.author_strain()
        pull = {
            "pull_resonance_id": thread.resonance.pk,
            "pull_tier": 3,
            "pull_thread_ids": [thread.pk],
        }

        calm, _ = self.cast_with_every_roll("Success")
        with_three_effects, _ = self.cast_with_every_roll("Success", **pull)
        ThreadPullEffect.objects.filter(
            target_kind=TargetKind.COVENANT_ROLE, resonance=thread.resonance, tier__lt=3
        ).delete()
        flush_cache()
        with_the_full_effect_alone, _ = self.cast_with_every_roll("Success", **pull)

        self.assertGreater(with_the_full_effect_alone, calm, "the Full effect is a real boost")
        self.assertEqual(with_three_effects, with_the_full_effect_alone)

    # -- Verification 4: the unthreaded character is outclassed -----------------------

    def blow_on(self, character) -> int:
        """The boss's big blow lands on ``character`` after a plain failure of her defense
        roll; returns the health it took."""
        encounter = self.encounter()
        participant = CombatParticipant.objects.get(
            character_sheet=character.sheet_data, encounter=encounter
        )
        before = CharacterVitals.objects.get(character_sheet=character.sheet_data).health
        action = CombatOpponentAction.objects.create(
            opponent=self.boss(),
            round_number=encounter.round_number,
            threat_entry=self.threat("blow"),
        )
        action.targets.add(participant)
        _resolve_npc_action(
            self.boss(), action, None, lambda *_args, **_kwargs: make_check_result(0)
        )
        return before - CharacterVitals.objects.get(character_sheet=character.sheet_data).health

    def test_unthreaded_flattened_tank_shrugs(self) -> None:
        """A foe a level above the party flattens the character with no threads and no
        covenant, and the barrier tank, whose vow and armor toughen it by several levels,
        shrugs the very same blow off: under a fifth of its health against over four fifths."""
        for pk in (self.unthreaded_pk, self.tank_pks["barrier"]):
            vitals = CharacterVitals.objects.get(character_sheet__character_id=pk)
            vitals.health = vitals.max_health = vitals.base_max_health = TEST_HEALTH
            vitals.save()
        boss = self.boss()
        boss.level = FOE_LEVEL
        boss.save()
        role = CharacterCovenantRole.objects.get(
            character_sheet=self.tank("barrier").sheet_data, engaged=True
        ).covenant_role
        for target in (
            wire_armor_soak_modifier_target(),
            ModifierTargetFactory(
                name="toughness", category=ModifierCategoryFactory(name="combat")
            ),
        ):
            CovenantRoleBonus.objects.create(
                covenant_role=role,
                modifier_target=target,
                bonus_per_level=1,
                size=ModifierSize.MASSIVE,
            )
        self.open_fight()

        bare = self.blow_on(self.unthreaded())
        tank = self.blow_on(self.tank("barrier"))

        self.assertGreater(bare, TEST_HEALTH * 0.8, "the unthreaded character is flattened")
        self.assertLess(tank, TEST_HEALTH * 0.2, "the covenant tank shrugs it off")

    # -- Verification 5: an area cast ----------------------------------------------------

    def anima_of_caster(self) -> int:
        return CharacterAnima.objects.get(character_id=self.caster_pk).current

    def test_area_cast_rolls_each_target_pays_once(self) -> None:
        """A cast that reaches the whole field rolls an attack and an impact roll for each
        enemy, every one of them is hurt, and the anima it costs is what the same cast costs
        at one target."""
        single, _ = self.cast_at_boss("Success", "Success", "Success")
        single_cost = 50 - self.anima_of_caster()

        technique = (
            CharacterTechnique.objects.filter(character=self.caster().sheet_data).first().technique
        )
        technique.target_type = ActionTargetType.AREA
        technique.save()
        CombatOpponentFactory(encounter=self.encounter(), name="Scenario Cutthroat")
        enemies = list(CombatOpponent.objects.filter(encounter=self.encounter()))
        self.assertEqual(len(enemies), 3)

        boss = self.fresh_round()
        for enemy in enemies:
            enemy.health = enemy.max_health = HEALTH
            enemy.save()
        self.declare_cast(self.caster(), boss)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")) as rolled:
            resolve_round(self.encounter())

        cast_check = technique.action_template.check_type
        cast_rolls = [call for call in rolled.calls if call.check_type == cast_check]
        self.assertEqual(len(cast_rolls), 2 * len(enemies), "an attack and an impact roll each")
        for enemy in enemies:
            hurt = HEALTH - CombatOpponent.objects.get(pk=enemy.pk).health
            self.assertGreater(hurt, 0, enemy.name)
            self.assert_told_damage(target=enemy.name, damage=hurt)
        self.assertEqual(self.lost(boss), single)
        self.assertEqual(50 - self.anima_of_caster(), single_cost)
        self.assertEqual(single, expected_damage("Success"))
        # The technique's own cost (the factory's base of 2) at a gap of 15 intensity over
        # control, past the seeded table's last row, which is a multiplier of 5.
        self.assertEqual(single_cost, technique.anima_cost * 5)

    # -- Verification 5b: a Strike -------------------------------------------------------

    def test_a_strike_rolls_attack_and_impact_and_shows_its_damage(self) -> None:
        """A bare-handed Strike reads its damage the way a cast does: the attacker's own level
        on the check it rolls (here the strength the cast uses too, so level 4 and 5/8, with no
        technique to add half a level), the impact grade's share, and the boss's toughness. The
        player is shown the damage the boss lost."""
        ensure_maneuver_effects()
        unarmed = CheckTypeFactory(name="Unarmed Attack")
        strength = Trait.objects.get(name="strength")
        CheckTypeTraitFactory(check_type=unarmed, trait=strength, weight=1)
        tank = self.tank("evasion")
        self.watch(tank)
        boss = self.fresh_round()
        self.assertTrue(self.web(tank, "combat_strike", opponent_id=boss.pk).detail.success)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")) as rolled:
            resolve_round(self.encounter())

        lost = self.lost(boss)
        self.assertEqual(lost, expected_damage("Success", hit_level=ATTACK_LEVEL))
        self.assertEqual(len([c for c in rolled.calls if c.check_type == unarmed]), 2)
        self.assertShownRow(
            tank, f"strikes {boss.name} with bare hands. A fair hit: {lost} damage."
        )

    # -- the edges of the level seam -------------------------------------------------------

    def cast_at(self, target: CombatOpponent, outcome: str, character=None) -> int:
        """The caster (or ``character``) casts at ``target``; every roll lands as ``outcome``.
        Returns the health the target lost."""
        self.fresh_round()
        target.health = target.max_health = HEALTH
        target.save()
        self.declare_cast(character or self.caster(), target)
        with force_every_check_outcome(CheckOutcome.objects.get(name=outcome)):
            resolve_round(self.encounter())
        return HEALTH - CombatOpponent.objects.get(pk=target.pk).health

    def test_level_zero_target_takes_level_one_minimum(self) -> None:
        """A level 0 target is as tough as a level 1 (toughness 1). With no strength her attack
        rates the 17 base points, 17/18 of level 1 (points below level 1's baseline are a share of
        the first step); the technique adds half a level, her vow a level and the Success impact
        0.3, so the hit is level 2.744 (a damage range of 20 to 31, 26 at its middle) and the gap
        is 1.744 above toughness, so 17.56 percent comes off. The hit does 21, never 0."""
        strength = CharacterTraitValue.objects.get(
            character__character_id=self.caster_pk, trait__name="strength"
        )
        strength.value = 0
        strength.save()
        mook = CombatOpponentFactory(encounter=self.encounter(), name="Scenario Nobody", level=0)

        # The attack's own use would raise the stat that is held at nothing, as every check does.
        with patch("world.checks.services._award_check_development"):
            lost = self.cast_at(mook, "Success")

        self.assertEqual(lost, 21)

    def test_vulnerable_target_has_no_mitigation(self) -> None:
        """A window on the target takes a level off its toughness, which lets a Critical
        Success through whole: level 7 and 1/8 against toughness 3 is a gap over 4. Without
        the window the toughness is 4 and the gap of 3 and 1/8 mitigates a little."""
        level = HIT_LEVEL + 1
        raw = range_midpoint(level)
        mook = CombatOpponentFactory(encounter=self.encounter(), name="Scenario Mook", level=4)

        guarded = self.cast_at(mook, "Critical Success")
        mook = CombatOpponent.objects.get(pk=mook.pk)
        mook.vulnerability_rounds_remaining = 2
        mook.save()
        open_window = self.cast_at(mook, "Critical Success")

        self.assertEqual(guarded, half_up(raw * (100 - mitigated_percent(level - 4)) / 100))
        self.assertLess(guarded, raw)
        self.assertEqual(open_window, raw)

    # -- what strengthens a cast reaches its damage -----------------------------------------

    @tag("regression")
    def test_a_vow_perk_adds_damage_to_a_cast(self) -> None:
        """Regression for #5671. A perk sized 10 tenths is worth one level at her vow thread's
        rung, so a cast it helps hits one level harder. Before, it made the cast's conditions
        stronger and left its damage alone."""
        plain, _ = self.cast_with_every_roll("Success")
        vow = CharacterCovenantRole.objects.get(
            character_sheet=self.caster().sheet_data, engaged=True
        ).covenant_role
        VowSituationalPerkFactory(covenant_role=vow, magnitude_tenths=10)

        helped, _ = self.cast_with_every_roll("Success")

        self.assertEqual(plain, expected_damage("Success"))
        self.assertEqual(helped, expected_damage("Success", hit_level=HIT_LEVEL + 1))
        self.assert_told_damage(target=self.boss().name, damage=helped)

    @tag("regression")
    def test_a_paid_price_adds_damage_to_a_cast(self) -> None:
        """Regression for #5671. A price buys power. 8 points of it is one level's width, so
        the cast that pays it hits one level harder."""
        caster = self.caster()
        hold = CharacterTechnique.objects.filter(character=caster.sheet_data).first()
        hold.price = PriceFactory(power_bonus=LEVEL_WIDTH)
        hold.save(update_fields=["price"])
        caster.techniques.invalidate()

        paid, _ = self.cast_with_every_roll("Success")

        self.assertEqual(paid, expected_damage("Success", hit_level=HIT_LEVEL + 1))
        self.assert_told_damage(target=self.boss().name, damage=paid)

    @tag("regression")
    def test_fight_intensity_adds_damage_to_a_cast(self) -> None:
        """Regression for #5671. Intensity boosts everything in a fight. A point of it is worth
        1 point on the hit roll and the same in the damage, so 8 is one level. It counts once
        whether she holds it from the challenge she was in when the fight began, as the
        scenario's caster does, or from the fight."""
        ensure_maneuver_effects()
        engagement = CharacterEngagement.objects.get(character=self.caster().sheet_data)
        engagement.intensity_modifier = LEVEL_WIDTH
        engagement.save(update_fields=["intensity_modifier"])

        from_a_challenge, _ = self.cast_with_every_roll("Success")
        engagement.engagement_type = EngagementType.COMBAT
        engagement.source_content_type = ContentType.objects.get_for_model(CombatEncounter)
        engagement.source_id = self.encounter_pk
        engagement.save()
        raised, _ = self.cast_with_every_roll("Success")

        self.assertEqual(from_a_challenge, expected_damage("Success", hit_level=HIT_LEVEL + 1))
        self.assertEqual(raised, from_a_challenge)
        self.assert_told_damage(target=self.boss().name, damage=raised)

    @tag("regression")
    def test_a_bosss_open_window_adds_its_bonus_to_the_damage(self) -> None:
        """Regression for #5671. A boss's vulnerability window authors a bonus to every cast at
        it. 8 points is one level. The window already takes a level off the boss's toughness."""
        self.cast_with_every_roll("Success")
        boss = self.boss()
        boss.vulnerability_rounds_remaining = 3
        boss.vulnerability_intensity_bonus = LEVEL_WIDTH
        boss.save()

        opened, _ = self.cast_with_every_roll("Success")

        self.assertEqual(
            opened,
            expected_damage("Success", hit_level=HIT_LEVEL + 1, toughness=BOSS_TOUGHNESS - 1),
        )
        self.assert_told_damage(target=self.boss().name, damage=opened)

    @tag("regression")
    def test_a_window_with_one_round_left_still_helps_that_rounds_cast(self) -> None:
        """Regression for #6234. A window of N rounds is N rounds of attacks that benefit
        (the break bar's spec, #2016). A cast in the window's last round therefore still meets
        the boss a level less tough and takes the authored bonus, and the window is shut once
        that round is over. Before, the round was taken off before anyone acted, so the cast
        met the full wall. The wall is not worn down again while it is open."""
        self.cast_with_every_roll("Success")
        boss = self.boss()
        boss.vulnerability_rounds_remaining = 1
        boss.vulnerability_intensity_bonus = LEVEL_WIDTH
        # A wall that one hit can break, so a window that fed it would open again at once.
        boss.break_bar_threshold = boss.break_bar_current = 1
        boss.save()
        BreakBarContribution.objects.all().delete()

        last_round, _ = self.cast_with_every_roll("Success")

        self.assertEqual(
            last_round,
            expected_damage("Success", hit_level=HIT_LEVEL + 1, toughness=BOSS_TOUGHNESS - 1),
        )
        self.assert_told_damage(target=self.boss().name, damage=last_round)
        self.assertEqual(self.boss().vulnerability_rounds_remaining, 0)
        self.assertFalse(
            BreakBarContribution.objects.filter(opponent_id=self.boss_pk).exists(),
            "A hit on the open wall wore it down again.",
        )

    def compel(self, resonance) -> None:
        """Lay on the caster a Compulsion at the stage that floods ``resonance`` into a cast. It
        takes FORCED_PERCENT of her reach, which is BURN points, on the Success every roll here
        lands at."""
        success = CheckOutcome.objects.get(name="Success")
        condition = CompulsionFactory(
            wants=CompulsionWant.WORK_RESONANCE, resonance=resonance
        ).condition
        ConditionStruggleBandFactory(
            condition=condition, outcome=success, forced_burn_percent=FORCED_PERCENT
        )
        ConditionInstanceFactory(
            target=self.caster(),
            condition=condition,
            current_stage=ConditionStageFactory(condition=condition, stage_order=2),
        )
        self.caster().conditions.invalidate()

    @tag("regression")
    def test_a_burn_forced_into_a_cast_adds_the_damage_a_chosen_one_does(self) -> None:
        """Regression for #5671. Resonance a Compulsion floods into her cast makes it hit as hard
        as the same resonance burned by choice. Before, she lost the resonance and the cast got
        stronger, but the damage stayed that of a cast with nothing burned."""
        caster = self.caster()
        (thread,) = caster.threads.threads_of_kind(TargetKind.COVENANT_ROLE)
        self.author_pulls(thread)
        self.author_strain()
        held = CharacterResonance.objects.get(
            character_sheet=caster.sheet_data, resonance=thread.resonance
        )
        held.balance = 100
        held.save(update_fields=["balance"])
        pull = {
            "pull_resonance_id": thread.resonance.pk,
            "pull_tier": 3,
            "pull_thread_ids": [thread.pk],
        }

        unburned, _ = self.cast_with_every_roll("Success", **pull)
        chosen, _ = self.cast_with_every_roll(
            "Success", **pull, pull_burn=[{"resonance_id": thread.resonance.pk, "points": BURN}]
        )
        self.compel(thread.resonance)
        forced, _ = self.cast_with_every_roll("Success", **pull)

        self.assertGreater(chosen, unburned)
        self.assertEqual(forced, chosen)
        self.assert_told_damage(target=self.boss().name, damage=forced)

    def test_style_skill_reaches_impact_and_toughness(self) -> None:
        """The combat style's skill counts on the impact roll as it does on the attack roll.
        There is no roll for toughness yet, so a target's toughness reads no skill; the impact
        roll is what this checks."""
        tank = self.tank("barrier")
        style = tank.sheet_data.combat_style
        style.skill = SkillTraitFactory(name="Scenario Guard Skill")
        style.save()
        skill_id = style.skill_id
        boss = self.fresh_round()
        self.declare_cast(tank, boss)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")) as rolled:
            resolve_round(self.encounter())

        cast_check = (
            CharacterTechnique.objects.filter(character=tank.sheet_data)
            .first()
            .technique.action_template.check_type
        )
        own = [call for call in rolled.calls if call.check_type == cast_check]
        self.assertEqual(len(own), 2, "an attack roll and an impact roll")
        for call in own:
            self.assertIn(skill_id, [term.trait.pk for term in call.extra_traits])

    # -- parts of a hit share one level ---------------------------------------------------

    def cast_at_open_mook(self, outcome: str, *, resistance_points: int = 0, resisted=None) -> int:
        """The caster casts at a level 3 mook whose vulnerability window is open, every roll an
        ``outcome``; the window takes a level off its toughness, so a Critical Success meets no
        mitigation at all. A ``resisted`` damage type carries ``resistance_points`` on the mook.
        Returns the health it lost."""
        mook = CombatOpponentFactory(encounter=self.encounter(), name="Scenario Mook", level=3)
        mook.vulnerability_rounds_remaining = 2
        mook.save()
        if resisted is not None:
            resistance = ConditionTemplateFactory(name=f"<placeholder> Resistance {mook.pk}")
            ConditionResistanceModifierFactory(
                condition=resistance, damage_type=resisted, modifier_value=resistance_points
            )
            apply_condition(mook.objectdb, resistance)
            flush_cache()
        return self.cast_at(CombatOpponent.objects.get(pk=mook.pk), outcome)

    def test_parts_share_one_level(self) -> None:
        """Parts of one hit share one damage level (maintainer ruling 2026-12-07). A technique
        with two damage parts of equal size deals as much in all as one part of their combined
        size: the hit has one damage level and each part
        takes the slice its size earns, so splitting never adds damage. Each part still meets
        the toughness and resistance of its own type.

        The numbers come from the seeded tables. A Large size is half a level, so two Large
        parts and one Full part both lift the attack's level 4 and 5/8 to 5 and 5/8. Her vow
        and a Critical Success each add a level: 7 and 5/8, whose range is 150 to 224, 187 at
        its middle. The open window leaves the mook's toughness at 2, a gap of over 4: nothing
        mitigated. Two parts split 187 into 94 and 93. Resisting fire by two levels (16 points
        at a width of 8) lifts the fire part's toughness to 4, a gap of 3 and 5/8, where the
        seeded table mitigates 1.875 percent, and the frost part is untouched."""
        technique = (
            CharacterTechnique.objects.filter(character=self.caster().sheet_data).first().technique
        )
        fire, frost = DamageTypeFactory(name="Fire"), DamageTypeFactory(name="Frost")
        profile = technique.damage_profiles.get()
        profile.damage_type = fire
        profile.damage_size = ModifierSize.FULL
        profile.save()
        level = ATTACK_LEVEL + 1 + VOW_LEVELS + 1
        whole = range_midpoint(level)
        self.assertEqual(whole, 187)

        one_part = self.cast_at_open_mook("Critical Success")
        one_part_resisted = self.cast_at_open_mook(
            "Critical Success", resistance_points=2 * LEVEL_WIDTH, resisted=fire
        )

        profile.damage_size = ModifierSize.LARGE
        profile.save()
        second = TechniqueDamageProfileFactory(
            technique=technique, damage_type=frost, damage_size=ModifierSize.LARGE
        )
        del technique.cached_damage_profiles
        flush_cache()
        two_parts = self.cast_at_open_mook("Critical Success")
        two_parts_resisted = self.cast_at_open_mook(
            "Critical Success", resistance_points=2 * LEVEL_WIDTH, resisted=fire
        )

        # A level 3 mook is 3 tough, the open window takes one level off, and resisting fire
        # by two levels puts two back on the fire part.
        percent = mitigated_percent(level - (MOOK_TOUGHNESS - 1 + 2))
        self.assertEqual(second.damage_type, frost)
        self.assertEqual(one_part, whole)
        self.assertEqual(two_parts, one_part, "two equal parts deal what their combined size does")
        self.assertEqual(one_part_resisted, half_up(whole * (100 - percent) / 100))
        fire_part, frost_part = half_up(Decimal(whole) / 2), whole - half_up(Decimal(whole) / 2)
        self.assertEqual(
            two_parts_resisted, half_up(fire_part * (100 - percent) / 100) + frost_part
        )

    @tag("regression")
    def test_impact_roll_meets_toughness_weighted_by_part_size(self) -> None:
        """Regression for #5424. A hit with several damage parts makes one impact roll against
        the target's toughness averaged across the parts' damage types, each weighted by its
        part's size (maintainer ruling 2026-12-07), so the order the parts were authored in
        never changes the roll. Before, the roll met the first-listed part's toughness alone.

        A Full part is a whole level and a Large part half a level, so fire takes two thirds of
        the hit and frost one third. The mook is level 3, so tough 3 against frost; resisting
        fire by two levels (16 points at a width of 8) makes it 5 against fire. The weighted
        toughness is 5 x 2/3 + 3 x 1/3, 4 and 1/3. The toughness lane is 18 points at level 1
        and 8 more at each level after, so the roll's difficulty is 18 + 8 x 3 and 1/3, 44 and
        2/3, rounded half up to 45. The first-listed part's alone would have been 50 (fire
        first) or 34 (frost first)."""
        technique = (
            CharacterTechnique.objects.filter(character=self.caster().sheet_data).first().technique
        )
        cast_check = technique.action_template.check_type
        fire, frost = DamageTypeFactory(name="Fire"), DamageTypeFactory(name="Frost")
        first = technique.damage_profiles.get()
        first.damage_type = fire
        first.save()
        second = TechniqueDamageProfileFactory(technique=technique, damage_type=frost)
        weighted = (Decimal(5) * 1 + Decimal(3) * Decimal("0.5")) / Decimal("1.5")
        expected = half_up(Decimal(FIRST_LEVEL_POINTS) + LEVEL_WIDTH * (weighted - 1))
        self.assertEqual(expected, 45)

        difficulties = []
        for fire_row, frost_row in ((first, second), (second, first)):
            # Swapping the rows' types swaps which part is authored first. A row's type moves
            # through a third value, as a technique has one profile for each damage type.
            fire_row.damage_type = None
            fire_row.save()
            frost_row.damage_type = frost
            frost_row.damage_size = ModifierSize.LARGE
            frost_row.save()
            fire_row.damage_type, fire_row.damage_size = fire, ModifierSize.FULL
            fire_row.save()
            technique.__dict__.pop("cached_damage_profiles", None)
            flush_cache()
            mook = CombatOpponentFactory(encounter=self.encounter(), name="Scenario Mook", level=3)
            resistance = ConditionTemplateFactory(name=f"<placeholder> Resistance {mook.pk}")
            ConditionResistanceModifierFactory(
                condition=resistance, damage_type=fire, modifier_value=2 * LEVEL_WIDTH
            )
            apply_condition(mook.objectdb, resistance)
            flush_cache()
            self.fresh_round()
            self.declare_cast(self.caster(), CombatOpponent.objects.get(pk=mook.pk))
            with force_every_check_outcome(CheckOutcome.objects.get(name="Success")) as rolled:
                resolve_round(self.encounter())
            own = [call for call in rolled.calls if call.check_type == cast_check]
            self.assertEqual(len(own), 2, "an attack roll and an impact roll")
            difficulties.append(own[1].target_difficulty)

        self.assertEqual(difficulties, [expected, expected])
