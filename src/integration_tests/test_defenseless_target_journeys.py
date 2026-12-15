"""A blow at a target that cannot defend itself needs no attack roll (#5350, step 12).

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

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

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
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome, make_check_result
from world.classes.factories import CharacterClassLevelFactory
from world.combat.models import CombatOpponent, CombatOpponentAction, CombatParticipant
from world.combat.services import _resolve_npc_action, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.combat.tests.test_mounted_combat import _equip_weapon
from world.conditions.constants import FoundationalCapability
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionCapabilityEffectFactory,
    ConditionTemplateFactory,
)
from world.conditions.services import apply_condition
from world.items.constants import GearArchetype
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

#: Tenths of a level far enough below an unimpaired mortal's innate level to reach 0.
ZEROED = -200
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
        for pk in (cls.unthreaded_pk, *cls.tank_pks.values()):
            sheet = ObjectDB.objects.get(pk=pk).sheet_data
            CharacterClassLevelFactory(character=sheet, level=CHARACTER_LEVEL)
            sheet.invalidate_class_level_cache()
            CharacterTraitValueFactory(character=sheet, trait=strength, value=STRENGTH)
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
