"""Unit tests for the PC hop budget helpers (#4607).

The prerequisite and action behaviour is proven by the wall-crossing journeys.
"""

from decimal import Decimal
from unittest.mock import patch

from django.test import TestCase, tag
from evennia import create_object

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import MAX_HOPS_PER_ROUND, ParticipantStatus
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.combat.services.movement_budget import (
    active_combat_participant,
    hops_for,
)
from world.conditions.constants import FoundationalCapability
from world.conditions.factories import CapabilityTypeFactory
from world.scenes.constants import RoundStatus

_LEVEL_PATH = "world.conditions.services.get_effective_capability_level"


class HopsForTests(TestCase):
    """A pure mapping, so kept as a unit: one hop per whole level, clamped to 1..MAX_HOPS.

    The levels (0.5 -> 1, 1 -> 1, 2.4 -> 2, 12 -> 5, 0 -> 0) follow #5350: one hop per whole
    level of movement, never fewer than one while moving; the journeys cover 1 and 2.
    """

    @classmethod
    def setUpTestData(cls) -> None:
        CapabilityTypeFactory(name=FoundationalCapability.MOVEMENT)
        cls.sheet = CharacterSheetFactory()

    def _hops(self, level: str) -> int:
        with patch(_LEVEL_PATH, return_value=Decimal(level)):
            return hops_for(self.sheet)

    def test_mortal_gets_one_hop(self) -> None:
        self.assertEqual(self._hops("1"), 1)

    def test_stronger_mover_gets_more(self) -> None:
        self.assertEqual(self._hops("2.4"), 2)

    def test_hops_are_capped(self) -> None:
        self.assertEqual(self._hops("12"), MAX_HOPS_PER_ROUND)

    def test_slow_but_moving_still_gets_one(self) -> None:
        self.assertEqual(self._hops("0.5"), 1)

    def test_rooted_gets_none(self) -> None:
        self.assertEqual(self._hops("0"), 0)


@tag("regression")
class UnauthoredMovementTests(TestCase):
    """Regression for #5403. With no movement capability authored, the action list failed.

    A deploy without the content row degrades as an unseeded capability system does
    (``world.vitals.seeds.ensure_foundational_capabilities``): nobody is stopped from moving.
    """

    def test_a_character_still_gets_one_hop(self) -> None:
        self.assertEqual(hops_for(CharacterSheetFactory()), 1)


class ActiveCombatParticipantTests(TestCase):
    def setUp(self) -> None:
        CapabilityTypeFactory(name=FoundationalCapability.MOVEMENT)
        self.sheet = CharacterSheetFactory()
        self.character = self.sheet.character
        self.encounter = CombatEncounterFactory(status=RoundStatus.DECLARING)
        self.character.location = self.encounter.room
        self.participant = CombatParticipantFactory(
            encounter=self.encounter, character_sheet=self.sheet
        )

    def test_found_in_the_encounter_room(self) -> None:
        self.assertEqual(active_combat_participant(self.character), self.participant)

    def test_other_room_is_none(self) -> None:
        elsewhere = create_object("typeclasses.rooms.Room", key="Elsewhere", nohome=True)
        self.character.location = elsewhere
        self.assertIsNone(active_combat_participant(self.character))

    def test_removed_participant_is_none(self) -> None:
        self.participant.status = ParticipantStatus.REMOVED
        self.participant.save(update_fields=["status"])
        self.assertIsNone(active_combat_participant(self.character))
