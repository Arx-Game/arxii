"""Smoke tests for the tether line through the command handler: what a mistyped line says."""

from unittest.mock import patch

from django.test import TestCase

from evennia_extensions.factories import CharacterFactory, RoomProfileFactory
from world.character_sheets.factories import CharacterSheetFactory


class TetherDispatchTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        room = RoomProfileFactory().objectdb
        cls.caller_pk = CharacterSheetFactory(
            character=CharacterFactory(db_key="Tamsin", location=room)
        ).pk
        CharacterSheetFactory(character=CharacterFactory(db_key="Bobby", location=room))

    def _typed(self, line: str) -> str:
        from evennia.objects.models import ObjectDB

        caller = ObjectDB.objects.get(pk=self.caller_pk)
        with patch.object(caller, "msg") as heard:
            caller.execute_cmd(line)
        return " ".join(str(call.args[0]) for call in heard.call_args_list if call.args)

    def test_unknown_subcommand_sends_usage(self) -> None:
        assert "tether burden" in self._typed("tether unknown")

    def test_burden_search_miss_sends_error(self) -> None:
        assert "'Nobody' not found." in self._typed("tether burden Nobody resonance=Embers")

    def test_burden_missing_resonance_sends_error(self) -> None:
        assert "Choose a target first." in self._typed("tether burden Bobby")

    def test_dissolve_no_tether_sends_error(self) -> None:
        told = self._typed("tether dissolve Bobby")
        assert "No Soul Tether binds you." in told
