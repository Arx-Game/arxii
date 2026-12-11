"""The consent commands' registry and their pull-token parsing (#1337, #1919).

Every player path of the consent verbs (``intimidate <name>`` and its siblings opening a
request, ``accept``/``deny`` with and without an id, ``accept/<band>``, ``deny/blacklist``,
no scene, no target, no pending request) is typed through the command handler in
``integration_tests/test_faces_silences_and_the_floor_journeys.py``
(``PressingSomeoneInAScene``, #3657 tranche 9). What stays here has no player path: the
one-to-one map from social action keys to command classes, and the mixin that strips
``pull=`` tokens before a target name is resolved.
"""

from __future__ import annotations

from django.test import TestCase

from commands.consent import CmdIntimidate, CmdSeduce, CmdTaunt, ConsentRequestCommand


class AllSocialCommandsRegisteredTests(TestCase):
    """Every social-action singleton maps to a ConsentRequestCommand subclass."""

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
                self.assertEqual(cls.action_key, action_key)
                self.assertTrue(issubclass(cls, ConsentRequestCommand))

    def test_calm_is_the_word_typed_for_restore_sense(self) -> None:
        """The command word is the action's name, Calm; its registry key is unchanged."""
        from commands.consent import CmdRestoreSense

        self.assertEqual(CmdRestoreSense.key, "calm")
        self.assertEqual(CmdRestoreSense.action_key, "restore_sense")

    def test_ritual_command_has_no_perform_alias(self) -> None:
        from commands.ritual import CmdRitual

        self.assertNotIn("perform", CmdRitual.aliases)


class AimParsingOnConsentCommandsTests(TestCase):
    """``aim=<what for>`` is split off before the pull keywords and the target name (#5381).

    The aim's text runs to the next pull keyword or the end of the line, so it may hold
    spaces; what is left must be exactly what the command had without it.
    """

    def test_no_aim_leaves_the_line_alone(self) -> None:
        self.assertEqual(CmdSeduce._extract_aim("Aldric"), ("Aldric", ""))

    def test_the_aim_runs_to_the_end_of_the_line(self) -> None:
        self.assertEqual(
            CmdSeduce._extract_aim("Aldric aim=into leaving with her"),
            ("Aldric", "into leaving with her"),
        )

    def test_the_aim_stops_at_a_pull_keyword(self) -> None:
        rest, aim = CmdSeduce._extract_aim("Aldric aim=to open the gate pull=Ember Strand tier=2")
        self.assertEqual(aim, "to open the gate")
        self.assertEqual(rest, "Aldric pull=Ember Strand tier=2")

    def test_the_aim_may_come_after_the_pull(self) -> None:
        rest, aim = CmdSeduce._extract_aim("Aldric pull=Ember Strand aim=to open the gate")
        self.assertEqual(aim, "to open the gate")
        self.assertEqual(rest, "Aldric pull=Ember Strand")
        _remainder, pull, _tier, _beseech = CmdSeduce._extract_pull_keywords(rest)
        self.assertEqual(pull, "Ember Strand")

    def test_a_word_that_ends_in_aim_is_not_the_keyword(self) -> None:
        self.assertEqual(CmdSeduce._extract_aim("Claim=x"), ("Claim=x", ""))


class PullParsingOnConsentCommandsTests(TestCase):
    """``ConsentRequestCommand`` parses ``pull=`` tokens via ``PullParsingMixin`` (#1919).

    Verifies that pull keywords are stripped from the raw args before
    target-name resolution, and that ``beseech=`` is discarded (combat-only).
    """

    def test_extract_pull_keywords_strips_tokens(self) -> None:
        from commands.pull_parsing import PullParsingMixin

        remainder, pull_val, tier, beseech = PullParsingMixin._extract_pull_keywords(
            "Bob pull=My Thread tier=2"
        )
        self.assertEqual(remainder, "Bob")
        self.assertEqual(pull_val, "My Thread")
        self.assertEqual(tier, 2)
        self.assertEqual(beseech, 0)

    def test_extract_pull_keywords_discards_beseech(self) -> None:
        from commands.pull_parsing import PullParsingMixin

        remainder, pull_val, _tier, beseech = PullParsingMixin._extract_pull_keywords(
            "Bob pull=Thread beseech=5"
        )
        self.assertEqual(remainder, "Bob")
        self.assertEqual(pull_val, "Thread")
        # beseech is extracted (so it doesn't contaminate the target name) but
        # will be discarded by ConsentRequestCommand (always passes beseech_bonus=0).
        self.assertEqual(beseech, 5)

    def test_extract_pull_keywords_no_pull_tokens(self) -> None:
        from commands.pull_parsing import PullParsingMixin

        remainder, pull_val, _tier, _beseech = PullParsingMixin._extract_pull_keywords("Bob")
        self.assertEqual(remainder, "Bob")
        self.assertIsNone(pull_val)

    def test_consent_command_inherits_pull_parsing_mixin(self) -> None:
        from commands.consent import ConsentRequestCommand
        from commands.pull_parsing import PullParsingMixin

        self.assertTrue(issubclass(ConsentRequestCommand, PullParsingMixin))
