"""Nominating for good RP (#3738): what a player could not read is never nominable."""

from __future__ import annotations

from django.test import TestCase
from django.utils import timezone

from evennia_extensions.factories import AccountFactory
from world.game_clock.week_services import get_current_game_week
from world.journals.factories import JournalEntryFactory
from world.progression.constants import NominationTargetType
from world.progression.models import Nomination
from world.progression.services.nominations import (
    nominate,
    nominations_by_account,
)
from world.progression.types import ProgressionError
from world.roster.factories import PlayerDataFactory, RosterEntryFactory, RosterTenureFactory
from world.scenes.constants import InteractionVisibility
from world.scenes.factories import InteractionFactory, PersonaFactory


def _player():
    """A played character: (account, sheet, persona) with a live roster tenure."""
    account = AccountFactory()
    player_data = PlayerDataFactory(account=account)
    persona = PersonaFactory()
    entry = RosterEntryFactory(character_sheet=persona.character_sheet)
    RosterTenureFactory(roster_entry=entry, player_data=player_data)
    return account, persona.character_sheet, persona


class NominateTest(TestCase):
    def setUp(self) -> None:
        Nomination.flush_instance_cache()
        get_current_game_week()  # the week must exist before the prose it will contain
        self.nominator, _, _ = _player()
        _, self.writer_sheet, self.writer_persona = _player()

    def test_a_post_mortem_is_not_nominable(self) -> None:
        """A revealed post mortem is still not public, so it stays un-nominable (Decision 16)."""
        entry = JournalEntryFactory(
            author=self.writer_sheet, is_public=False, revealed_at=timezone.now()
        )

        with self.assertRaises(ProgressionError) as ctx:
            nominate(self.nominator, NominationTargetType.JOURNAL, entry.pk)
        assert ctx.exception.user_message == ProgressionError.NOT_VISIBLE

    def test_what_you_could_not_see_cannot_be_nominated(self) -> None:
        whisper = InteractionFactory(
            persona=self.writer_persona, visibility=InteractionVisibility.VERY_PRIVATE
        )

        with self.assertRaises(ProgressionError) as ctx:
            nominate(self.nominator, NominationTargetType.INTERACTION, whisper.pk)
        assert ctx.exception.user_message == ProgressionError.NOT_VISIBLE


class WithdrawNominationTest(TestCase):
    def setUp(self) -> None:
        Nomination.flush_instance_cache()
        get_current_game_week()  # the week must exist before the prose it will contain
        self.nominator, _, _ = _player()
        _, self.writer_sheet, self.writer_persona = _player()
        self.pose = InteractionFactory(persona=self.writer_persona)

    def test_the_nominator_sees_only_their_own_list(self) -> None:
        other, _, _ = _player()
        nominate(self.nominator, NominationTargetType.INTERACTION, self.pose.pk)
        nominate(other, NominationTargetType.INTERACTION, self.pose.pk)

        mine = list(nominations_by_account(self.nominator))
        assert [row.nominator_id for row in mine] == [self.nominator.pk]
