"""Journeys for the account-level commands (#2122, #2288, #4001, #5350).

``account``, ``roster``, ``petition``, ``@characters``, ``@ic``, ``prompt reply`` and ``@reboot``
run for the account, before any character acts. Each declares forms, so a line that fits none
answers with the generated usage lines and ``help`` prints the same ones, and each reaches a thin
account-authorized action. The lines are typed by a played character, whose account is the one
Evennia hands the command.
"""

from __future__ import annotations

from unittest.mock import MagicMock, patch

from allauth.account.models import EmailAddress

from flows.execution.prompts import register_pending_prompt
from integration_tests.harness import JourneyCase
from world.player_submissions.constants import SubmissionStatus
from world.player_submissions.factories import PetitionFactory


class AccountJourney(JourneyCase):
    def help_of(self, character, topic: str) -> str:
        """What ``help <topic>`` prints. Evennia's ``help`` pages its text to a session, and a
        journey character has none, so it is given a telnet screen."""
        session = MagicMock(protocol_key="telnet")
        session.protocol_flags = {"SCREENWIDTH": {0: 78}, "SCREENHEIGHT": {0: 100}}
        screen = patch.object(character.sessions, "get", return_value=[session])
        screen.start()
        self.addCleanup(screen.stop)
        return self.telnet(character, f"help {topic}")


class AnAccountReadsItsOwnStanding(AccountJourney):
    def setUp(self) -> None:
        super().setUp()
        room = self.make_room("The Hall")
        self.ysmay = self.make_player("Ysmay", room=room)
        self.account = self.account_of(self.ysmay)

    def test_account_shows_the_account_information(self) -> None:
        told = self.telnet(self.ysmay, "account")
        self.assertIn(f"Account Information for {self.account.username}", told)
        self.assertIn("Character Access:", told)

    def test_account_email_sets_the_primary_address(self) -> None:
        told = self.telnet(self.ysmay, "account email Ysmay@Example.org")
        self.assertIn("Account email set to ysmay@example.org", told)
        row = EmailAddress.objects.get(user=self.account, email="ysmay@example.org")
        self.assertTrue(row.primary)

    def test_account_email_refuses_what_is_no_address(self) -> None:
        self.assertIn(
            "'not-an-address' doesn't look like a valid email address.",
            self.telnet(self.ysmay, "account email not-an-address"),
        )

    def test_account_with_an_unknown_word_shows_the_usage(self) -> None:
        told = self.telnet(self.ysmay, "account delete")
        self.assertIn("@account email <address>", told)

    def test_help_prints_the_generated_usage(self) -> None:
        self.assertIn("@account email <address>", self.help_of(self.ysmay, "@account"))

    def test_roster_says_when_nothing_is_pending(self) -> None:
        self.assertIn("You have no pending roster applications.", self.telnet(self.ysmay, "roster"))
        self.assertIn(
            "You have no pending roster applications.", self.telnet(self.ysmay, "roster status")
        )

    def test_roster_with_an_unknown_word_shows_the_usage(self) -> None:
        self.assertIn("roster status", self.telnet(self.ysmay, "roster browse"))

    def test_petition_points_to_the_website_when_none_is_open(self) -> None:
        self.assertIn("You have no open petition.", self.telnet(self.ysmay, "petition"))

    def test_petition_status_names_the_open_petition(self) -> None:
        petition = PetitionFactory(account=self.account)
        told = self.telnet(self.ysmay, "petition status")
        self.assertIn(f"Your open petition ({petition.get_category_display()})", told)

    def test_a_resolved_petition_is_not_reported_open(self) -> None:
        PetitionFactory(account=self.account, status=SubmissionStatus.REVIEWED)
        self.assertIn("You have no open petition.", self.telnet(self.ysmay, "petition"))

    def test_petition_with_an_unknown_word_shows_the_usage(self) -> None:
        self.assertIn("petition status", self.telnet(self.ysmay, "petition file something"))

    def test_characters_lists_the_characters_the_account_may_play(self) -> None:
        told = self.telnet(self.ysmay, "@characters")
        self.assertIn("Your available characters:", told)
        self.assertIn("Ysmay", told)


class AnAccountAnswersAPrompt(AccountJourney):
    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Hall"))
        self.account = self.account_of(self.ysmay)

    def test_reply_answers_the_waiting_flow_with_the_whole_answer(self) -> None:
        deferred = register_pending_prompt(
            account_id=self.account.pk, prompt_key="spacey-key", default_answer="no"
        )
        answers: list[str] = []
        deferred.addCallback(answers.append)
        told = self.telnet(self.ysmay, "prompt reply key=spacey-key answer=I want to go north")
        self.assertIn("Reply sent.", told)
        self.assertEqual(answers, ["I want to go north"])

    def test_reply_to_a_key_nothing_waits_on_says_so(self) -> None:
        told = self.telnet(self.ysmay, "prompt reply key=missing answer=yes")
        self.assertIn("No prompt is waiting with that key.", told)

    def test_reply_without_an_answer_shows_the_usage(self) -> None:
        told = self.telnet(self.ysmay, "prompt reply key=only-key")
        self.assertIn("prompt reply key=<prompt> answer=<answer>", told)

    def test_help_prints_the_generated_usage(self) -> None:
        told = self.help_of(self.ysmay, "prompt reply")
        self.assertIn("prompt reply key=<prompt> answer=<answer>", told)


class AnAccountSwitchesCharacters(AccountJourney):
    def setUp(self) -> None:
        super().setUp()
        self.room = self.make_room("The Hall")
        self.ysmay = self.make_player("Ysmay", room=self.room)

    def test_ic_without_a_name_shows_the_usage(self) -> None:
        self.assertIn("@ic <character>", self.telnet(self.ysmay, "@ic"))

    def test_ic_with_a_name_the_account_cannot_play_is_refused(self) -> None:
        told = self.telnet(self.ysmay, "@ic Nobody")
        self.assertIn("Character 'Nobody' not found. Available: Ysmay", told)

    def test_help_prints_the_generated_usage(self) -> None:
        self.assertIn("@ic <character>", self.help_of(self.ysmay, "@ic"))


class AStafferRebootsTheGame(AccountJourney):
    def setUp(self) -> None:
        super().setUp()
        self.apostate = self.make_player("Apostate", room=self.make_room("The Hall"))
        self.account = self.account_of(self.apostate)

    def test_a_player_without_the_permission_does_not_reach_it(self) -> None:
        with patch("actions.definitions.account_commands.request_reboot") as request:
            told = self.telnet(self.apostate, "@reboot")
        request.assert_not_called()
        self.assertNotIn("Restarting the game", told)

    def test_a_connected_developer_restarts_both_daemons(self) -> None:
        self.account.permissions.add("Developer")
        with (
            patch("actions.definitions.account_commands.request_reboot") as request,
            patch.object(type(self.apostate.sessions), "get", return_value=[object()]),
        ):
            told = self.telnet(self.apostate, "@reboot")
        self.assertIn("Restarting the game", told)
        request.assert_called_once_with(requested_by="Apostate")

    def test_a_developer_with_no_session_reboots_nothing(self) -> None:
        self.account.permissions.add("Developer")
        with patch("actions.definitions.account_commands.request_reboot") as request:
            self.telnet(self.apostate, "@reboot")
        request.assert_not_called()


class AnAccountReadsASheet(AccountJourney):
    def setUp(self) -> None:
        super().setUp()
        self.ysmay = self.make_player("Ysmay", room=self.make_room("The Hall"))

    def test_the_overview_names_the_character_and_points_to_the_sections(self) -> None:
        told = self.telnet(self.ysmay, "sheet")
        self.assertIn("Character Sheet for Ysmay", told)
        self.assertIn("Sections", told)

    def test_a_section_is_read_by_its_switch(self) -> None:
        self.assertIn("Renown", self.telnet(self.ysmay, "sheet/renown"))

    def test_a_section_that_is_not_one_shows_the_usage(self) -> None:
        told = self.telnet(self.ysmay, "sheet/bogus")
        self.assertIn("@sheet secret <character>", told)

    def test_help_prints_the_generated_usage_and_the_description(self) -> None:
        told = self.help_of(self.ysmay, "@sheet")
        self.assertIn("@sheet renown <character>", told)
        self.assertIn("Display character sheet information", told)
