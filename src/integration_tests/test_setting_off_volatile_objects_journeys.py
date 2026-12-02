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

from actions.constants import ActionBackend
from actions.errors import ActionDispatchError
from actions.factories import ConsequencePoolEntryFactory, ConsequencePoolFactory
from actions.player_interface import dispatch_player_action, get_player_actions
from actions.types import ActionRef
from integration_tests.harness import JourneyCase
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
from world.combat.constants import CombatAllegiance, ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.models import CombatOpponent, RoundChallengeDeclaration
from world.combat.services import resolve_round
from world.conditions.factories import CapabilityTypeFactory, DamageTypeFactory
from world.mechanics.factories import (
    ApplicationFactory,
    ChallengeApproachFactory,
    ChallengeTemplateFactory,
    ChallengeTemplatePropertyFactory,
    PropertyDetonationFactory,
    PropertyFactory,
    TraitCapabilityDerivationFactory,
)
from world.mechanics.models import ChallengeInstance, ObjectProperty
from world.mechanics.services import volatile_object_property
from world.scenes.constants import RoundStatus
from world.traits.factories import CheckSystemSetupFactory, StatTraitFactory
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
