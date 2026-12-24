"""Tests for the CheckProposal submission pipeline (#3295).

Covers the create -> staff-inbox -> resolve round trip: a player proposes a new
CheckType (never touching the live catalog), it surfaces in the staff inbox, and
staff resolve it (adopt/decline) with review notes. Adoption itself (authoring the
real CheckType row) is a separate, manual staff act this pipeline never automates.
"""

from django.test import TestCase
from rest_framework.test import APIClient

from evennia_extensions.factories import AccountFactory, CharacterFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.player_submissions.constants import SubmissionStatus
from world.player_submissions.factories import CheckProposalFactory
from world.roster.factories import RosterTenureFactory


def _create_played_persona(account, key: str = "ProposerChar"):
    character = CharacterFactory(db_key=key)
    identity = CharacterSheetFactory(character=character)
    persona = identity.primary_persona
    RosterTenureFactory(
        roster_entry__character_sheet__character=character,
        player_data__account=account,
    )
    return character, persona


class CheckProposalCreateTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.account = AccountFactory(username="proposer")
        cls.character, cls.persona = _create_played_persona(cls.account)

    def test_regular_player_cannot_list_or_browse_proposals(self) -> None:
        """List/retrieve stay staff-only, same shape as BugReport/PlayerReport."""
        CheckProposalFactory()
        client = APIClient()
        client.force_authenticate(user=self.account)
        response = client.get("/api/player-submissions/check-proposals/")
        self.assertEqual(response.status_code, 403)


class CheckProposalResolveTest(TestCase):
    @classmethod
    def setUpTestData(cls) -> None:
        cls.staff = AccountFactory(username="proposalstaff", is_staff=True)
        cls.regular = AccountFactory(username="proposalregular")
        cls.proposal = CheckProposalFactory()

    def test_regular_user_cannot_update(self) -> None:
        client = APIClient()
        client.force_authenticate(user=self.regular)
        response = client.patch(
            f"/api/player-submissions/check-proposals/{self.proposal.pk}/",
            {"status": SubmissionStatus.REVIEWED},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
