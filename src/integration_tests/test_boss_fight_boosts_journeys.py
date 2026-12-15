"""Boosts as sized modifiers, varied from the shared boss scenario (#5424, spec step 5).

A pull, a vow's role bonus and a covenant's level bonus are each a share of a level, not flat
points. Every test here is a variation of ``BossFightScenarioCase``: it changes one piece of the
fight (a hard pull, a vow worn in gear it does not cover, a covenant above its holder) and reads
the level terms the boost gives, through the seam the damage level will read them by
(``collect_level_terms``).

The expected numbers come from the placeholder ladder this test seeds. The check lane's level
width is 8 points at every level, so a modifier of size S is worth S percent of 8 points to a
holder of level 1, and a level 1 character reads as 8 points per level.
"""

from __future__ import annotations

from decimal import Decimal

from evennia.utils.idmapper.models import flush_cache

from integration_tests.test_boss_fight_scenario_journeys import BossFightScenarioCase
from world.checks.constants import LevelTarget, ModifierSize
from world.checks.modifier_models import ModifierLevelBaseline
from world.classes.factories import CharacterClassLevelFactory
from world.combat.factories import wire_armor_soak_modifier_target
from world.covenants.models import CharacterCovenantRole, CovenantLevelBonus, CovenantRoleBonus
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import EquippedItemFactory, ItemInstanceFactory, ItemTemplateFactory
from world.items.models import EquippedItem
from world.magic.constants import PULL_TIER_SIZES, EffectKind, TargetKind
from world.magic.factories import ThreadPullCostFactory, ThreadPullEffectFactory
from world.magic.models import CharacterAnima
from world.mechanics.factories import ModifierCategoryFactory, ModifierTargetFactory
from world.mechanics.level_terms import LevelTermContext, collect_level_terms
from world.seeds.modifier_values import seed_modifier_value_tables

#: One level's width on the seeded check lane, in points.
LEVEL_WIDTH = 8


class BoostVariations(BossFightScenarioCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_modifier_value_tables()
        flush_cache()

    def levels(self, character, target: str) -> list:
        """The level terms ``character`` has for ``target`` in the open fight."""
        return collect_level_terms(
            character.sheet_data,
            target=target,
            context=LevelTermContext(encounter=self.encounter()),
        )

    def total(self, character, target: str) -> Decimal:
        return sum((term.levels for term in self.levels(character, target)), Decimal(0))

    def engaged_role(self, character):
        return CharacterCovenantRole.objects.get(
            character_sheet=character.sheet_data, engaged=True
        ).covenant_role

    # -- a hard pull ---------------------------------------------------------------

    def test_hard_pull_is_about_a_level(self) -> None:
        """A tier 3 pull through the caster's vow thread adds about a level to the cast's
        damage, and the same to toughness and healing, but nothing to the hit and defense
        rolls, which already count a pull as flat points."""
        caster = self.caster()
        sheet = caster.sheet_data
        (thread,) = caster.threads.threads_of_kind(TargetKind.COVENANT_ROLE)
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
        CharacterAnima.objects.update_or_create(
            character=sheet, defaults={"current": 50, "maximum": 50}
        )
        self.open_fight()
        self.assertEqual(self.levels(caster, LevelTarget.DAMAGE), [])

        told = self.web(caster, "combat_pull", pull_tier=3, pull_thread_ids=[thread.pk])
        self.assertTrue(told.detail.success, told.detail.message)

        damage = self.levels(caster, LevelTarget.DAMAGE)
        self.assertEqual(len(damage), 1, damage)
        self.assertGreaterEqual(damage[0].levels, Decimal("0.8"))
        self.assertLessEqual(damage[0].levels, Decimal("1.2"))
        for target in (
            LevelTarget.ATTACK,
            LevelTarget.DEFENSE,
            LevelTarget.TOUGHNESS,
            LevelTarget.HEALING,
        ):
            self.assertEqual(self.total(caster, target), damage[0].levels)

    # -- no threads, no covenant ---------------------------------------------------

    def test_unthreaded_character_has_no_level_terms(self) -> None:
        """The character with no threads and no covenant has nothing to add anywhere, even
        with every boost authored, so the covenant tank and the caster outclass her."""
        role = self.engaged_role(self.tank("mitigation"))
        target = wire_armor_soak_modifier_target()
        CovenantRoleBonus.objects.create(
            covenant_role=role, modifier_target=target, bonus_per_level=1, size=ModifierSize.FULL
        )
        self.open_fight()

        bare = self.unthreaded()
        for target_name in LevelTarget.values:
            self.assertEqual(self.levels(bare, target_name), [], target_name)
        self.assertGreater(self.total(self.tank("mitigation"), LevelTarget.TOUGHNESS), 0)

    # -- the vow, in gear it covers and gear it does not ----------------------------

    def wear_heavy_armor(self, character) -> None:
        """Swap the tank's jerkin for heavy armor with the same soak: a kind the tank's
        style does not list, so the vow does not cover it."""
        sheet = character.sheet_data
        EquippedItem.objects.filter(character=sheet).delete()
        template = ItemTemplateFactory(
            name="Scenario Plate", gear_archetype=GearArchetype.HEAVY_ARMOR, base_armor_soak=4
        )
        EquippedItemFactory(
            character=sheet,
            item_instance=ItemInstanceFactory(template=template, durability=30),
            body_region=BodyRegion.TORSO,
            equipment_layer=EquipmentLayer.BASE,
        )
        character.equipped_items.invalidate()

    def test_vow_off_in_uncovered_gear(self) -> None:
        """The mitigation tank's vow is a full level of toughness in the armor its style
        covers. In armor it does not cover, only the part of the bonus above the armor's own
        soak counts: 8 points less 4 soak is half."""
        tank = self.tank("mitigation")
        CovenantRoleBonus.objects.create(
            covenant_role=self.engaged_role(tank),
            modifier_target=wire_armor_soak_modifier_target(),
            bonus_per_level=1,
            size=ModifierSize.FULL,
        )
        self.open_fight()

        covered = self.levels(tank, LevelTarget.TOUGHNESS)
        self.wear_heavy_armor(tank)
        uncovered = self.levels(tank, LevelTarget.TOUGHNESS)

        self.assertEqual([term.levels for term in covered], [Decimal(1)])
        self.assertEqual([term.levels for term in uncovered], [Decimal("0.5")])

    # -- a covenant above its holder -------------------------------------------------

    def test_level_five_vow_on_level_two_character(self) -> None:
        """A level 5 covenant's bonus on a level 2 character is worth more than its size:
        each level of the covenant is wider than each of the character's. Nothing raises."""
        tank = self.tank("barrier")
        sheet = tank.sheet_data
        # A wider ladder from level 3 up: a level 5 modifier is 16 points wide, a level 2
        # character's level 8.
        for baseline in ModifierLevelBaseline.objects.filter(lane="check", level__gte=4):
            baseline.baseline = 34 + 16 * (baseline.level - 3)
            baseline.save()
        CharacterClassLevelFactory(character=sheet, level=2)
        sheet.invalidate_class_level_cache()
        membership = CharacterCovenantRole.objects.get(character_sheet=sheet, engaged=True)
        covenant = membership.covenant
        covenant.level = 5
        covenant.save()
        CovenantLevelBonus.objects.create(
            modifier_target=ModifierTargetFactory(
                name="attack", category=ModifierCategoryFactory(name="combat")
            ),
            bonus_per_level=1,
            size=ModifierSize.FULL,
        )
        self.open_fight()

        terms = self.levels(tank, LevelTarget.ATTACK)

        self.assertEqual(len(terms), 1)
        fraction = Decimal(ModifierSize.FULL) / 100
        self.assertGreater(terms[0].levels, fraction)
        # The covenant is worth 16 points (its level's width). The character stands at 26
        # points (level 2): 8 of them finish level 2, one whole level, and the other 8 go
        # half way through level 3, which this ladder makes 16 wide. One and a half levels.
        self.assertEqual(terms[0].levels, Decimal("1.5"))
