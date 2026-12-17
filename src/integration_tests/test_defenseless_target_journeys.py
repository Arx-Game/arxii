"""A blow at a target that cannot defend itself needs no attack roll (#5350).

A blow that skips the attack roll lands as a critical hit: its grade is 2, which floors the
impact roll at Success, the grade a plain Success attack never reaches by luck. The rules, from
the spec and the owner's rulings:

- a target cannot defend itself when its awareness is 0, or its movement and its limb use are
  both 0. Movement alone (a snare) is not enough;
- a held boss is defenseless only through its lock condition's capability rows, never because
  it is held;
- a ranged attack from the target's own position needs no roll;
- an NPC's blow at a defender who cannot defend herself makes her roll nothing.

Every roll is forced to the lowest outcome, so a roll that was made would miss. The damage of a
landed strike is the spec's: the bare-handed attack's level, the floor's Success impact, and the
boss's toughness, read from the same tables the damage journeys read.
"""

from __future__ import annotations

from decimal import Decimal

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from actions.constants import ActionTargetType
from integration_tests.test_boss_fight_damage_journeys import (
    ATTACK_LEVEL,
    BOSS_TOUGHNESS,
    CHARACTER_LEVEL,
    HEALTH,
    STRENGTH,
    expected_damage,
)
from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.models import ObjectPosition
from world.checks.exceptions import ModifierConfigError
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome, make_check_result
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import DEFENSE_AVOIDS_HIT_LEVEL, StrikeDelivery
from world.combat.factories import (
    CombatOpponentFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
)
from world.combat.models import (
    CombatOpponent,
    CombatOpponentAction,
    CombatParticipant,
    ImpactGradeShare,
)
from world.combat.services import _resolve_npc_action, begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.combat.tests.test_mounted_combat import _equip_weapon
from world.conditions.constants import FoundationalCapability
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.conditions.models import ConditionInstance
from world.conditions.services import apply_condition
from world.fatigue.constants import EffortLevel
from world.fatigue.models import FatiguePool
from world.items.constants import GearArchetype
from world.magic.constants import TechniqueReach
from world.magic.models import CharacterAnima, CharacterTechnique, Technique
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

#: Tenths of a level far enough below an unimpaired mortal's innate level to reach 0.
ZEROED = -200
#: A defense roll that misses by two steps: the lowest level the NPC's attack counts as a crit.
MISSED_BY_TWO = DEFENSE_AVOIDS_HIT_LEVEL - 2
#: Health the defender starts a blow with, so a blow that lands reads as a drop.
DEFENDER_HEALTH = 500


class NoAttackRollAgainstTheDefenseless(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()
        ensure_maneuver_effects()
        strength = StatTraitFactory(name="strength")
        for attack in ("Unarmed Attack", "Ranged Attack"):
            CheckTypeTraitFactory(
                check_type=CheckTypeFactory(name=attack), trait=strength, weight=1
            )
        for pk in (cls.caster_pk, cls.unthreaded_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=CHARACTER_LEVEL)
            sheet.invalidate_class_level_cache()
            CharacterTraitValueFactory(character=sheet, trait=strength, value=STRENGTH)
        for technique in Technique.objects.filter(action_template__isnull=False):
            technique.intensity = 20
            technique.control = 5
            technique.save()
            CheckTypeTraitFactory(
                check_type=technique.action_template.check_type, trait=strength, weight=1
            )
        for name in (
            FoundationalCapability.AWARENESS,
            FoundationalCapability.MOVEMENT,
            FoundationalCapability.LIMB_USE,
        ):
            CapabilityTypeFactory(name=name, innate_level_tenths=10)
        flush_cache()

    # -- the situations --------------------------------------------------------

    def condition_zeroing(self, name: str, *capabilities: str, clash_lock: bool = False):
        """A condition that zeroes each of ``capabilities``."""
        template = ConditionTemplateFactory(name=name, is_clash_lock=clash_lock)
        for capability in capabilities:
            ConditionCapabilityEffectFactory(
                condition=template,
                capability=CapabilityTypeFactory(name=capability),
                level_tenths=ZEROED,
            )
        return template

    def strike_the_boss(self, *, weapon_id: int | None = None) -> int:
        """The evasion tank strikes the boss; every roll lands at the lowest outcome. Returns
        the health the boss lost."""
        tank = self.tank("evasion")
        boss = self.boss()
        boss.health = boss.max_health = HEALTH
        boss.save()
        self.open_fight()
        kwargs = {} if weapon_id is None else {"weapon_id": weapon_id}
        response = self.web(tank, "combat_strike", opponent_id=boss.pk, **kwargs)
        self.assertTrue(response.detail.success, response.detail.message)
        with force_every_check_outcome(CheckOutcome.objects.get(name="Critical Failure")):
            resolve_round(self.encounter())
        return HEALTH - CombatOpponent.objects.get(pk=boss.pk).health

    # -- a strike at a target that cannot defend itself ------------------------

    def test_an_opponent_that_cannot_move_or_use_limbs_is_struck_as_a_critical_hit(self) -> None:
        template = self.condition_zeroing(
            "Bound hand and foot", FoundationalCapability.MOVEMENT, FoundationalCapability.LIMB_USE
        )
        apply_condition(self.boss().objectdb, template)

        lost = self.strike_the_boss()

        # A critical attack floors the impact roll at Success, so the hit reads that grade.
        self.assertEqual(lost, expected_damage("Success", hit_level=ATTACK_LEVEL))

    def test_an_opponent_that_cannot_move_alone_still_defends(self) -> None:
        template = self.condition_zeroing("Snared", FoundationalCapability.MOVEMENT)
        apply_condition(self.boss().objectdb, template)

        self.assertEqual(self.strike_the_boss(), 0)

    def test_an_opponent_with_no_awareness_is_struck_as_a_critical_hit(self) -> None:
        template = self.condition_zeroing("Senseless", FoundationalCapability.AWARENESS)
        apply_condition(self.boss().objectdb, template)

        lost = self.strike_the_boss()

        self.assertEqual(lost, expected_damage("Success", hit_level=ATTACK_LEVEL))

    def test_a_boss_in_an_open_window_with_a_bare_lock_is_not_defenseless(self) -> None:
        """Being held is not what makes a boss defenseless: its lock condition's rows are."""
        boss = self.boss()
        boss.vulnerability_rounds_remaining = 2
        boss.save()
        apply_condition(
            boss.objectdb, ConditionTemplateFactory(name="Bare lock", is_clash_lock=True)
        )

        self.assertEqual(self.strike_the_boss(), 0)

    def test_a_boss_held_by_a_lock_that_zeroes_movement_and_limbs_is_struck_as_a_critical_hit(
        self,
    ) -> None:
        boss = self.boss()
        boss.vulnerability_rounds_remaining = 2
        boss.save()
        template = self.condition_zeroing(
            "Locked down",
            FoundationalCapability.MOVEMENT,
            FoundationalCapability.LIMB_USE,
            clash_lock=True,
        )
        apply_condition(boss.objectdb, template)

        lost = self.strike_the_boss()

        # The open window makes the boss one level less tough; the floor is the same.
        self.assertEqual(
            lost, expected_damage("Success", toughness=BOSS_TOUGHNESS - 1, hit_level=ATTACK_LEVEL)
        )

    # -- a ranged strike at point blank ----------------------------------------

    def place(self, character: ObjectDB, position) -> None:
        ObjectPosition.objects.update_or_create(objectdb=character, defaults={"position": position})

    def test_a_ranged_strike_from_the_targets_own_position_needs_no_roll(self) -> None:
        tank = self.tank("evasion")
        bow = _equip_weapon(tank, archetype=GearArchetype.RANGED)
        room = tank.location
        here = PositionFactory(room=room, name="Scenario Point Blank")
        there = PositionFactory(room=room, name="Scenario Far Side")
        self.place(self.boss().objectdb, here)

        self.place(tank, there)
        from_afar = self.strike_the_boss(weapon_id=bow.pk)
        self.place(tank, here)
        point_blank = self.strike_the_boss(weapon_id=bow.pk)

        self.assertEqual(from_afar, 0, "a roll was made, and it missed")
        self.assertGreater(point_blank, 0, "no roll was made, and the blow landed")

    def test_a_point_blank_strike_at_a_target_that_can_defend_is_no_critical_hit(self) -> None:
        """Owner ruling 2026-12-16, "Critical only if defenseless": the roll is skipped, but the
        blow lands as an ordinary hit, which floors the impact roll one grade below a critical's."""
        tank = self.tank("evasion")
        bow = _equip_weapon(tank, archetype=GearArchetype.RANGED)
        here = PositionFactory(room=tank.location, name="Scenario Point Blank Ruling")
        self.place(self.boss().objectdb, here)
        self.place(tank, here)

        ordinary = self.strike_the_boss(weapon_id=bow.pk)
        template = self.condition_zeroing(
            "Bound hand and foot", FoundationalCapability.MOVEMENT, FoundationalCapability.LIMB_USE
        )
        apply_condition(self.boss().objectdb, template)
        # The first shot wore the bow against the boss; a worn-out bow would deal less.
        bow.durability = bow.template.max_durability
        bow.save()
        critical = self.strike_the_boss(weapon_id=bow.pk)

        self.assertGreater(ordinary, 0, "no roll was made, and the blow landed")
        self.assertGreater(critical, ordinary, "only the defenseless boss is struck as a critical")

    # -- an NPC's blow at a defender who cannot defend herself ------------------

    def blow_on_defender(self) -> tuple[int, int]:
        """The boss's big blow at the unthreaded character, her defense roll a plain miss by
        two steps. Returns (health she lost, how many rolls she was asked for)."""
        defender = self.unthreaded()
        sheet = defender.sheet_data
        vitals = CharacterVitals.objects.get(character_sheet=sheet)
        vitals.health = vitals.max_health = vitals.base_max_health = DEFENDER_HEALTH
        vitals.save()
        encounter = self.encounter()
        participant = CombatParticipant.objects.get(character_sheet=sheet, encounter=encounter)
        action = CombatOpponentAction.objects.create(
            opponent=self.boss(),
            round_number=encounter.round_number,
            threat_entry=self.threat("blow"),
        )
        action.targets.add(participant)
        rolls: list[object] = []

        def missed_by_two(*_args, **_kwargs):
            rolls.append(1)
            return make_check_result(-2)

        _resolve_npc_action(self.boss(), action, None, missed_by_two)
        lost = DEFENDER_HEALTH - CharacterVitals.objects.get(character_sheet=sheet).health
        return lost, len(rolls)

    def test_a_defender_who_cannot_defend_is_asked_for_no_defense_roll(self) -> None:
        self.open_fight()
        by_roll, rolls_asked = self.blow_on_defender()
        template = self.condition_zeroing(
            "Paralysed", FoundationalCapability.MOVEMENT, FoundationalCapability.LIMB_USE
        )
        apply_condition(self.unthreaded(), template)

        without_a_roll, rolls_now = self.blow_on_defender()

        # A miss by two steps is an NPC crit, so the paralysed defender takes the same blow;
        # the difference is that her defense roll is never made.
        self.assertEqual(without_a_roll, by_roll)
        self.assertEqual(rolls_asked, rolls_now + 1)
        self.assertGreater(by_roll, 0)

    # -- a blow that is never rolled at a defender: the same critical every way it comes ----------

    def npc_blow_on(self, defender: ObjectDB, entry, *, toughness: int = -2) -> tuple[int, int]:
        """The boss's blow of ``entry`` at ``defender``, her defense roll a miss by two steps and
        her toughness roll at success level ``toughness``. Returns (health she lost, how many
        defense rolls she was asked for)."""
        sheet = defender.sheet_data
        vitals = CharacterVitals.objects.get(character_sheet=sheet)
        vitals.health = vitals.max_health = vitals.base_max_health = DEFENDER_HEALTH
        vitals.save()
        encounter = self.encounter()
        participant = CombatParticipant.objects.get(character_sheet=sheet, encounter=encounter)
        action = CombatOpponentAction.objects.create(
            opponent=self.boss(), round_number=encounter.round_number, threat_entry=entry
        )
        action.targets.add(participant)
        defense_rolls: list[int] = []

        def roll(*_args, **kwargs):
            if "situation_ctx" in kwargs:  # only the defense roll carries the situation
                defense_rolls.append(1)
                return make_check_result(MISSED_BY_TWO)
            return make_check_result(toughness)

        _resolve_npc_action(self.boss(), action, None, roll)
        lost = DEFENDER_HEALTH - CharacterVitals.objects.get(character_sheet=sheet).health
        return lost, len(defense_rolls)

    def entry(self, name: str, *, flat: bool = False, **fields):
        """A threat entry in a pool of its own, with the boss's blow's defense check unless
        ``flat``, which authors none."""
        defense = None if flat else self.threat("blow").defense_check_type
        return ThreatPoolEntryFactory(
            pool=ThreatPoolFactory(), name=name, defense_check_type=defense, **fields
        )

    def test_a_flat_blow_lands_as_the_critical_blow_does(self) -> None:
        """An entry with no defense check authored lands as a critical hit: the defender's
        toughness is held to the ceiling a critical gives it, which is the same blow whatever
        share staff author for Partial Success (the share is raised here so the two would part
        if the flat blow did not take the critical's ceiling)."""
        self.open_fight()
        share = ImpactGradeShare.objects.get(success_level=0)
        share.share = Decimal("0.5")
        share.save()
        defender = self.unthreaded()

        critical, asked = self.npc_blow_on(defender, self.threat("blow"), toughness=0)
        flat, flat_asked = self.npc_blow_on(defender, self.entry("Flat blow", flat=True))
        unshielded, _ = self.npc_blow_on(defender, self.threat("blow"), toughness=-2)

        self.assertEqual(flat, critical)
        self.assertEqual((asked, flat_asked), (1, 0))
        self.assertLess(critical, unshielded, "the share raised for Partial Success took effect")

    def fill_anima(self, character: ObjectDB) -> None:
        anima = CharacterAnima.objects.get(character=character.sheet_data)
        anima.current = anima.maximum = 200
        anima.save()

    def give_barrier(self, character: ObjectDB, pool: int) -> ConditionInstance:
        template = ConditionTemplateFactory(
            name=f"<placeholder> Barrier {character.pk}", reactive_anima_cost=2
        )
        return ConditionInstanceFactory(condition=template, target=character, absorb_remaining=pool)

    def test_a_barrier_defender_soaks_a_flat_blow_as_she_does_any_blow(self) -> None:
        self.open_fight()
        tank = self.tank("barrier")
        self.fill_anima(tank)
        flat = self.entry("Flat blow", flat=True)
        bare, _ = self.npc_blow_on(tank, flat)
        start = 10_000
        pool = self.give_barrier(tank, start)

        lost_flat, _ = self.npc_blow_on(tank, flat)
        soaked_flat = start - ConditionInstance.objects.get(pk=pool.pk).absorb_remaining
        pool.absorb_remaining = start
        pool.save()
        lost_critical, _ = self.npc_blow_on(tank, self.threat("blow"), toughness=0)
        soaked_critical = start - ConditionInstance.objects.get(pk=pool.pk).absorb_remaining

        self.assertGreater(bare, 0)
        self.assertLess(lost_flat, bare, "the pool takes most of the blow")
        self.assertGreater(soaked_flat, 0)
        self.assertEqual((lost_flat, soaked_flat), (lost_critical, soaked_critical))

    def test_a_missile_at_the_defenders_own_position_asks_her_for_no_defense_roll(self) -> None:
        self.open_fight()
        defender = self.unthreaded()
        spear = self.entry("Hurled spear", delivery=StrikeDelivery.MISSILE)
        room = defender.location
        here = PositionFactory(room=room, name="Scenario Spear Here")
        there = PositionFactory(room=room, name="Scenario Spear There")
        self.place(self.boss().objectdb, here)

        self.place(defender, there)
        apart_lost, apart_asked = self.npc_blow_on(defender, spear, toughness=2)
        self.place(defender, here)
        near_lost, near_asked = self.npc_blow_on(defender, spear, toughness=2)

        self.assertEqual((apart_asked, near_asked), (1, 0))
        # A miss by two steps is a critical, which holds the defender's toughness roll to Partial
        # Success; a defender who can defend is hit as an ordinary hit, which holds it to Success,
        # so a strong toughness roll turns more of the blow aside (owner ruling 2026-12-16).
        self.assertLess(near_lost, apart_lost)

    def test_a_defender_with_no_awareness_is_asked_for_no_defense_roll(self) -> None:
        self.open_fight()
        defender = self.unthreaded()
        _, asked = self.npc_blow_on(defender, self.threat("blow"))
        blind = self.condition_zeroing("Senseless", FoundationalCapability.AWARENESS)
        apply_condition(defender, blind)

        _, asked_senseless = self.npc_blow_on(defender, self.threat("blow"))

        self.assertEqual((asked, asked_senseless), (1, 0))

    def test_with_no_critical_outcome_tier_a_blow_that_needs_no_roll_is_an_error(self) -> None:
        template = self.condition_zeroing(
            "Bound hand and foot", FoundationalCapability.MOVEMENT, FoundationalCapability.LIMB_USE
        )
        apply_condition(self.boss().objectdb, template)
        CheckOutcome.objects.filter(success_level__gte=2).delete()

        with self.assertRaises(ModifierConfigError):
            self.strike_the_boss()

    # -- an opponent with no game object ------------------------------------------------------

    def test_an_opponent_with_no_game_object_is_rolled_against_and_never_defenseless(self) -> None:
        boss = self.boss()
        boss.objectdb = None
        boss.save()

        self.assertEqual(self.strike_the_boss(), 0, "a roll was made, and it missed")

    # -- a technique that reaches any position, and one that reaches the whole field ----------

    def declare_cast(self, opponent: CombatOpponent, **kwargs) -> None:
        """The caster declares her technique at ``opponent`` the way the web client does."""
        caster = self.caster()
        technique = CharacterTechnique.objects.filter(character=caster.sheet_data).first()
        response = self.api(self.account_of(caster)).post(
            f"/api/actions/characters/{caster.pk}/dispatch/",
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

    def cast_round(self, *, reach: str = TechniqueReach.ADJACENT, area: bool = False) -> None:
        """A round of the caster's cast at the boss, every roll at the lowest outcome, so a
        roll that was made would miss."""
        technique = CharacterTechnique.objects.get(character=self.caster().sheet_data).technique
        technique.reach = reach
        technique.target_type = ActionTargetType.AREA if area else ActionTargetType.SINGLE
        technique.save()
        encounter = self.encounter()
        if encounter.round_number == 0:
            self.open_fight()
        else:
            begin_declaration_phase(encounter)
        sheet = self.caster().sheet_data
        pool = FatiguePool.objects.get(character_sheet=sheet)
        pool.physical_current = pool.mental_current = 0
        pool.save()
        self.fill_anima(self.caster())
        for opponent in CombatOpponent.objects.filter(encounter=encounter):
            opponent.health = opponent.max_health = HEALTH
            opponent.save()
        self.declare_cast(self.boss())
        with force_every_check_outcome(CheckOutcome.objects.get(name="Critical Failure")):
            resolve_round(self.encounter())

    def lost(self, opponent: CombatOpponent) -> int:
        return HEALTH - CombatOpponent.objects.get(pk=opponent.pk).health

    def test_a_technique_that_reaches_any_position_is_ranged_at_point_blank(self) -> None:
        caster = self.caster()
        room = caster.location
        here = PositionFactory(room=room, name="Scenario Cast Here")
        there = PositionFactory(room=room, name="Scenario Cast There")
        self.place(self.boss().objectdb, here)

        self.place(caster, here)
        self.cast_round(reach=TechniqueReach.ANY)
        point_blank = self.lost(self.boss())
        self.place(caster, there)
        self.cast_round(reach=TechniqueReach.ANY)
        from_afar = self.lost(self.boss())
        self.place(caster, here)
        self.cast_round(reach=TechniqueReach.ADJACENT)
        adjacent = self.lost(self.boss())

        self.assertGreater(point_blank, 0, "no roll was made, and the blow landed")
        self.assertEqual((from_afar, adjacent), (0, 0), "a roll was made, and it missed")

    def test_an_area_cast_rolls_for_each_target_that_can_defend_and_skips_the_one_that_cannot(
        self,
    ) -> None:
        template = self.condition_zeroing(
            "Bound hand and foot", FoundationalCapability.MOVEMENT, FoundationalCapability.LIMB_USE
        )
        apply_condition(self.boss().objectdb, template)
        guard = CombatOpponentFactory(encounter=self.encounter(), name="Scenario Guard")

        self.cast_round(area=True)

        self.assertGreater(self.lost(self.boss()), 0, "the bound boss was struck with no roll")
        self.assertEqual(self.lost(guard), 0, "the guard's roll was made, and it missed")
