"""The consent commands' registry and their pull-token parsing (#1337, #1919).

Every player path of the consent verbs (``intimidate <name>`` and its siblings opening a
request, ``accept``/``deny`` with and without an id, ``accept/<band>``, ``deny/blacklist``,
no scene, no target, no pending request) is typed through the command handler in
``integration_tests/test_faces_silences_and_the_floor_journeys.py``
(``PressingSomeoneInAScene``, #3657 tranche 9). What stays here has no player path: the
one-to-one map from social action keys to command classes, and the forms that read
``aim=`` and the pull keywords apart from the target's name.
"""

from __future__ import annotations

from django.test import TestCase

from commands.consent import CmdIntimidate, CmdSeduce, CmdTaunt
from commands.exceptions import CommandError
from evennia_extensions.factories import ObjectDBFactory
from world.character_sheets.factories import CharacterSheetFactory


def _request_keys(command: type) -> list[str]:
    """The action key each consent form of ``command`` asks its target about."""
    actions = (form.action() for form in command.forms)
    return [action.request_key for action in actions if hasattr(action, "request_key")]


class AllSocialCommandsRegisteredTests(TestCase):
    """Every social action maps to the command that opens a request for it."""

    def test_all_social_keys_have_commands(self) -> None:
        from commands.consent import (
            CmdDeceive,
            CmdEntrance,
            CmdFlirt,
            CmdPerform,
            CmdPersuade,
            CmdRestoreSense,
        )

        expected = {
            "intimidate": CmdIntimidate,
            "taunt": CmdTaunt,
            "persuade": CmdPersuade,
            "deceive": CmdDeceive,
            "flirt": CmdFlirt,
            "seduce": CmdSeduce,
            "perform": CmdPerform,
            "entrance": CmdEntrance,
            "restore_sense": CmdRestoreSense,
        }
        for action_key, cls in expected.items():
            with self.subTest(action_key=action_key):
                self.assertIn(action_key, _request_keys(cls))

    def test_calm_is_the_word_typed_for_restore_sense(self) -> None:
        """The command word is the action's name, Calm; its registry key is unchanged."""
        from commands.consent import CmdRestoreSense

        self.assertEqual(CmdRestoreSense.key, "calm")
        # ``calm`` with no name is her own Calm (#5614); with a name it asks the other player.
        self.assertEqual(_request_keys(CmdRestoreSense), ["restore_sense"])

    def test_ritual_command_has_no_perform_alias(self) -> None:
        from commands.ritual import CmdRitual

        self.assertNotIn("perform", CmdRitual.aliases)


class AimParsingOnConsentCommandsTests(TestCase):
    """``aim=<what for>`` is read apart from the target's name and the pull keywords (#5381).

    The aim's text runs to the next ``name=`` word or the end of the line, so it may hold
    spaces; the target is what comes before it.
    """

    def setUp(self) -> None:
        # ObjectDB fixtures must be built in setUp (idmapper/DbHolder trap).
        self.room = ObjectDBFactory(db_key="AimHall", db_typeclass_path="typeclasses.rooms.Room")
        self.caller_char = ObjectDBFactory(
            db_key="Suitor",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        self.target_char = ObjectDBFactory(
            db_key="Aldric",
            db_typeclass_path="typeclasses.characters.Character",
            location=self.room,
        )
        CharacterSheetFactory(character=self.caller_char)
        self.target_sheet = CharacterSheetFactory(character=self.target_char)
        persona = self.target_sheet.primary_persona
        persona.name = "Aldric"
        persona.save()

    def _read(self, args: str) -> dict:
        cmd = CmdSeduce()
        cmd.caller = self.caller_char
        cmd.args = args
        cmd.raw_string = f"seduce {args}"
        _ref, kwargs = cmd.parse_forms()
        return kwargs

    def test_no_aim_leaves_the_target_alone(self) -> None:
        kwargs = self._read("Aldric")
        self.assertEqual(kwargs["target"].persona, self.target_sheet.primary_persona)
        self.assertNotIn("aim", kwargs)

    def test_the_aim_runs_to_the_end_of_the_line(self) -> None:
        kwargs = self._read("Aldric aim=into leaving with her")
        self.assertEqual(kwargs["target"].persona, self.target_sheet.primary_persona)
        self.assertEqual(kwargs["aim"], "into leaving with her")

    def test_the_aim_stops_at_the_next_name_word(self) -> None:
        kwargs = self._read("Aldric aim=to open the gate line=Hold fast")
        self.assertEqual(kwargs["aim"], "to open the gate")
        self.assertEqual(kwargs["line"], "Hold fast")

    def test_the_tier_option_is_read_beside_an_aim(self) -> None:
        kwargs = self._read("Aldric aim=to open the gate tier=2")
        self.assertEqual(kwargs["aim"], "to open the gate")
        self.assertEqual(kwargs["tier"], 2)

    def test_beseech_is_not_a_social_option(self) -> None:
        """``beseech=`` is a combat draw. A social verb never read it, so it is refused now."""
        with self.assertRaises(CommandError):
            self._read("Aldric pull=1 beseech=3")
