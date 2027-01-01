"""Tests for the smooth execute damage ramp (#2643).

``execute_missing_health_multiplier`` scales a hit's damage up as the target's
PRE-hit health runs low: ``factor = 1 + multiplier * missing_health_fraction``.
Default 0 on every damage profile is a byte-identical no-op — proven by the
existing (untouched) damage tests continuing to pass unmodified.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import TestCase, tag

from actions.constants import ActionBackend
from actions.factories import ActionTemplateFactory
from actions.player_interface import dispatch_player_action
from actions.types import ActionRef
from world.checks.constants import ModifierSize
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassLevelFactory
from world.combat.constants import MELEE_STRIKE_CHECK_TYPE_NAME
from world.combat.factories import CombatOpponentFactory, CombatParticipantFactory
from world.combat.models import CombatEncounter, CombatOpponent
from world.combat.services import (
    apply_damage_to_opponent,
    apply_damage_to_participant,
    begin_declaration_phase,
    resolve_round,
)
from world.combat.test_helpers import FightSetup
from world.conditions.factories import DamageTypeFactory
from world.items.constants import BodyRegion, EquipmentLayer, GearArchetype
from world.items.factories import EquippedItemFactory, ItemInstanceFactory, ItemTemplateFactory
from world.magic.factories import (
    BinaryEffectTypeFactory,
    CharacterTechniqueFactory,
    GiftFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.scenes.constants import RoundStatus
from world.skills.factories import MagicSkillFactory
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.services import ensure_canonical_check_outcome
from world.vitals.factories import CharacterVitalsFactory
from world.vitals.services import get_vitals_consequence_config

#: The opponent an enchanted Strike is made at: a quarter of its health already lost.
FULL_HEALTH = 100_000
WOUNDED_HEALTH = 75_000
#: An execute multiplier that doubles a hit on a target a quarter of its health down: a hit is
#: scaled by 1 + multiplier * the share of health lost, and 1 + 4 * 0.25 is 2.
DOUBLING_MULTIPLIER = Decimal("4.00")


class OpponentExecuteTests(TestCase):
    """Execute factor math at the opponent damage seam, priced off PRE-hit health."""

    def test_zero_multiplier_is_a_no_op(self):
        opponent = CombatOpponentFactory(health=50, max_health=100, soak_value=0)

        result = apply_damage_to_opponent(
            opponent, 100, execute_missing_health_multiplier=Decimal(0)
        )

        self.assertEqual(result.damage_dealt, 100)

    def test_half_health_multiplier_scales_damage(self):
        """50% missing health * multiplier 1.0 -> factor 1.5."""
        opponent = CombatOpponentFactory(health=50, max_health=100, soak_value=0)

        result = apply_damage_to_opponent(
            opponent, 100, execute_missing_health_multiplier=Decimal("1.0")
        )

        # missing_health_fraction = 1 - 50/100 = 0.5; factor = 1 + 1.0*0.5 = 1.5
        self.assertEqual(result.damage_dealt, 150)

    def test_full_health_target_gets_no_execute_bonus(self):
        """At full health, missing_health_fraction is 0 -> factor 1 (no change)."""
        opponent = CombatOpponentFactory(health=100, max_health=100, soak_value=0)

        result = apply_damage_to_opponent(
            opponent, 100, execute_missing_health_multiplier=Decimal("2.0")
        )

        self.assertEqual(result.damage_dealt, 100)

    def test_second_hit_prices_off_health_left_by_the_first_hit(self):
        """Two sequential hits: the second hit's execute basis is the health the
        FIRST hit left behind — pre-hit for THAT hit, never a recursive self-reference."""
        opponent = CombatOpponentFactory(health=100, max_health=100, soak_value=0)

        # First hit: full health -> no execute bonus. 100 -> health drops to 0? No,
        # use a smaller hit so health remains positive for a meaningful second hit.
        first = apply_damage_to_opponent(
            opponent, 20, execute_missing_health_multiplier=Decimal("1.0")
        )
        self.assertEqual(first.damage_dealt, 20)  # full health, no bonus
        opponent.refresh_from_db()
        self.assertEqual(opponent.health, 80)

        # Second hit: opponent is now at 80/100 health (20% missing).
        # factor = 1 + 1.0*0.2 = 1.2 -> 20 * 1.2 = 24
        second = apply_damage_to_opponent(
            opponent, 20, execute_missing_health_multiplier=Decimal("1.0")
        )
        self.assertEqual(second.damage_dealt, 24)


class ParticipantExecuteTests(TestCase):
    """Symmetric execute factor math at the participant damage seam.

    No live caller passes a nonzero multiplier yet (combat technique damage only
    ever resolves against CombatOpponent targets in this codebase) — tested
    directly so the capability is proven and ready for future PC-vs-PC wiring.
    """

    def _participant_with_vitals(self, *, health, max_health):
        participant = CombatParticipantFactory()
        CharacterVitalsFactory(
            character_sheet=participant.character_sheet,
            health=health,
            max_health=max_health,
            base_max_health=max_health,
        )
        return participant

    def test_zero_multiplier_is_a_no_op(self):
        participant = self._participant_with_vitals(health=50, max_health=100)

        result = apply_damage_to_participant(
            participant, 100, execute_missing_health_multiplier=Decimal(0)
        )

        self.assertEqual(result.damage_dealt, 100)

    def test_half_health_multiplier_scales_damage(self):
        participant = self._participant_with_vitals(health=50, max_health=100)

        result = apply_damage_to_participant(
            participant, 100, execute_missing_health_multiplier=Decimal("1.0")
        )

        self.assertEqual(result.damage_dealt, 150)

    def test_second_hit_prices_off_health_left_by_the_first_hit(self):
        participant = self._participant_with_vitals(health=100, max_health=100)

        first = apply_damage_to_participant(
            participant, 20, execute_missing_health_multiplier=Decimal("1.0")
        )
        self.assertEqual(first.damage_dealt, 20)

        second = apply_damage_to_participant(
            participant, 20, execute_missing_health_multiplier=Decimal("1.0")
        )
        # Health is now 80/100 (20% missing): factor = 1 + 1.0*0.2 = 1.2 -> 24
        self.assertEqual(second.damage_dealt, 24)


class EnchantedStrikeExecuteTests(FightSetup, TestCase):
    """Execute on a Strike with a weapon technique cast into it (#5026).

    A fighter strikes a wounded opponent with a sword, enchanted by a weapon technique of one
    damage profile, through the ``combat_strike`` action and the round's resolution, every roll
    a Success. The same Strike is made with and without an execute multiplier on the profile,
    at the same health, and the health the opponent lost is compared: no damage number comes
    from the code under test.
    """

    fight_once_for_class = True
    fight_options = {
        "pc_health": FULL_HEALTH,
        "pc_anima": 50,
        "opponent_fields": {"health": WOUNDED_HEALTH, "max_health": FULL_HEALTH},
    }

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        ensure_maneuver_effects()
        config = get_vitals_consequence_config()
        config.physical_damage_type = DamageTypeFactory(name="Physical")
        config.save(update_fields=["physical_damage_type"])
        cls.fire = DamageTypeFactory(name="Fire")
        strength = StatTraitFactory(name="strength")
        CheckTypeTraitFactory(
            check_type=CheckTypeFactory(name=MELEE_STRIKE_CHECK_TYPE_NAME), trait=strength
        )
        CharacterClassLevelFactory(character=cls.sheet, level=3)
        CharacterTraitValueFactory(character=cls.sheet, trait=strength, value=30)
        cls.sword = ItemInstanceFactory(
            template=ItemTemplateFactory(
                name="Execute Test Sword",
                weapon=True,
                gear_archetype=GearArchetype.MELEE_ONE_HAND,
                item_level=2,
                max_durability=30,
            ),
            durability=30,
        )
        EquippedItemFactory(
            character=cls.sheet,
            item_instance=cls.sword,
            body_region=BodyRegion.RIGHT_HAND,
            equipment_layer=EquipmentLayer.BASE,
        )
        magic = CheckTypeFactory(name="Execute Test Cast")
        CheckTypeTraitFactory(check_type=magic, trait=strength)
        cls.technique = TechniqueFactory(
            name="Execute Test Edge",
            skill=MagicSkillFactory(name="Execute Test Magic"),
            gift=GiftFactory(name="Execute Test Gift"),
            anima_cost=4,
            intensity=1,
            control=1,
            effect_type=BinaryEffectTypeFactory(),
            damage_profile=False,
            action_template=ActionTemplateFactory(check_type=magic),
        )
        CharacterTraitValueFactory(character=cls.sheet, trait=cls.technique.skill, value=30)
        # An untyped weapon profile: its damage joins the weapon's.
        cls.profile = TechniqueDamageProfileFactory(
            technique=cls.technique,
            damage_type=None,
            minimum_success_level=1,
            uses_equipped_weapon=True,
            damage_size=None,
        )
        CharacterTechniqueFactory(character=cls.sheet, technique=cls.technique)

    def strike(self, **profile_fields: object) -> int:
        """The health the wounded opponent loses to the enchanted Strike, with
        ``profile_fields`` set on the weapon technique's damage profile."""
        for name, value in profile_fields.items():
            setattr(self.profile, name, value)
        self.profile.save()
        opponent = CombatOpponent.objects.get(pk=self.opponent.pk)
        opponent.health = WOUNDED_HEALTH
        opponent.save()
        encounter = CombatEncounter.objects.get(pk=self.encounter.pk)
        if encounter.status != RoundStatus.DECLARING:
            begin_declaration_phase(encounter)
        result = dispatch_player_action(
            self.sheet.character,
            ActionRef(backend=ActionBackend.REGISTRY, registry_key="combat_strike"),
            {
                "opponent_id": opponent.pk,
                "weapon_id": self.sword.pk,
                "technique_id": self.technique.pk,
            },
        )
        self.assertTrue(result.detail.success, result.detail.message)
        with force_every_check_outcome(ensure_canonical_check_outcome("Success")):
            resolve_round(encounter)
        return WOUNDED_HEALTH - CombatOpponent.objects.get(pk=opponent.pk).health

    @tag("regression")
    def test_untyped_weapon_profile_execute_scales_the_strike(self) -> None:
        """Regression for #ISSUE_TBD. A weapon technique whose untyped weapon profile carries
        an execute multiplier scales the Strike it is cast into, since that profile's damage
        joins the weapon's: at a multiplier of 4 an opponent a quarter of its health down loses
        twice what the same Strike takes from it without the multiplier."""
        plain = self.strike()
        executing = self.strike(execute_missing_health_multiplier=DOUBLING_MULTIPLIER)

        self.assertGreater(plain, 0)
        self.assertEqual(executing, 2 * plain, f"the Strike without the multiplier took {plain}")

    @tag("regression")
    def test_typed_weapon_profile_execute_scales_the_strike_weapon_part(self) -> None:
        """Regression for #ISSUE_TBD. A typed weapon profile's execute multiplier scales the
        weapon's part of the Strike as well as the fire part the profile adds, as a cast's
        weapon part takes its profile's: at a multiplier of 4 against an opponent a quarter of
        its health down every part of the hit is at least doubled (the fire part lands second,
        on an opponent the weapon's part has wounded further), so the whole hit is."""
        typed = {"damage_type": self.fire, "damage_size": ModifierSize.LARGE}
        plain = self.strike(**typed)
        executing = self.strike(execute_missing_health_multiplier=DOUBLING_MULTIPLIER, **typed)

        self.assertGreater(plain, 0)
        self.assertGreaterEqual(
            executing, 2 * plain, f"the Strike without the multiplier took {plain}"
        )
