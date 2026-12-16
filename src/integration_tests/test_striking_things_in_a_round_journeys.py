"""Journeys for a strike at a thing as a fight round's action (#5350).

A conjured wall stands between two places in the Yard, embodied by a prop that holds the
durability property. Hobb, in a fight, declares a strike at it (``combat_strike_thing`` on
the web, ``strike wall`` on telnet). The round resolves with every roll forced to Success:
the wall makes no defense roll, so only the impact roll is made, and its damage goes into the
wall's pool. The strike that empties the pool breaks the wall: its gating challenge resolves
for everyone and the room is told.

Expected values come from the spec: a strike at a thing deals at least 1, a pool that is not
empty leaves the wall standing, and an emptied pool breaks it.
"""

from __future__ import annotations

from types import SimpleNamespace

from django.test import override_settings
from evennia import create_object

from evennia_extensions.services.exits import is_locked, set_locked
from integration_tests.harness import JourneyCase
from world.areas.positioning.barrier_content import (
    BARRIER_DURABILITY_PROPERTY_NAME,
    ensure_conjured_barrier_content,
)
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.models import Position, PositionEdge
from world.areas.positioning.services import connect_positions, place_in_position
from world.checks.factories import CheckTypeFactory, CheckTypeTraitFactory
from world.checks.test_helpers import force_every_check_outcome
from world.combat.constants import ParticipantStatus
from world.combat.factories import (
    CombatEncounterFactory,
    CombatOpponentFactory,
    CombatParticipantFactory,
)
from world.combat.services import begin_declaration_phase, resolve_round
from world.combat.test_helpers import seed_damage_levels
from world.conditions.factories import (
    ConditionCategoryFactory,
    ConditionInstanceFactory,
    ConditionTemplateFactory,
)
from world.magic.services.effect_handlers import create_obstacle
from world.mechanics.models import ObjectDamage, ObjectProperty, Property
from world.scenes.constants import RoundStatus
from world.seeds.checks import seed_check_resolution_tables
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

WALL = "a conjured wall"


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Conjured Barrier content gates on it
class BreakingABarrierInARound(JourneyCase):
    """Hobb strikes a conjured wall round after round until it gives."""

    def setUp(self) -> None:
        super().setUp()
        seed_check_resolution_tables()  # the outcome tiers a blow with no roll lands as
        seed_damage_levels()
        ensure_conjured_barrier_content()
        strength = StatTraitFactory(name="strength")
        CheckTypeTraitFactory(
            check_type=CheckTypeFactory(name="Unarmed Attack"), trait=strength, weight=1
        )
        self.yard = self.make_room("The Yard")
        self.hobb = self.make_player("Hobb", room=self.yard)
        self.bran = self.make_player("Bran", room=self.yard)
        self.watch(self.bran)
        sheet = self.hobb.sheet_data
        CharacterTraitValueFactory(character=sheet, trait=strength, value=20)
        CharacterVitals.objects.create(
            character_sheet=sheet, health=100, max_health=100, base_max_health=100
        )
        self.encounter = CombatEncounterFactory(
            status=RoundStatus.BETWEEN_ROUNDS, round_number=0, room=self.yard
        )
        CombatParticipantFactory(
            encounter=self.encounter, character_sheet=sheet, status=ParticipantStatus.ACTIVE
        )
        CombatOpponentFactory(encounter=self.encounter, name="Bandit", health=200, max_health=200)
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()
        west = PositionFactory(room=self.yard, name="West")
        middle = PositionFactory(room=self.yard, name="Middle")
        connect_positions(west, middle)
        create_obstacle(payload=SimpleNamespace(position_a_id=west.pk, position_b_id=middle.pk))
        self.gate = PositionEdge.objects.get(
            position_a__room=self.yard, position_b__room=self.yard
        ).gating_challenge
        self.wall = self.gate.target_object

    def resolve(self) -> None:
        with force_every_check_outcome(CheckOutcome.objects.get(name="Success")):
            resolve_round(self.encounter)
        self.encounter.refresh_from_db()
        begin_declaration_phase(self.encounter)
        self.encounter.refresh_from_db()

    def taken(self) -> int:
        row = ObjectDamage.objects.filter(objectdb=self.wall).first()
        return 0 if row is None else row.damage_taken

    def test_a_strike_on_the_web_takes_from_the_walls_pool(self) -> None:
        result = self.web(self.hobb, "combat_strike_thing", thing_id=self.wall.pk)

        self.assertTrue(result.detail.success, result.detail.message)
        self.assertEqual(self.taken(), 0)  # a declaration deals nothing yet
        self.resolve()

        self.assertGreater(self.taken(), 0)
        self.assertShownRow(self.bran, f"Hobb batters {WALL}")

    def test_strikes_declared_by_telnet_break_the_wall_and_the_room_is_told(self) -> None:
        told = self.telnet(self.hobb, "strike wall")
        self.assertIn(f"You ready a strike at {WALL} with your bare hands.", told)

        for _round in range(60):
            self.resolve()
            if not self.gate.__class__.objects.get(pk=self.gate.pk).is_active:
                break
            self.telnet(self.hobb, "strike wall")
        else:
            self.fail("the wall never broke")

        self.assertIsNotNone(ObjectDamage.objects.get(objectdb=self.wall).broken_at)
        self.assertShownRow(self.bran, f"Hobb breaks {WALL}!")
        self.assertShownRow(self.hobb, f"Hobb breaks {WALL}!")

    def test_a_broken_wall_is_not_offered_to_strike_again(self) -> None:
        self.telnet(self.hobb, "strike wall")
        for _round in range(60):
            self.resolve()
            if not self.gate.__class__.objects.get(pk=self.gate.pk).is_active:
                break
            self.telnet(self.hobb, "strike wall")

        told = self.telnet(self.hobb, "strike wall")

        self.assertNotIn("You ready a strike", told)

    def test_a_concealed_thing_is_refused_as_a_thing_that_is_not_there_is(self) -> None:
        vase = create_object("typeclasses.objects.Object", key="stone vase", location=self.yard)
        ObjectProperty.objects.create(
            object=vase, property=Property.objects.get(name=BARRIER_DURABILITY_PROPERTY_NAME)
        )
        self.assertIn("You ready a strike at stone vase", self.telnet(self.hobb, "strike vase"))
        ConditionInstanceFactory(
            target=vase,
            condition=ConditionTemplateFactory(
                name="Shrouded", category=ConditionCategoryFactory(conceals_from_perception=True)
            ),
        )

        by_name = self.telnet(self.hobb, "strike vase")
        by_id = self.web(self.hobb, "combat_strike_thing", thing_id=vase.pk)
        absent_by_name = self.telnet(self.hobb, "strike urn")
        absent_by_id = self.web(self.hobb, "combat_strike_thing", thing_id=vase.pk + 10_000)

        self.assertNotIn("You ready a strike", by_name)
        self.assertIn("'vase' not found.", by_name)
        self.assertIn("'urn' not found.", absent_by_name)
        self.assertFalse(by_id.detail.success)
        # Each refusal quotes the id it was sent, and says nothing more.
        self.assertEqual(by_id.detail.message, f"'{vase.pk}' not found.")
        self.assertEqual(absent_by_id.detail.message, f"'{vase.pk + 10_000}' not found.")

    def test_a_thing_out_of_reach_is_refused_as_a_person_out_of_reach_is(self) -> None:
        middle = Position.objects.get(room=self.yard, name="Middle")
        west = Position.objects.get(room=self.yard, name="West")
        east = PositionFactory(room=self.yard, name="East")
        connect_positions(middle, east)
        vase = create_object("typeclasses.objects.Object", key="stone vase", location=self.yard)
        ObjectProperty.objects.create(
            object=vase, property=Property.objects.get(name=BARRIER_DURABILITY_PROPERTY_NAME)
        )
        bandit = self.encounter.opponents.get(name="Bandit")
        place_in_position(self.hobb, west)
        place_in_position(vase, east)
        place_in_position(bandit.objectdb, east)

        thing = self.web(self.hobb, "combat_strike_thing", thing_id=vase.pk)
        person = self.web(self.hobb, "combat_strike", opponent_id=bandit.pk)

        self.assertFalse(thing.detail.success)
        self.assertEqual(
            thing.detail.message, "Cannot strike: stone vase is out of reach of your bare hands."
        )
        self.assertEqual(
            person.detail.message, "Cannot strike: Bandit is out of reach of your bare hands."
        )

        place_in_position(vase, west)
        near = self.web(self.hobb, "combat_strike_thing", thing_id=vase.pk)

        self.assertTrue(near.detail.success, near.detail.message)

    def test_a_locked_door_broken_in_a_fight_is_open_and_can_be_struck_again(self) -> None:
        """A blow in a round breaks a door the way ``break`` does: the lock gives, and its pool
        starts over, so the door is not left broken and locked (#5350)."""
        gate = create_object(
            "typeclasses.exits.Exit", key="gate", location=self.yard, destination=self.yard
        )
        set_locked(gate, True)

        for _round in range(80):
            self.web(self.hobb, "combat_strike_thing", thing_id=gate.pk)
            self.resolve()
            if not is_locked(gate):
                break
        else:
            self.fail("the gate never broke")

        self.assertShownRow(self.bran, "Hobb breaks gate!")
        self.assertIsNone(ObjectDamage.objects.get(objectdb=gate).broken_at)
        again = self.web(self.hobb, "combat_strike_thing", thing_id=gate.pk)
        self.assertTrue(again.detail.success, again.detail.message)
