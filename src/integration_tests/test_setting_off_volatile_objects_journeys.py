"""Journeys for setting off a volatile object in a fight (#4154).

Ysmay stands on the Landing of a townhouse in a fight. A pool of spilled lamp oil lies at
her spot, a hunter (an enemy) and the hunter's own hired hand (an ally-allegiance opponent)
stand in it, and so does Wren, another player character. Ysmay's Strength grants her the
force capability, and an Application pairs force with the oil's volatile property, so the
oil offers her "Set off the oil" as her action for the round.

Expected values are written from the spec, never read back from the code: the oil's pool
authors one Success-tier consequence that deals 15 fire damage, of which the hunter's toughness
lets 10 through (100 health drops to 90); only enemy-allegiance opponents are ever caught, so
Wren and the hired hand take nothing; the room is told "<persona> sets off Spilled lamp oil: 1
enemy caught."; the oil is spent once it goes off; a failed check sets nothing off.
"""

from __future__ import annotations

from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import Client, override_settings, tag
from django.urls import reverse
from evennia import create_object

from actions.constants import CANNOT_SEE_THEM_MESSAGE, ActionBackend, ActionTargetType
from actions.errors import ActionDispatchError
from actions.factories import (
    ActionTemplateFactory,
    ConsequencePoolEntryFactory,
    ConsequencePoolFactory,
)
from actions.player_interface import dispatch_player_action, get_player_actions
from actions.types import ActionRef
from evennia_extensions.models import PlayerData
from integration_tests.harness import JourneyCase
from integration_tests.test_volatile_object_kind_builder_journeys import _form_data
from world.areas.positioning.services import (
    connect_positions,
    create_position,
    edge_between,
    place_in_position,
)
from world.character_sheets.factories import CharacterSheetFactory
from world.checks.constants import EffectTarget, EffectType
from world.checks.factories import (
    CheckTypeFactory,
    CheckTypeTraitFactory,
    ConsequenceEffectFactory,
    ConsequenceFactory,
)
from world.checks.test_helpers import force_every_check_outcome
from world.classes.factories import CharacterClassFactory, CharacterClassLevelFactory
from world.combat.constants import (
    ActionCategory,
    CombatAllegiance,
    PaceMode,
    ParticipantStatus,
)
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
    SpectacleConfigFactory,
)
from world.combat.models import CombatOpponent, CombatRoundAction, RoundChallengeDeclaration
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.combat.tests.test_mounted_combat import _equip_weapon, _mount
from world.conditions.berserk_content import ensure_berserk_content
from world.conditions.factories import (
    CapabilityTypeFactory,
    ConditionTemplateFactory,
    DamageTypeFactory,
)
from world.conditions.services import apply_condition, has_condition
from world.contributors.factories import ContentContributorFactory
from world.fatigue.constants import EffortLevel
from world.items.constants import GearArchetype
from world.items.models import ItemInstance
from world.magic.constants import TechniqueReach
from world.magic.factories import (
    CharacterAnimaFactory,
    CharacterTechniqueFactory,
    EffectTypeFactory,
    GiftFactory,
    TechniqueCapabilityGrantFactory,
    TechniqueDamageProfileFactory,
    TechniqueFactory,
    TechniqueStyleFactory,
)
from world.magic.services.fury import get_berserk_template
from world.mechanics.constants import PropertyHolder
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeInstanceFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    PrerequisiteFactory,
    PropertyCategoryFactory,
    PropertyDetonationFactory,
    PropertyFactory,
    TraitCapabilityDerivationFactory,
)
from world.mechanics.maneuver_effects import ensure_maneuver_effects
from world.mechanics.models import (
    ChallengeInstance,
    ObjectProperty,
    Property,
    PropertyDetonation,
)
from world.mechanics.services import volatile_object_property
from world.roster.factories import RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import RoundStatus
from world.scenes.models import Interaction, Persona
from world.societies.factories import LegendSourceTypeFactory
from world.societies.models import LegendEntry
from world.traits.factories import (
    CheckSystemSetupFactory,
    SkillTraitFactory,
    StatTraitFactory,
    ensure_level_ladder,
)
from world.traits.models import CharacterTraitValue, CheckOutcome
from world.vitals.models import CharacterVitals
from world.vitals.seeds import ensure_foundational_capabilities
from world.vitals.services import get_vitals_consequence_config

BLAST = 15
# The blast is a flat amount that meets the hunter's toughness like any hit: 15 reads as level
# 1.42 (between the middles of levels 1 and 2, 12.5 and 18.5), the hunter's toughness is level 1,
# and a gap of 0.42 takes 33.75 percent off (40 percent at a gap of 0 down to 25 at a gap of 1):
# 15 x 0.6625 is 9.94, which is 10 of health.
BLAST_THROUGH_TOUGHNESS = 10
#: The ordinary line a cast that fails its check posts (shared with every cast).
FAILED_CAST_LINE = "{name} uses Fireball."


@override_settings(SEED_SAMPLE_CONTENT=True)
class _OilOnTheLanding(JourneyCase):
    """Ysmay, Wren and a hunter on the Landing; spilled lamp oil underfoot."""

    def setUp(self) -> None:
        super().setUp()
        CheckSystemSetupFactory.create()
        ensure_foundational_capabilities()  # the move panel asks how far each fighter can move
        ensure_level_ladder()  # a capability is read as a level on the check ladder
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

        self.force = CapabilityTypeFactory(name="force", innate_level_tenths=0)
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

    def arm_with_a_sword(self) -> ItemInstance:
        """Ysmay holds a sword, and the strike's check is composed like production's melee
        attack check: strength plus the Melee Combat skill."""
        melee = CheckTypeFactory(name="Melee Attack")
        CheckTypeTraitFactory(check_type=melee, trait=StatTraitFactory(name="strength"), weight=1)
        CheckTypeTraitFactory(
            check_type=melee, trait=SkillTraitFactory(name="Melee Combat"), weight=1
        )
        ensure_maneuver_effects()
        return _equip_weapon(self.ysmay, archetype=GearArchetype.MELEE_ONE_HAND, damage=8)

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


class SettingOffTheOil(_OilOnTheLanding):
    def test_trait_holder_sets_off_oil_catching_only_the_enemy(self) -> None:
        self.watch(self.ysmay, self.wren)

        result = self.set_off(self.ysmay)
        self.assertTrue(result.deferred)
        self.resolve_with(self.success)

        with self.subTest("the enemy at the spot takes the blast"):
            self.assertEqual(self.health_of(self.hunter), 100 - BLAST_THROUGH_TOUGHNESS)
        with self.subTest("the ally-allegiance opponent takes nothing"):
            self.assertEqual(self.health_of(self.hired_hand), 100)
        with self.subTest("the player characters at the spot take nothing"):
            for character in (self.ysmay, self.wren):
                vitals = CharacterVitals.objects.get(character_sheet=character.sheet_data)
                self.assertEqual(vitals.health, 100, character.key)
        with self.subTest("the oil is spent"):
            self.assertIsNone(volatile_object_property(self.oil))
        with self.subTest("the room is told who set it off and how many were caught"):
            line = f"{self.persona_of(self.ysmay)} sets off Spilled lamp oil: 1 enemy caught."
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
        self.assertEqual(self.health_of(self.hunter), 100 - BLAST_THROUGH_TOUGHNESS)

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

        with self.assertRaises(ActionDispatchError) as refused:
            dispatch_player_action(self.ysmay, forged, {})
        self.assertEqual(refused.exception.user_message, "That action is no longer available.")
        self.assertFalse(RoundChallengeDeclaration.objects.filter(encounter=self.encounter))

    def test_two_setters_one_object(self) -> None:
        self._grant_force_through_strength(self.wren)
        (wrens_listed_action,) = self.set_off_actions(self.wren)
        self.set_off(self.ysmay)
        # Wren still holds the ref she was shown before Ysmay declared: it finds the
        # challenge Ysmay's attempt made and joins it.
        dispatch_player_action(self.wren, wrens_listed_action.ref, {})
        self.watch(self.ysmay, self.wren)

        with self.captureOnCommitCallbacks(execute=True):
            self.resolve_with(self.success)

        with self.subTest("whoever goes second is told, and only they are"):
            told = [
                c
                for c in (self.ysmay, self.wren)
                if "Spilled lamp oil has already gone up." in self.said(c)
            ]
            self.assertEqual(len(told), 1, told)

        self.assertEqual(
            self.health_of(self.hunter), 100 - BLAST_THROUGH_TOUGHNESS, "one blast, not two"
        )
        self.assertIsNone(volatile_object_property(self.oil))
        self.assertEqual(
            ChallengeInstance.objects.filter(target_object=self.oil).count(),
            1,
            "the second setter reused the first one's challenge",
        )

    def test_failure_leaves_object(self) -> None:
        self.watch(self.ysmay)
        self.set_off(self.ysmay)

        self.resolve_with(self.failure)

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertIsNotNone(volatile_object_property(self.oil), "a failed attempt spends nothing")
        self.assertShownRow(
            self.ysmay,
            f"{self.persona_of(self.ysmay)} attempts Set off the oil (Set off the oil) "
            "and fails (Failure).",
        )
        self.assertNotShownRow(self.ysmay, "sets off")

    @tag("regression")
    def test_a_greyed_out_set_off_is_refused_when_dispatched(self) -> None:
        """Regression for #4154: dispatch never read ``prerequisite_met``, so an action the
        screen showed greyed out could still be declared by sending its ref."""
        self.force.prerequisite = PrerequisiteFactory(
            property=PropertyFactory(name="Steady footing"), property_holder=PropertyHolder.SELF
        )
        self.force.save(update_fields=["prerequisite"])
        (listed,) = self.set_off_actions(self.ysmay)
        self.assertFalse(listed.prerequisite_met, "the screen shows it greyed out")

        with self.assertRaises(ActionDispatchError) as refused:
            dispatch_player_action(self.ysmay, listed.ref, {})

        self.assertEqual(refused.exception.user_message, "That action is no longer available.")
        self.assertFalse(RoundChallengeDeclaration.objects.filter(encounter=self.encounter))

    def test_nobody_at_the_spot(self) -> None:
        place_in_position(self.hunter.objectdb, self.street)
        self.watch(self.wren)
        self.set_off(self.ysmay)

        self.resolve_with(self.success)

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertIsNone(volatile_object_property(self.oil), "the oil still goes up")
        self.assertShownRow(
            self.wren, f"{self.persona_of(self.ysmay)} sets off Spilled lamp oil: 0 enemies caught."
        )


class SettingOffTheOilByTyping(_OilOnTheLanding):
    def test_telnet_dispatch_declares_set_off(self) -> None:
        told = self.telnet(self.ysmay, "apply force to Spilled lamp oil")

        self.assertIn("You ready your action for this round.", told)
        self.assertEqual(self.health_of(self.hunter), 100, "nothing happens until the round")
        self.resolve_with(self.success)
        self.assertEqual(self.health_of(self.hunter), 100 - BLAST_THROUGH_TOUGHNESS)
        self.assertIsNone(volatile_object_property(self.oil))

    def test_telnet_names_what_it_needs(self) -> None:
        self.assertIn("Usage: apply <capability> to <object>", self.telnet(self.ysmay, "apply"))
        self.assertIn("'moon' not found.", self.telnet(self.ysmay, "apply force to moon"))
        place_in_position(self.ysmay, self.street)
        self.assertIn(
            "No available action applies force to Spilled lamp oil.",
            self.telnet(self.ysmay, "apply force to Spilled lamp oil"),
        )


CAST_DAMAGE = 20
AMPLIFY = 150


class _FireballAtTheOil(_OilOnTheLanding):
    """Ysmay knows Fireball: 20 damage to one enemy, and it grants the force capability the
    oil can be set off with. A second technique she knows grants nothing.

    The oil's authored amplify percent is 150, so a Fireball at the oil deals one and a half
    times what the same Fireball at the hunter deals (halves round up).
    """

    def setUp(self) -> None:
        super().setUp()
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
            damage_type=None,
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
        self.resolve_with(self.success)

    def plain_fireball_damage(self) -> int:
        """What Ysmay's Fireball deals the hunter with every roll a Success, read off a twin
        cast at the hunter itself. The twin round is resolved and the next one opened, so the
        hunter stands lower by that much when this returns."""
        self.cast(self.fireball, focused_opponent_target_id=self.hunter.pk)
        self.resolve_succeeding()
        dealt = 100 - self.health_of(self.hunter)
        begin_declaration_phase(self.encounter)
        return dealt

    @staticmethod
    def amplified(damage: int) -> int:
        """``damage`` scaled by the oil's amplify percent, halves rounding up."""
        return (damage * AMPLIFY + 50) // 100

    def fireball_options(self, character=None) -> list:
        """The oil rows the combat screen lists under Fireball."""
        (action,) = [
            a
            for a in get_player_actions(character or self.ysmay)
            if a.backend == ActionBackend.COMBAT and a.ref.technique_id == self.fireball.pk
        ]
        return list(action.volatile_object_options)


class CastingAtTheOil(_FireballAtTheOil):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_cast_at_oil_hits_enemy_for_amplified_damage(self) -> None:
        # The twin: the same Fireball at the hunter itself, to read what the cast deals.
        direct = self.plain_fireball_damage()
        self.assertGreater(direct, 0, "the twin lands")
        before = self.health_of(self.hunter)
        self.watch(self.wren)

        declared = self.cast_at_the_oil()
        self.assertTrue(declared.deferred, declared)
        self.assertEqual(self.health_of(self.hunter), before, "nothing happens until the round")
        self.resolve_succeeding()

        with self.subTest("the hunter takes the cast's damage times the amplify percent"):
            blast = before - self.health_of(self.hunter)
            self.assertEqual(blast, self.amplified(direct))
            self.assertGreater(blast, direct)
        with self.subTest("the pool's own blast is not added on top"):
            self.assertNotEqual(blast, self.amplified(direct) + BLAST_THROUGH_TOUGHNESS)
        with self.subTest("the oil is spent"):
            self.assertIsNone(volatile_object_property(self.oil))
        with self.subTest("the room hears whose cast set it off, and the pool's line"):
            line = (
                f"{self.persona_of(self.ysmay)} sets off Spilled lamp oil with Fireball: "
                "1 enemy caught."
            )
            self.assertShownRow(self.wren, line)
            self.assertShownRow(self.wren, "The landing is ablaze")

    def test_cast_at_oil_spares_pc_and_ally(self) -> None:
        direct = self.plain_fireball_damage()
        before = self.health_of(self.hunter)
        self.cast_at_the_oil()
        self.resolve_succeeding()

        self.assertEqual(self.health_of(self.hired_hand), 100, "an ally-allegiance opponent")
        for character in (self.ysmay, self.wren):
            vitals = CharacterVitals.objects.get(character_sheet=character.sheet_data)
            self.assertEqual(vitals.health, 100, character.key)
        self.assertEqual(before - self.health_of(self.hunter), self.amplified(direct))

    def test_failed_cast_sets_nothing_off(self) -> None:
        self.cast_at_the_oil()

        self.watch(self.ysmay)
        self.resolve_with(self.failure)

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertIsNotNone(volatile_object_property(self.oil), "a failed cast spends nothing")
        self.assertShownRow(self.ysmay, FAILED_CAST_LINE.format(name=self.persona_of(self.ysmay)))
        self.assertNotShownRow(self.ysmay, "sets off")

    def test_cast_out_of_reach_refused(self) -> None:
        place_in_position(self.ysmay, self.street)

        with self.assertRaises(ActionDispatchError) as refused:
            self.cast_at_the_oil()

        self.assertEqual(refused.exception.code, ActionDispatchError.TARGET_OUT_OF_REACH)
        self.assertEqual(
            refused.exception.user_message, "Target is out of reach for this technique."
        )
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))

    def test_cast_at_non_volatile_object_refused(self) -> None:
        with self.assertRaises(ActionDispatchError) as refused:
            self.cast(self.fireball, volatile_object_target_id=self.plain_crate.pk)

        self.assertEqual(refused.exception.code, ActionDispatchError.VOLATILE_TARGET_INVALID)
        self.assertEqual(
            refused.exception.user_message, "Fireball cannot be used to set off Plain crate."
        )
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))

    def test_cast_at_object_in_another_room_refused(self) -> None:
        elsewhere = self.make_room("The Cellar")
        barrel = create_object("typeclasses.objects.Object", key="Barrel", location=elsewhere)
        ObjectProperty.objects.create(object=barrel, property=self.volatile)

        with self.assertRaises(ActionDispatchError) as refused:
            self.cast(self.fireball, volatile_object_target_id=barrel.pk)

        self.assertEqual(refused.exception.code, ActionDispatchError.VOLATILE_TARGET_INVALID)
        self.assertEqual(
            refused.exception.user_message, "Fireball cannot be used to set off Barrel."
        )

    def test_a_technique_with_no_capability_for_it_is_refused(self) -> None:
        with self.assertRaises(ActionDispatchError) as refused:
            self.cast_at_the_oil(self.sparkle)

        self.assertEqual(refused.exception.code, ActionDispatchError.VOLATILE_TARGET_INVALID)
        self.assertEqual(
            refused.exception.user_message,
            "Sparkle cannot be used to set off Spilled lamp oil.",
        )
        self.assertIsNotNone(volatile_object_property(self.oil))

    def test_an_object_and_an_opponent_together_are_refused(self) -> None:
        with self.assertRaises(ActionDispatchError) as refused:
            self.cast(
                self.fireball,
                volatile_object_target_id=self.oil.pk,
                focused_opponent_target_id=self.hunter.pk,
            )

        self.assertEqual(refused.exception.code, ActionDispatchError.VOLATILE_TARGET_CONFLICT)
        self.assertEqual(
            refused.exception.user_message,
            "Pick one: an opponent, or an object to set off.",
        )

    def test_a_second_cast_at_oil_already_spent_this_round_resolves_with_no_target(self) -> None:
        """Wren also knows Fireball; whichever cast goes second finds the oil already gone."""
        direct = self.plain_fireball_damage()
        before = self.health_of(self.hunter)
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

        self.watch(self.ysmay)
        with self.captureOnCommitCallbacks(execute=True):
            self.resolve_succeeding()

        self.assertEqual(
            before - self.health_of(self.hunter), self.amplified(direct), "one blast, not two"
        )
        self.assertIsNone(volatile_object_property(self.oil))
        sets_off = self.shown_rows(self.wren, "sets off Spilled lamp oil")
        self.assertEqual(len(sets_off), 1, "the room hears one set-off")
        told = [
            c
            for c in (self.ysmay, self.wren)
            if "Spilled lamp oil has already gone up." in self.said(c)
        ]
        self.assertEqual(len(told), 1, "the second caster is told the oil already went up")

    def test_a_cast_goes_off_before_a_capability_setter_of_the_same_round(self) -> None:
        """Actions resolve before declared challenges, so the setter finds the oil gone."""
        direct = self.plain_fireball_damage()
        before = self.health_of(self.hunter)
        self._grant_force_through_strength(self.wren)
        self.set_off(self.wren)
        self.cast_at_the_oil()

        self.resolve_succeeding()

        self.assertEqual(
            before - self.health_of(self.hunter),
            self.amplified(direct),
            "the cast's blast, not 15 more",
        )
        self.assertIsNone(volatile_object_property(self.oil))

    def test_a_later_cast_aimed_at_an_unrelated_target_forgets_the_oil(self) -> None:
        self.cast_at_the_oil()
        self.cast(self.fireball, focused_opponent_target_id=self.hunter.pk)

        action = CombatRoundAction.objects.get(participant=self.ysmay_in_fight)
        self.assertIsNone(action.volatile_object_target_id)
        self.assertEqual(action.focused_opponent_target_id, self.hunter.pk)

    def test_a_concealed_caster_is_not_named_to_those_who_cannot_see_them(self) -> None:
        # Fireball's gift has a concealing style and no detection check is authored, so
        # Wren cannot name the caster: she reads the blast with no one named in it.
        direct = self.plain_fireball_damage()
        before = self.health_of(self.hunter)
        gift = self.fireball.gift
        gift.style = TechniqueStyleFactory(name="Veiled", cast_concealment=3)
        gift.save(update_fields=["style"])
        self.watch(self.wren)
        self.cast_at_the_oil()

        self.resolve_succeeding()

        self.assertEqual(before - self.health_of(self.hunter), self.amplified(direct))
        self.assertShownRow(self.wren, "Spilled lamp oil goes up: 1 enemy caught.")
        attributed = f"{self.persona_of(self.ysmay)} sets off"
        self.assertNotShownRow(self.wren, attributed)

    def test_amplify_reaches_every_enemy_at_the_spot_for_a_typed_cast(self) -> None:
        # A typed Fireball, a weapon in hand and two enemies at the spot. A technique that uses
        # the equipped weapon is a Strike, never a cast, so it cannot aim at oil.
        physical = DamageTypeFactory(name="Physical")
        config = get_vitals_consequence_config()
        config.physical_damage_type = physical
        config.save(update_fields=["physical_damage_type"])
        profile = self.fireball.damage_profiles.get()
        profile.damage_type = physical
        profile.save(update_fields=["damage_type"])
        # A weapon in hand: a cast that does not use it adds nothing for it, either way.
        _equip_weapon(self.ysmay, archetype=GearArchetype.MELEE_ONE_HAND, damage=8)
        second = self._opponent("Second hunter", CombatAllegiance.ENEMY, self.landing)
        # The twin: the same Fireball at the hunter, to read what the cast deals one enemy.
        plain = self.plain_fireball_damage()
        self.assertGreater(plain, 0, "the twin lands")
        hunter_before = self.health_of(self.hunter)
        second_before = self.health_of(second)

        self.cast_at_the_oil()
        self.resolve_succeeding()

        expected = self.amplified(plain)
        self.assertEqual(hunter_before - self.health_of(self.hunter), expected)
        self.assertEqual(second_before - self.health_of(second), expected)

    def test_a_technique_capability_is_used_by_casting_not_as_an_object_action(self) -> None:
        # Wren knows Fireball, which grants force, and has no Strength: in the fight her
        # way to set the oil off is the cast, so no object action is listed for her.
        CharacterTechniqueFactory(character=self.wren.sheet_data, technique=self.fireball)
        CharacterAnimaFactory(character=self.wren.sheet_data, current=20, maximum=30)

        self.assertEqual(self.set_off_actions(self.wren), [])
        self.assertEqual(len(self.fireball_options(self.wren)), 1, "she can cast at it")

    def test_an_oil_gone_before_the_round_resolves_tells_the_caster(self) -> None:
        self.cast_at_the_oil()
        self.oil.delete()
        self.watch(self.ysmay)

        with self.captureOnCommitCallbacks(execute=True):
            self.resolve_succeeding()

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertTold(self.ysmay, "Spilled lamp oil has already gone up.")

    def test_an_endless_object_id_is_refused_cleanly(self) -> None:
        with self.assertRaises(ActionDispatchError) as refused:
            self.cast(self.fireball, volatile_object_target_id=float("inf"))

        self.assertEqual(
            refused.exception.user_message, "That technique cannot be used to set that off."
        )
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))


class TheOilAsACastTarget(_FireballAtTheOil):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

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


class CastingAtTheOilByTyping(_FireballAtTheOil):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_telnet_cast_at_object(self) -> None:
        told = self.telnet(self.ysmay, "cast Fireball at Spilled lamp oil")

        self.assertIn("You ready your action for this round.", told)
        action = CombatRoundAction.objects.get(participant=self.ysmay_in_fight)
        self.assertEqual(action.volatile_object_target_id, self.oil.pk)
        self.assertEqual(self.health_of(self.hunter), 100, "nothing happens until the round")
        self.resolve_succeeding()
        self.assertLess(self.health_of(self.hunter), 100, "the blast hit the hunter")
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

        self.assertIn("'Plain crate' not found.", told)
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))

    def test_a_self_technique_never_falls_back_to_the_oil(self) -> None:
        glow = TechniqueFactory(
            name="Glow",
            gift=GiftFactory(name="Glow gift"),
            target_type=ActionTargetType.SINGLE,
            reach=TechniqueReach.ADJACENT,
            anima_cost=1,
            effect_type=EffectTypeFactory(base_power=None),
            damage_profile=False,
            action_category=ActionCategory.PHYSICAL,
            action_template=ActionTemplateFactory(check_type=self.cast_check),
        )
        CharacterTechniqueFactory(character=self.ysmay.sheet_data, technique=glow)

        told = self.telnet(self.ysmay, "cast Glow at Spilled lamp oil")

        self.assertIn("'Spilled lamp oil' not found.", told)
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))

    def test_apply_echoes_the_name_the_player_typed(self) -> None:
        place_in_position(self.ysmay, self.street)

        told = self.telnet(self.ysmay, "apply force to spilled lamp oil")

        self.assertIn("No available action applies force to spilled lamp oil.", told)


class TheBlastCountsForSpectacle(_FireballAtTheOil):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def test_cast_blast_counts_for_spectacle(self) -> None:
        # The hunter is the only enemy with health. Any blast of at least 1 of its 100 health
        # is over a 1 percent threshold.
        SpectacleConfigFactory(devastating_action_force_percent=1)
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
        self.assertNotShownRow(self.wren, credit)


class ADeclarationAfterTheCastForgetsTheOil(_FireballAtTheOil):
    """Ysmay casts Fireball at the oil, then thinks better of it and declares something else.

    The new declaration replaces the whole action, so the oil is not set off: the hunter is
    hit by what she declared last, the oil stands, and the room hears no set-off.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        # The twin: a plain Fireball at the hunter, to read what a cast deals it.
        self.plain = self.plain_fireball_damage()
        self.hunter_before = self.health_of(self.hunter)
        # Ysmay stands on the Stair, one step from both the oil and the hunter on the Landing.
        place_in_position(self.ysmay, self.stair)
        self.watch(self.wren)
        self.cast_at_the_oil()

    def assertOilStands(self) -> None:  # noqa: N802 - unittest style
        self.assertIsNotNone(volatile_object_property(self.oil), "the oil stands")
        # The room hears no set-off.
        self.assertNotShownRow(self.wren, "sets off Spilled lamp oil")
        self.assertFalse(
            CombatRoundAction.objects.filter(
                participant=self.ysmay_in_fight, volatile_object_target_id__isnull=False
            ),
            "no declaration still aims at the oil",
        )

    def test_a_charge_declared_after_the_cast_hits_the_hunter_not_the_oil(self) -> None:
        ensure_maneuver_effects()
        _mount(self.ysmay)

        declared = self.web(
            self.ysmay, "combat_charge", opponent_id=self.hunter.pk, technique_id=self.sparkle.pk
        )
        self.assertTrue(declared.detail.success, declared.detail.message)
        self.resolve_succeeding()

        self.assertLess(self.health_of(self.hunter), self.hunter_before, "the charge landed")
        self.assertOilStands()

    def test_a_strike_declared_after_the_cast_hits_the_hunter_not_the_oil(self) -> None:
        sword = self.arm_with_a_sword()

        declared = self.web(
            self.ysmay, "combat_strike", opponent_id=self.hunter.pk, weapon_id=sword.pk
        )
        self.assertTrue(declared.detail.success, declared.detail.message)
        self.resolve_succeeding()

        self.assertLess(self.health_of(self.hunter), self.hunter_before, "the strike landed")
        self.assertOilStands()

    def test_a_cast_at_the_hunter_declared_after_forgets_the_oil(self) -> None:
        self.cast(self.fireball, focused_opponent_target_id=self.hunter.pk)

        self.resolve_succeeding()

        self.assertEqual(self.hunter_before - self.health_of(self.hunter), self.plain, "no amplify")
        self.assertOilStands()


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


class AnAmbiguousNameIsStillReported(_FireballAtTheOil):
    def test_two_opponents_of_that_name_are_reported_even_beside_a_volatile_object(self) -> None:
        self.hunter.name = "Hunter"
        self.hunter.save(update_fields=["name"])
        CombatOpponentFactory(
            encounter=self.encounter, name="Hunter", allegiance=CombatAllegiance.ENEMY
        )
        self.oil.key = "Hunter"

        told = self.telnet(self.ysmay, "cast Fireball at Hunter")

        self.assertIn("More than one match for 'Hunter'", told)
        self.assertFalse(CombatRoundAction.objects.filter(participant=self.ysmay_in_fight))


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
                {"object_id": self.oil.pk, "persona_id": None, "object_name": "Spilled lamp oil"},
            )
        with self.subTest("another participant's declaration is not theirs to see"):
            self.assertIsNone(self.declared_set_off_seen_by(self.wren))

    @tag("regression")
    def test_a_tab_of_the_setters_other_character_is_not_shown_it(self) -> None:
        """Regression for a second tab showing the set-off of the account's other fighter."""
        account = self.account_of(self.ysmay)
        other = CharacterSheetFactory()
        RosterTenureFactory(
            roster_entry=RosterEntryFactory(character_sheet=other),
            player_data=account.player_data,
            end_date=None,
        )
        self.set_off(self.ysmay)

        response = self.api(account).get(
            f"/api/combat/{self.encounter.pk}/", headers={"X-Character-ID": str(other.pk)}
        )

        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["declared_set_off"])


@tag("regression")
class AMaskedFighterSoakedInOil(_FireballAtTheOil):
    """Regression for #5403. A masked fighter who could be set off was listed by number.

    Wren wears a mask and is soaked in the lamp oil, so Wren can be set off too. Ysmay has
    not seen through the mask: everything she is sent names the face, and only the face is
    taken back.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    def setUp(self) -> None:
        super().setUp()
        self.telnet(self.wren, "persona mask Owl Mask")
        self.mask = Persona.objects.get(character_sheet=self.wren.sheet_data, name="Owl Mask")
        ObjectProperty.objects.create(object=self.wren, property=self.volatile)

    def encounter_payload(self) -> dict:
        client = self.api(self.account_of(self.ysmay))
        return client.get(f"/api/combat/{self.encounter.pk}/").data

    def listed_actions(self) -> list[dict]:
        client = self.api(self.account_of(self.ysmay))
        url = f"/api/actions/characters/{self.ysmay.pk}/available/?page_size=100"
        return client.get(url).data["results"]

    def by_hand_at_the_mask(self) -> dict:
        (listed,) = [
            a
            for a in self.listed_actions()
            if a["display_name"] == "Set off the oil" and a["target_object_id"] != self.oil.pk
        ]
        return listed

    def test_the_screen_names_the_face_and_no_number(self) -> None:
        (row,) = [o for o in self.encounter_payload()["volatile_objects"] if o["id"] != self.oil.pk]
        self.assertEqual(
            (row["id"], row["persona_id"], row["name"]), (None, self.mask.pk, "Owl Mask")
        )
        options = [
            (o["object_id"], o["persona_id"], o["object_name"])
            for a in self.listed_actions()
            for o in a["volatile_object_options"]
            if o["object_id"] != self.oil.pk
        ]
        self.assertEqual(options, [(None, self.mask.pk, "Owl Mask")])
        by_hand = self.by_hand_at_the_mask()
        self.assertEqual(
            (by_hand["target_object_id"], by_hand["target_persona_id"]), (None, self.mask.pk)
        )

    def test_a_number_is_answered_like_somebody_who_is_not_there(self) -> None:
        refused = (False, CANNOT_SEE_THEM_MESSAGE)
        cast = self.cast(self.fireball, volatile_object_target_id=self.wren.pk)
        guard = self.web(self.ysmay, "combat_interpose", redirect_object_target_id=self.wren.pk)
        for said in (cast, guard):
            self.assertEqual((said.detail.success, said.detail.message), refused)
        self.assertFalse(CombatRoundAction.objects.exists())

    def test_a_cast_at_the_face_goes_off_and_the_room_reads_the_face(self) -> None:
        self.cast(self.fireball, volatile_object_target_persona_id=self.mask.pk)
        (declared,) = [
            a
            for a in self.encounter_payload()["current_round_actions"]
            if a["participant"] == self.ysmay_in_fight.pk
        ]
        self.assertEqual(
            (
                declared["volatile_object_target"],
                declared["volatile_object_target_persona_id"],
            ),
            (None, self.mask.pk),
        )
        self.watch(self.ysmay)
        self.resolve_succeeding()
        blast = f"{self.persona_of(self.ysmay)} sets off Owl Mask with Fireball: 1 enemy caught."
        self.assertShownRow(self.ysmay, blast)
        told = Interaction.objects.values_list("content", flat=True)
        self.assertEqual([line for line in told if "Wren" in line], [])

    def test_a_set_off_by_hand_is_declared_against_the_face(self) -> None:
        by_hand = self.by_hand_at_the_mask()
        ref = ActionRef(
            backend=ActionBackend.WORLD_INTERACTION,
            application_id=by_hand["ref"]["application_id"],
            target_persona_id=by_hand["ref"]["target_persona_id"],
        )
        self.assertTrue(dispatch_player_action(self.ysmay, ref, {}).deferred)
        self.assertEqual(
            self.encounter_payload()["declared_set_off"],
            {"object_id": None, "persona_id": self.mask.pk, "object_name": "Owl Mask"},
        )
        # Now minted as a challenge, the listed action still says which face it is aimed at.
        again = self.by_hand_at_the_mask()
        self.assertEqual(
            (again["target_object_id"], again["target_persona_id"]), (None, self.mask.pk)
        )


class WhatTheBlastDoes(_OilOnTheLanding):
    """The pool's other effects, through a real set-off: each lands where its target says."""

    def use_pool(self, *consequences) -> None:
        pool = ConsequencePoolFactory()
        for consequence in consequences:
            ConsequencePoolEntryFactory(pool=pool, consequence=consequence)
        detonation = PropertyDetonation.objects.get(property=self.volatile)
        detonation.consequence_pool = pool
        detonation.save(update_fields=["consequence_pool"])

    def blast_with(self, *effects: dict) -> None:
        """Author one Success consequence carrying *effects*, then set the oil off."""
        consequence = ConsequenceFactory(outcome_tier=self.success, label="")
        for order, fields in enumerate(effects):
            ConsequenceEffectFactory(consequence=consequence, execution_order=order, **fields)
        self.use_pool(consequence)
        self.set_off(self.ysmay)
        self.resolve_with(self.success)

    def test_a_condition_reaches_the_caught_enemy_only(self) -> None:
        singed = ConditionTemplateFactory(name="Singed by the blast")

        self.blast_with({"effect_type": EffectType.APPLY_CONDITION, "condition_template": singed})

        with self.subTest("the caught enemy has it"):
            self.assertTrue(has_condition(self.hunter.objectdb, singed))
        for label, bearer in (
            ("the ally-allegiance opponent", self.hired_hand.objectdb),
            ("the setter", self.ysmay),
            ("the other player character", self.wren),
            ("the oil", self.oil),
        ):
            with self.subTest(f"{label} does not"):
                self.assertFalse(has_condition(bearer, singed))

    def test_a_property_on_the_place_lands_on_the_room(self) -> None:
        scorched = PropertyFactory(name="Scorched boards")

        self.blast_with(
            {
                "effect_type": EffectType.ADD_PROPERTY,
                "target": EffectTarget.LOCATION,
                "property": scorched,
            }
        )

        holders = set(
            ObjectProperty.objects.filter(property=scorched).values_list("object_id", flat=True)
        )
        self.assertEqual(holders, {self.house.pk}, "once, on the room, and nowhere else")

    def test_a_cut_path_is_cut(self) -> None:
        self.blast_with(
            {
                "effect_type": EffectType.SEVER_EDGE,
                "position_name": "Stair",
                "position_name_b": "Street",
            }
        )

        self.assertIsNone(edge_between(self.stair, self.street))
        self.assertIsNotNone(edge_between(self.landing, self.stair), "only the named path")

    def test_a_legend_award_credits_the_setter_and_the_round_still_resolves(self) -> None:
        # A deed is priced from the fight and the character's station (#4599), so the setter
        # needs a class level.
        CharacterClassLevelFactory(
            character=self.ysmay.sheet_data, character_class=CharacterClassFactory(), level=5
        )
        self.ysmay.sheet_data.invalidate_class_level_cache()
        self.encounter.risk_level = "extreme"
        self.encounter.save(update_fields=["risk_level"])
        self.blast_with(
            {"effect_type": EffectType.DEAL_DAMAGE, "damage_amount": BLAST},
            {
                "effect_type": EffectType.LEGEND_AWARD,
                "legend_base_value": 5,
                "legend_source_type": LegendSourceTypeFactory(),
                "legend_description_template": "Fired the landing",
            },
        )

        self.assertEqual(
            self.health_of(self.hunter), 100 - BLAST_THROUGH_TOUGHNESS, "the round resolved"
        )
        self.assertTrue(
            LegendEntry.objects.filter(
                persona=self.ysmay.sheet_data.primary_persona, title="Fired the landing"
            ).exists()
        )

    def test_a_spent_oil_closes_every_challenge_aimed_at_it(self) -> None:
        elsewhere = ChallengeInstanceFactory(location=self.house)
        self.set_off(self.ysmay)
        (minted,) = ChallengeInstance.objects.filter(target_object=self.oil)

        self.resolve_with(self.success)

        self.assertFalse(ChallengeInstance.objects.get(pk=minted.pk).is_active)
        self.assertTrue(ChallengeInstance.objects.get(pk=elsewhere.pk).is_active)

    def test_a_roll_above_every_authored_tier_fires_the_highest_one_below_it(self) -> None:
        # The pool authors only Success; a Critical Success still sets off its blast.
        critical = CheckOutcome.objects.get(name="Critical Success")
        self.watch(self.wren)
        self.set_off(self.ysmay)

        self.resolve_with(critical)

        self.assertEqual(self.health_of(self.hunter), 100 - BLAST_THROUGH_TOUGHNESS)
        self.assertShownRow(self.wren, "The landing is ablaze")

    def test_two_tiers_each_fire_only_at_their_own_roll(self) -> None:
        modest = ConsequenceFactory(outcome_tier=self.success, label="A modest blast")
        huge = ConsequenceFactory(
            outcome_tier=CheckOutcome.objects.get(name="Critical Success"), label="A huge blast"
        )
        for consequence, amount in ((modest, 7), (huge, 30)):
            ConsequenceEffectFactory(
                consequence=consequence, effect_type=EffectType.DEAL_DAMAGE, damage_amount=amount
            )
        self.use_pool(modest, huge)
        self.watch(self.wren)
        self.set_off(self.ysmay)

        self.resolve_with(self.success)

        # 7 is below the middle of level 1's range, so it reads as level 1: a gap of 0 to the
        # hunter's toughness takes 40 percent off. 7 x 0.6 is 4.2, which is 4 of health. The huge
        # blast's 30 would do 26 (level 3.14, 13.6 percent off).
        self.assertEqual(self.health_of(self.hunter), 100 - 4, "only the Success tier's 7")
        self.assertShownRow(self.wren, "A modest blast")
        self.assertNotShownRow(self.wren, "A huge blast")


class TheSetterIsToldWhyNothingWentOff(_OilOnTheLanding):
    def test_a_setter_moved_out_of_reach_sets_nothing_off_and_is_told(self) -> None:
        place_in_position(self.ysmay, self.stair)
        self.set_off(self.ysmay)
        # Before the round resolves she is pushed to the Street, two steps from the oil.
        place_in_position(self.ysmay, self.street)
        self.watch(self.ysmay)

        with self.captureOnCommitCallbacks(execute=True):
            self.resolve_with(self.success)

        self.assertEqual(self.health_of(self.hunter), 100)
        self.assertIsNotNone(volatile_object_property(self.oil), "nothing was set off")
        self.assertTold(self.ysmay, "Spilled lamp oil is out of reach.")


class OneActionARound(_OilOnTheLanding):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        seed_damage_levels()

    @tag("regression")
    def test_a_strike_declared_after_a_set_off_replaces_it(self) -> None:
        """Regression for #4154: a declared set-off survived a later Strike, so the
        character acted twice in one round."""
        sword = self.arm_with_a_sword()
        self.watch(self.wren)
        self.set_off(self.ysmay)

        declared = self.web(
            self.ysmay, "combat_strike", opponent_id=self.hunter.pk, weapon_id=sword.pk
        )
        self.assertTrue(declared.detail.success, declared.detail.message)
        response = self.api(self.account_of(self.ysmay)).get(f"/api/combat/{self.encounter.pk}/")
        self.assertIsNone(response.data["declared_set_off"], "the screen shows no set-off")
        self.resolve_with(self.success)

        self.assertIsNotNone(volatile_object_property(self.oil), "the oil stands")
        self.assertNotShownRow(self.wren, "sets off")
        self.assertLess(self.health_of(self.hunter), 100, "the strike landed")
        self.assertNotEqual(
            self.health_of(self.hunter), 100 - BLAST_THROUGH_TOUGHNESS, "and it was no blast"
        )

    def test_outside_the_declaring_phase_a_set_off_is_refused(self) -> None:
        (listed,) = self.set_off_actions(self.ysmay)
        self.encounter.status = RoundStatus.RESOLVING
        self.encounter.save(update_fields=["status"])

        with self.assertRaises(ActionDispatchError) as refused:
            dispatch_player_action(self.ysmay, listed.ref, {})

        self.assertEqual(
            refused.exception.user_message, "The declaration window for this round is closed."
        )
        self.assertEqual(self.health_of(self.hunter), 100, "nothing went off on the spot")
        self.assertIsNotNone(volatile_object_property(self.oil))

    def test_a_ready_pace_fight_accepts_ready_with_only_a_set_off(self) -> None:
        self.encounter.pace_mode = PaceMode.READY
        self.encounter.save(update_fields=["pace_mode"])
        self.set_off(self.ysmay)

        readied = self.web(self.ysmay, "combat_ready")

        self.assertTrue(readied.detail.success, readied.detail.message)
        self.assertEqual(readied.detail.message, "You are ready.")
        self.assertEqual(self.health_of(self.hunter), 100, "Wren is not ready: nothing resolved")

    @tag("regression")
    def test_the_last_setter_in_a_ready_pace_fight_resolves_the_round(self) -> None:
        """Regression for #4154: a set-off counts as ready, but declaring it never asked
        whether the round could resolve, so a READY-pace fight waited on nobody."""
        self.encounter.pace_mode = PaceMode.READY
        self.encounter.save(update_fields=["pace_mode"])
        self._grant_force_through_strength(self.wren)
        self.set_off(self.wren)
        self.assertEqual(self.health_of(self.hunter), 100, "Ysmay has not declared yet")

        # The round is asked about once the set-off has committed (#5753).
        with (
            force_every_check_outcome(self.success),
            self.captureOnCommitCallbacks(execute=True),
        ):
            self.set_off(self.ysmay)

        self.assertEqual(
            self.health_of(self.hunter),
            100 - BLAST_THROUGH_TOUGHNESS,
            "everyone ready: it resolved",
        )
        self.encounter.refresh_from_db()
        self.assertNotEqual(
            (self.encounter.round_number, self.encounter.status), (1, RoundStatus.DECLARING)
        )

    def test_a_setter_does_not_hold_back(self) -> None:
        self.watch(self.wren)
        self.set_off(self.ysmay)

        self.resolve_with(self.success)

        self.assertShownRow(self.wren, f"{self.persona_of(self.wren)} holds back.")
        held = f"{self.persona_of(self.ysmay)} holds back."
        self.assertNotShownRow(self.wren, held)

    def test_a_round_action_names_at_most_one_target(self) -> None:
        action = CombatRoundAction(
            participant=self.ysmay_in_fight,
            round_number=1,
            focused_opponent_target=self.hunter,
            volatile_object_target=self.oil,
        )

        with self.assertRaises(ValidationError):
            action.clean()


class ObjectActionsNeedReach(_OilOnTheLanding):
    """A loose plank (not volatile) Ysmay can kick with her force, aimed at its own spot."""

    def setUp(self) -> None:
        super().setUp()
        self.loose = PropertyFactory(name="Loose plank property")
        kick_template = ChallengeTemplateFactory(name="Kick the plank", severity_level=0)
        ChallengeTemplatePropertyFactory(challenge_template=kick_template, property=self.loose)
        kick = ApplicationFactory(
            name="Kick plank",
            capability=self.force,
            target_property=self.loose,
            default_template=kick_template,
        )
        ChallengeApproachFactory(
            challenge_template=kick_template,
            application=kick,
            check_type=self.set_off_check,
            display_name="Kick the plank",
        )
        self.plank = create_object(
            "typeclasses.objects.Object", key="Loose plank", location=self.house
        )
        ObjectProperty.objects.create(object=self.plank, property=self.loose)

    def kick_actions(self) -> list:
        return [a for a in get_player_actions(self.ysmay) if a.display_name == "Kick the plank"]

    def test_a_plain_object_two_steps_away_is_not_offered_and_one_step_away_is(self) -> None:
        place_in_position(self.plank, self.street)
        self.assertEqual(self.kick_actions(), [], "two steps away")

        place_in_position(self.plank, self.stair)
        self.assertEqual(len(self.kick_actions()), 1, "one step away")

    def test_kicking_the_plank_is_no_set_off_on_the_screen(self) -> None:
        place_in_position(self.plank, self.landing)
        (kick,) = self.kick_actions()
        dispatch_player_action(self.ysmay, kick.ref, {})

        response = self.api(self.account_of(self.ysmay)).get(f"/api/combat/{self.encounter.pk}/")

        self.assertIsNone(response.data["declared_set_off"])

    def test_apply_does_not_reach_a_plain_object(self) -> None:
        place_in_position(self.plank, self.landing)

        told = self.telnet(self.ysmay, "apply force to loose plank")

        self.assertIn("No available action applies force to loose plank.", told)


class ACompelledSetter(_OilOnTheLanding):
    """Ysmay is berserk: the rage wants her to attack, and a blast at the enemies is one."""

    def setUp(self) -> None:
        super().setUp()
        ensure_level_ladder()
        ensure_berserk_content()
        self.berserk = get_berserk_template()
        apply_condition(self.ysmay, self.berserk, severity=3, duration_rounds=3)
        self.watch(self.wren)

    def test_a_set_off_is_the_attack_the_rage_wants(self) -> None:
        self.set_off(self.ysmay)

        self.resolve_with(self.success)

        self.assertNotShownRow(self.wren, "tries to")
        self.assertEqual(
            self.health_of(self.hunter), 100 - BLAST_THROUGH_TOUGHNESS, "the set-off went off"
        )
        self.assertFalse(
            CombatRoundAction.objects.filter(participant=self.ysmay_in_fight),
            "the rage declared nothing on top of it",
        )


class AConjuredBarrierInAFight(_OilOnTheLanding):
    """Wren knows Spider Climb, whose cast grants the climb capability, and nothing else gives
    her climb. A conjured barrier with a climbing challenge stands at her spot mid-fight."""

    def setUp(self) -> None:
        super().setUp()
        climb = CapabilityTypeFactory(name="climb", innate_level_tenths=0)
        spider_climb = TechniqueFactory(
            name="Spider Climb", gift=GiftFactory(name="Spider gift"), damage_profile=False
        )
        TechniqueCapabilityGrantFactory(technique=spider_climb, capability=climb, base_value=10)
        CharacterTechniqueFactory(character=self.wren.sheet_data, technique=spider_climb)

        barrier_property = PropertyFactory(name="Conjured barrier property")
        template = ChallengeTemplateFactory(name="Climb the barrier", severity_level=0)
        ChallengeTemplatePropertyFactory(challenge_template=template, property=barrier_property)
        ChallengeApproachFactory(
            challenge_template=template,
            application=ApplicationFactory(
                name="Climb over", capability=climb, target_property=barrier_property
            ),
            check_type=self.set_off_check,
            display_name="Climb the barrier",
        )
        self.barrier = create_object(
            "typeclasses.objects.Object", key="Conjured barrier", location=self.house
        )
        ObjectProperty.objects.create(object=self.barrier, property=barrier_property)
        place_in_position(self.barrier, self.landing)
        self.climb_challenge = ChallengeInstanceFactory(
            template=template,
            location=self.house,
            target_object=self.barrier,
            is_active=True,
            is_revealed=True,
        )

    def climb_actions(self, character) -> list:
        return [
            action
            for action in get_player_actions(character)
            # Mid-fight the climb is a cast of Spider Climb, so its name carries the cost (#5503).
            if action.display_name.startswith("Climb the barrier")
        ]

    @tag("regression")
    def test_a_technique_climb_over_a_barrier_is_offered_and_declared_mid_fight(self) -> None:
        """Regression for #4154: a fight dropped every technique capability source from
        every challenge, so a technique-granted climb over a barrier vanished mid-fight."""
        (climb,) = self.climb_actions(self.wren)

        result = dispatch_player_action(self.wren, climb.ref, {})

        self.assertTrue(result.deferred, "in a fight the climb is the round's action")
        self.assertTrue(
            RoundChallengeDeclaration.objects.filter(
                participant=self.wren_in_fight,
                round_number=1,
                challenge_instance=self.climb_challenge,
            ).exists()
        )


class TheBuilderReachesAFightInProgress(_OilOnTheLanding):
    """Staff save a new volatile kind on the builder while this process already holds the
    set-off challenge: the new kind is offered at once, with an attempt on the challenge."""

    @tag("regression")
    def test_a_kind_saved_on_the_builder_is_offered_in_the_same_process(self) -> None:
        """Regression for #4154: the builder's new template link never reached a template
        the process already held, and it made no approach, so nothing was offered."""
        self.assertEqual(len(self.set_off_actions(self.ysmay)), 1, "the template is now warm")
        staff = get_user_model().objects.create_superuser("staff4154b", "b@example.com", "pw")
        PlayerData.objects.create(account=staff, contributor=ContentContributorFactory())
        client = Client()
        client.force_login(staff)
        url = reverse("admin_volatile_kind_new")
        data = _form_data(client.get(url).content.decode())
        data.update(
            {
                "name": ["Volatile (Tar)"],
                "category": [str(PropertyCategoryFactory(name="Hazard").pk)],
                "consequence_pool": [str(self.volatile.detonation.consequence_pool_id)],
                "amplify_percent": ["100"],
                "apps-0-capability": [str(self.force.pk)],
                "apps-0-name": ["Set off tar"],
                "apps-0-default_template": [str(self.template.pk)],
            }
        )
        self.assertEqual(client.post(url, data).status_code, 302)
        tar = create_object("typeclasses.objects.Object", key="Pitch tar", location=self.house)
        ObjectProperty.objects.create(
            object=tar, property=Property.objects.get(name="Volatile (Tar)")
        )
        place_in_position(tar, self.stair)

        offered = [
            a
            for a in get_player_actions(self.ysmay)
            if a.backend == ActionBackend.WORLD_INTERACTION and a.ref.target_object_id == tar.pk
        ]

        self.assertEqual(len(offered), 1, "the tar is offered beside the oil")


class TheChallengeBlastCountsForSpectacle(_OilOnTheLanding):
    def test_a_set_off_over_the_threshold_posts_the_credit_line(self) -> None:
        # The hunter loses 15 of 100: over a 10 percent threshold.
        SpectacleConfigFactory(devastating_action_force_percent=10)
        self.watch(self.wren)
        self.set_off(self.ysmay)

        with self.captureOnCommitCallbacks(execute=True):
            self.resolve_with(self.success)

        self.assertShownRow(
            self.wren,
            f"The Hunter falters before {self.persona_of(self.ysmay)}'s Spilled lamp oil.",
        )
