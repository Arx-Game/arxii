"""Variations on the boss scenario for the #5424 review fixes (#5424).

Resistance and soak are levels of toughness for every target, the same way: a vulnerability
condition on the boss raises the fire it takes, a resistance lowers it, the same condition does
the same to a player character, and a boss phase's soak raises the toughness the next hit meets.
A technique profile's pierce flags reach the weapon part of an enchanted Strike. A technique that
bypasses wards skips a barrier pool, and a barrier on an NPC refills each round. A vow's healing
and barrier bonuses reach a cast heal and a new pool.

Every test is a variation of ``BossFightScenarioCase``: one piece of the fight changes and the
health that was lost, or the pool that was left, is read back. A damage is compared with the same
hit made before the change, so no expected number comes from the code under test; the toughness
roll's difficulty is the number of points the toughness level is worth on the seeded lane.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import tag
from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.factories import ActionTemplateFactory
from flows.models import FlowStepDefinition
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.constants import ModifierSize
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import (
    force_every_check_outcome,
    make_check_result,
)
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import OpponentTier
from world.combat.factories import CombatPullFactory, CombatPullResolvedEffectFactory
from world.combat.models import (
    BossPhase,
    CombatOpponent,
    CombatOpponentAction,
    CombatParticipant,
)
from world.combat.services import (
    _resolve_npc_action,
    begin_declaration_phase,
    resolve_round,
)
from world.combat.services.boss.boss_phase import check_and_advance_boss_phase
from world.conditions.constants import REFLECT_CONDITION_NAME, TreatmentTargetKind
from world.conditions.factories import (
    ConditionInstanceFactory,
    ConditionResistanceModifierFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
    TreatmentTemplateFactory,
)
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import apply_condition, remove_condition
from world.covenants.factories import VowSituationalPerkFactory
from world.covenants.models import CharacterCovenantRole, CovenantRoleBonus
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import EquippedItemFactory, ItemInstanceFactory, ItemTemplateFactory
from world.magic.constants import EffectKind, TargetKind
from world.magic.effect_palette_content import (
    ensure_force_field_content,
    ensure_reflect_content,
)
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.magic.models import (
    CharacterAnima,
    CharacterTechnique,
    Technique,
    TechniqueDamageProfile,
    TechniqueTreatment,
)
from world.magic.models.techniques import ConditionTargetKind
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.skills.factories import MagicSkillFactory
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CharacterTraitValue, CheckOutcome, Trait
from world.vitals.constants import WoundKind
from world.vitals.models import CharacterVitals, Wound
from world.vitals.services import get_vitals_consequence_config

CHARACTER_LEVEL = 3
STRENGTH = 30
HEALTH = 100_000
#: Points of resistance (or vulnerability) a condition carries: a whole level or more at level 1.
RESISTANCE_POINTS = 30
#: The level of the foe whose blow lands on a player character: below the character's own
#: level, so the blow is mitigated and a vulnerability can show.
FOE_LEVEL = 3
#: The soak a boss phase carries, in points.
PHASE_SOAK = 30
#: The level of the sword a Strike is made with, and the level a heal's wound is mended at.
SWORD_LEVEL = 2
#: A quarter of the boss's health, already lost when an executing Strike is made. A hit is scaled
#: by 1 + multiplier * the share of health lost, and 1 + 4 * 0.25 is 2, so this multiplier doubles
#: it. The boss stays above its next phase's trigger (0.70).
WOUNDED_BY = HEALTH // 4
DOUBLING_MULTIPLIER = Decimal(4)
WOUND_DAMAGE = 10_000
TANK_HEALTH = 500
TANK_MAX_HEALTH = 1000
ENCHANT_COST = 4
SUCCESS = "Success"
#: What a level 3 boss with no soak loses to its own blow reflected back at it, from the seeded
#: tables: 28 at 80 percent mitigation, 5.6, rounded.
REFLECTED_BLOW_LOSS = 6


class ReviewVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        strength = StatTraitFactory(name="strength")
        CheckTypeTraitFactory(check_type=CheckTypeFactory(name="Melee Attack"), trait=strength)
        for pk in (cls.caster_pk, cls.unthreaded_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=CHARACTER_LEVEL)
            sheet.invalidate_class_level_cache()
            CharacterTraitValueFactory(character=sheet, trait=strength, value=STRENGTH)
            vitals = CharacterVitals.objects.get(character_sheet=sheet)
            vitals.health = vitals.max_health = vitals.base_max_health = HEALTH
            vitals.save()
        config = get_vitals_consequence_config()
        config.physical_damage_type = DamageTypeFactory(name="Physical")
        config.save(update_fields=["physical_damage_type"])
        cls.fire = DamageTypeFactory(name="Fire")
        for technique in Technique.objects.filter(action_template__isnull=False):
            CheckTypeTraitFactory(
                check_type=technique.action_template.check_type, trait=strength, weight=1
            )
        # The caster's cast is a fire cast.
        cls.set_cast_profile(damage_type=cls.fire)
        flush_cache()

    @classmethod
    def set_cast_profile(cls, **fields) -> None:
        """Set ``fields`` on the damage profiles of the caster's techniques."""
        for profile in TechniqueDamageProfile.objects.filter(
            technique__in=CharacterTechnique.objects.filter(
                character__character_id=cls.caster_pk
            ).values("technique")
        ):
            for name, value in fields.items():
                setattr(profile, name, value)
            profile.save()

    # -- the round ---------------------------------------------------------------------

    def fresh_round(self) -> CombatOpponent:
        """Open the next round with the boss at full health and the party rested, anima full."""
        boss = self.boss()
        boss.health = boss.max_health = HEALTH
        boss.save()
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            begin_declaration_phase(encounter)
        for pk in (self.caster_pk, self.unthreaded_pk, *self.tank_pks.values()):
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

    def lost_since(self, boss: CombatOpponent, health: int) -> int:
        """The health the boss has lost since it stood at ``health``."""
        return health - CombatOpponent.objects.get(pk=boss.pk).health

    def declare_cast(self, character, **kwargs) -> None:
        """Declare the character's technique at the boss the way the web client does."""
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
                    "focused_opponent_target_id": self.boss_pk,
                }
                | kwargs,
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)

    def cast_at_boss(self):
        """The caster's fire cast at the boss in a round where every roll is a Success. Returns
        (the health the boss lost, the rolls made)."""
        boss = self.fresh_round()
        self.declare_cast(self.caster())
        with force_every_check_outcome(CheckOutcome.objects.get(name=SUCCESS)) as rolled:
            resolve_round(self.encounter())
        return self.lost(boss), rolled

    @staticmethod
    def toughness_difficulty(rolled) -> int:
        """The points the impact roll had to beat: the boss's toughness on the seeded lane. The
        impact is the last roll of the round, after the attack."""
        return rolled.calls[-1].target_difficulty

    def afflict(self, target: ObjectDB, points: int, damage_type) -> ConditionTemplate:
        """A condition on ``target`` that carries ``points`` of resistance to ``damage_type``
        (negative points are a vulnerability)."""
        template = ConditionTemplateFactory(name=f"<placeholder> Resistance {points} {target.pk}")
        ConditionResistanceModifierFactory(
            condition=template, damage_type=damage_type, modifier_value=points
        )
        apply_condition(target, template)
        flush_cache()
        return template

    # -- a vulnerability or a resistance, on an NPC --------------------------------------

    @tag("regression")
    def test_vulnerable_npc_takes_more_fire(self) -> None:
        """Regression for #5424. A vulnerability condition on the boss is toughness it lacks:
        the same fire cast does more damage to it, and its impact roll is made against a lower
        difficulty."""
        plain, plain_rolled = self.cast_at_boss()
        self.afflict(self.boss().objectdb, -RESISTANCE_POINTS, self.fire)

        hurt, hurt_rolled = self.cast_at_boss()

        self.assertGreater(hurt, plain)
        self.assertLess(
            self.toughness_difficulty(hurt_rolled), self.toughness_difficulty(plain_rolled)
        )

    @tag("regression")
    def test_resisting_npc_takes_less_fire(self) -> None:
        """Regression for #5424. A resistance condition on the boss is toughness it gains: the
        same fire cast does less damage, and its impact roll is made against a higher
        difficulty."""
        plain, plain_rolled = self.cast_at_boss()
        self.afflict(self.boss().objectdb, RESISTANCE_POINTS, self.fire)

        guarded, guarded_rolled = self.cast_at_boss()

        self.assertLess(guarded, plain)
        self.assertGreater(
            self.toughness_difficulty(guarded_rolled), self.toughness_difficulty(plain_rolled)
        )

    # -- the same condition on a player character -----------------------------------------

    def blow_on(self, character) -> int:
        """The boss's big fire blow lands on ``character`` after a plain failure of her defense
        roll; returns the health it took."""
        entry = self.threat("blow")
        entry.damage_type = self.fire
        entry.save()
        boss = self.boss()
        boss.level = FOE_LEVEL
        boss.save()
        encounter = self.encounter()
        participant = CombatParticipant.objects.get(
            character_sheet=character.sheet_data, encounter=encounter
        )
        before = CharacterVitals.objects.get(character_sheet=character.sheet_data).health
        action = CombatOpponentAction.objects.create(
            opponent=boss, round_number=encounter.round_number, threat_entry=entry
        )
        action.targets.add(participant)
        _resolve_npc_action(boss, action, None, lambda *_args, **_kwargs: make_check_result(0))
        return before - CharacterVitals.objects.get(character_sheet=character.sheet_data).health

    @tag("regression")
    def test_resistance_condition_counts_the_same_for_a_pc(self) -> None:
        """Regression for #5424. A resistance or a vulnerability to fire on a player character
        is read as the boss's is, as toughness: no flat number comes off the blow, so the same
        blow takes less from the resistant character and more from the vulnerable one."""
        self.fresh_round()
        character = self.unthreaded()
        plain = self.blow_on(character)
        resist = self.afflict(character, RESISTANCE_POINTS, self.fire)
        resisted = self.blow_on(character)
        remove_condition(character, resist)
        self.afflict(character, -RESISTANCE_POINTS, self.fire)
        exposed = self.blow_on(character)

        self.assertLess(resisted, plain)
        self.assertGreater(exposed, plain)

    # -- a blow handed to a second holder ---------------------------------------------------

    @tag("regression")
    def test_redirected_hit_is_mitigated_once(self) -> None:
        """Regression for #5424. A blow a Mirror Ward reflects reaches the boss as the blow was
        before the ward-bearer's toughness took its share, so the boss's own toughness mitigates
        it once and the bearer takes nothing.

        The numbers come from the seeded tables: the boss is level 3 with no soak and no damage
        multiplier, so its blow is the middle of level 3's damage range, 28 (22 to 34). The boss's
        toughness is its level 3 plus the 2 levels its tier adds, 5, so the gap is 3 - 5 = -2,
        where the seeded mitigation is 80 percent: it loses 28 x 20 / 100 = 5.6, which rounds to 6.
        Mitigated twice (first by the bearer's own toughness, then by the boss's) it would lose
        less.
        """
        self.fresh_round()
        ensure_reflect_content()
        boss = self.boss()
        boss.soak_value = 0
        boss.damage_multiplier = Decimal(1)
        boss.save()
        character = self.unthreaded()
        ward = ConditionTemplate.objects.get(name=REFLECT_CONDITION_NAME)
        ward.reactive_anima_cost = 0
        ward.save()
        apply_condition(character, ward)
        flush_cache()
        boss = self.boss()
        self.assertEqual(boss.tier, OpponentTier.BOSS)
        self.assertEqual((boss.soak_value, boss.damage_multiplier), (0, Decimal(1)))
        carried = CharacterVitals.objects.get(character_sheet=character.sheet_data).health

        # blow_on sets the boss's level to FOE_LEVEL (3) and returns what the bearer lost.
        taken = self.blow_on(character)

        self.assertEqual(FOE_LEVEL, 3)
        self.assertEqual(taken, 0, "the ward turned the whole blow back")
        self.assertEqual(
            CharacterVitals.objects.get(character_sheet=character.sheet_data).health, carried
        )
        self.assertEqual(self.lost_since(boss, HEALTH), REFLECTED_BLOW_LOSS)

    # -- soak ----------------------------------------------------------------------------

    @tag("regression")
    def test_boss_phase_soak_raises_toughness(self) -> None:
        """Regression for #5424. The soak of the phase a boss moves into is part of its
        toughness: the same cast meets a higher difficulty and does less damage there."""
        plain, plain_rolled = self.cast_at_boss()
        boss = self.boss()
        phase = BossPhase.objects.get(opponent=boss, phase_number=2)
        phase.soak_value = PHASE_SOAK
        phase.save()
        boss.health = int(boss.max_health * 0.6)
        boss.save()

        self.assertEqual(check_and_advance_boss_phase(boss), phase)
        walled, walled_rolled = self.cast_at_boss()

        self.assertEqual(self.boss().soak_value, PHASE_SOAK)
        self.assertGreater(
            self.toughness_difficulty(walled_rolled), self.toughness_difficulty(plain_rolled)
        )
        self.assertLess(walled, plain)

    # -- barriers ------------------------------------------------------------------------

    def barrier_on(self, target: ObjectDB, *, refill_percent: int = 0) -> ConditionInstance:
        """An Aegis Field on ``target`` (the force field staff author), free to hold, refilling
        ``refill_percent`` of its pool each round. Its pool is seeded when it is applied."""
        ensure_force_field_content()
        # The seeded step authors a buffer of 20, which overrides the lane; staff who want the
        # lane to set the pool leave the buffer at 0.
        step = FlowStepDefinition.objects.get(
            flow__name="force_field_init_buffer", variable_name__endswith="init_absorb_buffer"
        )
        step.parameters = {**step.parameters, "buffer": 0}
        step.save()
        template = ConditionTemplate.objects.get(name="Aegis Field")
        template.reactive_anima_cost = 0
        template.upkeep_anima_per_round = 0
        template.barrier_refill_percent = refill_percent
        template.save()
        ConditionInstance.objects.filter(target=target, condition=template).delete()
        apply_condition(target, template)
        flush_cache()
        return ConditionInstance.objects.get(target=target, condition=template)

    def pool(self, instance: ConditionInstance) -> int:
        return ConditionInstance.objects.get(pk=instance.pk).absorb_remaining

    def test_bypassing_profile_skips_the_barrier_pool(self) -> None:
        """A cast whose damage profile bypasses wards is not taken into a barrier pool: the
        pool is left whole and the boss loses all it would have lost with no barrier, where a
        profile that does not bypass spends the pool and lets less through."""
        bare, _ = self.cast_at_boss()
        barrier = self.barrier_on(self.boss().objectdb, refill_percent=1)
        full = self.pool(barrier)
        held, _ = self.cast_at_boss()
        worn = self.pool(barrier)
        barrier.absorb_remaining = full
        barrier.save()
        self.set_cast_profile(bypasses_wards=True)
        flush_cache()

        piercing, _ = self.cast_at_boss()

        self.assertLess(worn, full, "the pool takes the cast")
        self.assertLess(held, bare)
        self.assertEqual(piercing, bare)
        self.assertEqual(self.pool(barrier), full, "the bypassing cast leaves the pool whole")

    def test_npc_barrier_refills_each_round(self) -> None:
        """A barrier on an NPC refills by its share at the start of each round, to the pool its
        level reads from the seeded lane, never past it."""
        barrier = self.barrier_on(self.boss().objectdb, refill_percent=100)
        full = self.pool(barrier)
        self.assertGreater(full, 0)
        self.cast_at_boss()
        self.assertLess(self.pool(barrier), full, "the cast wore the pool down")

        begin_declaration_phase(self.encounter())

        self.assertEqual(self.pool(barrier), full)

    # -- an enchanted Strike -------------------------------------------------------------

    def enchanted_strike(self, *, wounded_by: int = 0, **profile_fields) -> int:
        """The evasion tank strikes the boss with a sword, enchanted by a weapon technique whose
        damage profile carries ``profile_fields``, every roll a Success. The boss has already
        lost ``wounded_by`` health. Returns the health it lost to the Strike."""
        ensure_maneuver_effects()
        tank = self.tank("evasion")
        if not hasattr(self, "sword"):
            self.sword = self.arm(tank)
        technique, profile = self.weapon_technique(tank)
        for name, value in profile_fields.items():
            setattr(profile, name, value)
        profile.save()
        boss = self.fresh_round()
        boss.health -= wounded_by
        boss.save()
        response = self.web(
            tank,
            "combat_strike",
            opponent_id=boss.pk,
            weapon_id=self.sword.pk,
            technique_id=technique.pk,
        )
        self.assertTrue(response.detail.success, response.detail.message)
        with force_every_check_outcome(CheckOutcome.objects.get(name=SUCCESS)):
            resolve_round(self.encounter())
        return self.lost(boss) - wounded_by

    def arm(self, character: ObjectDB):
        """A sword with a level of its own in the character's hand."""
        template = ItemTemplateFactory(
            name="Scenario Sword",
            weapon=True,
            gear_archetype=GearArchetype.MELEE_ONE_HAND,
            item_level=SWORD_LEVEL,
            max_durability=30,
        )
        sword = ItemInstanceFactory(template=template, durability=30)
        EquippedItemFactory(
            character=character.sheet_data,
            item_instance=sword,
            body_region=BodyRegion.RIGHT_HAND,
            equipment_layer=EquipmentLayer.BASE,
        )
        character.equipped_items.invalidate()
        return sword

    def weapon_technique(self, character: ObjectDB):
        """The character's weapon technique (one profile that uses the equipped weapon) and that
        profile, made once."""
        if hasattr(self, "enchant"):
            technique = Technique.objects.get(pk=self.enchant)
            return technique, technique.damage_profiles.get()
        magic = CheckTypeFactory(name="Scenario Enchant Cast")
        CheckTypeTraitFactory(check_type=magic, trait=Trait.objects.get(name="strength"))
        technique = TechniqueFactory(
            name="Scenario Edge",
            skill=MagicSkillFactory(name="Scenario Edge Magic"),
            gift=GiftFactory(name="Scenario Edge Gift"),
            anima_cost=ENCHANT_COST,
            intensity=1,
            control=1,
            strike_to_hit_size=ModifierSize.MODERATE,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=magic),
        )
        CharacterTraitValue.objects.create(
            character=character.sheet_data, trait=technique.skill, value=30
        )
        profile = TechniqueDamageProfileFactory(
            technique=technique,
            damage_type=None,
            minimum_success_level=1,
            uses_equipped_weapon=True,
            damage_size=None,
        )
        CharacterTechniqueFactory(character=character.sheet_data, technique=technique)
        self.enchant = technique.pk
        return technique, profile

    @tag("regression")
    def test_pierce_flags_reach_the_strike_weapon_part(self) -> None:
        """Regression for #5424. An enchantment whose weapon profile ignores soak, shifts
        resistance or bypasses wards does those things to the Strike's weapon part, as a cast's
        weapon part does: the boss loses more to a Strike that ignores toughness, more to one
        that shifts away the resistance it carries, and the barrier pool is left whole by one
        that bypasses wards."""
        guarded = self.afflict(self.boss().objectdb, RESISTANCE_POINTS, self.physical())
        plain = self.enchanted_strike()
        ignoring = self.enchanted_strike(ignores_soak=True)
        shifting = self.enchanted_strike(ignores_soak=False, resistance_shift=RESISTANCE_POINTS)
        self.assertGreater(ignoring, plain, "ignoring toughness takes nothing off")
        self.assertGreater(shifting, plain, "the shift takes the resistance off")

        remove_condition(self.boss().objectdb, guarded)
        barrier = self.barrier_on(self.boss().objectdb, refill_percent=1)
        full = self.pool(barrier)
        self.enchanted_strike(resistance_shift=0)
        self.assertLess(self.pool(barrier), full, "a plain weapon part spends the pool")
        barrier.absorb_remaining = full
        barrier.save()
        self.enchanted_strike(bypasses_wards=True)
        self.assertEqual(self.pool(barrier), full, "a bypassing weapon part leaves it whole")

    @tag("regression")
    def test_untyped_execute_scales_the_strike_weapon_part(self) -> None:
        """Regression for #6237. An untyped weapon profile's damage joins the weapon's, so its
        execute multiplier scales the whole Strike: at a multiplier of 4 a boss a quarter of its
        health down loses twice what the same Strike takes without the multiplier."""
        plain = self.enchanted_strike(wounded_by=WOUNDED_BY)
        executing = self.enchanted_strike(
            wounded_by=WOUNDED_BY, execute_missing_health_multiplier=DOUBLING_MULTIPLIER
        )

        self.assertGreater(plain, 0)
        self.assertEqual(executing, 2 * plain)

    @tag("regression")
    def test_typed_execute_scales_the_strike_weapon_part(self) -> None:
        """Regression for #6237. A typed weapon profile's execute multiplier scales the weapon's
        part of the Strike as well as the fire part it adds, as a cast's does. The weapon's part
        is doubled, and the fire part, which lands on a boss wounded a little further, is at
        least doubled, so the whole hit is at least doubled."""
        fire = {"damage_type": self.fire, "damage_size": ModifierSize.LARGE}
        plain = self.enchanted_strike(wounded_by=WOUNDED_BY, **fire)
        executing = self.enchanted_strike(
            wounded_by=WOUNDED_BY, execute_missing_health_multiplier=DOUBLING_MULTIPLIER, **fire
        )

        self.assertGreater(plain, 0)
        self.assertGreaterEqual(executing, 2 * plain)

    def enchanted_strike_modifiers(self, *, pulled: int) -> list[tuple[int, int]]:
        """The evasion tank's enchanted Strike, every roll a Success: the modifier points each
        roll of the attack was handed, as ``(check type, points)`` in the order they were rolled.
        ``pulled`` is the flat bonus of a pull committed this round through the tank's vow thread
        (0 commits none). Whom the boss goes for is not fixed, and a pull boosts the tank's
        own defense as well, so the defense roll is left out."""
        ensure_maneuver_effects()
        tank = self.tank("evasion")
        if not hasattr(self, "sword"):
            self.sword = self.arm(tank)
        technique, _profile = self.weapon_technique(tank)
        boss = self.fresh_round()
        response = self.web(
            tank,
            "combat_strike",
            opponent_id=boss.pk,
            weapon_id=self.sword.pk,
            technique_id=technique.pk,
        )
        self.assertTrue(response.detail.success, response.detail.message)
        if pulled:
            (thread,) = tank.threads.threads_of_kind(TargetKind.COVENANT_ROLE)
            encounter = self.encounter()
            pull = CombatPullFactory(
                participant=CombatParticipant.objects.get(
                    character_sheet=tank.sheet_data, encounter=encounter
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
            tank.combat_pulls.invalidate()
        with force_every_check_outcome(CheckOutcome.objects.get(name=SUCCESS)) as rolled:
            resolve_round(self.encounter())
        defenses = set(boss.threat_pool.entries.values_list("defense_check_type_id", flat=True))
        return [
            (call.check_type.pk, call.extra_modifiers or 0)
            for call in rolled.calls
            if call.check_type.pk not in defenses
        ]

    @tag("regression")
    def test_a_pull_counts_once_on_an_enchanted_strike(self) -> None:
        """Regression for #5424. A pull committed for an enchanted Strike boosts the technique
        roll, whose grade sets the Strike's hit, and not the Strike's own hit roll as well: one
        attack takes one boost.

        The tank enchants a Strike twice, the second round with a flat 6 pull; each roll is
        compared with the same roll of the round before, so no expected number is the code's.
        """
        before = self.enchanted_strike_modifiers(pulled=0)
        after = self.enchanted_strike_modifiers(pulled=6)

        self.assertEqual([kind for kind, _ in before], [kind for kind, _ in after])
        technique_check = self.weapon_technique(self.tank("evasion"))[0].action_template.check_type
        added = [
            (kind, new - old)
            for (kind, old), (_, new) in zip(before, after, strict=True)
            if new != old
        ]
        self.assertEqual(added, [(technique_check.pk, 6)])

    # -- what strengthens a cast reaches a Strike's damage and a heal ------------------------

    def give_power_perk(self, character: ObjectDB) -> None:
        """A perk on the character's vow that makes every cast of theirs one level stronger."""
        role = CharacterCovenantRole.objects.get(
            character_sheet=character.sheet_data, engaged=True
        ).covenant_role
        VowSituationalPerkFactory(covenant_role=role, magnitude_tenths=10)

    @tag("regression")
    def test_a_vow_perk_reaches_an_enchanted_strike(self) -> None:
        """Regression for #5671. A perk that strengthens the technique cast into a Strike makes
        the Strike hit harder. Before, only its conditions grew."""
        plain = self.enchanted_strike()
        self.give_power_perk(self.tank("evasion"))

        self.assertGreater(self.enchanted_strike(), plain)

    @tag("regression")
    def test_a_vow_perk_reaches_a_heal(self) -> None:
        """Regression for #5671. A perk that strengthens a cast makes a heal mend more, as it
        makes a blow hit harder."""
        healer, patient = self.tank("barrier"), self.unthreaded()
        technique_pk = self.give_mending(healer)
        plain = self.mend(healer, technique_pk, patient)
        self.give_power_perk(healer)

        self.assertGreater(self.mend(healer, technique_pk, patient), plain)

    def physical(self):
        return get_vitals_consequence_config().physical_damage_type

    # -- a vow reaches healing and barriers -----------------------------------------------

    def give_mending(self, character: ObjectDB) -> int:
        """Give the character Binding Light, a technique that mends a wound, rolled on strength."""
        check_type = CheckTypeFactory(name="Mending Cast")
        CheckTypeTraitFactory(
            check_type=check_type, trait=Trait.objects.get(name="strength"), weight=1
        )
        self.wound_condition = ConditionTemplateFactory(name="Torn Shoulder")
        binding = TreatmentTemplateFactory(
            name="Binding the Wound",
            target_kind=TreatmentTargetKind.PRIMARY,
            target_condition=self.wound_condition,
            check_type=CheckTypeFactory(),
            target_difficulty_level=0,
            scene_required=False,
            once_per_scene_per_helper=False,
            mend_on_success=5,
        )
        technique = TechniqueFactory(
            name="Binding Light",
            gift=GiftFactory(),
            anima_cost=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=check_type),
        )
        TechniqueTreatment.objects.create(
            technique=technique,
            treatment_template=binding,
            target_kind=ConditionTargetKind.ALLY,
            minimum_success_level=1,
        )
        CharacterTechniqueFactory(character=character.sheet_data, technique=technique)
        return technique.pk

    def mend(self, healer: ObjectDB, technique_pk: int, patient: ObjectDB) -> int:
        """Round of the healer casting Binding Light at the patient's fresh wound, every roll a
        Success (the cast roll and the treatment's own roll both, so no roll is left to the
        dice). Returns how much of the wound it mended."""
        self.fresh_round()
        ConditionInstance.objects.filter(target=patient, condition=self.wound_condition).delete()
        instance = ConditionInstanceFactory(
            target=patient, condition=self.wound_condition, severity=1
        )
        vitals = CharacterVitals.objects.get(character_sheet=patient.sheet_data)
        vitals.max_health = TANK_MAX_HEALTH
        vitals.health = TANK_HEALTH
        vitals.save()
        wound = Wound.objects.create(
            character_sheet=instance.target.sheet_data,
            kind=WoundKind.MAJOR,
            condition_instance=instance,
            damage_taken=WOUND_DAMAGE,
        )
        participant = CombatParticipant.objects.get(
            character_sheet=patient.sheet_data, encounter=self.encounter()
        )
        response = self.api(self.account_of(healer)).post(
            f"/api/actions/characters/{healer.pk}/dispatch/",
            {
                "ref": {
                    "backend": "combat",
                    "technique_id": technique_pk,
                    "action_slot": "focused",
                },
                "kwargs": {
                    "effort_level": EffortLevel.MEDIUM,
                    "focused_ally_target_id": participant.pk,
                },
            },
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        with force_every_check_outcome(CheckOutcome.objects.get(name=SUCCESS)):
            resolve_round(self.encounter())
        return Wound.objects.get(pk=wound.pk).health_mended_total

    @tag("regression")
    def test_vow_reaches_healing_and_barrier(self) -> None:
        """Regression for #5424. A vow's healing bonus is a level on the sworn healer's cast
        heal, so it mends more, and its barrier bonus is a level on the pool of a barrier she
        raises, so the pool starts fuller."""
        tank = self.tank("barrier")
        patient = self.unthreaded()
        technique_pk = self.give_mending(tank)
        plain_mend = self.mend(tank, technique_pk, patient)
        plain_pool = self.pool(self.barrier_on(tank))

        role = CharacterCovenantRole.objects.get(
            character_sheet=tank.sheet_data, engaged=True
        ).covenant_role
        for name in ("healing", "barrier"):
            CovenantRoleBonus.objects.create(
                covenant_role=role,
                modifier_target=ModifierTargetFactory(
                    name=name, category=ModifierCategoryFactory(name="combat")
                ),
                bonus_per_level=1,
                size=ModifierSize.LARGE,
            )
        flush_cache()

        sworn_mend = self.mend(tank, technique_pk, patient)
        sworn_pool = self.pool(self.barrier_on(tank))

        self.assertGreater(sworn_mend, plain_mend)
        self.assertGreater(sworn_pool, plain_pool)
