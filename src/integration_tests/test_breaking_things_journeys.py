"""Things take damage into a pool, and can be tough or weak to what strikes them (#5350).

A door, a wall or a vase is tough when it holds a property with a durability row, and the
property's value is its toughness level. Its pool is that level's value on the HEALTH lane; every
blow adds to the damage it has taken until the pool is spent and it breaks. A profile may add or
take away levels against a damage type and against area strikes. Striking something tougher than
the striker costs her (a bare hand: health; a weapon: wear).

The pure rules read their own small tables (HEALTH level 2 is 40; damage at level 3 is 4 to 8);
the strikes read the seeded placeholder damage tables.
"""

from __future__ import annotations

from decimal import Decimal

from evennia.objects.models import ObjectDB
from evennia.utils.idmapper.models import flush_cache

from evennia_extensions.factories import ObjectDBFactory
from integration_tests.harness import JourneyCase
from world.checks.constants import ModifierLane
from world.checks.exceptions import ModifierConfigError
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.modifier_models import ModifierLevelBaseline
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CreatureTemplateFactory,
)
from world.combat.models import CombatOpponent, ResistanceProfile, ResistanceProfileEntry
from world.combat.services.damage_level import toughness_level
from world.combat.services.thing_damage import (
    damage_thing,
    recoil_damage,
    strike_thing,
    thing_pool,
    thing_toughness_level,
)
from world.combat.test_helpers import seed_damage_levels
from world.combat.tests.test_mounted_combat import _equip_weapon
from world.conditions.factories import (
    ConditionResistanceModifierFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.services import apply_condition
from world.items.constants import GearArchetype
from world.mechanics.constants import DEFAULT_DURABILITY_PROPERTY_NAME
from world.mechanics.factories import ObjectPropertyFactory, PropertyFactory
from world.mechanics.models import ObjectDamage, PropertyDurability
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.vitals.models import CharacterVitals


def _lane(lane: str, **baselines: int) -> None:
    for level, baseline in baselines.items():
        ModifierLevelBaseline.objects.get_or_create(
            lane=lane, level=int(level.removeprefix("level")), defaults={"baseline": baseline}
        )


class BreakingAThing(JourneyCase):
    """The pure rules, on small tables the test writes."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        _lane(ModifierLane.HEALTH, level1=20, level2=40, level3=60)
        _lane(ModifierLane.DAMAGE_MIN, level1=1, level2=2, level3=4)
        _lane(ModifierLane.DAMAGE_MAX, level1=2, level2=4, level3=8)
        cls.profile_pk = ResistanceProfile.objects.create(name="Old oak").pk
        cls.fire_pk = DamageTypeFactory(name="Scorching").pk
        cls.durable = PropertyFactory(name="Sturdy")
        PropertyDurability.objects.create(
            property=cls.durable, resistance_profile_id=cls.profile_pk
        )
        cls.durable_pk = cls.durable.pk
        cls.door_pk = ObjectDBFactory(db_key="a door").pk
        ObjectPropertyFactory(object_id=cls.door_pk, property=cls.durable, value=2)
        cls.plain_pk = ObjectDBFactory(db_key="a puddle").pk
        cls.default_property_pk = PropertyFactory(name=DEFAULT_DURABILITY_PROPERTY_NAME).pk
        cls.default_row_pk = PropertyDurability.objects.create(
            property_id=cls.default_property_pk, default_level=1
        ).pk
        flush_cache()

    def door(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.door_pk)

    def test_the_pool_is_the_healths_value_at_the_toughness_level(self) -> None:
        self.assertEqual(thing_pool(self.door()), 40)

    def test_blows_fill_the_pool_and_the_last_one_breaks_the_thing(self) -> None:
        taken = []
        for _blow in range(3):
            row = damage_thing(self.door(), 15)
            taken.append((row.damage_taken, row.broken_at is not None))

        self.assertEqual(taken, [(15, False), (30, False), (45, True)])

    def test_a_thing_with_no_durability_is_tough_by_the_default_row_and_breaks(self) -> None:
        plain = ObjectDB.objects.get(pk=self.plain_pk)

        self.assertEqual(thing_toughness_level(plain, damage_type=None), Decimal(1))
        self.assertEqual(thing_pool(plain), 20)
        taken = []
        for _blow in range(2):
            row = damage_thing(plain, 10)
            taken.append((row.damage_taken, row.broken_at is not None))

        self.assertEqual(taken, [(10, False), (20, True)])

    def test_no_default_row_or_no_level_on_it_is_an_error(self) -> None:
        plain = ObjectDB.objects.get(pk=self.plain_pk)
        row = PropertyDurability.objects.get(pk=self.default_row_pk)
        row.default_level = None
        row.save()

        with self.assertRaises(PropertyDurability.DoesNotExist):
            thing_toughness_level(plain, damage_type=None)

        row.delete()

        with self.assertRaises(PropertyDurability.DoesNotExist):
            thing_toughness_level(plain, damage_type=None)

    def test_a_level_with_no_row_is_an_error(self) -> None:
        ObjectPropertyFactory(object_id=self.plain_pk, property=self.durable, value=9)

        with self.assertRaises(ModifierConfigError):
            thing_pool(ObjectDB.objects.get(pk=self.plain_pk))

    def test_a_profile_row_for_a_damage_type_moves_the_toughness(self) -> None:
        fire = DamageTypeFactory(name="Scorching")
        ResistanceProfileEntry.objects.create(
            profile_id=self.profile_pk, damage_type=fire, extra_levels=-1
        )

        self.assertEqual(thing_toughness_level(self.door(), damage_type=fire), Decimal(1))
        self.assertEqual(thing_toughness_level(self.door(), damage_type=None), Decimal(2))

    def test_the_profiles_area_column_moves_the_toughness_of_an_area_strike(self) -> None:
        profile = ResistanceProfile.objects.get(pk=self.profile_pk)
        profile.area_extra_levels = -1
        profile.save()

        self.assertEqual(
            thing_toughness_level(self.door(), damage_type=None, is_area=True), Decimal(1)
        )
        self.assertEqual(
            thing_toughness_level(self.door(), damage_type=None, is_area=False), Decimal(2)
        )

    def test_a_blow_against_something_tougher_costs_the_middle_of_the_gap_s_range(self) -> None:
        self.assertEqual(
            recoil_damage(striking_toughness=Decimal(1), struck_toughness=Decimal(4)), 6
        )

    def test_a_blow_against_something_no_tougher_costs_nothing(self) -> None:
        self.assertEqual(
            recoil_damage(striking_toughness=Decimal(5), struck_toughness=Decimal(4)), 0
        )


class StrikingAThing(JourneyCase):
    """Strikes, on the seeded placeholder tables."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_check_resolution_tables()  # the outcome tiers a blow with no roll lands as
        seed_damage_levels()
        strength = StatTraitFactory(name="strength")
        for attack in ("Unarmed Attack", "Melee Attack"):
            CheckTypeTraitFactory(
                check_type=CheckTypeFactory(name=attack), trait=strength, weight=1
            )
        room = cls.make_room("The Barbican")
        striker = cls.make_player("Wall Breaker", room=room)
        CharacterTraitValueFactory(character=striker.sheet_data, trait=strength, value=20)
        CharacterVitals.objects.create(
            character_sheet=striker.sheet_data, health=100, max_health=100, base_max_health=100
        )
        cls.striker_pk = striker.pk
        from world.vitals.services import get_vitals_consequence_config

        config = get_vitals_consequence_config()
        config.physical_damage_type = DamageTypeFactory(name="Bludgeoning")
        config.save()
        cls.physical_pk = config.physical_damage_type.pk
        durable = PropertyFactory(name="Masonry")
        PropertyDurability.objects.create(property=durable)
        wall = ObjectDBFactory(db_key="a curtain wall", location=room)
        ObjectPropertyFactory(object=wall, property=durable, value=4)
        cls.wall_pk = wall.pk
        flush_cache()

    @property
    def physical(self):
        from world.conditions.models import DamageType

        return DamageType.objects.get(pk=self.physical_pk)

    def striker(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.striker_pk)

    def wall(self) -> ObjectDB:
        return ObjectDB.objects.get(pk=self.wall_pk)

    def health(self) -> int:
        return CharacterVitals.objects.get(character_sheet=self.striker().sheet_data).health

    def test_a_strike_adds_to_the_pool_and_never_does_less_than_one(self) -> None:
        result = strike_thing(
            self.striker().sheet_data, self.wall(), weapon=None, technique=None, scene=None
        )

        self.assertGreaterEqual(result.damage, 1)
        self.assertEqual(ObjectDamage.objects.get(objectdb=self.wall()).damage_taken, result.damage)

    def test_a_bare_hand_against_a_tougher_wall_hurts_the_striker(self) -> None:
        result = strike_thing(
            self.striker().sheet_data, self.wall(), weapon=None, technique=None, scene=None
        )

        self.assertGreater(result.recoil, 0)
        self.assertEqual(self.health(), 100 - result.recoil)

    def test_a_strike_with_a_technique_takes_no_recoil(self) -> None:
        """A magically enhanced strike never costs the striker (owner ruling 2026-12-16)."""
        from world.magic.factories import TechniqueFactory

        result = strike_thing(
            self.striker().sheet_data,
            self.wall(),
            weapon=None,
            technique=TechniqueFactory(),
            scene=None,
        )

        self.assertGreaterEqual(result.damage, 1)
        self.assertEqual((result.recoil, result.weapon_wear), (0, 0))
        self.assertEqual(self.health(), 100)

    def test_a_striker_toughened_past_the_wall_takes_no_recoil(self) -> None:
        template = ConditionTemplateFactory(name="Stone skin")
        # Resistance to Physical, which the untyped blow is, worth several levels at level 1.
        physical = self.physical
        ConditionResistanceModifierFactory(
            condition=template, damage_type=physical, modifier_value=40
        )
        apply_condition(self.striker(), template)
        flush_cache()

        result = strike_thing(
            self.striker().sheet_data, self.wall(), weapon=None, technique=None, scene=None
        )

        self.assertEqual(result.recoil, 0)
        self.assertEqual(self.health(), 100)

    def test_a_weapon_takes_the_recoil_as_wear_and_the_striker_is_unhurt(self) -> None:
        sword = _equip_weapon(self.striker(), archetype=GearArchetype.MELEE_ONE_HAND)
        before = sword.durability

        result = strike_thing(
            self.striker().sheet_data, self.wall(), weapon=sword, technique=None, scene=None
        )

        sword.refresh_from_db()
        self.assertEqual(self.health(), 100)
        self.assertEqual(result.recoil, 0)
        self.assertGreater(result.weapon_wear, 0)
        self.assertEqual(sword.durability, max(0, before - result.weapon_wear))


class AnOpponentWeakToAreaStrikes(JourneyCase):
    """A resistance profile's area column, read for a creature in a fight."""

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()
        profile = ResistanceProfile.objects.create(name="Thin hide", area_extra_levels=-1)
        template = CreatureTemplateFactory(resistance_profile=profile)
        encounter = CombatEncounterFactory()
        cls.opponent_pk = CombatOpponentFactory(
            encounter=encounter, creature_template=template, level=3
        ).pk
        flush_cache()

    def test_an_area_strike_meets_one_level_less_toughness_than_a_single_strike(self) -> None:
        opponent = CombatOpponent.objects.get(pk=self.opponent_pk)

        single = toughness_level(opponent, damage_type=None, is_area=False)
        area = toughness_level(opponent, damage_type=None, is_area=True)

        self.assertEqual(single - area, Decimal(1))
