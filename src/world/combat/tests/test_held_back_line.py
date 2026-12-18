"""The round names who held back under TIMED/MANUAL pace (#3552)."""

from __future__ import annotations

from unittest.mock import patch

from django.test import TestCase

from world.character_sheets.factories import CharacterSheetFactory
from world.combat.constants import PaceMode
from world.combat.factories import CombatParticipantFactory
from world.combat.models import CombatRoundAction
from world.combat.services import resolve_round
from world.combat.test_helpers import make_fight
from world.vitals.models import CharacterVitals


def _add_pc(encounter, name: str):
    sheet = CharacterSheetFactory(character__db_key=name)
    CharacterVitals.objects.create(character_sheet=sheet, health=100, max_health=100)
    return CombatParticipantFactory(encounter=encounter, character_sheet=sheet)


def _declare_passive(participant) -> CombatRoundAction:
    return CombatRoundAction.objects.create(
        participant=participant,
        round_number=participant.encounter.round_number,
        is_ready=True,
    )


class HeldBackLineTests(TestCase):
    def _resolve_capturing(self, encounter) -> list[str]:
        with patch("world.scenes.interaction_services._broadcast_to_location") as mock_push:
            resolve_round(encounter)
        return [c.args[1]["content"] for c in mock_push.call_args_list]

    def test_manual_pace_names_the_silent_participant(self) -> None:
        encounter = make_fight(pcs=0, pace_mode=PaceMode.MANUAL).encounter
        acted = _add_pc(encounter, "Aerande")
        _add_pc(encounter, "Brannoc")
        _declare_passive(acted)
        sent = self._resolve_capturing(encounter)
        self.assertIn("Brannoc holds back.", sent)
        self.assertNotIn("Aerande holds back.", sent)

    def test_timed_pace_names_the_silent_participant(self) -> None:
        encounter = make_fight(pcs=0, pace_mode=PaceMode.TIMED).encounter
        _add_pc(encounter, "Brannoc")
        sent = self._resolve_capturing(encounter)
        self.assertIn("Brannoc holds back.", sent)

    def test_ready_pace_is_silent(self) -> None:
        encounter = make_fight(pcs=0, pace_mode=PaceMode.READY).encounter
        _add_pc(encounter, "Brannoc")
        sent = self._resolve_capturing(encounter)
        self.assertNotIn("Brannoc holds back.", sent)
