"""A typed ally name finds a masked fighter only by the face worn (#5403).

Rook is in the fight with Wren, in the stag mask. Every command that takes an ally by name
(combat, maneuvers, battle, companion orders, scene rounds) must find Rook by the mask's name
and must find no one by his real name, so nobody can work through the roster to unmask him.
"""

from django.test import TestCase, tag

from actions.definitions.rounds import _resolve_guard_and_ally
from commands.battle import CmdBattle
from commands.combat import CmdDeclareTechnique
from commands.combat_maneuvers import CmdCombat
from commands.companion import CmdCompanion
from commands.exceptions import CommandError
from evennia_extensions.factories import RoomProfileFactory
from world.battles.factories import BattleFactory, BattleParticipantFactory
from world.combat.factories import CombatEncounterFactory, CombatParticipantFactory
from world.roster.factories import RosterEntryFactory
from world.scenes.constants import RoundStatus, SceneRoundParticipantStatus
from world.scenes.models import SceneRound, SceneRoundParticipant
from world.scenes.services import create_mask, record_persona_discovery


def _character(key: str):
    entry = RosterEntryFactory(character_sheet__character__db_key=key)
    return entry.character_sheet.character


class _MaskedAllyCase(TestCase):
    """Wren and Rook stand in one room; Rook wears the Stag Mask."""

    @classmethod
    def setUpTestData(cls) -> None:
        cls.room = RoomProfileFactory().objectdb
        cls.wren = _character("Wren")
        cls.rook = _character("Rook")
        for character in (cls.wren, cls.rook):
            character.move_to(cls.room, quiet=True)
        cls.mask = create_mask(cls.rook.sheet_data, name="Stag Mask")

    def _command(self, command_class):
        command = command_class()
        command.caller = self.wren
        return command

    def _takes(self, find, typed: str) -> object:
        """What the resolver returns for the typed name, or None when it refuses."""
        try:
            return find(typed)
        except CommandError:
            return None


class CombatAllyNameTests(_MaskedAllyCase):
    @classmethod
    def setUpTestData(cls) -> None:
        super().setUpTestData()
        cls.encounter = CombatEncounterFactory(room=cls.room, status=RoundStatus.DECLARING)
        cls.wren_in_fight = CombatParticipantFactory(
            encounter=cls.encounter, character_sheet=cls.wren.sheet_data
        )
        cls.rook_in_fight = CombatParticipantFactory(
            encounter=cls.encounter, character_sheet=cls.rook.sheet_data
        )

    def _declare(self, typed: str):
        command = self._command(CmdDeclareTechnique)
        command._target_name = typed
        return self._takes(
            lambda _name: command._resolve_ally_target_id(self.wren_in_fight),
            typed,
        )

    @tag("regression")
    def test_a_real_name_finds_no_ally_to_target(self) -> None:
        """Regression for #5403."""
        self.assertIsNone(self._declare("Rook"))
        self.assertEqual(self._declare("Stag Mask"), self.rook_in_fight.pk)

    @tag("regression")
    def test_a_real_name_finds_no_ally_for_a_maneuver(self) -> None:
        """Regression for #5403."""
        command = self._command(CmdCombat)
        self.assertIsNone(self._takes(command._resolve_ally_pk, "Rook"))
        self.assertEqual(
            self._takes(command._resolve_ally_pk, "Stag Mask"),
            self.rook_in_fight.pk,
        )

    @tag("regression")
    def test_a_real_name_finds_neither_ally_nor_opponent_for_an_item(self) -> None:
        """Regression for #5403."""
        command = self._command(CmdCombat)
        self.assertIsNone(self._takes(command._resolve_use_item_target, "Rook"))
        found = command._resolve_use_item_target("Stag Mask")
        self.assertEqual(found, {"ally_participant_id": self.rook_in_fight.pk})

    @tag("regression")
    def test_a_companion_order_finds_an_ally_only_by_the_face_worn(self) -> None:
        """Regression for #5403."""
        command = self._command(CmdCompanion)
        self.assertIsNone(self._takes(command._resolve_order_ally, "Rook"))
        self.assertEqual(
            self._takes(command._resolve_order_ally, "Stag Mask"),
            self.rook_in_fight.pk,
        )

    def test_one_who_has_seen_through_the_mask_may_use_either_name(self) -> None:
        record_persona_discovery(
            self.mask, self.rook.sheet_data.primary_persona, self.wren.sheet_data
        )
        command = self._command(CmdCombat)
        self.assertEqual(command._resolve_ally_pk("Rook"), self.rook_in_fight.pk)
        self.assertEqual(command._resolve_ally_pk("Stag Mask"), self.rook_in_fight.pk)


class BattleAllyNameTests(_MaskedAllyCase):
    @tag("regression")
    def test_a_real_name_finds_no_ally_in_a_battle(self) -> None:
        """Regression for #5403."""
        battle = BattleFactory()
        wren_in = BattleParticipantFactory(battle=battle, character_sheet=self.wren.sheet_data)
        rook_in = BattleParticipantFactory(
            battle=battle, side=wren_in.side, character_sheet=self.rook.sheet_data
        )
        command = self._command(CmdBattle)
        self.assertIsNone(self._takes(lambda n: command._resolve_ally(wren_in, n), "Rook"))
        self.assertEqual(command._resolve_ally(wren_in, "Stag Mask"), rook_in)


class SceneRoundAllyNameTests(_MaskedAllyCase):
    @tag("regression")
    def test_a_real_name_finds_no_ally_to_guard(self) -> None:
        """Regression for #5403."""
        scene_round = SceneRound.objects.create(
            room=self.room.room_profile, status=RoundStatus.DECLARING, round_number=1
        )
        for character in (self.wren, self.rook):
            SceneRoundParticipant.objects.create(
                scene_round=scene_round,
                character_sheet=character.sheet_data,
                status=SceneRoundParticipantStatus.ACTIVE,
            )

        def guard(typed: str):
            return _resolve_guard_and_ally(
                self.wren, ally_name=typed, ally_persona_id=None, no_ally_message="Whom?"
            )

        self.assertEqual(guard("Rook"), "No active ally named 'Rook' here.")
        self.assertNotIsInstance(guard("Stag Mask"), str)
