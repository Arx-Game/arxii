"""``flourish <resonance>`` reads a claimed resonance through its form (#1339, #5350).

The E2E test covers the happy path. These cover the fiddly branching: a number first, a name
in any case, and the refusal on a miss.
"""

from __future__ import annotations

from django.test import TestCase

from commands.exceptions import CommandError
from commands.social.entrance_flourish import CmdFlourish
from world.character_sheets.factories import CharacterSheetFactory
from world.magic.factories import CharacterResonanceFactory, ResonanceFactory


class FlourishResonanceFormTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.sheet = CharacterSheetFactory()
        cls.bare_sheet = CharacterSheetFactory()  # no claimed resonances
        cls.embers = ResonanceFactory(name="Embers")
        cls.frost = ResonanceFactory(name="Frost")
        CharacterResonanceFactory(character_sheet=cls.sheet, resonance=cls.embers)
        CharacterResonanceFactory(character_sheet=cls.sheet, resonance=cls.frost)

    def _read(self, sheet: CharacterSheetFactory, args: str) -> dict:
        cmd = CmdFlourish()
        cmd.caller = sheet.character
        cmd.args = args
        cmd.raw_string = f"flourish {args}"
        _ref, kwargs = cmd.parse_forms()
        return kwargs

    def test_numeric_resolves_by_pk(self) -> None:
        self.assertEqual(self._read(self.sheet, str(self.embers.pk))["resonance"], self.embers)

    def test_name_case_insensitive(self) -> None:
        self.assertEqual(self._read(self.sheet, "embers")["resonance"], self.embers)

    def test_name_exact_case(self) -> None:
        self.assertEqual(self._read(self.sheet, "Frost")["resonance"], self.frost)

    def test_a_number_that_names_no_claimed_resonance_is_not_found(self) -> None:
        with self.assertRaises(CommandError) as raised:
            self._read(self.sheet, "999999")
        self.assertEqual(str(raised.exception), "'999999' not found.")

    def test_unknown_name_is_not_found(self) -> None:
        with self.assertRaises(CommandError) as raised:
            self._read(self.sheet, "Shadow")
        self.assertEqual(str(raised.exception), "'Shadow' not found.")

    def test_a_resonance_she_has_not_claimed_yet_is_still_named(self) -> None:
        """The flourish earns it (#5308), so the line binds it rather than refusing."""
        self.assertEqual(self._read(self.bare_sheet, "Embers")["resonance"], self.embers)
