"""Property of the staff-held Story NPC rule (#5439).

The rule, from the approved spec: a Story NPC answers for itself when the account that plays
it is staff, and in no other case. The account that plays it is the borrower while a loan is
ACTIVE, else the holder of its tenure. Being a Story NPC never changes: a player character may
still kill it, so ``is_pvp_protected_victim`` is false whoever holds it.

The oracle below restates that rule. It does not call the code under test to decide what is
expected. Each example builds its own NPC, tenure and loan, so no example sees another's rows.
"""

from __future__ import annotations

from django.test import tag
from hypothesis import given, settings, strategies as st
from hypothesis.extra.django import TestCase as HypothesisTestCase

from evennia_extensions.factories import AccountFactory
from world.character_sheets.factories import CharacterSheetFactory
from world.roster.constants import NPCLoanStatus
from world.roster.factories import (
    NPCLoanFactory,
    PlayerDataFactory,
    RosterEntryFactory,
    RosterFactory,
    RosterTenureFactory,
)
from world.roster.models.choices import RosterType
from world.roster.services.activity import (
    answers_for_itself,
    is_player_character,
    is_pvp_protected_victim,
    is_story_npc,
)

# What a loan looks like in an example: none, one that is over, or one that is ACTIVE.
loan_states = st.sampled_from(["none", "ended", "active"])


def _expected(*, held: bool, holder_staff: bool, loan: str, borrower_staff: bool) -> bool:
    """Whether the NPC answers for itself: its current player is staff."""
    if loan == "active":
        return borrower_staff
    return held and holder_staff


@tag("regression")
class AnswersForItselfProperties(HypothesisTestCase):
    """A Story NPC answers for itself exactly when its current player is a staff account."""

    @given(
        held=st.booleans(),
        holder_staff=st.booleans(),
        loan=loan_states,
        borrower_staff=st.booleans(),
    )
    @settings(max_examples=80, deadline=None)
    def test_it_answers_exactly_when_the_account_playing_it_is_staff(
        self, held: bool, holder_staff: bool, loan: str, borrower_staff: bool
    ) -> None:
        """Regression for #5439. The borrower of an active loan, else the holder, decides."""
        sheet = CharacterSheetFactory()
        entry = RosterEntryFactory(
            character_sheet=sheet, roster=RosterFactory(roster_type=RosterType.NPC)
        )
        if held:
            holder = PlayerDataFactory(account=AccountFactory(is_staff=holder_staff))
            RosterTenureFactory(roster_entry=entry, player_data=holder, end_date=None)
        if loan != "none":
            NPCLoanFactory(
                roster_entry=entry,
                borrower=AccountFactory(is_staff=borrower_staff),
                status=NPCLoanStatus.ACTIVE if loan == "active" else NPCLoanStatus.ENDED,
            )

        expected = _expected(
            held=held, holder_staff=holder_staff, loan=loan, borrower_staff=borrower_staff
        )

        assert is_story_npc(sheet)
        assert answers_for_itself(sheet) is expected
        # Staff holding it changes nothing about what it is: not a player character, and a
        # player character may kill it.
        assert not is_player_character(sheet)
        assert not is_pvp_protected_victim(sheet)
