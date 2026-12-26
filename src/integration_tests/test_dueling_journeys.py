"""Journeys for ``duel`` (#1492, #5350): a character challenges another to a duel and the
challenged answers, typing each line through the real command handler.

The rules the lines are held to:

- ``duel challenge <name>`` opens a pending challenge; the challenged accepts it, which opens a
  duel, declines it, or the challenger withdraws it. Neither ending opens a duel.
- A character with one pending challenge answers it without a number. With several, the number
  from ``duel`` names the one answered, and the others stay pending. A number that is not a
  whole number is refused, and a number that is not a pending challenge of hers finds nothing.
- ``duel risk`` acknowledges the lethal risk of a lethal duel she stands in.
- Bare ``duel`` lists what is pending on each side.

Wynn challenges Tobias and Orla, and Piers challenges Tobias, all in the Arena.
"""

from __future__ import annotations

from integration_tests.harness import JourneyCase
from world.combat.constants import DuelChallengeStatus
from world.combat.duels import create_lethal_duel
from world.combat.factories import ThreatPoolFactory
from world.combat.models import CombatEncounter, DuelChallenge, EncounterRiskAcknowledgement

NO_PENDING_TO_ACCEPT = "You have no pending duel challenge to accept."
NO_PENDING_TO_DECLINE = "You have no pending duel challenge to decline."
NO_PENDING_TO_WITHDRAW = "You have no pending duel challenge to withdraw."
NOT_A_NUMBER = "'challenge' must be a whole number of 1 or more."


class Dueling(JourneyCase):
    """Four characters in the Arena, none yet challenged."""

    def setUp(self) -> None:
        super().setUp()
        self.arena = self.make_room("The Arena")
        self.wynn = self.make_player("Wynn", room=self.arena)
        self.tobias = self.make_player("Tobias", room=self.arena)
        self.orla = self.make_player("Orla", room=self.arena)
        self.piers = self.make_player("Piers", room=self.arena)

    def challenge(self, challenger, name: str) -> DuelChallenge:
        told = self.telnet(challenger, f"duel challenge {name}")
        self.assertIn(f"You issue a duel challenge to {name}.", told)
        return DuelChallenge.objects.get(
            challenger_sheet=challenger.sheet_data,
            challenged_sheet__character__db_key=name,
            status=DuelChallengeStatus.PENDING,
        )

    def status_of(self, challenge: DuelChallenge) -> str:
        challenge.refresh_from_db()
        return challenge.status

    def test_a_challenge_is_accepted_and_opens_a_duel(self) -> None:
        challenge = self.challenge(self.wynn, "Tobias")

        told = self.telnet(self.tobias, "duel accept")

        self.assertIn("You accept the duel challenge.", told)
        self.assertEqual(self.status_of(challenge), DuelChallengeStatus.ACCEPTED)
        self.assertIsNotNone(challenge.resulting_encounter)
        self.assertEqual(CombatEncounter.objects.count(), 1)

    def test_a_challenge_may_be_accepted_by_its_number(self) -> None:
        challenge = self.challenge(self.wynn, "Tobias")

        told = self.telnet(self.tobias, f"duel accept {challenge.pk}")

        self.assertIn("You accept the duel challenge.", told)
        self.assertEqual(self.status_of(challenge), DuelChallengeStatus.ACCEPTED)

    def test_a_number_that_is_no_number_or_no_challenge_of_hers_is_refused(self) -> None:
        challenge = self.challenge(self.wynn, "Tobias")

        self.assertIn(NOT_A_NUMBER, self.telnet(self.tobias, "duel accept bogus"))
        self.assertIn(NOT_A_NUMBER, self.telnet(self.tobias, "duel decline bogus"))
        self.assertIn(NOT_A_NUMBER, self.telnet(self.wynn, "duel withdraw bogus"))
        self.assertIn(
            NO_PENDING_TO_ACCEPT, self.telnet(self.tobias, f"duel accept {challenge.pk + 99}")
        )
        # A challenge is answered only by the one it was made to, and withdrawn only by its maker.
        self.assertIn(NO_PENDING_TO_DECLINE, self.telnet(self.orla, f"duel decline {challenge.pk}"))
        self.assertIn(
            NO_PENDING_TO_WITHDRAW, self.telnet(self.tobias, f"duel withdraw {challenge.pk}")
        )
        self.assertEqual(self.status_of(challenge), DuelChallengeStatus.PENDING)

    def test_a_challenge_is_declined_and_opens_no_duel(self) -> None:
        challenge = self.challenge(self.wynn, "Tobias")

        told = self.telnet(self.tobias, "duel decline")

        self.assertIn("You decline the duel challenge.", told)
        self.assertEqual(self.status_of(challenge), DuelChallengeStatus.DECLINED)
        self.assertFalse(CombatEncounter.objects.exists())
        self.assertIn(NO_PENDING_TO_DECLINE, self.telnet(self.tobias, "duel decline"))

    def test_with_two_challenges_the_number_names_the_one_declined(self) -> None:
        from_wynn = self.challenge(self.wynn, "Tobias")
        from_piers = self.challenge(self.piers, "Tobias")

        told = self.telnet(self.tobias, f"duel decline {from_piers.pk}")

        self.assertIn("You decline the duel challenge.", told)
        self.assertEqual(self.status_of(from_piers), DuelChallengeStatus.DECLINED)
        self.assertEqual(self.status_of(from_wynn), DuelChallengeStatus.PENDING)

    def test_a_challenge_is_withdrawn_and_opens_no_duel(self) -> None:
        challenge = self.challenge(self.wynn, "Tobias")

        told = self.telnet(self.wynn, "duel withdraw")

        self.assertIn("You withdraw your duel challenge.", told)
        self.assertEqual(self.status_of(challenge), DuelChallengeStatus.WITHDRAWN)
        self.assertFalse(CombatEncounter.objects.exists())
        self.assertIn(NO_PENDING_TO_WITHDRAW, self.telnet(self.wynn, "duel withdraw"))

    def test_with_two_challenges_out_the_number_names_the_one_withdrawn(self) -> None:
        to_tobias = self.challenge(self.wynn, "Tobias")
        to_orla = self.challenge(self.wynn, "Orla")

        told = self.telnet(self.wynn, f"duel withdraw {to_orla.pk}")

        self.assertIn("You withdraw your duel challenge.", told)
        self.assertEqual(self.status_of(to_orla), DuelChallengeStatus.WITHDRAWN)
        self.assertEqual(self.status_of(to_tobias), DuelChallengeStatus.PENDING)

    def test_bare_duel_lists_what_is_pending_for_each_side(self) -> None:
        self.assertIn("You have no pending duel challenges.", self.telnet(self.wynn, "duel"))
        challenge = self.challenge(self.wynn, "Tobias")

        self.assertIn(
            f"Wynn has challenged you (#{challenge.pk}).", self.telnet(self.tobias, "duel")
        )
        self.assertIn(
            f"You have challenged Tobias (#{challenge.pk}). Type 'duel withdraw' to take it back.",
            self.telnet(self.wynn, "duel"),
        )

    def test_an_unknown_word_reads_the_usage_and_changes_nothing(self) -> None:
        challenge = self.challenge(self.wynn, "Tobias")

        told = self.telnet(self.tobias, "duel frobnicate")

        self.assertIn("duel challenge <target>", told)
        self.assertEqual(self.status_of(challenge), DuelChallengeStatus.PENDING)

    def test_risk_in_a_lethal_duel_records_the_acknowledgement(self) -> None:
        self.assertIn("You are not in a duel.", self.telnet(self.wynn, "duel risk"))
        encounter = create_lethal_duel(
            self.wynn.sheet_data,
            {"name": "Ogre", "max_health": 30, "threat_pool": ThreatPoolFactory()},
            self.arena,
        )
        self.assertFalse(EncounterRiskAcknowledgement.objects.filter(encounter=encounter).exists())

        told = self.telnet(self.wynn, "duel risk")

        self.assertIn("You acknowledge the lethal risk of this duel.", told)
        self.assertTrue(
            EncounterRiskAcknowledgement.objects.filter(
                encounter=encounter, character_sheet=self.wynn.sheet_data
            ).exists()
        )
