"""Journeys for a strike at a thing as a fight round's action (#5350, step 12).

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

from integration_tests.harness import JourneyCase
from world.areas.positioning.barrier_content import ensure_conjured_barrier_content
from world.areas.positioning.factories import PositionFactory
from world.areas.positioning.models import PositionEdge
from world.areas.positioning.services import connect_positions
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
from world.magic.services.effect_handlers import create_obstacle
from world.mechanics.models import ObjectDamage
from world.scenes.constants import RoundStatus
from world.traits.factories import CharacterTraitValueFactory, StatTraitFactory
from world.traits.models import CheckOutcome
from world.vitals.models import CharacterVitals

WALL = "a conjured wall"


@override_settings(SEED_SAMPLE_CONTENT=True)  # the Conjured Barrier content gates on it
class BreakingABarrierInARound(JourneyCase):
    """Hobb strikes a conjured wall round after round until it gives."""

    def setUp(self) -> None:
        super().setUp()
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
