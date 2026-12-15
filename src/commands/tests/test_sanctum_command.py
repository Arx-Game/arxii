"""The lines ``sanctum`` reads (#1497, #5350), through the forms they reach."""

from __future__ import annotations

from django.test import TestCase

from actions.definitions.sanctum import (
    ListSanctumsAction,
    SanctumAbsorbHereAction,
    SanctumDissolveHereAction,
    SanctumHomecomingHereAction,
    SanctumInstallHereAction,
    SanctumPurgingHereAction,
    SanctumWeaveHereAction,
)
from actions.errors import InputRefused
from commands.sanctum import CmdSanctum
from commands.syntax.forms import parse_line
from evennia_extensions.factories import CharacterFactory
from world.magic.factories import ResonanceFactory


def _read(actor, args: str):
    return parse_line(actor, CmdSanctum(), args, ())


class SanctumLinesTests(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.char = CharacterFactory()
        cls.char.location = None
        cls.resonance = ResonanceFactory(name="Praedari")

    def test_each_verb_reaches_its_action(self) -> None:
        reached = {
            "": ListSanctumsAction,
            "status": ListSanctumsAction,
            "install Praedari owner=personal": SanctumInstallHereAction,
            "homecoming amount=5 narrative=I give": SanctumHomecomingHereAction,
            "purging Praedari amount=2": SanctumPurgingHereAction,
            "weave slot=helper": SanctumWeaveHereAction,
            "dissolve": SanctumDissolveHereAction,
            "absorb": SanctumAbsorbHereAction,
        }
        for line, action in reached.items():
            self.assertIs(_read(self.char, line).action, action, line)

    def test_the_inputs_are_read_into_what_the_action_takes(self) -> None:
        parsed = _read(self.char, "install Praedari owner=covenant")
        self.assertEqual(parsed.kwargs["resonance"], self.resonance)
        self.assertEqual(parsed.kwargs["owner"], "covenant")
        self.assertEqual(_read(self.char, "weave slot=personal").kwargs["slot"], "personal")
        self.assertEqual(_read(self.char, "homecoming amount=7").kwargs["amount"], 7)

    def test_a_missing_or_unknown_input_is_refused(self) -> None:
        with self.assertRaises(InputRefused):
            _read(self.char, "weave")
        with self.assertRaises(InputRefused):
            _read(self.char, "install Nowhere owner=personal")
        with self.assertRaises(InputRefused):
            _read(self.char, "sever 99")

    def test_a_verb_with_no_sanctum_here_says_so(self) -> None:
        for line in ("dissolve", "absorb", "weave slot=helper", "homecoming amount=1"):
            parsed = _read(self.char, line)
            result = parsed.action().run(actor=self.char, **parsed.kwargs)
            self.assertFalse(result.success, line)
            self.assertEqual(
                result.message, "That cannot be done now. There is no Sanctum in this room.", line
            )
