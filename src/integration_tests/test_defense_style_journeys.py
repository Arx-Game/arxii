"""Journeys for how a combat style decides a character's defense (#4809, slice 5 of #4759).

The same NPC blow, a strike that carries a defence check, lands on a fighter. The defence roll
is held at a plain failure (success level 0, the full-damage rung), so the blow arrives whole
and only the barrier style decides what comes off it. How much the blow is worth is worked out
by ``npc_blow_damage``: the attacker's level, read at the middle of its damage range, less the
fighter's toughness (#5424). Worn armor and the mitigation leak no longer take points off the
blow (armor is part of the toughness), so only the barrier style, a ward that rolls before it
absorbs, is still decided here.

- Barrier style, behind a 100-point ward: the defence roll sets how much of the blow the ward
  lets leak past it (30 percent at Partial Success, 15 at Success, 60 on a failure), and a
  critical roll deflects the blow free. What leaks lands, less what toughness mitigates.
- No style: the field absorbs without a roll, and only the defence roll and the toughness roll
  after it are rolled (the behavior before #4759). A vow carries no defense of its own (#4975).

The leak shares come from ``BARRIER_LEAK_PERCENT_BY_SUCCESS_LEVEL`` in ``world.combat.constants``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

from integration_tests.harness import JourneyCase
from world.checks.factories import CheckTypeFactory
from world.checks.test_helpers import make_check_result
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.constants import (
    OpponentTier,
    ParticipantStatus,
    StrikeDelivery,
    TargetingMode,
    TargetSelection,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatParticipantFactory,
    CreatureTemplateFactory,
    OpponentTierTemplateFactory,
    ThreatPoolEntryFactory,
    ThreatPoolFactory,
    wire_armor_soak_modifier_target,
)
from world.combat.services import resolve_round
from world.combat.services.boss.creature_spawn import spawn_from_creature_template
from world.combat.services.damage_level import npc_blow_damage
from world.combat.test_helpers import seed_damage_levels
from world.conditions.constants import FORCE_FIELD_CONDITION_NAME
from world.conditions.factories import ConditionInstanceFactory
from world.conditions.models import ConditionInstance, ConditionTemplate
from world.conditions.services import _install_reactive_side_effects
from world.covenants.constants import CovenantType, DefenseStyle
from world.covenants.factories import (
    CombatStyleFactory,
    CombatStyleGearFactory,
    CovenantFactory,
    CovenantRoleBonusFactory,
    CovenantRoleFactory,
    engage_vow_with_thread,
)
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import EquippedItemFactory, ItemInstanceFactory, ItemTemplateFactory
from world.magic.effect_palette_content import ensure_force_field_content
from world.magic.factories import CharacterAnimaFactory
from world.mechanics.factories import CharacterEngagementFactory
from world.scenes.constants import RoundStatus
from world.seeds.checks import seed_check_resolution_tables
from world.vitals.models import CharacterVitals

STRIKE = 10
ARMOR = 4
HEALTH = 100
WARD = 100


class RollsInTurn:
    """A defence roll that hands out success levels per character, in the order rolled."""

    def __init__(self, levels: dict[str, list[int]]) -> None:
        self.levels = levels
        self.calls: dict[str, int] = {}

    def __call__(self, character: Any, *_args: object, **_kwargs: object) -> MagicMock:
        name = character.db_key
        self.calls[name] = self.calls.get(name, 0) + 1
        queue = self.levels.get(name, [])
        return make_check_result(queue.pop(0) if queue else 0)


def _clean_hit(*_args: object, **_kwargs: object) -> MagicMock:
    return make_check_result(2)


class _TheYard(JourneyCase):
    """One fighter in light armor, one blade, a fight in DECLARING round 1."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()
        ensure_force_field_content()
        OpponentTierTemplateFactory(tier=OpponentTier.MOOK, base_health=30, base_soak=0)
        self.room = self.make_room("The Yard")
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.room
        )
        self.defense = CheckTypeFactory(name="Parry")
        self.evasion = CombatStyleFactory(
            name="Duelist's Footwork", defense_style=DefenseStyle.EVASION, armor_share_tenths=5
        )
        self.mitigation = CombatStyleFactory(
            name="Shieldwall Drill", defense_style=DefenseStyle.GEAR_SOAK, armor_share_tenths=10
        )
        self.barrier = CombatStyleFactory(
            name="Warding Stance", defense_style=DefenseStyle.BARRIER, armor_share_tenths=5
        )

    def fighter(self, name: str, *, style=None):
        character = self.make_player(name, room=self.room)
        sheet = character.sheet_data
        CharacterVitals.objects.create(
            character_sheet=sheet, health=HEALTH, max_health=HEALTH, base_max_health=HEALTH
        )
        CharacterAnimaFactory(character=sheet, current=20, maximum=20)
        CharacterEngagementFactory(character=sheet)
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        template = ItemTemplateFactory(
            name=f"{name}'s jerkin",
            gear_archetype=GearArchetype.LIGHT_ARMOR,
            base_armor_soak=ARMOR,
            max_durability=30,
        )
        EquippedItemFactory(
            character=sheet,
            item_instance=ItemInstanceFactory(template=template, durability=30),
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        character.equipped_items.invalidate()
        if style is not None:
            sheet.combat_style = style
            sheet.save(update_fields=["combat_style"])
        return character

    def ward(self, character, buffer: int = 10) -> ConditionInstance:
        template = ConditionTemplate.objects.get(name=FORCE_FIELD_CONDITION_NAME)
        inst = ConditionInstanceFactory(condition=template, target=character)
        inst.absorb_remaining = buffer
        inst.save(update_fields=["absorb_remaining"])
        _install_reactive_side_effects(character, template, inst)
        character.trigger_handler.refresh()
        return inst

    def blade(self, *, level: int = 1) -> None:
        pool = ThreatPoolFactory(name="Blade attacks")
        self.blade_entry = ThreatPoolEntryFactory(
            pool=pool,
            name="Blade strike",
            delivery=StrikeDelivery.MELEE,
            targeting_mode=TargetingMode.SINGLE,
            target_selection=TargetSelection.HIGHEST_THREAT,
            defense_check_type=self.defense,
        )
        template = CreatureTemplateFactory(
            name="Blade", tier=OpponentTier.MOOK, threat_pool=pool, speed_hops=0
        )
        self.blade_opponent = spawn_from_creature_template(self.encounter, template)
        self.blade_opponent.level = level
        self.blade_opponent.save(update_fields=["level"])

    def blow_to(self, victim) -> int:
        """What the blade's strike is worth to ``victim`` whole, before any ward: the
        attacker's level read in its damage range, less the victim's toughness (#5424)."""
        return npc_blow_damage(self.blade_opponent, self.blade_entry, victim.sheet_data)

    def resolve(self, roll: RollsInTurn) -> None:
        resolve_round(self.encounter, defense_check_fn=roll, offense_check_fn=_clean_hit)

    def health(self, character) -> int:
        return CharacterVitals.objects.get(character_sheet=character.sheet_data).health


class TheBarrierRolls(_TheYard):
    """A level 5 blade strikes Sel behind a 100-point ward. At that level the blow reads the
    middle of the level 5 damage range, 64 (the range's ends 51 and 76 rounded, then halved),
    and Sel's toughness of level 0 is four levels short of it, so toughness mitigates nothing:
    the ward's share and what leaks past it are the whole of what is decided here. What leaks is
    the share of what the ward would absorb that the defence roll sets
    (``BARRIER_LEAK_PERCENT_BY_SUCCESS_LEVEL``: 30 at Partial Success, 15 at Success, and 60 on
    a failure), rounded down; a critical roll deflects the blow free."""

    BLOW = 64

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.sel = self.fighter("Sel", style=self.barrier)
        self.ward_instance = self.ward(self.sel, buffer=WARD)
        self.blade(level=5)

    def absorbed(self, ward: ConditionInstance, buffer: int) -> int:
        """How much of its ``buffer`` the ward took; a spent ward is gone."""
        left = ConditionInstance.objects.filter(pk=ward.pk).first()
        return buffer - (left.absorb_remaining if left is not None else 0)

    def blow_with_defence_roll(self, defence_level: int) -> RollsInTurn:
        """The blade strikes Sel; her defence roll lands at ``defence_level``, and her
        toughness roll after it (when the blow reaches her) at Partial Success."""
        roll = RollsInTurn({"Sel": [defence_level, 0]})
        self.resolve(roll)
        return roll

    def test_a_partial_success_roll_leaks_thirty_percent_past_the_ward(self) -> None:
        roll = self.blow_with_defence_roll(0)

        # The ward would take 64; 30 percent of that, 19, leaks and 45 is worn from the ward.
        self.assertEqual(roll.calls["Sel"], 2)  # the defence roll, then her toughness roll
        self.assertEqual(self.absorbed(self.ward_instance, WARD), 45)
        self.assertEqual(self.health(self.sel), HEALTH - 19)

    def test_a_success_roll_leaks_fifteen_percent_past_the_ward(self) -> None:
        self.blow_with_defence_roll(1)

        # 15 percent of 64, 9, leaks and 55 is worn from the ward.
        self.assertEqual(self.absorbed(self.ward_instance, WARD), 55)
        self.assertEqual(self.health(self.sel), HEALTH - 9)

    def test_a_critical_roll_deflects_the_blow_free(self) -> None:
        roll = self.blow_with_defence_roll(2)

        self.assertEqual(roll.calls["Sel"], 1)  # the defence roll only: no blow reached her
        self.assertEqual(self.health(self.sel), HEALTH)
        self.assertEqual(self.absorbed(self.ward_instance, WARD), 0)

    def test_a_failed_roll_leaks_sixty_percent_past_the_ward(self) -> None:
        self.blow_with_defence_roll(-1)

        # 60 percent of 64, 38, leaks and 26 is worn from the ward.
        self.assertEqual(self.absorbed(self.ward_instance, WARD), 26)
        self.assertEqual(self.health(self.sel), HEALTH - 38)


class TheWardWithNoStyle(_TheYard):
    """Bram has no combat style, so his ward absorbs without a roll."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_with_no_style_the_ward_absorbs_without_a_roll(self) -> None:
        bram = self.fighter("Bram")
        small_ward = 6
        ward = self.ward(bram, buffer=small_ward)
        self.blade()
        # A level 1 blade reads the middle of the level 1 range (10 to 15), 13. Bram is level 1,
        # and his toughness is half of that level's points: half a level, a gap of 0.5. The gap
        # table has 40 percent at 0 and 25 at 1, so 32.5 percent comes off: 8.775, rounded to 9.
        blow = 9
        roll = RollsInTurn({"Bram": [0]})

        self.resolve(roll)

        # The defence roll and the toughness roll after it: the ward rolls nothing.
        self.assertEqual(roll.calls["Bram"], 2)
        # The ward is spent on the blow and the rest of it lands.
        self.assertEqual(self.health(bram), HEALTH - (blow - small_ward))
        self.assertFalse(ConditionInstance.objects.filter(pk=ward.pk).exists())


class AVowTheStyleDoesNotListChangesOnlyTheArmorBucket(_TheYard):
    """Two fighters wear the same armor under the same evasion style, each sworn to a vow. The
    style lists light armor and one of the two vows.

    Only the setup lives here: other journeys build on ``holder`` (a sworn fighter in the
    style) and on the listed and unlisted vows. The tests that checked how the style's armor
    share and the vow's resonant soak add up as flat soak on a blow are gone, because armor
    and resonant soak no longer take points off a blow (#5424): they are part of toughness.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    RESONANT = 1

    def setUp(self) -> None:
        super().setUp()
        self.soak_target = wire_armor_soak_modifier_target()
        self.style = CombatStyleFactory(
            name="Duelist's Footwork Two", defense_style=DefenseStyle.EVASION, armor_share_tenths=5
        )
        CombatStyleGearFactory(style=self.style, gear_archetype=GearArchetype.LIGHT_ARMOR)
        self.listed_vow = CovenantRoleFactory(name="Quicksilver")
        self.unlisted_vow = CovenantRoleFactory(name="Bulwark")
        self.style.compatible_roles.add(self.listed_vow)

    def holder(self, name: str, vow):
        """A fighter of level 1 in the style, sworn to ``vow`` (1 resonant soak a level)."""
        character = self.fighter(name, style=self.style)
        sheet = character.sheet_data
        CharacterClassLevelFactory(
            character=sheet, character_class=CharacterClassFactory(), level=1
        )
        sheet.invalidate_class_level_cache()
        CovenantRoleBonusFactory(
            covenant_role=vow, modifier_target=self.soak_target, bonus_per_level=self.RESONANT
        )
        engage_vow_with_thread(
            sheet,
            vow,
            covenant=CovenantFactory(covenant_type=CovenantType.DURANCE),
            thread_level=10,
        )
        return character
