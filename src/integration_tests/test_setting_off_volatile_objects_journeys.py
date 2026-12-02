"""Journeys for setting off a volatile object in a fight (#4154).

Ysmay stands on the Landing of a townhouse in a fight. A pool of spilled lamp oil lies at
her spot, a hunter (an enemy) and the hunter's own hired hand (an ally-allegiance opponent)
stand in it, and so does Wren, another player character. Ysmay's Strength grants her the
force capability, and an Application pairs force with the oil's volatile property, so the
oil offers her "Set off the oil" as her action for the round.

Expected values are written from the spec, never read back from the code: the oil's pool
authors one Success-tier consequence that deals 15 fire damage, so the hunter (100 health)
drops to 85; only enemy-allegiance opponents are ever caught, so Wren and the hired hand take
nothing; the room is told "<persona> sets off Spilled lamp oil: 1 caught."; the oil is spent
once it goes off; a failed check sets nothing off.
"""

from __future__ import annotations

from decimal import Decimal

from django.test import override_settings, tag
from evennia import create_object

from actions.constants import ActionBackend, ActionTargetType
from actions.errors import ActionDispatchError
from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from actions.player_interface import dispatch_player_action, get_player_actions
from actions.types import ActionRef
from integration_tests.harness import JourneyCase
from integration_tests.test_vow_added_effects_in_combat_journeys import every_check_at
from world.areas.positioning.services import (
    connect_positions,
    create_position,
    place_in_position,
)
from world.checks.constants import EffectType
from world.checks.factories import (
    CheckTypeFactory,
    CheckTypeTraitFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import ActionCategory, CombatAllegiance, ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    SpectacleConfigFactory,
)
from world.combat.models import CombatOpponent, CombatRoundAction, RoundChallengeDeclaration
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.tests.test_mounted_combat import _equip_weapon, _mount
from world.conditions.factories import (
    CapabilityTypeFactory,
    DamageSuccessLevelMultiplierFactory,
    DamageTypeFactory,
)
from world.fatigue.constants import EffortLevel
from world.items.constants import GearArchetype
from world.magic.constants import TechniqueReach
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
)
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    PropertyDetonationFactory,
    PropertyFactory,
    TraitCapabilityDerivationFactory,
)
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.mechanics.models import ChallengeInstance, ObjectProperty, PropertyDetonation
from world.mechanics.services import volatile_object_property
from world.scenes.constants import RoundStatus
from world.traits.factories import (
    CheckSystemSetupFactory,
    SkillTraitFactory,
    StatTraitFactory,
)
from world.traits.models import CharacterTraitValue, CheckOutcome
from world.vitals.models import CharacterVitals

BLAST = 15


class _OilOnTheLanding(JourneyCase):
    """Ysmay, Wren and a hunter on the Landing; spilled lamp oil underfoot."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        self.success = CheckOutcome.objects.get(name="Success")
        self.failure = CheckOutcome.objects.get(name="Failure")
        self.house = self.make_room("The Townhouse")
        self.ysmay = self.make_player("Ysmay", room=self.house)
        self.wren = self.make_player("Wren", room=self.house)
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.DECLARING, round_number=1, room=self.house
        )
        self.ysmay_in_fight = self._join(self.ysmay)
        self.wren_in_fight = self._join(self.wren)

        # Three spots in a row: Landing - Stair - Street.
        self.landing = create_position(self.house, "Landing")
        self.stair = create_position(self.house, "Stair")
        self.street = create_position(self.house, "Street")
        connect_positions(self.landing, self.stair)
        connect_positions(self.stair, self.street)
        place_in_position(self.ysmay, self.landing)
        place_in_position(self.wren, self.landing)

        self.hunter = self._opponent("Hunter", CombatAllegiance.ENEMY, self.landing)
        self.hired_hand = self._opponent("Hired hand", CombatAllegiance.ALLY, self.landing)

        self._author_the_oil()
        self.oil = create_object(
            "typeclasses.objects.Object", key="Spilled lamp oil", location=self.house
        )
        ObjectProperty.objects.create(object=self.oil, property=self.volatile)
        place_in_position(self.oil, self.landing)

        self._grant_force_through_strength(self.ysmay)

    # -- the world ---------------------------------------------------------------

    def _join(self, character):
        CharacterVitals.objects.create(
            character_sheet=character.sheet_data, health=100, max_health=100, base_max_health=100
        )
        return CombatParticipantFactory(
            encounter=self.encounter,
            character_sheet=character.sheet_data,
            status=ParticipantStatus.ACTIVE,
        )

    def _opponent(self, name, allegiance, position):
        opponent = CombatOpponentFactory(
            encounter=self.encounter,
            name=name,
            allegiance=allegiance,
            health=100,
            max_health=100,
        )
        place_in_position(opponent.objectdb, position)
        return opponent

    def _author_the_oil(self) -> None:
        """The oil's volatile property, its Success-tier blast, and who can set it off."""
        fire = DamageTypeFactory(name="Fire")
        blast = ConsequenceFactory(outcome_tier=self.success, label="The landing is ablaze")
        ConsequenceEffectFactory(
            consequence=blast,
            effect_type=EffectType.DEAL_DAMAGE,
            damage_amount=BLAST,
            damage_type=fire,
        )
        pool = ConsequencePoolFactory()
        ConsequencePoolEntryFactory(pool=pool, consequence=blast)
        self.volatile = PropertyFactory(name="Spilled lamp oil property")
        PropertyDetonationFactory(property=self.volatile, consequence_pool=pool)

        self.force = CapabilityTypeFactory(name="force", innate_baseline=0)
        self.set_off_check = CheckTypeFactory()
        CheckTypeTraitFactory(
            check_type=self.set_off_check, trait=StatTraitFactory(name="Wits for the oil"), weight=1
        )
        self.template = ChallengeTemplateFactory(name="Set off the oil", severity_level=0)
        ChallengeTemplatePropertyFactory(challenge_template=self.template, property=self.volatile)
        self.application = ApplicationFactory(
            name="Set off oil",
            capability=self.force,
            target_property=self.volatile,
            default_template=self.template,
        )
        self.approach = ChallengeApproachFactory(
            challenge_template=self.template,
            application=self.application,
            check_type=self.set_off_check,
            display_name="Set off the oil",
        )
        # Strength derives the force capability: no technique, no item.
        self.strength = StatTraitFactory(name="Strength for the oil")
        TraitCapabilityDerivationFactory(
            trait=self.strength,
            capability=self.force,
            base_value=0,
            trait_multiplier=Decimal("1.00"),
        )

    def _grant_force_through_strength(self, character) -> None:
        """Give ``character`` the Strength that derives force."""
        CharacterTraitValue.objects.create(
            character=character.sheet_data, trait=self.strength, value=20
        )

    # -- what a player does and sees ----------------------------------------------

    def set_off_actions(self, character) -> list:
        """The actions the combat screen lists for ``character`` that name the oil."""
        return [
            action
            for action in get_player_actions(character)
            if action.backend in (ActionBackend.WORLD_INTERACTION, ActionBackend.CHALLENGE)
            and action.display_name == "Set off the oil"
        ]

    def set_off(self, character):
        """Pick "Set off the oil" from the listed actions and dispatch it."""
        (action,) = self.set_off_actions(character)
        return dispatch_player_action(character, action.ref, {})

    def resolve_with(self, outcome: CheckOutcome) -> None:
        with force_every_check_outcome(outcome):
            resolve_round(self.encounter)

    def health_of(self, opponent) -> int:
        return CombatOpponent.objects.get(pk=opponent.pk).health

    def persona_of(self, character) -> str:
        return character.sheet_data.primary_persona.name


@override_settings(SEED_SAMPLE_CONTENT=True)
class SettingOffTheOil(_OilOnTheLanding):
    def test_trait_holder_sets_off_oil_catching_only_the_enemy(self) -> None:
        self.watch(self.ysmay, self.wren)

        result = self.set_off(self.ysmay)
        self.assertTrue(result.deferred)
        self.resolve_with(self.success)

        with self.subTest("the enemy at the spot takes the blast"):
            self.assertEqual(self.health_of(self.hunter), 100 - BLAST)
        with self.subTest("the ally-allegiance opponent takes nothing"):
            self.assertEqual(self.health_of(self.hired_hand), 100)
        with self.subTest("the player characters at the spot take nothing"):
            for character in (self.ysmay, self.wren):
                vitals = CharacterVitals.objects.get(character_sheet=character.sheet_data)
                self.assertEqual(vitals.health, 100, character.key)
        with self.subTest("the oil is spent"):
            self.assertIsNone(volatile_object_property(self.oil))
        with self.subTest("the room is told who set it off and how many were caught"):
            line = f"{self.persona_of(self.ysmay)} sets off Spilled lamp oil: 1 caught."
            self.assertShownRow(self.wren, line)
            self.assertShownRow(self.wren, "The landing is ablaze")

    @tag("regression")
    def test_set_off_is_the_rounds_action_not_immediate(self) -> None:
        """Regression for #4154: a bare-object attempt used to resolve at once mid-fight."""
        result = self.set_off(self.ysmay)

        self.assertTrue(result.deferred, "declared for the round, not run now")
        with self.subTest("nothing has happened before the round resolves"):
            self.assertEqual(self.health_of(self.hunter), 100)
            self.assertIsNotNone(volatile_object_property(self.oil))
        with self.subTest("the declaration is recorded for the round"):
            declaration = RoundChallengeDeclaration.objects.get(
                encounter=self.encounter, participant=self.ysmay_in_fight
            )
            self.assertEqual(declaration.challenge_approach, self.approach)
            self.assertEqual(declaration.challenge_instance.target_object, self.oil)
        self.resolve_with(self.success)
        self.assertEqual(self.health_of(self.hunter), 100 - BLAST)

    def test_not_offered_two_steps_away(self) -> None:
        self.assertEqual(len(self.set_off_actions(self.ysmay)), 1, "offered at the spot")
        place_in_position(self.ysmay, self.stair)
        self.assertEqual(len(self.set_off_actions(self.ysmay)), 1, "offered one step away")

        place_in_position(self.ysmay, self.street)
        self.assertEqual(self.set_off_actions(self.ysmay), [])

    def test_a_forged_set_off_from_two_steps_away_is_refused(self) -> None:
        place_in_position(self.ysmay, self.street)
        forged = ActionRef(
            backend=ActionBackend.WORLD_INTERACTION,
            application_id=self.application.pk,
            target_object_id=self.oil.pk,
        )

        with self.assertRaises(ActionDispatchError):
            dispatch_player_action(self.ysmay, forged, {})
        self.assertFalse(RoundChallengeDeclaration.objects.filter(encounter=self.encounter))

    def test_two_setters_one_object(self) -> None:
        self._grant_force_through_strength(self.wren)
        (wrens_listed_action,) = self.set_off_actions(self.wren)
        self.set_off(self.ysmay)
        # Wren still holds the ref she was shown before Ysmay declared: it finds the
        # challenge Ysmay's attempt made and joins it.
        dispatch_player_action(self.wren, wrens_listed_action.ref, {})

        self.resolve_with(self.success)

        self.assertEqual(self.health_of(self.hunter), 100 - BLAST, "one blast, not two")
        self.assertIsNone(volatile_object_property(self.oil))
        self.assertEqual(
            ChallengeInstance.objects.filter(target_object=self.oil).count(),
            1,
            "the second setter reused the first one's challenge",
        )

    def test_failure_leaves_object(self) -> None:
        self.set_off(self.ysmay)

        self.resolve_with(self.failure)

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertIsNotNone(volatile_object_property(self.oil), "a failed attempt spends nothing")

    def test_nobody_at_the_spot(self) -> None:
        place_in_position(self.hunter.objectdb, self.street)
        self.watch(self.wren)
        self.set_off(self.ysmay)

        self.resolve_with(self.success)

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertIsNone(volatile_object_property(self.oil), "the oil still goes up")
        self.assertShownRow(
            self.wren, f"{self.persona_of(self.ysmay)} sets off Spilled lamp oil: 0 caught."
        )


@override_settings(SEED_SAMPLE_CONTENT=True)
class SettingOffTheOilByTyping(_OilOnTheLanding):
    def test_telnet_dispatch_declares_set_off(self) -> None:
        told = self.telnet(self.ysmay, "setoff Spilled lamp oil")

        self.assertIn("You ready your action for this round.", told)
        self.assertEqual(self.health_of(self.hunter), 100, "nothing happens until the round")
        self.resolve_with(self.success)
        self.assertEqual(self.health_of(self.hunter), 100 - BLAST)
        self.assertIsNone(volatile_object_property(self.oil))

    def test_telnet_names_what_it_needs(self) -> None:
        self.assertIn("Usage: setoff <object>", self.telnet(self.ysmay, "setoff"))
        self.assertIn("Could not find 'moon'", self.telnet(self.ysmay, "setoff moon"))
        place_in_position(self.ysmay, self.street)
        self.assertIn(
            "You have no way to set off Spilled lamp oil.",
            self.telnet(self.ysmay, "setoff Spilled lamp oil"),
        )


CAST_DAMAGE = 20
AMPLIFY = 150


class _FireballAtTheOil(_OilOnTheLanding):
    """Ysmay knows Fireball: 20 damage to one enemy, and it grants the force capability the
    oil can be set off with. A second technique she knows grants nothing.

    The oil's authored amplify percent is 150, and every damage multiplier at Success is 1,
    so a Fireball at the hunter deals 20 and a Fireball at the oil deals 20 * 150 / 100 = 30.
    """

    def setUp(self) -> None:
        super().setUp()
        DamageSuccessLevelMultiplierFactory(
            min_success_level=1, multiplier=Decimal("1.00"), label="Full"
        )
        detonation = PropertyDetonation.objects.get(property=self.volatile)
        detonation.amplify_percent = AMPLIFY
        detonation.save(update_fields=["amplify_percent"])
        sheet = self.ysmay.sheet_data
        CharacterAnimaFactory(character=sheet, current=20, maximum=30)
        self.cast_check = CheckTypeFactory()
        CheckTypeTraitFactory(check_type=self.cast_check, trait=StatTraitFactory(), weight=1)
        self.fireball = self._technique("Fireball", grants_force=True)
        self.sparkle = self._technique("Sparkle", grants_force=False)
        self.plain_crate = create_object(
            "typeclasses.objects.Object", key="Plain crate", location=self.house
        )
        place_in_position(self.plain_crate, self.landing)

    def _technique(self, name: str, *, grants_force: bool):
        technique = TechniqueFactory(
            name=name,
            gift=GiftFactory(name=f"{name} gift"),
            target_type=ActionTargetType.SINGLE,
            reach=TechniqueReach.ADJACENT,
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=10),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=self.cast_check),
        )
        TechniqueDamageProfileFactory(
            technique=technique,
            base_damage=CAST_DAMAGE,
            damage_type=None,
            damage_intensity_multiplier=Decimal(0),
            damage_per_extra_sl=0,
            minimum_success_level=1,
            uses_equipped_weapon=False,
        )
        CharacterTechniqueFactory(character=self.ysmay.sheet_data, technique=technique)
        if grants_force:
            TechniqueCapabilityGrantFactory(technique=technique, capability=self.force)
        return technique

    # -- what a player does and sees ----------------------------------------------

    def cast(self, technique, **targets):
        """Ysmay declares ``technique`` for the round, aimed as ``targets`` says."""
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=technique.pk, action_slot="focused"
        )
        return dispatch_player_action(
            self.ysmay, ref, {"effort_level": EffortLevel.MEDIUM, **targets}
        )

    def cast_at_the_oil(self, technique=None):
        return self.cast(technique or self.fireball, volatile_object_target_id=self.oil.pk)

    def resolve_succeeding(self) -> None:
        with every_check_at("Success"):
            resolve_round(self.encounter)

    def fireball_options(self, character=None) -> list:
        """The oil rows the combat screen lists under Fireball."""
        (action,) = [
            a
            for a in get_player_actions(character or self.ysmay)
            if a.backend == ActionBackend.COMBAT and a.ref.technique_id == self.fireball.pk
        ]
        return list(action.volatile_object_options)


@override_settings(SEED_SAMPLE_CONTENT=True)
class CastingAtTheOil(_FireballAtTheOil):
    def test_cast_at_oil_hits_enemy_for_amplified_damage(self) -> None:
        # The twin: the same Fireball at the hunter itself, to read what the cast deals.
        declared = self.cast(self.fireball, focused_opponent_target_id=self.hunter.pk)
        self.assertTrue(declared.deferred, declared)
        self.resolve_succeeding()
        direct = 100 - self.health_of(self.hunter)
        self.assertEqual(direct, CAST_DAMAGE, "the twin: the hunter's soak is 0")
        begin_declaration_phase(self.encounter)
        before = self.health_of(self.hunter)
        self.watch(self.wren)

        declared = self.cast_at_the_oil()
        self.assertTrue(declared.deferred, declared)
        self.assertEqual(self.health_of(self.hunter), before, "nothing happens until the round")
        self.resolve_succeeding()

        with self.subTest("the hunter takes the cast's damage times the amplify percent"):
            self.assertEqual(before - self.health_of(self.hunter), direct * AMPLIFY // 100)
            self.assertEqual(before - self.health_of(self.hunter), 30)
        with self.subTest("the pool's own 15 damage is not added on top"):
            self.assertNotEqual(before - self.health_of(self.hunter), 30 + BLAST)
        with self.subTest("the oil is spent"):
            self.assertIsNone(volatile_object_property(self.oil))
        with self.subTest("the room hears whose cast set it off, and the pool's line"):
            line = f"{self.persona_of(self.ysmay)}'s Fireball sets off Spilled lamp oil: 1 caught."
            self.assertShownRow(self.wren, line)
            self.assertShownRow(self.wren, "The landing is ablaze")

    def test_cast_at_oil_spares_pc_and_ally(self) -> None:
        self.cast_at_the_oil()
        self.resolve_succeeding()

        self.assertEqual(self.health_of(self.hired_hand), 100, "an ally-allegiance opponent")
        for character in (self.ysmay, self.wren):
            vitals = CharacterVitals.objects.get(character_sheet=character.sheet_data)
            self.assertEqual(vitals.health, 100, character.key)
        self.assertEqual(self.health_of(self.hunter), 100 - 30)

    def test_failed_cast_sets_nothing_off(self) -> None:
        self.cast_at_the_oil()

        with every_check_at("Failure"):
            resolve_round(self.encounter)

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertIsNotNone(volatile_object_property(self.oil), "a failed cast spends nothing")

    def test_cast_out_of_reach_refused(self) -> None:
        place_in_position(self.ysmay, self.street)

        with self.assertRaises(ActionDispatchError) as refused:
            self.cast_at_the_oil()

        self.assertEqual(refused.exception.code, ActionDispatchError.TARGET_OUT_OF_REACH)
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))

    def test_cast_at_non_volatile_object_refused(self) -> None:
        with self.assertRaises(ActionDispatchError) as refused:
            self.cast(self.fireball, volatile_object_target_id=self.plain_crate.pk)

        self.assertEqual(refused.exception.code, ActionDispatchError.VOLATILE_TARGET_INVALID)
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))

    def test_cast_at_object_in_another_room_refused(self) -> None:
        elsewhere = self.make_room("The Cellar")
        barrel = create_object("typeclasses.objects.Object", key="Barrel", location=elsewhere)
        ObjectProperty.objects.create(object=barrel, property=self.volatile)

        with self.assertRaises(ActionDispatchError) as refused:
            self.cast(self.fireball, volatile_object_target_id=barrel.pk)

        self.assertEqual(refused.exception.code, ActionDispatchError.VOLATILE_TARGET_INVALID)

    def test_a_technique_with_no_capability_for_it_is_refused(self) -> None:
        with self.assertRaises(ActionDispatchError) as refused:
            self.cast_at_the_oil(self.sparkle)

        self.assertEqual(refused.exception.code, ActionDispatchError.VOLATILE_TARGET_INVALID)
        self.assertIsNotNone(volatile_object_property(self.oil))

    def test_an_object_and_an_opponent_together_are_refused(self) -> None:
        with self.assertRaises(ActionDispatchError) as refused:
            self.cast(
                self.fireball,
                volatile_object_target_id=self.oil.pk,
                focused_opponent_target_id=self.hunter.pk,
            )

        self.assertEqual(refused.exception.code, ActionDispatchError.VOLATILE_TARGET_CONFLICT)

    def test_a_second_cast_at_oil_already_spent_this_round_resolves_with_no_target(self) -> None:
        """Wren also knows Fireball; whichever cast goes second finds the oil already gone."""
        CharacterTechniqueFactory(character=self.wren.sheet_data, technique=self.fireball)
        CharacterAnimaFactory(character=self.wren.sheet_data, current=20, maximum=30)
        self.watch(self.wren)
        self.cast_at_the_oil()
        ref = ActionRef(
            backend=ActionBackend.COMBAT, technique_id=self.fireball.pk, action_slot="focused"
        )
        dispatch_player_action(
            self.wren,
            ref,
            {"effort_level": EffortLevel.MEDIUM, "volatile_object_target_id": self.oil.pk},
        )

        self.resolve_succeeding()

        self.assertEqual(self.health_of(self.hunter), 100 - 30, "one blast, not two")
        self.assertIsNone(volatile_object_property(self.oil))
        sets_off = [r for r in self.mailbox(self.wren).rows if "sets off Spilled lamp oil" in r]
        self.assertEqual(len(sets_off), 1, "the room hears one set-off")

    def test_a_cast_goes_off_before_a_capability_setter_of_the_same_round(self) -> None:
        """Actions resolve before declared challenges, so the setter finds the oil gone."""
        self._grant_force_through_strength(self.wren)
        self.set_off(self.wren)
        self.cast_at_the_oil()

        self.resolve_succeeding()

        self.assertEqual(self.health_of(self.hunter), 100 - 30, "the cast's blast, not 15 more")
        self.assertIsNone(volatile_object_property(self.oil))

    def test_a_later_cast_aimed_at_an_unrelated_target_forgets_the_oil(self) -> None:
        self.cast_at_the_oil()
        self.cast(self.fireball, focused_opponent_target_id=self.hunter.pk)

        action = CombatRoundAction.objects.get(participant=self.ysmay_in_fight)
        self.assertIsNone(action.volatile_object_target_id)
        self.assertEqual(action.focused_opponent_target_id, self.hunter.pk)


@override_settings(SEED_SAMPLE_CONTENT=True)
class TheOilAsACastTarget(_FireballAtTheOil):
    def test_reachable_oil_is_listed_under_the_technique_that_can_set_it_off(self) -> None:
        (option,) = self.fireball_options()

        self.assertEqual(option.object_id, self.oil.pk)
        self.assertEqual(option.object_name, "Spilled lamp oil")
        self.assertEqual(option.position_id, self.landing.pk)
        self.assertEqual(option.position_name, "Landing")

    def test_oil_one_step_away_is_listed_and_two_steps_away_is_not(self) -> None:
        place_in_position(self.ysmay, self.stair)
        self.assertEqual(len(self.fireball_options()), 1)

        place_in_position(self.ysmay, self.street)
        self.assertEqual(self.fireball_options(), [])

    def test_a_technique_without_the_capability_lists_no_oil(self) -> None:
        (sparkle,) = [
            a
            for a in get_player_actions(self.ysmay)
            if a.backend == ActionBackend.COMBAT and a.ref.technique_id == self.sparkle.pk
        ]
        self.assertEqual(sparkle.volatile_object_options, ())

    def test_a_spent_oil_is_no_longer_listed(self) -> None:
        self.cast_at_the_oil()
        self.resolve_succeeding()
        begin_declaration_phase(self.encounter)

        self.assertEqual(self.fireball_options(), [])


@override_settings(SEED_SAMPLE_CONTENT=True)
class CastingAtTheOilByTyping(_FireballAtTheOil):
    def test_telnet_cast_at_object(self) -> None:
        told = self.telnet(self.ysmay, "cast Fireball at Spilled lamp oil")

        self.assertIn("You ready your action for this round.", told)
        action = CombatRoundAction.objects.get(participant=self.ysmay_in_fight)
        self.assertEqual(action.volatile_object_target_id, self.oil.pk)
        self.assertEqual(self.health_of(self.hunter), 100, "nothing happens until the round")
        self.resolve_succeeding()
        self.assertEqual(self.health_of(self.hunter), 100 - 30)
        self.assertIsNone(volatile_object_property(self.oil))

    def test_an_opponent_of_that_name_is_still_the_target(self) -> None:
        self.hunter.name = "Spilled lamp oil"
        self.hunter.save(update_fields=["name"])

        self.telnet(self.ysmay, "cast Fireball at Spilled lamp oil")

        action = CombatRoundAction.objects.get(participant=self.ysmay_in_fight)
        self.assertEqual(action.focused_opponent_target_id, self.hunter.pk)
        self.assertIsNone(action.volatile_object_target_id)

    def test_a_name_that_is_nothing_is_refused_as_before(self) -> None:
        told = self.telnet(self.ysmay, "cast Fireball at Plain crate")

        self.assertIn("No active opponent named 'Plain crate'", told)
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))


@override_settings(SEED_SAMPLE_CONTENT=True)
class TheBlastCountsForSpectacle(_FireballAtTheOil):
    def test_cast_blast_counts_for_spectacle(self) -> None:
        # The hunter is the only enemy with health; 30 of 100 is over a 25 percent threshold.
        SpectacleConfigFactory(devastating_action_force_percent=25)
        self.watch(self.wren)

        self.cast_at_the_oil()
        # The credit line posts once the round's transaction commits.
        with self.captureOnCommitCallbacks(execute=True):
            self.resolve_succeeding()

        self.assertShownRow(
            self.wren, f"The Hunter falters before {self.persona_of(self.ysmay)}'s Fireball."
        )

    def test_a_blast_under_the_threshold_posts_no_credit_line(self) -> None:
        SpectacleConfigFactory(devastating_action_force_percent=60)
        self.watch(self.wren)

        self.cast_at_the_oil()
        # The credit line posts once the round's transaction commits.
        with self.captureOnCommitCallbacks(execute=True):
            self.resolve_succeeding()

        credit = f"before {self.persona_of(self.ysmay)}'s Fireball"
        self.assertFalse([r for r in self.mailbox(self.wren).rows if credit in r])


@override_settings(SEED_SAMPLE_CONTENT=True)
class ADeclarationAfterTheCastForgetsTheOil(_FireballAtTheOil):
    """Ysmay casts Fireball at the oil, then thinks better of it and declares something else.

    The new declaration replaces the whole action, so the oil is not set off: the hunter is
    hit by what she declared last, the oil stands, and the room hears no set-off.
    """

    def setUp(self) -> None:
        super().setUp()
        # Ysmay stands on the Stair, one step from both the oil and the hunter on the Landing.
        place_in_position(self.ysmay, self.stair)
        self.watch(self.wren)
        self.cast_at_the_oil()

    def assertOilStands(self) -> None:  # noqa: N802 - unittest style
        self.assertIsNotNone(volatile_object_property(self.oil), "the oil stands")
        self.assertFalse(
            [r for r in self.mailbox(self.wren).rows if "sets off Spilled lamp oil" in r],
            "the room hears no set-off",
        )
        action = CombatRoundAction.objects.get(participant=self.ysmay_in_fight)
        self.assertIsNone(action.volatile_object_target_id)

    def test_a_charge_declared_after_the_cast_hits_the_hunter_not_the_oil(self) -> None:
        ensure_maneuver_effects()
        _mount(self.ysmay)

        declared = self.web(
            self.ysmay, "combat_charge", opponent_id=self.hunter.pk, technique_id=self.sparkle.pk
        )
        self.assertTrue(declared.detail.success, declared.detail.message)
        self.resolve_succeeding()

        # Sparkle's own 20 and the charge's catalog 5; no 150 percent blast on top.
        self.assertEqual(self.health_of(self.hunter), 100 - (CAST_DAMAGE + 5))
        self.assertOilStands()

    def test_a_strike_declared_after_the_cast_hits_the_hunter_not_the_oil(self) -> None:
        # Composed like production's melee attack check: strength plus the Melee Combat skill.
        melee = CheckTypeFactory(name="Melee Attack")
        CheckTypeTraitFactory(check_type=melee, trait=StatTraitFactory(name="strength"), weight=1)
        CheckTypeTraitFactory(
            check_type=melee, trait=SkillTraitFactory(name="Melee Combat"), weight=1
        )
        ensure_maneuver_effects()
        sword = _equip_weapon(self.ysmay, archetype=GearArchetype.MELEE_ONE_HAND, damage=8)

        declared = self.web(
            self.ysmay, "combat_strike", opponent_id=self.hunter.pk, weapon_id=sword.pk
        )
        self.assertTrue(declared.detail.success, declared.detail.message)
        self.resolve_succeeding()

        self.assertLess(self.health_of(self.hunter), 100, "the strike landed")
        self.assertGreater(self.health_of(self.hunter), 100 - 30, "and it was not the blast")
        self.assertOilStands()

    def test_a_cast_at_the_hunter_declared_after_forgets_the_oil(self) -> None:
        self.cast(self.fireball, focused_opponent_target_id=self.hunter.pk)

        self.resolve_succeeding()

        self.assertEqual(self.health_of(self.hunter), 100 - CAST_DAMAGE, "no amplify")
        self.assertOilStands()


@override_settings(SEED_SAMPLE_CONTENT=True)
class TheOilMovesOutOfReachBeforeTheCastGoesOff(_FireballAtTheOil):
    def test_cast_fizzles_when_the_caster_can_no_longer_reach_the_oil(self) -> None:
        place_in_position(self.ysmay, self.stair)
        self.watch(self.wren)
        self.cast_at_the_oil()
        # Before the round resolves she is pushed back to the Street, two steps from the oil.
        place_in_position(self.ysmay, self.street)

        self.resolve_succeeding()

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertIsNotNone(volatile_object_property(self.oil), "nothing was set off")
        self.assertShownRow(self.wren, "finds no one in reach")


@override_settings(SEED_SAMPLE_CONTENT=True)
class AnAmbiguousNameIsStillReported(_FireballAtTheOil):
    def test_two_opponents_of_that_name_are_reported_even_beside_a_volatile_object(self) -> None:
        self.hunter.name = "Hunter"
        self.hunter.save(update_fields=["name"])
        CombatOpponentFactory(
            encounter=self.encounter, name="Hunter", allegiance=CombatAllegiance.ENEMY
        )
        self.oil.key = "Hunter"

        told = self.telnet(self.ysmay, "cast Fireball at Hunter")

        self.assertIn("More than one opponent named 'Hunter'", told)
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))


@override_settings(SEED_SAMPLE_CONTENT=True)
class TheCombatScreenListsTheOil(_FireballAtTheOil):
    """What the encounter payload tells the "Set off" rows (the combat screen reads it)."""

    def encounter_payload(self) -> dict:
        response = self.api(self.account_of(self.ysmay)).get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, 200)
        return response.data

    def oil_entry(self) -> dict:
        (entry,) = [
            o for o in self.encounter_payload()["volatile_objects"] if o["id"] == self.oil.pk
        ]
        return entry

    def test_the_oil_names_the_enemies_it_would_catch_and_its_description(self) -> None:
        self.volatile.description = "Slick lamp oil, pooled across the boards."
        self.volatile.save(update_fields=["description"])

        entry = self.oil_entry()

        with self.subTest("only the active enemy at the spot is named"):
            self.assertEqual(entry["caught_names"], ["Hunter"])
        with self.subTest("the property's short description rides along"):
            self.assertEqual(entry["description"], "Slick lamp oil, pooled across the boards.")
        with self.subTest("it still says where it is"):
            self.assertEqual(entry["position_name"], "Landing")

    def test_nobody_is_named_when_no_enemy_stands_at_the_spot(self) -> None:
        place_in_position(self.hunter.objectdb, self.street)

        self.assertEqual(self.oil_entry()["caught_names"], [])

    def test_a_declared_cast_at_the_oil_shows_the_oil_on_the_round_action(self) -> None:
        self.cast_at_the_oil()

        (declared,) = [
            a
            for a in self.encounter_payload()["current_round_actions"]
            if a["participant"] == self.ysmay_in_fight.pk
        ]

        self.assertEqual(declared["volatile_object_target"], self.oil.pk)


@override_settings(SEED_SAMPLE_CONTENT=True)
class TheListedSetOffNamesItsObject(_OilOnTheLanding):
    """The combat screen matches a listed action to the oil by the object id it carries."""

    def listed_over_the_api(self, character) -> list[dict]:
        response = self.api(self.account_of(character)).get(
            f"/api/actions/characters/{character.pk}/available/?page_size=100"
        )
        self.assertEqual(response.status_code, 200)
        return [a for a in response.data["results"] if a["display_name"] == "Set off the oil"]

    def test_the_first_setter_is_offered_an_action_naming_the_oil(self) -> None:
        (listed,) = self.listed_over_the_api(self.ysmay)

        self.assertEqual(listed["backend"], ActionBackend.WORLD_INTERACTION)
        self.assertEqual(listed["target_object_id"], self.oil.pk)

    def test_a_later_setter_is_offered_the_minted_challenge_naming_the_oil(self) -> None:
        self._grant_force_through_strength(self.wren)
        self.set_off(self.ysmay)

        (listed,) = self.listed_over_the_api(self.wren)

        self.assertEqual(listed["backend"], ActionBackend.CHALLENGE)
        self.assertEqual(listed["target_object_id"], self.oil.pk)


@override_settings(SEED_SAMPLE_CONTENT=True)
class TheDeclaredSetOffIsInThePayload(_OilOnTheLanding):
    """The combat screen reads the viewer's own declared set-off from the encounter payload."""

    def declared_set_off_seen_by(self, character) -> dict | None:
        response = self.api(self.account_of(character)).get(f"/api/combat/{self.encounter.pk}/")
        self.assertEqual(response.status_code, 200)
        return response.data["declared_set_off"]

    def test_nothing_is_declared_until_the_setter_declares(self) -> None:
        self.assertIsNone(self.declared_set_off_seen_by(self.ysmay))

    def test_the_setter_sees_the_oil_and_a_bystander_sees_nothing(self) -> None:
        self.set_off(self.ysmay)

        with self.subTest("the setter's own declaration names the object"):
            self.assertEqual(
                self.declared_set_off_seen_by(self.ysmay),
                {"object_id": self.oil.pk, "object_name": "Spilled lamp oil"},
            )
        with self.subTest("another participant's declaration is not theirs to see"):
            self.assertIsNone(self.declared_set_off_seen_by(self.wren))
